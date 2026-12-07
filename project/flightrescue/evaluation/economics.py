"""Airline-side outcome of a recovery plan: what partner airlines earn and what the seats they give up are worth.

A rebooking onto another carrier's flight is a sale for that carrier, at the transfer price, of a seat it could
otherwise have sold to its own customers. The value of that seat is the airline's displacement cost, from its
private cost model (agents/airline.py): base price x displacement_factor x load^2, with load the flight's load
factor as the seat is given (it rises with every seat). A reserve seat, one beyond what the airline would sell,
is valued as on a full flight. The same rule is applied to every method, so the comparison is fair:

* FlightRescue pays each leg what its airline quoted (vouchers go to passengers, not airlines).
* The central methods pay each airline's base price; nobody asked the airline.

A method that leaves a partner airline below its displacement cost asks it to lose money: that airline would
not take part voluntarily. `airlines_below_cost` counts them.
"""

from __future__ import annotations

from collections import defaultdict

from ..agents.airline import DEFAULT_COMMERCIAL
from ..data.generator import Scenario, original_carrier
from ..models import Assignment


def _param(sc: Scenario, carrier: str, key: str) -> float:
    return float(sc.airline_costs.get(carrier, {}).get(key, DEFAULT_COMMERCIAL[key]))


def carrier_flows(
    sc: Scenario,
    assignments: dict[str, Assignment],
    initial_free: dict[str, int],
    voucher_per_seat: dict[str, float] | None = None,
) -> dict[str, dict[str, float]]:
    """Per carrier: partner revenue, displacement cost of the seats it gave, what its own passengers' partner
    seats cost it ("paid"), and seats given to / taken from partners. Keys: revenue, displacement, paid, given,
    taken (each carrier -> amount)."""
    voucher_per_seat = voucher_per_seat or {}
    revenue: dict[str, float] = defaultdict(float)
    displacement: dict[str, float] = defaultdict(float)
    paid: dict[str, float] = defaultdict(float)  # transfer prices a carrier pays partners for its own passengers
    given: dict[str, int] = defaultdict(int)  # seats a carrier gave to other carriers' passengers
    taken: dict[str, int] = defaultdict(int)  # seats a carrier's passengers took on partners
    used: dict[str, int] = defaultdict(int)
    for pnr in sorted(assignments):
        a = assignments[pnr]
        if a.status != "rebooked" or not a.itinerary:
            continue
        own = original_carrier(sc, pnr)
        for it, n in a.pieces(sc.groups[pnr].size):
            legs = [sc.flights[f] for f in it.flight_ids]
            per_seat = max(0.0, it.price - voucher_per_seat.get(pnr, 0.0))
            bases = [_param(sc, f.carrier, "base_transfer_price") for f in legs]
            for f, base in zip(legs, bases):
                if f.carrier == own:
                    continue  # the airline's own passengers on its own flight: no transfer
                leg_price = per_seat * base / sum(bases)
                factor = _param(sc, f.carrier, "displacement_factor")
                reserve = int(_param(sc, f.carrier, "reserve_seats"))
                sellable = max(0, initial_free.get(f.flight_id, 0) - reserve)
                for _ in range(n):
                    used[f.flight_id] += 1
                    if used[f.flight_id] > sellable:
                        load = 1.0  # a reserve seat: worth as much as on a full flight
                    else:
                        load = min(1.0, (f.capacity - initial_free.get(f.flight_id, 0) + used[f.flight_id]) / max(1, f.capacity))
                    revenue[f.carrier] += leg_price
                    displacement[f.carrier] += base * factor * load**2
                    paid[own] += leg_price
                given[f.carrier] += n
                taken[own] += n
    return {"revenue": revenue, "displacement": displacement, "paid": paid, "given": given, "taken": taken}


def airline_economics(
    sc: Scenario,
    assignments: dict[str, Assignment],
    initial_free: dict[str, int],
    voucher_per_seat: dict[str, float] | None = None,
) -> dict:
    """Partner revenue, displacement cost and surplus over a plan, plus the interline seat ledger.

    `initial_free`: free seats per flight before recovery (as generated). `voucher_per_seat`: compensation per
    seat included in a group's itinerary price, which is passed to passengers, not airlines."""
    flows = carrier_flows(sc, assignments, initial_free, voucher_per_seat)
    revenue, displacement, given, taken = flows["revenue"], flows["displacement"], flows["given"], flows["taken"]
    carriers = sorted(set(revenue) | set(displacement))
    surplus = {c: round(revenue[c] - displacement[c], 2) for c in carriers}
    return {
        "partner_revenue": round(sum(revenue.values()), 2),
        "partner_displacement_cost": round(sum(displacement.values()), 2),
        "partner_surplus": round(sum(surplus.values()), 2),
        "airlines_below_cost": sum(1 for v in surplus.values() if v < 0),
        "interline_seats": int(sum(given.values())),
        # seats given minus seats taken per carrier: the balance a seat-credit scheme would settle later
        "interline_balance": {c: given[c] - taken[c] for c in sorted(set(given) | set(taken))},
    }
