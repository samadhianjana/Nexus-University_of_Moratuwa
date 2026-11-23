"""Benchmark harness: same seeds for every method, results stored for tables and plots.

TODO:
- add the scenario matrix (30/90/250/500 passengers, 1/2/4 cancellations, seat loss, delayed messages...)
- add ablations (no negotiation, no passenger agents, no expiring holds, no replanning, no verifier)
- paired bootstrap / permutation tests on per-scenario differences, 95% CIs
"""

from __future__ import annotations

import json
import uuid

from ..baselines import fifo
from ..config import RUNS_DIR
from ..db import Database
from ..data.generator import generate_scenario
from ..simulation import RunOptions, Simulation

DEFAULT_SEEDS = list(range(30))


def run_flightrescue(seed: int, passengers: int) -> dict:
    return Simulation(RunOptions(seed=seed, passengers=passengers, write_trace=False)).run()


def run_benchmark(seeds: list[int] | None = None, passengers: int = 90, db: Database | None = None) -> list[dict]:
    seeds = seeds or DEFAULT_SEEDS
    rows: list[dict] = []
    for seed in seeds:
        rows.append({"method": "flightrescue", "seed": seed, **run_flightrescue(seed, passengers)})
        rows.append({"method": "fifo", "seed": seed, **fifo.solve(generate_scenario(seed, passengers))})
        # TODO: single_agent, oracle, stale_central
    out = RUNS_DIR / "benchmark.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2))
    if db is not None:
        db.save_benchmark(uuid.uuid4().hex[:8], rows, passengers)
    return rows


def summarise(rows: list[dict], metric: str = "recovered_pct") -> dict[str, dict]:
    """Mean and a simple 95% interval per method. TODO: bootstrap CIs."""
    import numpy as np

    out: dict[str, dict] = {}
    for method in sorted({r["method"] for r in rows}):
        vals = np.array([r[metric] for r in rows if r["method"] == method], dtype=float)
        half = 1.96 * vals.std(ddof=1) / np.sqrt(len(vals)) if len(vals) > 1 else 0.0
        out[method] = {"mean": float(vals.mean()), "ci_low": float(vals.mean() - half), "ci_high": float(vals.mean() + half), "n": int(len(vals))}
    return out
