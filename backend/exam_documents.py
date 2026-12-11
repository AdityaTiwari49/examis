"""Reference-based print forms and editable Excel exports."""
import io
from collections import defaultdict
from datetime import date
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from reports import INSTITUTE, _seat_groups, _sheet_title, academic_session, roman, year_label

EXAM_TYPES = ("ST1", "ST2", "PUT", "Internal Practical", "External Practical")
INSTITUTE_HEADING = INSTITUTE.upper()


def form(rows, widths, *, spans=(), bold=(), height=20, font=8, memo=False):
    style = ParagraphStyle("form", fontName="Times-Roman", fontSize=font, leading=font + 2, alignment=TA_CENTER)
    heading = ParagraphStyle("heading", parent=style, fontName="Times-Bold")
    data = [[Paragraph(escape(str(value)).replace("\n", "<br/>"), heading if index in bold else style)
             for value in row] for index, row in enumerate(rows)]
    grid = [("GRID", (0, 0), (-1, -1), .55, colors.black)]
    heights = [height] * len(rows)
    if memo:
        grid = [("BOX", (0, 2), (-1, -1), .55, colors.black),
                ("LINEBELOW", (0, 2), (-1, 2), .55, colors.black),
                *[("LINEBEFORE", (col, 2), (col, -1), .55, colors.black) for col in range(1, len(widths))]]
        heights[3:] = [max(height, 135 / (len(rows) - 3))] * (len(rows) - 3)
    return Table(data, colWidths=[width * mm for width in widths], minRowHeights=heights,
                 style=TableStyle([*grid, ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   *[("SPAN", start, end) for start, end in spans]]))


def full_rows(lines, cols):
    rows = [[line, *([""] * (cols - 1))] for line in lines]
    return rows, [((0, row), (cols - 1, row)) for row in range(len(lines))]


def pdf(story, title, wide=False):
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=landscape(A4) if wide else A4, title=title,
                      leftMargin=13 * mm, rightMargin=13 * mm, topMargin=13 * mm, bottomMargin=13 * mm).build(story)
    return buffer.getvalue()


