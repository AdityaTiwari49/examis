"""
reports.py — printable documents for CEMAS.

    seating_chart_pdf()   landscape A4, one page per room: seat grid coloured by paper,
                          FRONT — INVIGILATOR DESK marker, paper legend with counts
    attendance_pdf()      portrait A4 per room: seat order list with answer-book and
                          signature columns, present/absent summary, two invigilator sign-offs
    notice_board_pdf()    roll-number ranges per room and paper for the notice board
    master_workbook()     Excel: "All Allocations" sheet + one sheet per room

Every function takes the plain `payload` dict built by app.session_payload(),
so the module has no Flask or SQL dependency.
"""
from __future__ import annotations

import colorsys
import io
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Dict, Iterable, List
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

INSTITUTE = "G.L. Bajaj Institute of Technology & Management, Greater Noida"
UNIVERSITY = "Affiliated to Dr. A.P.J. Abdul Kalam Technical University, Lucknow"
SYSTEM_NAME = "CEMAS — Centralized Examination Management and Automated Seating"

# Hand-tuned, print-friendly paper palette: (background, border/ink)
_BASE_PALETTE = [
    ("#DCE8FB", "#2F5DA8"), ("#FBE3D6", "#B5532A"), ("#DDF2E3", "#2E7D4F"), ("#F3E1F7", "#8A3FA0"),
    ("#FFF1C9", "#9A7400"), ("#D7F1F3", "#1F7A84"), ("#FADBE3", "#B03A5B"), ("#E6E9C9", "#677019"),
    ("#E3DEFA", "#5B47B5"), ("#FFE0C2", "#B4610E"), ("#D4EEEA", "#21796B"), ("#EFE3D3", "#7F5B33"),
    ("#E2EAF1", "#466079"), ("#F7DDF0", "#9C3584"),
]


def paper_colors(codes: Iterable[str]) -> Dict[str, Dict[str, str]]:
    """Stable colour per paper within a session (sorted codes -> palette index)."""
    out: Dict[str, Dict[str, str]] = {}
    for i, code in enumerate(sorted(set(codes))):
        if i < len(_BASE_PALETTE):
            bg, ink = _BASE_PALETTE[i]
        else:  # golden-angle fallback for very large sessions
            h = (i * 0.61803398875) % 1.0
            r, g, b = colorsys.hls_to_rgb(h, 0.90, 0.55)
            bg = "#%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))
            r, g, b = colorsys.hls_to_rgb(h, 0.35, 0.55)
            ink = "#%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))
        out[code] = {"bg": bg, "ink": ink}
    return out


def year_label(semester) -> str:
    try:
        y = (int(semester) + 1) // 2
    except (TypeError, ValueError):
        return ""
    return {1: "1st yr", 2: "2nd yr", 3: "3rd yr"}.get(y, f"{y}th yr")


def pretty_date(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d %b %Y (%A)")
    except (TypeError, ValueError):
        return str(iso)


def _stamp() -> str:
    return datetime.now().strftime("%d %b %Y, %H:%M")


# --------------------------------------------------------------------------- #
# Helpers shared by the Door Plan and the Master Plan (college format)
# --------------------------------------------------------------------------- #
_ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}


def roman(semester) -> str:
    try:
        return _ROMAN.get(int(semester), str(semester))
    except (TypeError, ValueError):
        return str(semester)


def _year_word(semester) -> str:
    """'2ND YEAR', '3RD YEAR', …"""
    return year_label(semester).replace(" yr", " YEAR").upper()


def class_label(branch, semester, section="") -> str:
    """e.g. 'III-CSE-AIML-A' (semester in Roman numerals, then branch and section)."""
    base = f"{roman(semester)}-{branch}"
    return f"{base}-{section}" if section else base


def section_label(branch, section="") -> str:
    return f"{branch}-{section}" if section else str(branch)


def academic_session(iso: str) -> str:
    """Academic session for an exam date: Jul–Dec -> 'YYYY-YY (ODD SEM)', Jan–Jun -> EVEN SEM."""
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except (TypeError, ValueError):
        return ""
    if d.month >= 7:
        return f"{d.year}-{str(d.year + 1)[2:]} (ODD SEM)"
    return f"{d.year - 1}-{str(d.year)[2:]} (EVEN SEM)"


