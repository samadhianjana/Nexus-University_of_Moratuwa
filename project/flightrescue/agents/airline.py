"""Airline Inventory Agent: one per carrier.

Owns its seat inventory, cost model and commercial rules, and reveals only partial
seat offers (flight, quantity, transfer price, hold time, version).

Each CALL_FOR_CAPACITY is answered by a small local OR-Tools CP-SAT model:

* x[f]       seats revealed on flight f, 0 <= x[f] <= min(requested, free - reserve, reveal cap)
* y[f, l]    1 if flight f is quoted at price level l (at most one level per flight)
* budget     the seats handed to the exchange in one call are limited to a share of the
             free seats across the requested flights, so the full inventory is never shown

Objective: maximise expected margin, sum of x[f] * (price[l] * accept[f, l] - displacement[f]).
`accept` falls with price when a flight is empty (passengers have other choices) and stays
near 1 when it is nearly full (scarce seats), so full flights are quoted higher.
`displacement` is the value of keeping a seat for the airline's own future sales, which grows
with the load factor, so the budget goes first to flights with spare capacity.

From round 2 the exchange can send a private DEMAND_REPORT on this airline's own flights (seats offered, taken,
and still wanted by unserved groups). The airline then negotiates flight by flight:
* "hot": more seats are wanted than last round's offer has left. It reveals more of its free seats at the higher
  price levels and may sell reserve seats at the premium.
* "covered": seats are wanted, but last round's leftover offer is enough. It keeps that offer (no smaller, no
  wider): scarce pricing and reserve seats as on a hot flight, but never more seats than it offered last time.
* "cold": nobody took last round's offer and nobody is waiting. It reveals no more than last time, at its lowest
  price.
Every offer passes a guard before it leaves: never more seats than are free, never a price outside the band.

Partner policy (private, `partner_policy` in the airline's costs): whether the airline lets other carriers'
passengers use the seats it offers.
* "accept" (default): every offered seat may go to any group (`Offer.partner_seats` is None).
* "own_first": seats wanted by its own passengers come first and a share of its free seats is protected for them;
  partners get what is left, and only when the flight is quoted at `partner_min_price_level` x base or more. When
  demand is unmet (a "hot" flight) the airline quotes at least that level, so the premium unlocks partner seats.
* "refuse": no seats for other carriers' passengers.
Reciprocity overrides the policy: an airline whose passengers took seats on a partner (the exchange's interline
ledger, `ledger`: partner -> seats owed) opens that many seats to partners across the offers of one call (or all
it offers, if fewer), at its normal prices.
When it keeps requested seats from partners it tells the exchange with PARTNER_REFUSAL (flight, seats withheld,
reason), never its free-seat count.
"""

from __future__ import annotations

import itertools
import math

from ortools.sat.python import cp_model

from ..bus import EventBus
from ..holds import HoldStore
from ..messages import MessageType
from ..models import Flight, Offer
from .base import Agent

_offer_ids = itertools.count(1)

# Price levels as multiples of the carrier's base transfer price. Capped at 1.3x: higher
# quotes push family bookings over the controller's approval threshold and, under high load,
# leave more passengers waiting for approval (tested on seeds 0-9, 250 passengers).
PRICE_LEVELS = (1.0, 1.1, 1.2, 1.3)
SCALE = 100  # CP-SAT works on integers: money is scaled to cents
# Under scarcity (the exchange reports that demand exceeded last round's offers), an airline may sell seats from
# its private reserve, but only at this premium over its base price, and it reveals more of its free seats the
# higher the price it quotes: negotiation then unlocks capacity a central planner without it never sees.
RESERVE_PREMIUM = 1.6
SCARCE_REVEAL_SHARE = {1.0: 0.85, 1.1: 0.9, 1.2: 0.95, 1.3: 1.0}

# Commercial defaults; a carrier's private `costs` entry may override any of them.
DEFAULT_COMMERCIAL = {
    "reserve_seats": 0,  # seats never released to the exchange
    "base_transfer_price": 250.0,
    "price_elasticity": 4.0,  # how fast acceptance falls with price on an empty flight
    "displacement_factor": 0.6,  # displacement cost per seat = base * factor * load_factor^2
    "max_reveal_share": 0.9,  # most of a flight's free seats revealed in one offer
    "call_budget_share": 0.85,  # most of the requested flights' free seats revealed in one call
    "partner_policy": "accept",  # "accept" | "own_first" | "refuse": seats for other carriers' passengers
    "own_first_protect_share": 0.3,  # own_first: share of free seats kept for the airline's own passengers
    "partner_min_price_level": 1.2,  # own_first: partners get seats only at this multiple of base or more
}
PARTNER_POLICIES = ("accept", "own_first", "refuse")


