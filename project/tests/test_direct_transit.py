"""Gap 5, direct and transit alternatives: both are offered, never more than one stop, and a passenger may ask for
direct flights only (docs/PROJECT_DETAILS.md, "Direct and transit alternatives")."""

from flightrescue.models import Flight
from flightrescue.routing import DIRECT, TRANSIT, route_label, route_profile
from portal.brand import itinerary_view, route_text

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
    assert route_text(r, 1) == "1 stop via Denver · 1 h 20 min to change planes (tight connection)"
    assert route_label(["AA301", "AA302"], FLIGHTS) == "1 stop via DEN" and route_label(["AA200"], FLIGHTS) == "direct"
    view = itinerary_view({"legs": [], "flight_ids": ["AA301", "AA302"], "arrival_time": "15:20", "connections": 1, "route": r})
    assert view["route"] == "1 stop via Denver" and not view["direct"]
    assert not route_profile(["AA301", "AA302"], FLIGHTS, lambda a: 45)["tight_connection"]


def test_match_and_commit_messages_say_direct_or_one_stop():
    from flightrescue.messages import MessageType
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False))
    sim.run()
    labelled = [m for m in sim.bus.events_since(0) if m.type in (MessageType.PROVISIONAL_MATCH, MessageType.COMMIT) and "flights" in m.payload]
    assert labelled
    for m in labelled:
        assert m.payload["route"] == route_label(m.payload["flights"], sim.scenario.flights)
    assert {m.payload["route"].split(" via ")[0] for m in labelled} == {"direct", "1 stop"}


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


def test_direct_only_system_setting_never_books_a_connection():
    import pytest

    from flightrescue.config import ProtocolConfig
    from flightrescue.routing import max_legs
    from flightrescue.simulation import RunOptions, Simulation

    both = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False))
    both.run()
    direct = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False, protocol=ProtocolConfig(max_connections=0)))
    direct.run()
    assert direct.metrics["passengers_one_stop"] == 0 and direct.metrics["connections"] == 0
    assert direct.metrics["direct_share_pct"] == 100.0
    assert all(len(a.itinerary.flight_ids) == 1 for a in direct.coordinator.assignments.values() if a.itinerary)
    assert both.metrics["passengers_one_stop"] > 0  # with both, some passengers do connect on this seed
    for m in (both.metrics, direct.metrics):
        assert m["passengers_direct"] + m["passengers_one_stop"] == m["passengers_rebooked"]
    assert direct.metrics["hard_constraint_violations"] == 0
    assert (max_legs(0), max_legs(1)) == (1, 2)
    with pytest.raises(ValueError):
        max_legs(2)  # never two stops


def test_verifier_rejects_two_stops():
    from flightrescue.models import Itinerary, PassengerGroup
    from flightrescue.verifier import ConstraintVerifier

    flights = {**FLIGHTS, "AA304": Flight("AA304", "AA", "SFO", "LAX", 980, 1060, 160, 100)}
    verifier = ConstraintVerifier(flights, {}, {})
    g = PassengerGroup("P1", 1, "ORD", "LAX", "AA100", 1000)
    rules = [v.rule for v in verifier.check_itinerary(g, Itinerary("P1", ["AA301", "AA302", "AA304"], 1060), "AA", 0, set())]
    assert "max_connections" in rules
    assert not verifier.check_itinerary(g, Itinerary("P1", ["AA301", "AA302"], 920), "AA", 0, set())


def test_baselines_follow_the_same_one_stop_rule():
    from flightrescue.baselines.common import Planner
    from flightrescue.data.generator import generate_scenario

    sc = generate_scenario(1, 90, high_load=True)
    planner = Planner(sc)

    def lengths():
        return {len(it.flight_ids) for g in sc.groups.values() for it in planner.options(g)}

    assert lengths() == {1, 2}
    planner.max_connections = 0
    assert lengths() == {1}