def excel(sheets, *, wide=True, grid=True, repeat_rows=0):
    """Use the same cells and merges for the reference-based Excel exports."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    used = set()
    line = Side(style="thin", color="000000")
    border = Border(left=line, right=line, top=line, bottom=line)
    for name, rows, widths, spans, bold in sheets:
        sheet = workbook.create_sheet(_sheet_title(name, used))
        sheet.sheet_view.showGridLines = False
        sheet.page_setup.orientation = "landscape" if wide else "portrait"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        if repeat_rows:
            sheet.print_title_rows = f"1:{repeat_rows}"
        for column, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(column)].width = max(6, width / 1.9)
        for index, row in enumerate(rows, 1):
            sheet.row_dimensions[index].height = 30 if index - 1 in bold or any("\n" in str(v) for v in row) else 21
            for column, value in enumerate(row, 1):
                cell = sheet.cell(index, column, value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cell.font = Font(name="Times New Roman", size=10, bold=index - 1 in bold)
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if grid:
                    cell.border = border
        for (x1, y1), (x2, y2) in spans:
            sheet.merge_cells(start_row=y1 + 1, start_column=x1 + 1, end_row=y2 + 1, end_column=x2 + 1)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def datesheet_forms(exam_type, papers, timings):
    slots = sorted({(p.exam_date, p.shift) for p in papers}, key=lambda s: (s[0], s[1] != "Morning", s[1]))
    classes = sorted({(p.branch, p.semester) for p in papers})
    subjects = {(p.branch, p.semester, p.exam_date, p.shift): f"{p.subject_name}\n{p.subject_code}" for p in papers}
    branches = " & ".join(sorted({p.branch for p in papers}))
    sessions = ", ".join(sorted({academic_session(p.exam_date).split(" (", 1)[0] for p in papers}))
    parity = {p.semester % 2 for p in papers}
    term = "ODD & EVEN SEM" if len(parity) == 2 else ("ODD SEM" if 1 in parity else "EVEN SEM")
    semesters = ", ".join(roman(sem) for sem in sorted({p.semester for p in papers}))
    page = 1
    for start in range(0, len(slots), 6):
        page_slots = slots[start:start + 6]
        lines = [INSTITUTE_HEADING.split(",")[0], f"Department of {branches}", f"{exam_type.upper()} ({semesters} SEM)",
                 f"Academic Session : {sessions} ({term})", "DATESHEET"]
        rows, spans = full_rows(lines, 2 + len(page_slots))
        dates = ["Course", "YEAR", *(date.fromisoformat(day).strftime("%d-%b-%y") for day, _ in page_slots)]
        for col in (0, 1):
            spans.append(((col, 5), (col, 6)))
        first = 2
        for col in range(3, len(dates) + 1):
            if col == len(dates) or dates[col] != dates[first]:
                if col - first > 1:
                    spans.append(((first, 5), (col - 1, 5)))
                    dates[first + 1:col] = [""] * (col - first - 1)
                first = col
        rows.extend([dates, ["", "", *[f"Time : {timings[shift]}" if timings.get(shift) else shift
                                       for _, shift in page_slots]]])
        body = [[f"B.TECH {branch}", roman((sem + 1) // 2),
                 *[subjects.get((branch, sem, day, shift), "") for day, shift in page_slots]]
                for branch, sem in classes if any((branch, sem, day, shift) in subjects for day, shift in page_slots)]
        for offset in range(0, len(body), 8):
            yield (f"Datesheet {page}", rows + body[offset:offset + 8],
                   [32, 14, *([216 / len(page_slots)] * len(page_slots))], list(spans), range(7))
            page += 1


def datesheet_pdf(exam_type, papers, timings):
    story = []
    for _, rows, widths, spans, bold in datesheet_forms(exam_type, papers, timings):
        if story:
            story.append(PageBreak())
        grid = form(rows, widths, spans=spans, bold=bold, height=15)
        grid.repeatRows = 7
        story.extend([grid, Spacer(1, 33)])
        footer = ParagraphStyle("footer", fontName="Times-Roman", fontSize=9, leading=12)
        story.append(Table([[
            Paragraph("Copy To:", footer),
            Paragraph("Central Examination Cell<br/>HODs of concerned departments<br/>All Notice Boards", footer),
            Paragraph("_________________________<br/>Examination Coordinator", footer),
        ]], colWidths=[29 * mm, 160 * mm, 73 * mm]))
    return pdf(story, "Datesheet", wide=True)


def datesheet_excel(exam_type, papers, timings):
    sheets = []
    for title, rows, widths, spans, bold in datesheet_forms(exam_type, papers, timings):
        footer, footer_spans = full_rows(["Copy To: Central Examination Cell, HODs of concerned departments, All Notice Boards",
                                        "Examination Coordinator _________________________"], len(widths))
        offset = len(rows)
        spans.extend([((x1, y1 + offset), (x2, y2 + offset)) for (x1, y1), (x2, y2) in footer_spans])
        sheets.append((title, rows + footer, widths, spans, bold))
    return excel(sheets)


def mapping_forms(payload):
    bundles = {(a["semester"], a["subject_code"], a["subject_name"])
               for room in payload["rooms"] for a in room["ordered"]}
    for semester, code, name in sorted(bundles):
        session = " ".join(filter(None, (payload.get("exam_type"), academic_session(payload["exam_date"]))))
        lines = ["GL BAJAJ", "Institute of Technology & Management", "Approved by AICTE & Affiliated to AKTU",
                 "", "MAPPING SHEET", session, "",
                 f"Date of Exam: {date.fromisoformat(payload['exam_date']).strftime('%d-%m-%Y')}",
                 f"Year / Sem: {year_label(semester)} / {roman(semester)} Sem.",
                 f"Subject Name (Code): {name}", f"CODE: {code}"]
        yield f"{code} Sem {semester}", lines


def distribution_forms(payload):
    groups = defaultdict(set)
    for room in payload["rooms"]:
        for a in room["ordered"]:
            groups[a["semester"]].add((a["branch"], a["subject_name"], a["subject_code"]))
    for semester, papers in sorted(groups.items()):
        widths = [16, 20, 37, 18, 14, 28, 18, 27, 27, 20, 24]
        year = year_label(semester).replace(" yr", "").upper()
        exam = payload.get("exam_type") or "EXAMINATION"
        rows, spans = full_rows([INSTITUTE_HEADING, f"RECEIVING OF EVALUATED ANSWER SHEETS {academic_session(payload['exam_date'])}",
                                 f"{year} YEAR {exam} | Date : {payload['exam_date']} | {payload['shift']}",
                                 "COLLECTION SHEET"], len(widths))
        rows.append(["COURSE", "BRANCH", "Subject Name", "Subject Code", "Code", "Name of Subject Teacher",
                     "No. of Copies Issued", "Answer Sheet Issuing Date with Signature",
                     "Answer Sheet Submission Date with Signature", "No. of Copies Received", "Receiver Signature"])
        rows.extend([["B.TECH", branch, name, code, "", "", "", "", "", "", ""] for branch, name, code in sorted(papers)])
        yield f"Semester {semester}", rows, widths, spans, range(5)


def memo_forms(payload, room_nos=None):
    for room in payload["rooms"]:
        if room_nos and room["room_no"] not in room_nos:
            continue
        classes = sorted({(a["semester"], a["branch"], a["section"], a["subject_code"], a["subject_name"])
                          for a in room["ordered"]})
        for start in range(0, len(classes), 6):
            rows, spans = full_rows([INSTITUTE, f"Date: {payload['exam_date']}    Shift: Morning "
                                     f"{'[X]' if payload['shift'] == 'Morning' else '[ ]'}    Evening "
                                     f"{'[X]' if payload['shift'] == 'Evening' else '[ ]'}    Room No.: {room['room_no']}"
                                     + (f"    ({payload['shift']})" if payload["shift"] not in ("Morning", "Evening") else "")], 7)
            rows.append(["Sr. No.", "Sem.", "College / Branch / Section", "Subject Name & Code", "No. of Copies Issued",
                         "No. of Copies Used", "No. of Copies Returned"])
            rows.extend([[number, roman(semester), " / ".join(filter(None, [branch, section])),
                          f"{name} ({code})", "", "", ""]
                         for number, (semester, branch, section, code, name) in enumerate(classes[start:start + 6], start + 1)])
            yield room["room_no"], rows, [13, 13, 28, 62, 18, 18, 24], spans, range(3)


def mapping_pdf(payload):
    story = []
    for _, lines in mapping_forms(payload):
        if story:
            story.append(PageBreak())
        for index, line in enumerate([*lines, "No. of Copies: ____________________"]):
            size = 27 if index in (0, 4) else 12
            style = ParagraphStyle("cover", fontName="Times-Bold", fontSize=size, leading=size + 4,
                                   spaceAfter=11, alignment=TA_CENTER)
            story.append(Paragraph(escape(line), style) if line else Spacer(1, 20))
    return pdf(story, "Mapping Sheet")


def distribution_pdf(payload):
    story = []
    for _, rows, widths, spans, bold in distribution_forms(payload):
        if story:
            story.append(PageBreak())
        grid = form(rows, widths, spans=spans, bold=bold)
        grid.repeatRows = 5
        story.append(grid)
    return pdf(story, "Distribution Sheet", wide=True)


MEMO_SIGNATURES = "Signature of Invigilator 1 _________________     Signature of Invigilator 2 _________________"


def room_memo_pdf(payload, room_nos=None):
    story = []
    style = ParagraphStyle("memo-footer", fontName="Times-Bold", fontSize=9, leading=13)
    office = ParagraphStyle("memo-office", parent=style, alignment=TA_RIGHT)
    for _, rows, widths, spans, bold in memo_forms(payload, room_nos):
        if story:
            story.append(PageBreak())
        for copy in range(2):
            if copy:
                story.extend([Spacer(1, 11), Paragraph("." * 171, style), Spacer(1, 11)])
            story.extend([form(rows, widths, spans=spans, bold=bold, height=19, memo=True), Spacer(1, 10),
                          Paragraph(MEMO_SIGNATURES, style), Paragraph("EXAMINATION CELL", office)])
    return pdf(story, "Room Memo")


def attendance_forms(payload, room_nos=None):
    widths = [10, 11, 29, 38, 23, 19, 21, 26]
    for room in payload["rooms"]:
        number = room["room_no"]
        if room_nos and number not in room_nos:
            continue
        rows, spans = full_rows([
            INSTITUTE_HEADING,
            "EXAMINATION CELL - ATTENDANCE SHEET",
            f"Date: {payload['exam_date']}   |   Shift: {payload['shift']}   |   Room: {number}   |   Block: {room['block'] or '—'}",
        ], len(widths))
        rows.append(["S.No.", "Seat", "Roll No.", "Student Name", "Class / Year", "Paper", "Book No.", "Signature"])
        for index, student in enumerate(room["ordered"], 1):
            group = " / ".join(filter(None, [student["branch"], student["section"]]))
            rows.append([index, student["seat_label"], student["roll_no"], student["name"],
                         f"{group}\n{year_label(student['semester'])}", student["subject_code"], "", ""])
        footer = len(rows)
        rows.extend([
            ["Total allotted", "", len(room["ordered"]), "Present", "", "Absent", "", ""],
            ["Roll numbers of absentees", "", "", "", "", "", "", ""],
            ["Invigilator 1", "", "", "", "Invigilator 2", "", "", ""],
            ["Name:", "", "", "", "Name:", "", "", ""],
            ["Signature:", "", "", "", "Signature:", "", "", ""],
        ])
        spans.extend([
            ((0, footer), (1, footer)), ((6, footer), (7, footer)),
            ((0, footer + 1), (2, footer + 1)), ((3, footer + 1), (7, footer + 1)),
            ((0, footer + 2), (3, footer + 2)), ((4, footer + 2), (7, footer + 2)),
        ])
        for row in (footer + 3, footer + 4):
            spans.extend([((0, row), (1, row)), ((2, row), (3, row)),
                          ((5, row), (7, row))])
        yield number, rows, widths, spans, [0, 1, 2, 3, footer, footer + 2]


def attendance_pdf(payload, room_nos=None):
    story = []
    for _, rows, widths, spans, bold in attendance_forms(payload, room_nos):
        if story:
            story.append(PageBreak())
        grid = form(rows, widths, spans=spans, bold=bold, height=21, font=7.5)
        grid.repeatRows = 4
        grid.setStyle(TableStyle([
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("NOSPLIT", (0, -6), (-1, -1)),
        ]))
        story.append(grid)
    if not story:
        story.append(Paragraph("No allocations found for this session."))
    return pdf(story, "Attendance Sheet")


def report_excel(kind, payload, room_nos=None):
    if kind == "distribution":
        return excel(distribution_forms(payload))
    if kind == "mapping":
        sheets = []
        for name, lines in mapping_forms(payload):
            rows, spans = full_rows(lines, 2)
            sheets.append((name, [*rows, ["No. of Copies:", ""]], [87.5, 87.5], spans, [0, 4]))
        return excel(sheets, wide=False, grid=False)
    if kind == "attendance":
        return excel(attendance_forms(payload, room_nos), wide=False, repeat_rows=4)
    if kind == "memo":
        sheets = []
        for name, rows, widths, spans, bold in memo_forms(payload, room_nos):
            footer, footer_spans = full_rows([MEMO_SIGNATURES, "EXAMINATION CELL"], len(widths))
            for (x1, y1), (x2, y2) in footer_spans:
                spans.append(((x1, y1 + len(rows)), (x2, y2 + len(rows))))
            copy = rows + footer
            offset = len(copy) + 1
            merges = spans + [((x1, y1 + offset), (x2, y2 + offset)) for (x1, y1), (x2, y2) in spans]
            sheets.append((name, copy + [[""] * len(widths)] + copy, widths, merges,
                           [*bold, *(row + offset for row in bold)]))
        return excel(sheets, wide=False)

    sheets = []
    for room in payload["rooms"]:
        if room_nos and room["room_no"] not in room_nos:
            continue
        columns = [col for group in _seat_groups(room) for col in group]
        headers = ["Row", *[f"Column {col + 1}" for col in columns]]
        widths = [12, *([38] * len(columns))]
        data = []
        for row in range(room["rows"]):
            seats = [room["seats"].get((row, col)) for col in columns]
            data.append([row + 1, *[f"{a['seat_label']}  {a['roll_no']}\n{a['subject_code']}" if a else "" for a in seats]])
        rows, spans = full_rows([INSTITUTE, f"{kind.replace('-', ' ').title()} | Room {room['room_no']} | "
                                 f"{payload['exam_date']} {payload['shift']}"], len(headers))
        sheets.append((room["room_no"], rows + [headers] + data, widths, spans, range(3)))
    return excel(sheets)


def eligibility_excel(students, cutoff, status):
    title = "Eligible Students List" if status == "eligible" else "Detained Students List"
    headers = ["S.No.", "Roll No.", "Student Name", "Branch", "Semester", "Section", "Attendance (%)", "Manual allowance"]
    rows, spans = full_rows([INSTITUTE, title, f"Minimum Attendance: {cutoff:g}%"], len(headers))
    rows.append(headers)
    rows.extend([[n, a["roll_no"], a["name"], a["branch"], a["semester"], a["section"], a["attendance"],
                  "Yes" if a["attendance_override"] else ""]
                 for n, a in enumerate(students, 1)])
    return excel([(title, rows, [11, 27, 42, 23, 21, 16, 25, 27], spans, range(4))])