class AirlineInventoryAgent(Agent):
    def __init__(
        self,
        carrier: str,
        bus: EventBus,
        flights: dict[str, Flight],
        holds: HoldStore,
        costs: dict,
        hold_ttl: float,
        negotiate: bool = True,
    ) -> None:
        super().__init__(f"airline:{carrier}", bus)
        self.carrier = carrier
        self._flights = {fid: f for fid, f in flights.items() if f.carrier == carrier}  # private
        self._holds = holds
        self._costs = costs  # private economics, never published
        self._hold_ttl = hold_ttl
        self._version = 0
        # Ablation switch: False posts every free seat at the base price (no local optimisation).
        self.negotiate = negotiate
        self.last_solver_status: str | None = None
        self.reserve_seats_released = 0  # reserve seats offered at the premium under scarcity
        self.offers_guarded = 0  # offers the outgoing guard corrected or withheld
        self.partner_seats_withheld = 0  # requested seats kept from other carriers' passengers (partner policy)
        self.last_feedback: dict[str, dict] | None = None  # the last demand report received (private)

    def owns(self, flight_id: str) -> bool:
        return flight_id in self._flights

    def add_flight(self, f: Flight) -> None:
        """A flight this airline adds during the recovery (e.g. a recovery flight once the weather clears)."""
        if f.carrier == self.carrier:
            self._flights[f.flight_id] = f

    def _param(self, key: str) -> float:
        return self._costs.get(key, DEFAULT_COMMERCIAL[key])

    # ------------------------------------------------------------------ decision

    def respond_to_call(
        self,
        demand: dict[str, int],
        scarce: bool = False,
        feedback: dict[str, dict] | None = None,
        allow_reserve: bool = True,
        own_demand: dict[str, int] | None = None,
        ledger: dict[str, int] | None = None,
    ) -> list[Offer]:
        """Answer a CALL_FOR_CAPACITY with partial offers for this carrier's flights.

        `demand` maps flight_id -> seats requested. `scarce`: the exchange reports that last round's offers did
        not cover demand; the airline may then also sell reserve seats at RESERVE_PREMIUM and reveals more of its
        free seats at higher price levels, on every flight. `feedback`: the exchange's demand report on this
        airline's own flights (flight_id -> offered, taken, unmet); the airline then does this only on the
        flights where demand was unmet, and holds back on flights nobody took (see the module docstring).
        `allow_reserve`: whether reserve seats may be sold at all. `own_demand`: how many of the requested seats are
        for this airline's own passengers (flight_id -> seats); the rest are for partners. `ledger`: seats this
        airline's passengers took on each partner and not yet repaid (partner -> seats). Both are only used by the
        partner policy. Returns the offers it published.
        """
        if self.failed:
            return []
        self._version += 1
        if not self.negotiate:  # without negotiation there is no price to unlock reserves with
            scarce, feedback = False, None
        self.last_feedback = feedback
        report = feedback or {}
        def left(r):
            return max(0, r.get("offered", 0) - r.get("taken", 0))

        hot = {fid for fid, r in report.items() if r.get("unmet", 0) > left(r)}
        covered = {fid: r["offered"] for fid, r in report.items() if 0 < r.get("unmet", 0) <= left(r)}
        cold = {
            fid: r["offered"]
            for fid, r in report.items()
            if r.get("offered", 0) > 0 and r.get("taken", 0) == 0 and r.get("unmet", 0) == 0
        }
        state = self._open_requests(demand, scarce and allow_reserve, (hot | set(covered)) if allow_reserve else set())
        if not state:
            return []
        for fid, s in state.items():
            s["hot"] = scarce or fid in hot or fid in covered
            if fid in cold:
                s["cold_cap"] = cold[fid]
            if fid in covered:
                s["keep_cap"] = covered[fid]
        policy = self.partner_policy
        own = own_demand or {}
        owed = max((n for n in (ledger or {}).values() if n > 0), default=0)
        if policy == "own_first" and self.negotiate and not owed:
            floor = self._param("partner_min_price_level")
            for fid, s in state.items():  # partners are waiting on a hot flight: quote the partner premium
                if s["hot"] and demand.get(fid, 0) > own.get(fid, 0):
                    s["min_level"] = floor
        if self.negotiate:
            plan = self._optimise(state)
        else:
            base = self._param("base_transfer_price")
            plan = {fid: (min(s["free"], s["wanted"]), base) for fid, s in state.items()}
        plan = self._guard(plan, state)

        offers: list[Offer] = []
        owed_left = owed  # reciprocity: the seats owed are opened to partners across this call's offers
        for flight_id in sorted(plan):
            seats, price = plan[flight_id]
            if seats <= 0:
                continue
            partner, reason = self._partner_cap(flight_id, seats, price, policy, own.get(flight_id, 0), owed_left)
            if partner is not None:
                owed_left = max(0, owed_left - partner)
                wanted_by_partners = max(0, demand.get(flight_id, 0) - own.get(flight_id, 0))
                withheld = min(seats, wanted_by_partners) - partner
                if own_demand is not None:  # no need to reveal seats nobody may use
                    seats = min(seats, own.get(flight_id, 0) + partner)
                if withheld > 0:
                    self.partner_seats_withheld += withheld
                    self.send(
                        MessageType.PARTNER_REFUSAL,
                        {"carrier": self.carrier, "flight_id": flight_id, "withheld": withheld, "reason": reason},
                        recipient="coordinator",
                    )
                if seats <= 0:
                    continue
            offer = Offer(
                offer_id=f"OF{next(_offer_ids):06d}",
                carrier=self.carrier,
                flight_id=flight_id,
                seats=seats,
                transfer_price=round(price, 2),
                hold_seconds=self._hold_ttl,
                version=self._version,
                partner_seats=partner,
            )
            offers.append(offer)
            self.send(MessageType.AIRLINE_OFFER, offer.to_dict(), recipient="coordinator")
        return offers

    @property
    def partner_policy(self) -> str:
        policy = str(self._costs.get("partner_policy", DEFAULT_COMMERCIAL["partner_policy"]))
        return policy if policy in PARTNER_POLICIES else "accept"

    def _partner_cap(self, flight_id: str, seats: int, price: float, policy: str, own: int, owed: int) -> tuple[int | None, str]:
        """Seats of an offer that other carriers' passengers may use (None: all of them), and why fewer."""
        if policy == "accept":
            return None, ""
        if policy == "refuse":
            cap, reason = 0, "policy"
        else:  # own_first
            protect = math.ceil(self._param("own_first_protect_share") * self._holds.free_seats(flight_id))
            cap, reason = max(0, seats - own - protect), "own_first"
            if price < self._param("partner_min_price_level") * self._param("base_transfer_price") - 0.01:
                cap, reason = 0, "below_premium"
        if owed > 0:  # reciprocity: never refuse a partner this airline owes seats to
            cap = max(cap, min(seats, owed))
        return min(cap, seats), reason

    def _open_requests(self, demand: dict[str, int], scarce: bool = False, hot: set[str] = frozenset()) -> dict[str, dict]:
        """Private view of each requested flight that still has seats to give. Under scarcity (all flights, or
        the `hot` ones a demand report named) the reserve seats still free are listed separately (`reserve`), to
        be sold only at the premium."""
        reserve = int(self._param("reserve_seats"))
        state: dict[str, dict] = {}
        for flight_id, wanted in demand.items():
            f = self._flights.get(flight_id)
            if f is None or f.cancelled or wanted <= 0:
                continue
            total_free = self._holds.free_seats(flight_id)
            free = total_free - reserve
            spare_reserve = max(0, min(reserve, total_free)) if (scarce or flight_id in hot) else 0
            if free <= 0 and spare_reserve <= 0:
                continue
            load = 1.0 - max(0, free) / max(1, f.capacity)
            state[flight_id] = {
                "free": max(0, free),
                "reserve": spare_reserve,
                "wanted": wanted,
                "load": min(1.0, max(0.0, load)),
            }
        return state

    def _acceptance(self, level: float, load: float) -> float:
        return max(0.0, 1.0 - (level - 1.0) * self._param("price_elasticity") * (1.0 - load))

    def _optimise(self, state: dict[str, dict]) -> dict[str, tuple[int, float]]:
        """Solve the local CP-SAT model. Returns flight_id -> (seats, transfer price).

        On a scarce ("hot") flight each price level reveals its own share of the free seats (more for a higher
        price), the call budget does not apply to it, and reserve seats r[f] may be added at RESERVE_PREMIUM x
        base; the offer then carries the average price per seat. On a "cold" flight (`cold_cap`: nobody took last
        round's offer) the airline reveals no more than last time, at its lowest price level."""
        base = self._param("base_transfer_price")
        share = self._param("max_reveal_share")
        m = cp_model.CpModel()
        x: dict[str, cp_model.IntVar] = {}
        r: dict[str, cp_model.IntVar] = {}
        terms = []
        levels: dict[str, list[tuple[cp_model.IntVar, float]]] = {}
        for fid, s in state.items():
            cap = min(s["wanted"], max(1, math.floor(s["free"] * share))) if s["free"] > 0 else 0
            displacement = base * self._param("displacement_factor") * s["load"] ** 2
            parts = []
            levels[fid] = []
            if "cold_cap" in s:
                cap = min(cap, s["cold_cap"])
            for i, level in enumerate(PRICE_LEVELS):
                y = m.NewBoolVar(f"y_{fid}_{i}")
                if level < s.get("min_level", 0) - 1e-9:
                    m.Add(y == 0)  # own_first: partners are waiting, quote at least the partner premium
                if "cold_cap" in s and i > 0:
                    m.Add(y == 0)  # nobody took it at the last price: concede to the lowest level
                level_cap = cap
                if s["hot"] and s["free"] > 0:
                    level_cap = min(s["wanted"], max(1, math.floor(s["free"] * SCARCE_REVEAL_SHARE.get(level, share))))
                xl = m.NewIntVar(0, level_cap, f"x_{fid}_{i}")
                m.Add(xl <= level_cap * y)
                margin = base * level * self._acceptance(level, s["load"]) - displacement
                terms.append(round(margin * SCALE) * xl)
                parts.append(xl)
                levels[fid].append((y, base * level))
            m.AddAtMostOne(y for y, _ in levels[fid])
            x[fid] = m.NewIntVar(0, s["wanted"], f"x_{fid}")
            m.Add(x[fid] == sum(parts))
            if s.get("reserve", 0) > 0:
                r[fid] = m.NewIntVar(0, min(s["reserve"], s["wanted"]), f"r_{fid}")
                m.Add(x[fid] + r[fid] <= s["wanted"])
                # a reserve seat displaces a sale on a full flight: its value is the full-load displacement
                reserve_margin = base * RESERVE_PREMIUM - base * self._param("displacement_factor")
                terms.append(round(reserve_margin * SCALE) * r[fid])
            if "keep_cap" in s:  # a covered flight: never wider than last round's offer
                m.Add(x[fid] + (r[fid] if fid in r else 0) <= s["keep_cap"])
        calm = [fid for fid, s in state.items() if not s["hot"]]
        if calm:  # the call budget keeps the full inventory hidden; scarce flights are exempt
            budget = max(1, math.floor(sum(state[f]["free"] for f in calm) * self._param("call_budget_share")))
            m.Add(sum(x[f] for f in calm) <= budget)
        m.Maximize(sum(terms))

        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1  # deterministic
        solver.parameters.max_time_in_seconds = 2.0
        status = solver.Solve(m)
        self.last_solver_status = solver.StatusName(status)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return self._fallback(state)

        plan: dict[str, tuple[int, float]] = {}
        for fid in state:
            seats = solver.Value(x[fid])
            price = next((p for y, p in levels[fid] if solver.Value(y)), base)
            extra = solver.Value(r[fid]) if fid in r else 0
            if extra:
                self.reserve_seats_released += extra
                price = (seats * price + extra * base * RESERVE_PREMIUM) / (seats + extra)
            plan[fid] = (seats + extra, price)
        return plan

    def _guard(self, plan: dict[str, tuple[int, float]], state: dict[str, dict]) -> dict[str, tuple[int, float]]:
        """Last check before offers leave the airline, whatever produced them (solver, fallback, or a future
        policy or learning component): never more seats than are free now or than were asked for, never a price
        outside the airline's own band. Corrects the seat count, withholds an offer with a bad price."""
        base = self._param("base_transfer_price")
        low, high = base * min(PRICE_LEVELS) - 0.01, base * RESERVE_PREMIUM + 0.01
        safe: dict[str, tuple[int, float]] = {}
        for fid, (seats, price) in plan.items():
            limit = min(self._holds.free_seats(fid), state[fid]["wanted"]) if fid in state else 0
            if not (low <= price <= high) or not math.isfinite(price):
                self.offers_guarded += 1
                continue
            if seats > limit:
                self.offers_guarded += 1
                seats = limit
            safe[fid] = (max(0, seats), price)
        return safe

    def _fallback(self, state: dict[str, dict]) -> dict[str, tuple[int, float]]:
        """Greedy rule used only if the solver gives no answer."""
        base = self._param("base_transfer_price")
        share = self._param("max_reveal_share")
        return {
            fid: (min(s["wanted"], max(1, math.floor(s["free"] * share))), base * (1.0 + s["load"] * 0.5))
            for fid, s in state.items()
        }
