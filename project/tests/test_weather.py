"""Mass weather cancellation: next-day capacity, triage, waitlist and recovery flights."""

from flightrescue.agents.airport import AirportConnectionAgent
from flightrescue.bus import EventBus
from flightrescue.data.generator import add_next_day_schedule, generate_scenario
from flightrescue.models import Flight, Itinerary, PassengerGroup
from flightrescue.verifier import ConstraintVerifier


def test_next_day_schedule_copies_every_flight_one_day_later():
    base = generate_scenario(7)
    before = {fid: (f.dep, f.arr, f.capacity, f.booked) for fid, f in base.flights.items()}
    sc = add_next_day_schedule(generate_scenario(7))
    assert len(sc.flights) == 2 * len(before)
    for fid, (dep, arr, cap, booked) in before.items():
        f = sc.flights[fid]
        assert (f.dep, f.arr, f.capacity, f.booked) == (dep, arr, cap, booked)  # today's flights unchanged
        copy = sc.flights[f"{fid}D2"]
        assert (copy.dep, copy.arr) == (dep + 1440, arr + 1440)
        assert (copy.carrier, copy.origin, copy.dest, copy.capacity) == (f.carrier, f.origin, f.dest, cap)
        assert 0 <= copy.booked <= copy.capacity and not copy.cancelled
    # repeatable, and the base scenario's own random draws are untouched
    again = add_next_day_schedule(generate_scenario(7))
    assert {k: f.booked for k, f in again.flights.items()} == {k: f.booked for k, f in sc.flights.items()}
    assert {k: g.to_dict() for k, g in sc.groups.items()} == {k: g.to_dict() for k, g in base.groups.items()}


def test_next_day_departure_is_not_flagged_by_a_night_curfew():
    morning = Flight("AA201D2", "AA", "ORD", "SFO", 1440 + 600, 1440 + 870, 180, 100)
    night = Flight("AA299D2", "AA", "ORD", "SFO", 1440 + 60, 1440 + 330, 180, 100)
    flights = {f.flight_id: f for f in (morning, night)}
    airport = AirportConnectionAgent(EventBus("t"), {})
    airport.set_curfew("ORD", 23 * 60, 6 * 60)  # 23:00 to 06:00
    verifier = ConstraintVerifier(flights, {}, {}, curfews=airport.curfews)
    group = PassengerGroup("P1", 1, "ORD", "SFO", "AA100", 750)

    def rules(f):
        it = Itinerary("P1", [f.flight_id], f.arr, [f.carrier])
        return [v.rule for v in verifier.check_itinerary(group, it, "AA", 0, set())]

    assert "airport_curfew" not in rules(morning)  # 10:00 tomorrow
    assert airport.flight_ok(morning)[0]
    assert "airport_curfew" in rules(night)  # 01:00 tomorrow really is in the curfew
    assert not airport.flight_ok(night)[0]
