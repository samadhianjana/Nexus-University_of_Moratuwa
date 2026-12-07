import time

from fastapi.testclient import TestClient

from flightrescue.api.app import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json()["status"] == "ok"


def test_start_run_and_fetch_result():
    run_id = client.post("/api/runs", json={"seed": 3, "passengers": 30}).json()["run_id"]
    for _ in range(50):
        body = client.get(f"/api/runs/{run_id}").json()
        if body["status"] == "finished":
            break
        time.sleep(0.1)
    assert body["status"] == "finished"
    assert body["metrics"]["passengers_total"] == 30


def test_finished_run_is_served_from_database_after_restart():
    from flightrescue.api import app as app_module

    run_id = client.post("/api/runs", json={"seed": 4, "passengers": 30}).json()["run_id"]
    for _ in range(50):
        if client.get(f"/api/runs/{run_id}").json()["status"] == "finished":
            break
        time.sleep(0.1)
    app_module.RUNS.clear()  # simulate a server restart: live state is gone

    body = client.get(f"/api/runs/{run_id}").json()
    assert body["status"] == "finished"
    assert body["metrics"]["passengers_total"] == 30
    assert body["assignments"]
    assert any(r["run_id"] == run_id for r in client.get("/api/runs").json())
    assert client.delete(f"/api/runs/{run_id}").json()["ok"]
    assert client.get(f"/api/runs/{run_id}").status_code == 404


def _wait(run_id):
    for _ in range(80):
        body = client.get(f"/api/runs/{run_id}").json()
        if body["status"] in ("finished", "failed"):
            return body
        time.sleep(0.1)
    return body


def test_run_accepts_the_new_scenario_options():
    run_id = client.post(
        "/api/runs",
        json={"seed": 2, "passengers": 30, "cancellations": 2, "seat_loss_events": 1, "message_loss_probability": 0.2},
    ).json()["run_id"]
    body = _wait(run_id)
    assert body["status"] == "finished"
    assert body["metrics"]["hard_constraint_violations"] == 0
    assert client.post("/api/runs", json={"message_loss_probability": 2}).status_code == 422


def test_a_controller_decision_after_the_run_updates_the_stored_metrics():
    run_id = client.post("/api/runs", json={"seed": 0, "passengers": 90, "high_load": True}).json()["run_id"]
    before = _wait(run_id)["metrics"]
    pending = [a for a in client.get(f"/api/runs/{run_id}/approvals").json() if a["status"] == "pending"]
    assert pending and before["passengers_pending_approval"] > 0  # the scenario really escalates
    for a in pending:
        assert client.post(f"/api/runs/{run_id}/approvals/{a['approval_id']}", json={"approve": True}).status_code == 200
    after = client.get(f"/api/runs/{run_id}").json()["metrics"]
    assert after["passengers_pending_approval"] == 0
    assert after["recovered_pct"] > before["recovered_pct"]
    stored = client.get("/api/runs").json()
    assert next(r for r in stored if r["run_id"] == run_id)["metrics"] == after  # history shows the same numbers


def test_run_accepts_preferences_and_seat_loss_share():
    run_id = client.post(
        "/api/runs", json={"seed": 2, "passengers": 30, "preferences": "strict", "seat_loss_events": 1, "seat_loss_fraction": 0.15}
    ).json()["run_id"]
    assert _wait(run_id)["status"] == "finished"
    assert client.post("/api/runs", json={"preferences": "relaxed"}).status_code == 422
    assert client.post("/api/runs", json={"seat_loss_fraction": 1.5}).status_code == 422


def test_modify_endpoint_rejects_bad_plans():
    run_id = client.post("/api/runs", json={"seed": 2, "passengers": 30}).json()["run_id"]
    _wait(run_id)
    assert client.post(f"/api/runs/{run_id}/approvals/AP99999/modify", json={"flight_ids": ["X"]}).status_code == 409
    assert client.post("/api/runs/nope/approvals/AP1/modify", json={"flight_ids": ["X"]}).status_code == 404


def _live_run_with_pending():
    """A finished run held in the server's live state, with plans waiting for the controller."""
    from flightrescue.api import app as app_module
    from flightrescue.config import ProtocolConfig
    from flightrescue.db import get_db
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(
        RunOptions(seed=1, passengers=90, write_trace=False, protocol=ProtocolConfig(human_approval_cost_threshold=500.0)),
        db=get_db(),
        source="test",
    )
    sim.run()
    app_module.RUNS[sim.run_id] = sim
    return sim, sim.approvals.list("pending")


