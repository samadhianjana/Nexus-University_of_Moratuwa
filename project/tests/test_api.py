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
