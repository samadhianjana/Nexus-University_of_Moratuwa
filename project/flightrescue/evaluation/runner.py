"""Benchmark harness: the same seeds for every method, results stored for tables and plots.

Methods
    flightrescue                      the federated system
    fifo, single_agent, oracle,       the comparison systems (baselines/)
    stale_central
    flightrescue_no_negotiation       ablations: airlines post every free seat at the base price
    flightrescue_no_passengers        ablation: passenger agents express no preferences
    flightrescue_no_negotiation_no_passengers
    stale_age_NN, stale_hidden_NN     information sweep: the stale-data planner with NN minutes of staleness
                                      (nothing hidden) or NN% of partner flights hidden (fresh data)

Scenarios (proposal 5.3)
    Size: 30, 90, 250 and 500 passengers, normal and high load.
    Stress: 2 and 4 cancellations, seat loss (5%, 15%, 30%), lost or delayed messages, a failed airline,
        strict and flexible passengers. Every method faces the same events: the baselines replay them
        through evaluation/stress.py.
    Information: how the central planner degrades as its data gets older or more partial, next to the
        federated system and the oracle on the same seeds (the hypothesis in proposal 5.5).
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from functools import partial

from ..agents.ablation import apply_ablations
from ..baselines import airlines_alone, fifo, oracle, single_agent, stale_central
from ..baselines.common import free_seats, sellable_seats, with_passenger_confirmation
from ..config import HIGH_MARKET_SALES_PER_MINUTE, MARKET_SALES_PER_MINUTE, RUNS_DIR, ProtocolConfig
from ..data.generator import add_weather_cancellations, apply_preferences, generate_scenario
from ..db import Database
from ..simulation import RunOptions, Simulation
from . import stats
from .economics import airline_economics
from .stress import PlanFn, StressEvents, run_central

DEFAULT_SEEDS = list(range(30))


def _oracle_plan(sc, planner, free, pnrs):
    assignments, status = oracle.plan(sc, planner, free, pnrs=pnrs)
    # OPTIMAL is a proven bound; FEASIBLE means the time limit stopped it, so it is no longer an upper bound
    planner.solver_status = status if getattr(planner, "solver_status", "OPTIMAL") == "OPTIMAL" else planner.solver_status
    return assignments


BASELINES: dict[str, PlanFn] = {
    "fifo": fifo.plan,
    "single_agent": single_agent.plan,
    "oracle": _oracle_plan,
    "stale_central": stale_central.plan,  # 10 minutes stale, 30% of partner flights hidden
    "stale_central_retry": partial(stale_central.plan, retries=3),  # the same, replanning failed bookings
    "airlines_alone": airlines_alone.plan,  # status quo: each airline recovers its own passengers, no exchange
}
# Realistic central methods plan from the public booking record and have each plan confirmed by the passenger
# (baselines/common.py). "single_agent_informed" is the single agent reading every passenger's private
# preferences, as the baselines did before: it shows what that leaked information was worth.
PUBLIC_VIEW = True
for _name in ("fifo", "single_agent", "stale_central", "stale_central_retry", "airlines_alone"):
    if PUBLIC_VIEW:
        BASELINES[_name] = with_passenger_confirmation(BASELINES[_name])
BASELINES["single_agent_informed"] = single_agent.plan
FULL_INFORMATION = {"oracle"}  # sees every free seat, reserves included; every other method only sellable seats
STALENESS_MINUTES = (0, 5, 10, 20, 30)
HIDDEN_SHARES = (0.0, 0.3, 0.6, 0.9)
INFORMATION_SWEEP: dict[str, PlanFn] = {
    **{
        f"stale_age_{m:02d}": with_passenger_confirmation(partial(stale_central.plan, staleness_minutes=m, hidden_fraction=0.0))
        for m in STALENESS_MINUTES
    },
    **{  # the same staleness at the high-demand sales rate
        f"stale_age_{m:02d}_high": with_passenger_confirmation(
            partial(stale_central.plan, staleness_minutes=m, hidden_fraction=0.0, sales_per_minute=HIGH_MARKET_SALES_PER_MINUTE)
        )
        for m in (5, 10)
    },
    **{
        f"stale_hidden_{round(h * 100):02d}": with_passenger_confirmation(partial(stale_central.plan, staleness_minutes=0, hidden_fraction=h))
        for h in HIDDEN_SHARES
    },
}
CENTRAL_METHODS: dict[str, PlanFn] = {**BASELINES, **INFORMATION_SWEEP}
ABLATIONS: dict[str, dict] = {
    "flightrescue_no_negotiation": {"negotiation": False},
    "flightrescue_no_passengers": {"passenger_agents": False},
    "flightrescue_no_negotiation_no_passengers": {"negotiation": False, "passenger_agents": False},
    # Without passenger agents nothing but the verifier stops a plan that breaks a deadline or a connection rule.
    "flightrescue_no_verifier_no_passengers": {"verifier": False, "passenger_agents": False},
}


@dataclass
class Scenario:
    name: str
    passengers: int = 90
    high_load: bool = False
    options: dict = field(default_factory=dict)  # extra RunOptions fields (cancellations, seat loss, ...)
    protocol: dict = field(default_factory=dict)  # ProtocolConfig fields (message loss, delay, ...)
    baselines: bool = True  # False: run only the federated system (and its ablations, if asked)
    data_source: str = "synthetic"  # "bts": real flights from the BTS On-Time file (see data/README.md)
    extra_methods: tuple[str, ...] = ()  # more central methods for this scenario only (e.g. the information sweep)


def _prefix(data_source: str) -> str:
    return "bts_" if data_source == "bts" else ""


def size_scenarios(sizes=(30, 90, 250, 500), loads=(False, True), data_source: str = "synthetic") -> list[Scenario]:
    p = _prefix(data_source)
    return [Scenario(f"{p}n{n:03d}_{'high' if hl else 'normal'}", n, hl, data_source=data_source) for n in sizes for hl in loads]


def stress_scenarios(passengers: int = 90, high_load: bool = True, data_source: str = "synthetic") -> list[Scenario]:
    """Each stress case on its own, at one size. High load by default: with spare seats everywhere, every
    method recovers everyone and the stress shows nothing."""
    stress = [
        ("cancel_2", {"options": {"cancellations": 2}}),
        ("cancel_4", {"options": {"cancellations": 4}}),
        ("seat_loss_05", {"options": {"seat_loss_events": 2, "seat_loss_fraction": 0.05}}),
        ("seat_loss_15", {"options": {"seat_loss_events": 2, "seat_loss_fraction": 0.15}}),
        ("seat_loss_30", {"options": {"seat_loss_events": 2, "seat_loss_fraction": 0.30}}),
        ("msg_loss_20", {"protocol": {"message_loss_probability": 0.2}}),
        ("msg_loss_50", {"protocol": {"message_loss_probability": 0.5}}),  # 20% is fully absorbed by retries
        # hub-wide disruption: 3 carriers' morning flights cancelled at once, 3 x `passengers` travellers
        ("hub_3", {"options": {"hub_cancellations": 3}}),
        # the market keeps selling seats during the negotiation (the same rate the stale-data planner assumes);
        # central plans are booked at once, so only the federated run changes. _high: the 1%/min sensitivity case
        ("market_sales", {"protocol": {"background_sales_per_minute": MARKET_SALES_PER_MINUTE}}),
        ("market_sales_high", {"protocol": {"background_sales_per_minute": HIGH_MARKET_SALES_PER_MINUTE}}),
        # the planning system is down for 30 min when the disruption hits; the exchange fails over in 2 min
        ("outage_30", {"options": {"outage_minutes": 30}}),
        ("outage_30_high", {"options": {"outage_minutes": 30, "outage_sales_per_minute": HIGH_MARKET_SALES_PER_MINUTE}}),
        ("msg_delay_3s", {"protocol": {"message_delay_seconds": 3.0}}),
        ("airline_fails", {"options": {"failed_airline": "UA"}}),  # UA flies the route in both data sources
        ("prefs_strict", {"options": {"preferences": "strict"}}),
        ("prefs_flexible", {"options": {"preferences": "flexible"}}),
        # unexpected weather cancels 90% of today's hub departures in the window (each extra cancelled nonstop
        # carries 40 passengers); tomorrow's flights are open to every method, recovery flights only to the exchange.
        # Note: the oracle minimises J(R), where a stranded passenger costs 1000 and a minute of delay 1, so it
        # prefers stranding to a next-day trip (about 1500 min late): here it is not an upper bound on recovery.
        ("weather_90", {"options": {"weather_cancel_share": 0.9}}),
    ]
    p = _prefix(data_source)
    return [Scenario(p + name, passengers, high_load, data_source=data_source, **kw) for name, kw in stress]


def information_scenarios(sizes=(90,), data_source: str = "synthetic") -> list[Scenario]:
    """The information sweep at high load (where seats are scarce enough for stale data to matter)."""
    p = _prefix(data_source)
    return [Scenario(f"{p}info_n{n:03d}_high", n, True, data_source=data_source, extra_methods=tuple(INFORMATION_SWEEP)) for n in sizes]


def scale_scenarios(data_source: str = "synthetic") -> list[Scenario]:
    """Large cases: 1000 passengers on one cancellation, and a hub-wide disruption with 300 per cancelled flight
    (900 in all). They show how run time grows and where the global oracle stops before proving its answer."""
    p = _prefix(data_source)
    return [
        Scenario(f"{p}n1000_normal", 1000, False, data_source=data_source),
        Scenario(f"{p}n1000_high", 1000, True, data_source=data_source),
        Scenario(f"{p}hub_3_x300_normal", 300, False, options={"hub_cancellations": 3}, data_source=data_source),
    ]


def scenario_matrix(quick: bool = False, data_source: str = "synthetic", scale: bool = False) -> list[Scenario]:
    """The full matrix, or a small one for a fast check. `data_source="bts"` runs it on real flights."""
    if quick:
        return size_scenarios((30, 90), (False, True), data_source) + stress_scenarios(30, data_source=data_source)[:2]
    extra = scale_scenarios(data_source) if scale else []
    return size_scenarios(data_source=data_source) + stress_scenarios(data_source=data_source) + information_scenarios(data_source=data_source) + extra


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
    initial_free = {fid: f.seats_free for fid, f in sim.scenario.flights.items()}
    sim.run()
    if auto_approve:
        sim.resolve_approvals(approve=True)
    return {
        **sim.metrics,
        "rule_violations": rule_violations(sim),
        "seats_sold_to_market": sim.seats_sold_to_market,
        "voucher_passengers": sim.coordinator.vouchers_paid()[0],
        "vouchers_paid": sim.coordinator.vouchers_paid()[1],
        **airline_economics(sim.scenario, sim.coordinator.assignments, initial_free, _fr_voucher_per_seat(sim)),
        "passengers_replanned": sim.coordinator.passengers_replanned,
        "inventory_revealed_pct": inventory_revealed_pct(sim.coordinator.seats_revealed, sim.scenario),
        "reserve_seats_released": sum(a.reserve_seats_released for a in sim.airlines.values()),
        "demand_reports": sim.coordinator.demand_reports,
        "offers_rejected": sim.coordinator.offers_rejected,
        "offers_guarded": sum(a.offers_guarded for a in sim.airlines.values()),
        "interline_ledger": sim.coordinator.ledger(),
    }


def _fr_voucher_per_seat(sim) -> dict[str, float]:
    out = {}
    for pnr, a in sim.coordinator.assignments.items():
        if a.status == "rebooked" and a.itinerary:
            ask = sim.coordinator.voucher_asks.get(pnr, {}).get(tuple(a.itinerary.flight_ids))
            if ask is not None:
                out[pnr] = ask / sim.scenario.groups[pnr].size
    return out


def rule_violations(sim) -> int:
    """Delivered plans that break a hard rule (deadline, connection time, interline, curfew, assisted travel),
    re-checked after the run with a fresh verifier. Always 0 with the verifier on; the verifier ablation shows
    what it prevents."""
    from ..verifier import ConstraintVerifier

    from ..data.generator import original_carrier, recovery_start

    sc = sim.scenario
    fresh = ConstraintVerifier(sc.flights, sc.interline, sc.min_connection, curfews=sim.airport.curfews)
    not_before = recovery_start(sc)
    bad = 0
    for pnr, a in sim.coordinator.assignments.items():
        if a.status == "rebooked" and a.itinerary:
            found = fresh.check_itinerary(sc.groups[pnr], a.itinerary, original_carrier(sc, pnr), not_before, set())
            bad += any(v.rule not in ("cancelled_flight",) for v in found)
    return bad


def _network_free_seats(scenario) -> dict[str, int]:
    """Free seats on every flight except the disrupted one, as generated: the inventory there is to share."""
    from ..data.generator import disrupted_flights

    gone = set(disrupted_flights(scenario))
    return {fid: f.seats_free for fid, f in scenario.flights.items() if fid not in gone}


def inventory_revealed_pct(seen: dict[str, int], scenario) -> float:
    """Share of the network's free seats a method had to be shown: `seen` maps flight -> seats it saw.

    The federated system sees only what airlines offered (the most offered per flight over the run); a central
    planner sees every sellable seat on every flight it can see. Lower is more private."""
    free = _network_free_seats(scenario)
    total = sum(free.values())
    shown = sum(min(seen.get(fid, 0), n) for fid, n in free.items())
    return round(100 * shown / total, 2) if total else 0.0


def methods_for(sc: Scenario, baselines: bool = True, ablations: bool = False) -> list[str]:
    names = ["flightrescue"]
    if baselines and sc.baselines:
        names += list(BASELINES) + [m for m in sc.extra_methods if m not in BASELINES]
    if ablations:
        names += list(ABLATIONS)
    return names


def run_central_method(method: str, seed: int, sc: Scenario) -> dict:
    """A baseline (or information-sweep variant) on the scenario's seed, under the scenario's stress events."""
    scenario = apply_preferences(
        generate_scenario(seed, sc.passengers, sc.high_load, source=sc.data_source, hub_cancellations=sc.options.get("hub_cancellations", 1)), sc.options.get("preferences", "mixed")
    )
    weather = RunOptions(**{k: v for k, v in sc.options.items() if k.startswith("weather_")})
    if weather.weather_cancel_share > 0:
        # The same weather as the federated run (same flights cancelled, same extra passengers, tomorrow's flights
        # open). Central methods plan once, so they do not get the recovery flights added when the weather clears.
        add_weather_cancellations(
            scenario, weather.weather_cancel_share, tuple(weather.weather_window), weather.weather_passengers_per_flight
        )
        apply_preferences(scenario, sc.options.get("preferences", "mixed"))
    initial_free = {fid: f.seats_free for fid, f in scenario.flights.items()}
    assignments, planner = run_central(
        scenario, CENTRAL_METHODS[method], StressEvents.from_options(sc.options), respect_reserves=method not in FULL_INFORMATION
    )
    metrics = planner.metrics(assignments)
    if method.startswith("stale_"):
        metrics["replay_failures"] = stale_central.replay_failures(assignments)
    metrics["passengers_replanned"] = planner.passengers_replanned
    hidden = getattr(planner, "hidden_flights", set())
    view = free_seats(scenario) if method in FULL_INFORMATION else sellable_seats(scenario)
    metrics["inventory_revealed_pct"] = inventory_revealed_pct({f: n for f, n in view.items() if f not in hidden}, scenario)
    metrics["reserve_seats_released"] = 0
    metrics["passengers_rejected_plan"] = planner.passengers_rejected
    metrics["voucher_passengers"] = planner.voucher_passengers
    metrics["vouchers_paid"] = round(planner.vouchers_paid, 2)
    metrics.update(airline_economics(scenario, assignments, initial_free, planner.voucher_by_pnr))
    if method == "oracle":
        metrics["solver_status"] = getattr(planner, "solver_status", "OPTIMAL")
    return metrics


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
    return run_central_method(method, seed, sc)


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
