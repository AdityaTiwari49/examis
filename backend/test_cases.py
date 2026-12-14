"""
test_cases.py — automated test suite for the CEMAS backend (Flask API + SQLAlchemy).

Part A  Unit tests for allocator.py (framework-independent engine)
Part B  Functional tests TC01–TC18 (Table 5.8 of the report) through the Flask test
        client against a fresh database, with CSRF protection ON
Part C  Extra API checks (security, invariants, records, outdated status) + importer tests

Database used by the tests
    default                       a temporary SQLite file (no server needed)
    CEMAS_TEST_DATABASE_URL=...   any SQLAlchemy URL, e.g. a MySQL test database:
        mysql+pymysql://cemas:password@localhost:3306/cemas_test?charset=utf8mb4
    (the test database is emptied — never point this at real data)

Run:   python -m unittest -v test_cases
"""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import time
import unittest

import pandas as pd
from openpyxl import load_workbook
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

import importer
from allocator import (Candidate, Room, allocate, compare_all, compute_metrics, seat_label)
from app import create_app
from make_sample_data import build_dataset
from models import Allocation, RoomModel, Run, Student, db

ADMIN_USER, ADMIN_PASS = "examcell", "S3cure-Test-Pass"
MORNING = ("2026-12-14", "Morning")
EVENING = ("2026-12-14", "Evening")
REPORTS = "/api/reports/2026-12-14/Morning"


def worked_example():
    """Table 4.1: 5 x P1, 4 x P2, 3 x P3 in one 3 x 4 room."""
    cands = ([Candidate(f"A{i}", "P1") for i in range(1, 6)]
             + [Candidate(f"B{i}", "P2") for i in range(1, 5)]
             + [Candidate(f"C{i}", "P3") for i in range(1, 4)])
    return cands, [Room("R1", rows=3, cols=4)]


def grid_of(result, room="R1"):
    return {(p.row, p.col): p.roll_no for p in result.placements if p.room_no == room}


def balanced(n_papers, per_paper, prefix="P"):
    return [Candidate(f"{prefix}{p:02d}-{i:04d}", f"{prefix}{p:02d}")
            for p in range(n_papers) for i in range(per_paper)]


def assert_invariants(tc: unittest.TestCase, result, candidates, rooms):
    seats = [(p.room_no, p.row, p.col) for p in result.placements]
    tc.assertEqual(len(seats), len(set(seats)), "a seat was assigned twice")
    rolls = [p.roll_no for p in result.placements] + [c.roll_no for c in result.unallocated]
    tc.assertEqual(sorted(rolls), sorted(c.roll_no for c in candidates), "candidate lost or duplicated")
    by_room = {r.room_no: r for r in rooms}
    for p in result.placements:
        r = by_room[p.room_no]
        tc.assertTrue(0 <= p.row < r.rows and 0 <= p.col < r.cols, f"seat outside grid: {p}")
    paper = {c.roll_no: c.subject_code for c in candidates}
    for p in result.placements:
        tc.assertEqual(paper[p.roll_no], p.subject_code)


