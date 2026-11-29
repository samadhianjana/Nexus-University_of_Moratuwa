from flightrescue.agents.ablation import apply_ablations
from flightrescue.agents.airline import AirlineInventoryAgent
from flightrescue.agents.airport import AirportConnectionAgent
from flightrescue.agents.passenger import PassengerCoalitionAgent
from flightrescue.bus import EventBus
from flightrescue.config import ObjectiveWeights
from flightrescue.holds import HoldStore
from flightrescue.models import Assignment, Flight, Itinerary, PassengerGroup
from flightrescue.objective import class_fairness, itinerary_cost, plan_objective
from flightrescue.simulation import RunOptions, Simulation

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


# ---------------------------------------------------------------- passenger


def test_passenger_rejects_itineraries_past_deadline():
    agent = PassengerCoalitionAgent(_group(deadline=SCHEDULED + 120), _bus())
    late, ok = _it(["AA2"], SCHEDULED + 200), _it(["AA1"], SCHEDULED + 60)
    assert agent.acceptable(late) == (False, "misses hard arrival deadline")
    assert agent.bid([late, ok]) == [ok]
    assert agent.bid([late]) == []


def test_passenger_rejects_overnight_when_not_ok():
    agent = PassengerCoalitionAgent(_group(overnight_ok=False), _bus())
    assert not agent.acceptable(_it(["AA9"], 24 * 60 + 30))[0]


def test_passenger_utility_prefers_less_delay_fewer_connections_and_slack():
    agent = PassengerCoalitionAgent(_group(), _bus())
    early, late = _it(["AA1"], SCHEDULED + 60), _it(["AA2"], SCHEDULED + 180)
    direct, one_stop = _it(["AA1"], SCHEDULED + 60), _it(["AA4", "AA5"], SCHEDULED + 60)
    assert agent.utility(early) > agent.utility(late)
    assert agent.utility(direct) > agent.utility(one_stop)
    tight = PassengerCoalitionAgent(_group(deadline=SCHEDULED + 100), _bus())
    assert tight.utility(_it(["A"], SCHEDULED + 30)) - tight.utility(_it(["B"], SCHEDULED + 90)) > 60  # slack penalty


def test_assisted_passenger_needs_time_to_connect():
    schedule = {
        "AA4": Flight("AA4", "AA", "ORD", "DEN", 600, 750, 160, 0),
        "AA5": Flight("AA5", "AA", "DEN", "SFO", 810, 900, 160, 0),  # 60 min gap
        "AA6": Flight("AA6", "AA", "DEN", "SFO", 870, 960, 160, 0),  # 120 min gap
    }
    agent = PassengerCoalitionAgent(_group(accessibility=True), _bus(), schedule=schedule)
    assert not agent.acceptable(_it(["AA4", "AA5"], 900))[0]
    assert agent.acceptable(_it(["AA4", "AA6"], 960))[0]
    assisted = PassengerCoalitionAgent(_group(accessibility=True), _bus())
    plain = PassengerCoalitionAgent(_group(), _bus())
    one_stop = _it(["AA4", "AA6"], 960)
    assert assisted.utility(one_stop) < plain.utility(one_stop)


def test_refund_preference_and_passenger_agents_off():
    agent = PassengerCoalitionAgent(_group(prefers_refund=True, deadline=SCHEDULED + 10), _bus())
    its = [_it(["AA2"], SCHEDULED + 200), _it(["AA1"], SCHEDULED + 60)]
    assert agent.bid(its) == []
    agent.active = False  # ablation: no preferences, ranked by arrival
    assert [i.flight_ids for i in agent.bid(its)] == [["AA1"], ["AA2"]]


# ---------------------------------------------------------------- group splitting


def test_group_is_never_split_without_consent():
    options = [(_it(["AA1"], SCHEDULED + 60), 2), (_it(["AA2"], SCHEDULED + 120), 2)]
    together = PassengerCoalitionAgent(_group(size=4, keep_together=True), _bus())
    assert not together.split_consent()
    assert together.propose_split(options) is None
    assisted = PassengerCoalitionAgent(_group(size=4, keep_together=False, accessibility=True), _bus())
    assert assisted.propose_split(options) is None


def test_split_proposal_needs_approval_and_covers_everyone():
    agent = PassengerCoalitionAgent(_group(size=4, keep_together=False), _bus())
    options = [(_it(["AA2"], SCHEDULED + 120), 3), (_it(["AA1"], SCHEDULED + 60), 2)]
    p = agent.propose_split(options)
    assert p["requires_approval"] is True and p["consent"] is True
    assert sum(part["size"] for part in p["parts"]) == 4
    assert p["parts"][0]["flight_ids"] == ["AA1"]  # best itinerary first
    # No split when one itinerary fits the whole group, or when seats do not cover it
    assert agent.propose_split([(_it(["AA1"], SCHEDULED + 60), 4)]) is None
    assert agent.propose_split([(_it(["AA1"], SCHEDULED + 60), 1), (_it(["AA2"], SCHEDULED + 90), 1)]) is None


# ---------------------------------------------------------------- airport


