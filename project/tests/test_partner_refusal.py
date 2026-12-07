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
    assert offers
    for o in offers:
        assert o.partner_seats == min(o.seats, 7)
    # owing less than the request still withholds the rest, and says so
    assert any(m.payload["flight_id"] == "UA1" for m in _refusals(bus))


def test_reciprocity_skips_the_premium():
    ua, _, _ = _ua("own_first")
    (o,) = ua.respond_to_call({"UA1": 10}, scarce=True, own_demand={"UA1": 0}, ledger={"AA": 5})
    assert o.partner_seats >= min(o.seats, 5)
