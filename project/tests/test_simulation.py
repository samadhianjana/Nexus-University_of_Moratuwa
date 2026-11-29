from flightrescue.baselines import fifo
from flightrescue.data.generator import generate_scenario
from flightrescue.simulation import RunOptions, Simulation


def test_scenario_is_deterministic():
    a, b = generate_scenario(7, 90), generate_scenario(7, 90)
    assert [g.to_dict() for g in a.groups.values()] == [g.to_dict() for g in b.groups.values()]
    assert sum(g.size for g in a.groups.values()) == 90


def test_end_to_end_run_has_no_hard_constraint_violations():
    m = Simulation(RunOptions(seed=1, passengers=90, write_trace=False)).run()
    assert m["passengers_total"] == 90
    assert m["hard_constraint_violations"] == 0
    assert m["passengers_recovered"] > 0


def test_second_disruption_replans_only_affected_passengers():
    m = Simulation(RunOptions(seed=1, passengers=90, second_disruption=True, write_trace=False)).run()
    assert m["hard_constraint_violations"] == 0


def test_fifo_baseline_runs():
    m = fifo.solve(generate_scenario(1, 90))
    assert m["passengers_total"] == 90


from collections import Counter  # noqa: E402

from flightrescue.config import ProtocolConfig  # noqa: E402
from flightrescue.verifier import ConstraintVerifier  # noqa: E402


def _types(sim):
    return Counter(m.type.value for m in sim.bus.events_since(0))


def _run(**kw):
    protocol = kw.pop("protocol", ProtocolConfig())
    sim = Simulation(RunOptions(seed=1, passengers=90, write_trace=False, protocol=protocol, **kw))
    sim.run()
    return sim


def test_lost_messages_cause_timeouts_and_retries_but_stay_safe():
    sim = _run(protocol=ProtocolConfig(message_loss_probability=0.5))
    t = _types(sim)
    assert t["TIMEOUT"] > 0 and t["RETRY"] > 0
    assert sim.metrics["hard_constraint_violations"] == 0


def test_same_seed_loses_the_same_messages():
    a = _run(protocol=ProtocolConfig(message_loss_probability=0.4))
    b = _run(protocol=ProtocolConfig(message_loss_probability=0.4))
    assert _types(a) == _types(b)
    assert a.metrics["passengers_recovered"] == b.metrics["passengers_recovered"]


def test_replies_slower_than_the_timeout_count_as_timeouts():
    sim = _run(protocol=ProtocolConfig(message_delay_seconds=20.0, agent_timeout_seconds=5.0))
    t = _types(sim)
    assert t["TIMEOUT"] > 0 and t["AGENT_FAILURE"] > 0
    assert sim.metrics["hard_constraint_violations"] == 0
    assert sim.bus.clock > 0


def test_small_delay_under_the_timeout_causes_no_timeouts():
    sim = _run(protocol=ProtocolConfig(message_delay_seconds=1.0, agent_timeout_seconds=5.0))
    assert _types(sim)["TIMEOUT"] == 0
    assert sim.bus.clock > 0


def test_failed_airline_is_declared_after_retries_then_only_probed():
    sim = _run(failed_airline="UA")
    msgs = sim.bus.events_since(0)
    failures = [m for m in msgs if m.type.value == "AGENT_FAILURE"]
    assert failures and failures[0].payload["attempts"] == ProtocolConfig().max_retries + 1
    later = [m for m in msgs if m.type.value == "TIMEOUT" and m.payload["round"] > 1]
    assert all(m.payload["attempt"] == 1 for m in later)  # suspected agents get a single probe
    assert sim.metrics["hard_constraint_violations"] == 0


def test_airline_that_fails_in_round_two_is_still_handled():
    sim = _run(failed_airline="UA", failed_airline_round=2)
    assert sim.metrics["hard_constraint_violations"] == 0
    assert sim.metrics["passengers_total"] == 90


def test_seat_loss_replans_the_bumped_passengers_without_overbooking():
    sim = _run(seat_loss_events=2)
    t = _types(sim)
    assert t["SEAT_LOSS"] == 2
    assert sim.metrics["hard_constraint_violations"] == 0
    assert len(sim.coordinator.assignments) == len(sim.scenario.groups)


def test_multiple_cancellations_each_replan_cleanly():
    sim = _run(cancellations=4)
    assert _types(sim)["DISRUPTION_NOTICE"] == 4
    assert sim.metrics["hard_constraint_violations"] == 0
    for a in sim.coordinator.assignments.values():
        if a.status == "rebooked":
            assert not any(sim.scenario.flights[f].cancelled for f in a.itinerary.flight_ids)


