"""
models.py — SQLAlchemy ORM models for CEMAS (MySQL in production, SQLite for tests/demos).

Correctness rules enforced by the database itself:
  * allocations UNIQUE(exam_date, shift, room_no, seat_row, seat_col)  -> no double-booked seat
  * allocations UNIQUE(exam_date, shift, roll_no)                      -> no candidate seated twice
  * schedule    UNIQUE(exam_date, shift, branch, semester)             -> one paper per class per session
  * rooms       CHECK(n_rows > 0 AND n_cols > 0)
  * foreign keys allocations -> students, rooms (ON DELETE CASCADE)

Note: MySQL 8 reserves the word ROWS, so the room grid columns are stored as
n_rows / n_cols while the Python attributes stay `rows` / `cols`.
"""
from __future__ import annotations

from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def year_of(semester) -> int:
    """Semester 1–2 -> 1st year, 3–4 -> 2nd year, …"""
    try:
        return (int(semester) + 1) // 2
    except (TypeError, ValueError):
        return 0


db = SQLAlchemy(model_class=Base)

# VARCHAR lengths are required by MySQL for indexed/primary-key columns.
ROLL_LEN, CODE_LEN, ROOM_LEN = 32, 32, 32


class AdminUser(db.Model):
    __tablename__ = "admin_users"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(db.String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(db.String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.now, nullable=False)


class Student(db.Model):
    __tablename__ = "students"
    roll_no: Mapped[str] = mapped_column(db.String(ROLL_LEN), primary_key=True)
    name: Mapped[str] = mapped_column(db.String(120), nullable=False)
    branch: Mapped[str] = mapped_column(db.String(32), nullable=False)
    semester: Mapped[int] = mapped_column(nullable=False)
    section: Mapped[str] = mapped_column(db.String(8), nullable=False, default="")
    # Overall attendance percentage (0–100); NULL = not uploaded yet (treated as eligible)
    attendance: Mapped[float | None] = mapped_column(db.Float, nullable=True)
    attendance_override: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="0")

    __table_args__ = (
        CheckConstraint("semester BETWEEN 1 AND 10", name="ck_students_semester"),
        Index("ix_students_class", "branch", "semester"),
    )

    def to_dict(self):
        return {"roll_no": self.roll_no, "name": self.name, "branch": self.branch,
                "semester": self.semester, "year": year_of(self.semester), "section": self.section,
                "attendance": self.attendance, "attendance_override": self.attendance_override}


class Schedule(db.Model):
    __tablename__ = "schedule"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    exam_date: Mapped[str] = mapped_column(db.String(10), nullable=False)      # ISO YYYY-MM-DD
    shift: Mapped[str] = mapped_column(db.String(16), nullable=False)
    subject_code: Mapped[str] = mapped_column(db.String(CODE_LEN), nullable=False)
    subject_name: Mapped[str] = mapped_column(db.String(160), nullable=False)
    branch: Mapped[str] = mapped_column(db.String(32), nullable=False)
    semester: Mapped[int] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint("exam_date", "shift", "branch", "semester", name="uq_schedule_class_session"),
        Index("ix_schedule_session", "exam_date", "shift"),
    )

    def to_dict(self):
        return {"id": self.id, "exam_date": self.exam_date, "shift": self.shift,
                "subject_code": self.subject_code, "subject_name": self.subject_name,
                "branch": self.branch, "semester": self.semester}


class RoomModel(db.Model):
    __tablename__ = "rooms"
    room_no: Mapped[str] = mapped_column(db.String(ROOM_LEN), primary_key=True)
    block: Mapped[str] = mapped_column(db.String(16), nullable=False, default="")
    rows: Mapped[int] = mapped_column("n_rows", nullable=False)
    cols: Mapped[int] = mapped_column("n_cols", nullable=False)
    priority: Mapped[int] = mapped_column(nullable=False, default=1)
    # Bench layout of one row, e.g. "2-3-2" (2-seater, aisle, 3-seater, aisle, 2-seater). "" = single seats.
    layout: Mapped[str] = mapped_column(db.String(64), nullable=False, default="", server_default="")
    # Are students across an aisle treated as neighbours?
    aisle_adjacent: Mapped[bool] = mapped_column(db.Boolean, nullable=False, default=True, server_default=db.true())
    row_bands: Mapped[str] = mapped_column(db.String(80), nullable=False, default="", server_default="")

    __table_args__ = (
        CheckConstraint("n_rows > 0 AND n_cols > 0", name="ck_rooms_positive"),
    )

    def to_dict(self):
        return {"room_no": self.room_no, "block": self.block, "rows": self.rows, "cols": self.cols,
                "priority": self.priority, "seats": self.rows * self.cols, "layout": self.layout or "",
                "aisle_adjacent": bool(self.aisle_adjacent), "row_bands": self.row_bands or ""}


