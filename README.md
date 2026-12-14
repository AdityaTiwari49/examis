# CEMAS — Centralized Examination Management and Automated Seating Arrangement System

B.Tech project, Department of CSE (AIML), G.L. Bajaj Institute of Technology & Management, Greater Noida
(affiliated to Dr. A.P.J. Abdul Kalam Technical University, Lucknow), session 2026–27.

ExamEZ manages exam schedules, seating plans, attendance and exam reports. Admins upload students,
schedule papers and set up rooms. The Graph Coloring strategy applies repeatable room patterns and
rotates papers across rooms. Students look up their seats by roll number.

**Stack:** React 18 (Vite) frontend · Flask 3 JSON API · SQLAlchemy 2 ORM · MySQL (PyMySQL driver) ·
Pandas/OpenPyXL import · ReportLab PDFs · OpenPyXL Excel export.

## Exam rules (Sessions page → Exam rules)

| Rule | Default | Effect |
|---|---|---|
| **Keep same-paper students apart diagonally** | on | Adds both diagonals within each crossed cell. Between row bands, only straight front-to-back bridges connect seats. |
| **Seat only students who meet the attendance requirement** | on, 70 % | Students below the threshold need a manual allowance. Missing attendance is treated as eligible. |

Changing a rule marks previous plans as **Data changed**. Each generated plan records the rules it used.

The Generate page shows each room's minimum color count (χ). The simple plan assigns at most χ
different papers in each room. Rotating paper assignments across consecutive rooms distributes the
larger and smaller color classes without changing the location of those classes. If the available
patterns cannot seat every student, the remaining students are reported as unseated.

### Student year on every seat

Seat tiles show the year (Y2, Y4, …), the plan can **colour seats by year** instead of by paper (with a year legend),
and seating charts, attendance sheets, notice boards and the Excel workbook all include the year, so invigilators
can check at a glance that a student is in the right place.

### Attendance eligibility (`/eligibility`)

Upload an **attendance sheet** (Upload data → Attendance). A ready-made example for the sample students is in
`backend/sample_data/attendance.csv` / `.xlsx` (headers *S.No, Roll No, Student Name, Branch, Semester, Section,
Attendance (%)*; 109 of 1,385 students are below 70 %). The minimum columns are `roll_no, attendance` — values like `82`, `82%` or
`0.82` are all understood. Rows that also contain `name, branch, semester` register new students. The students
file may carry an `attendance` column too. The Eligibility page shows totals and a per-class summary, lists students
below the cut-off and downloads the **attendance-shortage list** as PDF (with sign-off lines) or CSV. A student who
looks up their seat sees why they have none.

## Room layouts: single seats and benches

Every room has a **layout**:

| Layout value | Meaning | Seats per row |
|---|---|---:|
| *(blank)* | single seats in a grid (`cols` seats per row) | cols |
| `2-3-2` | 2-seater bench · aisle · 3-seater bench · aisle · 2-seater bench | 7 |
| `3-3` | two 3-seater benches with one aisle | 6 |
| `3-2-3` | the sample seminar halls (C-SH1 to C-SH3) | 8 |