def exam_title(semesters) -> str:
    years = sorted({(int(s) + 1) // 2 for s in semesters if str(s).isdigit()})
    words = [year_label(y * 2).replace(" yr", "").upper() for y in years]
    if not words:
        return "END SEMESTER EXAMINATION"
    joined = " AND ".join([", ".join(words[:-1]), words[-1]]) if len(words) > 1 else words[0]
    return f"END SEMESTER EXAMINATION ({joined} YEAR)"


def roll_ranges(rolls) -> str:
    """['…001','…002','…003','…005'] -> '…001-…003, …005' (consecutive numeric roll numbers joined)."""
    rolls = sorted(set(str(r) for r in rolls))
    out, start, prev = [], None, None
    for r in rolls:
        if prev is not None and r.isdigit() and prev.isdigit() and len(r) == len(prev) and int(r) == int(prev) + 1:
            prev = r
            continue
        if start is not None:
            out.append(start if start == prev else f"{start}-{prev}")
        start = prev = r
    if start is not None:
        out.append(start if start == prev else f"{start}-{prev}")
    return ", ".join(out)


def _seat_groups(room: dict) -> List[List[int]]:
    """Column indexes grouped by bench ('COLUMN 1', 'COLUMN 2', …). Single-seat rooms: one column per group."""
    from allocator import parse_layout
    try:
        layout = parse_layout(room.get("layout") or "", room["cols"])
    except ValueError:
        layout = ()
    widths = layout or tuple([1] * room["cols"])
    groups, c = [], 0
    for w in widths:
        groups.append(list(range(c, c + w)))
        c += w
    return groups


_BLACK = colors.black
_RED = colors.HexColor("#C00000")


# --------------------------------------------------------------------------- #
# 1. Door Plan (room-wise seating chart) — one landscape page per room
# --------------------------------------------------------------------------- #
def seating_chart_pdf(payload: dict, room_nos: List[str] | None = None) -> bytes:
    """
    College 'DOOR PLAN (ROOM WISE)' format, laid out like the on-screen hall:
    FRONT — INVIGILATOR DESK at the top, bench groups as COLUMN 1/2/3 with aisle gaps,
    a B.TECH row and a class row above every seat column, then each seat as
    'A1 | roll number' (seats tinted by paper as on screen), and a footer with the
    number of students per class and per year.
    """
    from allocator import column_letters
    buf = io.BytesIO()
    W, H = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=(W, H), leftMargin=8 * mm, rightMargin=8 * mm,
                            topMargin=7 * mm, bottomMargin=9 * mm,
                            title=f"Door plan {payload['exam_date']} {payload['shift']}", author="CEMAS")
    rooms = [r for r in payload["rooms"] if not room_nos or r["room_no"] in room_nos]
    story = []
    for idx, room in enumerate(rooms):
        if idx:
            story.append(PageBreak())
        story += _door_plan_room(payload, room, W - 16 * mm, H - 16 * mm, column_letters)
    if not rooms:
        story.append(Paragraph("No allocations found for this session.", _styles()["body"]))

    def footer(c, d):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.HexColor("#5B6475"))
        c.drawString(8 * mm, 4.5 * mm, f"Generated by CEMAS · {_stamp()}")
        c.drawRightString(W - 8 * mm, 4.5 * mm, "Find your roll number below — your seat is the label to its left "
                                                  "(letter = column from the left, number = row from the front).")
        c.restoreState()
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _door_plan_room(payload, room, avail_w, avail_h, column_letters):
    rows, cols = room["rows"], room["cols"]
    seats = room["seats"]
    groups = _seat_groups(room)
    cmap = payload["colors"]
    semesters = {a.get("semester") for a in room["ordered"]}

    # ---- table geometry: per seat two cells (label, roll); an aisle cell between groups
    label_w, aisle_w = 7.5 * mm, 3.2 * mm
    n_aisles = len(groups) - 1
    roll_w = (avail_w - cols * label_w - n_aisles * aisle_w) / cols
    col_widths, seat_cols, aisle_cols = [], {}, []
    for g, cols_in in enumerate(groups):
        if g:
            aisle_cols.append(len(col_widths))
            col_widths.append(aisle_w)
        for c in cols_in:
            seat_cols[c] = len(col_widths)          # table column of the seat label
            col_widths += [label_w, roll_w]
    ncol = len(col_widths)
    last = ncol - 1

    st = getSampleStyleSheet()
    small = ParagraphStyle("hc", parent=st["Normal"], fontName="Helvetica-Bold", fontSize=7.4, leading=8.6,
                           alignment=TA_CENTER)
    code_st = ParagraphStyle("cc", parent=small, fontName="Helvetica", fontSize=6.6, leading=7.6,
                             textColor=colors.HexColor("#333333"))

    def blank():
        return [""] * ncol

    data, styles, heights = [], [], []

    def title_row(text, size, color=_BLACK, bold=True, height=None):
        r = blank()
        r[0] = text
        data.append(r)
        i = len(data) - 1
        styles.extend([("SPAN", (0, i), (last, i)), ("ALIGN", (0, i), (last, i), "CENTER"),
                       ("FONT", (0, i), (last, i), "Helvetica-Bold" if bold else "Helvetica", size),
                       ("TEXTCOLOR", (0, i), (last, i), color)])
        heights.append(height or size + 5)

    block = f" ({'Block ' + room['block'] if room.get('block') else ''})" if room.get("block") else ""
    title_row(INSTITUTE.upper().replace("G.L.", "G L"), 11.5)
    title_row("EXAMINATION CELL", 10)
    title_row(exam_title(semesters), 9.5)
    date_txt = datetime.strptime(payload['exam_date'], '%Y-%m-%d').strftime('%d/%m/%Y')
    title_row(Paragraph(f"<b>DOOR PLAN</b> <font size=10>(ROOM WISE)</font>, "
                        f"<font color='#C00000'><b>Dated-{date_txt} ({payload['shift']} shift)</b></font>",
                        ParagraphStyle("dp", parent=st["Normal"], fontSize=12.5, leading=14, alignment=TA_CENTER)),
              12.5, height=17)
    title_row(f"Room No. {room['room_no']}{block}", 10)

    # FRONT bar (as on screen)
    r = blank()
    r[0] = "FRONT  —  INVIGILATOR DESK"
    data.append(r)
    i = len(data) - 1
    styles += [("SPAN", (0, i), (last, i)), ("BACKGROUND", (0, i), (last, i), _HEAD_BG),
               ("TEXTCOLOR", (0, i), (last, i), colors.white), ("ALIGN", (0, i), (last, i), "CENTER"),
               ("FONT", (0, i), (last, i), "Helvetica-Bold", 8.5)]
    heights.append(13)

    # COLUMN n headers spanning each bench group
    r = blank()
    hdr_col = len(data)
    for g, cols_in in enumerate(groups):
        a, b = seat_cols[cols_in[0]], seat_cols[cols_in[-1]] + 1
        r[a] = f"COLUMN {g + 1}"
        styles.append(("SPAN", (a, hdr_col), (b, hdr_col)))
    data.append(r)
    styles += [("FONT", (0, hdr_col), (last, hdr_col), "Helvetica-Bold", 9.5), ("ALIGN", (0, hdr_col), (last, hdr_col), "CENTER")]
    heights.append(14)

    # per seat column: B.TECH / class / paper
    by_col = defaultdict(list)
    for (rr, cc), a in seats.items():
        by_col[cc].append(a)
    btech, klass, paper = blank(), blank(), blank()
    i_bt, i_cl, i_pp = len(data), len(data) + 1, len(data) + 2
    for c in range(cols):
        a0 = seat_cols[c]
        people = by_col.get(c, [])
        classes = sorted({class_label(p["branch"], p["semester"], p.get("section") or "") for p in people},
                         key=lambda x: x)
        codes = sorted({p["subject_code"] for p in people})
        btech[a0] = "B.TECH" if people else ""
        if len(classes) <= 2:
            klass[a0] = Paragraph(" / ".join(classes), small) if classes else ""
            paper[a0] = Paragraph(", ".join(codes), code_st) if codes else ""
        else:                               # CAGI interleaves classes: read each seat's class from its colour
            klass[a0] = Paragraph("Mixed classes", small)
            paper[a0] = Paragraph("see colour key below", code_st)
        for i in (i_bt, i_cl, i_pp):
            styles.append(("SPAN", (a0, i), (a0 + 1, i)))
    data += [btech, klass, paper]
    styles += [("FONT", (0, i_bt), (last, i_bt), "Helvetica-Bold", 9), ("ALIGN", (0, i_bt), (last, i_pp), "CENTER")]
    def header_text(c):
        cl = sorted({class_label(p["branch"], p["semester"], p.get("section") or "") for p in by_col.get(c, [])})
        return " / ".join(cl) if len(cl) <= 2 else "Mixed classes"
    longest = max((len(header_text(c)) for c in range(cols)), default=0)
    lines = max(1, -(-int(longest * 4.3) // int(roll_w + label_w)))   # rough wrap estimate
    heights += [12, 9 * min(lines, 3) + 4, 10]

    # seat rows
    # footer content first, so the seat rows can use exactly the space that is left
    class_counts = defaultdict(int)
    class_code = {}
    year_counts = defaultdict(int)
    for a in room["ordered"]:
        key = (int(a["semester"]), a["branch"], a.get("section") or "")
        class_counts[key] += 1
        class_code[key] = a["subject_code"]
        year_counts[(int(a["semester"]) + 1) // 2] += 1
    per_col = 4                                  # class entries per footer column
    foot_rows = max(min(len(class_counts), per_col), len(year_counts) + 1)
    foot_h = foot_rows * 11.5 + 8

    first_seat_row = len(data)
    fixed = sum(heights) + foot_h + 6
    row_h = max(10.5, min(24, (avail_h - fixed) / rows))
    roll_font = max(6.2, min(8.2, roll_w / 8.3, row_h * 0.62))
    for rr in range(rows):
        r = blank()
        i = len(data)
        for c in range(cols):
            a0 = seat_cols[c]
            r[a0] = f"{column_letters(c)}{rr + 1}"
            seat = seats.get((rr, c))
            if seat:
                r[a0 + 1] = seat["roll_no"]
                tint = cmap.get(seat["subject_code"], {}).get("bg")
                if tint:
                    styles.append(("BACKGROUND", (a0 + 1, i), (a0 + 1, i), colors.HexColor(tint)))
            else:
                styles.append(("TEXTCOLOR", (a0, i), (a0, i), colors.HexColor("#9AA3B2")))
        data.append(r)
        heights.append(row_h)
    last_seat_row = len(data) - 1
    for c in range(cols):
        a0 = seat_cols[c]
        styles += [("FONT", (a0, first_seat_row), (a0, last_seat_row), "Times-Bold", min(10, row_h * 0.72)),
                   ("ALIGN", (a0, first_seat_row), (a0, last_seat_row), "CENTER"),
                   ("FONT", (a0 + 1, first_seat_row), (a0 + 1, last_seat_row), "Helvetica", roll_font),
                   ("ALIGN", (a0 + 1, first_seat_row), (a0 + 1, last_seat_row), "CENTER")]

    t = Table(data, colWidths=col_widths, rowHeights=heights)
    base = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 1.5), ("RIGHTPADDING", (0, 0), (-1, -1), 1.5),
        ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
        ("BOX", (0, 0), (last, last_seat_row), 0.9, _BLACK),
        ("LINEBELOW", (0, 0), (last, first_seat_row - 2), 0.6, _BLACK),
        ("GRID", (0, hdr_col), (last, last_seat_row), 0.6, _BLACK),
    ]
    for a in aisle_cols:                           # aisles: no grid, light fill, like the gaps on screen
        base += [("BACKGROUND", (a, hdr_col + 1), (a, last_seat_row), colors.HexColor("#EEF1F6")),
                 ("LINEABOVE", (a, hdr_col + 1), (a, last_seat_row), 0, colors.white)]
    t.setStyle(TableStyle(base + styles))
    return [t, Spacer(1, 6), _door_plan_footer(room, class_counts, class_code, year_counts, cmap, avail_w, per_col)]


def _door_plan_footer(room, class_counts, class_code, year_counts, cmap, avail_w, per_col):
    """Students per class (with the paper colour used on the seats) and per year, as in the college format."""
    entries = sorted(class_counts.items())
    n_cols = max(1, -(-len(entries) // per_col))
    cls_rows = min(len(entries), per_col)
    grid = [[] for _ in range(cls_rows)]
    sw_w, name_w, cnt_w = 5 * mm, 30 * mm, 10 * mm
    for k, ((sem, branch, sec), n) in enumerate(entries):
        r = k % per_col
        grid[r] += ["", f"{roman(sem)} {branch}{(' ' + sec) if sec else ''}", str(n)]
    for r in grid:
        r += ["", "", ""] * (n_cols - len(r) // 3)
    cls_style = [("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 7.6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("TOPPADDING", (0, 0), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.8)]
    for k, ((sem, branch, sec), n) in enumerate(entries):
        r, cblock = k % per_col, k // per_col
        x = cblock * 3
        tint = cmap.get(class_code[(sem, branch, sec)], {}).get("bg", "#FFFFFF")
        cls_style += [("BACKGROUND", (x, r), (x, r), colors.HexColor(tint)),
                      ("BOX", (x, r), (x + 2, r), 0.6, _BLACK), ("LINEAFTER", (x, r), (x + 1, r), 0.6, _BLACK),
                      ("ALIGN", (x + 1, r), (x + 2, r), "CENTER")]
    cls_tbl = Table(grid, colWidths=[sw_w, name_w, cnt_w] * n_cols, rowHeights=11.5) if grid else Spacer(1, 1)
    if grid:
        cls_tbl.setStyle(TableStyle(cls_style))

    yr = [[f"{year_label(y * 2).replace(' yr', '').upper()} YEAR", str(n)] for y, n in sorted(year_counts.items())]
    yr.append(["TOTAL", str(len(room["ordered"]))])
    yr_tbl = Table(yr, colWidths=[30 * mm, 14 * mm], rowHeights=11.5)
    yr_tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, _BLACK), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                                ("FONT", (0, 0), (-1, -2), "Helvetica", 8.5), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.8)]))
    left_w = avail_w - 46 * mm
    outer = Table([[cls_tbl, yr_tbl]], colWidths=[left_w, 46 * mm])
    outer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return outer


# --------------------------------------------------------------------------- #
# 2. Attendance sheet (platypus, flows over pages for large halls)
# --------------------------------------------------------------------------- #
def _styles():
    ss = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=ss["Title"], fontSize=14, leading=17, spaceAfter=2,
                                textColor=colors.HexColor("#14213D")),
        "sub": ParagraphStyle("s", parent=ss["Normal"], fontSize=8.5, alignment=TA_CENTER,
                              textColor=colors.HexColor("#5B6475")),
        "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, leading=15, spaceBefore=4, spaceAfter=4,
                             textColor=colors.HexColor("#14213D")),
        "cell": ParagraphStyle("c", parent=ss["Normal"], fontSize=8, leading=9.5),
        "small": ParagraphStyle("sm", parent=ss["Normal"], fontSize=8, leading=10,
                                textColor=colors.HexColor("#5B6475")),
        "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9, leading=12),
    }