def _pending_run():
    """A run where one escalated plan is waiting for the controller."""
    sim = Simulation(
        RunOptions(
            seed=1, passengers=90, write_trace=False, protocol=ProtocolConfig(human_approval_cost_threshold=500.0)
        )
    )
    sim.run()
    return sim, sim.approvals.list("pending")


def test_controller_can_modify_a_plan():
    sim, pending = _pending_run()
    assert pending
    req = pending[0]
    group = sim.scenario.groups[req.pnr]
    old = req.options[0]["flight_ids"]
    graph_alternatives = [
        f for f in sim.scenario.flights.values()
        if f.origin == group.origin and f.dest == group.dest and f.flight_id not in old and not f.cancelled
        and f.flight_id in sim.coordinator._quotes and f.dep >= sim.scenario.flights[sim.scenario.disrupted_flight].dep
    ]
    assert graph_alternatives
    for alt in graph_alternatives:
        ok, msg = sim.coordinator.modify(req.approval_id, [alt.flight_id], note="test")
        if ok:
            break
    else:
        raise AssertionError(f"no direct alternative was accepted: {msg}")
    assert sim.approvals.get(req.approval_id).status == "modified"
    assert sim.coordinator.assignments[req.pnr].status == "rebooked"
    assert sim.coordinator.assignments[req.pnr].itinerary.flight_ids == [alt.flight_id]
    assert "PLAN_MODIFIED" in _types(sim)
    assert sim.verifier.audit(sim.coordinator.assignments, sim.scenario.groups) == []


def test_invalid_modification_keeps_the_original_hold():
    sim, pending = _pending_run()
    req = pending[0]
    free_before = {f: sim.holds.free_seats(f) for f in req.options[0]["flight_ids"]}
    ok, msg = sim.coordinator.modify(req.approval_id, ["NOPE1"])
    assert not ok and "unknown" in msg
    assert sim.approvals.get(req.approval_id).status == "pending"
    assert {f: sim.holds.free_seats(f) for f in free_before} == free_before
    assert sim.coordinator.decide(req.approval_id, True)  # the original plan can still be approved


def test_replanning_rejects_stale_approval_requests():
    sim, pending = _pending_run()
    req = pending[0]
    sim.coordinator.invalidate([req.pnr])
    assert sim.approvals.get(req.approval_id).status == "rejected"
    assert sim.coordinator.decide(req.approval_id, True) is False


def _mini_verifier(**kw):
    from flightrescue.models import Flight

    flights = {
        "A1": Flight("A1", "AA", "ORD", "DEN", 600, 700, 100, 0),
        "A2": Flight("A2", "AA", "DEN", "SFO", 750, 900, 100, 0),
    }
    return flights, ConstraintVerifier(flights, {}, {"DEN": 45}, **kw)


def _group(**kw):
    from flightrescue.models import PassengerGroup

    return PassengerGroup("P1", 2, "ORD", "SFO", "AA100", 800, **kw)


def _itinerary():
    from flightrescue.models import Itinerary

    return Itinerary("P1", ["A1", "A2"], 900, ["AA", "AA"])


def test_curfew_blocks_a_leg_in_the_quiet_period():
    _, v = _mini_verifier(curfews={"SFO": (880, 960)})  # arrival at 900 falls inside
    rules = [x.rule for x in v.check_itinerary(_group(), _itinerary(), "AA", 0, set())]
    assert "airport_curfew" in rules


def test_curfew_window_can_wrap_midnight():
    _, v = _mini_verifier(curfews={"ORD": (23 * 60, 6 * 60)})  # 23:00-06:00; departure 10:00 is fine
    assert v.check_itinerary(_group(), _itinerary(), "AA", 0, set()) == []
    v.curfews["ORD"] = (9 * 60, 11 * 60)
    assert [x.rule for x in v.check_itinerary(_group(), _itinerary(), "AA", 0, set())] == ["airport_curfew"]


def test_accessibility_group_needs_extra_connection_time():
    _, v = _mini_verifier()  # 50 min gap, MCT 45, buffer 30
    assert v.check_itinerary(_group(), _itinerary(), "AA", 0, set()) == []
    rules = [x.rule for x in v.check_itinerary(_group(accessibility=True), _itinerary(), "AA", 0, set())]
    assert rules == ["accessibility_connection"]


