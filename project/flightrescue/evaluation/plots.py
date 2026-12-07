"""Tables and figures for the report, generated from stored benchmark results (never typed in by hand).

    from flightrescue.db import get_db
    from flightrescue.evaluation.plots import make_report
    make_report(get_db().latest_benchmark(), "runs/report")

or `python main.py report`.
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # no display needed
import matplotlib.pyplot as plt  # noqa: E402

from . import stats  # noqa: E402
from .runner import comparisons, headline_scenario  # noqa: E402

METRICS = {
    "recovered_pct": "Passengers recovered (%)",
    "mean_delay_minutes": "Mean delay (min)",
    "total_cost": "Total transfer cost",
    "direct_share_pct": "Rebooked passengers on a direct flight (%)",
    "delay_gini": "Delay inequality (Gini)",
    "class_delay_gap": "Delay gap between priority classes (min)",
    "passengers_delayed_3h_plus": "Passengers delayed 3 h or more",
    "accessibility_violations": "Assisted passengers on unsuitable itineraries",
    "hard_constraint_violations": "Hard-constraint violations",
    "messages_exchanged": "Messages exchanged",
    "passengers_replanned": "Passengers replanned (recomputation)",
    "runtime_seconds": "Run time (s)",
}
METHOD_ORDER = [
    "flightrescue",
    "oracle",
    "single_agent",
    "fifo",
    "stale_central",
    "stale_central_retry",
    "flightrescue_no_negotiation",
    "flightrescue_no_passengers",
    "flightrescue_no_negotiation_no_passengers",
]
COLOURS = {
    "flightrescue": "#1f77b4",
    "oracle": "#2ca02c",
    "single_agent": "#9467bd",
    "fifo": "#7f7f7f",
    "stale_central": "#d62728",
    "stale_central_retry": "#ff7f0e",
}


def _methods(rows: list[dict]) -> list[str]:
    present = {r["method"] for r in rows}
    return [m for m in METHOD_ORDER if m in present] + sorted(present - set(METHOD_ORDER))


def summary_table(rows: list[dict], metric: str = "recovered_pct", scenario: str | None = None) -> list[dict]:
    """One line per method: mean, 95% bootstrap interval and number of seeds."""
    out = []
    for method in _methods(rows):
        vals = [r[metric] for r in rows if r["method"] == method and metric in r and (scenario is None or r.get("scenario") == scenario)]
        if vals:
            out.append({"method": method, "metric": metric, "scenario": scenario or "all", **stats.bootstrap_ci(vals)})
    return out


def to_markdown(table: list[dict], columns: list[str] | None = None, digits: int = 2) -> str:
    if not table:
        return ""
    columns = columns or list(table[0])
    fmt = lambda v: f"{v:.{digits}f}" if isinstance(v, float) else str(v)  # noqa: E731
    lines = ["| " + " | ".join(columns) + " |", "|" + "|".join("---" for _ in columns) + "|"]
    lines += ["| " + " | ".join(fmt(r.get(c, "")) for c in columns) + " |" for r in table]
    return "\n".join(lines) + "\n"


def write_csv(table: list[dict], path: Path) -> None:
    if not table:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)


def _bar(ax, labels, means, lows, highs, colours):
    err = [[m - lo for m, lo in zip(means, lows)], [hi - m for m, hi in zip(means, highs)]]
    ax.bar(range(len(labels)), means, yerr=err, color=colours, capsize=3)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels([x.replace("flightrescue_", "FR\n").replace("_", "\n") for x in labels], fontsize=7)


def plot_methods(rows: list[dict], path: Path, metric: str = "recovered_pct", scenario: str | None = None) -> bool:
    table = summary_table(rows, metric, scenario)
    if not table:
        return False
    fig, ax = plt.subplots(figsize=(8, 4))
    _bar(ax, [t["method"] for t in table], [t["mean"] for t in table], [t["ci_low"] for t in table], [t["ci_high"] for t in table], [COLOURS.get(t["method"], "#8c564b") for t in table])
    ax.set_ylabel(METRICS.get(metric, metric))
    ax.set_title(f"{METRICS.get(metric, metric)} by method, {scenario or 'all scenarios'} (mean, 95% bootstrap interval)", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return True


def plot_scenarios(rows: list[dict], path: Path, metric: str = "recovered_pct", methods: list[str] | None = None) -> bool:
    """The metric for the main methods across every scenario that has them."""
    methods = methods or [m for m in ("flightrescue", "oracle", "single_agent", "fifo", "stale_central") if any(r["method"] == m for r in rows)]
    scenarios = sorted({r["scenario"] for r in rows if r.get("scenario") and any(r["method"] == m and r["scenario"] == r.get("scenario") for m in methods)})
    if not methods or not scenarios:
        return False
    fig, ax = plt.subplots(figsize=(max(8, 1.1 * len(scenarios)), 4.2))
    width = 0.8 / len(methods)
    for j, m in enumerate(methods):
        xs, means, lows, highs = [], [], [], []
        for i, sc in enumerate(scenarios):
            vals = [r[metric] for r in rows if r["method"] == m and r.get("scenario") == sc and metric in r]
            if vals:
                ci = stats.bootstrap_ci(vals)
                xs.append(i + j * width)
                means.append(ci["mean"])
                lows.append(ci["mean"] - ci["ci_low"])
                highs.append(ci["ci_high"] - ci["mean"])
        ax.bar(xs, means, width, yerr=[lows, highs], label=m, color=COLOURS.get(m), capsize=2)
    ax.set_xticks([i + width * (len(methods) - 1) / 2 for i in range(len(scenarios))])
    ax.set_xticklabels(scenarios, rotation=35, ha="right", fontsize=7)
    ax.set_ylabel(METRICS.get(metric, metric))
    ax.legend(fontsize=7, ncol=len(methods), loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return True


def plot_differences(rows: list[dict], path: Path, scenario: str, metric: str = "recovered_pct") -> bool:
    """Forest plot: the federated system minus each other method, with its paired 95% interval."""
    comp = comparisons(rows, metric).get(scenario)
    if not comp:
        return False
    fig, ax = plt.subplots(figsize=(7, 0.6 * len(comp) + 1.5))
    for i, c in enumerate(comp):
        ax.errorbar(c["mean_diff"], i, xerr=[[c["mean_diff"] - c["ci_low"]], [c["ci_high"] - c["mean_diff"]]], fmt="o", color="#1f77b4", capsize=3)
    ax.axvline(0, color="black", lw=0.8)
    ax.set_yticks(range(len(comp)))
    ax.set_yticklabels([c["b"] for c in comp], fontsize=8)
    ax.set_xlabel(f"flightrescue minus method: {METRICS.get(metric, metric)} ({scenario})")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return True


def make_report(rows: list[dict], out_dir: str | Path) -> list[Path]:
    """Write tables (Markdown and CSV) and figures (PNG) for the stored results. Returns the files written."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if not rows:
        return written
    scenarios = sorted({r["scenario"] for r in rows if r.get("scenario")})
    headline = headline_scenario(rows)

    md = ["# Benchmark results\n", "All numbers come from the stored benchmark rows. Intervals are 95% bootstrap intervals over seeds.\n"]
    for metric, title in METRICS.items():
        if not any(metric in r for r in rows):
            continue
        for sc in scenarios:
            table = summary_table(rows, metric, sc)
            if table:
                md += [f"\n## {title}: {sc}\n", to_markdown(table, ["method", "mean", "ci_low", "ci_high", "n"])]
                if metric == "recovered_pct":
                    write_csv(table, p := out / f"{metric}_{sc}.csv")
                    written.append(p)
    comp = comparisons(rows)
    for sc, items in comp.items():
        md += [f"\n## flightrescue against each method (recovered %): {sc}\n", to_markdown(items, ["b", "pairs", "mean_diff", "ci_low", "ci_high", "p_value", "p_value_holm"], 4)]
    (p := out / "results.md").write_text("\n".join(md), encoding="utf-8")
    written.append(p)

    if headline and plot_methods(rows, p := out / f"recovered_by_method_{headline}.png", "recovered_pct", headline):
        written.append(p)
    for metric in ("recovered_pct", "mean_delay_minutes", "total_cost"):
        if any(metric in r for r in rows) and plot_scenarios(rows, p := out / f"{metric}_by_scenario.png", metric):
            written.append(p)
    if headline and plot_differences(rows, p := out / f"flightrescue_vs_methods_{headline}.png", headline):
        written.append(p)
    return written
