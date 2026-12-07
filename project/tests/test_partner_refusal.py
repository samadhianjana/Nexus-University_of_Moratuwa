"""Gap 3: airlines may refuse another airline's passengers (partner policy, reciprocity ledger)."""

import math

from flightrescue.agents.airline import AirlineInventoryAgent
from flightrescue.bus import EventBus
from flightrescue.holds import HoldStore
from flightrescue.messages import MessageType
from flightrescue.models import Flight

BASE = 200.0


def _ua(policy, **costs):
    flights = {
        "UA1": Flight("UA1", "UA", "ORD", "SFO", 600, 870, 180, 140),  # 40 free
        "UA2": Flight("UA2", "UA", "ORD", "DEN", 620, 780, 150, 120),  # 30 free
    }
    holds = HoldStore()
    for f in flights.values():
        holds.register_flight(f.flight_id, f.seats_free)
    bus = EventBus("test")
    agent = AirlineInventoryAgent("UA", bus, flights, holds, {"base_transfer_price": BASE, "partner_policy": policy, **costs}, 45.0)
    return agent, bus, holds


def _refusals(bus):
    return [m for m in bus.events_since(0) if m.type == MessageType.PARTNER_REFUSAL]


def test_accept_policy_lets_partners_use_every_seat():
    ua, bus, _ = _ua("accept")
    offers = ua.respond_to_call({"UA1": 10, "UA2": 6}, own_demand={"UA1": 0, "UA2": 0})
    assert offers and all(o.partner_seats is None for o in offers)
    assert not _refusals(bus)


def test_default_costs_accept_partners():
    flights = {"UA1": Flight("UA1", "UA", "ORD", "SFO", 600, 870, 180, 140)}
    holds = HoldStore()
    holds.register_flight("UA1", 40)
    ua = AirlineInventoryAgent("UA", EventBus("t"), flights, holds, {"base_transfer_price": BASE}, 45.0)
    assert ua.partner_policy == "accept"
    assert all(o.partner_seats is None for o in ua.respond_to_call({"UA1": 8}))


def test_refuse_policy_gives_partners_nothing_and_says_so():
    ua, bus, _ = _ua("refuse")
    offers = ua.respond_to_call({"UA1": 10, "UA2": 6}, own_demand={"UA1": 4, "UA2": 0})
    assert all(o.partner_seats == 0 for o in offers)
    # only the airline's own passengers' seats are revealed; UA2 (no own demand) is not offered at all
    assert [(o.flight_id, o.seats) for o in offers] == [("UA1", 4)]
    refusals = _refusals(bus)
    assert {m.payload["flight_id"] for m in refusals} == {"UA1", "UA2"}
    assert all(m.payload["reason"] == "policy" and m.payload["withheld"] > 0 for m in refusals)
    assert all("free" not in m.payload for m in refusals)  # never its free-seat count
    assert ua.partner_seats_withheld == sum(m.payload["withheld"] for m in refusals)


def test_own_first_protects_own_passengers_and_needs_the_premium():
    ua, bus, holds = _ua("own_first")
    # round 1, not scarce: quoted below the partner premium, so partners get nothing yet
    calm = ua.respond_to_call({"UA1": 10}, own_demand={"UA1": 0})
    assert not calm
    assert _refusals(bus)[-1].payload["reason"] == "below_premium"
    # seats are scarce: the airline quotes at least the premium and opens the unprotected seats to partners
    hot = ua.respond_to_call({"UA1": 40}, scarce=True, own_demand={"UA1": 0})
    (o,) = hot
    assert o.transfer_price >= 1.2 * BASE - 0.01
    protect = math.ceil(0.3 * holds.free_seats("UA1"))
    assert 0 < o.partner_seats <= o.seats
    assert o.partner_seats <= holds.free_seats("UA1") - protect


def test_reciprocity_overrides_refusal():
    ua, bus, _ = _ua("refuse")
    offers = ua.respond_to_call({"UA1": 10, "UA2": 6}, own_demand={"UA1": 0, "UA2": 0}, ledger={"AA": 7})
    assert offers and all(o.partner_seats == o.seats for o in offers)  # only seats partners may use are revealed
    assert sum(o.partner_seats for o in offers) == 7  # exactly the seats owed, across the call
    # owing less than the request still withholds the rest, and says so
    assert any(m.payload["flight_id"] == "UA1" for m in _refusals(bus))


def test_reciprocity_skips_the_premium():
    ua, _, _ = _ua("own_first")
    (o,) = ua.respond_to_call({"UA1": 10}, scarce=True, own_demand={"UA1": 0}, ledger={"AA": 5})
    assert o.partner_seats >= min(o.seats, 5)


# ---------------------------------------------------------------- the exchange respects partner seats

from collections import Counter  # noqa: E402

import pytest  # noqa: E402

from flightrescue.simulation import RunOptions, Simulation  # noqa: E402


def _sim(**kw):
    sim = Simulation(RunOptions(write_trace=False, **kw))
    sim.run()
    return sim


