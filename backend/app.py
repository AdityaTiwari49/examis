"""
app.py — CEMAS backend: Flask JSON API + SQLAlchemy (MySQL) + serves the built React app.

Dev:   python app.py                       -> API on http://127.0.0.1:5000/api/...
       (run the React dev server separately: cd ../frontend && npm run dev -> http://localhost:5173)
Prod:  cd ../frontend && npm run build     -> Flask also serves frontend/dist at http://127.0.0.1:5000/
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
from collections import Counter, defaultdict
from datetime import date, datetime
from functools import wraps
from math import ceil
from pathlib import Path
from types import SimpleNamespace

from pandas import DataFrame
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_file, send_from_directory, session
from sqlalchemy import and_, case, delete, distinct, func, insert, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash

import database
import exam_documents
import importer
import reports
from allocator import (DEFAULT_STRATEGY, STRATEGIES, Candidate, Room, _natural_key, allocate, compare_all, fewest_rooms,
                       format_layout, minimum_colors, parse_layout, parse_row_bands, room_color_pattern, verify_room_coloring)
from models import AdminUser, Allocation, AppMeta, DatesheetOption, RoomModel, Run, Schedule, Student, db, year_of

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = (BASE_DIR.parent / "frontend" / "dist").resolve()
MAX_UPLOAD_MB = 10
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
load_dotenv(BASE_DIR / ".env")


def shift_order(col):
    return case((col == "Morning", 0), (col == "Evening", 1), else_=2)


def datesheet_draft(raw_rows):
    if not isinstance(raw_rows, list) or not raw_rows or len(raw_rows) > 2000:
        raise ValueError("Enter between 1 and 2,000 datesheet rows.")
    limits = {"exam_date": 10, "shift": 16, "branch": 32, "subject_code": 32, "subject_name": 160}
    slots = set()
    papers = []
    for index, raw in enumerate(raw_rows, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Row {index}: enter the paper details.")
        fields = {}
        for field, limit in limits.items():
            value = raw.get(field)
            label = field.replace("_", " ").capitalize()
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
                raise ValueError(f"Row {index}: {label} must have 1 to {limit} characters.")
            fields[field] = value.strip()
        try:
            exam_date = date.fromisoformat(fields["exam_date"])
            if exam_date.isoformat() != fields["exam_date"]:
                raise ValueError
        except ValueError:
            raise ValueError(f"Row {index}: enter a valid exam date.") from None
        semester = raw.get("semester")
        if type(semester) is not int or not 1 <= semester <= 10:
            raise ValueError(f"Row {index}: choose a semester from 1 to 10.")
        slot = (exam_date, fields["shift"].casefold(), fields["branch"].casefold(), semester)
        if slot in slots:
            raise ValueError(f"Row {index}: this branch and semester already has an exam on that date and shift.")
        slots.add(slot)
        papers.append(SimpleNamespace(**fields, semester=semester))
    return papers


# --------------------------------------------------------------------------- #
# App factory
# --------------------------------------------------------------------------- #
def _secret_key(instance: Path) -> str:
    env = os.environ.get("CEMAS_SECRET_KEY")
    if env:
        return env
    key_file = instance / "secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    return key


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(BASE_DIR / "instance"), static_folder=None)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=8 * 3600,
        CSRF_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = database.resolve_database_url(app.instance_path)
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS",
                          database.engine_options(app.config["SQLALCHEMY_DATABASE_URI"]))
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key(Path(app.instance_path))

    app.json.sort_keys = False
    database.init_app(app)
    register_security(app)
    register_api(app)
    register_frontend(app)
    return app


# --------------------------------------------------------------------------- #
# Security: session auth + CSRF header, JSON errors
# --------------------------------------------------------------------------- #
def api_error(message: str, status: int = 400, **extra):
    return jsonify({"error": message, **extra}), status


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return api_error("Sign in to continue.", 401)
        return view(*args, **kwargs)
    return wrapped


def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def register_security(app: Flask) -> None:
    @app.before_request
    def csrf_protect():
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and app.config.get("CSRF_ENABLED"):
            token = session.get("_csrf")
            sent = request.headers.get("X-CSRF-Token") or request.form.get("_csrf")
            if not token or not sent or not secrets.compare_digest(token, sent):
                return api_error("Your session expired. Reload the page and try again.", 400)

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith("/api"):
            msg = {413: f"File too large — the limit is {MAX_UPLOAD_MB} MB.",
                   404: "Not found."}.get(e.code, e.description)
            return api_error(msg, e.code)
        return e

    @app.errorhandler(SQLAlchemyError)
    def db_error(e):
        db.session.rollback()
        app.logger.exception("Database error")
        return api_error("Database error — check that the database server is running and reachable.", 503)


# --------------------------------------------------------------------------- #
# Data access helpers (SQLAlchemy 2.0 style)
# --------------------------------------------------------------------------- #
def scalar(stmt, default=0):
    v = db.session.execute(stmt).scalar()
    return v if v is not None else default


def kpis() -> dict:
    return {
        "students": scalar(select(func.count()).select_from(Student)),
        "rooms": scalar(select(func.count()).select_from(RoomModel)),
        "capacity": int(scalar(select(func.sum(RoomModel.rows * RoomModel.cols)))),
        "papers": scalar(select(func.count()).select_from(Schedule)),
        "sessions": scalar(select(func.count()).select_from(
            select(Schedule.exam_date, Schedule.shift).distinct().subquery())),
        "allocations": scalar(select(func.count()).select_from(Allocation)),
    }


def class_join():
    return and_(Student.branch == Schedule.branch, Student.semester == Schedule.semester)


def eligible_clause(settings: dict):
    """SQL condition for 'may sit the exam'. Missing attendance counts as eligible."""
    if not settings["attendance_rule"]:
        return Student.roll_no.isnot(None)
    return or_(Student.attendance_override.is_(True), Student.attendance.is_(None),
               Student.attendance >= settings["attendance_cutoff"])


def debarred_clause(settings: dict):
    return and_(Student.attendance_override.is_(False), Student.attendance < settings["attendance_cutoff"])


def attendance_qualified(settings):
    return or_(Student.attendance_override.is_(True), Student.attendance >= settings["attendance_cutoff"])


def list_sessions() -> list:
    settings = database.get_settings()
    rows = db.session.execute(
        select(Schedule.exam_date, Schedule.shift,
               func.count(distinct(Schedule.subject_code)).label("papers"),
               func.count(Student.roll_no).label("registered"),
               func.coalesce(func.sum(case((and_(Student.roll_no.isnot(None), eligible_clause(settings)), 1), else_=0)), 0)
               .label("candidates"))
        .select_from(Schedule).outerjoin(Student, class_join())
        .group_by(Schedule.exam_date, Schedule.shift)
        .order_by(Schedule.exam_date, shift_order(Schedule.shift))
    ).all()
    alloc = {(r.exam_date, r.shift): r for r in db.session.execute(
        select(Allocation.exam_date, Allocation.shift, func.count().label("n"),
               func.count(distinct(Allocation.room_no)).label("rooms"))
        .group_by(Allocation.exam_date, Allocation.shift)).all()}
    latest = select(func.max(Run.id)).group_by(Run.exam_date, Run.shift)
    runs = {(r.exam_date, r.shift): r for r in db.session.scalars(select(Run).where(Run.id.in_(latest)))}
    changed = database.get_meta("data_updated_at")
    out = []
    for r in rows:
        key = (r.exam_date, r.shift)
        a, run = alloc.get(key), runs.get(key)
        if not a:
            status = "pending"
        elif run and changed and run.created_at.strftime("%Y-%m-%d %H:%M:%S") < changed:
            status = "outdated"
        elif run and run.unallocated > 0:
            status = "incomplete"
        elif a.n < int(r.candidates):
            status = "partial"          # some papers of the session not seated yet (batch generation)
        else:
            status = "allocated"
        out.append({"exam_date": r.exam_date, "shift": r.shift, "papers": r.papers, "candidates": int(r.candidates),
                    "registered": r.registered, "debarred": r.registered - int(r.candidates),
                    "allocated": a.n if a else 0, "rooms_used": a.rooms if a else 0,
                    "run": run.to_dict() if run else None, "status": status})
    return out


def session_exists(exam_date: str, shift: str) -> bool:
    return db.session.execute(select(Schedule.id).where(Schedule.exam_date == exam_date,
                                                        Schedule.shift == shift).limit(1)).first() is not None


def session_or_404(exam_date, shift):
    if not session_exists(exam_date, shift):
        abort(404)


def load_candidates(exam_date: str, shift: str, settings: dict | None = None, papers: list | None = None) -> list:
    """Algorithm 4.2 — candidate list via a single join on branch + semester, minus students debarred by attendance.
    `papers` limits the list to some subject codes (batch generation)."""
    settings = settings or database.get_settings()
    stmt = (select(Student.roll_no, Student.name, Student.branch, Schedule.subject_code)
            .join(Schedule, class_join())
            .where(Schedule.exam_date == exam_date, Schedule.shift == shift, eligible_clause(settings)))
    if papers:
        stmt = stmt.where(Schedule.subject_code.in_(papers))
    rows = db.session.execute(stmt.order_by(Student.roll_no)).all()
    return [Candidate(r.roll_no, r.subject_code, r.name, r.branch) for r in rows]


def count_debarred(exam_date: str, shift: str, settings: dict, papers: list | None = None) -> int:
    if not settings["attendance_rule"]:
        return 0
    stmt = (select(func.count()).select_from(Student).join(Schedule, class_join())
            .where(Schedule.exam_date == exam_date, Schedule.shift == shift, debarred_clause(settings)))
    if papers:
        stmt = stmt.where(Schedule.subject_code.in_(papers))
    return scalar(stmt)


def session_papers(exam_date: str, shift: str) -> list:
    return sorted({c for (c,) in db.session.execute(
        select(Schedule.subject_code).where(Schedule.exam_date == exam_date, Schedule.shift == shift))})


def rooms_busy_with_other_papers(exam_date: str, shift: str, papers: list) -> dict:
    """{room_no: [paper codes]} for rooms already holding OTHER papers of this session (earlier batches)."""
    rows = db.session.execute(
        select(Allocation.room_no, Allocation.subject_code).distinct()
        .where(Allocation.exam_date == exam_date, Allocation.shift == shift,
               Allocation.subject_code.notin_(papers))).all()
    busy = defaultdict(set)
    for room_no, code in rows:
        busy[room_no].add(code)
    return {k: sorted(v) for k, v in busy.items()}


def whole_session_plan(exam_date: str, shift: str) -> bool:
    """True when the session's current seats come from a whole-session generation (not from batches).
    A batch generated on top of such a plan starts afresh: the whole-session seats are cleared first."""
    last = db.session.scalars(select(Run).where(Run.exam_date == exam_date, Run.shift == shift)
                              .order_by(Run.id.desc()).limit(1)).first()
    if last is None or (last.papers or "").strip():
        return False
    return scalar(select(func.count()).select_from(Allocation)
                  .where(Allocation.exam_date == exam_date, Allocation.shift == shift)) > 0


def batch_inputs(exam_date: str, shift: str, papers, room_nos, settings: dict):
    """
    Candidates and rooms for generating some papers of a session.
    papers=None -> all papers, all rooms (whole-session generation, as before).
    Otherwise rooms already used by other papers of the session are left out (separate rooms per batch),
    and room_nos (if given) restricts the rooms further.
    """
    all_codes = session_papers(exam_date, shift)
    if papers:
        papers = sorted({str(p).strip().upper() for p in papers if str(p).strip()})
        unknown = [p for p in papers if p not in all_codes]
        if unknown:
            raise ValueError(f"Not scheduled in this session: {', '.join(unknown)}")
        if set(papers) == set(all_codes):
            papers = None
    rooms = load_rooms()
    busy = (rooms_busy_with_other_papers(exam_date, shift, papers)
            if papers and not whole_session_plan(exam_date, shift) else {})
    if room_nos:
        wanted = {str(r).strip().upper() for r in room_nos}
        rooms = [r for r in rooms if r.room_no.upper() in wanted]
    rooms = [r for r in rooms if r.room_no not in busy]
    candidates = load_candidates(exam_date, shift, settings, papers)
    excluded = count_debarred(exam_date, shift, settings, papers)
    return papers, candidates, rooms, excluded, busy


def to_room(r: RoomModel) -> Room:
    try:
        layout = parse_layout(r.layout, r.cols)
    except ValueError:          # stale layout after a manual edit — fall back to a plain grid
        layout = ()
    try:
        bands = parse_row_bands(r.row_bands, r.rows)
    except ValueError:  # A room spreadsheet may have changed the row count.
        bands = ()
    return Room(r.room_no, r.rows, r.cols, r.priority, r.block, layout, bool(r.aisle_adjacent), bands)


def load_rooms() -> list:
    return [to_room(r) for r in db.session.scalars(select(RoomModel))]


def save_allocation(exam_date: str, shift: str, result, excluded: int = 0, cutoff: float | None = None,
                    papers: list | None = None) -> Run:
    """Replace the session's plan (or, with `papers`, only those papers' seats) atomically and log the run."""
    m = result.metrics
    try:
        stmt = delete(Allocation).where(Allocation.exam_date == exam_date, Allocation.shift == shift)
        if papers and not whole_session_plan(exam_date, shift):
            stmt = stmt.where(Allocation.subject_code.in_(papers))
        db.session.execute(stmt)
        if result.placements:
            db.session.execute(insert(Allocation), [
                {"exam_date": exam_date, "shift": shift, "roll_no": p.roll_no, "subject_code": p.subject_code,
                 "room_no": p.room_no, "seat_row": p.row, "seat_col": p.col, "seat_label": p.label}
                for p in result.placements])
        run = Run(exam_date=exam_date, shift=shift, strategy=result.strategy,
                  candidates=m["candidates_count"], allocated=m["allocated_count"],
                  unallocated=m["unallocated_count"], rooms_used=m["rooms_used"],
                  utilisation=m["utilisation_pct"], conflicts=m["total_conflicts"],
                  lateral_conflicts=m["lateral_conflicts"], runtime_ms=m["runtime_ms"],
                  diagonal=m["diagonal_rule"], diagonal_conflicts=m["diagonal_conflicts"],
                  excluded=excluded, cutoff=cutoff, papers=",".join(papers or []),
                  created_at=datetime.now().replace(microsecond=0))
        db.session.add(run)
        db.session.commit()
        return run
    except Exception:
        db.session.rollback()
        raise


def session_payload(exam_date: str, shift: str) -> dict:
    """Everything the plan page and the reports need, as plain Python data."""
    rows = db.session.execute(
        select(Allocation.roll_no, Allocation.subject_code, Allocation.room_no, Allocation.seat_row,
               Allocation.seat_col, Allocation.seat_label, Student.name, Student.branch, Student.semester,
               Student.section, RoomModel.block, RoomModel.rows, RoomModel.cols, RoomModel.priority, RoomModel.layout,
               RoomModel.aisle_adjacent, RoomModel.row_bands, func.coalesce(Schedule.subject_name, "").label("subject_name"))
        .join(Student, Student.roll_no == Allocation.roll_no)
        .join(RoomModel, RoomModel.room_no == Allocation.room_no)
        .outerjoin(Schedule, and_(Schedule.exam_date == Allocation.exam_date, Schedule.shift == Allocation.shift,
                                  Schedule.branch == Student.branch, Schedule.semester == Student.semester))
        .where(Allocation.exam_date == exam_date, Allocation.shift == shift)
        .order_by(RoomModel.priority, Allocation.room_no, Allocation.seat_col, Allocation.seat_row)
    ).mappings().all()
    rooms: dict = {}
    for r in rows:
        a = dict(r)
        room = rooms.setdefault(a["room_no"], {"room_no": a["room_no"], "block": a["block"], "rows": a["rows"],
                                               "cols": a["cols"], "priority": a["priority"],
                                               "layout": a["layout"] or "", "aisle_adjacent": bool(a["aisle_adjacent"]),
                                               "row_bands": a["row_bands"] or "",
                                               "seats": {}, "ordered": []})
        room["rows"] = max(room["rows"], a["seat_row"] + 1)   # tolerate a room resized after generation
        room["cols"] = max(room["cols"], a["seat_col"] + 1)
        room["seats"][(a["seat_row"], a["seat_col"])] = a
        room["ordered"].append(a)
    ordered = sorted(rooms.values(), key=lambda x: (x["priority"], _natural_key(x["room_no"])))
    for room in ordered:
        try:
            room["layout"] = format_layout(parse_layout(room["layout"], room["cols"]))
        except ValueError:
            room["layout"] = ""
        try:
            bands = parse_row_bands(room["row_bands"], room["rows"])
        except ValueError:
            bands = ()
        room["row_bands"] = format_layout(bands)
    codes = set()
    for room in ordered:
        groups = defaultdict(list)
        for a in room["ordered"]:
            groups[a["subject_code"]].append(a)
        room["papers"] = []
        for code in sorted(groups):
            g = groups[code]
            rolls = sorted(x["roll_no"] for x in g)
            room["papers"].append({"code": code, "count": len(g), "name": g[0]["subject_name"],
                                   "branch": g[0]["branch"], "semester": g[0]["semester"],
                                   "roll_from": rolls[0], "roll_to": rolls[-1]})
            codes.add(code)
    run = db.session.scalars(select(Run).where(Run.exam_date == exam_date, Run.shift == shift)
                             .order_by(Run.id.desc()).limit(1)).first()
    diagonal = run.diagonal if run else database.get_settings()["diagonal_rule"]
    for room in ordered:
        shape = Room(room["room_no"], room["rows"], room["cols"], layout=parse_layout(room["layout"]),
                     aisle_adjacent=room["aisle_adjacent"], row_bands=parse_row_bands(room["row_bands"], room["rows"]))
        room["minimum_colors"] = minimum_colors(shape, diagonal)
    return {"exam_date": exam_date, "shift": shift, "rooms": ordered, "colors": reports.paper_colors(codes),
            "total_allocated": len(rows), "run": run.to_dict() if run else None,
            "strategy_label": STRATEGIES.get(run.strategy, "CAGI (legacy)" if run.strategy == "cagi" else run.strategy) if run else None}


def payload_json(p: dict) -> dict:
    """session_payload() with tuple-keyed seat dicts flattened for JSON."""
    rooms = []
    for r in p["rooms"]:
        rooms.append({k: v for k, v in r.items() if k not in ("seats", "ordered")} | {
            "occupied": len(r["seats"]),
            "seats": [{"row": a["seat_row"], "col": a["seat_col"], "label": a["seat_label"], "roll_no": a["roll_no"],
                       "name": a["name"], "branch": a["branch"], "semester": a["semester"], "year": year_of(a["semester"]),
                       "subject_code": a["subject_code"], "subject_name": a["subject_name"]}
                      for a in r["ordered"]]})
    return {k: v for k, v in p.items() if k != "rooms"} | {"rooms": rooms}


# --------------------------------------------------------------------------- #
# API routes
# --------------------------------------------------------------------------- #
def register_api(app: Flask) -> None:

    # ---------------- Auth --------------------------------------------------- #
    @app.get("/api/auth/me")
    def me():
        return {"user": session.get("admin"), "csrf": csrf_token()}

    @app.post("/api/auth/login")
    def login():
        data = request.get_json(silent=True) or {}
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        user = db.session.scalars(select(AdminUser).where(AdminUser.username == username)).first()
        if not user or not check_password_hash(user.password_hash, password):
            return api_error("Invalid username or password.", 401)
        csrf = session.get("_csrf")
        session.clear()
        session.permanent = True
        session["admin"] = user.username
        session["_csrf"] = csrf or secrets.token_urlsafe(32)
        return {"user": user.username, "csrf": session["_csrf"]}

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return {"user": None, "csrf": csrf_token()}

    # ---------------- Dashboard & generation -------------------------------- #
    @app.get("/api/dashboard")
    @login_required
    def dashboard():
        runs = db.session.scalars(select(Run).order_by(Run.id.desc()).limit(12)).all()
        return {"kpis": kpis(), "sessions": list_sessions(), "runs": [r.to_dict() for r in runs],
                "strategies": STRATEGIES, "settings": database.get_settings()}

    @app.post("/api/generate")
    @login_required
    def generate():
        data = request.get_json(silent=True) or {}
        exam_date, shift = str(data.get("exam_date", "")), str(data.get("shift", ""))
        strategy = str(data.get("strategy", DEFAULT_STRATEGY))
        if strategy == "cagi":
            strategy = DEFAULT_STRATEGY
        if strategy not in STRATEGIES:
            return api_error("Unknown allocation strategy.")
        if not session_exists(exam_date, shift):
            return api_error("That examination session does not exist.", 404)
        settings = database.get_settings()
        try:
            papers, candidates, rooms, excluded, busy = batch_inputs(
                exam_date, shift, data.get("papers"), data.get("rooms"), settings)
        except ValueError as exc:
            return api_error(str(exc))
        if not candidates:
            return api_error("No eligible candidates for this session — check the students, the schedule and the "
                             "attendance cut-off.")
        if not rooms:
            return api_error("No rooms available. Upload room data first." if not busy else
                             "No free rooms left: every selected room already holds another batch of this session.")
        result = allocate(candidates, rooms, strategy, settings["diagonal_rule"])
        save_allocation(exam_date, shift, result, excluded,
                        settings["attendance_cutoff"] if settings["attendance_rule"] else None, papers)
        m = result.metrics
        rule = "side, front-back and within-band diagonal" if settings["diagonal_rule"] else "side and front-back"
        msg = (f"{STRATEGIES[strategy]}: {m['allocated_count']:,} of {m['candidates_count']:,} candidates seated "
               f"in {m['rooms_used']} rooms, {m['utilisation_pct']:.2f}% utilisation, {m['total_conflicts']} "
               f"same-paper neighbour pair(s) ({rule}), {m['runtime_ms']:.2f} ms.")
        if excluded:
            msg += (f" {excluded} student(s) not seated: attendance below "
                    f"{settings['attendance_cutoff']:g}%.")
        level = "success" if m["total_conflicts"] == 0 and not m["unallocated_count"] else "warning"
        if m["unallocated_count"]:
            msg += (f" {m['unallocated_count']} candidate(s) could not be seated — total capacity is "
                    f"{sum(r.capacity for r in rooms):,} seats. Add rooms and generate again.")
        if papers:
            msg = f"Batch {', '.join(papers)} — " + msg
        return {"metrics": m, "message": msg, "level": level, "papers": papers or []}

    # ---------------- Generation page: papers, rooms, preview --------------- #
    @app.get("/api/generate/<exam_date>/<shift>/setup")
    @login_required
    def generate_setup(exam_date, shift):
        session_or_404(exam_date, shift)
        settings = database.get_settings()
        sched = db.session.scalars(select(Schedule).where(Schedule.exam_date == exam_date, Schedule.shift == shift)
                                   .order_by(Schedule.subject_code)).all()
        seated = dict(db.session.execute(
            select(Allocation.subject_code, func.count()).where(Allocation.exam_date == exam_date,
                                                                Allocation.shift == shift)
            .group_by(Allocation.subject_code)).all())
        rooms_of = defaultdict(set)
        for room_no, code in db.session.execute(
                select(Allocation.room_no, Allocation.subject_code).distinct()
                .where(Allocation.exam_date == exam_date, Allocation.shift == shift)).all():
            rooms_of[code].add(room_no)
        by_code = {}
        for s in sched:
            p = by_code.setdefault(s.subject_code, {"code": s.subject_code, "name": s.subject_name, "classes": [],
                                                   "eligible": 0, "registered": 0, "debarred": 0})
            p["classes"].append({"branch": s.branch, "semester": s.semester, "year": year_of(s.semester)})
        for code, p in by_code.items():
            p["eligible"] = len(load_candidates(exam_date, shift, settings, [code]))
            p["debarred"] = count_debarred(exam_date, shift, settings, [code])
            p["seated"] = seated.get(code, 0)
            p["rooms"] = sorted(rooms_of.get(code, set()), key=_natural_key)
        room_papers = defaultdict(set)
        for code, rs in rooms_of.items():
            for r in rs:
                room_papers[r].add(code)
        rooms = [r.to_dict() | {"papers_here": sorted(room_papers.get(r.room_no, set())),
                               "minimum_colors": minimum_colors(to_room(r), settings["diagonal_rule"])}
                 for r in db.session.scalars(select(RoomModel)).all()]
        rooms.sort(key=lambda r: (r["priority"], _natural_key(r["room_no"])))
        sess = next((s for s in list_sessions() if s["exam_date"] == exam_date and s["shift"] == shift), None)
        return {"exam_date": exam_date, "shift": shift, "session": sess, "papers": list(by_code.values()),
                "whole_plan": whole_session_plan(exam_date, shift),
                "rooms": rooms, "settings": settings, "strategies": STRATEGIES}

    @app.post("/api/generate/preview")
    @login_required
    def generate_preview():
        """Run all three strategies on the chosen papers and rooms without saving anything."""
        data = request.get_json(silent=True) or {}
        exam_date, shift = str(data.get("exam_date", "")), str(data.get("shift", ""))
        session_or_404(exam_date, shift)
        settings = database.get_settings()
        try:
            papers, candidates, rooms, excluded, busy = batch_inputs(
                exam_date, shift, data.get("papers"), data.get("rooms"), settings)
        except ValueError as exc:
            return api_error(str(exc))
        if not candidates or not rooms:
            return api_error("Choose at least one paper with eligible students and at least one free room.")
        results = compare_all(candidates, rooms, settings["diagonal_rule"])
        chosen = results[DEFAULT_STRATEGY].placements
        occupied = defaultdict(list)
        for seat in chosen:
            occupied[seat.room_no].append({"row": seat.row, "col": seat.col, "label": seat.label,
                                           "roll_no": seat.roll_no, "subject_code": seat.subject_code})
        graph_rooms = [{"room_no": room.room_no, "rows": room.rows, "cols": room.cols,
                        "layout": format_layout(room.layout), "row_bands": format_layout(room.row_bands),
                        "minimum_colors": minimum_colors(room, settings["diagonal_rule"]),
                        "seats": occupied[room.room_no]}
                       for room in rooms if room.room_no in occupied]
        return {"metrics": {s: r.metrics for s, r in results.items()}, "order": list(results),
                "graph_rooms": graph_rooms, "colors": reports.paper_colors({c.subject_code for c in candidates}),
                "candidates": len(candidates), "seats": sum(r.capacity for r in rooms), "rooms": len(rooms),
                "excluded": excluded, "skipped_rooms": sorted(busy, key=_natural_key)}

    # ---------------- Upload ------------------------------------------------ #
    @app.get("/api/upload/info")
    @login_required
    def upload_info():
        k = kpis()
        with_att = scalar(select(func.count()).select_from(Student).where(Student.attendance.isnot(None)))
        return {"counts": {"students": k["students"], "schedule": k["papers"], "rooms": k["rooms"], "attendance": with_att},
                "required": importer.REQUIRED, "optional": {key: list(v) for key, v in importer.OPTIONAL.items()},
                "labels": importer.LABELS, "max_mb": MAX_UPLOAD_MB}

    @app.post("/api/upload/<kind>")
    @login_required
    def upload_kind(kind):
        if kind not in importer.REQUIRED:
            abort(404)
        f = request.files.get("file")
        if not f or not f.filename:
            return api_error("Choose a CSV or Excel file to upload.")
        res = importer.import_file(f.stream, f.filename, kind)
        return res.to_dict(), (200 if res.ok else 422)

    @app.get("/api/upload/template/<kind>.csv")
    @login_required
    def upload_template(kind):
        if kind not in importer.REQUIRED:
            abort(404)
        return send_file(io.BytesIO(importer.template_csv(kind).encode()), mimetype="text/csv",
                         as_attachment=True, download_name=f"{kind}_template.csv")

    @app.post("/api/sample-data")
    @login_required
    def load_sample():
        from make_sample_data import build_dataset
        data = build_dataset()
        stored = {}
        for kind in ("students", "schedule", "rooms"):
            res = importer.import_dataframe(data[kind], kind)
            if not res.ok:
                return api_error(res.summary, 422)
            stored[kind] = res.stored
        return {"stored": stored, "message": f"Sample dataset loaded: {stored['students']:,} students, "
                                             f"{stored['schedule']} papers, {stored['rooms']} rooms."}

    @app.post("/api/data/clear")
    @login_required
    def clear_data():
        if (request.get_json(silent=True) or {}).get("confirm") is not True:
            return api_error("Confirm that all data should be deleted.")
        try:
            for model in (Allocation, Run, Schedule, Student, RoomModel):
                db.session.execute(delete(model))
            database.mark_data_changed()
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return {"message": "All students, schedule, rooms, plans and run logs were deleted."}

    # ---------------- Records ----------------------------------------------- #
    @app.get("/api/records/<tab>")
    @login_required
    def records(tab):
        if tab not in ("students", "schedule", "rooms"):
            abort(404)
        q = request.args.get("q", "").strip()
        page = max(request.args.get("page", 1, type=int), 1)
        per_page = min(max(request.args.get("per_page", 50, type=int), 10), 200)
        args = request.args
        if tab == "students":
            stmt = select(Student)
            if q:
                stmt = stmt.where(or_(Student.roll_no.contains(q), Student.name.contains(q)))
            if args.get("branch"):
                stmt = stmt.where(Student.branch == args["branch"])
            if args.get("semester"):
                stmt = stmt.where(Student.semester == int(args["semester"]))
            stmt = stmt.order_by(Student.roll_no)
        elif tab == "schedule":
            cand = (select(func.count()).select_from(Student).where(class_join())
                    .correlate(Schedule).scalar_subquery().label("candidates"))
            stmt = select(Schedule, cand)
            if q:
                stmt = stmt.where(or_(Schedule.subject_code.contains(q), Schedule.subject_name.contains(q)))
            for col in ("exam_date", "shift", "branch"):
                if args.get(col):
                    stmt = stmt.where(getattr(Schedule, col) == args[col])
            stmt = stmt.order_by(Schedule.exam_date, shift_order(Schedule.shift), Schedule.subject_code)
        else:
            stmt = select(RoomModel)
            if q:
                stmt = stmt.where(RoomModel.room_no.contains(q))
            if args.get("block"):
                stmt = stmt.where(RoomModel.block == args["block"])
            stmt = stmt.order_by(RoomModel.priority, RoomModel.room_no)
        total = scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        pages = max(ceil(total / per_page), 1)
        page = min(page, pages)
        res = db.session.execute(stmt.limit(per_page).offset((page - 1) * per_page)).all()
        if tab == "schedule":
            items = [r[0].to_dict() | {"candidates": r[1]} for r in res]
        else:
            items = [r[0].to_dict() for r in res]
        opts = {
            "branches": sorted({b for (b,) in db.session.execute(select(Student.branch).distinct())}
                               | {b for (b,) in db.session.execute(select(Schedule.branch).distinct())}),
            "semesters": [s for (s,) in db.session.execute(select(Student.semester).distinct().order_by(Student.semester))],
            "dates": [d for (d,) in db.session.execute(select(Schedule.exam_date).distinct().order_by(Schedule.exam_date))],
            "shifts": sorted({s for (s,) in db.session.execute(select(Schedule.shift).distinct())},
                             key=lambda s: {"Morning": 0, "Evening": 1}.get(s, 2)),
            "blocks": [b for (b,) in db.session.execute(select(RoomModel.block).distinct().order_by(RoomModel.block))],
        }
        k = kpis()
        return {"tab": tab, "items": items, "total": total, "page": page, "pages": pages, "per_page": per_page,
                "opts": opts, "counts": {"students": k["students"], "schedule": k["papers"], "rooms": k["rooms"]}}

    # ---------------- Seating plan ------------------------------------------ #
    @app.get("/api/plan/<exam_date>/<shift>")
    @login_required
    def plan(exam_date, shift):
        session_or_404(exam_date, shift)
        sess = next((s for s in list_sessions() if s["exam_date"] == exam_date and s["shift"] == shift), None)
        return payload_json(session_payload(exam_date, shift)) | {
            "session": sess, "strategies": STRATEGIES, "exam_types": exam_documents.EXAM_TYPES,
        }

    # ---------------- Strategy comparison ----------------------------------- #
    @app.get("/api/compare/<exam_date>/<shift>")
    @login_required
    def compare(exam_date, shift):
        session_or_404(exam_date, shift)
        settings = database.get_settings()
        candidates, rooms = load_candidates(exam_date, shift, settings), load_rooms()
        if not candidates or not rooms:
            return api_error("This session needs candidates and rooms before strategies can be compared.")
        diag = settings["diagonal_rule"]
        results = compare_all(candidates, rooms, diag)
        for s in results:   # median of 5 runs for a stable timing (other metrics are deterministic)
            times = sorted([results[s].metrics["runtime_ms"]] +
                           [allocate(candidates, rooms, s, diag).metrics["runtime_ms"] for _ in range(4)])
            results[s].metrics["runtime_ms"] = times[2]
        room_order = list(dict.fromkeys(p.room_no for p in results[DEFAULT_STRATEGY].placements))
        sel = request.args.get("room") or (room_order[0] if room_order else None)
        by_no = {r.room_no: r for r in rooms}
        preview = None
        if sel in by_no:
            r = by_no[sel]
            preview = {"room": {"room_no": r.room_no, "rows": r.rows, "cols": r.cols, "block": r.block,
                                "layout": format_layout(r.layout), "aisle_adjacent": r.aisle_adjacent,
                                "row_bands": format_layout(r.row_bands), "minimum_colors": minimum_colors(r, diag)},
                       "grids": {s: [{"row": p.row, "col": p.col, "label": p.label, "roll_no": p.roll_no,
                                      "subject_code": p.subject_code} for p in res.placements if p.room_no == sel]
                                 for s, res in results.items()}}
        return {"exam_date": exam_date, "shift": shift, "strategies": STRATEGIES, "settings": settings,
                "debarred": count_debarred(exam_date, shift, settings),
                "order": list(results),
                "metrics": {s: res.metrics for s, res in results.items()},
                "papers": dict(Counter(c.subject_code for c in candidates)),
                "colors": reports.paper_colors({c.subject_code for c in candidates}),
                "room_order": room_order, "preview": preview}

    # ---------------- Reports (login required) ------------------------------ #
    def report_payload(exam_date, shift):
        session_or_404(exam_date, shift)
        p = session_payload(exam_date, shift)
        if not p["rooms"]:
            abort(409, description="Generate a seating plan for this session before downloading reports.")
        room = request.args.get("room")
        if room and room not in {r["room_no"] for r in p["rooms"]}:
            abort(404)
        exam_type = request.args.get("exam_type", "")
        if exam_type and exam_type not in exam_documents.EXAM_TYPES:
            abort(400, description="Select a valid exam type.")
        p["exam_type"] = exam_type
        return p, ([room] if room else None)

    def fname(exam_date, shift, kind, room=None, ext="pdf"):
        return "_".join(["CEMAS", exam_date, shift] + ([room] if room else []) + [kind]).replace(" ", "-") + "." + ext

    @app.get("/api/reports/<exam_date>/<shift>/seating-chart.pdf")
    @login_required
    def report_seating(exam_date, shift):
        p, rooms = report_payload(exam_date, shift)
        return send_file(io.BytesIO(reports.seating_chart_pdf(p, rooms)), mimetype="application/pdf",
                         as_attachment=True,
                         download_name=fname(exam_date, shift, "seating-chart", rooms[0] if rooms else "all-rooms"))

    @app.get("/api/reports/<exam_date>/<shift>/attendance.pdf")
    @login_required
    def report_attendance(exam_date, shift):
        p, rooms = report_payload(exam_date, shift)
        return send_file(io.BytesIO(exam_documents.attendance_pdf(p, rooms)), mimetype="application/pdf",
                         as_attachment=True,
                         download_name=fname(exam_date, shift, "attendance", rooms[0] if rooms else "all-rooms"))

    @app.get("/api/reports/<exam_date>/<shift>/notice-board.pdf")
    @login_required
    def report_notice(exam_date, shift):
        p, _ = report_payload(exam_date, shift)
        return send_file(io.BytesIO(reports.notice_board_pdf(p)), mimetype="application/pdf", as_attachment=True,
                         download_name=fname(exam_date, shift, "notice-board"))

    @app.get("/api/reports/<exam_date>/<shift>/master.xlsx")
    @login_required
    def report_master(exam_date, shift):
        p, _ = report_payload(exam_date, shift)
        return send_file(io.BytesIO(reports.master_workbook(p)),
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                         as_attachment=True, download_name=fname(exam_date, shift, "master-list", ext="xlsx"))


    @app.get("/api/reports/<exam_date>/<shift>/<any('seating-chart',attendance,mapping,distribution,memo):kind>.xlsx")
    @login_required
    def report_workbook(exam_date, shift, kind):
        payload, rooms = report_payload(exam_date, shift)
        data = exam_documents.report_excel(kind, payload, rooms)
        return send_file(io.BytesIO(data), mimetype=XLSX, as_attachment=True,
                         download_name=fname(exam_date, shift, kind, rooms[0] if rooms else None, ext="xlsx"))

    def datesheet_catalog():
        catalog = {"options": [], "removed_options": []}
        for value in db.session.scalars(select(DatesheetOption.value)):
            option = json.loads(value)
            catalog["removed_options" if option.pop("removed", False) else "options"].append(option)
        return catalog

    def save_datesheet_options(options, *, removed=False, replace=True):
        values = {json.dumps(option, sort_keys=True, ensure_ascii=False) for option in options}
        database.upsert(DatesheetOption.__table__, [
            {"key": hashlib.sha256(value.encode()).hexdigest(),
             "value": json.dumps({**json.loads(value), "removed": True}, ensure_ascii=False) if removed else value}
            for value in sorted(values)
        ], ["key"], ["value"] if replace else [])
        db.session.commit()

    @app.get("/api/datesheet")
    @login_required
    def datesheet_options():
        papers = db.session.scalars(select(Schedule).order_by(
            Schedule.exam_date, shift_order(Schedule.shift), Schedule.branch, Schedule.semester)).all()
        return {"papers": [paper.to_dict() for paper in papers], "exam_types": exam_documents.EXAM_TYPES,
                **datesheet_catalog()}

    def parse_datesheet_option(option):
        if not isinstance(option, dict):
            raise ValueError("Enter a datesheet option.")
        field = option.get("field")
        if field == "paper":
            paper, = datesheet_draft([{**option, "exam_date": "2000-01-01", "shift": "Morning"}])
            return {"field": field, "branch": paper.branch, "semester": paper.semester,
                    "subject_code": paper.subject_code, "subject_name": paper.subject_name}
        if field in ("branch", "shift"):
            value = option.get("value")
            limit = 32 if field == "branch" else 16
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
                raise ValueError(f"Enter a {field} of up to {limit} characters.")
            return {"field": field, "value": value.strip()}
        raise ValueError("Choose a branch, shift, or paper.")

    @app.post("/api/datesheet/options")
    @login_required
    def add_datesheet_option():
        try:
            entry = parse_datesheet_option(request.get_json(silent=True))
        except ValueError as error:
            return api_error(str(error))
        save_datesheet_options([entry])
        return datesheet_catalog()

    @app.post("/api/datesheet/options/remove")
    @login_required
    def remove_datesheet_options():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("options"), list) or not body["options"]:
            return api_error("Choose a custom datesheet option to remove.")
        try:
            entries = [parse_datesheet_option(option) for option in body["options"]]
        except ValueError as error:
            return api_error(str(error))
        papers = db.session.scalars(select(Schedule)).all()
        protected = {
            "branch": {p.branch.casefold() for p in papers},
            "shift": {"morning", "evening"} | {p.shift.casefold() for p in papers},
            "paper": {(p.branch.casefold(), p.semester, p.subject_code.casefold(), p.subject_name.casefold()) for p in papers},
        }
        for entry in entries:
            field = entry["field"]
            key = (entry["branch"].casefold(), entry["semester"], entry["subject_code"].casefold(),
                   entry["subject_name"].casefold()) if field == "paper" else entry["value"].casefold()
            if key in protected[field]:
                return api_error("Only custom options can be removed.", 409)
        save_datesheet_options(entries, removed=True)
        return datesheet_catalog()

    @app.post("/api/datesheet/schedule")
    @login_required
    def save_draft_to_schedule():
        form = request.get_json(silent=True)
        try:
            papers = datesheet_draft(form.get("rows") if isinstance(form, dict) else None)
        except ValueError as error:
            return api_error(str(error))

        clean, result = importer.validate(DataFrame([vars(paper) for paper in papers]), "schedule")
        if result.duplicates:
            return api_error("Two draft rows share the same date, shift, branch and semester after normalization.")
        if not result.ok or len(clean) != len(papers):
            return api_error("Check all draft rows for valid dates and required paper details.")
        for field, limit in (("shift", 16), ("branch", 32), ("subject_code", 32)):
            if clean[field].str.len().gt(limit).any():
                return api_error(f"{field.replace('_', ' ').capitalize()} must fit in {limit} characters.")

        result.stored = importer.store(clean, "schedule", result)
        return result.to_dict()

    @app.post("/api/datesheet/<any(pdf,xlsx):format>")
    @login_required
    def datesheet_download(format):
        form = request.get_json(silent=True)
        if not isinstance(form, dict) or form.get("exam_type") not in exam_documents.EXAM_TYPES:
            return api_error("Select an exam type.")
        timings = form.get("timings", {})
        if not isinstance(timings, dict) or any(not isinstance(t, str) or len(t) > 48 for t in timings.values()):
            return api_error("Enter a time range of up to 48 characters for each shift.")
        if "rows" in form:
            try:
                papers = datesheet_draft(form["rows"])
            except ValueError as error:
                return api_error(str(error))
        else:
            ids = form.get("ids")
            if not isinstance(ids, list) or not ids or any(type(i) is not int or i < 1 for i in ids):
                return api_error("Select at least one scheduled paper.")
            papers = db.session.scalars(select(Schedule).where(Schedule.id.in_(set(ids)))).all()
            if len(papers) != len(set(ids)):
                return api_error("The schedule changed. Refresh the selection and try again.", 409)
        exam_type = form["exam_type"]
        render = exam_documents.datesheet_pdf if format == "pdf" else exam_documents.datesheet_excel
        document = render(exam_type, papers, timings)
        if "rows" in form:
            save_datesheet_options([entry for paper in papers for entry in (
                {"field": "shift", "value": paper.shift},
                {"field": "branch", "value": paper.branch},
                {"field": "paper", "branch": paper.branch, "semester": paper.semester,
                 "subject_code": paper.subject_code, "subject_name": paper.subject_name},
            )], replace=False)
        return send_file(io.BytesIO(document), mimetype="application/pdf" if format == "pdf" else XLSX,
                         as_attachment=True, download_name=f"CEMAS_{exam_type.replace(' ', '-')}_Datesheet.{format}")

    @app.get("/api/reports/<exam_date>/<shift>/<any(mapping,distribution,memo):kind>.pdf")
    @login_required
    def report_exam_cell(exam_date, shift, kind):
        payload, rooms = report_payload(exam_date, shift)
        if kind == "memo":
            pdf = exam_documents.room_memo_pdf(payload, rooms)
        else:
            make_pdf = {"mapping": exam_documents.mapping_pdf, "distribution": exam_documents.distribution_pdf}[kind]
            pdf = make_pdf(payload)
        return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
                         download_name=fname(exam_date, shift, kind, rooms[0] if kind == "memo" and rooms else None))

    # ---------------- Room Designer (public simulation, admin save) ---------- #
    DESIGN_MAX_CANDIDATES, DESIGN_MAX_ROOMS, DESIGN_MAX_SIDE = 5000, 60, 40

    def _design_room(data, room_no="DESIGN", priority=1, block=""):
        try:
            rows = int(data.get("rows", 0))
            layout = parse_layout(data.get("layout") or "")
            cols = sum(layout) if layout else int(data.get("cols", 0))
        except (TypeError, ValueError) as exc:
            raise ValueError(str(exc) if "layout" in str(exc) else "Rows and columns must be whole numbers.")
        if not (1 <= rows <= DESIGN_MAX_SIDE and 1 <= cols <= DESIGN_MAX_SIDE):
            raise ValueError(f"Rows and columns must each be between 1 and {DESIGN_MAX_SIDE}.")
        bands = parse_row_bands(data.get("row_bands"), rows)
        return Room(room_no, rows, cols, priority, block, layout, bool(data.get("aisle_adjacent", True)), bands)

    @app.post("/api/designer/simulate")
    def designer_simulate():
        """Seat made-up papers in identical rooms of one layout and compare all strategies (nothing is saved)."""
        data = request.get_json(silent=True) or {}
        try:
            template = _design_room(data)
        except ValueError as exc:
            return api_error(str(exc))
        papers = []
        for p in data.get("papers") or []:
            code = str(p.get("code", "")).strip().upper()[:16]
            try:
                count = int(p.get("count", 0))
            except (TypeError, ValueError):
                count = 0
            if code and count > 0:
                papers.append((code, count))
        if not papers:
            return api_error("Add at least one paper with a number of students.")
        if len({c for c, _ in papers}) != len(papers):
            return api_error("Each paper code must be different.")
        total = sum(n for _, n in papers)
        if total > DESIGN_MAX_CANDIDATES:
            return api_error(f"The designer handles up to {DESIGN_MAX_CANDIDATES:,} students at a time.")
        diagonal = bool(data.get("diagonal", True))
        candidates = [Candidate(f"{code}-{i + 1:03d}", code) for code, n in papers for i in range(n)]
        min_rooms = -(-total // template.capacity)                                   # just enough seats
        rooms_edge = fewest_rooms(candidates, template, False, DESIGN_MAX_ROOMS)      # 0 side/front-back pairs
        rooms_diag = fewest_rooms(candidates, template, True, DESIGN_MAX_ROOMS) if diagonal else rooms_edge
        auto_rooms = (rooms_diag if diagonal else rooms_edge) or rooms_edge or min_rooms
        n_rooms = data.get("rooms") or auto_rooms
        try:
            n_rooms = int(n_rooms)
        except (TypeError, ValueError):
            n_rooms = auto_rooms
        n_rooms = max(1, min(n_rooms, DESIGN_MAX_ROOMS))
        rooms = [Room(f"Room {i + 1}", template.rows, template.cols, i + 1, "", template.layout,
                      template.aisle_adjacent, template.row_bands) for i in range(n_rooms)]
        results = compare_all(candidates, rooms, diagonal)
        return {
            "seats_total": template.capacity * n_rooms, "students": total,
            "room": {"rows": template.rows, "cols": template.cols, "layout": format_layout(template.layout),
                     "aisle_adjacent": template.aisle_adjacent, "capacity": template.capacity,
                     "label": template.layout_label, "minimum_colors": minimum_colors(template, diagonal),
                     "row_bands": format_layout(template.row_bands)}, "diagonal": diagonal,
            "rooms": [r.room_no for r in rooms], "suggested_rooms": auto_rooms, "min_rooms": min_rooms,
            "rooms_conflict_free": {"edge": rooms_edge, "diagonal": rooms_diag},
            "papers_needed": minimum_colors(template, diagonal),
            "order": list(results), "strategies": STRATEGIES,
            "metrics": {s: r.metrics for s, r in results.items()},
            "colors": reports.paper_colors({c for c, _ in papers}),
            "placements": {s: [{"room": p.room_no, "row": p.row, "col": p.col, "label": p.label,
                                "roll_no": p.roll_no, "subject_code": p.subject_code} for p in r.placements]
                           for s, r in results.items()},
            "unallocated": {s: len(r.unallocated) for s, r in results.items()},
        }

    @app.post("/api/designer/color-pattern")
    @login_required
    def designer_color_pattern():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("room_no"), str):
            return api_error("Choose a room.")
        stored = db.session.get(RoomModel, data["room_no"])
        if stored is None:
            abort(404)
        room = to_room(stored)
        diagonal = database.get_settings()["diagonal_rule"]
        target = data.get("colors")
        if target is not None and type(target) is not int:
            return api_error("Enter a whole number of colors.")
        try:
            pattern = room_color_pattern(room, diagonal, target)
        except ValueError as error:
            return api_error(str(error))
        seats = [{"row": row, "col": col, "subject_code": f"Color {color + 1}", "roll_no": ""}
                 for (row, col), color in pattern.items()]
        return {"minimum_colors": minimum_colors(room, diagonal), "colors_used": len(set(pattern.values())),
                "conflicts": verify_room_coloring(room, diagonal, pattern), "seats": seats,
                "colors": reports.paper_colors({seat["subject_code"] for seat in seats})}

    @app.post("/api/designer/save-room")
    @login_required
    def designer_save_room():
        data = request.get_json(silent=True) or {}
        room_no = str(data.get("room_no", "")).strip().upper()
        if not room_no or len(room_no) > 32:
            return api_error("Enter a room number (up to 32 characters).")
        try:
            room = _design_room(data, room_no, int(data.get("priority") or 1), str(data.get("block", "")).strip().upper()[:16])
        except ValueError as exc:
            return api_error(str(exc))
        existed = db.session.get(RoomModel, room_no) is not None
        database.upsert(RoomModel.__table__, [{
            "room_no": room.room_no, "block": room.block, "n_rows": room.rows, "n_cols": room.cols,
            "priority": room.priority, "layout": format_layout(room.layout), "aisle_adjacent": room.aisle_adjacent,
            "row_bands": format_layout(room.row_bands),
        }], ["room_no"], ["block", "n_rows", "n_cols", "priority", "layout", "aisle_adjacent", "row_bands"] if "row_bands" in data else
            ["block", "n_rows", "n_cols", "priority", "layout", "aisle_adjacent"])
        database.mark_data_changed()
        db.session.commit()
        return {"message": f"Room {room_no} {'updated' if existed else 'saved'}: {room.rows} rows, "
                           f"{room.layout_label}, {room.capacity} seats.", "room": db.session.get(RoomModel, room_no).to_dict()}

    def room_layout_request(data):
        room_nos = data.get("room_nos") if isinstance(data, dict) else None
        if not isinstance(room_nos, list) or not room_nos or any(
            not isinstance(number, str) or not number.strip() or len(number.strip()) > 32 for number in room_nos
        ):
            raise ValueError("Provide at least one room number of up to 32 characters.")
        layout = data.get("layout", "")
        if not isinstance(layout, str) or len(layout) > 64:
            raise ValueError("Enter a bench layout of up to 64 characters.")
        if type(data.get("rows")) is not int or (not layout.strip() and type(data.get("cols")) is not int):
            raise ValueError("Rows and columns must be whole numbers.")
        if type(data.get("aisle_adjacent", True)) is not bool:
            raise ValueError("Choose whether students across an aisle count as neighbours.")
        return [number.strip().upper() for number in room_nos], _design_room(data)

    @app.post("/api/designer/create-rooms")
    @login_required
    def designer_create_rooms():
        data = request.get_json(silent=True)
        try:
            numbers, template = room_layout_request(data)
        except ValueError as exc:
            return api_error(str(exc))
        if len(set(numbers)) != len(numbers):
            return api_error("Each new room number must be different.")
        if any(len(number) > 32 for number in numbers):
            return api_error("Room numbers must fit in 32 characters.")
        block, priority = data.get("block", ""), data.get("priority", 1)
        if not isinstance(block, str) or len(block.strip().upper()) > 16:
            return api_error("Enter a block of up to 16 characters.")
        if type(priority) is not int or not 1 <= priority <= 2_147_483_647:
            return api_error("Enter a positive whole number for room priority.")
        existing = db.session.scalars(select(RoomModel.room_no)
                                      .where(func.upper(RoomModel.room_no).in_(numbers))).all()
        if existing:
            return api_error(f"These rooms already exist: {', '.join(sorted(existing))}. Use Edit room to change them.", 409)
        layout = format_layout(template.layout)
        db.session.add_all(RoomModel(room_no=number, block=block.strip().upper(), priority=priority,
                                    rows=template.rows, cols=template.cols, layout=layout,
                                    aisle_adjacent=template.aisle_adjacent, row_bands=format_layout(template.row_bands)) for number in numbers)
        try:
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            return api_error("A room number already exists. Refresh the room list and try again.", 409)
        database.mark_data_changed()
        db.session.commit()
        count = len(numbers)
        return {"message": f"Added {count} {'room' if count == 1 else 'rooms'}.", "room_nos": numbers}, 201

    @app.post("/api/designer/apply-layout")
    @login_required
    def designer_apply_layout():
        data = request.get_json(silent=True)
        try:
            numbers, template = room_layout_request(data)
        except ValueError as exc:
            return api_error(str(exc))

        targets = set(numbers)
        rooms = db.session.scalars(select(RoomModel).where(RoomModel.room_no.in_(targets))
                                   .order_by(RoomModel.room_no).with_for_update()).all()
        missing = targets - {room.room_no.upper() for room in rooms}
        if missing:
            return api_error(f"Rooms no longer in the room list: {', '.join(sorted(missing))}.", 409)

        changed = 0
        for room in rooms:
            bands = format_layout(template.row_bands) if "row_bands" in data else room.row_bands
            shape = (template.rows, template.cols, format_layout(template.layout), template.aisle_adjacent, bands)
            if (room.rows, room.cols, room.layout, room.aisle_adjacent, room.row_bands) != shape:
                room.rows, room.cols, room.layout, room.aisle_adjacent, room.row_bands = shape
                changed += 1
        if changed:
            database.mark_data_changed()
        db.session.commit()
        message = f"Layout updated for {changed} {'room' if changed == 1 else 'rooms'}."
        if not changed:
            message = "The selected rooms already use this layout."
        return {"message": message, "updated": changed}

    # ---------------- Examination rules ------------------------------------- #
    @app.get("/api/settings")
    @login_required
    def get_settings_api():
        return database.get_settings()

    @app.post("/api/settings")
    @login_required
    def save_settings_api():
        try:
            return database.save_settings(request.get_json(silent=True) or {})
        except (ValueError, TypeError) as exc:
            return api_error(str(exc) or "Invalid setting.")

    # ---------------- Attendance eligibility -------------------------------- #
    def eligibility_query(settings, status, branch, semester, q):
        stmt = select(Student)
        if status == "debarred":
            stmt = stmt.where(debarred_clause(settings))
        elif status == "eligible":
            stmt = stmt.where(attendance_qualified(settings))
        elif status == "missing":
            stmt = stmt.where(Student.attendance.is_(None))
        if branch:
            stmt = stmt.where(Student.branch == branch)
        if semester:
            stmt = stmt.where(Student.semester == int(semester))
        if q:
            stmt = stmt.where(or_(Student.roll_no.contains(q), Student.name.contains(q)))
        return stmt

    @app.get("/api/eligibility")
    @login_required
    def eligibility():
        settings = database.get_settings()
        summary = db.session.execute(
            select(Student.branch, Student.semester, func.count().label("total"),
                   func.coalesce(func.sum(case((attendance_qualified(settings), 1), else_=0)), 0).label("eligible"),
                   func.coalesce(func.sum(case((debarred_clause(settings), 1), else_=0)), 0).label("debarred"),
                   func.coalesce(func.sum(case((Student.attendance.is_(None), 1), else_=0)), 0).label("missing"),
                   func.sum(case((and_(Student.attendance.is_(None), Student.attendance_override.is_(False)), 1),
                                 else_=0)).label("missing_without_override"),
                   func.avg(Student.attendance).label("average"))
            .group_by(Student.branch, Student.semester).order_by(Student.branch, Student.semester)).all()
        args = request.args
        status = args.get("status", "debarred")
        page = max(args.get("page", 1, type=int), 1)
        per_page = 15
        stmt = eligibility_query(settings, status, args.get("branch"), args.get("semester", type=int), args.get("q", "").strip())
        total = scalar(select(func.count()).select_from(stmt.subquery()))
        pages = max(ceil(total / per_page), 1)
        page = min(page, pages)
        items = db.session.scalars(stmt.order_by(Student.attendance, Student.roll_no)
                                   .limit(per_page).offset((page - 1) * per_page)).all()
        classes = [{"branch": r.branch, "semester": r.semester, "year": year_of(r.semester), "total": r.total,
                    "eligible": int(r.eligible), "debarred": int(r.debarred), "missing": int(r.missing),
                    "eligible_for_seating": r.total if not settings["attendance_rule"] else r.eligible + r.missing_without_override,
                    "average": round(r.average, 1) if r.average is not None else None} for r in summary]
        totals = {k: sum(c[k] for c in classes) for k in ("total", "eligible", "debarred", "missing")}
        return {"settings": settings, "classes": classes, "totals": totals, "status": status,
                "items": [i.to_dict() for i in items], "total": total, "page": page, "pages": pages,
                "per_page": per_page}

    @app.post("/api/eligibility/<roll_no>/allowance")
    @login_required
    def eligibility_allowance(roll_no):
        form = request.get_json(silent=True)
        if not isinstance(form, dict) or type(form.get("allowed")) is not bool:
            return api_error("Choose whether to allow the student.")
        student = db.session.get(Student, roll_no, with_for_update=True)
        if student is None:
            abort(404)
        if student.attendance_override != form["allowed"]:
            student.attendance_override = form["allowed"]
            database.mark_data_changed()
            db.session.commit()
        return {"student": student.to_dict()}

    def eligibility_rows(settings, status):
        stmt = eligibility_query(settings, status, request.args.get("branch"),
                                 request.args.get("semester", type=int), request.args.get("q", "").strip())
        rows = db.session.scalars(stmt.order_by(Student.branch, Student.semester, Student.roll_no)).all()
        return [r.to_dict() for r in rows]

    @app.get("/api/eligibility/<any(debarred,eligible):status>.csv")
    @login_required
    def eligibility_csv(status):
        settings = database.get_settings()
        columns = ["roll_no", "name", "branch", "semester", "year", "section", "attendance"]
        if status == "eligible":
            columns.append("attendance_override")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows([r[col] for col in columns] for r in eligibility_rows(settings, status))
        label = "detained" if status == "debarred" else "eligible"
        return send_file(io.BytesIO(stream.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                         as_attachment=True, download_name=f"CEMAS_{label}_students.csv")

    @app.get("/api/eligibility/<any(debarred,eligible):status>.pdf")
    @login_required
    def eligibility_pdf(status):
        settings = database.get_settings()
        label = "detained" if status == "debarred" else "eligible"
        pdf = reports.debarred_pdf(eligibility_rows(settings, status), settings["attendance_cutoff"],
                                  eligible=status == "eligible")
        return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
                         download_name=f"CEMAS_{label}_students.pdf")

    @app.get("/api/eligibility/<any(debarred,eligible):status>.xlsx")
    @login_required
    def eligibility_workbook(status):
        settings = database.get_settings()
        label = "detained" if status == "debarred" else "eligible"
        data = exam_documents.eligibility_excel(eligibility_rows(settings, status), settings["attendance_cutoff"], status)
        return send_file(io.BytesIO(data), mimetype=XLSX, as_attachment=True,
                         download_name=f"CEMAS_{label}_students.xlsx")

    # ---------------- Public student lookup --------------------------------- #
    @app.get("/api/lookup")
    def lookup():
        roll = importer._clean_roll(request.args.get("roll_no", ""))
        if not roll:
            return api_error("Enter a roll number.")
        student = db.session.get(Student, roll)
        if not student:
            return {"student": None, "papers": []}
        rows = db.session.execute(
            select(Schedule.exam_date, Schedule.shift, Schedule.subject_code, Schedule.subject_name,
                   Allocation.room_no, Allocation.seat_label, Allocation.seat_row, Allocation.seat_col,
                   RoomModel.block, RoomModel.rows, RoomModel.cols, RoomModel.layout)
            .select_from(Schedule)
            .outerjoin(Allocation, and_(Allocation.exam_date == Schedule.exam_date,
                                        Allocation.shift == Schedule.shift, Allocation.roll_no == roll))
            .outerjoin(RoomModel, RoomModel.room_no == Allocation.room_no)
            .where(Schedule.branch == student.branch, Schedule.semester == student.semester)
            .order_by(Schedule.exam_date, shift_order(Schedule.shift))
        ).mappings().all()
        settings = database.get_settings()
        debarred = bool(settings["attendance_rule"] and not student.attendance_override and student.attendance is not None
                        and student.attendance < settings["attendance_cutoff"])
        return {"student": student.to_dict(), "papers": [dict(r) for r in rows],
                "eligibility": {"debarred": debarred, "attendance": student.attendance,
                                "cutoff": settings["attendance_cutoff"] if settings["attendance_rule"] else None}}

    @app.get("/api/health")
    def health():
        db.session.execute(select(1))
        return {"status": "ok", "database": database.dialect()}


# --------------------------------------------------------------------------- #
# Serve the built React app (frontend/dist) with client-side routing fallback
# --------------------------------------------------------------------------- #
def register_frontend(app: Flask) -> None:
    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def spa(path):
        if path.startswith("api/"):
            abort(404)
        if not FRONTEND_DIST.exists():
            return ("<h1>CEMAS API is running</h1><p>The React app is not built yet. In another terminal run "
                    "<code>cd frontend &amp;&amp; npm install &amp;&amp; npm run dev</code> and open "
                    "<a href='http://localhost:5173'>http://localhost:5173</a>, or run <code>npm run build</code> "
                    "to serve it from here.</p>"), 200
        target = FRONTEND_DIST / path
        if path and target.is_file() and FRONTEND_DIST in target.resolve().parents:
            return send_from_directory(FRONTEND_DIST, path)
        return send_from_directory(FRONTEND_DIST, "index.html")


if __name__ == "__main__":
    app = create_app()
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