def _doc(buf, title, pagesize=A4):
    return SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=14 * mm, rightMargin=14 * mm,
                             topMargin=26 * mm, bottomMargin=15 * mm, title=title, author="CEMAS")


def _page_decor(heading: str):
    def draw(c, doc):
        W, H = doc.pagesize
        c.saveState()
        c.setFillColor(colors.HexColor("#14213D"))
        c.setFont("Helvetica-Bold", 10.5)
        c.drawString(14 * mm, H - 12 * mm, INSTITUTE)
        c.setFont("Helvetica", 8)
        c.setFillColor(colors.HexColor("#5B6475"))
        c.drawString(14 * mm, H - 16.5 * mm, UNIVERSITY)
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(colors.HexColor("#14213D"))
        c.drawRightString(W - 14 * mm, H - 12 * mm, heading)
        c.setStrokeColor(colors.HexColor("#D8DDE6"))
        c.line(14 * mm, H - 19 * mm, W - 14 * mm, H - 19 * mm)
        c.setFont("Helvetica", 7.5)
        c.setFillColor(colors.HexColor("#5B6475"))
        c.drawString(14 * mm, 8 * mm, f"Generated by CEMAS · {_stamp()}")
        c.drawRightString(W - 14 * mm, 8 * mm, f"Page {doc.page}")
        c.restoreState()
    return draw


