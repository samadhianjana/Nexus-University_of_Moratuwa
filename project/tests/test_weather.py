"""Mass weather cancellation: next-day capacity, triage, waitlist and recovery flights."""

import pytest

from flightrescue.agents import AirlineInventoryAgent, PassengerCoalitionAgent, RecoveryExchangeCoordinator
from flightrescue.agents.airport import AirportConnectionAgent
from flightrescue.bus import EventBus
from flightrescue.config import ObjectiveWeights, ProtocolConfig
from flightrescue.data.generator import add_next_day_schedule, generate_scenario
from flightrescue.holds import HoldStore
from flightrescue.human import ApprovalQueue
from flightrescue.messages import MessageType
from flightrescue.models import Flight, Itinerary, PassengerGroup
from flightrescue.simulation import RunOptions, Simulation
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


@pytest.fixture(scope="module")
def weather_run():
    """One small weather run (seed 3, 10 passengers per extra cancelled nonstop), shared by the tests below."""
    sim = Simulation(RunOptions(seed=3, weather_cancel_share=0.9, weather_passengers_per_flight=10, write_trace=False))
    sim.run()
    return sim


def test_weather_cancels_most_hub_departures_and_every_passenger_has_an_outcome(weather_run):
    sim = weather_run
    meta = sim.scenario.meta["weather"]
    assert meta["flights_cancelled"] == round(0.9 * meta["departures_in_window"])
    assert sim.metrics["weather_flights_cancelled"] == meta["flights_cancelled"] > 0
    notices = [e for e in sim.bus.events_since(0) if e.type == MessageType.DISRUPTION_NOTICE]
    assert len(notices) == meta["flights_cancelled"]
    assert all(e.payload.get("cause") == "weather" for e in notices)
    assert any(p.startswith("W") for p in sim.scenario.groups)  # passengers of the extra cancelled nonstops
    m = sim.metrics
    outcomes = ("rebooked", "refund", "pending_approval", "waitlisted", "stranded")
    counted = sum(m[f"passengers_{k}"] for k in outcomes)
    assert counted == m["passengers_total"] == sum(g.size for g in sim.scenario.groups.values())
    assert all(a.status in outcomes for a in sim.coordinator.assignments.values())
    # nobody is silently stranded: only a passenger agent nobody can reach
    assert all(a.note == "passenger agent unreachable" for a in sim.coordinator.assignments.values() if a.status == "stranded")
    assert m["hard_constraint_violations"] == 0


def test_default_run_has_no_weather():
    sim = Simulation(RunOptions(seed=3, write_trace=False))
    assert not sim.weather and "weather" not in sim.scenario.meta
    assert not any(fid.endswith("D2") for fid in sim.scenario.flights)


MAIN_SEED_42_RECOVERED_PCT = 67.78  # `python main.py simulate --seed 42` on main before weather mode was added


def test_default_run_is_unchanged_by_weather_mode():
    m = Simulation(RunOptions(seed=42, write_trace=False)).run()
    assert m["recovered_pct"] == MAIN_SEED_42_RECOVERED_PCT
    assert (m["weather_flights_cancelled"], m["passengers_waitlisted"], m["passengers_recovery_flight"]) == (0, 0, 0)


def _scarce_exchange(matching, waitlist=False, unreachable=()):
    """One alternative flight with 3 free seats, wanted by an assisted group of 2 and a group of 3."""
    bus = EventBus("triage")
    flights = {
        "AA100": Flight("AA100", "AA", "ORD", "SFO", 480, 750, 180, 180, cancelled=True),
        "AA201": Flight("AA201", "AA", "ORD", "SFO", 600, 870, 180, 177),
    }
    holds = HoldStore()
    for f in flights.values():
        holds.register_flight(f.flight_id, f.seats_free)
    groups = [
        PassengerGroup("ASSIST", 2, "ORD", "SFO", "AA100", 750, accessibility=True),
        PassengerGroup("FAMILY", 3, "ORD", "SFO", "AA100", 750),
    ]
    airport = AirportConnectionAgent(bus, {})
    agents = {g.pnr: PassengerCoalitionAgent(g, bus, schedule=flights) for g in groups}
    for pnr in unreachable:
        agents[pnr].failed = True
    airline = AirlineInventoryAgent("AA", bus, flights, holds, {"base_transfer_price": 200.0}, 45.0, negotiate=False)
    coord = RecoveryExchangeCoordinator(
        bus,
        flights,
        {"AA": airline},
        agents,
        airport,
        ConstraintVerifier(flights, {}, {}, curfews=airport.curfews),
        holds,
        ApprovalQueue(),
        ObjectiveWeights(),
        ProtocolConfig(matching=matching),
        original_carrier="AA",
    )
    coord.recover(["ASSIST", "FAMILY"], not_before=480, waitlist=waitlist)
    return {p: a.status for p, a in coord.assignments.items()}, bus