def _direct_alternative(sim, req):
    g = sim.scenario.groups[req.pnr]
    old = req.options[0]["flight_ids"]
    return [
        f.flight_id
        for f in sim.scenario.flights.values()
        if f.origin == g.origin and f.dest == g.dest and f.flight_id not in old and f.flight_id in sim.coordinator._quotes
    ]


def test_modify_endpoint_commits_a_valid_plan_and_stores_it():
    sim, pending = _live_run_with_pending()
    req = pending[0]
    for fid in _direct_alternative(sim, req):
        r = client.post(f"/api/runs/{sim.run_id}/approvals/{req.approval_id}/modify", json={"flight_ids": [fid], "note": "t"})
        if r.status_code == 200:
            break
    assert r.status_code == 200
    stored = {a["approval_id"]: a for a in client.get(f"/api/runs/{sim.run_id}/approvals").json()}
    assert stored[req.approval_id]["status"] == "modified"
    body = client.get(f"/api/runs/{sim.run_id}").json()
    mine = next(a for a in body["assignments"] if a["pnr"] == req.pnr)
    assert mine["status"] == "rebooked" and mine["itinerary"]["flight_ids"] == [fid]
    # a second change to the same request is refused
    again = client.post(f"/api/runs/{sim.run_id}/approvals/{req.approval_id}/modify", json={"flight_ids": [fid]})
    assert again.status_code == 409


def test_modified_status_survives_a_server_restart():
    from flightrescue.api import app as app_module

    sim, pending = _live_run_with_pending()
    req = pending[0]
    for fid in _direct_alternative(sim, req):
        if client.post(f"/api/runs/{sim.run_id}/approvals/{req.approval_id}/modify", json={"flight_ids": [fid]}).status_code == 200:
            break
    app_module.RUNS.clear()
    stored = {a["approval_id"]: a for a in client.get(f"/api/runs/{sim.run_id}/approvals").json()}
    assert stored[req.approval_id]["status"] == "modified"


def test_trace_download_for_a_live_run_and_after_restart():
    import json

    from flightrescue.api import app as app_module

    run_id = client.post("/api/runs", json={"seed": 5, "passengers": 30}).json()["run_id"]
    assert _wait(run_id)["status"] == "finished"
    r = client.get(f"/api/runs/{run_id}/trace")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert f'{run_id}.jsonl' in r.headers["content-disposition"]
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert lines[0]["type"] == "RUN_STARTED" and lines[-1]["type"] == "RUN_FINISHED"
    assert [m["seq"] for m in lines] == list(range(len(lines)))
    assert all(m["run_id"] == run_id for m in lines)

    app_module.RUNS.clear()  # after a restart the trace is read from disk
    again = client.get(f"/api/runs/{run_id}/trace")
    assert again.status_code == 200 and again.text == r.text


def test_trace_download_errors():
    assert client.get("/api/runs/nope/trace").status_code == 404
    from flightrescue.db import get_db

    db = get_db()
    db.create_run("notrace1", 1, 10, {}, None, "test")  # a run that never wrote a trace
    assert client.get("/api/runs/notrace1/trace").status_code == 404
    db.create_run("gone0001", 1, 10, {}, "/nonexistent/gone.jsonl", "test")  # trace file was deleted
    assert client.get("/api/runs/gone0001/trace").status_code == 404


def test_run_accepts_priority_and_economy_options():
    run_id = client.post(
        "/api/runs",
        json={"seed": 2, "passengers": 30, "priority": "fifo", "economy_seat_cap": 5, "failed_passenger_fraction": 0.1},
    ).json()["run_id"]
    body = _wait(run_id)
    assert body["status"] == "finished" and body["metrics"]["hard_constraint_violations"] == 0
    assert client.post("/api/runs", json={"priority": "random"}).status_code == 422
    assert client.post("/api/runs", json={"failed_passenger_fraction": 1.5}).status_code == 422
    assert client.post("/api/runs", json={"economy_seat_cap": -1}).status_code == 422


