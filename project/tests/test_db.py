from flightrescue.db import MIGRATIONS, Database
from flightrescue.simulation import RunOptions, Simulation


def test_migrations_are_idempotent(tmp_path):
    path = tmp_path / "a.db"
    Database(path).close()
    db = Database(path)  # reopening must not re-run migrations
    assert db._conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_simulation_persists_run_assignments_and_approvals(tmp_path):
    db = Database(tmp_path / "r.db")
    sim = Simulation(RunOptions(seed=1, passengers=60, failed_airline="UA", write_trace=False), db=db, source="test")
    metrics = sim.run()

    row = db.get_run(sim.run_id)
    assert row["status"] == "finished"
    assert row["source"] == "test"
    assert row["metrics"] == metrics
    assert row["options"]["failed_airline"] == "UA"

    stored = db.get_assignments(sim.run_id)
    assert len(stored) == len(sim.coordinator.assignments)
    assert {a["status"] for a in stored} <= {"rebooked", "refund", "stranded", "pending_approval"}
    assert len(db.list_approvals(sim.run_id)) == len(sim.approvals.list())

    db.delete_run(sim.run_id)
    assert db.get_run(sim.run_id) is None
    assert db.get_assignments(sim.run_id) == []  # cascaded


def test_benchmark_results_round_trip(tmp_path):
    db = Database(tmp_path / "b.db")
    rows = [{"method": "fifo", "seed": 0, "recovered_pct": 90.0}, {"method": "flightrescue", "seed": 0, "recovered_pct": 97.5}]
    db.save_benchmark("old", [{"method": "fifo", "seed": 9, "recovered_pct": 1.0}], 90)
    db.save_benchmark("new", rows, 90)
    assert db.latest_benchmark() == [{**r, "scenario": "base", "passengers": 90} for r in rows]


def test_latest_benchmark_is_the_last_saved_even_when_the_clock_does_not_move(tmp_path, monkeypatch):
    from flightrescue import db as db_module

    monkeypatch.setattr(db_module.time, "time", lambda: 1000.0)  # a coarse clock: every save gets the same stamp
    db = Database(tmp_path / "tie.db")
    db.save_benchmark("old", [{"method": "fifo", "seed": 9, "recovered_pct": 1.0}], 90)
    new = [{"method": "fifo", "seed": 0, "recovered_pct": 90.0}, {"method": "flightrescue", "seed": 0, "recovered_pct": 97.5}]
    db.save_benchmark("new", new, 90)
    assert db.latest_benchmark() == [{**r, "scenario": "base", "passengers": 90} for r in new]