# =========================================================================== #
# Part A — allocator unit tests
# =========================================================================== #
class AllocatorUnitTests(unittest.TestCase):

    def test_seat_labels(self):
        self.assertEqual(seat_label(0, 0), "A1")
        self.assertEqual(seat_label(3, 2), "C4")
        self.assertEqual(seat_label(0, 25), "Z1")
        self.assertEqual(seat_label(9, 26), "AA10")

    def test_worked_example_sequential(self):
        c, r = worked_example()
        res = allocate(c, r, "sequential")
        g = grid_of(res)
        self.assertEqual([g[(0, j)] for j in range(4)], ["A1", "A2", "A3", "A4"])
        self.assertEqual([g[(2, j)] for j in range(4)], ["B4", "C1", "C2", "C3"])
        self.assertEqual(res.metrics["total_conflicts"], 8)

    def test_worked_example_round_robin(self):
        c, r = worked_example()
        res = allocate(c, r, "round_robin")
        g = grid_of(res)
        self.assertEqual([g.get((0, j)) for j in range(4)], ["A1", "B1", "C1", "B4"])
        self.assertIsNone(g.get((1, 3)))
        self.assertEqual(sorted(x.roll_no for x in res.unallocated), ["A4", "A5"])
        self.assertEqual(res.metrics["total_conflicts"], 6)
        self.assertEqual(res.metrics["lateral_conflicts"], 0)

    def test_minimum_and_strict_coloring_on_banded_grid(self):
        from collections import Counter
        from allocator import minimum_colors, room_color_pattern, seat_edges, verify_room_coloring
        room = Room("R", 7, 7, row_bands=(2, 3, 2))
        edges = set(seat_edges(room, True))
        self.assertIn(((1, 0), (2, 0)), edges)
        self.assertNotIn(((1, 0), (2, 1)), edges)
        self.assertIn(((2, 0), (3, 1)), edges)
        self.assertEqual(minimum_colors(room, True), 4)
        self.assertEqual(minimum_colors(Room("R", 2, 3, row_bands=(1, 1)), True), 2)
        self.assertEqual(minimum_colors(Room("R", 1, 1), True), 1)
        for k in (4, 5, 49):
            pattern = room_color_pattern(room, True, k)
            self.assertEqual(verify_room_coloring(room, True, pattern, k), 0)
        self.assertEqual(sorted(Counter(room_color_pattern(room, True, 5).values()).values()), [9, 10, 10, 10, 10])
        with self.assertRaises(ValueError):
            room_color_pattern(room, True, 3)

    def test_cyclic_paper_order_balances_odd_rooms(self):
        from collections import Counter
        cands = balanced(4, 49)
        rooms = [Room(f"R{i}", 7, 7, row_bands=(2, 3, 2)) for i in range(4)]
        res = allocate(cands, rooms, diagonal=True)
        self.assertEqual((len(res.placements), res.metrics["total_conflicts"]), (196, 0))
        for paper in {candidate.subject_code for candidate in cands}:
            counts = Counter(p.room_no for p in res.placements if p.subject_code == paper)
            self.assertEqual(sorted(counts.values()), [9, 12, 12, 16])


    def test_graph_coloring_zero_conflicts_with_spare_capacity(self):
        cands = balanced(5, 40)
        rooms = [Room(f"R{i}", 8, 6, priority=1) for i in range(6)]
        res = allocate(cands, rooms, "graph_coloring")
        assert_invariants(self, res, cands, rooms)
        self.assertEqual(res.metrics["total_conflicts"], 0)
        self.assertEqual(res.metrics["unallocated_count"], 0)

    def test_two_papers_form_checkerboard(self):
        cands = balanced(2, 24)
        rooms = [Room("R", 8, 6)]
        res = allocate(cands, rooms, "graph_coloring")
        self.assertEqual(res.metrics["total_conflicts"], 0)
        self.assertEqual(res.metrics["allocated_count"], 48)

    def test_single_paper_leaves_conflicting_seats_empty(self):
        cands = balanced(1, 12)
        rooms = [Room("R", 3, 4)]
        res = allocate(cands, rooms)
        assert_invariants(self, res, cands, rooms)
        self.assertEqual((res.metrics["allocated_count"], res.metrics["unallocated_count"],
                          res.metrics["total_conflicts"]), (6, 6, 0))

    def test_dominant_paper_uses_extra_room_not_conflicts(self):
        cands = [Candidate(f"D{i:03d}", "DOM") for i in range(60)] + balanced(2, 20, "S")
        rooms = [Room(f"R{i}", 8, 6) for i in range(4)]   # 192 seats for 100
        res = allocate(cands, rooms, "graph_coloring")
        assert_invariants(self, res, cands, rooms)
        self.assertEqual(res.metrics["total_conflicts"], 0)

    def test_over_capacity_reports_unallocated(self):
        cands = balanced(3, 30)
        rooms = [Room("R", 5, 6)]
        for s in ("graph_coloring", "sequential", "round_robin"):
            res = allocate(cands, rooms, s)
            assert_invariants(self, res, cands, rooms)
            self.assertEqual(res.metrics["allocated_count"] + res.metrics["unallocated_count"], 90)
            self.assertLessEqual(res.metrics["allocated_count"], 30)

    def test_rooms_filled_in_priority_order(self):
        cands = balanced(3, 10)
        rooms = [Room("LOW", 5, 6, priority=5), Room("HIGH", 5, 6, priority=1)]
        res = allocate(cands, rooms, "graph_coloring")
        self.assertEqual(list(dict.fromkeys(p.room_no for p in res.placements)), ["HIGH", "LOW"])

    def test_metrics_counting(self):
        from allocator import Placement
        pl = [Placement("a", "X", "R", 0, 0), Placement("b", "X", "R", 0, 1),
              Placement("c", "X", "R", 1, 0), Placement("d", "Y", "R", 1, 1)]
        m = compute_metrics([Candidate(x, "X") for x in "abcd"], [Room("R", 2, 2)], pl)
        self.assertEqual(m["total_conflicts"], 2)
        self.assertEqual(m["lateral_conflicts"], 1)
        self.assertEqual(m["utilisation_pct"], 100.0)

    def test_deterministic(self):
        cands = balanced(6, 37)
        rooms = [Room(f"R{i}", 10, 6) for i in range(5)]
        a = allocate(cands, rooms, "graph_coloring").placements
        b = allocate(list(reversed(cands)), list(reversed(rooms)), "graph_coloring").placements
        self.assertEqual(sorted(a, key=lambda p: p.roll_no), sorted(b, key=lambda p: p.roll_no))

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            allocate([Candidate("x", "P"), Candidate("x", "P")], [Room("R", 2, 2)])
        with self.assertRaises(ValueError):
            allocate([Candidate("x", "P")], [Room("R", 0, 2)])
        with self.assertRaises(ValueError):
            allocate([Candidate("x", "P")], [Room("R", 2, 2)], "random")

    def test_report_table_5_3_reproduced(self):
        """Sessions of 14 Dec 2026 must reproduce the report's deterministic metrics."""
        d = build_dataset()
        st, sc, ro = d["students"], d["schedule"], d["rooms"]
        rooms = [Room(r.room_no, int(r.rows), int(r.cols), int(r.priority), r.block) for r in ro.itertuples()]
        expected = {
            "Morning": {"sequential": (1534, 770), "round_robin": (837, 10), "graph_coloring": (0, 0), "rooms": 18, "util": 97.40},
            "Evening": {"sequential": (737, 370), "round_robin": (397, 5), "graph_coloring": (0, 0), "rooms": 10, "util": 93.75},
        }
        for shift, exp in expected.items():
            sess = sc[(sc["exam_date"] == "2026-12-14") & (sc["shift"] == shift)]
            j = st.merge(sess, on=["branch", "semester"])
            cands = [Candidate(x.roll_no, x.subject_code) for x in j.itertuples()]
            for s, res in compare_all(cands, rooms).items():
                m = res.metrics
                self.assertEqual((m["total_conflicts"], m["lateral_conflicts"]), exp[s], f"{shift} {s}")
                self.assertEqual(m["rooms_used"], exp["rooms"])
                self.assertAlmostEqual(m["utilisation_pct"], exp["util"], places=2)
                self.assertEqual(m["unallocated_count"], 0)


class BenchLayoutTests(unittest.TestCase):
    """Rooms described as benches, e.g. 2-3-2, with or without aisle neighbours."""

    def test_parse_layout(self):
        from allocator import parse_layout
        self.assertEqual(parse_layout("2-3-2"), (2, 3, 2))
        self.assertEqual(parse_layout(" 3 , 3 "), (3, 3))
        self.assertEqual(parse_layout(""), ())
        self.assertEqual(parse_layout("7"), ())           # one bench = plain grid
        with self.assertRaises(ValueError):
            parse_layout("2-0-2")
        with self.assertRaises(ValueError):
            parse_layout("2-3-2", cols=6)
        with self.assertRaises(ValueError):
            parse_layout("two-three")

    def test_lateral_neighbours(self):
        r = Room("H", 2, 7, layout=(2, 3, 2), aisle_adjacent=False)
        self.assertEqual([r.lateral_ok(c) for c in range(7)], [True, False, True, True, False, True, False])
        r2 = Room("H", 2, 7, layout=(2, 3, 2), aisle_adjacent=True)
        self.assertTrue(all(r2.lateral_ok(c) for c in range(6)))

    def test_bench_room_zero_conflicts_full(self):
        cands = balanced(2, 14)
        for aisle in (False, True):
            room = Room("H", 4, 7, layout=(2, 3, 2), aisle_adjacent=aisle)
            res = allocate(cands, [room], "graph_coloring")
            assert_invariants(self, res, cands, [room])
            self.assertEqual((res.metrics["allocated_count"], res.metrics["total_conflicts"]), (28, 0))

    def test_same_paper_across_aisle_is_not_a_conflict(self):
        from allocator import Placement
        room = Room("H", 1, 4, layout=(2, 2), aisle_adjacent=False)
        pl = [Placement("a", "X", "H", 0, 0), Placement("b", "Y", "H", 0, 1),
              Placement("c", "Y", "H", 0, 2), Placement("d", "X", "H", 0, 3)]
        m = compute_metrics([Candidate(x, "X") for x in "abcd"], [room], pl)
        self.assertEqual(m["total_conflicts"], 0)          # b|c sit either side of the aisle
        room2 = Room("H", 1, 4, layout=(2, 2), aisle_adjacent=True)
        self.assertEqual(compute_metrics([], [room2], pl)["total_conflicts"], 1)

    def test_aisle_edges_follow_the_room_rule(self):
        from allocator import seat_edges
        grid = Room("G", 2, 7)
        benches = Room("B", 2, 7, layout=(2, 3, 2), aisle_adjacent=False)
        across_aisle = ((0, 1), (1, 2))
        self.assertIn(across_aisle, set(seat_edges(grid, True)))
        self.assertNotIn(across_aisle, set(seat_edges(benches, True)))

    def test_three_seat_benches_baselines_and_invariants(self):
        cands = balanced(5, 37)
        rooms = [Room(f"S{i}", 10, 9, priority=i, layout=(3, 3, 3), aisle_adjacent=False) for i in range(3)]
        for s in ("sequential", "round_robin", "graph_coloring"):
            res = allocate(cands, rooms, s)
            assert_invariants(self, res, cands, rooms)
        self.assertEqual(allocate(cands, rooms, "graph_coloring").metrics["total_conflicts"], 0)

    def test_layout_must_match_cols(self):
        with self.assertRaises(ValueError):
            allocate([Candidate("x", "P")], [Room("R", 2, 6, layout=(2, 3, 2))])