def test_triage_gives_scarce_seats_to_assisted_travellers_first():
    triage, _ = _scarce_exchange("greedy")
    # only one of the two groups fits: the assisted group is served first, although the other group is larger
    assert triage["ASSIST"] == "rebooked" and triage["FAMILY"] != "rebooked"


def test_unplaced_groups_are_waitlisted_and_told_unless_unreachable():
    statuses, bus = _scarce_exchange("greedy", waitlist=True)
    assert statuses == {"ASSIST": "rebooked", "FAMILY": "waitlisted"}
    told = [e.payload["pnr"] for e in bus.events_since(0) if e.type == MessageType.WAITLISTED]
    assert told == ["FAMILY"]
    statuses, _ = _scarce_exchange("greedy", waitlist=True, unreachable=["FAMILY"])
    assert statuses["FAMILY"] == "stranded"  # nobody can tell this group, so it is not put on the waitlist
    assert _scarce_exchange("greedy")[0]["FAMILY"] == "stranded"  # without the waitlist: as before


def test_weather_mode_switches_to_triage_matching(weather_run):
    assert weather_run.opts.protocol.matching == "greedy"
    started = next(e for e in weather_run.bus.events_since(0) if e.type == MessageType.RUN_STARTED)
    assert started.payload["weather"]["matching"] == "greedy"
    # the dashboard sizes its cabin from this: everyone to recover, not only the passengers asked for
    assert started.payload["passengers_total"] == weather_run.metrics["passengers_total"] > started.payload["passengers"]
    assert ProtocolConfig().matching == "optimal"  # the shared default is not touched


@pytest.fixture(scope="module")
def cleared_run():
    """Seed 42 with 40 passengers per cancelled nonstop: tomorrow's flights do not take everyone, so recovery
    flights are needed once the weather clears. Records the assignments just before the weather clears."""
    sim = Simulation(RunOptions(seed=42, weather_cancel_share=0.9, weather_passengers_per_flight=40, write_trace=False))
    before = {}
    clears = sim._weather_clears

    def record_then_clear():
        before.update({p: a.to_dict() for p, a in sim.coordinator.assignments.items()})
        before["_events"] = len(sim.bus)
        clears()

    sim._weather_clears = record_then_clear
    sim.run()
    return sim, before


def test_recovery_flights_replan_only_the_waitlist(cleared_run):
    sim, before = cleared_run
    events = before.pop("_events")
    waiting = {p for p, a in before.items() if a["status"] == "waitlisted"}
    assert waiting and len(sim.recovery_flights) == len(sim.airlines)  # one recovery flight per carrier
    after = {p: a.to_dict() for p, a in sim.coordinator.assignments.items()}
    assert {p: a for p, a in after.items() if p not in waiting} == {p: a for p, a in before.items() if p not in waiting}
    on_recovery = [
        p for p, a in sim.coordinator.assignments.items()
        if a.status == "rebooked" and set(a.itinerary.flight_ids) & set(sim.recovery_flights)
    ]
    assert on_recovery and set(on_recovery) <= waiting
    later = sim.bus.events_since(events)
    assert later[0].type == MessageType.CAPACITY_ADDED
    assert [f["flight_id"] for f in later[0].payload["flights"]] == sim.recovery_flights
    assert {e.payload["pnr"] for e in later if "pnr" in e.payload} <= waiting  # nobody else was replanned
    assert all(sim.scenario.flights[f].dep >= sim.opts.weather_clears_at for p in on_recovery for f in sim.coordinator.assignments[p].itinerary.flight_ids)
    assert sim.metrics["hard_constraint_violations"] == 0
    m = sim.metrics
    assert m["passengers_recovery_flight"] == sum(sim.scenario.groups[p].size for p in on_recovery)
    assert m["passengers_next_day"] > 0 and m["voucher_passengers"] > 0  # tomorrow's flights, with care vouchers
    assert m["passengers_waitlisted"] == sum(
        sim.scenario.groups[p].size for p, a in sim.coordinator.assignments.items() if a.status == "waitlisted"
    )


def test_portal_explains_the_waitlist():
    from portal.brand import STATUS_TEXT

    assert STATUS_TEXT["waitlisted"].startswith("On the waitlist") and "refund" in STATUS_TEXT["waitlisted"]
