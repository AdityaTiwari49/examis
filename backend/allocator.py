"""
allocator.py — CEMAS seat allocation engine.

Framework-independent: it receives plain lists of candidates and rooms and
returns placements plus quality metrics. No Flask, no SQL, no I/O, so it can
be unit-tested, benchmarked and swapped out on its own.

Strategies (all run on identical inputs):
    * "cagi"        Proposed Constraint-Aware Greedy Interleaving
    * "sequential"  Baseline 1: sort by (paper, roll) and fill row by row
    * "round_robin" Baseline 2: whole columns given to papers in rotation

Seat coordinates are zero-based (row 0 = front row nearest the invigilator
desk, col 0 = leftmost column). Seat labels are column letter + 1-based row,
e.g. row 3, col 2 -> "C4".

Room layouts
    A plain room is a grid of single seats: every seat is a neighbour of the
    seats to its left, right, front and back.
    A bench room describes one row as bench widths separated by aisles, e.g.
    layout=(2, 3, 2) means a 2-seater bench, an aisle, a 3-seater, an aisle,
    a 2-seater (7 seats per row). Students on the same bench are always
    neighbours; students across an aisle are neighbours only when
    aisle_adjacent=True. Front/back neighbours are the same seat position in
    consecutive rows. CAGI's guarantee still holds because every neighbour
    pair is still a (left, right) or (front, back) pair of the grid.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from functools import lru_cache
from dataclasses import dataclass, field, asdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

STRATEGIES: Dict[str, str] = {
    "cagi": "Proposed CAGI",
    "sequential": "Sequential",
    "round_robin": "Column Round-Robin",
}
DEFAULT_STRATEGY = "cagi"


# --------------------------------------------------------------------------- #
# Data models
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Candidate:
    roll_no: str
    subject_code: str
    name: str = ""
    branch: str = ""


@dataclass(frozen=True)
class Room:
    room_no: str
    rows: int
    cols: int
    priority: int = 1
    block: str = ""
    layout: Tuple[int, ...] = ()        # bench widths per row, e.g. (2, 3, 2); () = plain grid
    aisle_adjacent: bool = True         # are students across an aisle neighbours?

    @property
    def capacity(self) -> int:
        return self.rows * self.cols

    def lateral_ok(self, col: int) -> bool:
        """True if seats `col` and `col + 1` in the same row are neighbours."""
        if col < 0 or col + 1 >= self.cols:
            return False
        if self.aisle_adjacent or not self.layout:
            return True
        return (col + 1) not in _aisle_starts(self.layout)

    @property
    def layout_label(self) -> str:
        return format_layout(self.layout) if self.layout else f"{self.cols} single seats"


@dataclass(frozen=True)
class Placement:
    roll_no: str
    subject_code: str
    room_no: str
    row: int
    col: int

    @property
    def label(self) -> str:
        return seat_label(self.row, self.col)


@dataclass
class AllocationResult:
    strategy: str
    placements: List[Placement]
    unallocated: List[Candidate]
    metrics: Dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "placements": [asdict(p) | {"label": p.label} for p in self.placements],
            "unallocated": [asdict(c) for c in self.unallocated],
            "metrics": dict(self.metrics),
        }


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def column_letters(col: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA (spreadsheet style)."""
    if col < 0:
        raise ValueError("column index must be >= 0")
    letters = ""
    n = col + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def seat_label(row: int, col: int) -> str:
    return f"{column_letters(col)}{row + 1}"


@lru_cache(maxsize=256)
def _aisle_starts(layout: Tuple[int, ...]) -> frozenset:
    """Column indexes that begin a new bench (i.e. have an aisle on their left)."""
    starts, c = set(), 0
    for width in layout[:-1]:
        c += width
        starts.add(c)
    return frozenset(starts)


def parse_layout(text, cols: Optional[int] = None) -> Tuple[int, ...]:
    """
    "2-3-2" / "2,3,2" / "2 3 2" -> (2, 3, 2).  "" or None -> () (plain grid).
    Raises ValueError for non-positive widths or a sum that disagrees with `cols`.
    """
    if text is None:
        return ()
    if isinstance(text, (list, tuple)):
        parts = [int(x) for x in text]
    else:
        t = str(text).strip()
        if not t or t.lower() in {"grid", "single", "none", "nan"}:
            return ()
        if not re.fullmatch(r"\d+(\s*[-,x+ ]\s*\d+)*", t):
            raise ValueError(f"layout '{t}' should look like 2-3-2 (bench widths separated by dashes)")
        parts = [int(x) for x in re.split(r"\s*[-,x+ ]\s*", t)]
    if any(p <= 0 for p in parts):
        raise ValueError("bench widths in a layout must be positive")
    if cols is not None and sum(parts) != cols:
        raise ValueError(f"layout {format_layout(tuple(parts))} has {sum(parts)} seats per row but cols is {cols}")
    if len(parts) == 1:
        return ()          # one bench spanning the whole row = plain grid
    return tuple(parts)