class DiagonalRuleTests(unittest.TestCase):

    def test_graph_coloring_diagonal_zero_on_report_sessions(self):
        d = build_dataset()
        st, sc, ro = d["students"], d["schedule"], d["rooms"]
        from allocator import parse_layout
        rooms = [Room(r.room_no, int(r.rows), int(r.cols), int(r.priority), r.block, parse_layout(r.layout),
                      r.aisle_neighbours == "yes") for r in ro.itertuples()]
        for shift, n in (("Morning", 935), ("Evening", 450)):
            sess = sc[(sc["exam_date"] == "2026-12-14") & (sc["shift"] == shift)]
            cands = [Candidate(x.roll_no, x.subject_code) for x in st.merge(sess, on=["branch", "semester"]).itertuples()]
            edge = allocate(cands, rooms, "graph_coloring", diagonal=False).metrics
            diag = allocate(cands, rooms, "graph_coloring", diagonal=True).metrics
            self.assertGreater(edge["diagonal_conflicts"], 0)        # the original rule leaves diagonal pairs
            self.assertEqual((diag["total_conflicts"], diag["diagonal_conflicts"]), (0, 0))
            self.assertEqual(diag["allocated_count"], n)

    def test_diagonal_counting(self):
        from allocator import Placement
        pl = [Placement("a", "X", "R", 0, 0), Placement("b", "Y", "R", 0, 1),
              Placement("c", "Y", "R", 1, 0), Placement("d", "X", "R", 1, 1)]
        rooms = [Room("R", 2, 2)]
        self.assertEqual(compute_metrics([], rooms, pl)["total_conflicts"], 0)
        m = compute_metrics([], rooms, pl, diagonal=True)
        self.assertEqual((m["total_conflicts"], m["diagonal_conflicts"]), (2, 2))

    def test_diagonal_across_aisle_follows_aisle_rule(self):
        from allocator import Placement
        pl = [Placement("a", "X", "R", 0, 1), Placement("b", "X", "R", 1, 2)]   # diagonal across the aisle
        open_aisle = Room("R", 2, 4, layout=(2, 2), aisle_adjacent=False)
        tight = Room("R", 2, 4, layout=(2, 2), aisle_adjacent=True)
        self.assertEqual(compute_metrics([], [open_aisle], pl, diagonal=True)["total_conflicts"], 0)
        self.assertEqual(compute_metrics([], [tight], pl, diagonal=True)["total_conflicts"], 1)

    def test_rooms_needed_bound(self):
        from allocator import max_per_paper, rooms_needed
        r = Room("R", 8, 6)
        self.assertEqual((max_per_paper(r, False), max_per_paper(r, True)), (24, 12))
        self.assertEqual(rooms_needed([30, 10], r, diagonal=False), 2)    # 30 > 24 per room
        self.assertEqual(rooms_needed([30, 10], r, diagonal=True), 3)     # 30 > 12 per room x 2
        b = Room("B", 8, 7, layout=(2, 3, 2), aisle_adjacent=False)
        self.assertEqual(max_per_paper(b, True), 4 * (1 + 2 + 1))

    def test_two_papers_keep_the_diagonal_rule(self):
        cands = balanced(2, 300)
        rooms = [Room(f"R{i}", 7, 7, priority=i, layout=(2, 3, 2)) for i in range(13)]
        res = allocate(cands, rooms, diagonal=True)
        assert_invariants(self, res, cands, rooms)
        self.assertFalse(res.metrics["rule_stepped_down"])
        self.assertEqual(res.metrics["total_conflicts"], 0)
        self.assertGreater(res.metrics["unallocated_count"], 0)

    def test_fewest_rooms_is_exact(self):
        from allocator import fewest_rooms
        cands = balanced(2, 300)
        tpl = Room("T", 7, 7, layout=(2, 3, 2), aisle_adjacent=True)
        n_edge, n_diag = fewest_rooms(cands, tpl, False), fewest_rooms(cands, tpl, True)
        self.assertLess(n_edge, n_diag)
        for n, diag in ((n_edge, False), (n_diag, True)):
            rooms = [Room(f"R{i}", 7, 7, i, "", (2, 3, 2), True) for i in range(n)]
            m = allocate(cands, rooms, "graph_coloring", diagonal=diag).metrics
            self.assertEqual((m["unallocated_count"], m["total_conflicts"], m["rule_stepped_down"]), (0, 0, False))
            fewer = [Room(f"R{i}", 7, 7, i, "", (2, 3, 2), True) for i in range(n - 1)]
            mf = allocate(cands, fewer, "graph_coloring", diagonal=diag).metrics
            self.assertTrue(mf["unallocated_count"] > 0 or mf["total_conflicts"] > 0 or mf["rule_stepped_down"],
                            "one room fewer should not be enough")

    def test_roll_numbers_follow_seat_order(self):
        cands = balanced(4, 30)
        rooms = [Room(f"R{i}", 6, 6, priority=i) for i in range(4)]
        for diag in (False, True):
            res = allocate(cands, rooms, "graph_coloring", diagonal=diag)
            rank = {r.room_no: i for i, r in enumerate(rooms)}
            for code in {c.subject_code for c in cands}:
                seats = sorted((p for p in res.placements if p.subject_code == code),
                               key=lambda p: (rank[p.room_no], p.col, p.row))
                rolls = [p.roll_no for p in seats]
                self.assertEqual(rolls, sorted(rolls), f"{code} not in seat order")

    def test_uneven_papers_keep_an_unchanged_pattern(self):
        cands = [Candidate(f"D{i:03d}", "DOM") for i in range(30)] + balanced(1, 6, "S")
        m = allocate(cands, [Room("R", 6, 6)], diagonal=True).metrics
        self.assertEqual((m["allocated_count"], m["unallocated_count"], m["total_conflicts"]), (15, 21, 0))

    def test_diagonal_invariants_with_benches(self):
        cands = balanced(6, 41)
        rooms = [Room(f"S{i}", 10, 7, priority=i, layout=(2, 3, 2), aisle_adjacent=False) for i in range(4)]
        res = allocate(cands, rooms, "graph_coloring", diagonal=True)
        assert_invariants(self, res, cands, rooms)
        self.assertEqual(res.metrics["total_conflicts"], 0)


