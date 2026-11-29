from flightrescue.baselines import fifo, oracle, single_agent, stale_central
from flightrescue.baselines.common import Planner, reserves, sellable_seats
from flightrescue.config import ObjectiveWeights
from flightrescue.data.generator import generate_scenario
from flightrescue.evaluation.metrics import compute_metrics
from flightrescue.objective import plan_objective

METHODS = {
    "fifo": fifo.solve,
    "single_agent": single_agent.solve,
    "oracle": lambda sc: oracle.solve(sc, time_limit_s=5),
    "stale_central": lambda sc: stale_central.solve(sc, time_limit_s=5),
}
KEYS = set(compute_metrics({}, {}, [], 0))


def J(m):
    """J(R) without the fairness term: the part the oracle's model minimises."""
    return plan_objective(m, ObjectiveWeights(fairness=0.0))


def test_every_baseline_returns_the_metrics_keys_and_no_violations():
    for name, solve in METHODS.items():
        m = solve(generate_scenario(1, 90))
        assert KEYS <= set(m), name
        assert m["passengers_total"] == 90, name
        assert m["hard_constraint_violations"] == 0, name


def test_baselines_are_deterministic():
    for name, solve in METHODS.items():
        assert solve(generate_scenario(3, 90, True)) == solve(generate_scenario(3, 90, True)), name


def test_oracle_is_never_worse_than_fifo_or_the_single_agent():
    for seed in range(2):
        for n, hl in ((90, False), (90, True)):
            o = METHODS["oracle"](generate_scenario(seed, n, hl))
            for other in ("fifo", "single_agent"):
                m = METHODS[other](generate_scenario(seed, n, hl))
                assert J(o) <= J(m) + 1e-6, (seed, n, other)
                assert o["passengers_recovered"] >= m["passengers_recovered"], (seed, n, other)


def test_refund_requests_are_honoured_by_every_baseline():
    sc = generate_scenario(1, 90)
    wanting = sum(g.size for g in sc.groups.values() if g.prefers_refund)
    assert wanting > 0
    for name, solve in METHODS.items():
        assert solve(generate_scenario(1, 90))["passengers_refund"] == wanting, name


def test_baselines_respect_deadlines_and_capacity():
    sc = generate_scenario(2, 250, True)
    planner = Planner(sc)
    for g in sc.groups.values():
        for it in planner.options(g):
            assert g.deadline is None or it.arrival <= g.deadline
    assert fifo.solve(generate_scenario(2, 250, True))["hard_constraint_violations"] == 0


def test_stale_central_with_fresh_full_data_matches_the_oracle_on_the_same_seats():
    sc = generate_scenario(2, 90)
    planner = Planner(sc)
    o = planner.metrics(oracle.plan(sc, planner, free=sellable_seats(sc), time_limit_s=5)[0])
    s = stale_central.solve(generate_scenario(2, 90), staleness_minutes=0, hidden_fraction=0.0, time_limit_s=5)
    assert s["replay_failures"] == 0
    assert {k: v for k, v in s.items() if k != "replay_failures"} == o


def test_central_methods_never_book_an_airlines_reserve_but_the_oracle_may():
    for seed in range(3):
        sc = generate_scenario(seed, 90, True)
        sellable = sellable_seats(sc)
        for plan in (fifo.plan, single_agent.plan):
            a = plan(sc, Planner(sc), sellable)
            used: dict[str, int] = {}
            for x in a.values():
                if x.status == "rebooked":
                    for f in x.itinerary.flight_ids:
                        used[f] = used.get(f, 0) + sc.groups[x.pnr].size
            assert all(n <= sellable[f] for f, n in used.items()), (seed, plan)
    # the reserve is real seats, so the oracle (which may use it) recovers at least as many
    sc = lambda: generate_scenario(1, 90, True)  # noqa: E731
    assert oracle.solve(sc(), time_limit_s=5)["passengers_recovered"] >= single_agent.solve(sc())["passengers_recovered"]
    assert sum(reserves(sc()).values()) > 0


def test_retrying_failed_bookings_never_delivers_less_and_counts_the_recomputation():
    for seed in range(3):
        sc = lambda: generate_scenario(seed, 90, True)  # noqa: E731
        once = stale_central.solve(sc(), staleness_minutes=10, hidden_fraction=0.0, time_limit_s=3)
        s = sc()
        planner = Planner(s)
        a = stale_central.plan(s, planner, sellable_seats(s), staleness_minutes=10, hidden_fraction=0.0, time_limit_s=3, retries=3)
        assert stale_central.replay_failures(a) <= once["replay_failures"]
        assert planner.passengers_replanned > 0  # the first plan failed somewhere, so it planned again
        assert planner.metrics(a)["hard_constraint_violations"] == 0