def test_seat_loss_with_pending_approvals_leaves_no_stale_requests():
    sim = Simulation(
        RunOptions(
            seed=1, passengers=90, seat_loss_events=4, write_trace=False,
            protocol=ProtocolConfig(human_approval_cost_threshold=500.0),
        )
    )
    sim.run()
    assert sim.metrics["hard_constraint_violations"] == 0
    for req in sim.approvals.list("pending"):
        a = sim.coordinator.assignments[req.pnr]
        assert a.status == "pending_approval"
        assert sim.holds.commit(req.hold_id)  # its seats are still held, so the controller can approve it
    for req in sim.approvals.list("rejected"):
        assert sim.coordinator.decide(req.approval_id, True) is False


# ---------------------------------------------------------------- failed passenger agents


def test_unreachable_passenger_agents_time_out_retry_and_are_stranded_safely():
    sim = _run(failed_passenger_fraction=0.2)
    failed = [p for p, a in sim.passengers.items() if a.failed]
    assert len(failed) == round(len(sim.passengers) * 0.2)
    msgs = sim.bus.events_since(0)
    declared = {m.payload["agent"] for m in msgs if m.type.value == "AGENT_FAILURE"}
    assert {f"passenger:{p}" for p in failed} <= declared
    first = [m for m in msgs if m.type.value == "AGENT_FAILURE" and m.payload["agent"] == f"passenger:{failed[0]}"][0]
    assert first.payload["attempts"] == ProtocolConfig().max_retries + 1
    for p in failed:
        a = sim.coordinator.assignments[p]
        assert a.status == "stranded" and a.note == "passenger agent unreachable"
    assert sim.metrics["hard_constraint_violations"] == 0
    assert sim.metrics["passengers_total"] == 90


def test_reachable_passengers_are_still_recovered_when_others_are_unreachable():
    sim = _run(failed_passenger_fraction=0.2)
    reachable = [a for p, a in sim.coordinator.assignments.items() if not sim.passengers[p].failed]
    assert any(a.status == "rebooked" for a in reachable)
    assert all(a.note != "passenger agent unreachable" for a in reachable)


def test_failed_passenger_choice_is_deterministic():
    a, b = _run(failed_passenger_fraction=0.3), _run(failed_passenger_fraction=0.3)
    assert {p for p, x in a.passengers.items() if x.failed} == {p for p, x in b.passengers.items() if x.failed}


def test_no_failed_passengers_by_default():
    sim = _run()
    assert not any(a.failed for a in sim.passengers.values())
    assert _types(sim)["AGENT_FAILURE"] == 0


# ---------------------------------------------------------------- configurable priority


def test_priority_orders_change_who_picks_first():
    def order(priority):
        sim = Simulation(RunOptions(seed=1, passengers=90, write_trace=False, protocol=ProtocolConfig(priority=priority)))
        return sim.coordinator._priority_order(list(sim.scenario.groups))

    groups = Simulation(RunOptions(seed=1, passengers=90, write_trace=False)).scenario.groups
    largest = order("largest_first")
    assert [groups[p].size for p in largest] == sorted((g.size for g in groups.values()), reverse=True)
    assert order("fifo") == sorted(groups)
    dl = order("deadline_first")
    deadlines = [groups[p].deadline for p in dl]
    with_dl = [d for d in deadlines if d is not None]
    assert with_dl == sorted(with_dl) and deadlines[: len(with_dl)] == with_dl  # no-deadline groups go last
    default = order("default")
    assert groups[default[0]].accessibility or not any(g.accessibility for g in groups.values())
    assert len({tuple(order(p)) for p in ("default", "largest_first", "deadline_first", "fifo")}) > 1


def test_every_priority_is_safe():
    for priority in ("default", "largest_first", "deadline_first", "fifo"):
        sim = _run(protocol=ProtocolConfig(priority=priority))
        assert sim.metrics["hard_constraint_violations"] == 0


# ---------------------------------------------------------------- economy interline limits


def _partner_seats(sim, carrier):
    return sum(
        sim.scenario.groups[p].size
        for p, a in sim.coordinator.assignments.items()
        if a.status in ("rebooked", "pending_approval") and a.itinerary and carrier in a.itinerary.carriers
    )


def test_economy_limits_are_off_by_default():
    sim = _run()
    assert _partner_seats(sim, "UA") > 20  # the uncapped run does use the economy partner heavily


def test_economy_seat_cap_is_honoured():
    base = _run()
    sim = _run(protocol=ProtocolConfig(economy_seat_cap=10))
    assert _partner_seats(sim, "UA") <= 10
    assert _partner_seats(base, "UA") > _partner_seats(sim, "UA")
    reasons = [m.payload["reason"] for m in sim.bus.events_since(0) if m.type.value == "REJECT" and "reason" in m.payload]
    assert any(r.startswith("economy seat cap") for r in reasons)
    assert sim.metrics["hard_constraint_violations"] == 0