# =========================================================================== #
# Part B — functional tests TC01–TC18 through the Flask test client (JSON API)
# =========================================================================== #
class ApiTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cemas-test-")
        url = os.environ.get("CEMAS_TEST_DATABASE_URL") or "sqlite:///" + os.path.join(cls.tmp, "test.db")
        os.environ["CEMAS_ADMIN_USER"] = ADMIN_USER
        os.environ["CEMAS_ADMIN_PASSWORD"] = ADMIN_PASS
        cls.app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url,
                              "SECRET_KEY": "test-secret", "CSRF_ENABLED": True})
        with cls.app.app_context():       # start from an empty schema on every run
            db.drop_all()
            db.create_all()
            import database
            database.seed_admin()
            # Report configuration (Table 5.3 / 5.8): edge neighbours only, no attendance filter.
            # Tests for the newer rules switch them on explicitly.
            database.save_settings({"diagonal_rule": False, "attendance_rule": False})

    @classmethod
    def tearDownClass(cls):
        with cls.app.app_context():
            db.session.remove()
            db.engine.dispose()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("CEMAS_ADMIN_USER", None)
        os.environ.pop("CEMAS_ADMIN_PASSWORD", None)

    def setUp(self):
        self.client = self.app.test_client()
        self.token = self.client.get("/api/auth/me").get_json()["csrf"]

    # helpers ------------------------------------------------------------- #
    def post(self, url, json=None, **kw):
        headers = kw.pop("headers", {})
        headers.setdefault("X-CSRF-Token", self.token)
        if "data" in kw:
            return self.client.post(url, headers=headers, **kw)
        return self.client.post(url, json=json or {}, headers=headers, **kw)

    def login(self, user=ADMIN_USER, pw=ADMIN_PASS):
        r = self.post("/api/auth/login", {"username": user, "password": pw})
        if r.status_code == 200:
            self.token = r.get_json()["csrf"]
        return r

    def upload(self, kind, content: bytes, filename: str):
        return self.post(f"/api/upload/{kind}", data={"file": (io.BytesIO(content), filename)},
                         content_type="multipart/form-data")

    def generate(self, session=MORNING, strategy="graph_coloring"):
        return self.post("/api/generate", {"exam_date": session[0], "shift": session[1], "strategy": strategy})

    def q(self, stmt):
        with self.app.app_context():
            return db.session.execute(stmt).all()

    def one(self, stmt):
        with self.app.app_context():
            return db.session.execute(stmt).scalar()


