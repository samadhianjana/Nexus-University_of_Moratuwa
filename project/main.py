"""FlightRescue Exchange: main entry point.

Usage:
    python main.py serve                    # start the API (and built dashboard) on :8000
    python main.py portal                   # start the Nexus Air passenger portal on :8100 (needs `serve`)
    python main.py simulate --seed 42       # run one scenario in the terminal
    python main.py benchmark --seeds 30     # run the benchmark and store results in runs/
    python main.py benchmark --matrix --ablations --seeds 30   # full scenario matrix with ablations
    python main.py report                   # tables and figures from the latest benchmark
    python main.py prepare-data --bts X.zip --date 2024-01-16 --db1b Y.zip   # once, for --data-source bts
    python main.py initdb                   # create or migrate the results database
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flightrescue.config import settings  # noqa: E402


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run(
        "flightrescue.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        app_dir=str(Path(__file__).resolve().parent),
    )


def cmd_portal(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run(
        "portal.server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        app_dir=str(Path(__file__).resolve().parent),
    )


def clock_minutes(text: str) -> int:
    """'22:00' -> 1320 minutes after midnight of the disrupted day (hours past 23 are the next day)."""
    try:
        h, m = (int(x) for x in text.split(":"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected HH:MM, got {text!r}") from None
    if h < 0 or not 0 <= m < 60:
        raise argparse.ArgumentTypeError(f"expected HH:MM, got {text!r}")
    return h * 60 + m


def parse_pairs(text: str | None, number: bool = False) -> dict:
    """"UA=refuse,WN=own_first" -> {"UA": "refuse", "WN": "own_first"}; with number=True the values are ints
    ("UA->AA=40" -> {"UA->AA": 40})."""
    out: dict = {}
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        key, sep, value = part.rpartition("=")
        if not sep or not key.strip() or not value.strip():
            raise SystemExit(f"bad value {part!r}: use KEY=VALUE, comma separated")
        out[key.strip()] = int(value) if number else value.strip()
    return out


def cmd_simulate(args: argparse.Namespace) -> None:
    from flightrescue.config import ProtocolConfig
    from flightrescue.db import get_db
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(
        RunOptions(
            seed=args.seed,
            passengers=args.passengers,
            high_load=args.high_load,
            data_source=args.data_source,
            second_disruption=args.second_disruption,
            cancellations=args.cancellations,
            failed_airline=args.failed_airline,
            failed_airline_round=args.failed_airline_round,
            seat_loss_events=args.seat_loss_events,
            seat_loss_fraction=args.seat_loss_fraction,
            inbound_delay_events=args.late_first_legs,
            inbound_delay_minutes=args.late_minutes,
            preferences=args.preferences,
            failed_passenger_fraction=args.failed_passengers,
            hub_cancellations=args.hub_cancellations,
            outage_minutes=args.outage_minutes,
            weather_cancel_share=args.weather,
            weather_passengers_per_flight=args.weather_pax,
            weather_clears_at=args.weather_clears,
            recovery_flights_per_carrier=args.recovery_flights,
            airline_policies=parse_pairs(args.airline_policy),
            interline_ledger=parse_pairs(args.ledger, number=True),
            protocol=ProtocolConfig(
                message_loss_probability=args.message_loss,
                message_delay_seconds=args.message_delay,
                priority=args.priority,
                economy_seat_cap=args.economy_seat_cap,
                economy_price_cap=args.economy_price_cap,
                background_sales_per_minute=args.market_sales,
                matching=args.matching,
                max_connections=args.max_connections,
                safe_connections=not args.no_safe_connections,
                max_layover_minutes=args.max_layover,
                reserve_release=not args.no_reserve_release,
                demand_feedback=args.demand_feedback,
                vouchers=not args.no_vouchers,
                group_splitting=not args.no_splitting,
            ),
        ),
        db=get_db(),
        source="cli",
    )
    metrics = sim.run()
    print(f"run {sim.run_id} (trace: runs/{sim.run_id}.jsonl)")
    print(json.dumps(metrics, indent=2))
    for carrier, policy in parse_pairs(args.then_policy).items():  # an airline changes its mind after the run
        retried = sim.set_airline_policy(carrier, policy)
        m = sim.metrics
        print(
            f"{carrier} switches to {policy}: {len(retried)} refused groups renegotiated, "
            f"{m['passengers_rescued_second_chance']} of {m['passengers_second_chance']} passengers rescued; "
            f"recovered {metrics['recovered_pct']}% -> {m['recovered_pct']}%"
        )


def cmd_benchmark(args: argparse.Namespace) -> None:
    from flightrescue.db import get_db
    from flightrescue.evaluation.runner import run_benchmark, summarise

    from flightrescue.evaluation.runner import run_matrix, scenario_matrix, summarise_by_scenario

    seeds = list(range(args.seeds))
    if args.matrix or args.quick:
        rows = run_matrix(
            seeds, scenario_matrix(quick=args.quick, data_source=args.data_source, scale=args.scale), ablations=args.ablations, db=get_db(), auto_approve=not args.no_auto_approve, progress=lambda m: print(m, flush=True)
        )
        print(json.dumps(summarise_by_scenario(rows), indent=2))
    else:
        rows = run_benchmark(seeds, args.passengers, db=get_db(), auto_approve=not args.no_auto_approve)
        print(json.dumps(summarise(rows), indent=2))
    print(f"full results: runs/benchmark.json and {settings.db_path}")


def cmd_refusal(args: argparse.Namespace) -> None:
    """Gap 3: the same seeds under each partner policy, with and without the reciprocity ledger."""
    from flightrescue.evaluation.refusal import refusal_study, save_refusal, summarise_refusal, table

    rows = refusal_study(list(range(args.seeds)), progress=lambda m: print(m, flush=True))
    path = save_refusal(rows)
    print(table(summarise_refusal(rows)))
    print(f"full results: {path}")


def cmd_learn_policy(args: argparse.Namespace) -> None:
    """Gap 3: each airline learns its partner policy over repeated hub-wide disruptions (with and without ledger)."""
    from flightrescue.evaluation.learn_policy import experiment, save

    result = experiment(args.episodes, args.passengers, progress=(lambda m: print(m, flush=True)) if args.verbose else None)
    for key in ("without_ledger", "with_ledger"):
        r = result[key]
        print(f"{key}: learned {r['learned']}, recovered {r['recovered_pct_second_half']}% (second half)")
        for carrier, means in r["mean_reward_by_policy"].items():
            print(f"  {carrier}: " + ", ".join(f"{a} {v:,.0f} ({r['times_chosen'][carrier][a]}x)" for a, v in means.items()))
    for path in save(result):
        print(path)


def cmd_report(args: argparse.Namespace) -> None:
    from flightrescue.db import get_db
    from flightrescue.evaluation.plots import make_report

    rows = get_db().latest_benchmark()
    if not rows:
        sys.exit("no stored benchmark: run `python main.py benchmark` first")
    for path in make_report(rows, args.out):
        print(path)


def cmd_prepare_data(args: argparse.Namespace) -> None:
    """Cut the small slices the simulator needs out of the big raw files (done once; cached in data/processed/)."""
    from pathlib import Path

    from flightrescue.config import BTS_DATE, BTS_PATH, DB1B_PATH
    from flightrescue.data import loaders

    day = loaders.read_bts_day(Path(args.bts) if args.bts else BTS_PATH, args.date or BTS_DATE)
    print(f"BTS: {len(day)} flights on {day['FlightDate'].iloc[0]}, {day['Origin'].nunique()} airports")
    db1b = Path(args.db1b) if args.db1b else DB1B_PATH
    if db1b.exists():
        d = loaders.load_od_distributions(db1b, args.origin, args.dest)
        print(f"DB1B {args.origin}-{args.dest}: {d['records']} records, {d['nonstop_share']:.0%} nonstop")
    else:
        print(f"DB1B file not found at {db1b}: party sizes and prices stay synthetic")


def cmd_initdb(args: argparse.Namespace) -> None:
    from flightrescue.db import get_db

    db = get_db()
    print(f"database ready at {db.path} (schema version {db.migrate()})")


def main() -> None:
    p = argparse.ArgumentParser(description="FlightRescue Exchange (simulation only)")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="start the API server")
    s.add_argument("--host", default=settings.host)
    s.add_argument("--port", type=int, default=settings.port)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=cmd_serve)

    po = sub.add_parser("portal", help="start the Nexus Air passenger portal (a separate service; needs `serve`)")
    po.add_argument("--host", default=os.getenv("PORTAL_HOST", "127.0.0.1"))
    po.add_argument("--port", type=int, default=int(os.getenv("PORTAL_PORT", "8100")))
    po.add_argument("--reload", action="store_true")
    po.set_defaults(func=cmd_portal)

    r = sub.add_parser("simulate", help="run one scenario")
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--passengers", type=int, default=90)
    r.add_argument("--high-load", action="store_true")
    r.add_argument("--data-source", choices=["synthetic", "bts"], default="synthetic", help="bts: real flights (see data/README.md)")
    r.add_argument("--second-disruption", action="store_true")
    r.add_argument("--cancellations", type=int, default=1, help="flights cancelled in total")
    r.add_argument("--failed-airline", default=None)
    r.add_argument("--failed-airline-round", type=int, default=1, help="round in which that airline goes silent")
    r.add_argument("--seat-loss-events", type=int, default=0, help="busy flights that lose seats after round 1")
    r.add_argument("--seat-loss-fraction", type=float, default=0.5, help="share of the rebooked seats each such flight loses")
    r.add_argument("--late-first-legs", type=int, default=0, help="booked first legs announced late after round 1 (missed connections)")
    r.add_argument("--late-minutes", type=int, default=60, help="how late each such flight lands")
    r.add_argument("--preferences", default="mixed", choices=["mixed", "strict", "flexible", "direct_pref"], help="passenger flexibility")
    r.add_argument("--failed-passengers", type=float, default=0.0, help="share of passenger agents that never answer")
    r.add_argument("--priority", default="default", choices=["default", "largest_first", "deadline_first", "fifo"])
    r.add_argument("--economy-seat-cap", type=int, default=None, help="max seats on one economy interline partner")
    r.add_argument("--economy-price-cap", type=float, default=None, help="max transfer price per seat on economy partners")
    r.add_argument("--hub-cancellations", type=int, default=1, choices=[1, 2, 3], help="carriers' flights cancelled at once")
    r.add_argument("--outage-minutes", type=int, default=0, help="the exchange is down this long when the disruption hits")
    r.add_argument("--market-sales", type=float, default=0.0, help="share of capacity other customers buy per minute meanwhile")
    r.add_argument("--matching", choices=["optimal", "greedy"], default="optimal", help="how each round matches groups to seats")
    r.add_argument(
        "--max-connections",
        type=int,
        choices=[0, 1],
        default=1,
        help="changes of plane offered: 1 = direct and one-stop transit flights, 0 = direct flights only",
    )
    r.add_argument(
        "--no-safe-connections",
        action="store_true",
        help="rank connections by number only, without preferring ones with time to spare",
    )
    r.add_argument("--max-layover", type=int, default=None, metavar="MIN", help="longest wait allowed at a hub (default: no limit)")
    r.add_argument("--no-reserve-release", action="store_true", help="airlines never sell reserve seats")
    r.add_argument(
        "--demand-feedback",
        action="store_true",
        help="each airline gets a private per-flight demand report between rounds (instead of a blanket scarcity signal)",
    )
    r.add_argument("--no-vouchers", action="store_true", help="no overnight compensation")
    r.add_argument("--no-splitting", action="store_true", help="never split a group")
    r.add_argument("--message-loss", type=float, default=0.0, help="probability a request to an agent is lost")
    r.add_argument("--message-delay", type=float, default=0.0, help="mean message latency in seconds")
    r.add_argument("--weather", type=float, default=0.0, help="share of today's hub departures cancelled by weather (0 = off)")
    r.add_argument("--weather-clears", type=clock_minutes, default="22:00", help="when the weather clears, HH:MM")
    r.add_argument("--weather-pax", type=int, default=40, help="passengers on each extra flight cancelled by weather")
    r.add_argument("--recovery-flights", type=int, default=1, help="recovery flights each carrier adds when the weather clears")
    r.add_argument("--airline-policy", default=None, help="partner policies, e.g. UA=refuse,WN=own_first (default accept)")
    r.add_argument("--ledger", default=None, help="seats owed from earlier disruptions, e.g. 'UA->AA=40' (UA owes AA)")
    r.add_argument("--then-policy", default=None, help="after the run an airline changes its mind, e.g. UA=accept: the groups it refused get a second chance")
    r.set_defaults(func=cmd_simulate)

    rf = sub.add_parser("refusal", help="Gap 3 study: partner refusals with and without the reciprocity ledger")
    rf.add_argument("--seeds", type=int, default=5)
    rf.set_defaults(func=cmd_refusal)

    lp = sub.add_parser("learn-policy", help="Gap 3: airlines learn whether to accept partner passengers (bandit)")
    lp.add_argument("--episodes", type=int, default=40, help="hub-wide disruptions per condition")
    lp.add_argument("--passengers", type=int, default=90, help="passengers per cancelled flight")
    lp.add_argument("--verbose", action="store_true")
    lp.set_defaults(func=cmd_learn_policy)

    b = sub.add_parser("benchmark", help="run the benchmark harness")
    b.add_argument("--seeds", type=int, default=30)
    b.add_argument("--passengers", type=int, default=90)
    b.add_argument("--data-source", choices=["synthetic", "bts"], default="synthetic", help="bts: run the matrix on real flights")
    b.add_argument("--matrix", action="store_true", help="the full scenario matrix (sizes, loads, stress, information sweep)")
    b.add_argument("--quick", action="store_true", help="a small matrix for a fast check")
    b.add_argument("--scale", action="store_true", help="with --matrix: also the 1000-passenger and 900-passenger hub cases")
    b.add_argument("--no-auto-approve", action="store_true", help="leave escalated plans pending (they count as unrecovered)")
    b.add_argument("--ablations", action="store_true", help="also run the ablation variants")
    b.set_defaults(func=cmd_benchmark)

    t = sub.add_parser("report", help="write tables and figures from the latest stored benchmark")
    t.add_argument("--out", default="runs/report")
    t.set_defaults(func=cmd_report)

    pd_ = sub.add_parser("prepare-data", help="cut small slices from the raw BTS files (once)")
    pd_.add_argument("--bts", default=None, help="BTS On-Time .csv or .zip (default: FLIGHTRESCUE_BTS)")
    pd_.add_argument("--date", default=None, help="operating day, YYYY-MM-DD (default: FLIGHTRESCUE_BTS_DATE, else the first date)")
    pd_.add_argument("--db1b", default=None, help="DB1B Market .csv or .zip (default: FLIGHTRESCUE_DB1B)")
    pd_.add_argument("--origin", default="ORD")
    pd_.add_argument("--dest", default="SFO")
    pd_.set_defaults(func=cmd_prepare_data)

    d = sub.add_parser("initdb", help="create or migrate the results database")
    d.set_defaults(func=cmd_initdb)

    args = p.parse_args()
    if args.cmd is None:
        args = p.parse_args(["serve"])
    try:
        args.func(args)
    except (FileNotFoundError, ValueError) as exc:  # e.g. real data requested but not downloaded
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
