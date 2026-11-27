from flightrescue.agents.airline import AirlineInventoryAgent
from flightrescue.bus import EventBus
from flightrescue.holds import HoldStore
from flightrescue.models import Flight, Itinerary, PassengerGroup

SCHEDULED = 750  # 12:30


def _bus():
    return EventBus("test")


def _group(**kw):
    base = dict(pnr="PNR0001", size=2, origin="ORD", dest="SFO", original_flight="AA100", scheduled_arrival=SCHEDULED)
    base.update(kw)
    return PassengerGroup(**base)


def _it(flights, arrival, pnr="PNR0001", carriers=None, price=0.0):
    return Itinerary(pnr, list(flights), arrival, carriers or ["AA"] * len(flights), price)


def _airline(flights, costs=None, holds=None, **kw):
    holds = holds or HoldStore()
    for f in flights.values():
        holds.register_flight(f.flight_id, f.seats_free)
    return AirlineInventoryAgent("AA", _bus(), flights, holds, costs or {"base_transfer_price": 200.0}, 45.0, **kw), holds


def _flights():
    return {
        "AA1": Flight("AA1", "AA", "ORD", "SFO", 600, 870, 180, 100),  # 80 free, half full
        "AA2": Flight("AA2", "AA", "ORD", "SFO", 700, 970, 180, 175),  # 5 free, nearly full
        "AA3": Flight("AA3", "AA", "ORD", "SFO", 800, 1070, 180, 180),  # full
        "UA1": Flight("UA1", "UA", "ORD", "SFO", 600, 870, 180, 0),  # another carrier
    }


# ---------------------------------------------------------------- airline


def test_airline_never_offers_more_than_it_holds_or_was_asked():
    flights = _flights()
    agent, holds = _airline(flights, {"base_transfer_price": 200.0, "reserve_seats": 2})
    offers = agent.respond_to_call({"AA1": 500, "AA2": 500, "AA3": 10, "UA1": 10})
    by_flight = {o.flight_id: o for o in offers}
    assert "AA3" not in by_flight and "UA1" not in by_flight  # full, and not its flight
    for fid, o in by_flight.items():
        assert 0 < o.seats <= holds.free_seats(fid) - 2
    agent2, _ = _airline(_flights())
    small = agent2.respond_to_call({"AA1": 3})
    assert small[0].seats <= 3
    assert agent2.last_solver_status == "OPTIMAL"


def test_airline_reveals_only_part_of_its_inventory():
    agent, holds = _airline(_flights())
    offers = agent.respond_to_call({"AA1": 1000})
    assert offers[0].seats < holds.free_seats("AA1")


def test_airline_prices_scarce_seats_higher():
    agent, _ = _airline(_flights())
    by_flight = {o.flight_id: o for o in agent.respond_to_call({"AA1": 4, "AA2": 4})}
    assert by_flight["AA2"].transfer_price > by_flight["AA1"].transfer_price


def test_airline_respects_held_seats_and_failure():
    agent, holds = _airline(_flights())
    holds.try_hold("PNR9", [("AA2", 5)], 60)
    assert agent.respond_to_call({"AA2": 4}) == []
    agent.failed = True
    assert agent.respond_to_call({"AA1": 4}) == []


def test_airline_is_deterministic():
    a = [(o.flight_id, o.seats, o.transfer_price) for o in _airline(_flights())[0].respond_to_call({"AA1": 40, "AA2": 9})]
    b = [(o.flight_id, o.seats, o.transfer_price) for o in _airline(_flights())[0].respond_to_call({"AA1": 40, "AA2": 9})]
    assert a == b


def test_negotiation_off_posts_base_price():
    agent, holds = _airline(_flights(), negotiate=False)
    offers = agent.respond_to_call({"AA1": 1000, "AA2": 2})
    assert {o.transfer_price for o in offers} == {200.0}
    assert {o.flight_id: o.seats for o in offers} == {"AA1": holds.free_seats("AA1"), "AA2": 2}