def test_latest_benchmark_returns_scenarios_and_comparisons():
    from flightrescue.db import get_db
    from flightrescue.evaluation import runner

    runner.run_matrix([0, 1, 2], [runner.Scenario("small_normal", 30)], db=get_db())
    body = client.get("/api/benchmark/latest").json()
    assert {"rows", "summary", "by_scenario", "comparisons"} <= set(body)
    assert "oracle" in body["summary"] and set(body["summary"]["oracle"]) == {"mean", "ci_low", "ci_high", "n"}
    assert "small_normal" in body["by_scenario"] and "small_normal" in body["comparisons"]
    assert all(r["scenario"] == "small_normal" for r in body["rows"])


def test_quick_benchmark_endpoint_includes_every_method():
    body = client.get("/api/benchmark?seeds=2&passengers=30").json()
    assert {"flightrescue", "fifo", "single_agent", "oracle", "stale_central"} <= set(body["summary"])


def test_run_on_real_flights_through_the_api(tmp_path, monkeypatch):
    from sample_data import write_bts_csv

    from flightrescue.data import loaders

    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    monkeypatch.setattr("flightrescue.data.generator.BTS_PATH", write_bts_csv(tmp_path / "bts.csv"))
    monkeypatch.setattr("flightrescue.data.generator.BTS_DATE", "2024-01-16")
    run_id = client.post("/api/runs", json={"seed": 1, "passengers": 30, "data_source": "bts"}).json()["run_id"]
    body = _wait(run_id)
    assert body["status"] == "finished" and body["metrics"]["hard_constraint_violations"] == 0
    assert body["options"]["data_source"] == "bts"
    assert client.post("/api/runs", json={"data_source": "faa"}).status_code == 422


def test_run_on_real_flights_without_the_data_fails_cleanly(tmp_path, monkeypatch):
    from flightrescue.data import loaders

    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "empty")
    monkeypatch.setattr("flightrescue.data.generator.BTS_PATH", tmp_path / "missing.csv")
    monkeypatch.setattr("flightrescue.data.generator.BTS_DATE", "2024-01-16")
    r = client.post("/api/runs", json={"seed": 1, "passengers": 30, "data_source": "bts"})
    assert r.status_code == 400 and "data/README.md" in r.json()["detail"]


def test_runs_accept_the_federation_options():
    r = client.post(
        "/api/runs",
        json={"seed": 1, "passengers": 30, "hub_cancellations": 2, "outage_minutes": 10, "background_sales_per_minute": 0.002,
              "matching": "greedy", "reserve_release": False, "vouchers": False, "group_splitting": False},
    )
    assert r.status_code == 200, r.text
    assert client.post("/api/runs", json={"hub_cancellations": 9}).status_code == 422


def test_runs_accept_the_weather_options():
    r = client.post(
        "/api/runs",
        json={"seed": 3, "weather_cancel_share": 0.9, "weather_passengers_per_flight": 10, "weather_clears_at": 1290,
              "recovery_flights_per_carrier": 2},
    )
    assert r.status_code == 200, r.text
    assert client.post("/api/runs", json={"weather_cancel_share": 1.5}).status_code == 422


def test_run_accepts_partner_policies_and_a_ledger():
    run_id = client.post(
        "/api/runs",
        json={"seed": 3, "passengers": 30, "airline_policies": {"UA": "refuse"}, "interline_ledger": {"UA->AA": 10}},
    ).json()["run_id"]
    body = _wait(run_id)
    assert body["status"] == "finished"
    assert body["metrics"]["hard_constraint_violations"] == 0
    assert "passengers_stranded_by_refusal" in body["metrics"]
    assert client.post("/api/runs", json={"airline_policies": {"UA": "maybe"}}).status_code == 422
    assert client.post("/api/runs", json={"interline_ledger": {"UA": 3}}).status_code == 400


def test_airline_policy_change_renegotiates_refused_groups():
    run_id = client.post(
        "/api/runs", json={"seed": 42, "high_load": True, "cancellations": 2, "airline_policies": {"UA": "refuse"}}
    ).json()["run_id"]
    assert _wait(run_id)["metrics"]["passengers_stranded_by_refusal"] > 0
    r = client.post(f"/api/runs/{run_id}/airlines/UA/policy", json={"policy": "accept"})
    assert r.status_code == 200 and r.json()["renegotiated"]
    assert r.json()["passengers_rescued_second_chance"] > 0
    assert client.post(f"/api/runs/{run_id}/airlines/UA/policy", json={"policy": "maybe"}).status_code == 422
    assert client.post(f"/api/runs/{run_id}/airlines/XX/policy", json={"policy": "accept"}).status_code == 400