def format_layout(layout: Tuple[int, ...]) -> str:
    return "-".join(str(x) for x in layout)


def bench_of(room: Room, col: int) -> int:
    """Index of the bench (0-based) that column `col` belongs to."""
    if not room.layout:
        return 0
    c = 0
    for i, w in enumerate(room.layout):
        c += w
        if col < c:
            return i
    return len(room.layout) - 1


def max_per_paper(room: Room, diagonal: bool) -> int:
    """
    Most students of ONE paper a room can hold with no same-paper neighbours.
    Edge rule: a checkerboard (about half the seats). Diagonal rule: one seat in every 2x2 block
    (about a quarter). Aisles that don't count as neighbours split the row into independent benches.
    """
    benches = room.layout if (room.layout and not room.aisle_adjacent) else (room.cols,)
    if diagonal:
        return ((room.rows + 1) // 2) * sum((w + 1) // 2 for w in benches)
    return sum((room.rows * w + 1) // 2 for w in benches)


def rooms_needed(paper_sizes: Sequence[int], room: Room, diagonal: bool) -> int:
    """Lower bound on identical rooms for a conflict-free plan: enough seats AND room for the largest paper."""
    if not paper_sizes:
        return 0
    by_seats = -(-sum(paper_sizes) // room.capacity)
    by_largest = -(-max(paper_sizes) // max_per_paper(room, diagonal))
    return max(by_seats, by_largest)


def fewest_rooms(candidates: Sequence[Candidate], template: Room, diagonal: bool, max_rooms: int = 60) -> Optional[int]:
    """
    Smallest number of rooms like `template` in which CAGI seats everyone with ZERO conflicts under the
    given rule (found by actually running the main pass; binary search). None if more than max_rooms.
    """
    def fits(n: int) -> bool:
        rooms = [Room(f"_{i}", template.rows, template.cols, i, "", template.layout, template.aisle_adjacent)
                 for i in range(n)]
        _, queues, _, _ = _cagi_main_pass(candidates, rooms, diagonal)
        return not any(queues.values())

    lo = max(1, -(-len(candidates) // template.capacity))
    if not fits(max_rooms):
        return None
    hi = max_rooms
    while lo < hi:
        mid = (lo + hi) // 2
        if fits(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def order_rooms(rooms: Iterable[Room]) -> List[Room]:
    """Priority ascending, then room number (natural order) for determinism."""
    return sorted(rooms, key=lambda r: (r.priority, _natural_key(r.room_no)))


def _natural_key(text: str) -> Tuple:
    import re
    return tuple(int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(text)))


def _paper_queues(candidates: Sequence[Candidate]) -> Dict[str, deque]:
    groups: Dict[str, List[Candidate]] = defaultdict(list)
    for c in candidates:
        groups[c.subject_code].append(c)
    return {
        code: deque(sorted(group, key=lambda c: c.roll_no))
        for code, group in sorted(groups.items())
    }


def _validate(candidates: Sequence[Candidate], rooms: Sequence[Room]) -> None:
    seen = set()
    for c in candidates:
        if c.roll_no in seen:
            raise ValueError(f"Duplicate candidate in session: {c.roll_no}")
        seen.add(c.roll_no)
    names = set()
    for r in rooms:
        if r.rows <= 0 or r.cols <= 0:
            raise ValueError(f"Room {r.room_no} must have positive rows and cols")
        if r.room_no in names:
            raise ValueError(f"Duplicate room: {r.room_no}")
        if r.layout and sum(r.layout) != r.cols:
            raise ValueError(f"Room {r.room_no}: layout {format_layout(r.layout)} does not add up to {r.cols} columns")
        names.add(r.room_no)


# --------------------------------------------------------------------------- #
# Strategy 1 — Proposed CAGI
# --------------------------------------------------------------------------- #
def _cagi_main_pass(candidates: Sequence[Candidate], rooms: Sequence[Room], diagonal: bool):
    """Greedy column-major pass. Returns (placements, queues, grid, vacant)."""
    queues = _paper_queues(candidates)
    grid: Dict[Tuple[str, int, int], str] = {}
    placements: List[Placement] = []
    vacant: List[Tuple[Room, int, int]] = []

    def remaining() -> bool:
        return any(queues.values())

    for room in order_rooms(rooms):
        if not remaining():
            break
        rn = room.room_no
        for col in range(room.cols):
            if not remaining():
                break
            for row in range(room.rows):
                if not remaining():
                    break
                banned = {grid.get((rn, row - 1, col))}                        # front
                if room.lateral_ok(col - 1):
                    banned.add(grid.get((rn, row, col - 1)))                   # left
                    if diagonal:
                        banned.add(grid.get((rn, row - 1, col - 1)))           # front-left
                        banned.add(grid.get((rn, row + 1, col - 1)))           # back-left
                best_code: Optional[str] = None
                best_len = 0
                for code, q in queues.items():  # codes iterate in sorted order
                    n = len(q)
                    if n and code not in banned and n > best_len:
                        best_code, best_len = code, n
                if best_code is None:
                    vacant.append((room, row, col))
                    continue
                cand = queues[best_code].popleft()
                grid[(rn, row, col)] = best_code
                placements.append(Placement(cand.roll_no, best_code, rn, row, col))
    return placements, queues, grid, vacant


def allocate_cagi(candidates: Sequence[Candidate], rooms: Sequence[Room], diagonal: bool = False):
    """
    Constraint-Aware Greedy Interleaving (Algorithm 4.3 of the report).

    Main pass: rooms in priority order, seats column-major and front-to-back.
    When seat (r, c) is visited its LEFT (r, c-1) and FRONT (r-1, c) neighbours
    are already decided, its RIGHT and BACK neighbours are not. Ban the papers
    of the left and front neighbours (and, with the diagonal rule, front-left and
    back-left) and choose, among non-empty non-banned papers, the one with the
    largest remaining queue (ties: subject code). Every neighbour pair is checked
    exactly once -> zero conflicts if everyone is seated in the main pass.

    Rule step-down: if the diagonal rule cannot seat everyone (too few papers or
    rooms), the main pass is repeated with side + front/back only. This gives the
    classic alternating/checkerboard pattern instead of putting bench-mates or
    front/back pairs together.

    Relaxation: only if candidates are still waiting after that. Each one goes to
    the vacant seat where it does least harm — a side-by-side neighbour weighs
    100, front/back 10, diagonal 1.

    Finally each paper's roll numbers are laid out in seat order (column by
    column, room by room) so the chart reads like a hand-made one.
    """
    placements, queues, grid, vacant = _cagi_main_pass(candidates, rooms, diagonal)
    stepped_down = False
    if diagonal and any(queues.values()):
        alt = _cagi_main_pass(candidates, rooms, False)
        if sum(len(q) for q in alt[1].values()) < sum(len(q) for q in queues.values()):
            placements, queues, grid, vacant = alt
            stepped_down = True
    if any(queues.values()) and vacant:
        _relax(queues, grid, placements, vacant, diagonal)
    placements = _renumber_in_seat_order(placements, rooms)
    unallocated = [c for q in queues.values() for c in q]
    allocate_cagi.last_info = {"rule_stepped_down": stepped_down}
    return placements, unallocated


# Relaxation weights: side by side >> front/back >> diagonal
W_LATERAL, W_FRONT_BACK, W_DIAGONAL = 100, 10, 1


def _relax(queues, grid, placements, vacant, diagonal: bool) -> None:
    order = {(room.room_no, r, c): i for i, (room, r, c) in enumerate(vacant)}
    room_of = {(room.room_no, r, c): room for room, r, c in vacant}
    open_seats = set(order)
    # cost[seat][paper] = weighted count of same-paper neighbours if `paper` sat in `seat`
    cost = {seat: defaultdict(int) for seat in open_seats}

    def neighbours(room, rn, r, c):
        yield (rn, r - 1, c), W_FRONT_BACK
        yield (rn, r + 1, c), W_FRONT_BACK
        for dc, ok in ((-1, room.lateral_ok(c - 1)), (1, room.lateral_ok(c))):
            if ok:
                yield (rn, r, c + dc), W_LATERAL
                if diagonal:
                    yield (rn, r - 1, c + dc), W_DIAGONAL
                    yield (rn, r + 1, c + dc), W_DIAGONAL

    for seat in open_seats:
        rn, r, c = seat
        for nb, w in neighbours(room_of[seat], rn, r, c):
            code = grid.get(nb)
            if code is not None:
                cost[seat][code] += w

    while open_seats and any(queues.values()):
        best = None
        for seat in open_seats:
            cs = cost[seat]
            for code, q in queues.items():
                if q:
                    key = (cs.get(code, 0), -len(q), order[seat], code)
                    if best is None or key < best[0]:
                        best = (key, seat, code)
        _, seat, code = best
        cand = queues[code].popleft()
        grid[seat] = code
        placements.append(Placement(cand.roll_no, code, seat[0], seat[1], seat[2]))
        open_seats.discard(seat)
        rn, r, c = seat
        for nb, w in neighbours(room_of[seat], rn, r, c):   # neighbours are symmetric
            if nb in open_seats:
                cost[nb][code] += w


def _renumber_in_seat_order(placements: List[Placement], rooms: Sequence[Room]) -> List[Placement]:
    """
    Give each paper's seats to its candidates in roll-number order, following the seating order
    (rooms by priority, then column by column, front to back) — the way charts are drawn by hand.
    Which paper sits where is unchanged, so every conflict metric is unchanged.
    """
    rank = {r.room_no: i for i, r in enumerate(order_rooms(rooms))}
    seats_by_paper: Dict[str, List[Placement]] = defaultdict(list)
    for p in placements:
        seats_by_paper[p.subject_code].append(p)
    out: List[Placement] = []
    for code, ps in seats_by_paper.items():
        rolls = sorted(p.roll_no for p in ps)
        seats = sorted(ps, key=lambda p: (rank.get(p.room_no, 0), p.col, p.row))
        out += [Placement(roll, code, s.room_no, s.row, s.col) for roll, s in zip(rolls, seats)]
    return out

# --------------------------------------------------------------------------- #
# Strategy 2 — Sequential baseline (mirrors manual practice)
# --------------------------------------------------------------------------- #
def allocate_sequential(candidates: Sequence[Candidate], rooms: Sequence[Room], diagonal: bool = False):
    queue = deque(sorted(candidates, key=lambda c: (c.subject_code, c.roll_no)))
    placements: List[Placement] = []
    for room in order_rooms(rooms):
        if not queue:
            break
        for row in range(room.rows):
            if not queue:
                break
            for col in range(room.cols):
                if not queue:
                    break
                cand = queue.popleft()
                placements.append(Placement(cand.roll_no, cand.subject_code, room.room_no, row, col))
    return placements, list(queue)


# --------------------------------------------------------------------------- #
# Strategy 3 — Column round-robin baseline ([10], [16] in the report)
# --------------------------------------------------------------------------- #
def allocate_round_robin(candidates: Sequence[Candidate], rooms: Sequence[Room], diagonal: bool = False):
    """
    Papers are ordered by size (largest first, ties by code). A global column
    counter t walks over every column of every room; column t is given to
    active[t mod len(active)], where `active` is the ordered list of papers that
    still have candidates. The column is filled front-to-back; if the paper
    runs out mid-column the rest of that column stays vacant.

    When only one paper is left, it may not take two neighbouring columns:
    if the column to the left (same room, side-by-side neighbours) already
    holds that paper, this column is left empty, so the remaining paper
    occupies alternate columns.
    """
    queues = _paper_queues(candidates)
    order = sorted(queues, key=lambda code: (-len(queues[code]), code))
    placements: List[Placement] = []
    t = 0
    for room in order_rooms(rooms):
        if not any(queues.values()):
            break
        prev_code = None                      # paper in the previous column of this room
        for col in range(room.cols):
            active = [code for code in order if queues[code]]
            if not active:
                break
            code = active[t % len(active)]
            t += 1
            if len(active) == 1 and code == prev_code and room.lateral_ok(col - 1):
                prev_code = None              # leave this column empty
                continue
            prev_code = code
            q = queues[code]
            for row in range(room.rows):
                if not q:
                    break
                cand = q.popleft()
                placements.append(Placement(cand.roll_no, code, room.room_no, row, col))
    unallocated = [c for code in order for c in queues[code]]
    return placements, unallocated


_DISPATCH = {
    "cagi": allocate_cagi,
    "sequential": allocate_sequential,
    "round_robin": allocate_round_robin,
}


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def compute_metrics(candidates: Sequence[Candidate], rooms: Sequence[Room],
                    placements: Sequence[Placement], diagonal: bool = False) -> Dict[str, float]:
    """
    total_conflicts    same-paper neighbour pairs under the active rule
                       (side + front/back, plus diagonals when diagonal=True)
    lateral_conflicts  side-by-side pairs (same row / bench)
    diagonal_conflicts diagonal pairs — always reported, added to the total only with the diagonal rule
    """
    grid = {(p.room_no, p.row, p.col): p.subject_code for p in placements}
    by_no = {r.room_no: r for r in rooms}
    total = lateral = diag = 0
    for (rn, row, col), code in grid.items():
        room = by_no.get(rn)
        right_is_neighbour = room.lateral_ok(col) if room else True
        if right_is_neighbour:
            if grid.get((rn, row, col + 1)) == code:            # right neighbour (same row/bench)
                total += 1
                lateral += 1
            for dr in (-1, 1):                                  # front-right, back-right
                if grid.get((rn, row + dr, col + 1)) == code:
                    diag += 1
        if grid.get((rn, row + 1, col)) == code:                # back neighbour (same column)
            total += 1
    if diagonal:
        total += diag
    used = {p.room_no for p in placements}
    seats_used_rooms = sum(r.capacity for r in rooms if r.room_no in used)
    allocated = len(placements)
    return {
        "candidates_count": len(candidates),
        "allocated_count": allocated,
        "unallocated_count": len(candidates) - allocated,
        "rooms_used": len(used),
        "seats_in_used_rooms": seats_used_rooms,
        "utilisation_pct": round(allocated / seats_used_rooms * 100, 2) if seats_used_rooms else 0.0,
        "total_conflicts": total,
        "lateral_conflicts": lateral,
        "diagonal_conflicts": diag,
        "diagonal_rule": bool(diagonal),
    }


def count_conflicts(placements: Sequence[Placement]) -> Tuple[int, int]:
    m = compute_metrics([], [], placements)
    return m["total_conflicts"], m["lateral_conflicts"]


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def allocate(candidates: Sequence[Candidate], rooms: Sequence[Room],
             strategy: str = DEFAULT_STRATEGY, diagonal: bool = False) -> AllocationResult:
    if strategy not in _DISPATCH:
        raise ValueError(f"Unknown strategy '{strategy}'. Choose from {sorted(_DISPATCH)}")
    candidates = list(candidates)
    rooms = list(rooms)
    _validate(candidates, rooms)
    t0 = time.perf_counter()
    allocate_cagi.last_info = {"rule_stepped_down": False}
    placements, unallocated = _DISPATCH[strategy](candidates, rooms, diagonal)
    runtime_ms = (time.perf_counter() - t0) * 1000.0
    metrics = compute_metrics(candidates, rooms, placements, diagonal)
    metrics["rule_stepped_down"] = bool(strategy == "cagi" and allocate_cagi.last_info["rule_stepped_down"])
    metrics["runtime_ms"] = round(runtime_ms, 3)
    return AllocationResult(strategy, placements, unallocated, metrics)


def compare_all(candidates: Sequence[Candidate], rooms: Sequence[Room],
                diagonal: bool = False) -> Dict[str, AllocationResult]:
    """Run every strategy on identical inputs (order: baselines first, CAGI last)."""
    return {s: allocate(candidates, rooms, s, diagonal) for s in ("sequential", "round_robin", "cagi")}


if __name__ == "__main__":  # tiny demo: worked example of Table 4.1
    cands = ([Candidate(f"A{i}", "P1") for i in range(1, 6)]
             + [Candidate(f"B{i}", "P2") for i in range(1, 5)]
             + [Candidate(f"C{i}", "P3") for i in range(1, 4)])
    room = [Room("R1", rows=3, cols=4)]
    for s in ("sequential", "round_robin", "cagi"):
        res = allocate(cands, room, s)
        grid = {(p.row, p.col): p.roll_no for p in res.placements}
        print(f"\n{STRATEGIES[s]}  ->  {res.metrics}")
        for r in range(3):
            print("   " + "  ".join(f"{grid.get((r, c), '--'):>3}" for c in range(4)))
