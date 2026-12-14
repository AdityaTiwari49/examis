"""
allocator.py — CEMAS seat allocation engine.

Framework-independent: it receives plain lists of candidates and rooms and
returns placements plus quality metrics. No Flask, no SQL, no I/O, so it can
be unit-tested, benchmarked and swapped out on its own.

Strategies (all run on identical inputs):
    * "graph_coloring" Minimum-color room patterns with cyclic paper assignment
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
    consecutive rows. Optional row bands retain vertical bridges across band boundaries
    and restrict diagonal edges to seats within the same band.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict, deque
from functools import lru_cache
from dataclasses import dataclass, field, asdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

STRATEGIES: Dict[str, str] = {
    "graph_coloring": "Graph Coloring",
    "sequential": "Sequential",
    "round_robin": "Column Round-Robin",
}
DEFAULT_STRATEGY = "graph_coloring"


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

    row_bands: Tuple[int, ...] = ()    # () means one band covering all rows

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
    Smallest number of identical rooms in which the cyclic pattern seats everyone.
    Runs use the same room prefix, so binary search can find the first successful size.
    """
    def fits(n: int) -> bool:
        rooms = [Room(f"_{i}", template.rows, template.cols, i, "", template.layout, template.aisle_adjacent, template.row_bands)
                 for i in range(n)]
        _, unallocated = allocate_graph_coloring(candidates, rooms, diagonal)
        return not unallocated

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
        if r.row_bands and (sum(r.row_bands) != r.rows or min(r.row_bands) < 1):
            raise ValueError(f"Room {r.room_no}: row bands must add up to {r.rows} rows")
        names.add(r.room_no)


# --------------------------------------------------------------------------- #
# Strategy 1 — Graph coloring
# --------------------------------------------------------------------------- #
def parse_row_bands(value, rows: int) -> Tuple[int, ...]:
    if not value:
        return ()
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:-\d+)*", value.strip()):
        raise ValueError("Row bands must be positive counts separated by dashes, e.g. 2-3-2.")
    widths = tuple(int(part) for part in value.strip().split("-"))
    if min(widths) < 1 or sum(widths) != rows:
        raise ValueError(f"Row bands must add up to {rows} rows.")
    return widths if len(widths) > 1 else ()


@lru_cache(maxsize=256)
def band_boundaries(bands: Tuple[int, ...]) -> frozenset:
    boundaries, row = set(), 0
    for count in bands[:-1]:
        row += count
        boundaries.add(row)
    return frozenset(boundaries)


def seat_edges(room: Room, diagonal: bool):
    """Yield each undirected edge once, including bridges and optional crossed cells."""
    boundaries = band_boundaries(room.row_bands)
    for row in range(room.rows):
        for col in range(room.cols):
            seat = (row, col)
            if row + 1 < room.rows:
                yield seat, (row + 1, col)
            if room.lateral_ok(col):
                yield seat, (row, col + 1)
                if diagonal:
                    for other in (row - 1, row + 1):
                        if 0 <= other < room.rows and max(row, other) not in boundaries:
                            yield seat, (other, col + 1)


def minimum_colors(room: Room, diagonal: bool) -> int:
    """A crossed cell is K4. Without one, the graph is a bipartite grid or edgeless."""
    horizontal = any(room.lateral_ok(col) for col in range(room.cols - 1))
    vertical = room.rows > 1
    crossed_cell = vertical and len(band_boundaries(room.row_bands)) < room.rows - 1
    return 4 if diagonal and horizontal and crossed_cell else 2 if horizontal or vertical else 1


def verify_room_coloring(room: Room, diagonal: bool, colors: dict, expected_colors: int | None = None) -> int:
    """Check coverage for full patterns and return the count of equal-color edges."""
    if expected_colors is not None:
        seats = {(row, col) for row in range(room.rows) for col in range(room.cols)}
        if set(colors) != seats or len(set(colors.values())) != expected_colors:
            raise ValueError("The pattern does not cover every seat with the requested number of colors.")
    return sum(a in colors and b in colors and colors[a] == colors[b]
               for a, b in seat_edges(room, diagonal))