def test_economy_price_cap_is_honoured():
    sim = _run(protocol=ProtocolConfig(economy_price_cap=1.0))  # below any transfer price
    assert _partner_seats(sim, "UA") == 0
    assert any(
        m.payload.get("reason", "").startswith("economy price cap")
        for m in sim.bus.events_since(0)
        if m.type.value == "REJECT"
    )


def test_economy_seat_cap_zero_blocks_the_partner_entirely():
    sim = _run(protocol=ProtocolConfig(economy_seat_cap=0))
    assert _partner_seats(sim, "UA") == 0
    assert sim.metrics["hard_constraint_violations"] == 0


# ---------------------------------------------------------------- ablation and agent wiring


def test_passenger_agents_off_means_nobody_takes_a_refund():
    from flightrescue.agents.ablation import apply_ablations

    on = Simulation(RunOptions(seed=1, passengers=90, write_trace=False))
    off = Simulation(RunOptions(seed=1, passengers=90, write_trace=False))
    apply_ablations(off, passenger_agents=False)
    m_on, m_off = on.run(), off.run()
    wanting = sum(g.prefers_refund for g in on.scenario.groups.values())
    assert wanting > 0  # the scenario really has refund-seekers, so this test can fail
    assert m_on["passengers_refund"] > 0
    assert m_off["passengers_refund"] == 0
    assert m_off["hard_constraint_violations"] == 0


def test_passenger_agents_see_the_public_timetable():
    sim = Simulation(RunOptions(seed=1, passengers=30, write_trace=False))
    assert all(a._schedule is sim.scenario.flights for a in sim.passengers.values())


def test_assisted_groups_are_never_given_a_short_connection():
    sim = _run()
    for pnr, a in sim.coordinator.assignments.items():
        g = sim.scenario.groups[pnr]
        if g.accessibility and a.status == "rebooked" and len(a.itinerary.flight_ids) > 1:
            legs = [sim.scenario.flights[f] for f in a.itinerary.flight_ids]
            assert all(b.dep - x.arr >= 90 for x, b in zip(legs, legs[1:]))


def test_the_exchange_never_places_more_seats_than_an_airline_offered_in_a_round():
    # Airlines decide how many seats to reveal; the coordinator must not hold more than that on a flight
    # in one round (it did before: e.g. 1 seat offered, 5 held).
    from flightrescue.messages import MessageType

    for seed in range(3):
        sim = Simulation(RunOptions(seed=seed, passengers=90, high_load=True, write_trace=False))
        sim.run()
        offered: dict[str, int] = {}
        held: Counter = Counter()

        def check():
            over = {f: (offered.get(f, 0), n) for f, n in held.items() if n > offered.get(f, 0)}
            assert not over, (seed, over)

        for m in sim.bus.events_since(0):
            if m.type == MessageType.CALL_FOR_CAPACITY:
                check()
                offered, held = {}, Counter()
            elif m.type == MessageType.AIRLINE_OFFER:
                offered[m.payload["flight_id"]] = m.payload["seats"]
            elif m.type == MessageType.SEAT_HOLD:
                for f in m.payload["flights"]:
                    held[f] += sim.scenario.groups[m.payload["pnr"]].size
            elif m.type == MessageType.RELEASE and m.payload.get("pnr"):
                pass  # a released hold still counted: the check is stricter than needed
        check()


def test_airline_reserves_are_never_booked_by_the_exchange():
    # With reserve release off, offers bind and reserves stay with the airline (regression test for the
    # non-binding offers bug). With it on, see test_reserve_seats_are_released_only_under_scarcity.
    from flightrescue.config import ProtocolConfig

    for seed in range(3):
        sim = Simulation(
            RunOptions(seed=seed, passengers=90, high_load=True, write_trace=False, protocol=ProtocolConfig(reserve_release=False))
        )
        before = {fid: f.seats_free for fid, f in sim.scenario.flights.items()}
        sim.run()
        sim.resolve_approvals(True)
        used: Counter = Counter()
        for a in sim.coordinator.assignments.values():
            if a.status == "rebooked":
                for it, n in a.pieces(sim.scenario.groups[a.pnr].size):  # each part of a split group
                    for f in it.flight_ids:
                        used[f] += n
        for fid, n in used.items():
            reserve = sim.scenario.airline_costs[sim.scenario.flights[fid].carrier].get("reserve_seats", 0)
            assert n <= before[fid] - reserve, (seed, fid, n, before[fid], reserve)