Neighbour rules used by the algorithm, the conflict count and the reports:
- students on the **same bench** are always neighbours (side by side);
- students **in front of and behind** each other are neighbours;
- students **across an aisle** are neighbours only if the room's `aisle_neighbours` is `yes`
  (the default; set `no` when aisles are wide enough that copying across them isn't a concern).

Optional **row bands** are row counts separated by dashes, such as `2-3-2` for a seven-row room.
Set them when adding or editing rooms, individually or in bulk. A blank value makes the whole room one
band. Open column aisles and row-band boundaries affect the room graph independently.

### Room designer (`/designer`, public)

A page anyone can use without signing in: choose rows, single seats or a bench pattern (presets 2-2-2,
2-3-2, 3-3, 3-2-3, 3-3-3, 2-2-2-2 or your own), whether aisles count, and the papers with their student counts.
It runs Sequential, Round-Robin and Graph Coloring on identical input, shows each room's colour-coded arrangement and
lets you download it as CSV. Signed-in staff can **save the layout as a real examination room**.

---

## Architecture

```
┌──────────── frontend/  React 18 + React Router (Vite) ─────────────────────────┐
│ Login · Sessions dashboard · Upload · Records · Seating plan · Compare ·       │
│ Seat lookup (public)            fetch('/api/...') with session cookie + CSRF   │
└───────────────────────────────────────┬────────────────────────────────────────┘
                                        │ JSON / PDF / XLSX
┌──────────── backend/  Flask JSON API (app.py) ─────────────────────────────────┐
│ auth + CSRF │ importer.py (Pandas) │ session builder │ allocator.py (Graph Coloring)     │
│ reports.py (ReportLab, OpenPyXL)   │ serves frontend/dist in production        │
└───────────────────────────────────────┬────────────────────────────────────────┘
                                        │ SQLAlchemy 2.0 ORM (models.py)
┌──────────── MySQL 8 / MariaDB  (SQLite for tests and quick demos) ─────────────┐
│ students · schedule · rooms · allocations · runs · admin_users · app_meta      │
└────────────────────────────────────────────────────────────────────────────────┘
```

`allocator.py` has no Flask or database imports. It takes plain `Candidate` and `Room` objects and returns
placements and metrics, so it can be tested and benchmarked on its own.

### Database guarantees (enforced by MySQL itself)

| Constraint | Effect |
|---|---|
| `allocations UNIQUE(exam_date, shift, room_no, seat_row, seat_col)` | no seat is double-booked |
| `allocations UNIQUE(exam_date, shift, roll_no)` | no candidate is seated twice in a session |
| `schedule UNIQUE(exam_date, shift, branch, semester)` | one paper per class per session |
| `rooms CHECK(n_rows > 0 AND n_cols > 0)`, InnoDB foreign keys | no invalid rooms or orphan allocations |

Uploads use `INSERT … ON DUPLICATE KEY UPDATE` (via SQLAlchemy's MySQL dialect), so uploading a corrected
file again updates records instead of duplicating them. Regenerating a session replaces its plan in **one
transaction**.

## Repository layout

```
cemas/
├── backend/
│   ├── app.py              Flask app factory + all /api routes; serves the React build
│   ├── models.py           SQLAlchemy ORM models and constraints
│   ├── database.py         DATABASE_URL handling, schema creation, admin seeding, upserts, CLI
│   ├── allocator.py        Graph Coloring + sequential + round-robin engine and metrics (framework-free)
│   ├── importer.py         CSV/XLSX reading, header normalisation, validation, upsert
│   ├── reports.py          ReportLab PDFs and OpenPyXL master workbook
│   ├── make_sample_data.py Deterministic dataset (1,385 students, 90 papers, 23 rooms)
│   ├── experiments.py      Benchmarks from Chapter 5 (+ optional Matplotlib charts)
│   ├── test_cases.py       76 tests: allocator, benches, diagonal rule, step-down, TC01–TC18, attendance, designer, migration
│   ├── sample_data/        students / schedule / rooms / attendance sheet as .csv and .xlsx
│   ├── requirements.txt
│   └── .env.example        copy to .env and fill in your MySQL details
├── frontend/
│   ├── src/
│   │   ├── main.jsx, App.jsx        router and providers
│   │   ├── api.js, context.jsx      fetch wrapper, auth/CSRF, flash messages, data hook
│   │   ├── components/              Layout (sidebar), SeatGrid (benches + aisles), shared UI
│   │   ├── pages/                   Login, Dashboard, Upload, Records, Eligibility, Plan, Compare, Lookup, Designer
│   │   └── styles.css               design tokens and responsive layout
│   ├── index.html, vite.config.js   dev server on :5173, proxies /api -> :5000
│   └── package.json
├── README.md
└── .gitignore
```

---

## Setup on Windows (PowerShell)

### 0. Install the prerequisites (once)

| Tool | Where to get it | Check |
|---|---|---|
| Python 3.10 or newer | python.org (tick “Add python.exe to PATH”) | `python --version` |
| Node.js 18 or newer (LTS) | nodejs.org | `node --version` |
| MySQL 8 Community Server | dev.mysql.com/downloads/installer (or XAMPP’s MySQL/MariaDB) | `mysql --version` |

### 1. Create the MySQL database and user (once)

Open **MySQL Command Line Client** (or `mysql -u root -p`) and run:

```sql
CREATE DATABASE cemas CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'cemas'@'localhost' IDENTIFIED BY 'choose-a-password';
GRANT ALL PRIVILEGES ON cemas.* TO 'cemas'@'localhost';
FLUSH PRIVILEGES;
```

CEMAS creates the tables itself on first start.

### 2. Backend (terminal 1)

```powershell
cd cemas\backend
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # allows activation in this window only
.venv\Scripts\Activate.ps1                                   # prompt now starts with (.venv)
pip install -r requirements.txt
copy .env.example .env
notepad .env          # set DATABASE_URL password, CEMAS_ADMIN_PASSWORD and CEMAS_SECRET_KEY
flask --app app db-info      # confirms the MySQL connection and creates the tables
python app.py                # API on http://127.0.0.1:5000
```

In Command Prompt (cmd), activate with `.venv\Scripts\activate.bat` instead.

### 3. Frontend (terminal 2)

```powershell
cd cemas\frontend
npm install
npm run dev                  # open http://localhost:5173
```

Sign in with the admin details from `.env`, open **Upload data**, press **Load sample data**, then press
**Generate** on any session.

### 4. Single-server mode (optional)

Build the React app once and Flask serves it too, so only one terminal is needed:

```powershell
cd cemas\frontend
npm run build                # creates frontend\dist
cd ..\backend
python app.py                # open http://127.0.0.1:5000
```

### Setup on macOS / Linux

The same steps, with `source .venv/bin/activate` to activate and `cp .env.example .env` to copy.

---

## Configuration (`backend/.env`)

| Variable | Example | Purpose |
|---|---|---|
| `DATABASE_URL` | `mysql+pymysql://cemas:pw@localhost:3306/cemas?charset=utf8mb4` | database connection |
| `CEMAS_ADMIN_USER` / `CEMAS_ADMIN_PASSWORD` | `admin` / *your password* | first admin, created only if none exists (stored as a salted hash) |
| `CEMAS_SECRET_KEY` | 64 random hex characters | signs the session cookie |
| `CEMAS_TEST_DATABASE_URL` | `mysql+pymysql://…/cemas_test` | optional disposable database for tests |

If `DATABASE_URL` is empty, CEMAS falls back to SQLite (`backend/instance/cemas.db`) and prints a notice.
This is handy for a quick demo without MySQL.

Useful commands (run in `backend` with the venv active):

```powershell
flask --app app db-info              # which database, and row counts per table
flask --app app init-db              # create tables / seed the admin (safe to repeat)
flask --app app create-admin admin   # set a new password (or create another admin)
```

## Tests

```powershell
cd cemas\backend
python -m unittest -v test_cases                     # 76 tests on a temporary SQLite database
```

To run the same suite against MySQL, create a separate, empty `cemas_test` database (the tests wipe it) and run:

```powershell
$env:CEMAS_TEST_DATABASE_URL = "mysql+pymysql://cemas:pw@localhost:3306/cemas_test?charset=utf8mb4"
python -m unittest -v test_cases
```

The suite covers minimum and strict coloring, cyclic room assignments, and functional cases TC01–TC18 from
Table 5.8 (auth, bad and good CSV/XLSX uploads, no double booking, every candidate seated once, capacity limits,
zero conflicts, re-run idempotency, lookup, protected downloads), CSRF, logout, records paging and the
“data changed” status.

## Experiments

```powershell
python make_sample_data.py --xlsx    # regenerate sample_data\ (deterministic)
python experiments.py --plots        # results\*.csv, results\summary.md, results\fig_*.png
```

Table 5.3 records the historical allocator benchmark. The experiment script reports current results,
including Graph Coloring room counts and utilisation.

## Input formats

| File | Required columns | Optional |
|---|---|---|
| Students | `roll_no, name, branch, semester` | `section`, `attendance` |
| Attendance | `roll_no, attendance` | `name, branch, semester, section` (registers new students) |
| Schedule | `exam_date, shift, subject_code, subject_name, branch, semester` | — |
| Rooms | `room_no, block, rows` and `cols` **or** `layout` | `priority` (default 1, lower is filled first), `layout` (e.g. `2-3-2`), `aisle_neighbours` (`yes`/`no`, default yes) |

## API reference

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/auth/me` | — | current user + CSRF token |
| POST | `/api/auth/login`, `/api/auth/logout` | — | sign in / out |
| GET | `/api/dashboard` | admin | KPIs, sessions with status, recent runs |
| POST | `/api/generate` | admin | `{exam_date, shift, strategy}` → seat a session |
| GET | `/api/upload/info` · POST `/api/upload/<students\|schedule\|rooms>` | admin | upload CSV/XLSX |
| POST | `/api/sample-data`, `/api/data/clear` | admin | load sample data / delete everything |
| GET | `/api/records/<tab>?q=&page=&…` | admin | search and filter records |
| GET | `/api/plan/<date>/<shift>` | admin | rooms, seats, colours, last run |
| GET | `/api/compare/<date>/<shift>?room=` | admin | all three strategies on identical input |
| GET | `/api/reports/<date>/<shift>/{seating-chart.pdf,attendance.pdf,notice-board.pdf,master.xlsx}` | admin | downloads (`?room=` for one room) |
| GET | `/api/lookup?roll_no=` | public | a student's papers, rooms and seats |
| GET/POST | `/api/settings` | admin | exam rules: `diagonal_rule`, `attendance_rule`, `attendance_cutoff` |
| GET | `/api/eligibility?status=&branch=&semester=&q=` | admin | eligibility summary and student list |
| GET | `/api/eligibility/debarred.pdf`, `.csv` | admin | attendance-shortage list |
| POST | `/api/designer/simulate` | public | `{rows, cols or layout, aisle_adjacent, papers:[{code,count}], rooms?}` → all strategies |
| POST | `/api/designer/save-room` | admin | save a designed layout as a room |
| GET | `/api/health` | — | liveness and database dialect |

State-changing requests must send the `X-CSRF-Token` header. The React client does this automatically.

## Graph Coloring

The room graph connects horizontal neighbours (subject to the aisle rule), consecutive rows
vertically, and both diagonals of each crossed cell within a band when diagonals are enabled.
A crossed cell is a four-vertex clique, so χ is exactly 4. With no crossed cell, the graph is bipartite
(χ = 2 if it has an edge, or 1 for an edgeless graph).

The allocator assigns each paper to a color class and fills that class column by column, front to back.
It rotates the paper queue and the color offset across successive rooms. This keeps the seat pattern
repeatable and preserves the adjacency constraints even when counts differ.

Use **Preview strategies** on Generate to inspect student placements without saving them. In the
preview, **Preview color pattern** displays the minimum room pattern if the color count is blank
or a strict K-coloring when a count is supplied. Strict K is a visualization for cases where more than
χ colors are desired. It uses a repeated modular pattern when applicable and can split independent
color classes to introduce additional colors. It checks seat coverage, distinct colors and every edge.
Construction and verification take O(V + E) time and O(V) space per room.

## Upgrading an existing database

Databases created by an earlier version are upgraded automatically on start-up: CEMAS adds any missing columns
(`rooms.layout`, `rooms.aisle_adjacent`, `rooms.row_bands`, `students.attendance` and the rule columns on `runs`) and prints
`Database upgraded: added …`. No data is lost and nothing needs to be run by hand.

Table 5.3 uses the historical side and front-to-back neighbour rule with attendance filtering disabled.

## Push to GitHub

```powershell
cd cemas
git init
git add .
git commit -m "CEMAS: React + Flask API + SQLAlchemy/MySQL exam seating with Graph Coloring"
git branch -M main
# create an empty repository named "cemas" on github.com first, then:
git remote add origin https://github.com/<your-username>/cemas.git
git push -u origin main
```

`.gitignore` already excludes `.env` (your passwords), `node_modules/`, `frontend/dist/`, virtual environments and local databases.

## Troubleshooting

| Problem | Fix |
|---|---|
| `source` is not recognized | You're on Windows. Use `.venv\Scripts\Activate.ps1` (see step 2). |
| “running scripts is disabled” | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first. |
| `Access denied for user 'cemas'@'localhost'` | The password in `DATABASE_URL` doesn't match the `CREATE USER` password. |
| `Can't connect to MySQL server on 'localhost'` | Start MySQL (Services → MySQL80 → Start, or the XAMPP control panel). |
| `Unknown database 'cemas'` | Run the `CREATE DATABASE` statement from step 1. |
| `'cryptography' package is required` | `pip install -r requirements.txt` again (MySQL 8 authentication needs it). |
| React page says it cannot reach the server | The backend isn't running. Start `python app.py` in terminal 1. |
| Port 5000 already in use | `$env:PORT=5050; python app.py`, then change the proxy target in `frontend/vite.config.js`. |