def room_color_pattern(room: Room, diagonal: bool, strict_colors: int | None = None) -> dict:
    """Construct a minimum or strict K pattern and verify it in O(V + E) time and O(V) space."""
    chi = minimum_colors(room, diagonal)
    target = chi if strict_colors is None else strict_colors
    if not chi <= target <= room.capacity:
        raise ValueError(f"Choose between {chi} and {room.capacity} colors for this room.")
    seats = [(row, col) for col in range(room.cols) for row in range(room.rows)]
    if chi == 4 and target >= 5:
        pattern = {(r, c): (r + 2 * c) % target for r, c in seats}
        if len(set(pattern.values())) == target:
            if verify_room_coloring(room, diagonal, pattern, target):
                raise RuntimeError("The room pattern contains a conflict.")
            return pattern
    # Splitting independent classes preserves a valid coloring even in narrow or fragmented grids.
    pattern = {(r, c): (r % 2) * 2 + c % 2 if chi == 4 else (r + c) % chi for r, c in seats}
    counts = Counter(pattern.values())
    next_color = chi
    for seat in seats:
        if next_color >= target:
            break
        old = pattern[seat]
        if counts[old] > 1:
            counts[old] -= 1
            pattern[seat] = next_color
            next_color += 1
    if verify_room_coloring(room, diagonal, pattern, target):
        raise RuntimeError("The room pattern contains a conflict.")
    return pattern


def allocate_graph_coloring(candidates: Sequence[Candidate], rooms: Sequence[Room], diagonal: bool = False):
    queues = _paper_queues(candidates)
    papers = sorted(queues, key=lambda code: (-len(queues[code]), code))
    cycle = deque(papers)
    placements = []
    for room_index, room in enumerate(order_rooms(rooms)):
        if not cycle:
            break
        classes = [[] for _ in range(minimum_colors(room, diagonal))]
        for seat, color in room_color_pattern(room, diagonal).items():
            classes[color].append(seat)
        # Rotate the paper queue and the color offset independently so uneven
        # class sizes in odd-width or odd-height rooms are shared across rooms.
        for i in range(min(len(cycle), len(classes))):
            paper = cycle.popleft()
            slots = classes[(i + room_index) % len(classes)]
            for row, col in slots:
                if not queues[paper]:
                    break
                candidate = queues[paper].popleft()
                placements.append(Placement(candidate.roll_no, paper, room.room_no, row, col))
            if queues[paper]:
                cycle.append(paper)
    return placements, [candidate for paper in papers for candidate in queues[paper]]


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
    "graph_coloring": allocate_graph_coloring,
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
                if (not room or max(row, row + dr) not in band_boundaries(room.row_bands)) and grid.get((rn, row + dr, col + 1)) == code:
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
    if strategy == "cagi":  # Compatibility for old API clients; CAGI is no longer run.
        strategy = DEFAULT_STRATEGY
    if strategy not in _DISPATCH:
        raise ValueError(f"Unknown strategy '{strategy}'. Choose from {sorted(_DISPATCH)}")
    candidates = list(candidates)
    rooms = list(rooms)
    _validate(candidates, rooms)
    t0 = time.perf_counter()
    placements, unallocated = _DISPATCH[strategy](candidates, rooms, diagonal)
    runtime_ms = (time.perf_counter() - t0) * 1000.0
    metrics = compute_metrics(candidates, rooms, placements, diagonal)
    metrics["rule_stepped_down"] = False
    metrics["runtime_ms"] = round(runtime_ms, 3)
    return AllocationResult(strategy, placements, unallocated, metrics)


def compare_all(candidates: Sequence[Candidate], rooms: Sequence[Room],
                diagonal: bool = False) -> Dict[str, AllocationResult]:
    """Run every strategy on identical inputs (order: baselines first, Graph Coloring last)."""
    return {s: allocate(candidates, rooms, s, diagonal) for s in ("sequential", "round_robin", DEFAULT_STRATEGY)}


if __name__ == "__main__":  # tiny demo: worked example of Table 4.1
    cands = ([Candidate(f"A{i}", "P1") for i in range(1, 6)]
             + [Candidate(f"B{i}", "P2") for i in range(1, 5)]
             + [Candidate(f"C{i}", "P3") for i in range(1, 4)])
    room = [Room("R1", rows=3, cols=4)]
    for s in ("sequential", "round_robin", DEFAULT_STRATEGY):
        res = allocate(cands, room, s)
        grid = {(p.row, p.col): p.roll_no for p in res.placements}
        print(f"\n{STRATEGIES[s]}  ->  {res.metrics}")
        for r in range(3):
            print("   " + "  ".join(f"{grid.get((r, c), '--'):>3}" for c in range(4)))