def test_passenger_who_wants_direct_refuses_a_connection():
    from flightrescue.agents.passenger import PassengerCoalitionAgent
    from flightrescue.bus import EventBus
    from flightrescue.models import Itinerary, PassengerGroup

    g = PassengerGroup("P1", 2, "ORD", "SFO", "AA100", 750, max_connections=0)
    agent = PassengerCoalitionAgent(g, EventBus("t"))
    assert agent.acceptable(Itinerary("P1", ["AA200"], 870))[0]
    assert agent.acceptable(Itinerary("P1", ["AA301", "AA302"], 920)) == (False, "direct flights only")
    g.max_connections = 1  # the default: one change of plane is fine
    assert agent.acceptable(Itinerary("P1", ["AA301", "AA302"], 920))[0]


def test_direct_is_preferred_unless_a_connection_is_clearly_sooner():
    from flightrescue.agents.passenger import CONNECTION_PENALTY, PassengerCoalitionAgent
    from flightrescue.bus import EventBus
    from flightrescue.config import ObjectiveWeights
    from flightrescue.models import Itinerary, PassengerGroup
    from flightrescue.objective import itinerary_cost

    g = PassengerGroup("P1", 1, "ORD", "SFO", "AA100", 750, delay_cost_per_min=1.0)
    agent = PassengerCoalitionAgent(g, EventBus("t"))
    direct = Itinerary("P1", ["AA200"], 870)

    def one_stop(arrival):
        return Itinerary("P1", ["AA301", "AA302"], arrival)

    assert agent.utility(direct) > agent.utility(one_stop(870))  # same arrival: direct
    assert agent.utility(direct) > agent.utility(one_stop(870 - int(CONNECTION_PENALTY) + 5))  # a little sooner: direct
    assert agent.utility(one_stop(870 - 90)) > agent.utility(direct)  # clearly sooner: the connection
    w = ObjectiveWeights()
    assert itinerary_cost(g, direct, w) < itinerary_cost(g, one_stop(870), w)  # J(R) agrees


def test_groups_that_want_direct_flights_never_get_a_connection():
    from flightrescue.simulation import RunOptions, Simulation

    sim = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False))
    for g in sim.scenario.groups.values():
        g.max_connections = 0
    sim.run()
    rebooked = [a for a in sim.coordinator.assignments.values() if a.status == "rebooked"]
    assert rebooked and all(len(it.flight_ids) == 1 for a in rebooked for it, _ in a.pieces(sim.scenario.groups[a.pnr].size))
    assert sim.metrics["hard_constraint_violations"] == 0


def test_direct_pref_profile_changes_only_the_connection_preference():
    from flightrescue.data.generator import apply_preferences, direct_only_groups, generate_scenario

    base = generate_scenario(4, 90)
    sc = apply_preferences(generate_scenario(4, 90), "direct_pref")
    chosen = direct_only_groups(base)
    assert chosen and len(chosen) < len(base.groups)
    for pnr, g in sc.groups.items():
        assert g.max_connections == (0 if pnr in chosen else 1)
        assert {**g.to_dict(), "max_connections": 1} == {**base.groups[pnr].to_dict(), "max_connections": 1}
    top = sorted(g.delay_cost_per_min for g in base.groups.values())[(3 * len(base.groups)) // 4]
    assert all(pnr in chosen for pnr, g in base.groups.items() if g.delay_cost_per_min >= top)  # business travellers
    assert all(g.max_connections == 0 for g in apply_preferences(generate_scenario(4, 90), "strict").groups.values())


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
    assert c.post(f"{url}/preferences", json={"max_connections": 0}).json()["preferences"]["max_connections"] == 0
    options = c.get(f"{url}/options?limit=6").json()["options"]
    assert all(len(o["flight_ids"]) == 1 and o["route"]["type"] == DIRECT for o in options)
    assert c.post(f"{url}/preferences", json={"max_connections": 2}).status_code == 422  # never more than one stop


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
    assert Client.prefs.get("max_connections") == 0


BOOKING = {
    "pnr": "PNR0002",
    "passengers": 1,
    "origin": "ORD",
    "dest": "SFO",
    "original_flight": {"flight_id": "AA100", "carrier": "AA", "origin": "ORD", "dest": "SFO", "dep_time": "08:00", "arr_time": "12:30", "cancelled": True},
    "scheduled_arrival_time": "12:30",
    "preferences": {"deadline_time": None, "accessibility": False, "keep_together": True, "overnight_ok": True, "max_connections": 0},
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
    assert route_text(r, 1) == "1 stop via Denver · 4 h 30 min to change planes (long wait)"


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