def _partner_pax(sim, carrier):
    """Passengers of other carriers planned (booked or waiting for approval) on `carrier`'s flights."""
    c = sim.coordinator
    return sum(
        sim.scenario.groups[p].size
        for p, a in c.assignments.items()
        if a.itinerary and carrier in a.itinerary.carriers and c._carrier_of(p) != carrier
    )


def test_refusing_airline_carries_no_partner_passengers():
    assert _partner_pax(_sim(seed=3), "UA") > 0  # accepting, United takes American's passengers
    sim = _sim(seed=3, airline_policies={"UA": "refuse"})
    assert _partner_pax(sim, "UA") == 0
    assert sim.metrics["hard_constraint_violations"] == 0
    assert any(m.type == MessageType.PARTNER_REFUSAL for m in sim.bus.events_since(0))


def test_refusal_in_a_hub_disruption_still_lets_the_refuser_use_partners():
    sim = _sim(seed=3, hub_cancellations=3, airline_policies={"UA": "refuse"})
    assert _partner_pax(sim, "UA") == 0
    c = sim.coordinator
    ua_on_partners = sum(
        sim.scenario.groups[p].size
        for p, a in c.assignments.items()
        if a.itinerary and c._carrier_of(p) == "UA" and set(a.itinerary.carriers) - {"UA"}
    )
    assert ua_on_partners > 0  # without reciprocity, refusing costs United nothing: the free-rider problem


def test_assignment_model_respects_partner_seats():
    sim = Simulation(RunOptions(seed=3, write_trace=False, airline_policies={"UA": "own_first"}))
    c = sim.coordinator
    original = c._optimal_choices
    checked = []

    def wrapped(pnrs, bids):
        left = dict(c._partner_left)
        out = original(pnrs, bids)
        used = Counter()
        for pnr, it in out.items():
            for f in it.flight_ids:
                if f in left and c.flights[f].carrier != c._carrier_of(pnr):
                    used[f] += c.passengers[pnr].group.size
        assert all(used[f] <= left[f] for f in used)
        checked.append(sum(used.values()))
        return out

    c._optimal_choices = wrapped
    sim.run()
    assert checked and sum(checked) > 0  # partner seats were really in play
    for p, a in c.assignments.items():
        assert a.status != "stranded" or not a.note.startswith("partner refused") or c.partner_blocked[p]


def test_unknown_policy_is_rejected():
    with pytest.raises(ValueError):
        Simulation(RunOptions(write_trace=False, airline_policies={"UA": "sometimes"}))


def test_groups_stranded_by_a_refusal_are_labelled():
    sim = _sim(seed=42, high_load=True, cancellations=2, airline_policies={"UA": "refuse"})
    stranded = [a for a in sim.coordinator.assignments.values() if a.status == "stranded"]
    assert stranded and all(a.note == "partner refused: UA" for a in stranded)


# ---------------------------------------------------------------- reciprocity ledger


def test_ledger_makes_a_refusing_airline_repay_its_debt():
    sim = _sim(seed=3, airline_policies={"UA": "refuse"}, interline_ledger={"UA->AA": 40})
    assert 0 < _partner_pax(sim, "UA")
    c = sim.coordinator
    booked = sum(
        sim.scenario.groups[p].size
        for p, a in c.assignments.items()
        if a.status == "rebooked" and a.itinerary and "UA" in a.itinerary.carriers and c._carrier_of(p) == "AA"
    )
    assert c.ledger()["AA->UA"] == booked  # this run's partner seats are added to the ledger
    assert c.debts("UA", {"UA->AA": 40, "AA->UA": 15}) == {"AA": 25}  # net of what AA's passengers took back
    assert c.debts("AA", {"UA->AA": 40, "AA->UA": 15}) == {}
    assert sim.metrics["hard_constraint_violations"] == 0


def test_exchange_refuses_offers_that_break_reciprocity():
    from flightrescue.models import Offer

    sim = Simulation(RunOptions(seed=3, write_trace=False, interline_ledger={"UA->AA": 10}))
    c, ua = sim.coordinator, sim.airlines["UA"]
    fid = next(f for f, fl in sim.scenario.flights.items() if fl.carrier == "UA" and not fl.cancelled)
    stingy = Offer("OF1", "UA", fid, 8, 250.0, 45.0, partner_seats=2)
    assert c._check_reciprocity(ua, [stingy], {"AA": 10}) == []
    assert c.offers_breaking_reciprocity == 1
    fair = Offer("OF2", "UA", fid, 8, 250.0, 45.0, partner_seats=8)
    assert c._check_reciprocity(ua, [fair], {"AA": 10}) == [fair]
    assert c._check_reciprocity(ua, [stingy], {}) == [stingy]  # owing nothing, refusing is the airline's right


def test_bad_ledger_entry_is_rejected():
    with pytest.raises(ValueError):
        Simulation(RunOptions(write_trace=False, interline_ledger={"UA": 5}))


# ---------------------------------------------------------------- options, metrics, CLI, study


