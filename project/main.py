"""FlightRescue Exchange: main entry point.

Usage:
    python main.py serve                    # start the API (and built dashboard) on :8000
    python main.py simulate --seed 42       # run one scenario in the terminal
    python main.py benchmark --seeds 30     # run the benchmark and store results in runs/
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
    from flightrescue.db import get_db
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(
        RunOptions(
            seed=args.seed,
            passengers=args.passengers,
            high_load=args.high_load,
            second_disruption=args.second_disruption,
            failed_airline=args.failed_airline,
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

    rows = run_benchmark(list(range(args.seeds)), args.passengers, db=get_db())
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
    r.add_argument("--failed-airline", default=None)
    r.set_defaults(func=cmd_simulate)

    b = sub.add_parser("benchmark", help="run the benchmark harness")
    b.add_argument("--seeds", type=int, default=30)
    b.add_argument("--passengers", type=int, default=90)
    b.set_defaults(func=cmd_benchmark)

    d = sub.add_parser("initdb", help="create or migrate the results database")
    d.set_defaults(func=cmd_initdb)

    args = p.parse_args()
    if args.cmd is None:
        args = p.parse_args(["serve"])
    args.func(args)


if __name__ == "__main__":
    main()