_GRID = colors.HexColor("#B8C0CC")
_HEAD_BG = colors.HexColor("#14213D")


def attendance_pdf(payload: dict, room_nos: List[str] | None = None) -> bytes:
    buf = io.BytesIO()
    st = _styles()
    doc = _doc(buf, f"Attendance {payload['exam_date']} {payload['shift']}")
    rooms = [r for r in payload["rooms"] if not room_nos or r["room_no"] in room_nos]
    story = []
    for idx, room in enumerate(rooms):
        if idx:
            story.append(PageBreak())
        story.append(Paragraph(f"Invigilator Attendance Sheet — Room {escape(room['room_no'])}", st["h2"]))
        meta = (f"<b>Date:</b> {pretty_date(payload['exam_date'])} &nbsp;&nbsp; <b>Shift:</b> {payload['shift']}"
                f" &nbsp;&nbsp; <b>Block:</b> {escape(room['block'] or '—')} &nbsp;&nbsp; <b>Candidates allotted:</b> "
                f"{len(room['seats'])} &nbsp;&nbsp; <b>Papers:</b> "
                + ", ".join(f"{escape(p['code'])} — {year_label(p['semester'])} ({p['count']})" for p in room["papers"]))
        story.append(Paragraph(meta, st["body"]))
        story.append(Spacer(1, 6))
        head = ["S.No", "Seat", "Roll No", "Student Name", "Class / Year", "Paper", "Book No.", "Signature"]
        data = [head]
        for n, a in enumerate(room["ordered"], 1):
            group = " / ".join(filter(None, [a["branch"], a["section"]]))
            data.append([str(n), a["seat_label"], Paragraph(escape(a["roll_no"]), st["cell"]),
                         Paragraph(escape(a["name"]), st["cell"]),
                         Paragraph(f"{escape(group)}<br/>{year_label(a['semester'])}", st["cell"]),
                         Paragraph(escape(a["subject_code"]), st["cell"]), "", ""])
        widths = [10 * mm, 11 * mm, 28 * mm, 39 * mm, 23 * mm, 19 * mm, 22 * mm, 25 * mm]
        t = Table(data, colWidths=widths, repeatRows=1, minRowHeights=[16] + [23] * (len(data) - 1))
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
            ("FONT", (2, 1), (2, -1), "Helvetica-Bold", 8),
            ("GRID", (0, 0), (-1, -1), 0.5, _GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (1, -1), "CENTER"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
        ]))
        story.append(t)
        story.append(Spacer(1, 10))
        summary = Table([
            ["Total allotted", str(len(room["seats"])), "Present", "", "Absent", ""],
            ["Roll numbers of absentees", "", "", "", "", ""],
        ], colWidths=[34 * mm, 18 * mm, 22 * mm, 34 * mm, 22 * mm, 52 * mm], rowHeights=[20, 30])
        summary.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.6, _GRID),
            ("SPAN", (1, 1), (-1, 1)),
            ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
            ("FONT", (0, 0), (0, -1), "Helvetica-Bold", 8.5),
            ("FONT", (2, 0), (2, 0), "Helvetica-Bold", 8.5),
            ("FONT", (4, 0), (4, 0), "Helvetica-Bold", 8.5),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EEF1F6")),
            ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#EEF1F6")),
            ("BACKGROUND", (4, 0), (4, 0), colors.HexColor("#EEF1F6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        sign = Table([
            ["Invigilator 1", "", "Invigilator 2", ""],
            ["Name:", "", "Name:", ""],
            ["Signature:", "", "Signature:", ""],
        ], colWidths=[22 * mm, 68 * mm, 22 * mm, 70 * mm], rowHeights=[16, 22, 22])
        sign.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
            ("LINEBELOW", (1, 1), (1, 2), 0.6, colors.HexColor("#5B6475")),
            ("LINEBELOW", (3, 1), (3, 2), 0.6, colors.HexColor("#5B6475")),
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ]))
        story.append(KeepTogether([summary, Spacer(1, 12), sign]))
    if not rooms:
        story.append(Paragraph("No allocations found for this session.", st["body"]))
    deco = _page_decor("ATTENDANCE SHEET")
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# 3. Master Plan (notice board) — college format
# --------------------------------------------------------------------------- #
def notice_board_pdf(payload: dict) -> bytes:
    """
    College 'MASTER PLAN': one table for the session — Room No., Section, Semester, roll-number
    ranges and number of students per class, with each room's total. Students find their roll
    number here to learn their room; the Door Plan on the room's door gives the exact seat.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm,
                            bottomMargin=12 * mm, title=f"Master plan {payload['exam_date']} {payload['shift']}",
                            author="CEMAS")
    st = getSampleStyleSheet()
    cell = ParagraphStyle("mc", parent=st["Normal"], fontName="Helvetica", fontSize=7.8, leading=9.6,
                          alignment=TA_CENTER)
    widths = [18 * mm, 30 * mm, 16 * mm, 96 * mm, 15 * mm, 15 * mm]
    last = len(widths) - 1
    semesters = {a.get("semester") for r in payload["rooms"] for a in r["ordered"]}
    blocks = sorted({r["block"] for r in payload["rooms"] if r.get("block")})
    date_txt = datetime.strptime(payload["exam_date"], "%Y-%m-%d").strftime("%d/%m/%Y")

    data, style = [], []

    def banner(text, size, bold=True):
        data.append([text] + [""] * last)
        i = len(data) - 1
        style.extend([("SPAN", (0, i), (last, i)), ("ALIGN", (0, i), (last, i), "CENTER"),
                      ("FONT", (0, i), (last, i), "Helvetica-Bold" if bold else "Helvetica", size)])

    banner(INSTITUTE.upper().replace(", GREATER NOIDA", ""), 10)
    banner("Examination Cell", 9)
    banner(exam_title(semesters).replace("END SEMESTER EXAMINATION", "End Semester Examination"), 9)
    banner(f"Academic Session : {academic_session(payload['exam_date'])}", 9)
    data.append([f"MASTER PLAN ({date_txt})", "", "", f"{pretty_date(payload['exam_date'])} · {payload['shift']} shift",
                 ("BLOCK " + ", ".join(blocks)) if blocks else "", ""])
    i = len(data) - 1
    style += [("SPAN", (0, i), (2, i)), ("SPAN", (4, i), (5, i)), ("FONT", (0, i), (last, i), "Helvetica-Bold", 8.5),
              ("ALIGN", (3, i), (3, i), "CENTER"), ("ALIGN", (4, i), (5, i), "RIGHT")]
    data.append(["Room No.", "Section", "Semester", "Roll No.", "No. of Students", ""])
    head = len(data) - 1
    style += [("SPAN", (4, head), (5, head)), ("FONT", (0, head), (last, head), "Helvetica-Bold", 8.5),
              ("ALIGN", (0, head), (last, head), "CENTER")]

    for room in payload["rooms"]:
        groups = defaultdict(list)
        for a in room["ordered"]:
            groups[(int(a["semester"]), a["branch"], a.get("section") or "")].append(a["roll_no"])
        start = len(data)
        for (sem, branch, sec), rolls in sorted(groups.items()):
            data.append([room["room_no"], section_label(branch, sec), roman(sem), Paragraph(roll_ranges(rolls), cell),
                         str(len(rolls)), str(len(room["ordered"]))])
        end = len(data) - 1
        style += [("SPAN", (0, start), (0, end)), ("SPAN", (5, start), (5, end)),
                  ("FONT", (0, start), (0, end), "Helvetica-Bold", 9), ("FONT", (5, start), (5, end), "Helvetica-Bold", 9),
                  ("LINEBELOW", (0, end), (last, end), 1.0, _BLACK)]

    data.append(["TOTAL", "", "", "", "", str(payload["total_allocated"])])
    i = len(data) - 1
    style += [("SPAN", (0, i), (4, i)), ("FONT", (0, i), (last, i), "Helvetica-Bold", 9), ("ALIGN", (0, i), (4, i), "RIGHT")]

    t = Table(data, colWidths=widths, repeatRows=head + 1)
    t.setStyle(TableStyle([
        ("GRID", (0, head), (last, -1), 0.6, _BLACK),
        ("BOX", (0, 0), (last, -1), 0.9, _BLACK),
        ("LINEBELOW", (0, 0), (last, head - 1), 0.6, _BLACK),
        ("FONT", (0, head + 1), (last, -2), "Helvetica", 8),
        ("ALIGN", (0, head + 1), (2, -2), "CENTER"), ("ALIGN", (4, head + 1), (5, -2), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ] + style))

    note = Paragraph("Find the row that contains your roll number to know your room. Your exact seat is on the "
                     "Door Plan pasted on that room's door (and in the online seat lookup).",
                     ParagraphStyle("n", parent=st["Normal"], fontSize=7.5, textColor=colors.HexColor("#5B6475")))

    def footer(c, d):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.HexColor("#5B6475"))
        c.drawString(10 * mm, 6 * mm, f"Generated by CEMAS · {_stamp()}")
        c.drawRightString(A4[0] - 10 * mm, 6 * mm, f"Page {d.page}")
        c.restoreState()
    doc.build([t, Spacer(1, 6), note], onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# 4. Master Excel workbook
# --------------------------------------------------------------------------- #
_THIN = Side(style="thin", color="C9D0DA")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = PatternFill("solid", fgColor="14213D")


def _sheet_title(name: str, used: set) -> str:
    base = re.sub(r"[\[\]\*\?/\\:]", "-", name)[:31] or "Room"
    title, n = base, 2
    while title.lower() in used:
        suffix = f" ({n})"
        title = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(title.lower())
    return title


def _write_table(ws, start_row: int, header: List[str], rows: List[list], colors_map, code_col: int | None):
    for j, h in enumerate(header, 1):
        cell = ws.cell(row=start_row, column=j, value=h)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _BORDER
    for i, row in enumerate(rows, start_row + 1):
        for j, v in enumerate(row, 1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.border = _BORDER
            if code_col is not None and j == code_col and v in colors_map:
                cell.fill = PatternFill("solid", fgColor=colors_map[v]["bg"].lstrip("#"))
                cell.font = Font(bold=True, color=colors_map[v]["ink"].lstrip("#"))
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    last = get_column_letter(len(header))
    ws.auto_filter.ref = f"A{start_row}:{last}{start_row + max(len(rows), 1)}"
    # auto-adjust widths
    for j in range(1, len(header) + 1):
        letter = get_column_letter(j)
        width = max(len(str(ws.cell(row=r, column=j).value or "")) for r in range(start_row, start_row + len(rows) + 1))
        ws.column_dimensions[letter].width = min(max(width + 3, 8), 48)


def master_workbook(payload: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "All Allocations"
    cm = payload["colors"]
    ws["A1"] = f"Master Seating List — {pretty_date(payload['exam_date'])}, {payload['shift']} shift"
    ws["A1"].font = Font(bold=True, size=14, color="14213D")
    ws["A2"] = (f"{INSTITUTE}  ·  {payload['total_allocated']} candidates  ·  {len(payload['rooms'])} rooms  ·  "
                f"strategy: {payload.get('strategy_label') or '—'}  ·  generated {_stamp()}")
    ws["A2"].font = Font(italic=True, size=9, color="5B6475")
    header = ["Exam Date", "Shift", "Room", "Block", "Seat", "Row", "Column", "Roll No", "Name", "Branch",
              "Semester", "Year", "Paper Code", "Subject"]
    rows = []
    for room in payload["rooms"]:
        for a in room["ordered"]:
            rows.append([payload["exam_date"], payload["shift"], room["room_no"], room["block"], a["seat_label"],
                         a["seat_row"] + 1, a["seat_col"] + 1, a["roll_no"], a["name"], a["branch"],
                         a["semester"], year_label(a["semester"]), a["subject_code"], a["subject_name"]])
    _write_table(ws, 4, header, rows, cm, code_col=13)
    ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width, 12)

    used = {"all allocations"}
    for room in payload["rooms"]:
        rs = wb.create_sheet(_sheet_title(room["room_no"], used))
        rs["A1"] = f"Room {room['room_no']} (Block {room['block'] or '—'}) — {room['rows']}×{room['cols']}, " \
                   f"{len(room['seats'])} candidates"
        rs["A1"].font = Font(bold=True, size=12, color="14213D")
        rows = [[a["seat_label"], a["seat_row"] + 1, a["seat_col"] + 1, a["roll_no"], a["name"], a["branch"],
                 a["semester"], year_label(a["semester"]), a["subject_code"], a["subject_name"]] for a in room["ordered"]]
        _write_table(rs, 3, ["Seat", "Row", "Column", "Roll No", "Name", "Branch", "Semester", "Year", "Paper Code",
                             "Subject"], rows, cm, code_col=9)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------- #
# 5. Debarred (attendance shortage) list
# --------------------------------------------------------------------------- #
def debarred_pdf(students: list, cutoff: float, *, eligible: bool = False) -> bytes:
    buf = io.BytesIO()
    st = _styles()
    title = "Eligible Students List" if eligible else "Detained Students List"
    criteria = "eligible by attendance or manual allowance" if eligible else "below the requirement without an allowance"
    doc = _doc(buf, title)
    story = [
        Paragraph(title, st["title"]),
        Paragraph(f"Minimum attendance required: {cutoff:g}% · {len(students)} student(s) {criteria}",
                  st["sub"]),
        Spacer(1, 12),
    ]
    if not students:
        story.append(Paragraph("No students match this list.", st["body"]))
    else:
        data = [["S.No", "Roll No", "Student Name", "Branch", "Year (Sem)", "Section", "Attendance"]]
        for i, r in enumerate(students, 1):
            attendance = "—" if r["attendance"] is None else f"{r['attendance']:g}%"
            if r.get("attendance_override"):
                attendance += " *"
            data.append([str(i), Paragraph(escape(r["roll_no"]), st["cell"]), Paragraph(escape(r["name"]), st["cell"]),
                         Paragraph(escape(r["branch"]), st["cell"]), f"{year_label(r['semester'])} ({r['semester']})",
                         Paragraph(escape(r["section"] or "—"), st["cell"]), attendance])
        t = Table(data, colWidths=[11 * mm, 30 * mm, 50 * mm, 25 * mm, 24 * mm, 16 * mm, 22 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
            ("FONT", (1, 1), (1, -1), "Helvetica-Bold", 8),
            ("TEXTCOLOR", (-1, 1), (-1, -1), colors.HexColor("#176342" if eligible else "#B8322A")),
            ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.5, _GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
        ]))
        story.append(t)
        if eligible and any(r.get("attendance_override") for r in students):
            story.extend([Spacer(1, 6), Paragraph("* Manually allowed to sit the exam.", st["body"])])
        story += [Spacer(1, 26), Table([["", "", ""], ["Class Coordinator", "Head of Department", "Examination Superintendent"]],
                                       colWidths=[60 * mm] * 3, rowHeights=[20, 14],
                                       style=TableStyle([("LINEABOVE", (0, 1), (-1, 1), 0.6, colors.HexColor("#5B6475")),
                                                         ("FONT", (0, 1), (-1, 1), "Helvetica", 8),
                                                         ("ALIGN", (0, 0), (-1, -1), "CENTER")]))]
    deco = _page_decor(title.upper())
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()
