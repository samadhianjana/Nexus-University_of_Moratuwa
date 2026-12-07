import math
from dataclasses import replace

from flightrescue.evaluation.metrics import accessibility_breaches, compute_metrics, gini
from flightrescue.models import Assignment, Flight, Itinerary, PassengerGroup


def group(pnr, size):
    return PassengerGroup(pnr, size, "ORD", "SFO", "AA100", 600)


def rebooked(pnr, delay, price=100.0, legs=1):
    it = Itinerary(pnr, [f"F{i}" for i in range(legs)], 600 + delay, ["AA"] * legs, price)
    return Assignment(pnr, "rebooked", it, delay)


def rebooked_on(pnr, flight_ids):
    return Assignment(pnr, "rebooked", Itinerary(pnr, flight_ids, 1000, ["AA"] * len(flight_ids), 0.0), 60)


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


def test_waitlisted_passengers_are_counted_but_not_recovered():
    groups = {"A": group("A", 2), "W": group("W", 3), "S": group("S", 1)}
    a = {"A": rebooked("A", 60), "W": Assignment("W", "waitlisted"), "S": Assignment("S", "stranded")}
    m = compute_metrics(groups, a, [], 0)
    assert (m["passengers_waitlisted"], m["passengers_stranded"], m["passengers_recovered"]) == (3, 1, 2)
    assert m["class_stranded_gap"] == 0.0  # one class only
    two = {**groups, "E": replace(group("E", 1), priority_class="elite")}
    # waitlisted passengers count like stranded ones for fairness: 4 of 6 standard passengers have no seat yet
    assert compute_metrics(two, {**a, "E": rebooked("E", 30)}, [], 0)["class_stranded_gap"] == round(4 / 6, 4)


def test_next_day_and_recovery_flight_passengers_are_counted():
    flights = {
        "T": flight("T", 1260, 1530),  # departs 21:00 today, lands after midnight: still today's trip
        "D": flight("D", 1440 + 540, 1440 + 810),  # tomorrow's flight
        "R": flight("R", 1320, 1590),  # recovery flight after the weather cleared
    }
    groups = {"A": group("A", 2), "B": group("B", 3), "C": group("C", 1)}
    a = {"A": rebooked_on("A", ["T"]), "B": rebooked_on("B", ["D"]), "C": rebooked_on("C", ["R"])}
    m = compute_metrics(groups, a, [], 0, flights=flights, recovery_flights={"R"})
    assert (m["passengers_next_day"], m["passengers_recovery_flight"]) == (3, 1)
    assert compute_metrics(groups, a, [], 0)["passengers_next_day"] == 0  # needs the timetable


def test_violations_are_counted_and_an_empty_run_does_not_divide_by_zero():
    m = compute_metrics({"A": group("A", 1)}, {"A": rebooked("A", 0)}, violations=["x", "y"], messages=0)
    assert m["hard_constraint_violations"] == 2 and m["recovered_pct"] == 100.0
    empty = compute_metrics({}, {}, [], 0)
    assert empty["passengers_total"] == 0 and empty["recovered_pct"] == 0.0 and empty["mean_delay_minutes"] == 0.0


def flight(fid, dep, arr):
    return Flight(fid, "AA", "X", "Y", dep, arr, capacity=100, booked=0)


def test_assisted_passengers_on_unsuitable_itineraries_are_counted():
    flights = {"F0": flight("F0", 600, 700), "F1": flight("F1", 760, 860), "F2": flight("F2", 900, 1000), "F3": flight("F3", 800, 900)}
    groups = {
        "OK": replace(group("OK", 2), accessibility=True),  # one connection with 100 min: fine
        "TWO": replace(group("TWO", 3), accessibility=True),  # two connections: too many
        "TIGHT": replace(group("TIGHT", 1), accessibility=True),  # 60 min to connect: under 90
        "NOT": group("NOT", 4),  # not assisted, so the same tight itinerary is fine
    }
    a = {
        "OK": rebooked_on("OK", ["F0", "F3"]),
        "TWO": rebooked_on("TWO", ["F0", "F1", "F2"]),
        "TIGHT": rebooked_on("TIGHT", ["F0", "F1"]),
        "NOT": rebooked_on("NOT", ["F0", "F1"]),
    }
    assert compute_metrics(groups, a, [], 0, flights=flights)["accessibility_violations"] == 4  # TWO (3) + TIGHT (1)
    # without the timetable only the number of connections can be checked
    assert compute_metrics(groups, a, [], 0)["accessibility_violations"] == 3
    assert accessibility_breaches(groups["TWO"], ["F0", "F1", "F2"], flights) == ["2 connections", "40 min connection"]
    assert accessibility_breaches(groups["NOT"], ["F0", "F1", "F2"], flights) == []


def test_stranded_or_refunded_assisted_passengers_are_not_accessibility_violations():
    g = {"A": replace(group("A", 2), accessibility=True), "B": replace(group("B", 1), accessibility=True)}
    m = compute_metrics(g, {"A": Assignment("A", "stranded"), "B": Assignment("B", "refund")}, [], 0)
    assert m["accessibility_violations"] == 0