class FunctionalTests(ApiTestBase):
    """Executed in name order on one shared database, mirroring Table 5.8."""

    def test_tc01_dashboard_requires_login(self):
        r = self.client.get("/api/dashboard")
        self.assertEqual(r.status_code, 401)
        self.assertIn("Sign in", r.get_json()["error"])

    def test_tc02_wrong_password(self):
        r = self.login(pw="wrong")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["error"], "Invalid username or password.")
        self.assertIsNone(self.client.get("/api/auth/me").get_json()["user"])

    def test_tc03_valid_login(self):
        r = self.login()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["user"], ADMIN_USER)
        self.assertEqual(self.client.get("/api/dashboard").status_code, 200)

    def test_tc04_students_missing_columns_rejected(self):
        self.login()
        r = self.upload("students", b"roll_no,name\n1,Asha\n", "bad.csv")
        self.assertEqual(r.status_code, 422)
        self.assertIn("missing required column(s): branch, semester", r.get_json()["summary"])

    def test_tc05_room_with_zero_rows_rejected(self):
        self.login()
        r = self.upload("rooms", b"room_no,block,rows,cols\nZ-1,Z,0,6\n", "rooms.csv")
        self.assertEqual(r.status_code, 422)
        self.assertIn("rows and cols must be positive", r.get_json()["summary"])
        self.assertEqual(self.one(select(func.count()).select_from(RoomModel).where(RoomModel.room_no == "Z-1")), 0)

    def test_tc06_students_excel_upload(self):
        self.login()
        df = pd.DataFrame({"Roll No": [f"99{n:011d}" for n in range(50)], "Name": ["Test"] * 50,
                           "Branch": ["TEST"] * 50, "Semester": ["Sem 1"] * 50})
        buf = io.BytesIO()
        df.to_excel(buf, index=False)
        r = self.upload("students", buf.getvalue(), "students.xlsx")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["stored"], 50)
        self.assertEqual(self.one(select(func.count()).select_from(Student).where(Student.branch == "TEST")), 50)
        with self.app.app_context():   # remove so the sample dataset counts stay exact
            db.session.execute(Student.__table__.delete().where(Student.branch == "TEST"))
            db.session.commit()

    def test_tc07_full_dataset_csv(self):
        self.login()
        d = build_dataset()
        for kind in ("students", "schedule", "rooms"):
            r = self.upload(kind, d[kind].to_csv(index=False).encode(), f"{kind}.csv")
            self.assertEqual(r.status_code, 200, r.get_json())
        self.upload("students", d["students"].to_csv(index=False).encode(), "students.csv")  # duplicates update
        self.assertEqual(self.one(select(func.count()).select_from(Student)), 1385)
        k = self.client.get("/api/dashboard").get_json()["kpis"]
        self.assertEqual((k["students"], k["papers"], k["capacity"], k["rooms"]), (1385, 90, 1368, 23))

    def test_tc08_generate_morning(self):
        self.login()
        r = self.generate()
        self.assertEqual(r.status_code, 200, r.get_json())
        n, u = self.q(select(func.count(), func.count(Allocation.roll_no.distinct()))
                      .where(Allocation.exam_date == MORNING[0], Allocation.shift == MORNING[1]))[0]
        self.assertEqual((n, u), (935, 935))
        self.assertEqual(r.get_json()["metrics"]["total_conflicts"], 0)

    def test_tc09_no_double_booked_seats(self):
        dup = self.one(select(func.count()).select_from(
            select(Allocation.exam_date).group_by(Allocation.exam_date, Allocation.shift, Allocation.room_no,
                                                  Allocation.seat_row, Allocation.seat_col)
            .having(func.count() > 1).subquery()))
        self.assertEqual(dup, 0)
        with self.app.app_context():   # and the database itself forbids it
            a = db.session.scalars(select(Allocation).limit(1)).first()
            other = db.session.scalars(select(Student.roll_no).where(Student.roll_no != a.roll_no).limit(1)).first()
            db.session.add(Allocation(exam_date=a.exam_date, shift=a.shift, roll_no=other, subject_code="X",
                                      room_no=a.room_no, seat_row=a.seat_row, seat_col=a.seat_col, seat_label="dup"))
            with self.assertRaises(IntegrityError):
                db.session.commit()
            db.session.rollback()

    def test_tc10_capacity_limits(self):
        bad = self.one(select(func.count()).select_from(Allocation)
                       .join(RoomModel, RoomModel.room_no == Allocation.room_no)
                       .where((Allocation.seat_row >= RoomModel.rows) | (Allocation.seat_col >= RoomModel.cols)))
        self.assertEqual(bad, 0)

    def test_tc11_zero_same_paper_neighbours(self):
        rows = self.q(select(Allocation.room_no, Allocation.seat_row, Allocation.seat_col, Allocation.subject_code)
                      .where(Allocation.exam_date == MORNING[0], Allocation.shift == MORNING[1]))
        grid = {(r[0], r[1], r[2]): r[3] for r in rows}
        conflicts = sum((grid.get((rm, i, j + 1)) == p) + (grid.get((rm, i + 1, j)) == p)
                        for (rm, i, j), p in grid.items())
        self.assertEqual(conflicts, 0)
        self.assertEqual(self.one(select(Run.conflicts).order_by(Run.id.desc()).limit(1)), 0)

    def test_tc12_regenerate_is_idempotent(self):
        self.login()
        stmt = (select(Allocation.roll_no, Allocation.room_no, Allocation.seat_label)
                .where(Allocation.exam_date == MORNING[0], Allocation.shift == MORNING[1]).order_by(Allocation.roll_no))
        before = [tuple(r) for r in self.q(stmt)]
        self.generate()
        after = [tuple(r) for r in self.q(stmt)]
        self.assertEqual(len(after), 935)
        self.assertEqual(before, after)

    def test_tc13_plan_room(self):
        self.login()
        d = self.client.get("/api/plan/2026-12-14/Morning").get_json()
        a101 = next(r for r in d["rooms"] if r["room_no"] == "A-101")
        self.assertEqual((a101["rows"], a101["cols"], a101["occupied"]), (8, 6, 48))
        self.assertEqual(sum(p["count"] for p in a101["papers"]), 48)
        self.assertEqual(sum(room["occupied"] for room in d["rooms"]), 935)
        self.assertTrue(all(code in d["colors"] for r in d["rooms"] for code in (p["code"] for p in r["papers"])))

    def test_tc14_download_pdfs(self):
        self.login()
        for url in (f"{REPORTS}/seating-chart.pdf", f"{REPORTS}/seating-chart.pdf?room=A-101",
                    f"{REPORTS}/attendance.pdf?room=A-101", f"{REPORTS}/attendance.pdf", f"{REPORTS}/notice-board.pdf"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual(r.mimetype, "application/pdf")
            self.assertTrue(r.data.startswith(b"%PDF"), url)

    def test_tc15_master_excel(self):
        self.login()
        r = self.client.get(f"{REPORTS}/master.xlsx")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        plan = self.client.get("/api/plan/2026-12-14/Morning").get_json()
        self.assertEqual(len(wb.sheetnames), 1 + len(plan["rooms"]))
        self.assertEqual(wb.sheetnames[0], "All Allocations")
        self.assertEqual(wb["All Allocations"].max_row - 4, 935)

    def test_tc16_lookup_valid_roll(self):
        row = self.q(select(Allocation.roll_no, Allocation.room_no, Allocation.seat_label)
                     .where(Allocation.exam_date == MORNING[0], Allocation.shift == MORNING[1])
                     .order_by(Allocation.roll_no).limit(1))[0]
        d = self.app.test_client().get(f"/api/lookup?roll_no={row[0]}").get_json()   # no login
        self.assertEqual(d["student"]["roll_no"], row[0])
        self.assertEqual(len(d["papers"]), 5)
        first = next(p for p in d["papers"] if p["exam_date"] == MORNING[0])
        self.assertEqual((first["room_no"], first["seat_label"]), (row[1], row[2]))
        self.assertIsNotNone(first["rows"])

    def test_tc17_lookup_invalid_roll(self):
        d = self.app.test_client().get("/api/lookup?roll_no=0000000000000").get_json()
        self.assertIsNone(d["student"])

    def test_tc18_reports_require_login(self):
        anon = self.app.test_client()
        for kind in ("seating-chart.pdf", "master.xlsx", "attendance.pdf", "notice-board.pdf"):
            self.assertEqual(anon.get(f"{REPORTS}/{kind}").status_code, 401, kind)


# =========================================================================== #
# Part C — additional API checks
# =========================================================================== #
class ExtraApiTests(ApiTestBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        c = cls.app.test_client()
        tok = c.get("/api/auth/me").get_json()["csrf"]
        tok = c.post("/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASS},
                     headers={"X-CSRF-Token": tok}).get_json()["csrf"]
        c.post("/api/sample-data", headers={"X-CSRF-Token": tok})

    def test_csrf_blocks_forged_post(self):
        self.login()
        r = self.client.post("/api/generate", json={"exam_date": "2026-12-14", "shift": "Morning"})
        self.assertEqual(r.status_code, 400)
        r = self.post("/api/generate", {"exam_date": "2026-12-14", "shift": "Morning"}, headers={"X-CSRF-Token": "nope"})
        self.assertEqual(r.status_code, 400)

    def test_logout_ends_session(self):
        self.login()
        self.post("/api/auth/logout")
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)

    def test_all_strategies_respect_invariants(self):
        self.login()
        for session in (MORNING, EVENING, ("2026-12-18", "Evening")):
            for strategy in ("sequential", "round_robin", "graph_coloring"):
                r = self.generate(session, strategy)
                self.assertEqual(r.status_code, 200)
                n, u = self.q(select(func.count(), func.count(Allocation.roll_no.distinct()))
                              .where(Allocation.exam_date == session[0], Allocation.shift == session[1]))[0]
                self.assertEqual(n, u)
                self.assertEqual(n, 935 if session[1] == "Morning" else 450, f"{session} {strategy}")

    def test_compare_endpoint_matches_report(self):
        self.login()
        d = self.client.get("/api/compare/2026-12-14/Morning").get_json()
        got = {s: (m["total_conflicts"], m["lateral_conflicts"]) for s, m in d["metrics"].items()}
        self.assertEqual(got, {"sequential": (1534, 770), "round_robin": (837, 10), "graph_coloring": (0, 0)})
        self.assertEqual(d["preview"]["room"]["room_no"], "A-101")
        self.assertEqual(len(d["preview"]["grids"]["graph_coloring"]), 48)

    def test_dashboard_sessions(self):
        self.login()
        d = self.client.get("/api/dashboard").get_json()
        self.assertEqual(len(d["sessions"]), 10)
        self.assertEqual(d["sessions"][0]["shift"], "Morning")        # Morning before Evening
        self.assertEqual({s["candidates"] for s in d["sessions"]}, {935, 450})

    def test_records_search_filters_and_paging(self):
        self.login()
        roll = self.one(select(Student.roll_no).limit(1))
        d = self.client.get(f"/api/records/students?q={roll}").get_json()
        self.assertEqual((d["total"], d["items"][0]["roll_no"]), (1, roll))
        d = self.client.get("/api/records/students?page=2").get_json()
        self.assertEqual((d["page"], d["pages"], len(d["items"])), (2, 28, 50))
        d = self.client.get("/api/records/rooms?block=C").get_json()
        self.assertEqual([r["room_no"] for r in d["items"]], ["C-SH1", "C-SH2", "C-SH3"])
        d = self.client.get("/api/records/schedule?exam_date=2026-12-14&shift=Evening").get_json()
        self.assertEqual(d["total"], 6)
        self.assertTrue(all(i["candidates"] > 0 for i in d["items"]))

    def test_unknown_session_and_room_404(self):
        self.login()
        self.assertEqual(self.client.get("/api/plan/2030-01-01/Morning").status_code, 404)
        self.generate()
        self.assertEqual(self.client.get(f"{REPORTS}/seating-chart.pdf?room=NOPE").status_code, 404)

    def test_reports_before_generation_conflict(self):
        self.login()
        self.assertEqual(self.client.get("/api/reports/2026-12-16/Evening/notice-board.pdf").status_code, 409)

    def test_upload_rejects_unsupported_type(self):
        self.login()
        r = self.upload("students", b"hello", "notes.txt")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Unsupported file type", r.get_json()["summary"])

    def test_outdated_status_after_data_change(self):
        self.login()
        self.generate(("2026-12-15", "Evening"))
        time.sleep(1.1)
        self.upload("rooms", b"room_no,block,rows,cols,priority\nA-101,A,8,6,1\n", "rooms.csv")
        s = next(x for x in self.client.get("/api/dashboard").get_json()["sessions"]
                 if (x["exam_date"], x["shift"]) == ("2026-12-15", "Evening"))
        self.assertEqual(s["status"], "outdated")

    def test_clear_requires_confirmation(self):
        self.login()
        self.assertEqual(self.post("/api/data/clear", {}).status_code, 400)

    def test_rooms_upload_with_layouts(self):
        self.login()
        csv = (b"room_no,block,rows,cols,layout,aisle_neighbours\n"
               b"L-1,L,6,,2-3-2,no\n"          # cols derived from the layout
               b"L-2,L,6,7,2-3-2,yes\n")
        r = self.upload("rooms", csv, "rooms.csv")
        self.assertEqual(r.status_code, 200, r.get_json())
        items = {i["room_no"]: i for i in self.client.get("/api/records/rooms?block=L").get_json()["items"]}
        self.assertEqual((items["L-1"]["cols"], items["L-1"]["layout"], items["L-1"]["aisle_adjacent"]), (7, "2-3-2", False))
        self.assertTrue(items["L-2"]["aisle_adjacent"])
        bad = self.upload("rooms", b"room_no,block,rows,cols,layout\nL-3,L,6,6,2-3-2\n", "rooms.csv")
        self.assertEqual(bad.status_code, 422)
        self.assertIn("has 7 seats per row but cols is 6", bad.get_json()["summary"])

    def test_sample_seminar_halls_have_benches(self):
        self.login()
        items = self.client.get("/api/records/rooms?block=C").get_json()["items"]
        self.assertEqual({(i["layout"], i["aisle_adjacent"]) for i in items}, {("3-2-3", False)})

    def test_designer_simulate_public(self):
        anon = self.app.test_client()
        tok = anon.get("/api/auth/me").get_json()["csrf"]
        body = {"rows": 8, "layout": "2-3-2", "aisle_adjacent": False, "diagonal": False,
                "papers": [{"code": "A", "count": 60}, {"code": "B", "count": 55}, {"code": "C", "count": 40}]}
        r = anon.post("/api/designer/simulate", json=body, headers={"X-CSRF-Token": tok})
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertEqual((d["room"]["cols"], d["room"]["capacity"], d["suggested_rooms"]), (7, 56, 4))
        self.assertEqual(d["metrics"]["graph_coloring"]["total_conflicts"], 0)
        self.assertEqual(len(d["placements"]["graph_coloring"]), 155)
        self.assertGreater(d["metrics"]["sequential"]["total_conflicts"], 0)
        # diagonal rule: 3 papers can't fill rooms conflict-free -> automatic count adds rooms, conflicts stay 0
        dg = anon.post("/api/designer/simulate", json={**body, "diagonal": True}, headers={"X-CSRF-Token": tok}).get_json()
        self.assertGreater(dg["suggested_rooms"], dg["min_rooms"])
        self.assertEqual(dg["suggested_rooms"], dg["rooms_conflict_free"]["diagonal"])
        self.assertFalse(dg["metrics"]["graph_coloring"]["rule_stepped_down"])
        self.assertEqual(dg["metrics"]["graph_coloring"]["total_conflicts"], 0)
        self.assertEqual(dg["metrics"]["graph_coloring"]["unallocated_count"], 0)
        bad = anon.post("/api/designer/simulate", json={**body, "layout": "2-x"}, headers={"X-CSRF-Token": tok})
        self.assertEqual(bad.status_code, 400)
        none = anon.post("/api/designer/simulate", json={**body, "papers": []}, headers={"X-CSRF-Token": tok})
        self.assertEqual(none.status_code, 400)

    def test_designer_save_room_requires_login_then_saves(self):
        anon = self.app.test_client()
        tok = anon.get("/api/auth/me").get_json()["csrf"]
        body = {"room_no": "d-9", "block": "d", "priority": 5, "rows": 6, "layout": "3-3", "aisle_adjacent": False}
        self.assertEqual(anon.post("/api/designer/save-room", json=body, headers={"X-CSRF-Token": tok}).status_code, 401)
        self.login()
        r = self.post("/api/designer/save-room", body)
        self.assertEqual(r.status_code, 200, r.get_json())
        room = r.get_json()["room"]
        self.assertEqual((room["room_no"], room["cols"], room["layout"], room["aisle_adjacent"]), ("D-9", 6, "3-3", False))

    def test_plan_and_lookup_carry_layout(self):
        self.login()
        with self.app.app_context():   # make the seminar halls the first choice so a session uses them
            db.session.execute(RoomModel.__table__.update().where(RoomModel.block == "C").values(priority=0))
            db.session.commit()
        try:
            self.generate(EVENING)
            d = self.client.get("/api/plan/2026-12-14/Evening").get_json()
            first = d["rooms"][0]
            self.assertEqual((first["room_no"], first["layout"], first["aisle_adjacent"]), ("C-SH1", "3-2-3", False))
            self.assertEqual(d["run"]["conflicts"], 0)
            roll = first["seats"][0]["roll_no"]
            lk = self.client.get(f"/api/lookup?roll_no={roll}").get_json()
            self.assertIn("3-2-3", {p["layout"] for p in lk["papers"] if p["room_no"]})
            pdf = self.client.get("/api/reports/2026-12-14/Evening/seating-chart.pdf?room=C-SH1")
            self.assertTrue(pdf.data.startswith(b"%PDF"))
        finally:
            with self.app.app_context():
                db.session.execute(RoomModel.__table__.update().where(RoomModel.block == "C").values(priority=3))
                db.session.commit()

    def test_zz_migration_adds_layout_columns_to_old_rooms_table(self):
        import database
        with self.app.app_context():
            if database.dialect() != "sqlite":
                self.skipTest("migration rebuild check runs on SQLite only")
            # simulate a pre-layout database: rebuild rooms without the new columns
            db.session.execute(text("PRAGMA foreign_keys = OFF"))
            db.session.execute(text("CREATE TABLE rooms_old AS SELECT room_no, block, n_rows, n_cols, priority FROM rooms"))
            db.session.execute(text("DROP TABLE rooms"))
            db.session.execute(text("ALTER TABLE rooms_old RENAME TO rooms"))
            db.session.commit()
            added = database.migrate_schema()
            self.assertEqual(set(added), {"rooms.layout", "rooms.aisle_adjacent", "rooms.row_bands"})
            self.assertEqual(database.migrate_schema(), [])            # idempotent
            row = db.session.execute(text("SELECT layout, aisle_adjacent FROM rooms LIMIT 1")).first()
            self.assertEqual((row[0], bool(row[1])), ("", True))
            db.session.execute(text("PRAGMA foreign_keys = ON"))

    def test_settings_roundtrip_and_validation(self):
        self.login()
        r = self.post("/api/settings", {"attendance_cutoff": 150})
        self.assertEqual(r.status_code, 400)
        d = self.post("/api/settings", {"attendance_cutoff": 72.5}).get_json()
        self.assertEqual(d["attendance_cutoff"], 72.5)
        self.post("/api/settings", {"attendance_cutoff": 70})

    def test_attendance_rule_filters_candidates(self):
        self.login()
        self.post("/api/settings", {"attendance_rule": True, "attendance_cutoff": 70, "diagonal_rule": True})
        try:
            with self.app.app_context():
                debarred = db.session.execute(text(
                    "SELECT COUNT(*) FROM students s JOIN schedule c ON s.branch=c.branch AND s.semester=c.semester "
                    "WHERE c.exam_date='2026-12-14' AND c.shift='Morning' AND s.attendance < 70")).scalar()
            self.assertGreater(debarred, 0)
            r = self.generate(MORNING).get_json()
            self.assertEqual(r["metrics"]["candidates_count"], 935 - debarred)
            self.assertEqual(r["metrics"]["total_conflicts"], 0)
            self.assertTrue(r["metrics"]["diagonal_rule"])
            self.assertIn(f"{debarred} student(s) not seated: attendance below 70%", r["message"])
            low = self.q(select(Student.roll_no).where(Student.attendance < 70).limit(5))
            seated = self.one(select(func.count()).select_from(Allocation)
                              .where(Allocation.roll_no.in_([x[0] for x in low])))
            self.assertEqual(seated, 0)
            s = next(x for x in self.client.get("/api/dashboard").get_json()["sessions"]
                     if (x["exam_date"], x["shift"]) == MORNING)
            self.assertEqual((s["candidates"], s["registered"], s["debarred"]), (935 - debarred, 935, debarred))
            run = self.one(select(Run.excluded).order_by(Run.id.desc()).limit(1))
            self.assertEqual(run, debarred)
            # public lookup explains the shortage
            roll = low[0][0]
            lk = self.app.test_client().get(f"/api/lookup?roll_no={roll}").get_json()
            self.assertTrue(lk["eligibility"]["debarred"])
            self.assertEqual(lk["eligibility"]["cutoff"], 70)
        finally:
            self.post("/api/settings", {"attendance_rule": False, "diagonal_rule": False})

    def test_eligibility_page_and_downloads(self):
        self.login()
        d = self.client.get("/api/eligibility?status=debarred").get_json()
        self.assertGreater(d["totals"]["debarred"], 0)
        self.assertEqual(d["totals"]["total"], sum(c["total"] for c in d["classes"]))
        self.assertTrue(all(i["attendance"] < 70 for i in d["items"]))
        self.assertEqual(len(d["classes"]), 18)
        pdf = self.client.get("/api/eligibility/debarred.pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        csv = self.client.get("/api/eligibility/debarred.csv").data.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(len(csv) - 1, d["totals"]["debarred"])

    def test_attendance_sheet_upload(self):
        self.login()
        roll = self.one(select(Student.roll_no).order_by(Student.roll_no).limit(1))
        sheet = (f"Roll No,Attendance %\n{roll},64%\n9999999999999,90\n").encode()
        r = self.upload("attendance", sheet, "attendance.csv")
        self.assertEqual(r.status_code, 200, r.get_json())
        body = r.get_json()
        self.assertEqual(body["stored"], 1)
        self.assertTrue(any("not registered" in w for w in body["warnings"]))
        self.assertEqual(self.one(select(Student.attendance).where(Student.roll_no == roll)), 64.0)
        # fractions are recognised, and full rows register new students
        sheet2 = b"roll_no,name,branch,semester,attendance\n9999999999998,New Student,CSE,3,0.81\n9999999999997,Other,CSE,3,0.5\n"
        r2 = self.upload("attendance", sheet2, "att.csv").get_json()
        self.assertEqual(r2["stored"], 2)
        self.assertEqual(self.one(select(Student.attendance).where(Student.roll_no == "9999999999998")), 81.0)
        bad = self.upload("attendance", f"roll_no,attendance\n{roll},140\n".encode(), "a.csv")
        self.assertEqual(bad.status_code, 422)
        with self.app.app_context():
            db.session.execute(Student.__table__.delete().where(Student.roll_no.in_(["9999999999998", "9999999999997"])))
            db.session.commit()

    def test_sample_attendance_sheet_file(self):
        """sample_data/attendance.xlsx (teacher-style headers) sets attendance for every student."""
        self.login()
        with self.app.app_context():
            db.session.execute(Student.__table__.update().values(attendance=None))
            db.session.commit()
        with open(os.path.join(os.path.dirname(__file__), "sample_data", "attendance.xlsx"), "rb") as f:
            r = self.upload("attendance", f.read(), "attendance.xlsx")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["stored"], 1385)
        d = self.client.get("/api/eligibility").get_json()
        self.assertEqual((d["totals"]["missing"], d["totals"]["debarred"]), (0, 109))

    def test_plan_seats_carry_year(self):
        self.login()
        self.generate(MORNING)
        seat = self.client.get("/api/plan/2026-12-14/Morning").get_json()["rooms"][0]["seats"][0]
        self.assertEqual(seat["year"], (seat["semester"] + 1) // 2)

    def test_batch_generation_separate_rooms(self):
        """Seat 2 of 12 morning papers first, then the rest: separate rooms, first batch untouched."""
        self.login()
        sess = ("2026-12-15", "Morning")
        setup = self.client.get("/api/generate/2026-12-15/Morning/setup").get_json()
        codes = [p["code"] for p in setup["papers"]]
        self.assertEqual(len(codes), 12)
        batch1 = codes[:2]
        r = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "strategy": "graph_coloring", "papers": batch1})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["papers"], sorted(batch1))
        rows = self.q(select(Allocation.subject_code, Allocation.room_no, Allocation.roll_no)
                      .where(Allocation.exam_date == sess[0], Allocation.shift == sess[1]))
        self.assertEqual({x[0] for x in rows}, set(batch1))
        rooms1 = {x[1] for x in rows}
        first = sorted(rows)
        st = next(x for x in self.client.get("/api/dashboard").get_json()["sessions"] if (x["exam_date"], x["shift"]) == sess)
        self.assertEqual(st["status"], "partial")
        # second batch: the rest of the papers -> rooms of batch 1 are not used, batch 1 keeps its seats
        rest = codes[2:]
        r2 = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "strategy": "graph_coloring", "papers": rest})
        self.assertEqual(r2.status_code, 200, r2.get_json())
        rows2 = self.q(select(Allocation.subject_code, Allocation.room_no, Allocation.roll_no)
                       .where(Allocation.exam_date == sess[0], Allocation.shift == sess[1]))
        self.assertEqual(sorted(x for x in rows2 if x[0] in batch1), first)
        self.assertFalse({x[1] for x in rows2 if x[0] in rest} & rooms1)
        self.assertEqual(len(rows2), 935)
        st = next(x for x in self.client.get("/api/dashboard").get_json()["sessions"] if (x["exam_date"], x["shift"]) == sess)
        self.assertEqual(st["status"], "allocated")
        # regenerating batch 1 replaces only batch 1
        self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "strategy": "round_robin", "papers": batch1})
        rows3 = self.q(select(Allocation.subject_code, Allocation.room_no, Allocation.roll_no)
                       .where(Allocation.exam_date == sess[0], Allocation.shift == sess[1]))
        self.assertEqual(sorted(x for x in rows3 if x[0] in rest), sorted(x for x in rows2 if x[0] in rest))
        self.assertEqual(len(rows3), 935)
        run = self.client.get("/api/dashboard").get_json()["runs"][0]
        self.assertEqual(run["papers"], sorted(batch1))

    def test_batch_after_whole_session_plan_starts_afresh(self):
        """Whole session seated first, then a 2-paper batch: only those 2 papers stay seated, from the first rooms."""
        self.login()
        sess = ("2026-12-17", "Evening")
        self.generate(sess)
        setup = self.client.get("/api/generate/2026-12-17/Evening/setup").get_json()
        self.assertTrue(setup["whole_plan"])
        codes = [p["code"] for p in setup["papers"]]
        batch1 = codes[:2]
        r = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "strategy": "round_robin", "papers": batch1})
        self.assertEqual(r.status_code, 200, r.get_json())
        rows = self.q(select(Allocation.subject_code, Allocation.room_no)
                      .where(Allocation.exam_date == sess[0], Allocation.shift == sess[1]))
        self.assertEqual({x[0] for x in rows}, set(batch1))
        self.assertIn("A-101", {x[1] for x in rows})
        self.assertFalse(self.client.get("/api/generate/2026-12-17/Evening/setup").get_json()["whole_plan"])
        # the next batch keeps batch 1 and uses other rooms
        rooms1 = {x[1] for x in rows}
        r2 = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "strategy": "round_robin", "papers": codes[2:4]})
        self.assertEqual(r2.status_code, 200, r2.get_json())
        rows2 = self.q(select(Allocation.subject_code, Allocation.room_no)
                       .where(Allocation.exam_date == sess[0], Allocation.shift == sess[1]))
        self.assertEqual({x[0] for x in rows2}, set(codes[:4]))
        self.assertFalse({x[1] for x in rows2 if x[0] in codes[2:4]} & rooms1)

    def test_batch_room_selection_and_errors(self):
        self.login()
        sess = ("2026-12-16", "Morning")
        codes = [p["code"] for p in self.client.get("/api/generate/2026-12-16/Morning/setup").get_json()["papers"]]
        r = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "papers": codes[:1], "rooms": ["A-105"]})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual({x[0] for x in self.q(select(Allocation.room_no).where(
            Allocation.exam_date == sess[0], Allocation.shift == sess[1]))}, {"A-105"})
        # A-105 now holds another batch -> a different batch may not use it
        bad = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "papers": codes[1:2], "rooms": ["A-105"]})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("No free rooms", bad.get_json()["error"])
        unknown = self.post("/api/generate", {"exam_date": sess[0], "shift": sess[1], "papers": ["NOPE101"]})
        self.assertEqual(unknown.status_code, 400)
        setup = self.client.get("/api/generate/2026-12-16/Morning/setup").get_json()
        a105 = next(x for x in setup["rooms"] if x["room_no"] == "A-105")
        self.assertEqual(a105["papers_here"], codes[:1])
        p0 = next(x for x in setup["papers"] if x["code"] == codes[0])
        self.assertEqual((p0["rooms"], p0["seated"] > 0), (["A-105"], True))

    def test_generate_preview_does_not_save(self):
        self.login()
        before = self.one(select(func.count()).select_from(Allocation))
        codes = [p["code"] for p in self.client.get("/api/generate/2026-12-17/Morning/setup").get_json()["papers"]]
        d = self.post("/api/generate/preview", {"exam_date": "2026-12-17", "shift": "Morning", "papers": codes[:3]}).get_json()
        self.assertEqual(set(d["metrics"]), {"sequential", "round_robin", "graph_coloring"})
        self.assertEqual(d["metrics"]["graph_coloring"]["candidates_count"], d["candidates"])
        self.assertEqual(sum(len(room["seats"]) for room in d["graph_rooms"]), d["metrics"]["graph_coloring"]["allocated_count"])
        self.assertTrue(all(room["minimum_colors"] in (1, 2, 4) for room in d["graph_rooms"]))
        self.assertEqual(self.one(select(func.count()).select_from(Allocation)), before)

    def test_detained_downloads_renamed(self):
        self.login()
        pdf = self.client.get("/api/eligibility/debarred.pdf")
        self.assertIn("detained_students", pdf.headers["Content-Disposition"])
        csv = self.client.get("/api/eligibility/debarred.csv")
        self.assertIn("detained_students", csv.headers["Content-Disposition"])

    def test_health(self):
        d = self.client.get("/api/health").get_json()
        self.assertEqual(d["status"], "ok")


