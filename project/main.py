"""FlightRescue Exchange: main entry point.

Usage:
    python main.py serve                    # start the API (and built dashboard) on :8000
    python main.py simulate --seed 42       # run one scenario in the terminal
    python main.py benchmark --seeds 30     # run the benchmark and store results in runs/
    python main.py benchmark --matrix --ablations --seeds 30   # full scenario matrix with ablations
    python main.py initdb                   # create or migrate the results database
"""

from __future__ import annotations

import argparse
import json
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


def cmd_simulate(args: argparse.Namespace) -> None:
    from flightrescue.config import ProtocolConfig
    from flightrescue.db import get_db
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(
        RunOptions(
            seed=args.seed,
            passengers=args.passengers,
            high_load=args.high_load,
            second_disruption=args.second_disruption,
            cancellations=args.cancellations,
            failed_airline=args.failed_airline,
            failed_airline_round=args.failed_airline_round,
            seat_loss_events=args.seat_loss_events,
            failed_passenger_fraction=args.failed_passengers,
            protocol=ProtocolConfig(
                message_loss_probability=args.message_loss,
                message_delay_seconds=args.message_delay,
                priority=args.priority,
                economy_seat_cap=args.economy_seat_cap,
                economy_price_cap=args.economy_price_cap,
            ),
        ),
        db=get_db(),
        source="cli",
    )
    metrics = sim.run()
    print(f"run {sim.run_id} (trace: runs/{sim.run_id}.jsonl)")
    print(json.dumps(metrics, indent=2))


def cmd_benchmark(args: argparse.Namespace) -> None:
    from flightrescue.db import get_db
    from flightrescue.evaluation.runner import run_benchmark, summarise

    from flightrescue.evaluation.runner import run_matrix, scenario_matrix, summarise_by_scenario

    seeds = list(range(args.seeds))
    if args.matrix or args.quick:
        rows = run_matrix(
            seeds, scenario_matrix(quick=args.quick), ablations=args.ablations, db=get_db(), auto_approve=not args.no_auto_approve, progress=lambda m: print(m, flush=True)
        )
        print(json.dumps(summarise_by_scenario(rows), indent=2))
    else:
        rows = run_benchmark(seeds, args.passengers, db=get_db(), auto_approve=not args.no_auto_approve)
        print(json.dumps(summarise(rows), indent=2))
    print(f"full results: runs/benchmark.json and {settings.db_path}")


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

    r = sub.add_parser("simulate", help="run one scenario")
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--passengers", type=int, default=90)
    r.add_argument("--high-load", action="store_true")
    r.add_argument("--second-disruption", action="store_true")
    r.add_argument("--cancellations", type=int, default=1, help="flights cancelled in total")
    r.add_argument("--failed-airline", default=None)
    r.add_argument("--failed-airline-round", type=int, default=1, help="round in which that airline goes silent")
    r.add_argument("--seat-loss-events", type=int, default=0, help="busy flights that lose seats after round 1")
    r.add_argument("--failed-passengers", type=float, default=0.0, help="share of passenger agents that never answer")
    r.add_argument("--priority", default="default", choices=["default", "largest_first", "deadline_first", "fifo"])
    r.add_argument("--economy-seat-cap", type=int, default=None, help="max seats on one economy interline partner")
    r.add_argument("--economy-price-cap", type=float, default=None, help="max transfer price per seat on economy partners")
    r.add_argument("--message-loss", type=float, default=0.0, help="probability a request to an agent is lost")
    r.add_argument("--message-delay", type=float, default=0.0, help="mean message latency in seconds")
    r.set_defaults(func=cmd_simulate)

    b = sub.add_parser("benchmark", help="run the benchmark harness")
    b.add_argument("--seeds", type=int, default=30)
    b.add_argument("--passengers", type=int, default=90)
    b.add_argument("--matrix", action="store_true", help="the full scenario matrix (sizes, loads, stress scenarios)")
    b.add_argument("--quick", action="store_true", help="a small matrix for a fast check")
    b.add_argument("--no-auto-approve", action="store_true", help="leave escalated plans pending (they count as unrecovered)")
    b.add_argument("--ablations", action="store_true", help="also run the ablation variants")
    b.set_defaults(func=cmd_benchmark)

    d = sub.add_parser("initdb", help="create or migrate the results database")
    d.set_defaults(func=cmd_initdb)

    args = p.parse_args()
    if args.cmd is None:
        args = p.parse_args(["serve"])
    args.func(args)


if __name__ == "__main__":
    main()
