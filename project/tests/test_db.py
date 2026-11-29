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


def test_a_modified_approval_keeps_its_new_plan_and_its_first_decision_time(tmp_path):
    db = Database(tmp_path / "m.db")
    db.create_run("r1", 0, 30, {}, None, "test")
    req = {"approval_id": "AP1", "pnr": "P1", "reason": "cost", "status": "pending", "options": [{"flight_ids": ["A"]}]}
    db.save_approval("r1", req)
    db.save_approval("r1", {**req, "status": "modified", "decided_by": "occ", "options": [{"flight_ids": ["B", "C"]}]})
    first = db.list_approvals("r1")[0]
    assert first["status"] == "modified" and first["options"] == [{"flight_ids": ["B", "C"]}]
    assert first["decided_at"] is not None
    db.save_approval("r1", {**req, "status": "modified", "decided_by": "occ", "options": [{"flight_ids": ["B", "C"]}]})
    assert db.list_approvals("r1")[0]["decided_at"] == first["decided_at"]  # saving again keeps the decision time


def test_tests_write_traces_and_benchmark_json_outside_the_project():
    from flightrescue.config import PROJECT_ROOT, RUNS_DIR

    assert PROJECT_ROOT / "runs" != RUNS_DIR