def test_stale_data_makes_plans_fail_and_hiding_partners_costs_recovery():
    sc = lambda: generate_scenario(1, 90, True)  # noqa: E731
    fresh = stale_central.solve(sc(), staleness_minutes=0, hidden_fraction=0.0, time_limit_s=3)
    stale = stale_central.solve(sc(), staleness_minutes=30, hidden_fraction=0.0, time_limit_s=3)
    hidden = stale_central.solve(sc(), staleness_minutes=0, hidden_fraction=1.0, time_limit_s=3)
    assert stale["replay_failures"] > 0
    assert stale["passengers_recovered"] <= fresh["passengers_recovered"]
    assert hidden["passengers_recovered"] <= fresh["passengers_recovered"]
    assert hidden["replay_failures"] == 0  # it never plans onto what it cannot see


def test_oracle_always_returns_a_plan_even_with_almost_no_time():
    sc = generate_scenario(0, 500, True)
    m = oracle.solve(sc, time_limit_s=0.01)
    assert m["passengers_recovered"] >= fifo.solve(generate_scenario(0, 500, True))["passengers_recovered"]
    assert m["hard_constraint_violations"] == 0


def test_fifo_costs_are_priced_like_the_other_methods():
    assert fifo.solve(generate_scenario(1, 90))["total_cost"] > 0


def test_public_view_hides_private_preferences_and_passengers_confirm():
    from flightrescue.baselines import single_agent
    from flightrescue.baselines.common import Planner, public_scenario, sellable_seats, with_passenger_confirmation
    from flightrescue.data.generator import generate_scenario

    sc = generate_scenario(3, 90, True)
    view = public_scenario(sc)
    assert all(g.deadline is None and not g.prefers_refund and g.overnight_ok for g in view.groups.values())
    assert any(g.deadline is not None for g in sc.groups.values())  # the real scenario is untouched
    planner = Planner(sc)
    out = with_passenger_confirmation(single_agent.plan)(sc, planner, sellable_seats(sc))
    for pnr, a in out.items():
        g = sc.groups[pnr]
        if g.prefers_refund:
            assert a.status == "refund"
        if a.status == "rebooked":  # every delivered plan was accepted by the passenger's real preferences
            assert planner._agents[pnr].acceptable(a.itinerary)[0]
            assert g.deadline is None or a.itinerary.arrival <= g.deadline
    assert planner.metrics(out)["hard_constraint_violations"] == 0


def test_hub_disruption_cancels_several_carriers_and_keeps_the_base_scenario():
    from flightrescue.data.generator import disrupted_flights, generate_scenario, original_carrier, recovery_start

    base = generate_scenario(0, 90, True)
    hub = generate_scenario(0, 90, True, hub_cancellations=3)
    cancelled = disrupted_flights(hub)
    assert len(cancelled) == 3 and len({hub.flights[f].carrier for f in cancelled}) == 3
    assert sum(g.size for g in hub.groups.values()) == 270
    assert recovery_start(hub) == hub.flights[hub.disrupted_flight].dep
    assert {original_carrier(hub, p) for p in hub.groups} == {hub.flights[f].carrier for f in cancelled}
    for pnr, g in base.groups.items():  # the original passengers are untouched
        assert hub.groups[pnr] == g


def test_airlines_alone_is_the_single_agent_when_one_carrier_is_disrupted():
    from flightrescue.evaluation.runner import Scenario, run_method

    sc = Scenario("n090_high", 90, True)
    a, b = run_method("airlines_alone", 1, sc), run_method("single_agent", 1, sc)
    assert a["recovered_pct"] == b["recovered_pct"] and a["total_cost"] == b["total_cost"]


def test_hub_disruption_runs_every_method_without_violations():
    from flightrescue.evaluation.runner import Scenario, run_method

    sc = Scenario("hub_3", 30, True, options={"hub_cancellations": 3})
    for m in ("flightrescue", "airlines_alone", "single_agent", "oracle"):
        r = run_method(m, 0, sc)
        assert r["passengers_total"] == 90 and r["hard_constraint_violations"] == 0
        assert r.get("rule_violations", 0) == 0
