"""Direct and transit alternatives: how each itinerary is described."""

from flightrescue.models import Flight
from flightrescue.routing import DIRECT, TRANSIT, route_profile
from portal.brand import route_text

FLIGHTS = {
    "AA200": Flight("AA200", "AA", "ORD", "SFO", 600, 870, 180, 100),
    "AA301": Flight("AA301", "AA", "ORD", "DEN", 540, 690, 160, 100),
    "AA302": Flight("AA302", "AA", "DEN", "SFO", 770, 920, 160, 100),  # 80 min after AA301 lands
}


def test_direct_flight():
    r = route_profile(["AA200"], FLIGHTS, lambda a: 60)
    assert r == {"type": DIRECT, "stops": 0, "via": [], "connection_minutes": [], "tight_connection": False}
    assert route_text(r) == "Direct"


def test_transit_flight_names_the_stop_and_connection():
    r = route_profile(["AA301", "AA302"], FLIGHTS, lambda a: 60)
    assert r["type"] == TRANSIT and r["via"] == ["DEN"] and r["connection_minutes"] == [80]
    assert r["tight_connection"]  # 80 min is within 30 min of the 60 min minimum
    assert route_text(r, 1) == "1 stop in Denver · 1 h 20 min to change planes (tight connection)"
    assert not route_profile(["AA301", "AA302"], FLIGHTS, lambda a: 45)["tight_connection"]


def test_options_from_the_api_say_direct_or_transit():
    from fastapi.testclient import TestClient

    from flightrescue.api.app import app

    c = TestClient(app)
    run_id = c.post("/api/runs", json={"seed": 3, "passengers": 30}).json()["run_id"]
    import time

    for _ in range(100):
        if c.get(f"/api/runs/{run_id}").json()["status"] == "finished":
            break
        time.sleep(0.1)
    b = c.get(f"/api/runs/{run_id}/passengers/PNR0002").json()
    it = b["assignment"]["itinerary"]
    assert it["route"]["type"] in (DIRECT, TRANSIT)
    assert it["route"]["stops"] == len(it["flight_ids"]) - 1


def test_direct_only_policy_never_books_a_connection():
    import pytest

    from flightrescue.config import ProtocolConfig
    from flightrescue.routing import max_legs
    from flightrescue.simulation import RunOptions, Simulation

    both = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False))
    both.run()
    direct = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False, protocol=ProtocolConfig(routing="direct")))
    direct.run()
    assert direct.metrics["passengers_transit"] == 0 and direct.metrics["connections"] == 0
    assert all(len(a.itinerary.flight_ids) == 1 for a in direct.coordinator.assignments.values() if a.itinerary)
    assert both.metrics["passengers_transit"] > 0  # with both, some passengers do connect on this seed
    assert direct.metrics["hard_constraint_violations"] == 0
    with pytest.raises(ValueError):
        max_legs("two-stop")
