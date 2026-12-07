"""Gap 3 figures for the README and docs/REPORT.md, drawn only from stored runs.

    cd project
    python main.py refusal --seeds 5                            # runs/refusal.json
    python main.py learn-policy                                 # runs/learn_policy.json, runs/learn_policy.png
    python ../docs/make_figures.py                              # docs/images/*.png, and the tables it prints

Nothing here is hard-coded: every number is read from the files above.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "project" / "runs"
OUT = ROOT / "docs" / "images"

# Validated categorical palette (fixed order), text inks and a recessive grid
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK_2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK_2,
        "xtick.color": INK_2,
        "ytick.color": INK,
        "axes.titlecolor": INK,
        "axes.titleweight": "bold",
        "axes.titlesize": 11,
        "figure.facecolor": "white",
    }
)


def tidy(ax, axis: str = "x") -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def save(fig, name: str) -> None:
    fig.savefig(OUT / name, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", OUT / name)


def refusal_figure(summary: list[dict]) -> None:
    variants = [("all_accept", "All airlines accept"), ("UA_own_first", "UA: own passengers first"), ("UA_refuses", "UA refuses partners"), ("UA_refuses_owes_AA_40", "UA refuses, owes AA 40 seats")]
    sub = {s["variant"]: s for s in summary if s["case"] == "n250_high"}
    labels = [label for key, label in variants if key in sub]
    keys = [key for key, _ in variants if key in sub]
    colors = [BLUE, AQUA, ORANGE, YELLOW][: len(keys)]
    fig, axes = plt.subplots(1, 2, figsize=(12, 3.4))
    for ax, field, title, fmt in (
        (axes[0], "recovered_pct", "Passengers recovered, %", "{:.1f}"),
        (axes[1], "partner_surplus", "Partner surplus earned by airlines", "{:,.0f}"),
    ):
        vals = [sub[k][field] for k in keys]
        y = list(range(len(keys)))[::-1]
        ax.barh(y, vals, color=colors, height=0.62)
        top = max(vals) or 1
        for yi, v in zip(y, vals):
            ax.text(v + top * 0.015, yi, fmt.format(v), va="center", fontsize=9, color=INK)
        ax.set_yticks(y, labels if ax is axes[0] else [""] * len(keys))
        ax.set_xlim(0, top * 1.18)
        ax.set_title(title, loc="left")
        tidy(ax)
    seeds = summary[0].get("seeds", "")
    fig.suptitle(f"Partner refusal, 250 passengers at high load  ·  {seeds} seeds", x=0.01, ha="left", fontweight="bold", color=INK)
    fig.tight_layout()
    save(fig, "refusal-study.png")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ref = RUNS / "refusal.json"
    if ref.exists():
        refusal_figure(json.loads(ref.read_text())["summary"])
    lp = RUNS / "learn_policy.png"
    if lp.exists():
        shutil.copyfile(lp, OUT / "learn-policy.png")
        print("wrote", OUT / "learn-policy.png")


if __name__ == "__main__":
    sys.exit(main())
