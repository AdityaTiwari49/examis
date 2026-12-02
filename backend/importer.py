"""
importer.py — CSV / Excel ingestion (SQLAlchemy edition) and validation (Algorithm 4.1 of the report).

Pipeline for every upload:
    read (CSV or .xlsx) -> normalise headers -> check mandatory columns
    -> drop rows with empty mandatory values -> type/format cleaning
    -> de-duplicate on natural key -> validate values -> UPSERT by natural key
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Union

import pandas as pd


REQUIRED: Dict[str, List[str]] = {
    "students": ["roll_no", "name", "branch", "semester"],
    "schedule": ["exam_date", "shift", "subject_code", "subject_name", "branch", "semester"],
    "rooms": ["room_no", "block", "rows"],          # plus cols OR layout (checked below)
    "attendance": ["roll_no", "attendance"],
}
OPTIONAL: Dict[str, Dict[str, object]] = {
    "students": {"section": "", "attendance": ""},
    "attendance": {"name": "", "branch": "", "semester": "", "section": ""},
    "schedule": {},
    "rooms": {"cols": "", "priority": 1, "layout": "", "aisle_neighbours": "yes"},
}
NATURAL_KEY: Dict[str, List[str]] = {
    "students": ["roll_no"],
    "attendance": ["roll_no"],
    "schedule": ["exam_date", "shift", "branch", "semester"],
    "rooms": ["room_no"],
}
LABELS = {"students": "Students", "schedule": "Examination schedule", "rooms": "Rooms",
          "attendance": "Attendance"}

# Tolerated header spellings -> canonical column
ALIASES = {
    "roll": "roll_no", "rollno": "roll_no", "roll_number": "roll_no", "university_roll_no": "roll_no",
    "student_name": "name", "full_name": "name",
    "sem": "semester", "semester_no": "semester",
    "sec": "section",
    "attendance_pct": "attendance", "attendance_percentage": "attendance", "attendance_percent": "attendance",
    "att": "attendance", "att_pct": "attendance", "percentage": "attendance", "overall_attendance": "attendance",
    "total_attendance": "attendance", "attendance_": "attendance",
    "date": "exam_date", "examdate": "exam_date", "exam_day": "exam_date",
    "session": "shift", "slot": "shift",
    "code": "subject_code", "paper_code": "subject_code", "course_code": "subject_code", "subjectcode": "subject_code",
    "subject": "subject_name", "paper_name": "subject_name", "course_name": "subject_name", "subjectname": "subject_name",
    "room": "room_no", "room_number": "room_no", "roomno": "room_no", "hall": "room_no",
    "building": "block",
    "no_of_rows": "rows", "num_rows": "rows", "row_count": "rows",
    "no_of_cols": "cols", "num_cols": "cols", "columns": "cols", "col_count": "cols", "no_of_columns": "cols",
    "bench_layout": "layout", "benches": "layout", "seating_layout": "layout", "pattern": "layout",
    "aisle_adjacent": "aisle_neighbours", "aisle_neighbors": "aisle_neighbours", "across_aisle": "aisle_neighbours",
}

SHIFT_ALIASES = {
    "morning": "Morning", "m": "Morning", "fn": "Morning", "forenoon": "Morning", "am": "Morning",
    "shift 1": "Morning", "shift1": "Morning", "first": "Morning", "i": "Morning",
    "evening": "Evening", "e": "Evening", "an": "Evening", "afternoon": "Evening", "pm": "Evening",
    "shift 2": "Evening", "shift2": "Evening", "second": "Evening", "ii": "Evening",
}
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y",
                "%d %B %Y", "%b %d, %Y", "%Y-%m-%d %H:%M:%S", "%d-%m-%y", "%d/%m/%y"]


@dataclass
class ImportResult:
    kind: str
    ok: bool = True
    stored: int = 0
    read_rows: int = 0
    dropped_missing: int = 0
    dropped_invalid: int = 0
    duplicates: int = 0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def fail(self, msg: str) -> "ImportResult":
        self.ok = False
        self.errors.append(msg)
        return self

    def to_dict(self) -> dict:
        return {"kind": self.kind, "ok": self.ok, "stored": self.stored, "read_rows": self.read_rows,
                "dropped_missing": self.dropped_missing, "dropped_invalid": self.dropped_invalid,
                "duplicates": self.duplicates, "errors": self.errors, "warnings": self.warnings,
                "summary": self.summary}

    @property
    def summary(self) -> str:
        if not self.ok:
            return f"{LABELS[self.kind]} upload rejected: " + "; ".join(self.errors)
        parts = [f"{self.stored} {LABELS[self.kind].lower()} record(s) imported"]
        if self.duplicates:
            parts.append(f"{self.duplicates} duplicate row(s) merged")
        if self.dropped_missing:
            parts.append(f"{self.dropped_missing} row(s) with missing mandatory values skipped")
        if self.dropped_invalid:
            parts.append(f"{self.dropped_invalid} row(s) with invalid values skipped")
        return ", ".join(parts) + "."


# --------------------------------------------------------------------------- #
# Reading & normalising
# --------------------------------------------------------------------------- #
def normalise_header(col: object) -> str:
    c = str(col).strip().lower()
    c = re.sub(r"[\s\-/]+", "_", c)
    c = re.sub(r"[^\w]", "", c).strip("_")
    return ALIASES.get(c, c)


def read_table(source: Union[str, Path, io.IOBase, bytes], filename: Optional[str] = None) -> pd.DataFrame:
    """Read CSV or Excel into an all-string DataFrame."""
    if filename is None and isinstance(source, (str, Path)):
        filename = str(source)
    name = (filename or "").lower().strip()
    if isinstance(source, bytes):
        source = io.BytesIO(source)
    if name.endswith(".csv"):
        return pd.read_csv(source, dtype=str, keep_default_na=False, skipinitialspace=True,
                           encoding="utf-8-sig")
    if name.endswith((".xlsx", ".xlsm")):
        return pd.read_excel(source, dtype=str, engine="openpyxl", keep_default_na=False)
    raise ValueError("Unsupported file type. Please upload a .csv or .xlsx file.")


def _clean_text(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() in {"nan", "none", "null", "nat"} else s


def _clean_roll(v) -> str:
    s = _clean_text(v).replace(" ", "")
    if re.fullmatch(r"\d+\.0+", s):          # Excel numeric 2402300100001.0
        s = s.split(".")[0]
    if re.fullmatch(r"\d+(\.\d+)?[eE]\+\d+", s):   # scientific notation from Excel
        s = str(int(float(s)))
    return s.upper()


def _to_int(v) -> Optional[int]:
    s = _clean_text(v).lower()
    if not s:
        return None
    s = re.sub(r"^(sem(ester)?|s)\s*", "", s).strip()
    if s in ROMAN:
        return ROMAN[s]
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f.is_integer() else None


def parse_attendance_column(col: pd.Series) -> pd.Series:
    """'82', '82%', '82.5 %' -> 82.0; a column written as fractions (all values <= 1, e.g. 0.82) is scaled to %."""
    def one(v):
        t = _clean_text(v).replace("%", "").strip()
        if not t:
            return None
        try:
            return float(t)
        except ValueError:
            return float("nan")
    vals = col.map(one)
    known = vals.dropna()
    known = known[known == known]                       # drop NaN (unreadable)
    if len(known) and (known <= 1).all() and (known < 1).any():
        vals = vals.map(lambda x: x * 100 if x is not None and x == x else x)
    return vals


def _to_bool(v):
    s = _clean_text(v).lower()
    if s in {"", "yes", "y", "true", "t", "1"}:
        return True
    if s in {"no", "n", "false", "f", "0"}:
        return False
    return None


def normalise_date(v) -> Optional[str]:
    s = _clean_text(v)
    if not s:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    if re.fullmatch(r"\d{5}(\.0+)?", s):     # Excel serial date
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(float(s)))).date().isoformat()
    return None


def normalise_shift(v) -> str:
    s = _clean_text(v)
    return SHIFT_ALIASES.get(s.lower(), s.title())


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate(df: pd.DataFrame, kind: str) -> tuple[pd.DataFrame, ImportResult]:
    res = ImportResult(kind=kind, read_rows=len(df))
    if kind not in REQUIRED:
        return df, res.fail(f"Unknown data type '{kind}'")
    df = df.copy()
    df.columns = [normalise_header(c) for c in df.columns]
    df = df.loc[:, ~pd.Index(df.columns).duplicated()]
    missing = [c for c in REQUIRED[kind] if c not in df.columns]
    if missing:
        return df, res.fail("missing required column(s): " + ", ".join(missing))
    for col, default in OPTIONAL[kind].items():
        if col not in df.columns:
            df[col] = default
    df = df[REQUIRED[kind] + list(OPTIONAL[kind])]
    for col in df.columns:
        df[col] = df[col].map(_clean_text)

    before = len(df)
    df = df[(df[REQUIRED[kind]] != "").all(axis=1)]
    res.dropped_missing = before - len(df)

    invalid_mask = pd.Series(False, index=df.index)
    if kind in ("students", "attendance") and "attendance" in df.columns:
        df["attendance"] = parse_attendance_column(df["attendance"])
        bad_att = df["attendance"].map(lambda x: x is not None and (x != x or x < 0 or x > 100))
        if bad_att.any():
            res.warnings.append(f"{int(bad_att.sum())} row(s) had an attendance that is not a percentage between 0 and 100")
        invalid_mask = invalid_mask | bad_att
    if kind == "attendance":
        df["roll_no"] = df["roll_no"].map(_clean_roll)
        df["branch"] = df["branch"].str.upper().str.replace(r"\s+", "-", regex=True)
        df["section"] = df["section"].str.upper()
        df["semester"] = df["semester"].map(lambda v: _to_int(v) if _clean_text(v) else None)
    if kind == "students":
        df["roll_no"] = df["roll_no"].map(_clean_roll)
        df["branch"] = df["branch"].str.upper().str.replace(r"\s+", "-", regex=True)
        df["section"] = df["section"].str.upper()
        df["semester"] = df["semester"].map(_to_int)
        invalid_mask = invalid_mask | df["semester"].isna() | ~df["semester"].between(1, 10)
    elif kind == "schedule":
        df["exam_date"] = df["exam_date"].map(normalise_date)
        df["shift"] = df["shift"].map(normalise_shift)
        df["subject_code"] = df["subject_code"].str.upper().str.replace(" ", "", regex=False)
        df["branch"] = df["branch"].str.upper().str.replace(r"\s+", "-", regex=True)
        df["semester"] = df["semester"].map(_to_int)
        bad_dates = df["exam_date"].isna()
        if bad_dates.any():
            res.warnings.append(f"{int(bad_dates.sum())} row(s) had unreadable dates (use YYYY-MM-DD)")
        invalid_mask = bad_dates | df["semester"].isna() | ~df["semester"].between(1, 10)
    elif kind == "rooms":
        from allocator import format_layout, parse_layout
        df["room_no"] = df["room_no"].str.upper()
        df["block"] = df["block"].str.upper()
        df["rows"] = df["rows"].map(_to_int)
        df["cols"] = df["cols"].map(_to_int)
        df["priority"] = df["priority"].map(lambda v: _to_int(v) if _clean_text(v) else 1)
        df["aisle_neighbours"] = df["aisle_neighbours"].map(_to_bool)
        layouts, cols, layout_errors = [], [], []
        for room_no, text, c in zip(df["room_no"], df["layout"], df["cols"]):
            try:
                lay = parse_layout(text)
            except ValueError as exc:
                layout_errors.append(f"{room_no}: {exc}")
                lay = ()
            widths = sum(lay) if lay else None
            if widths and c is not None and not pd.isna(c) and int(c) != widths:
                layout_errors.append(f"{room_no}: layout {format_layout(lay)} has {widths} seats per row but cols is {int(c)}")
            layouts.append(format_layout(lay) if lay else "")
            cols.append(widths if widths else c)
        if layout_errors:
            return df, res.fail("invalid layout — " + "; ".join(layout_errors[:5]))
        df["layout"] = layouts
        df["cols"] = cols
        bad = df[(df["rows"].isna()) | (df["cols"].isna()) | (df["rows"] <= 0) | (df["cols"] <= 0)]
        if len(bad):
            names = ", ".join(bad["room_no"].astype(str).head(8))
            return df, res.fail(f"rows and cols must be positive whole numbers — give cols or a layout such as "
                                f"2-3-2 (check room(s): {names})")
        invalid_mask = df["priority"].isna() | df["aisle_neighbours"].isna()

    res.dropped_invalid = int(invalid_mask.sum())
    df = df[~invalid_mask]

    before = len(df)
    df = df.drop_duplicates(subset=NATURAL_KEY[kind], keep="last")
    res.duplicates = before - len(df)

    if df.empty:
        return df, res.fail("no valid rows found after cleaning")
    int_cols = {"students": ["semester"], "schedule": ["semester"], "rooms": ["rows", "cols", "priority"],
                "attendance": []}[kind]
    for c in int_cols:
        df[c] = df[c].astype(int)
    return df.reset_index(drop=True), res


# --------------------------------------------------------------------------- #
# Persisting (UPSERT by natural key via SQLAlchemy — MySQL or SQLite)
# --------------------------------------------------------------------------- #
def _table_and_rows(kind: str, df: pd.DataFrame):
    from models import RoomModel, Schedule, Student
    if kind == "students":
        has_att = df["attendance"].notna().any()
        rows = [{"roll_no": str(r.roll_no), "name": str(r.name), "branch": str(r.branch),
                 "semester": int(r.semester), "section": str(r.section),
                 "attendance": _att(r.attendance)} for r in df.itertuples()]
        updates = ["name", "branch", "semester", "section"] + (["attendance"] if has_att else [])
        return Student.__table__, rows, ["roll_no"], updates
    if kind == "schedule":
        rows = [{"exam_date": str(r.exam_date), "shift": str(r.shift), "subject_code": str(r.subject_code),
                 "subject_name": str(r.subject_name), "branch": str(r.branch), "semester": int(r.semester)}
                for r in df.itertuples()]
        return Schedule.__table__, rows, ["exam_date", "shift", "branch", "semester"], ["subject_code", "subject_name"]
    rows = [{"room_no": str(r.room_no), "block": str(r.block), "n_rows": int(r.rows), "n_cols": int(r.cols),
             "priority": int(r.priority), "layout": str(r.layout), "aisle_adjacent": bool(r.aisle_neighbours)}
            for r in df.itertuples()]
    return RoomModel.__table__, rows, ["room_no"], ["block", "n_rows", "n_cols", "priority", "layout", "aisle_adjacent"]


def _att(v):
    return None if v is None or v != v else round(float(v), 2)


def store_attendance(df: pd.DataFrame, res: "ImportResult") -> int:
    """
    Attendance sheet: update students.attendance by roll number.
    Rows that also carry name, branch and semester create/refresh the student record;
    other unknown roll numbers are reported and skipped.
    """
    from sqlalchemy import select, update
    from database import mark_data_changed, upsert
    from models import Student, db
    known = set(db.session.scalars(select(Student.roll_no).where(Student.roll_no.in_(list(df["roll_no"])))))
    full = df[(df["name"] != "") & (df["branch"] != "") & df["semester"].notna()]
    new_rows = [{"roll_no": r.roll_no, "name": r.name, "branch": r.branch, "semester": int(r.semester),
                 "section": r.section, "attendance": _att(r.attendance)} for r in full.itertuples()]
    if new_rows:
        upsert(Student.__table__, new_rows, ["roll_no"], ["name", "branch", "semester", "section", "attendance"])
    done = {r["roll_no"] for r in new_rows}
    updated = 0
    for r in df.itertuples():
        if r.roll_no in done or r.roll_no not in known:
            continue
        db.session.execute(update(Student).where(Student.roll_no == r.roll_no).values(attendance=_att(r.attendance)))
        updated += 1
    unknown = [r for r in df["roll_no"] if r not in known and r not in done]
    if unknown:
        res.warnings.append(f"{len(unknown)} roll number(s) are not registered students and were skipped "
                            f"(e.g. {', '.join(unknown[:3])}). Add name, branch and semester columns to register them.")
    mark_data_changed()
    return updated + len(new_rows)


def store(df: pd.DataFrame, kind: str, res: "ImportResult | None" = None) -> int:
    from database import mark_data_changed, upsert
    from models import db
    if kind == "attendance":
        try:
            n = store_attendance(df, res or ImportResult(kind=kind))
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return n
    table, rows, keys, updates = _table_and_rows(kind, df)
    try:
        n = upsert(table, rows, keys, updates)
        mark_data_changed()
        db.session.commit()          # one transaction for the whole file
    except Exception:
        db.session.rollback()
        raise
    return n


def import_dataframe(df: pd.DataFrame, kind: str) -> ImportResult:
    from sqlalchemy.exc import SQLAlchemyError
    clean, res = validate(df, kind)
    if not res.ok:
        return res
    try:
        res.stored = store(clean, kind, res)
    except SQLAlchemyError as exc:   # constraint violations, lost connection, etc.
        return res.fail(f"database error: {getattr(exc, 'orig', exc)}")
    return res


def import_file(source, filename: str, kind: str) -> ImportResult:
    try:
        df = read_table(source, filename)
    except ValueError as exc:
        return ImportResult(kind=kind).fail(str(exc))
    except Exception as exc:  # malformed CSV / corrupt workbook
        return ImportResult(kind=kind).fail(f"could not read file ({exc.__class__.__name__}: {exc})")
    return import_dataframe(df, kind)


def template_csv(kind: str) -> str:
    examples = {
        "students": "roll_no,name,branch,semester,section,attendance\n2519201000001,Aarav Sharma,CSE,3,A,84.5\n",
        "attendance": ("roll_no,name,branch,semester,attendance\n"
                       "2519201000001,Aarav Sharma,CSE,3,84.5\n2519201000002,Kunal Arora,CSE,3,62\n"),
        "schedule": "exam_date,shift,subject_code,subject_name,branch,semester\n2026-12-14,Morning,BCS301,Data Structures,CSE,3\n",
        "rooms": ("room_no,block,rows,cols,priority,layout,aisle_neighbours\n"
                  "A-101,A,8,6,1,,yes\n"
                  "C-SH1,C,12,8,3,3-2-3,no\n"),
    }
    return examples[kind]