def test_long_delays_count_passengers_at_three_hours_or_more():
    groups = {"A": group("A", 2), "B": group("B", 3), "C": group("C", 1)}
    a = {"A": rebooked("A", 179), "B": rebooked("B", 180), "C": rebooked("C", 600)}
    assert compute_metrics(groups, a, [], 0)["passengers_delayed_3h_plus"] == 4  # B and C, per passenger


def test_class_gaps_compare_priority_classes():
    groups = {"E": replace(group("E", 1), priority_class="elite"), "S1": group("S1", 1), "S2": group("S2", 1)}
    a = {"E": rebooked("E", 30), "S1": rebooked("S1", 90), "S2": Assignment("S2", "stranded")}
    m = compute_metrics(groups, a, [], 0)
    # standard: S1 waits 90, S2 is stranded and counts at the worst delay (90) -> mean 90; elite: 30
    assert m["class_delay_gap"] == 60.0
    assert m["class_stranded_gap"] == 0.5  # half the standard class is stranded, none of the elite
    one_class = compute_metrics({"A": group("A", 1)}, {"A": rebooked("A", 10)}, [], 0)
    assert one_class["class_delay_gap"] == 0.0 and one_class["class_stranded_gap"] == 0.0


def test_the_metric_keys_are_stable():
    # other modules, the API and the dashboard read these keys; renaming one is a contract change
    assert set(compute_metrics({}, {}, [], 0)) == {
        "passengers_total", "passengers_recovered", "recovered_pct", "passengers_rebooked", "passengers_refund",
        "passengers_pending_approval", "passengers_stranded", "passengers_delayed_3h_plus", "mean_delay_minutes",
        "median_delay_minutes", "p95_delay_minutes", "total_delay_minutes", "total_cost", "connections",
        "passengers_direct", "passengers_one_stop", "direct_share_pct", "passengers_tight_connection", "delay_gini",
        "class_delay_gap", "class_stranded_gap", "groups_split", "accessibility_violations",
        "hard_constraint_violations", "messages_exchanged", "passengers_waitlisted", "passengers_next_day",
        "passengers_recovery_flight",
    }  # fmt: skip


def test_direct_and_transit_passengers_are_counted():
    flights = {"D": flight("D", 600, 870), "L1": flight("L1", 540, 690), "L2": flight("L2", 700, 900), "L3": flight("L3", 800, 950)}
    groups = {"A": group("A", 2), "B": group("B", 3), "C": group("C", 1)}
    a = {
        "A": rebooked_on("A", ["D"]),  # direct
        "B": rebooked_on("B", ["L1", "L2"]),  # 10 min to connect: tight
        "C": rebooked_on("C", ["L1", "L3"]),  # 110 min to connect
    }
    m = compute_metrics(groups, a, [], 0, flights=flights, min_connection={"Y": 5})
    assert (m["passengers_direct"], m["passengers_one_stop"], m["passengers_tight_connection"]) == (2, 4, 3)
    assert m["passengers_direct"] + m["passengers_one_stop"] == m["passengers_rebooked"]


def test_direct_share_counts_passengers_not_groups():
    flights = {"D": flight("D", 600, 870), "L1": flight("L1", 540, 690), "L3": flight("L3", 800, 950)}
    groups = {"A": group("A", 3), "B": group("B", 2), "C": group("C", 4)}
    a = {"A": rebooked_on("A", ["D"]), "B": rebooked_on("B", ["L1", "L3"])}  # C is stranded: not counted
    m = compute_metrics(groups, a, [], 0, flights=flights)
    assert (m["passengers_direct"], m["passengers_one_stop"], m["direct_share_pct"]) == (3, 2, 60.0)
    assert compute_metrics(groups, {}, [], 0, flights=flights)["direct_share_pct"] == 0.0


def test_airline_economics_counts_partner_seats_and_balances_the_ledger():
    from flightrescue.data.generator import generate_scenario
    from flightrescue.evaluation.economics import airline_economics
    from flightrescue.models import Assignment, Itinerary

    sc = generate_scenario(0, 30, False)
    free = {fid: f.seats_free for fid, f in sc.flights.items()}
    partner = next(f for f in sc.flights.values() if f.carrier == "UA" and (f.origin, f.dest) == ("ORD", "SFO"))
    pnr, g = next(iter(sc.groups.items()))
    base = sc.airline_costs["UA"]["base_transfer_price"]
    a = {pnr: Assignment(pnr, "rebooked", Itinerary(pnr, [partner.flight_id], partner.arr, ["UA"], base), 0)}
    e = airline_economics(sc, a, free)
    assert e["interline_seats"] == g.size
    assert e["partner_revenue"] == round(base * g.size, 2)
    assert 0 < e["partner_displacement_cost"] < e["partner_revenue"]
    assert e["interline_balance"] == {"AA": -g.size, "UA": g.size}
    own = next(f for f in sc.flights.values() if f.carrier == "AA" and f.flight_id != sc.disrupted_flight and f.dest == "SFO")
    b = {pnr: Assignment(pnr, "rebooked", Itinerary(pnr, [own.flight_id], own.arr, ["AA"], 100.0), 0)}
    assert airline_economics(sc, b, free)["interline_seats"] == 0  # own flight: no transfer
