"""Demand feedback between rounds, and the offer contract between airlines and the exchange."""

from collections import Counter

from flightrescue.agents.airline import AirlineInventoryAgent
from flightrescue.agents.passenger import PassengerCoalitionAgent
from flightrescue.bus import EventBus
from flightrescue.config import ProtocolConfig
from flightrescue.evaluation.runner import rule_violations
from flightrescue.holds import HoldStore
from flightrescue.messages import MessageType
from flightrescue.models import Flight, Itinerary, Offer, PassengerGroup
from flightrescue.simulation import RunOptions, Simulation


def _airline(costs=None):
    flights = {
        "AA1": Flight("AA1", "AA", "ORD", "SFO", 600, 870, 180, 100),  # 80 free
        "AA2": Flight("AA2", "AA", "ORD", "SFO", 700, 970, 180, 100),  # 80 free
    }
    holds = HoldStore()
    for f in flights.values():
        holds.register_flight(f.flight_id, f.seats_free)
    costs = costs or {"base_transfer_price": 200.0, "reserve_seats": 4}
    return AirlineInventoryAgent("AA", EventBus("t"), flights, holds, costs, 45.0), holds


def _by_flight(offers):
    return {o.flight_id: o for o in offers}


# ---------------------------------------------------------------- airline side


def test_report_releases_more_and_reserve_only_on_the_short_flight():
    blanket, _ = _airline()
    targeted, _ = _airline()
    demand = {"AA1": 200, "AA2": 200}
    everywhere = _by_flight(blanket.respond_to_call(demand, scarce=True))
    report = {"AA1": {"offered": 40, "taken": 40, "unmet": 30}, "AA2": {"offered": 40, "taken": 10, "unmet": 0}}
    aimed = _by_flight(targeted.respond_to_call(demand, feedback=report))
    # the short flight is treated as scarce, exactly as before
    assert aimed["AA1"].seats == everywhere["AA1"].seats
    # the flight with spare offered seats is not opened up further
    assert aimed["AA2"].seats <= everywhere["AA2"].seats
    assert targeted.reserve_seats_released <= blanket.reserve_seats_released


def test_flight_nobody_took_is_not_revealed_further_and_is_cheapest():
    agent, _ = _airline()
    report = {"AA2": {"offered": 6, "taken": 0, "unmet": 0}}
    aa2 = _by_flight(agent.respond_to_call({"AA1": 50, "AA2": 50}, feedback=report))["AA2"]
    assert aa2.seats <= 6
    assert aa2.transfer_price == 200.0


def test_covered_flight_keeps_its_offer_but_never_widens_it():
    agent, _ = _airline()
    report = {"AA1": {"offered": 10, "taken": 5, "unmet": 3}}  # 5 offered seats left, 3 wanted: covered
    aa1 = _by_flight(agent.respond_to_call({"AA1": 200}, feedback=report))["AA1"]
    assert 3 <= aa1.seats <= 10


def test_no_report_and_no_scarcity_behaves_as_before():
    a, _ = _airline()
    b, _ = _airline()
    plain = [(o.flight_id, o.seats, o.transfer_price) for o in a.respond_to_call({"AA1": 30, "AA2": 30})]
    empty = [(o.flight_id, o.seats, o.transfer_price) for o in b.respond_to_call({"AA1": 30, "AA2": 30}, feedback={})]
    assert plain == empty


def test_reserve_never_sold_when_not_allowed():
    agent, _ = _airline()
    report = {"AA1": {"offered": 40, "taken": 40, "unmet": 300}}
    agent.respond_to_call({"AA1": 300}, feedback=report, allow_reserve=False)
    assert agent.reserve_seats_released == 0


def test_guard_trims_seats_to_what_is_free_and_drops_bad_prices():
    agent, holds = _airline()
    state = {"AA1": {"wanted": 500}, "AA2": {"wanted": 500}}
    safe = agent._guard({"AA1": (999, 200.0), "AA2": (5, 10_000.0)}, state)
    assert safe == {"AA1": (holds.free_seats("AA1"), 200.0)}
    assert agent.offers_guarded == 2


# ---------------------------------------------------------------- passenger side


def test_passenger_names_only_acceptable_unoffered_itineraries():
    group = PassengerGroup("PNR0001", 2, "ORD", "SFO", "AA100", 750, deadline=1000)
    agent = PassengerCoalitionAgent(group, EventBus("t"))
    fine = Itinerary("PNR0001", ["AA5"], 900, ["AA"])
    late = Itinerary("PNR0001", ["AA6"], 1200, ["AA"])
    agent.bid([], unoffered=[late, fine])
    assert [it.flight_ids for it in agent.last_also_wanted] == [["AA5"]]
    msg = agent.bus.events_since(0)[-1]
    assert msg.type == MessageType.REJECT and msg.payload["also_wanted"] == [["AA5"]]


# ---------------------------------------------------------------- the exchange


def _sim(**protocol):
    protocol.setdefault("demand_feedback", True)  # off by default; these tests are about the feedback path
    return Simulation(
        RunOptions(seed=3, passengers=250, high_load=True, write_trace=False, seat_loss_events=1, protocol=ProtocolConfig(**protocol))
    )


def test_each_airline_hears_only_about_its_own_flights():
    sim = _sim()
    sim.run()
    reports = [m for m in sim.bus.events_since(0) if m.type == MessageType.DEMAND_REPORT]
    assert reports, "a high-load run needs more than one round"
    for m in reports:
        carrier = m.payload["carrier"]
        assert m.recipient == f"airline:{carrier}"
        assert all(f["flight_id"] in sim.airlines[carrier]._flights for f in m.payload["flights"])


def test_feedback_off_sends_no_reports():
    sim = _sim(demand_feedback=False)
    sim.run()
    assert not any(m.type == MessageType.DEMAND_REPORT for m in sim.bus.events_since(0))


def test_feedback_run_stays_safe():
    sim = _sim()
    sim.run()
    types = Counter(m.type for m in sim.bus.events_since(0))
    assert types[MessageType.COMMIT] > 0
    assert rule_violations(sim) == 0
    assert types[MessageType.OFFER_REJECTED] == 0  # the built-in airlines keep the contract


def test_exchange_rejects_offers_that_break_the_contract():
    sim = _sim()
    coord = sim.coordinator
    aa = next(a for a in sim.airlines.values() if a._flights)
    own = next(iter(aa._flights))
    other = next(fid for fid, f in sim.scenario.flights.items() if f.carrier != aa.carrier)
    good = Offer("OF1", aa.carrier, own, 2, 300.0, 45.0, version=5)
    cases = {
        "not operated": Offer("OF2", aa.carrier, other, 2, 300.0, 45.0, version=5),
        "out of range": Offer("OF3", aa.carrier, own, 99, 300.0, 45.0, version=5),
        "invalid price": Offer("OF4", aa.carrier, own, 2, -1.0, 45.0, version=5),
        "no hold": Offer("OF5", aa.carrier, own, 2, 300.0, 0.0, version=5),
    }
    owned = {own: 4}
    assert coord._offer_problem(aa, good, owned) == ""
    for name, offer in cases.items():
        assert coord._offer_problem(aa, offer, owned), name
    coord._offer_versions[aa.carrier] = 9
    assert "stale" in coord._offer_problem(aa, good, owned)
