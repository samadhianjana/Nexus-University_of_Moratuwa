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
    assert r == {"type": DIRECT, "stops": 0, "via": [], "connection_minutes": [], "tight_connection": False, "long_wait": False}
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


def test_passenger_who_wants_direct_refuses_a_connection():
    from flightrescue.agents.passenger import PassengerCoalitionAgent
    from flightrescue.bus import EventBus
    from flightrescue.models import Itinerary, PassengerGroup

    g = PassengerGroup("P1", 2, "ORD", "SFO", "AA100", 750, direct_only=True)
    agent = PassengerCoalitionAgent(g, EventBus("t"))
    assert agent.acceptable(Itinerary("P1", ["AA200"], 870))[0]
    assert agent.acceptable(Itinerary("P1", ["AA301", "AA302"], 920)) == (False, "wants a direct flight")


def test_portal_preference_direct_only_leaves_only_direct_options():
    import time

    from fastapi.testclient import TestClient

    from flightrescue.api.app import app

    c = TestClient(app)
    run_id = c.post("/api/runs", json={"seed": 3, "passengers": 30}).json()["run_id"]
    for _ in range(100):
        if c.get(f"/api/runs/{run_id}").json()["status"] == "finished":
            break
        time.sleep(0.1)
    url = f"/api/runs/{run_id}/passengers/PNR0002"
    assert c.post(f"{url}/preferences", json={"direct_only": True}).json()["preferences"]["direct_only"] is True
    options = c.get(f"{url}/options?limit=6").json()["options"]
    assert all(o["route"]["type"] == DIRECT for o in options)


def test_chatbot_guided_mode_understands_direct_only():
    from portal.chat import Assistant, Session

    class Client:
        prefs = None

        def booking(self, run_id, pnr):
            return BOOKING

        def set_preferences(self, run_id, pnr, prefs):
            Client.prefs = prefs
            return BOOKING

        def options(self, run_id, pnr, limit=3):
            return []

    s = Session("s1", "r1", "PNR0002")
    Assistant(Client(), None).chat(s, "I only want a direct flight please")
    assert Client.prefs.get("direct_only") is True


BOOKING = {
    "pnr": "PNR0002",
    "passengers": 1,
    "origin": "ORD",
    "dest": "SFO",
    "original_flight": {"flight_id": "AA100", "carrier": "AA", "origin": "ORD", "dest": "SFO", "dep_time": "08:00", "arr_time": "12:30", "cancelled": True},
    "scheduled_arrival_time": "12:30",
    "preferences": {"deadline_time": None, "accessibility": False, "keep_together": True, "overnight_ok": True, "direct_only": True},
    "assignment": None,
}


def test_safe_connections_book_fewer_tight_connections():
    from flightrescue.config import ProtocolConfig
    from flightrescue.simulation import RunOptions, Simulation

    def run(**protocol):
        sim = Simulation(RunOptions(seed=0, passengers=90, high_load=True, write_trace=False, protocol=ProtocolConfig(**protocol)))
        sim.run()
        return sim

    off, on = run(safe_connections=False), run()
    assert on.metrics["passengers_tight_connection"] < off.metrics["passengers_tight_connection"]
    assert on.metrics["recovered_pct"] >= off.metrics["recovered_pct"]
    assert on.metrics["hard_constraint_violations"] == 0
    capped = run(max_layover_minutes=90)
    for a in capped.coordinator.assignments.values():
        if a.itinerary:
            assert all(w <= 90 for w in route_profile(a.itinerary.flight_ids, capped.scenario.flights)["connection_minutes"])


def test_long_wait_is_labelled():
    flights = {**FLIGHTS, "AA303": Flight("AA303", "AA", "DEN", "SFO", 960, 1110, 160, 100)}  # 270 min after AA301
    r = route_profile(["AA301", "AA303"], flights, lambda a: 45)
    assert r["long_wait"] and not r["tight_connection"]
    assert route_text(r, 1) == "1 stop in Denver · 4 h 30 min to change planes (long wait)"


def test_late_first_leg_replans_only_broken_connections():
    from flightrescue.messages import MessageType
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(RunOptions(seed=0, passengers=90, high_load=True, write_trace=False, inbound_delay_events=2, inbound_delay_minutes=60))
    sim.run()
    delays = [m for m in sim.bus.events_since(0) if m.type == MessageType.FLIGHT_DELAYED]
    assert delays and all(m.payload["minutes"] == 60 for m in delays)
    assert sim.metrics["passengers_misconnected"] > 0
    assert sim.metrics["hard_constraint_violations"] == 0
    # every final plan, re-checked against the delayed timetable, still meets each hub's minimum connection time
    for pnr, a in sim.coordinator.assignments.items():
        if a.status == "rebooked" and a.itinerary:
            assert not sim.verifier.check_itinerary(sim.scenario.groups[pnr], a.itinerary, sim.coordinator._carrier_of(pnr), 0, set())
            legs = [sim.scenario.flights[f] for f in a.itinerary.flight_ids]
            assert a.itinerary.arrival == legs[-1].arr
