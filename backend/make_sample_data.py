"""
make_sample_data.py — synthetic but realistic AKTU-style evaluation dataset.

Matches Tables 5.1 and 5.2 of the project report:
    * 1,385 students: CSE, CSE-AIML, IT, ECE, ME, CE in semesters 3, 5, 7
    * 90 papers over 14–18 Dec 2026 (sem 3 & 7 -> Morning, sem 5 -> Evening)
      => every Morning session: 12 papers / 935 candidates
         every Evening session:  6 papers / 450 candidates
    * 23 rooms in Blocks A, B, C with 1,368 seats in total

Usage:
    python make_sample_data.py              # writes CSVs to ./sample_data/
    python make_sample_data.py --xlsx       # also writes .xlsx copies
    python make_sample_data.py --out DIR
The generator is deterministic (fixed seed), so every run gives the same data.
"""
from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

SEED = 2026
COLLEGE_CODE = "1920"

# branch -> (roll-number branch code, subject-code prefix, intake)
BRANCHES = {
    "CSE":      ("100", "BCS", 120),
    "CSE-AIML": ("164", "BAI", 120),
    "IT":       ("130", "BIT", 60),
    "ECE":      ("310", "BEC", 60),
    "ME":       ("400", "BME", 60),
    "CE":       ("000", "BCE", 60),
}

# Exact head-counts of Table 5.1 (branch -> {semester: students})
COUNTS = {
    "CSE":      {3: 119, 5: 115, 7: 119},
    "CSE-AIML": {3: 115, 5: 117, 7: 120},
    "IT":       {3: 57,  5: 56,  7: 59},
    "ECE":      {3: 56,  5: 53,  7: 56},
    "ME":       {3: 58,  5: 55,  7: 59},
    "CE":       {3: 57,  5: 54,  7: 60},
}

# Academic year 2026-27 (odd semester): admission year by semester
ADMISSION_YEAR = {3: 25, 5: 24, 7: 23}

SUBJECTS = {
    "CSE": {
        3: ["Data Structures", "Computer Organization and Architecture", "Discrete Structures and Theory of Logic", "Mathematics IV", "Universal Human Values"],
        5: ["Database Management System", "Compiler Design", "Design and Analysis of Algorithms", "Object Oriented System Design with C++", "Machine Learning Techniques"],
        7: ["Distributed Systems", "Cloud Computing", "Natural Language Processing", "Renewable Energy Resources", "Project Management"],
    },
    "CSE-AIML": {
        3: ["Data Structures", "Computer Organization and Architecture", "Discrete Structures and Theory of Logic", "Mathematics IV", "Python Programming"],
        5: ["Database Management System", "Machine Learning Techniques", "Design and Analysis of Algorithms", "Artificial Intelligence", "Statistical Computing"],
        7: ["Deep Learning", "Computer Vision", "Reinforcement Learning", "Big Data Analytics", "Project Management"],
    },
    "IT": {
        3: ["Data Structures", "Computer Organization and Architecture", "Discrete Structures and Theory of Logic", "Mathematics IV", "Technical Communication"],
        5: ["Database Management System", "Web Technology", "Design and Analysis of Algorithms", "Computer Networks", "Software Engineering"],
        7: ["Cryptography and Network Security", "Cloud Computing", "Internet of Things", "Data Warehousing and Mining", "Project Management"],
    },
    "ECE": {
        3: ["Electronic Devices", "Digital System Design", "Network Analysis and Synthesis", "Mathematics IV", "Signal System"],
        5: ["Integrated Circuits", "Microprocessor and Microcontroller", "Digital Signal Processing", "Antenna and Wave Propagation", "Control System"],
        7: ["VLSI Technology", "Optical Communication", "Wireless and Mobile Communication", "Embedded Systems", "Project Management"],
    },
    "ME": {
        3: ["Engineering Mechanics", "Thermodynamics", "Materials Engineering", "Mathematics IV", "Fluid Mechanics"],
        5: ["Heat and Mass Transfer", "Strength of Materials", "Industrial Engineering", "Manufacturing Processes", "Machine Design"],
        7: ["Automobile Engineering", "Refrigeration and Air Conditioning", "Power Plant Engineering", "Mechatronics", "Project Management"],
    },
    "CE": {
        3: ["Building Materials and Construction", "Engineering Mechanics", "Surveying and Geomatics", "Mathematics IV", "Fluid Mechanics"],
        5: ["Geotechnical Engineering", "Structural Analysis", "Quantity Estimation and Management", "Transportation Engineering", "Concrete Technology"],
        7: ["Design of Steel Structures", "Water Resources Engineering", "Environmental Engineering", "Bridge Engineering", "Project Management"],
    },
}

EXAM_START = date(2026, 12, 14)
EXAM_DAYS = 5
SHIFT_BY_SEM = {3: "Morning", 7: "Morning", 5: "Evening"}

ROOM_BLOCKS = [
    # block, room numbers, rows, cols, priority, bench layout, aisle neighbours?
    ("A", [f"A-{n}" for n in range(101, 111)], 8, 6, 1, "", True),        # single seats
    ("B", [f"B-{n}" for n in range(201, 211)], 10, 6, 2, "", True),       # single seats
    ("C", ["C-SH1", "C-SH2", "C-SH3"], 12, 8, 3, "3-2-3", False),          # seminar halls with benches
]

