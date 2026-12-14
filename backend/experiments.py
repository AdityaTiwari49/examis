"""
experiments.py — benchmark the three allocation strategies (Chapter 5 of the report).

Experiments
  1. Real sessions     every session of the sample dataset (Table 5.3)
  2. Scalability       500 … 10,000 candidates, 10 equal papers (Table 5.4)
  3. Paper count       1,000 candidates, 2–12 equal papers (Table 5.5)
  4. Dominant paper    1,000 candidates, largest paper ≈ 55 / 44 / 37 % (Table 5.6)

Conflicts, rooms and utilisation are deterministic; times are medians of repeated runs.

Usage
  python experiments.py                 # print tables, write results/*.csv + results/summary.md
  python experiments.py --plots         # also save Matplotlib charts to results/
  python experiments.py --quick         # fewer repeats (fast smoke run)
"""
from __future__ import annotations

import argparse
import statistics
from pathlib import Path
from typing import Dict, List

import pandas as pd

from allocator import STRATEGIES, Candidate, Room, allocate
from make_sample_data import build_dataset

ORDER = ["sequential", "round_robin", "graph_coloring"]
LAYOUTS = [(8, 6), (10, 6), (12, 8)]          # the three room layouts of Table 5.2
OUT = Path("results")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def run(cands: List[Candidate], rooms: List[Room], strategy: str, repeats: int) -> Dict:
    times, res = [], None
    for _ in range(repeats):
        res = allocate(cands, rooms, strategy)
        times.append(res.metrics["runtime_ms"])
    m = dict(res.metrics)
    m["runtime_ms"] = round(statistics.median(times), 3)
    m["strategy"] = STRATEGIES[strategy]
    return m


def make_rooms(n_candidates: int, headroom: float = 0.15) -> List[Room]:
    """Rooms of the three layouts in rotation until capacity >= (1 + headroom) * N."""
    rooms, cap, i = [], 0, 0
    while cap < n_candidates * (1 + headroom):
        r, c = LAYOUTS[i % 3]
        rooms.append(Room(f"G-{i + 1:03d}", r, c, priority=i + 1))
        cap += r * c
        i += 1
    return rooms


def make_candidates(sizes: List[int]) -> List[Candidate]:
    return [Candidate(f"P{p:02d}{i:05d}", f"P{p:02d}") for p, n in enumerate(sizes) for i in range(n)]


def equal_sizes(total: int, k: int) -> List[int]:
    base, extra = divmod(total, k)
    return [base + (1 if i < extra else 0) for i in range(k)]


def show(title: str, df: pd.DataFrame) -> None:
    print(f"\n{title}\n" + "-" * len(title))
    print(df.to_string(index=False))


# --------------------------------------------------------------------------- #
# Experiments
# --------------------------------------------------------------------------- #
def exp_real_sessions(repeats: int) -> pd.DataFrame:
    d = build_dataset()
    st, sc, ro = d["students"], d["schedule"], d["rooms"]
    from allocator import parse_layout
    rooms = [Room(r.room_no, int(r.rows), int(r.cols), int(r.priority), r.block, parse_layout(r.layout),
                  r.aisle_neighbours == "yes") for r in ro.itertuples()]
    rows = []
    for (date, shift), sess in sc.groupby(["exam_date", "shift"], sort=False):
        j = st.merge(sess, on=["branch", "semester"])
        cands = [Candidate(x.roll_no, x.subject_code) for x in j.itertuples()]
        for s in ORDER:
            m = run(cands, rooms, s, repeats)
            rows.append({"date": date, "shift": shift, "papers": sess["subject_code"].nunique(), **m})
    return pd.DataFrame(rows)


def exp_scalability(repeats: int) -> pd.DataFrame:
    rows = []
    for n in (500, 1000, 2000, 5000, 10000):
        cands = make_candidates(equal_sizes(n, 10))
        rooms = make_rooms(n)
        for s in ORDER:
            rows.append({"candidates": n, **run(cands, rooms, s, repeats)})
    return pd.DataFrame(rows)


def exp_paper_count(repeats: int) -> pd.DataFrame:
    rows = []
    rooms = make_rooms(1000)
    for k in (2, 3, 4, 6, 8, 12):
        cands = make_candidates(equal_sizes(1000, k))
        for s in ORDER:
            rows.append({"papers": k, **run(cands, rooms, s, repeats)})
    return pd.DataFrame(rows)


DOMINANT = {
    3: [550, 300, 150],
    5: [440, 250, 150, 100, 60],
    8: [370, 200, 140, 100, 70, 50, 40, 30],
}


