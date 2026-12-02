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
from datetime import date, datetime
from typing import Dict, Iterable, List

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
# 1. Seating chart (canvas drawing for exact one-page-per-room layout)
# --------------------------------------------------------------------------- #
def seating_chart_pdf(payload: dict, room_nos: List[str] | None = None) -> bytes:
    buf = io.BytesIO()
    W, H = landscape(A4)
    c = pdfcanvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Seating charts {payload['exam_date']} {payload['shift']}")
    c.setAuthor("CEMAS")
    rooms = [r for r in payload["rooms"] if not room_nos or r["room_no"] in room_nos]
    colors_map = payload["colors"]
    for page_no, room in enumerate(rooms, 1):
        _draw_room_page(c, W, H, payload, room, colors_map, page_no, len(rooms))
        c.showPage()
    if not rooms:
        c.setFont("Helvetica", 12)
        c.drawString(40, H - 60, "No allocations found for this session.")
        c.showPage()
    c.save()
    return buf.getvalue()


def _fit(c, text: str, font: str, size: float, max_w: float) -> str:
    if c.stringWidth(text, font, size) <= max_w:
        return text
    while text and c.stringWidth(text + "…", font, size) > max_w:
        text = text[:-1]
    return text + "…"


def _draw_room_page(c, W, H, payload, room, colors_map, page_no, total_pages):
    M = 28
    ink = colors.HexColor("#14213D")
    muted = colors.HexColor("#5B6475")

    # ---- Header ---------------------------------------------------------- #
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(M, H - M - 4, INSTITUTE)
    c.setFont("Helvetica", 8.5)
    c.setFillColor(muted)
    c.drawString(M, H - M - 17, UNIVERSITY + "  ·  End Semester Theory Examination")
    c.setFont("Helvetica-Bold", 20)
    c.setFillColor(ink)
    c.drawRightString(W - M, H - M - 8, f"Room {room['room_no']}")
    c.setFont("Helvetica", 9)
    c.setFillColor(muted)
    c.drawRightString(W - M, H - M - 21, "SEATING CHART")

    info_y = H - M - 40
    c.setStrokeColor(colors.HexColor("#D8DDE6"))
    c.setLineWidth(0.8)
    c.line(M, info_y + 10, W - M, info_y + 10)
    occupied = len(room["seats"])
    fields = [("Date", pretty_date(payload["exam_date"])), ("Shift", payload["shift"]),
              ("Block", room["block"] or "—"), ("Layout", f"{room['rows']} rows × {room['cols']} columns"
                         + (f", benches {room['layout']}" if room.get("layout") else "")),
              ("Occupied", f"{occupied} / {room['rows'] * room['cols']} seats")]
    x = M
    for label, val in fields:
        c.setFont("Helvetica", 7.5)
        c.setFillColor(muted)
        c.drawString(x, info_y, label.upper())
        c.setFont("Helvetica-Bold", 9.5)
        c.setFillColor(ink)
        c.drawString(x, info_y - 12, val)
        x += max(c.stringWidth(val, "Helvetica-Bold", 9.5), 50) + 26

    # ---- Layout regions -------------------------------------------------- #
    legend_w = 188
    gx0, gx1 = M, W - M - legend_w - 16
    top = info_y - 26
    bottom = M + 30
    gutter = 16                      # row numbers on the left
    desk_h = 18
    colhead_h = 12

    c.setFillColor(colors.HexColor("#14213D"))
    c.roundRect(gx0 + gutter, top - desk_h, gx1 - gx0 - gutter, desk_h, 4, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString((gx0 + gutter + gx1) / 2, top - desk_h + 5.5, "FRONT  —  INVIGILATOR DESK")

    rows, cols = room["rows"], room["cols"]
    from allocator import column_letters, parse_layout
    try:
        layout = parse_layout(room.get("layout") or "", cols)
    except ValueError:
        layout = ()
    bench_of = []                                   # bench index for every column
    for b, w in enumerate(layout or (cols,)):
        bench_of += [b] * w
    n_aisles = len(layout) - 1 if layout else 0
    grid_top = top - desk_h - 6 - colhead_h
    avail_w = gx1 - gx0 - gutter
    avail_h = grid_top - bottom
    gap = 3 if not layout else 1.2                  # benches: seats sit shoulder to shoulder
    aisle = 14 if layout else 0                     # extra space for each aisle
    cw = (avail_w - gap * (cols - 1) - aisle * n_aisles) / cols
    ch = min((avail_h - 3 * (rows - 1)) / rows, cw * 0.62)
    grid_w = cw * cols + gap * (cols - 1) + aisle * n_aisles
    ox = gx0 + gutter + (avail_w - grid_w) / 2
    scale = max(0.72, min(1.15, ch / 34))
    col_x = [ox + j * (cw + gap) + bench_of[j] * aisle for j in range(cols)]

    c.setFont("Helvetica-Bold", 7.5)
    c.setFillColor(muted)
    for j in range(cols):
        c.drawCentredString(col_x[j] + cw / 2, grid_top + 3, column_letters(j))
    for i in range(rows):
        y = grid_top - (i + 1) * ch - i * 3
        c.drawRightString(ox - 4, y + ch / 2 - 2.5, str(i + 1))
        if layout:                                  # draw each bench as a desk outline
            c.setStrokeColor(colors.HexColor("#8A93A3"))
            c.setLineWidth(0.9)
            c.setDash()
            start = 0
            for w in layout:
                x0 = col_x[start] - 1.5
                x1 = col_x[start + w - 1] + cw + 1.5
                c.roundRect(x0, y - 1.5, x1 - x0, ch + 3, 4, stroke=1, fill=0)
                start += w
        for j in range(cols):
            x = col_x[j]
            seat = room["seats"].get((i, j))
            label = f"{column_letters(j)}{i + 1}"
            if seat:
                col = colors_map.get(seat["subject_code"], {"bg": "#EEEEEE", "ink": "#333333"})
                c.setFillColor(colors.HexColor(col["bg"]))
                c.setStrokeColor(colors.HexColor(col["ink"]))
                c.setLineWidth(0.8)
                c.setDash()
                c.roundRect(x, y, cw, ch, 3, stroke=1, fill=1)
                c.setFillColor(colors.HexColor(col["ink"]))
                c.setFont("Helvetica-Bold", 6.3 * scale)
                c.drawString(x + 3, y + ch - 7.5 * scale, label)
                c.drawRightString(x + cw - 3, y + ch - 7.5 * scale,
                                  _fit(c, seat["subject_code"], "Helvetica-Bold", 6.3 * scale, cw * 0.55))
                c.setFillColor(ink)
                c.setFont("Helvetica-Bold", 7.6 * scale)
                yl = year_label(seat.get("semester"))
                roll_y = y + ch / 2 - (1.5 if yl else 4) * scale
                c.drawCentredString(x + cw / 2, roll_y, _fit(c, seat["roll_no"], "Helvetica-Bold", 7.6 * scale, cw - 4))
                if yl:
                    c.setFont("Helvetica", 5.8 * scale)
                    c.setFillColor(muted)
                    c.drawCentredString(x + cw / 2, y + 3 * scale,
                                        _fit(c, f"{seat.get('branch', '')} · {yl}", "Helvetica", 5.8 * scale, cw - 4))
            else:
                c.setFillColor(colors.white)
                c.setStrokeColor(colors.HexColor("#A9B1BE"))
                c.setLineWidth(0.7)
                c.setDash(2.5, 2)
                c.roundRect(x, y, cw, ch, 3, stroke=1, fill=1)
                c.setDash()
                c.setFillColor(colors.HexColor("#8A93A3"))
                c.setFont("Helvetica", 6.3 * scale)
                c.drawString(x + 3, y + ch - 7.5 * scale, label)
                c.setFont("Helvetica-Oblique", 6.8 * scale)
                c.drawCentredString(x + cw / 2, y + ch / 2 - 3, "vacant")

    # ---- Legend ---------------------------------------------------------- #
    lx = W - M - legend_w
    ly = top
    c.setFillColor(colors.HexColor("#F4F6FA"))
    c.setStrokeColor(colors.HexColor("#D8DDE6"))
    c.setLineWidth(0.8)
    papers = room["papers"]
    box_h = min(ly - bottom, 34 + 27 * len(papers) + 40)
    c.roundRect(lx, ly - box_h, legend_w, box_h, 6, stroke=1, fill=1)
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(lx + 10, ly - 17, "Papers in this room")
    yy = ly - 38
    for p in papers:
        col = colors_map.get(p["code"], {"bg": "#EEE", "ink": "#333"})
        c.setFillColor(colors.HexColor(col["bg"]))
        c.setStrokeColor(colors.HexColor(col["ink"]))
        c.roundRect(lx + 10, yy - 2, 14, 14, 2.5, stroke=1, fill=1)
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(lx + 30, yy + 6, p["code"])
        c.drawRightString(lx + legend_w - 10, yy + 6, str(p["count"]))
        c.setFont("Helvetica", 6.8)
        c.setFillColor(muted)
        sub = f"{p['name']} · {p['branch']} · {year_label(p['semester'])} (sem {p['semester']})"
        c.drawString(lx + 30, yy - 3, _fit(c, sub, "Helvetica", 6.8, legend_w - 44))
        yy -= 27
        if yy < bottom + 40:
            break
    c.setStrokeColor(colors.HexColor("#D8DDE6"))
    c.line(lx + 10, yy + 12, lx + legend_w - 10, yy + 12)
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(lx + 10, yy, "Total candidates")
    c.drawRightString(lx + legend_w - 10, yy, str(occupied))

    # ---- Footer ---------------------------------------------------------- #
    c.setStrokeColor(colors.HexColor("#14213D"))
    c.setLineWidth(0.6)
    c.line(W - M - 160, M + 6, W - M, M + 6)
    c.setFont("Helvetica", 7.5)
    c.setFillColor(muted)
    c.drawCentredString(W - M - 80, M - 4, "Examination Superintendent")
    c.drawString(M, M - 4, f"Generated by CEMAS · {_stamp()} · Page {page_no} of {total_pages}")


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
        story.append(Paragraph(f"Invigilator Attendance Sheet — Room {room['room_no']}", st["h2"]))
        meta = (f"<b>Date:</b> {pretty_date(payload['exam_date'])} &nbsp;&nbsp; <b>Shift:</b> {payload['shift']}"
                f" &nbsp;&nbsp; <b>Block:</b> {room['block'] or '—'} &nbsp;&nbsp; <b>Candidates allotted:</b> "
                f"{len(room['seats'])} &nbsp;&nbsp; <b>Papers:</b> "
                + ", ".join(f"{p['code']} — {year_label(p['semester'])} ({p['count']})" for p in room["papers"]))
        story.append(Paragraph(meta, st["body"]))
        story.append(Spacer(1, 6))
        head = ["S.No", "Seat", "Roll No", "Student Name", "Class / Year", "Paper", "Answer Book No.", "Signature"]
        data = [head]
        for n, a in enumerate(room["ordered"], 1):
            data.append([str(n), a["seat_label"], a["roll_no"], Paragraph(a["name"], st["cell"]),
                         Paragraph(f"{a['branch']}<br/>{year_label(a['semester'])}", st["cell"]), a["subject_code"], "", ""])
        widths = [10 * mm, 11 * mm, 29 * mm, 44 * mm, 21 * mm, 17 * mm, 26 * mm, 24 * mm]
        t = Table(data, colWidths=widths, repeatRows=1, rowHeights=[16] + [21] * (len(data) - 1))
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
# 3. Notice-board list
# --------------------------------------------------------------------------- #
def notice_board_pdf(payload: dict) -> bytes:
    buf = io.BytesIO()
    st = _styles()
    doc = _doc(buf, f"Notice board {payload['exam_date']} {payload['shift']}")
    story = [
        Paragraph("Examination Seating — Notice Board", st["title"]),
        Paragraph(f"{pretty_date(payload['exam_date'])} · {payload['shift']} shift · "
                  f"{payload['total_allocated']} candidates in {len(payload['rooms'])} rooms", st["sub"]),
        Spacer(1, 10),
        Paragraph("Find your roll number in the range for your paper. Your exact seat is shown on the chart "
                  "outside the room and on the online seat lookup.", st["small"]),
        Spacer(1, 8),
    ]
    data = [["Room", "Block", "Paper", "Subject", "Class / Year", "Roll No. From", "Roll No. To", "Count"]]
    spans, styles = [], []
    r = 1
    for room in payload["rooms"]:
        start = r
        for p in room["papers"]:
            data.append([room["room_no"], room["block"], p["code"], Paragraph(p["name"], st["cell"]),
                         Paragraph(f"{p['branch']}<br/>{year_label(p['semester'])}", st["cell"]), p["roll_from"], p["roll_to"], str(p["count"])])
            r += 1
        if r - start > 1:
            spans += [("SPAN", (0, start), (0, r - 1)), ("SPAN", (1, start), (1, r - 1))]
        if (payload["rooms"].index(room)) % 2 == 1:
            styles.append(("BACKGROUND", (0, start), (-1, r - 1), colors.HexColor("#F5F7FA")))
    t = Table(data, colWidths=[17 * mm, 12 * mm, 18 * mm, 50 * mm, 23 * mm, 27 * mm, 27 * mm, 12 * mm],
              repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
        ("FONT", (0, 1), (0, -1), "Helvetica-Bold", 9),
        ("FONT", (5, 1), (6, -1), "Helvetica-Bold", 8),
        ("GRID", (0, 0), (-1, -1), 0.5, _GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 1), (1, -1), "CENTER"),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
    ] + spans + styles))
    story.append(t)
    deco = _page_decor("NOTICE BOARD")
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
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
def debarred_pdf(students: list, cutoff: float) -> bytes:
    buf = io.BytesIO()
    st = _styles()
    doc = _doc(buf, f"Students debarred — attendance below {cutoff:g}%")
    story = [
        Paragraph("Students Not Eligible to Appear — Attendance Shortage", st["title"]),
        Paragraph(f"Minimum attendance required: {cutoff:g}% · {len(students)} student(s) below the requirement",
                  st["sub"]),
        Spacer(1, 12),
    ]
    if not students:
        story.append(Paragraph("No student is below the attendance requirement.", st["body"]))
    else:
        data = [["S.No", "Roll No", "Student Name", "Branch", "Year (Sem)", "Section", "Attendance"]]
        for i, r in enumerate(students, 1):
            data.append([str(i), r["roll_no"], Paragraph(r["name"], st["cell"]), r["branch"],
                         f"{year_label(r['semester'])} ({r['semester']})", r["section"] or "—", f"{r['attendance']:g}%"])
        t = Table(data, colWidths=[11 * mm, 30 * mm, 50 * mm, 25 * mm, 24 * mm, 16 * mm, 22 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
            ("FONT", (1, 1), (1, -1), "Helvetica-Bold", 8),
            ("TEXTCOLOR", (-1, 1), (-1, -1), colors.HexColor("#B8322A")),
            ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.5, _GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
        ]))
        story.append(t)
        story += [Spacer(1, 26), Table([["", "", ""], ["Class Coordinator", "Head of Department", "Examination Superintendent"]],
                                       colWidths=[60 * mm] * 3, rowHeights=[20, 14],
                                       style=TableStyle([("LINEABOVE", (0, 1), (-1, 1), 0.6, colors.HexColor("#5B6475")),
                                                         ("FONT", (0, 1), (-1, 1), "Helvetica", 8),
                                                         ("ALIGN", (0, 0), (-1, -1), "CENTER")]))]
    deco = _page_decor("ATTENDANCE SHORTAGE")
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()