def test_airport_curfew_closure_and_slots():
    airport = AirportConnectionAgent(_bus(), {"DEN": 45})
    f1 = Flight("AA4", "AA", "ORD", "DEN", 600, 750, 160, 0)
    f2 = Flight("AA5", "AA", "DEN", "SFO", 810, 900, 160, 0)
    tight = Flight("AA6", "AA", "DEN", "SFO", 780, 870, 160, 0)  # 30 min < 45 MCT
    assert airport.connection_ok(f1, f2) and not airport.connection_ok(f1, tight)
    airport.restrict_slots("DEN", [13])
    assert not airport.connection_ok(f1, f2)  # departs DEN 13:30
    assert airport.itinerary_ok([f2])[0]  # a direct flight needs no transfer slot
    airport.slot_restrictions.clear()
    airport.set_curfew("SFO", 14 * 60 + 45, 6 * 60)  # wraps midnight
    assert not airport.connection_ok(f1, f2)  # arrives SFO 15:00
    assert airport.itinerary_ok([f2]) == (False, "AA5 arrives SFO during curfew")
    airport.curfews.clear()
    airport.close_airport("DEN")
    assert not airport.connection_ok(f1, f2)
    airport.reopen_airport("DEN")
    assert airport.itinerary_ok([f1, f2]) == (True, "")


def test_airport_curfew_is_shared_with_the_verifier():
    sim = Simulation(RunOptions(seed=1, passengers=30, write_trace=False))
    sim.airport.set_curfew("SFO", 0, 23 * 60 + 59)  # SFO closed nearly all day
    m = sim.run()
    assert m["passengers_rebooked"] == 0
    assert m["hard_constraint_violations"] == 0


# ---------------------------------------------------------------- objective


def test_itinerary_cost_charges_assisted_connections_more():
    w = ObjectiveWeights()
    it = _it(["AA4", "AA5"], SCHEDULED + 60)
    assert itinerary_cost(_group(accessibility=True), it, w) > itinerary_cost(_group(), it, w)


def test_class_fairness_gap():
    groups = {
        "P1": _group(pnr="P1", size=2, priority_class="elite"),
        "P2": _group(pnr="P2", size=2, priority_class="standard"),
        "P3": _group(pnr="P3", size=1, priority_class="standard"),
    }
    equal = {p: Assignment(p, "rebooked", delay_minutes=60) for p in groups}
    f = class_fairness(groups, equal)
    assert f["delay_gap"] == 0 and f["stranded_gap"] == 0
    skewed = {"P1": Assignment("P1", "rebooked", delay_minutes=30), "P2": Assignment("P2", "rebooked", delay_minutes=90),
              "P3": Assignment("P3", "stranded")}
    f = class_fairness(groups, skewed)
    assert f["by_class"]["standard"]["stranded_share"] == round(1 / 3, 4)
    assert f["delay_gap"] == 60.0 and f["stranded_gap"] == round(1 / 3, 4)
    w = ObjectiveWeights()
    metrics = {"delay_gini": 0.1}
    assert plan_objective(metrics, w, groups, skewed) > plan_objective(metrics, w, groups, equal) == plan_objective(metrics, w)


# ---------------------------------------------------------------- end to end and ablations


def test_runs_stay_safe_with_every_ablation():
    for negotiation in (True, False):
        for passenger_agents in (True, False):
            sim = Simulation(RunOptions(seed=3, passengers=90, write_trace=False))
            apply_ablations(sim, negotiation=negotiation, passenger_agents=passenger_agents)
            m = sim.run()
            assert m["hard_constraint_violations"] == 0
            assert m["groups_split"] == 0
            assert m["passengers_total"] == 90


def test_voucher_ask_only_for_overnight_and_never_for_assisted_or_deadline():
    from flightrescue.agents.passenger import PassengerCoalitionAgent
    from flightrescue.bus import EventBus
    from flightrescue.models import Itinerary, PassengerGroup

    def agent(**kw):
        g = PassengerGroup("P1", 2, "ORD", "SFO", "AA100", 750, overnight_ok=False, delay_cost_per_min=1.0, **kw)
        return PassengerCoalitionAgent(g, EventBus("t"))

    late = Itinerary("P1", ["UA1"], 24 * 60 + 30, ["UA"], 200.0)
    early = Itinerary("P1", ["UA2"], 900, ["UA"], 200.0)
    assert agent().voucher_ask(late) == 2 * (100.0 + 50.0)
    assert agent().voucher_ask(early) is None  # already acceptable
    assert agent(accessibility=True).voucher_ask(late) is None
    assert agent(deadline=800).voucher_ask(late) is None  # a deadline is never traded for money


def test_vouchers_are_paid_and_counted_in_cost():
    from flightrescue.evaluation.runner import Scenario, run_method

    sc = Scenario("hub_3", 90, True, options={"hub_cancellations": 3})
    on = run_method("flightrescue", 0, sc)
    off = run_method("flightrescue", 0, Scenario("hub_3", 90, True, options={"hub_cancellations": 3}, protocol={"vouchers": False}))
    assert on["voucher_passengers"] > 0 and on["vouchers_paid"] > 0
    assert off["voucher_passengers"] == 0
    assert on["recovered_pct"] >= off["recovered_pct"]
