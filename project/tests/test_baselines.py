from flightrescue.baselines import fifo, oracle, single_agent, stale_central
from flightrescue.baselines.common import Planner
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
    for seed in range(4):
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


def test_stale_central_with_fresh_full_data_matches_the_oracle():
    o = oracle.solve(generate_scenario(2, 90), time_limit_s=5)
    s = stale_central.solve(generate_scenario(2, 90), staleness_minutes=0, hidden_fraction=0.0, time_limit_s=5)
    assert s["replay_failures"] == 0
    assert {k: v for k, v in s.items() if k != "replay_failures"} == o


def test_stale_data_makes_plans_fail_and_hiding_partners_costs_recovery():
    sc = lambda: generate_scenario(1, 250, True)  # noqa: E731
    fresh = stale_central.solve(sc(), staleness_minutes=0, hidden_fraction=0.0, time_limit_s=5)
    stale = stale_central.solve(sc(), staleness_minutes=30, hidden_fraction=0.0, time_limit_s=5)
    hidden = stale_central.solve(sc(), staleness_minutes=0, hidden_fraction=1.0, time_limit_s=5)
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
