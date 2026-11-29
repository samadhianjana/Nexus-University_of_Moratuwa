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
}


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

    def owns(self, flight_id: str) -> bool:
        return flight_id in self._flights

    def _param(self, key: str) -> float:
        return self._costs.get(key, DEFAULT_COMMERCIAL[key])

    # ------------------------------------------------------------------ decision

    def respond_to_call(self, demand: dict[str, int], scarce: bool = False) -> list[Offer]:
        """Answer a CALL_FOR_CAPACITY with partial offers for this carrier's flights.

        `demand` maps flight_id -> seats requested. `scarce`: the exchange reports that last round's offers did
        not cover demand; the airline may then also sell reserve seats at RESERVE_PREMIUM and reveals more of its
        free seats at higher price levels. Returns the offers it published.
        """
        if self.failed:
            return []
        self._version += 1
        scarce = scarce and self.negotiate  # without negotiation there is no price to unlock reserves with
        state = self._open_requests(demand, scarce)
        if not state:
            return []
        if self.negotiate:
            plan = self._optimise(state, scarce)
        else:
            base = self._param("base_transfer_price")
            plan = {fid: (min(s["free"], s["wanted"]), base) for fid, s in state.items()}

        offers: list[Offer] = []
        for flight_id in sorted(plan):
            seats, price = plan[flight_id]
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
            )
            offers.append(offer)
            self.send(MessageType.AIRLINE_OFFER, offer.to_dict(), recipient="coordinator")
        return offers

    def _open_requests(self, demand: dict[str, int], scarce: bool = False) -> dict[str, dict]:
        """Private view of each requested flight that still has seats to give. Under scarcity the reserve
        seats still free are listed separately (`reserve`), to be sold only at the premium."""
        reserve = int(self._param("reserve_seats"))
        state: dict[str, dict] = {}
        for flight_id, wanted in demand.items():
            f = self._flights.get(flight_id)
            if f is None or f.cancelled or wanted <= 0:
                continue
            total_free = self._holds.free_seats(flight_id)
            free = total_free - reserve
            spare_reserve = max(0, min(reserve, total_free)) if scarce else 0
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

    def _optimise(self, state: dict[str, dict], scarce: bool = False) -> dict[str, tuple[int, float]]:
        """Solve the local CP-SAT model. Returns flight_id -> (seats, transfer price).

        Under scarcity each price level reveals its own share of the free seats (more for a higher price), the
        call budget no longer applies, and reserve seats r[f] may be added at RESERVE_PREMIUM x base. The offer
        then carries the average price per seat."""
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
            for i, level in enumerate(PRICE_LEVELS):
                y = m.NewBoolVar(f"y_{fid}_{i}")
                level_cap = cap
                if scarce and s["free"] > 0:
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
        if not scarce:
            budget = max(1, math.floor(sum(s["free"] for s in state.values()) * self._param("call_budget_share")))
            m.Add(sum(x.values()) <= budget)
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

    def _fallback(self, state: dict[str, dict]) -> dict[str, tuple[int, float]]:
        """Greedy rule used only if the solver gives no answer."""
        base = self._param("base_transfer_price")
        share = self._param("max_reveal_share")
        return {
            fid: (min(s["wanted"], max(1, math.floor(s["free"] * share))), base * (1.0 + s["load"] * 0.5))
            for fid, s in state.items()
        }