def exp_dominant(repeats: int) -> pd.DataFrame:
    rows = []
    rooms = make_rooms(1000, headroom=0.30)   # enough spare rooms for a conflict-free layout
    for k, sizes in DOMINANT.items():
        cands = make_candidates(sizes)
        for s in ORDER:
            rows.append({"papers": k, "largest_share_pct": round(100 * max(sizes) / sum(sizes)),
                         **run(cands, rooms, s, repeats)})
    return pd.DataFrame(rows)


COLS = ["strategy", "candidates_count", "allocated_count", "unallocated_count", "rooms_used", "utilisation_pct",
        "total_conflicts", "lateral_conflicts", "runtime_ms"]


# --------------------------------------------------------------------------- #
# Plots (optional)
# --------------------------------------------------------------------------- #
def plots(real: pd.DataFrame, scale: pd.DataFrame, papers: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"Sequential": "#8C96A8", "Column Round-Robin": "#C9962A", "Graph Coloring": "#2D7A4E"}
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

    first = real[real["date"] == real["date"].min()]
    fig, ax = plt.subplots(figsize=(7, 4))
    shifts = list(first["shift"].unique())
    w = 0.26
    for i, s in enumerate(STRATEGIES[x] for x in ORDER):
        vals = [int(first[(first["shift"] == sh) & (first["strategy"] == s)]["total_conflicts"].iloc[0]) for sh in shifts]
        bars = ax.bar([k + (i - 1) * w for k in range(len(shifts))], vals, w, label=s, color=colours[s])
        ax.bar_label(bars, padding=2, fontsize=8)
    ax.set_xticks(range(len(shifts)), [f"{first['date'].iloc[0]}\n{sh}" for sh in shifts])
    ax.set_ylabel("Same-paper neighbour pairs")
    ax.set_title("Adjacency conflicts by strategy")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_conflicts_real.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    for s in (STRATEGIES[x] for x in ORDER):
        d = scale[scale["strategy"] == s]
        ax.plot(d["candidates"], d["runtime_ms"], marker="o", label=s, color=colours[s])
    ax.set_xlabel("Candidates")
    ax.set_ylabel("Allocation time (ms, median)")
    ax.set_title("Allocation time versus number of candidates")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_runtime_scaling.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    for s in (STRATEGIES[x] for x in ORDER):
        d = papers[papers["strategy"] == s]
        ax.plot(d["papers"], d["total_conflicts"], marker="o", label=s, color=colours[s])
    ax.set_xlabel("Distinct papers in session (1,000 candidates)")
    ax.set_ylabel("Same-paper neighbour pairs")
    ax.set_title("Conflicts versus number of papers")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_conflicts_vs_papers.png", dpi=160)
    plt.close(fig)
    print(f"\nCharts written to {OUT}/fig_*.png")


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plots", action="store_true", help="save Matplotlib charts")
    ap.add_argument("--quick", action="store_true", help="1 repeat instead of 5/3")
    args = ap.parse_args()
    r_real, r_gen = (1, 1) if args.quick else (5, 3)
    OUT.mkdir(exist_ok=True)

    real = exp_real_sessions(r_real)
    scale = exp_scalability(r_gen)
    papers = exp_paper_count(r_gen)
    dom = exp_dominant(r_gen)

    show("1. Real sessions (sample dataset)", real[["date", "shift", "papers"] + COLS])
    show("2. Scalability — 10 equal papers, rooms with 15% headroom", scale[["candidates"] + COLS])
    show("3. Effect of number of papers — 1,000 candidates", papers[["papers"] + COLS])
    show("4. Dominant paper — 1,000 candidates", dom[["papers", "largest_share_pct"] + COLS])

    real.to_csv(OUT / "real_sessions.csv", index=False)
    scale.to_csv(OUT / "scalability.csv", index=False)
    papers.to_csv(OUT / "paper_count.csv", index=False)
    dom.to_csv(OUT / "dominant_paper.csv", index=False)
    with open(OUT / "summary.md", "w") as f:
        f.write("# CEMAS experiment results\n\n")
        for title, df, lead in [("Real sessions", real, ["date", "shift", "papers"]),
                                ("Scalability (10 equal papers)", scale, ["candidates"]),
                                ("Number of papers (1,000 candidates)", papers, ["papers"]),
                                ("Dominant paper (1,000 candidates)", dom, ["papers", "largest_share_pct"])]:
            f.write(f"## {title}\n\n{df[lead + COLS].to_markdown(index=False)}\n\n")
    print(f"\nTables written to {OUT}/*.csv and {OUT}/summary.md")
    if args.plots:
        plots(real, scale, papers)


if __name__ == "__main__":
    main()