class Allocation(db.Model):
    __tablename__ = "allocations"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    exam_date: Mapped[str] = mapped_column(db.String(10), nullable=False)
    shift: Mapped[str] = mapped_column(db.String(16), nullable=False)
    roll_no: Mapped[str] = mapped_column(db.String(ROLL_LEN),
                                         ForeignKey("students.roll_no", ondelete="CASCADE"), nullable=False)
    subject_code: Mapped[str] = mapped_column(db.String(CODE_LEN), nullable=False)
    room_no: Mapped[str] = mapped_column(db.String(ROOM_LEN),
                                         ForeignKey("rooms.room_no", ondelete="CASCADE"), nullable=False)
    seat_row: Mapped[int] = mapped_column(nullable=False)
    seat_col: Mapped[int] = mapped_column(nullable=False)
    seat_label: Mapped[str] = mapped_column(db.String(8), nullable=False)

    __table_args__ = (
        UniqueConstraint("exam_date", "shift", "room_no", "seat_row", "seat_col", name="uq_alloc_seat"),
        UniqueConstraint("exam_date", "shift", "roll_no", name="uq_alloc_candidate"),
        CheckConstraint("seat_row >= 0 AND seat_col >= 0", name="ck_alloc_seat_nonneg"),
        Index("ix_alloc_roll", "roll_no"),
    )


class Run(db.Model):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    exam_date: Mapped[str] = mapped_column(db.String(10), nullable=False)
    shift: Mapped[str] = mapped_column(db.String(16), nullable=False)
    strategy: Mapped[str] = mapped_column(db.String(16), nullable=False)
    candidates: Mapped[int] = mapped_column(nullable=False)
    allocated: Mapped[int] = mapped_column(nullable=False)
    unallocated: Mapped[int] = mapped_column(nullable=False)
    rooms_used: Mapped[int] = mapped_column(nullable=False)
    utilisation: Mapped[float] = mapped_column(nullable=False)
    conflicts: Mapped[int] = mapped_column(nullable=False)
    lateral_conflicts: Mapped[int] = mapped_column(nullable=False)
    runtime_ms: Mapped[float] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.now, nullable=False)
    diagonal: Mapped[bool] = mapped_column(db.Boolean, nullable=False, default=False, server_default=db.false())
    diagonal_conflicts: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    excluded: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")   # debarred by attendance
    cutoff: Mapped[float | None] = mapped_column(db.Float, nullable=True)                 # attendance cut-off used
    papers: Mapped[str] = mapped_column(db.String(255), nullable=False, default="", server_default="")  # batch; "" = all

    def to_dict(self):
        return {"id": self.id, "exam_date": self.exam_date, "shift": self.shift, "strategy": self.strategy,
                "candidates": self.candidates, "allocated": self.allocated, "unallocated": self.unallocated,
                "rooms_used": self.rooms_used, "utilisation": self.utilisation, "conflicts": self.conflicts,
                "lateral_conflicts": self.lateral_conflicts, "runtime_ms": self.runtime_ms,
                "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S"), "diagonal": bool(self.diagonal),
                "diagonal_conflicts": self.diagonal_conflicts, "excluded": self.excluded, "cutoff": self.cutoff,
                "papers": [p for p in (self.papers or "").split(",") if p]}


class AppMeta(db.Model):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(db.String(64), primary_key=True)
    value: Mapped[str] = mapped_column(db.String(255), nullable=False)


class DatesheetOption(db.Model):
    __tablename__ = "datesheet_options"
    key: Mapped[str] = mapped_column(db.String(64), primary_key=True)
    value: Mapped[str] = mapped_column(db.Text, nullable=False)