def test_refusal_metrics_are_reported():
    keys = {"partner_seats_withheld", "passengers_blocked_by_refusal", "passengers_stranded_by_refusal", "offers_breaking_reciprocity"}
    accept = _sim(seed=42, high_load=True, cancellations=2)
    assert keys <= set(accept.metrics) and all(accept.metrics[k] == 0 for k in keys)
    refuse = _sim(seed=42, high_load=True, cancellations=2, airline_policies={"UA": "refuse"})
    assert refuse.metrics["partner_seats_withheld"] > 0
    assert refuse.metrics["passengers_stranded_by_refusal"] > 0
    assert refuse.metrics["passengers_blocked_by_refusal"] >= refuse.metrics["passengers_stranded_by_refusal"]
    finished = [m for m in refuse.bus.events_since(0) if m.type == MessageType.RUN_FINISHED][-1]
    assert finished.payload["interline_ledger"] == refuse.coordinator.ledger()


def test_cli_parses_policies_and_ledger():
    from main import parse_pairs

    assert parse_pairs("UA=refuse, WN=own_first") == {"UA": "refuse", "WN": "own_first"}
    assert parse_pairs("UA->AA=40,WN->UA=3", number=True) == {"UA->AA": 40, "WN->UA": 3}
    assert parse_pairs(None) == {}
    with pytest.raises(SystemExit):
        parse_pairs("UA")


def test_refusal_study_summarises_each_variant(tmp_path):
    from flightrescue.evaluation.refusal import VARIANTS, refusal_study, save_refusal, summarise_refusal, table

    rows = refusal_study([0], cases=[("small", 30, True, {})], variants=VARIANTS[:3:2])
    summary = summarise_refusal(rows)
    assert [s["variant"] for s in summary] == ["all_accept", "UA_refuses"]
    assert all(s["hard_constraint_violations"] == 0 for s in summary)
    assert save_refusal(rows, tmp_path / "r.json").exists()
    assert "UA_refuses" in table(summary)


# ---------------------------------------------------------------- learning experiment


def test_bandit_finds_the_best_policy():
    import random

    from flightrescue.evaluation.learn_policy import Bandit

    b = Bandit(random.Random(0))
    pay = {"accept": 10.0, "own_first": 5.0, "refuse": -3.0}
    for t in range(60):
        arm = b.choose(t, 60)
        b.update(arm, pay[arm])
    assert set(b.counts) == set(pay)  # every policy was tried
    assert max(b.counts, key=b.counts.get) == "accept"


def test_ledger_is_settled_between_disruptions():
    from flightrescue.evaluation.learn_policy import net_ledger

    assert net_ledger({"UA->AA": 40, "AA->UA": 15, "WN->UA": 3}) == {"UA->AA": 25, "WN->UA": 3}


def test_learning_run_records_choices_and_rewards(tmp_path):
    from flightrescue.evaluation.learn_policy import CARRIERS, learn, save

    r = learn(episodes=3, with_ledger=True, passengers=30)
    assert len(r["history"]) == 3
    assert [h["policies"]["AA"] for h in r["history"]] == ["accept", "own_first", "refuse"]  # each tried once first
    assert set(r["learned"]) == set(CARRIERS)
    assert all(set(h["airlines"]) == set(CARRIERS) for h in r["history"])
    paths = save({"with_ledger": r, "without_ledger": r}, tmp_path)
    assert all(p.exists() for p in paths)


# ---------------------------------------------------------------- second chance after a refusal


def test_airline_changing_its_mind_gives_refused_groups_a_second_chance():
    sim = _sim(seed=42, high_load=True, cancellations=2, airline_policies={"UA": "refuse"})
    before = sim.metrics["passengers_stranded_by_refusal"]
    assert before > 0 and sim.metrics["passengers_second_chance"] == 0
    assert sim.coordinator.second_chance() == []  # nothing changed yet: no retry, no loop
    retried = sim.set_airline_policy("UA", "accept")
    assert retried
    m = sim.metrics
    assert m["passengers_second_chance"] == before
    assert 0 < m["passengers_rescued_second_chance"] <= before
    assert m["passengers_stranded_by_refusal"] == before - m["passengers_rescued_second_chance"]
    assert m["hard_constraint_violations"] == 0
    assert any(e.type == MessageType.RENEGOTIATION for e in sim.bus.events_since(0))
    assert sim.coordinator.second_chance() == []  # each change is used once


def test_a_stricter_policy_gives_no_second_chance():
    sim = _sim(seed=42, high_load=True, cancellations=2, airline_policies={"UA": "own_first"})
    assert sim.set_airline_policy("UA", "refuse") == []
    with pytest.raises(ValueError):
        sim.set_airline_policy("UA", "sometimes")


def test_new_debt_after_approvals_reopens_refused_groups():
    sim = _sim(seed=2, hub_cancellations=3, high_load=True, airline_policies={"UA": "refuse"})
    assert sim.metrics["passengers_stranded_by_refusal"] > 0 and sim.metrics["passengers_second_chance"] == 0
    sim.resolve_approvals(True)  # UA's own passengers' partner seats are booked: UA now owes partners
    assert sim.metrics["passengers_second_chance"] > 0
    assert sim.metrics["hard_constraint_violations"] == 0
