"""Benchmark harness: the same seeds for every method, results stored for tables and plots.

Methods
    flightrescue                      the federated system
    fifo, single_agent, oracle,       the comparison systems (baselines/)
    stale_central
    flightrescue_no_negotiation       ablations: airlines post every free seat at the base price
    flightrescue_no_passengers        ablation: passenger agents express no preferences
    flightrescue_no_negotiation_no_passengers

Scenarios
    Size scenarios (30, 90, 250 and 500 passengers, normal and high load) run every method.
    Stress scenarios (extra cancellations, seat loss, lost or delayed messages, a failed airline) only exist
    inside the federated simulation, so they run the federated system and its ablations.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from ..agents.ablation import apply_ablations
from ..baselines import fifo, oracle, single_agent, stale_central
from ..config import RUNS_DIR, ProtocolConfig
from ..data.generator import generate_scenario
from ..db import Database
from ..simulation import RunOptions, Simulation
from . import stats

DEFAULT_SEEDS = list(range(30))
BASELINES: dict[str, Callable] = {
    "fifo": fifo.solve,
    "single_agent": single_agent.solve,
    "oracle": oracle.solve,
    "stale_central": stale_central.solve,
}
ABLATIONS: dict[str, dict] = {
    "flightrescue_no_negotiation": {"negotiation": False},
    "flightrescue_no_passengers": {"passenger_agents": False},
    "flightrescue_no_negotiation_no_passengers": {"negotiation": False, "passenger_agents": False},
}


@dataclass
class Scenario:
    name: str
    passengers: int = 90
    high_load: bool = False
    options: dict = field(default_factory=dict)  # extra RunOptions fields (cancellations, seat loss, ...)
    protocol: dict = field(default_factory=dict)  # ProtocolConfig fields (message loss, delay, ...)
    baselines: bool = True  # False: the scenario has events only the federated simulation can replay
    data_source: str = "synthetic"  # "bts": real flights from the BTS On-Time file (see data/README.md)


def size_scenarios(sizes=(30, 90, 250, 500), loads=(False, True), data_source: str = "synthetic") -> list[Scenario]:
    prefix = "bts_" if data_source == "bts" else ""
    return [Scenario(f"{prefix}n{n:03d}_{'high' if hl else 'normal'}", n, hl, data_source=data_source) for n in sizes for hl in loads]


def stress_scenarios(passengers: int = 90, data_source: str = "synthetic") -> list[Scenario]:
    prefix = "bts_" if data_source == "bts" else ""
    stress = [
        ("cancel_2", {"options": {"cancellations": 2}}),
        ("cancel_4", {"options": {"cancellations": 4}}),
        ("seat_loss", {"options": {"seat_loss_events": 2}}),
        ("msg_loss_20", {"protocol": {"message_loss_probability": 0.2}}),
        ("msg_delay_3s", {"protocol": {"message_delay_seconds": 3.0}}),
        ("airline_fails", {"options": {"failed_airline": "UA"}}),  # UA flies the route in both data sources
    ]
    return [Scenario(prefix + name, passengers, baselines=False, data_source=data_source, **kw) for name, kw in stress]


def scenario_matrix(quick: bool = False, data_source: str = "synthetic") -> list[Scenario]:
    """The full matrix, or a small one for a fast check. `data_source="bts"` runs it on real flights."""
    if quick:
        return size_scenarios((30, 90), (False, True), data_source) + stress_scenarios(30, data_source)[:2]
    return size_scenarios(data_source=data_source) + stress_scenarios(data_source=data_source)


def run_flightrescue(
    seed: int, passengers: int, ablation: dict | None = None, sc: Scenario | None = None, auto_approve: bool = True
) -> dict:
    """One federated run. A batch run has no human controller, so by default a simulated one approves every
    escalated plan; otherwise those passengers would stay "pending" and count as unrecovered."""
    sc = sc or Scenario("base", passengers)
    sim = Simulation(
        RunOptions(
            seed=seed,
            passengers=sc.passengers,
            high_load=sc.high_load,
            data_source=sc.data_source,
            write_trace=False,
            protocol=ProtocolConfig(**sc.protocol),
            **sc.options,
        )
    )
    if ablation:
        apply_ablations(sim, **ablation)
    sim.run()
    if auto_approve:
        sim.resolve_approvals(approve=True)
    return sim.metrics


def methods_for(sc: Scenario, baselines: bool = True, ablations: bool = False) -> list[str]:
    names = ["flightrescue"]
    if baselines and sc.baselines:
        names += list(BASELINES)
    if ablations:
        names += list(ABLATIONS)
    return names


def run_method(method: str, seed: int, sc: Scenario, auto_approve: bool = True) -> dict:
    """Metrics of one method on one seed, plus `runtime_seconds`: the wall-clock time to build and solve it."""
    start = time.perf_counter()
    metrics = _run_method(method, seed, sc, auto_approve)
    return {**metrics, "runtime_seconds": round(time.perf_counter() - start, 4)}


def _run_method(method: str, seed: int, sc: Scenario, auto_approve: bool) -> dict:
    if method == "flightrescue":
        return run_flightrescue(seed, sc.passengers, sc=sc, auto_approve=auto_approve)
    if method in ABLATIONS:
        return run_flightrescue(seed, sc.passengers, ABLATIONS[method], sc, auto_approve)
    return BASELINES[method](generate_scenario(seed, sc.passengers, sc.high_load, source=sc.data_source))


def run_matrix(
    seeds: list[int] | None = None,
    scenarios: list[Scenario] | None = None,
    baselines: bool = True,
    ablations: bool = False,
    db: Database | None = None,
    progress: Callable[[str], None] | None = None,
    auto_approve: bool = True,
) -> list[dict]:
    """Every method on every seed of every scenario. Rows carry `scenario` and `passengers`."""
    seeds = seeds if seeds is not None else DEFAULT_SEEDS
    scenarios = scenarios or scenario_matrix()
    benchmark_id = uuid.uuid4().hex[:8]
    all_rows: list[dict] = []
    for sc in scenarios:
        rows: list[dict] = []
        for seed in seeds:
            for method in methods_for(sc, baselines, ablations):
                rows.append({"method": method, "seed": seed, "scenario": sc.name, "passengers": sc.passengers, **run_method(method, seed, sc, auto_approve)})
        if db is not None:
            db.save_benchmark(benchmark_id, rows, sc.passengers, sc.name)
        all_rows += rows
        if progress:
            progress(f"{sc.name}: {len(rows)} rows")
    out = RUNS_DIR / "benchmark.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(all_rows, indent=2))
    return all_rows


def run_benchmark(
    seeds: list[int] | None = None, passengers: int = 90, db: Database | None = None, auto_approve: bool = True
) -> list[dict]:
    """The original single-scenario benchmark: all methods at one size, normal load."""
    return run_matrix(seeds, [Scenario("base", passengers)], baselines=True, ablations=False, db=db, auto_approve=auto_approve)


def summarise(rows: list[dict], metric: str = "recovered_pct", scenario: str | None = None) -> dict[str, dict]:
    """Mean and 95% bootstrap interval per method (optionally for one scenario)."""
    out: dict[str, dict] = {}
    for method in sorted({r["method"] for r in rows}):
        vals = [r[metric] for r in rows if r["method"] == method and metric in r and (scenario is None or r.get("scenario") == scenario)]
        if vals:
            out[method] = stats.bootstrap_ci(vals)
    return out


def summarise_by_scenario(rows: list[dict], metric: str = "recovered_pct") -> dict[str, dict[str, dict]]:
    return {s: summarise(rows, metric, s) for s in sorted({r.get("scenario") for r in rows if r.get("scenario")})}


def headline_scenario(rows: list[dict]) -> str | None:
    """The scenario shown by default: "base", else the 90-passenger normal-load size scenario, else the first."""
    names = sorted({r.get("scenario") for r in rows if r.get("scenario")})
    for preferred in ("base", "n090_normal"):
        if preferred in names:
            return preferred
    return names[0] if names else None


def _finite(v):
    return None if isinstance(v, float) and v != v else v


def comparisons(rows: list[dict], metric: str = "recovered_pct", reference: str = "flightrescue") -> dict[str, list[dict]]:
    """The reference method against every other method, per scenario, with paired intervals and p-values."""
    out: dict[str, list[dict]] = {}
    for scenario in sorted({r.get("scenario") for r in rows if r.get("scenario")}):
        res = [c for c in stats.compare_all(rows, metric, reference, scenario) if c["pairs"] > 0]
        if res:
            out[scenario] = [{k: _finite(v) for k, v in c.items()} for c in res]
    return out
