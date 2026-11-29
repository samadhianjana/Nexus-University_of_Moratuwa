from collections import Counter

import pytest

from flightrescue.baselines import fifo, single_agent
from flightrescue.data.generator import apply_preferences, generate_scenario
from flightrescue.evaluation.stress import StressEvents, run_central
from flightrescue.simulation import RunOptions, Simulation


def used_flights(assignments):
    return Counter(f for a in assignments.values() if a.status == "rebooked" for f in a.itinerary.flight_ids)


@pytest.mark.parametrize("plan, solve", [(fifo.plan, fifo.solve), (single_agent.plan, single_agent.solve)])
def test_without_events_the_replay_is_the_plain_baseline(plan, solve):
    a, planner = run_central(generate_scenario(3, 90, True), plan)
    assert planner.metrics(a) == solve(generate_scenario(3, 90, True))


def test_nobody_is_booked_on_a_failed_airline():
    sc = generate_scenario(0, 90, True)
    a, planner = run_central(sc, fifo.plan, StressEvents(failed_airline="UA"))
    assert all(sc.flights[f].carrier != "UA" for f in used_flights(a))
    assert planner.metrics(a)["hard_constraint_violations"] == 0
    # UA had seats to offer, so losing it can only hurt
    assert planner.metrics(a)["passengers_recovered"] <= fifo.solve(generate_scenario(0, 90, True))["passengers_recovered"]


def test_extra_cancellations_are_replanned_off_the_cancelled_flights():
    sc = generate_scenario(1, 90, True)
    a, planner = run_central(sc, single_agent.plan, StressEvents(cancellations=4))
    cancelled = {f for f, fl in sc.flights.items() if fl.cancelled}
    assert len(cancelled) == 4  # the disrupted flight and three rebooking flights
    assert not cancelled & set(used_flights(a))
    assert planner.metrics(a)["hard_constraint_violations"] == 0
    assert set(a) == set(sc.groups)  # every group still has an outcome


def test_seat_loss_shrinks_the_busiest_flights_and_keeps_the_plan_within_capacity():
    sc = generate_scenario(2, 90, True)
    before = {f: fl.capacity for f, fl in sc.flights.items()}
    a, planner = run_central(sc, fifo.plan, StressEvents(seat_loss_events=2, seat_loss_fraction=0.3))
    shrunk = [f for f, fl in sc.flights.items() if fl.capacity < before[f]]
    assert len(shrunk) == 2
    for f, n in used_flights(a).items():
        seats = sum(sc.groups[p].size for p, x in a.items() if x.status == "rebooked" and f in x.itinerary.flight_ids)
        assert seats <= sc.flights[f].capacity - sc.flights[f].booked
    assert planner.metrics(a)["hard_constraint_violations"] == 0


def test_only_the_events_a_central_planner_can_meet_are_taken_from_the_options():
    ev = StressEvents.from_options({"second_disruption": True, "failed_passenger_fraction": 0.5, "preferences": "strict"})
    assert ev == StressEvents(cancellations=2)


def test_preference_profiles():
    base = generate_scenario(5, 90)
    strict = apply_preferences(generate_scenario(5, 90), "strict")
    flexible = apply_preferences(generate_scenario(5, 90), "flexible")
    assert all(g.deadline is not None and g.deadline <= g.scheduled_arrival + 360 and not g.overnight_ok for g in strict.groups.values())
    assert all(g.deadline is None and g.overnight_ok for g in flexible.groups.values())
    assert strict.flights == base.flights and [g.size for g in strict.groups.values()] == [g.size for g in base.groups.values()]
    assert apply_preferences(generate_scenario(5, 90), "mixed").groups == base.groups
    with pytest.raises(ValueError):
        apply_preferences(base, "relaxed")


def test_the_simulation_applies_the_preference_profile():
    sim = Simulation(RunOptions(seed=0, passengers=30, preferences="strict", write_trace=False))
    assert all(g.deadline is not None for g in sim.scenario.groups.values())


def test_central_outage_delays_the_central_plan_and_the_exchange_fails_over():
    from flightrescue.evaluation.runner import Scenario, run_method

    calm = Scenario("calm", 90, True)
    down = Scenario("down", 90, True, options={"outage_minutes": 30})
    assert run_method("single_agent", 0, down)["recovered_pct"] <= run_method("single_agent", 0, calm)["recovered_pct"]
    fr = run_method("flightrescue", 0, down)
    assert fr["hard_constraint_violations"] == 0 and fr["seats_sold_to_market"] >= 0


def test_one_market_sales_rate_for_every_method():
    from flightrescue.baselines import stale_central
    from flightrescue.config import MARKET_SALES_PER_MINUTE
    from flightrescue.evaluation.stress import StressEvents
    from flightrescue.simulation import RunOptions

    assert stale_central.SALES_PER_MINUTE == MARKET_SALES_PER_MINUTE
    assert StressEvents().outage_sales_per_minute == MARKET_SALES_PER_MINUTE == RunOptions().outage_sales_per_minute