FIRST = ["Aarav", "Aditi", "Aditya", "Akash", "Aman", "Ananya", "Anjali", "Ankit", "Anushka", "Arjun",
         "Ayush", "Bhavya", "Deepak", "Devansh", "Divya", "Gaurav", "Harsh", "Ishaan", "Ishita", "Kabir",
         "Kavya", "Khushi", "Krishna", "Kunal", "Manish", "Meera", "Mohit", "Muskan", "Neha", "Nikhil",
         "Pooja", "Pranav", "Priya", "Rahul", "Raj", "Riya", "Rohan", "Sakshi", "Sanya", "Saurabh",
         "Shivam", "Shreya", "Simran", "Sneha", "Tanvi", "Tushar", "Utkarsh", "Vaibhav", "Varun", "Vinay",
         "Vivek", "Yash", "Zoya", "Mansi", "Ritika", "Abhishek", "Sachin", "Nandini", "Prachi", "Tanya"]
LAST = ["Sharma", "Verma", "Gupta", "Singh", "Yadav", "Mishra", "Pandey", "Tiwari", "Srivastava", "Chauhan",
        "Agarwal", "Jain", "Saxena", "Kumar", "Rastogi", "Tyagi", "Bansal", "Goel", "Mittal", "Chaudhary",
        "Rawat", "Negi", "Dubey", "Shukla", "Tripathi", "Kushwaha", "Maurya", "Khan", "Ansari", "Arora"]


def build_students(rng: random.Random) -> pd.DataFrame:
    rows = []
    for branch, (bcode, _prefix, intake) in BRANCHES.items():
        for sem, count in COUNTS[branch].items():
            serials = sorted(rng.sample(range(1, intake + 1), count))  # a few vacant seats
            for s in serials:
                roll = f"{ADMISSION_YEAR[sem]:02d}{COLLEGE_CODE}{bcode}{s:04d}"   # 13 digits
                section = "A" if intake <= 60 or s <= intake // 2 else "B"
                rows.append({
                    "roll_no": roll,
                    "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                    "branch": branch,
                    "semester": sem,
                    "section": section,
                })
    return pd.DataFrame(rows).sort_values("roll_no").reset_index(drop=True)


def build_schedule() -> pd.DataFrame:
    rows = []
    for branch, (_bcode, prefix, _intake) in BRANCHES.items():
        for sem in (3, 5, 7):
            for day in range(EXAM_DAYS):
                rows.append({
                    "exam_date": (EXAM_START + timedelta(days=day)).isoformat(),
                    "shift": SHIFT_BY_SEM[sem],
                    "subject_code": f"{prefix}{sem}{day + 1:02d}",
                    "subject_name": SUBJECTS[branch][sem][day],
                    "branch": branch,
                    "semester": sem,
                })
    df = pd.DataFrame(rows)
    df["_s"] = df["shift"].map({"Morning": 0, "Evening": 1})
    return df.sort_values(["exam_date", "_s", "subject_code"]).drop(columns="_s").reset_index(drop=True)


def build_rooms() -> pd.DataFrame:
    rows = []
    for block, numbers, r, c, prio, layout, aisle in ROOM_BLOCKS:
        for no in numbers:
            rows.append({"room_no": no, "block": block, "rows": r, "cols": c, "priority": prio,
                         "layout": layout, "aisle_neighbours": "yes" if aisle else "no"})
    return pd.DataFrame(rows)


def add_attendance(students: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    """Overall attendance %: most students 72–98 %, about 7 % below 70 % (attendance shortage)."""
    rng = random.Random(seed + 1)            # separate stream: roll numbers and names stay unchanged
    vals = []
    for _ in range(len(students)):
        if rng.random() < 0.07:
            vals.append(round(rng.uniform(45, 69.9), 1))
        else:
            vals.append(round(min(100.0, rng.gauss(85, 7) if rng.random() < 0.9 else rng.uniform(70, 100)), 1))
    out = students.copy()
    out["attendance"] = [max(70.0, v) if v >= 69.95 else v for v in vals]
    return out


def attendance_sheet(students: pd.DataFrame) -> pd.DataFrame:
    """The sheet a class coordinator would hand in: one row per student with overall attendance %."""
    df = students.sort_values(["branch", "semester", "roll_no"]).reset_index(drop=True)
    return pd.DataFrame({
        "S.No": range(1, len(df) + 1),
        "Roll No": df["roll_no"],
        "Student Name": df["name"],
        "Branch": df["branch"],
        "Semester": df["semester"],
        "Section": df["section"],
        "Attendance (%)": df["attendance"],
    })


def build_dataset(seed: int = SEED) -> dict:
    rng = random.Random(seed)
    return {"students": add_attendance(build_students(rng), seed), "schedule": build_schedule(), "rooms": build_rooms()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="sample_data", help="output folder (default: sample_data)")
    ap.add_argument("--xlsx", action="store_true", help="also write .xlsx versions")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data = build_dataset()
    for name, df in data.items():
        df.to_csv(out / f"{name}.csv", index=False)
        if args.xlsx:
            df.to_excel(out / f"{name}.xlsx", index=False)
    att = attendance_sheet(data["students"])
    att.to_csv(out / "attendance.csv", index=False)
    if args.xlsx:
        att.to_excel(out / "attendance.xlsx", index=False)
    print(f"Wrote {out}/attendance.csv ({len(att)} rows, {int((att['Attendance (%)'] < 70).sum())} below 70%)")
    st, sc, ro = data["students"], data["schedule"], data["rooms"]
    print(f"Wrote {out}/students.csv  ({len(st)} students)")
    print(f"Wrote {out}/schedule.csv  ({len(sc)} papers, "
          f"{sc.groupby(['exam_date', 'shift']).ngroups} sessions)")
    print(f"Wrote {out}/rooms.csv     ({len(ro)} rooms, {int((ro.rows * ro.cols).sum())} seats)")
    print("\nStudents per branch / semester:")
    print(st.pivot_table(index="branch", columns="semester", values="roll_no", aggfunc="count", margins=True))


if __name__ == "__main__":
    main()