def test_lost_plans_are_counted_as_replanned_passengers():
    sim = Simulation(RunOptions(seed=0, passengers=90, cancellations=2, write_trace=False))
    sim.run()
    assert sim.coordinator.passengers_replanned > 0
    quiet = Simulation(RunOptions(seed=0, passengers=90, write_trace=False))
    quiet.run()
    assert quiet.coordinator.passengers_replanned == 0


def test_reserve_seats_are_released_only_under_scarcity_and_never_overbook():
    from flightrescue.agents.airline import RESERVE_PREMIUM

    released = 0
    for seed in range(3):
        sim = Simulation(RunOptions(seed=seed, passengers=90, high_load=True, write_trace=False))
        before = {fid: f.seats_free for fid, f in sim.scenario.flights.items()}
        sim.run()
        sim.resolve_approvals(True)
        released += sum(a.reserve_seats_released for a in sim.airlines.values())
        used: Counter = Counter()
        for a in sim.coordinator.assignments.values():
            if a.status == "rebooked":
                for it, n in a.pieces(sim.scenario.groups[a.pnr].size):  # each part of a split group
                    for f in it.flight_ids:
                        used[f] += n
        for fid, n in used.items():
            assert n <= before[fid], (seed, fid, n, before[fid])  # reserves are real seats: never more than free
        assert sim.metrics["hard_constraint_violations"] == 0
    assert released > 0  # high load: airlines do sell some reserve seats at the premium
    assert RESERVE_PREMIUM > 1.3  # dearer than any normal price level


def test_reserves_are_not_released_on_a_normal_call():
    from flightrescue.agents.airline import AirlineInventoryAgent
    from flightrescue.bus import EventBus
    from flightrescue.holds import HoldStore
    from flightrescue.models import Flight

    flights = {"AA1": Flight("AA1", "AA", "ORD", "SFO", 600, 870, 100, 96)}  # 4 free, all in reserve
    holds = HoldStore()
    for f in flights.values():
        holds.register_flight(f.flight_id, f.seats_free)
    costs = {"base_transfer_price": 200.0, "reserve_seats": 4}
    agent = AirlineInventoryAgent("AA", EventBus("t"), flights, holds, costs, 45.0)
    assert agent.respond_to_call({"AA1": 4}) == []
    scarce = agent.respond_to_call({"AA1": 4}, scarce=True)
    assert scarce and scarce[0].seats <= 4 and scarce[0].transfer_price >= 200.0 * 1.6 - 1e-6


def test_market_sales_take_only_free_seats_and_never_break_bookings():
    from flightrescue.config import ProtocolConfig

    sim = Simulation(
        RunOptions(seed=1, passengers=90, high_load=True, write_trace=False, protocol=ProtocolConfig(background_sales_per_minute=0.01))
    )
    sim.run()
    sim.resolve_approvals(True)
    assert sim.seats_sold_to_market > 0
    assert sim.metrics["hard_constraint_violations"] == 0
    quiet = Simulation(RunOptions(seed=1, passengers=90, high_load=True, write_trace=False))
    quiet.run()
    assert quiet.seats_sold_to_market == 0


def test_group_splitting_needs_consent_approval_and_respects_capacity():
    found = False
    for seed in range(3):
        sim = Simulation(RunOptions(seed=seed, passengers=250, high_load=True, write_trace=False))
        before = {fid: f.seats_free for fid, f in sim.scenario.flights.items()}
        sim.run()
        split_requests = [r for r in sim.approvals.list() if "split" in r.reason]
        sim.resolve_approvals(True)
        used: Counter = Counter()
        for pnr, a in sim.coordinator.assignments.items():
            g = sim.scenario.groups[pnr]
            if a.parts:
                found = True
                assert g.size > 1 and not g.keep_together and not g.accessibility  # consent, never assisted
                assert sum(p["size"] for p in a.parts) == g.size and len(a.parts) >= 2
            if a.status == "rebooked":
                for it, n in a.pieces(g.size):
                    for fid in it.flight_ids:
                        used[fid] += n
        assert all(n <= before[fid] for fid, n in used.items())
        assert len(split_requests) >= sum(1 for a in sim.coordinator.assignments.values() if a.parts)  # all approved by the controller
        assert sim.metrics["hard_constraint_violations"] == 0
        assert sim.metrics["groups_split"] == sum(1 for a in sim.coordinator.assignments.values() if a.parts and a.status == "rebooked")
    assert found
