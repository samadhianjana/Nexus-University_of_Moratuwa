import math

from flightrescue.evaluation.metrics import compute_metrics, gini
from flightrescue.models import Assignment, Itinerary, PassengerGroup


def group(pnr, size):
    return PassengerGroup(pnr, size, "ORD", "SFO", "AA100", 600)


def rebooked(pnr, delay, price=100.0, legs=1):
    it = Itinerary(pnr, [f"F{i}" for i in range(legs)], 600 + delay, ["AA"] * legs, price)
    return Assignment(pnr, "rebooked", it, delay)


def test_gini_known_values():
    assert gini([5, 5, 5, 5]) == 0.0  # everyone equal
    assert math.isclose(gini([0, 0, 0, 10]), 0.75)  # one person has everything: (n-1)/n
    assert gini([]) == 0.0 and gini([0, 0]) == 0.0


def test_metrics_on_a_hand_built_plan():
    groups = {"A": group("A", 2), "B": group("B", 3), "C": group("C", 1), "D": group("D", 4), "E": group("E", 2)}
    assignments = {
        "A": rebooked("A", 60, price=100.0),  # 2 pax, 60 min late, cost 200
        "B": rebooked("B", 120, price=50.0, legs=2),  # 3 pax, 120 min late, one connection, cost 150
        "C": Assignment("C", "refund"),
        "D": Assignment("D", "stranded"),
        "E": Assignment("E", "pending_approval"),
    }
    m = compute_metrics(groups, assignments, violations=[], messages=17)
    assert m["passengers_total"] == 12
    assert (m["passengers_rebooked"], m["passengers_refund"], m["passengers_stranded"], m["passengers_pending_approval"]) == (5, 1, 4, 2)
    assert m["passengers_recovered"] == 6 and m["recovered_pct"] == 50.0  # rebooked and refunded; pending is not recovered
    assert m["total_delay_minutes"] == 2 * 60 + 3 * 120  # delays are per passenger, not per group
    assert m["mean_delay_minutes"] == 96.0  # 480 / 5
    assert m["median_delay_minutes"] == 120.0
    assert m["total_cost"] == 350.0
    assert m["connections"] == 3  # one connection for each of the 3 passengers in B
    assert m["messages_exchanged"] == 17 and m["hard_constraint_violations"] == 0
    assert math.isclose(m["delay_gini"], gini([60, 60, 120, 120, 120]), abs_tol=1e-4)


def test_a_group_with_no_assignment_counts_as_stranded():
    m = compute_metrics({"A": group("A", 3)}, {}, [], 0)
    assert m["passengers_stranded"] == 3 and m["recovered_pct"] == 0.0


def test_violations_are_counted_and_an_empty_run_does_not_divide_by_zero():
    m = compute_metrics({"A": group("A", 1)}, {"A": rebooked("A", 0)}, violations=["x", "y"], messages=0)
    assert m["hard_constraint_violations"] == 2 and m["recovered_pct"] == 100.0
    empty = compute_metrics({}, {}, [], 0)
    assert empty["passengers_total"] == 0 and empty["recovered_pct"] == 0.0 and empty["mean_delay_minutes"] == 0.0


def test_the_metric_keys_are_stable():
    # other modules, the API and the dashboard read these keys; renaming one is a contract change
    assert set(compute_metrics({}, {}, [], 0)) == {
        "passengers_total", "passengers_recovered", "recovered_pct", "passengers_rebooked", "passengers_refund",
        "passengers_pending_approval", "passengers_stranded", "mean_delay_minutes", "median_delay_minutes",
        "p95_delay_minutes", "total_delay_minutes", "total_cost", "connections", "delay_gini", "groups_split",
        "accessibility_violations", "hard_constraint_violations", "messages_exchanged",
    }  # fmt: skip