class ImporterTests(unittest.TestCase):

    def test_header_aliases_and_cleaning(self):
        df = pd.DataFrame({"Roll Number": ["2402300100001.0", "2402300100001", ""],
                           "Student Name": [" Asha ", "Asha K", "X"], "Branch": ["cse", "cse", "cse"],
                           "Sem": ["III", "3", "3"]})
        clean, res = importer.validate(df, "students")
        self.assertTrue(res.ok, res.errors)
        self.assertEqual(len(clean), 1)
        self.assertEqual(res.duplicates, 1)
        self.assertEqual(res.dropped_missing, 1)
        self.assertEqual(clean.iloc[0]["roll_no"], "2402300100001")
        self.assertEqual(clean.iloc[0]["semester"], 3)
        self.assertEqual(clean.iloc[0]["branch"], "CSE")

    def test_dates_and_shifts(self):
        self.assertEqual(importer.normalise_date("14/12/2026"), "2026-12-14")
        self.assertEqual(importer.normalise_date("2026-12-14 00:00:00"), "2026-12-14")
        self.assertEqual(importer.normalise_date("14-Dec-2026"), "2026-12-14")
        self.assertIsNone(importer.normalise_date("tomorrow"))
        self.assertEqual(importer.normalise_shift("FN"), "Morning")
        self.assertEqual(importer.normalise_shift("afternoon"), "Evening")

    def test_rooms_negative_cols_rejected(self):
        df = pd.DataFrame({"room_no": ["X"], "block": ["A"], "rows": ["5"], "cols": ["-2"]})
        _, res = importer.validate(df, "rooms")
        self.assertFalse(res.ok)

    def test_rooms_priority_defaults(self):
        df = pd.DataFrame({"room_no": ["x-1"], "block": ["a"], "rows": ["5"], "cols": ["6"]})
        clean, res = importer.validate(df, "rooms")
        self.assertTrue(res.ok)
        self.assertEqual((clean.iloc[0]["room_no"], clean.iloc[0]["priority"]), ("X-1", 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
