"""
database.py — engine configuration, schema creation, admin seeding and dialect-aware upserts.

DATABASE_URL examples
    mysql+pymysql://cemas:password@localhost:3306/cemas?charset=utf8mb4     (production)
    sqlite:///cemas_demo.db                                                  (quick demo, no server)
If DATABASE_URL is not set, CEMAS falls back to SQLite in backend/instance/cemas.db and says so.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Iterable, List, Sequence

import click
from flask import current_app
from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Engine
from werkzeug.security import generate_password_hash

from models import AdminUser, AppMeta, db

DEFAULT_ADMIN_USER = "admin"


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    """SQLite ignores foreign keys unless asked; MySQL/InnoDB enforces them already."""
    if dbapi_conn.__class__.__module__.startswith("sqlite3"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys = ON")
        cur.close()


def resolve_database_url(instance_path: str) -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        if url.startswith("mysql://"):            # make the driver explicit
            url = "mysql+pymysql://" + url[len("mysql://"):]
        return url
    path = os.path.join(instance_path, "cemas.db")
    print(f" * DATABASE_URL not set — using SQLite at {path}. Set DATABASE_URL to use MySQL.")
    return "sqlite:///" + path


def engine_options(url: str) -> dict:
    if url.startswith("mysql"):
        # recycle idle connections before MySQL's wait_timeout drops them
        return {"pool_pre_ping": True, "pool_recycle": 280}
    return {}


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def dialect() -> str:
    return db.engine.dialect.name   # "mysql" (also MariaDB) or "sqlite"


def create_schema() -> None:
    db.create_all()
    migrate_schema()


# Columns added after the first release: (table, column, DDL type + default)
_ADDED_COLUMNS = [
    ("rooms", "layout", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("rooms", "aisle_adjacent", "BOOLEAN NOT NULL DEFAULT 1"),
    ("rooms", "row_bands", "VARCHAR(80) NOT NULL DEFAULT ''"),
    ("students", "attendance", "FLOAT NULL"),
    ("students", "attendance_override", "BOOLEAN NOT NULL DEFAULT 0"),
    ("runs", "diagonal", "BOOLEAN NOT NULL DEFAULT 0"),
    ("runs", "diagonal_conflicts", "INTEGER NOT NULL DEFAULT 0"),
    ("runs", "excluded", "INTEGER NOT NULL DEFAULT 0"),
    ("runs", "cutoff", "FLOAT NULL"),
    ("runs", "papers", "VARCHAR(255) NOT NULL DEFAULT ''"),
]

# --------------------------------------------------------------------------- #
# Examination rules (stored in app_meta so they survive restarts)
# --------------------------------------------------------------------------- #
DEFAULT_SETTINGS = {
    "diagonal_rule": True,        # keep same-paper students apart diagonally too
    "attendance_rule": True,      # only students meeting the cut-off are seated
    "attendance_cutoff": 70.0,    # minimum overall attendance (%) — eligible if attendance >= cutoff
}


def get_settings() -> dict:
    out = dict(DEFAULT_SETTINGS)
    rows = {r.key: r.value for r in db.session.query(AppMeta).filter(AppMeta.key.in_(list(DEFAULT_SETTINGS)))}
    for key, default in DEFAULT_SETTINGS.items():
        if key in rows:
            raw = rows[key]
            out[key] = raw == "1" if isinstance(default, bool) else float(raw)
    return out


def save_settings(values: dict) -> dict:
    current = get_settings()
    changed = False
    for key, default in DEFAULT_SETTINGS.items():
        if key not in values:
            continue
        v = values[key]
        if isinstance(default, bool):
            v = bool(v)
            raw = "1" if v else "0"
        else:
            v = float(v)
            if not 0 <= v <= 100:
                raise ValueError("The attendance cut-off must be between 0 and 100.")
            raw = f"{v:g}"
        if current[key] != v:
            changed = True
        upsert(AppMeta.__table__, [{"key": key, "value": raw}], ["key"], ["value"])
    if changed:
        mark_data_changed()           # existing plans were made under the old rules
    db.session.commit()
    return get_settings()


def migrate_schema() -> list:
    """Add any missing columns to an existing database (db.create_all never alters tables)."""
    insp = inspect(db.engine)
    added = []
    for table, column, ddl in _ADDED_COLUMNS:
        if not insp.has_table(table):
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        if column not in existing:
            db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            added.append(f"{table}.{column}")
    if added:
        db.session.commit()
        print(" * Database upgraded: added " + ", ".join(added))
    return added


def seed_admin(username: str | None = None, password: str | None = None) -> bool:
    password = password or os.environ.get("CEMAS_ADMIN_PASSWORD")
    if not password or password == "YOUR_ADMIN_PASSWORD" or db.session.query(AdminUser.id).first():
        return False
    db.session.add(AdminUser(
        username=username or os.environ.get("CEMAS_ADMIN_USER", DEFAULT_ADMIN_USER),
        password_hash=generate_password_hash(password),
    ))
    db.session.commit()
    return True


def set_admin_password(username: str, password: str) -> None:
    user = db.session.query(AdminUser).filter_by(username=username).one_or_none()
    if user is None:
        user = AdminUser(username=username, password_hash="")
        db.session.add(user)
    user.password_hash = generate_password_hash(password)
    db.session.commit()


def mark_data_changed() -> None:
    upsert(AppMeta.__table__, [{"key": "data_updated_at", "value": now_str()}], ["key"], ["value"])


def get_meta(key: str, default: str = "") -> str:
    row = db.session.get(AppMeta, key)
    return row.value if row else default


def upsert(table, rows: Sequence[dict], key_cols: List[str], update_cols: Iterable[str], chunk: int = 1000) -> int:
    """Upsert rows, retaining existing values when update_cols is empty. No commit."""
    if not rows:
        return 0
    update_cols = list(update_cols)
    name = dialect()
    for i in range(0, len(rows), chunk):
        part = list(rows[i:i + chunk])
        if name == "mysql":
            from sqlalchemy.dialects.mysql import insert as mysql_insert
            stmt = mysql_insert(table).values(part)
            stmt = stmt.on_duplicate_key_update({c: stmt.inserted[c] for c in update_cols}
                                                or {key_cols[0]: table.c[key_cols[0]]})
        elif name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert
            stmt = sqlite_insert(table).values(part)
            stmt = (stmt.on_conflict_do_update(index_elements=key_cols, set_={c: stmt.excluded[c] for c in update_cols})
                    if update_cols else stmt.on_conflict_do_nothing(index_elements=key_cols))
        elif name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            stmt = pg_insert(table).values(part)
            stmt = (stmt.on_conflict_do_update(index_elements=key_cols, set_={c: stmt.excluded[c] for c in update_cols})
                    if update_cols else stmt.on_conflict_do_nothing(index_elements=key_cols))
        else:
            raise RuntimeError(f"Upsert not implemented for database dialect '{name}'")
        db.session.execute(stmt)
    return len(rows)


def init_app(app) -> None:
    db.init_app(app)
    with app.app_context():
        create_schema()
        seed_admin()

    @app.cli.command("init-db")
    def init_db_command():
        """Create tables (safe to repeat) and seed the default admin."""
        create_schema()
        created = seed_admin()
        click.echo(f"Database ready on {db.engine.url.render_as_string(hide_password=True)}."
                   + (" Default admin created." if created else ""))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_command(username, password):
        """Create an admin or reset an existing admin's password."""
        create_schema()
        set_admin_password(username, password)
        click.echo(f"Admin '{username}' saved.")

    @app.cli.command("db-info")
    def db_info_command():
        """Show which database CEMAS is connected to and the row counts."""
        click.echo(f"URL:     {db.engine.url.render_as_string(hide_password=True)}")
        click.echo(f"Dialect: {dialect()}  server: {db.session.execute(text('SELECT 1')).scalar() and 'reachable'}")
        for t in sorted(inspect(db.engine).get_table_names()):
            n = db.session.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            click.echo(f"  {t:<12} {n}")
