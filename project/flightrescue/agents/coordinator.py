"""Recovery Exchange Coordinator.

Manages the protocol only: announces demand, runs bidding rounds, ranks provisional plans,
issues holds, detects conflicts and escalates. It does not own private inventory or
passenger data and does not compute the operational answer by itself.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from typing import Any, Callable

from ortools.sat.python import cp_model

from ..bus import EventBus
from ..config import ObjectiveWeights, ProtocolConfig
from ..graph import build_flight_graph, candidate_itineraries
from ..routing import TIGHT_MARGIN_MINUTES, max_legs, route_label
from ..holds import HoldStore
from ..human import ApprovalQueue
from ..messages import MessageType
from ..models import Assignment, Flight, Itinerary, Offer
from ..objective import itinerary_cost
from ..verifier import ConstraintVerifier
from .airline import AirlineInventoryAgent
from .airport import AirportConnectionAgent
from .base import Agent
from .passenger import PassengerCoalitionAgent

APPROVAL_HOLD_TTL = 3600.0


class RecoveryExchangeCoordinator(Agent):
    OPTIONS_PER_ROUND = 6  # passenger's acceptable itineraries tried per round

    def __init__(
        self,
        bus: EventBus,
        flights: dict[str, Flight],
        airlines: dict[str, AirlineInventoryAgent],
        passengers: dict[str, PassengerCoalitionAgent],
        airport: AirportConnectionAgent,
        verifier: ConstraintVerifier,
        holds: HoldStore,
        approvals: ApprovalQueue,
        weights: ObjectiveWeights,
        protocol: ProtocolConfig,
        original_carrier: str,
    ) -> None:
        super().__init__("coordinator", bus)
        self.flights = flights  # public schedule only (times, routes, cancellations)
        self.airlines = airlines
        self.passengers = passengers
        self.airport = airport
        self.verifier = verifier
        self.holds = holds
        self.approvals = approvals
        self.weights = weights
        self.protocol = protocol
        self.original_carrier = original_carrier
        self.assignments: dict[str, Assignment] = {}
        self._hold_by_pnr: dict[str, str] = {}
        self._quotes: dict[str, Offer] = {}  # latest offer seen per flight (prices for controller changes)
        # Seats still available under this round's offers. An airline decides how many seats to reveal,
        # so the exchange never places more than that on a flight in one round.
        self._offer_left: dict[str, int] = {}
        # Of those, seats an airline lets other carriers' passengers use (its partner policy); a flight missing
        # here has no partner limit.
        self._partner_left: dict[str, int] = {}
        self._refused: set[str] = set()  # flights whose airline sent PARTNER_REFUSAL this round
        self.partner_blocked: dict[str, set[str]] = defaultdict(set)  # pnr -> carriers that kept seats from it
        # Interline seat ledger from earlier disruptions: "UA->AA" = seats UA's passengers took on AA (UA owes AA).
        # This run's booked partner seats are added on top (`ledger()`); an airline that owes seats may not refuse.
        self.prior_ledger: dict[str, int] = {}
        self.offers_breaking_reciprocity = 0
        # Second chance: what the refusing airlines looked like when each group was stranded by a refusal
        # (carrier, policy, seats owed), and the groups renegotiated since.
        self._refusal_state: dict[str, tuple] = {}
        self.second_chance_pnrs: set[str] = set()
        self.passengers_replanned = 0  # passengers whose plan was lost (cancellation, seat loss) and was made again
        self.seats_revealed: dict[str, int] = {}  # most seats any airline offered on each flight (what was disclosed)
        self._partial: dict[str, list[Itinerary]] = {}  # this round's itineraries too small for the whole group
        self.voucher_asks: dict[str, dict[tuple[str, ...], float]] = {}  # pnr -> itinerary -> compensation asked
        self._not_before = 0  # earliest departure allowed in the current recovery
        self._suspected: set[str] = set()  # airline agents that stopped answering; probed once per round
        # Demand feedback (ProtocolConfig.demand_feedback): what each group bid on and named as acceptable but
        # unoffered last round, and how each offered flight did. Used only to build each airline's own report.
        self._last_bids: dict[str, list[Itinerary]] = {}
        self._wishes: dict[str, list[Itinerary]] = {}
        self._last_offers: dict[str, tuple[int, int]] = {}  # flight -> (seats offered, seats taken) last round
        self.demand_reports = 0  # demand reports sent
        self.offers_rejected = 0  # offers refused for breaking the offer contract
        self._offer_versions: dict[str, int] = {}  # newest offer version seen per airline
        # Self-service: a passenger's booking kept (assignment, committed hold) while the new plan they chose waits
        # for the controller. It is given back to the airline only once the new plan is committed.
        self._kept: dict[str, tuple[Assignment, str]] = {}
        # Hooks the simulator uses to inject events during negotiation.
        self.on_round_start: Callable[[int], None] | None = None
        self.on_round_end: Callable[[int], list[str]] | None = None  # returns PNRs whose plan was lost

    # ------------------------------------------------------------------ protocol

    def recover(self, pnrs: list[str], not_before: int, waitlist: bool = False) -> None:
        """Run negotiation rounds for these groups. Groups still unplaced at the end are stranded or, with
        `waitlist` (capacity collapsed, more is expected later), waitlisted; an unreachable passenger agent is
        always stranded, since nobody can be told."""
        unresolved = list(pnrs)
        self._not_before = not_before
        for round_no in range(1, self.protocol.max_rounds + 1):
            if self.on_round_start:
                self.on_round_start(round_no)
            progressed = self._run_round(round_no, unresolved, not_before) if unresolved else False
            lost = self.on_round_end(round_no) if self.on_round_end else []
            if lost:  # plans destroyed mid-negotiation (e.g. seat loss): replan them in the next round
                self.invalidate(lost)
                unresolved += [p for p in lost if p not in unresolved]
            unresolved = [p for p in unresolved if p not in self.assignments]
            if not unresolved or (not progressed and not lost):
                break
        for pnr in unresolved:
            unreachable = f"passenger:{pnr}" in self._suspected
            if waitlist and not unreachable:
                self._waitlist(pnr)
                continue
            note = "passenger agent unreachable" if unreachable else "no feasible offer within round limit"
            if not unreachable and self.partner_blocked.get(pnr):
                note = "partner refused: " + ", ".join(sorted(self.partner_blocked[pnr]))
                self._refusal_state[pnr] = self._refusers_now(pnr)
            self.assignments[pnr] = Assignment(pnr, "stranded", note=note)

    WAITLIST_NOTE = "no seats yet: waiting for capacity after the weather"

    def _waitlist(self, pnr: str) -> None:
        """No seat fits yet: the group keeps its place in the queue and is told so (a refund is still offered)."""
        self.assignments[pnr] = Assignment(pnr, "waitlisted", note=self.WAITLIST_NOTE)
        size = self.passengers[pnr].group.size
        self.send(MessageType.WAITLISTED, {"pnr": pnr, "size": size, "reason": self.WAITLIST_NOTE, "refund_offered": True})

    def _run_round(self, round_no: int, pnrs: list[str], not_before: int) -> bool:
        graph = build_flight_graph(self.flights.values())
        candidates: dict[str, list[list[Flight]]] = {}
        demand: dict[str, int] = defaultdict(int)
        own_demand: dict[str, int] = defaultdict(int)  # of which wanted by the flight's own carrier's passengers
        for pnr in pnrs:
            g = self.passengers[pnr].group
            legs_list = [
                legs
                for legs in candidate_itineraries(
                    graph, g.origin, g.dest, not_before, self._connection_ok, max_legs(self.protocol.max_connections)
                )
                if all(self._interline_ok(f.carrier, self._carrier_of(pnr)) for f in legs)
            ]
            candidates[pnr] = legs_list
            home = self._carrier_of(pnr)
            for legs in legs_list:
                for f in legs:
                    demand[f.flight_id] += g.size
                    if f.carrier == home:
                        own_demand[f.flight_id] += g.size

        self.send(MessageType.CALL_FOR_CAPACITY, {"round": round_no, "groups": len(pnrs), "flights": len(demand)})

        reports = self._demand_reports(pnrs, round_no) if self.protocol.demand_feedback and round_no > 1 else {}
        offers: dict[str, Offer] = {}
        self._refused = set()
        for airline in self.airlines.values():
            owned = {fid: n for fid, n in demand.items() if airline.owns(fid)}
            if not owned:
                continue
            own = {fid: own_demand.get(fid, 0) for fid in owned}
            for o in self._request_offers(airline, owned, round_no, reports.get(airline.carrier), own):
                offers[o.flight_id] = o
        self._quotes.update(offers)
        self._offer_left = {fid: o.seats for fid, o in offers.items()}
        self._partner_left = {fid: o.partner_seats for fid, o in offers.items() if o.partner_seats is not None}

        # Passenger agents bid on itineraries whose every leg is offered
        bids: dict[str, list[Itinerary]] = {}
        offered: dict[str, list[Itinerary]] = {}
        for pnr in pnrs:
            agent = self.passengers[pnr]
            home = self._carrier_of(pnr)
            its = []
            for legs in candidates[pnr]:
                if not all(f.flight_id in offers and offers[f.flight_id].seats >= agent.group.size for f in legs):
                    # not offered at all because the airline refused partners on that flight
                    self.partner_blocked[pnr] |= {
                        f.carrier for f in legs if f.carrier != home and f.flight_id in self._refused and f.flight_id not in offers
                    }
                    continue
                kept = {f.carrier for f in legs if self._room(f.flight_id, home) < agent.group.size}
                if kept:  # offered, but the airline keeps those seats for its own passengers
                    self.partner_blocked[pnr] |= kept
                    continue
                its.append(
                    Itinerary(
                        pnr=pnr,
                        flight_ids=[f.flight_id for f in legs],
                        arrival=legs[-1].arr,
                        carriers=[f.carrier for f in legs],
                        price=sum(offers[f.flight_id].transfer_price for f in legs),
                        tight_connections=self._tight(legs),
                    )
                )
            # itineraries with some, but not enough, seats offered: only a split could use them
            self._partial[pnr] = [
                Itinerary(
                    pnr=pnr,
                    flight_ids=[f.flight_id for f in legs],
                    arrival=legs[-1].arr,
                    carriers=[f.carrier for f in legs],
                    price=sum(offers[f.flight_id].transfer_price for f in legs),
                    tight_connections=self._tight(legs),
                )
                for legs in candidates[pnr]
                if all(f.flight_id in offers and self._room(f.flight_id, home) >= 1 for f in legs)
                and not all(self._room(f.flight_id, home) >= agent.group.size for f in legs)
            ]
            unoffered = self._unoffered(pnr, candidates[pnr], offers, its) if self.protocol.demand_feedback else None
            answered, ranked = self._call_agent(agent, lambda: agent.bid(its, unoffered), round_no)
            if not answered:
                continue  # unreachable passenger agent: no bid, no assignment this round
            self._last_bids[pnr] = ranked  # every acceptable offered itinerary, not just the top few
            self._wishes[pnr] = list(agent.last_also_wanted)
            bids[pnr] = ranked
            offered[pnr] = its
            if agent.active and agent.group.prefers_refund:  # passenger agents off: no preferences, no refunds
                self.assignments[pnr] = Assignment(pnr, "refund", note="passenger chose refund")

        if self.protocol.vouchers:
            self._voucher_bids(bids, offered)
        open_pnrs = [p for p in pnrs if p not in self.assignments]
        preferred = self._optimal_choices(open_pnrs, bids) if self.protocol.matching == "optimal" else {}
        progressed = False
        for pnr in self._priority_order(open_pnrs):
            if self._match(pnr, bids.get(pnr, []), not_before, preferred.get(pnr)):
                progressed = True
        self._last_offers = {fid: (o.seats, o.seats - self._offer_left.get(fid, 0)) for fid, o in offers.items()}
        return progressed or any(p in self.assignments for p in pnrs)

    # ------------------------------------------------------------------ demand feedback

    def _unoffered(self, pnr: str, candidates: list[list[Flight]], offers: dict[str, Offer], offered: list[Itinerary]) -> list[Itinerary]:
        """The group's possible itineraries that no airline offered enough seats on this round. The passenger
        agent says which of these it would accept; prices are unknown, and acceptance does not depend on them."""
        size = self.passengers[pnr].group.size
        taken = {tuple(it.flight_ids) for it in offered}
        silent = {c for c, a in self.airlines.items() if a.agent_id in self._suspected}  # not answering: no use asking
        return [
            Itinerary(
                pnr=pnr,
                flight_ids=[f.flight_id for f in legs],
                arrival=legs[-1].arr,
                carriers=[f.carrier for f in legs],
                tight_connections=self._tight(legs),
            )
            for legs in candidates
            if tuple(f.flight_id for f in legs) not in taken
            and not any(f.carrier in silent for f in legs)
            and not all(f.flight_id in offers and offers[f.flight_id].seats >= size for f in legs)
        ]

    def _demand_reports(self, pnrs: list[str], round_no: int) -> dict[str, dict[str, dict]]:
        """One private report per airline, on its own flights only, built from public facts and what the groups
        still unserved said: their bids and the unoffered itineraries they would accept. `unmet` counts the
        seats those groups would take on a flight (a group counts once per flight). Sends DEMAND_REPORT."""
        unmet: dict[str, int] = defaultdict(int)
        for pnr in pnrs:
            if pnr in self.assignments:
                continue
            wanted = self._last_bids.get(pnr, []) + self._wishes.get(pnr, [])
            for fid in {f for it in wanted for f in it.flight_ids}:
                unmet[fid] += self.passengers[pnr].group.size
        reports: dict[str, dict[str, dict]] = defaultdict(dict)
        for fid in sorted(set(self._last_offers) | set(unmet)):
            f = self.flights.get(fid)
            if f is None or f.cancelled:
                continue
            offered, taken = self._last_offers.get(fid, (0, 0))
            reports[f.carrier][fid] = {"offered": offered, "taken": taken, "unmet": unmet.get(fid, 0)}
        for carrier, report in sorted(reports.items()):
            airline = self.airlines.get(carrier)
            if airline is None:
                continue
            self.demand_reports += 1
            self.send(
                MessageType.DEMAND_REPORT,
                {
                    "round": round_no,
                    "carrier": carrier,
                    "short_flights": sum(1 for r in report.values() if r["unmet"] > 0),
                    "unmet_seats": sum(r["unmet"] for r in report.values()),
                    "unwanted_flights": sum(1 for r in report.values() if r["offered"] and not r["taken"] and not r["unmet"]),
                    "flights": [{"flight_id": fid, **r} for fid, r in report.items()],
                },
                recipient=airline.agent_id,
            )
        return reports

    def _offer_problem(self, airline: AirlineInventoryAgent, o: Offer, owned: dict[str, int]) -> str:
        """Why an offer breaks the offer contract, or "" if it is fine. The exchange cannot see an airline's
        inventory, so it checks what it can: the airline sells its own requested flights, in positive amounts
        it asked for, at a sane price, with a hold time, and never goes back to an older offer version."""
        if o.carrier != airline.carrier or not airline.owns(o.flight_id):
            return "flight not operated by this airline"
        if o.flight_id not in owned:
            return "flight was not requested"
        f = self.flights.get(o.flight_id)
        if f is None or f.cancelled:
            return "flight is cancelled"
        if o.seats <= 0 or o.seats > owned[o.flight_id]:
            return f"seats out of range (asked {owned[o.flight_id]}, offered {o.seats})"
        if o.partner_seats is not None and not (0 <= o.partner_seats <= o.seats):
            return f"partner seats out of range ({o.partner_seats} of {o.seats})"
        if not (o.transfer_price > 0) or o.transfer_price != o.transfer_price:
            return "invalid price"
        if o.hold_seconds <= 0:
            return "no hold time"
        if o.version < self._offer_versions.get(airline.carrier, 0):
            return "stale offer version"
        return ""

    def _call_agent(self, agent: Agent, fn: Callable[[], Any], round_no: int) -> tuple[bool, Any]:
        """Send one request to an agent over the simulated network, with timeouts and retries.

        A request can be lost, or answered later than the timeout. Each failed attempt logs
        TIMEOUT and (if attempts remain) RETRY. After the last attempt the agent is declared
        failed and the round goes on without it. A suspected agent gets one probe per round
        instead of a full retry cycle, and is trusted again as soon as it answers.
        Returns (answered, result); `fn` runs only when the request reaches a working agent.
        """
        agent_id = agent.agent_id
        attempts = 1 if agent_id in self._suspected else self.protocol.max_retries + 1
        timeout = self.protocol.agent_timeout_seconds
        reason = ""
        for attempt in range(1, attempts + 1):
            delivered, latency = self.bus.network.transmit()
            if agent.failed:
                reason = "no response"
            elif not delivered:
                reason = "message lost"
            elif latency > timeout:
                reason = f"reply took {latency:.1f}s, over the {timeout:.1f}s timeout"
            else:
                self.bus.advance(latency)
                if agent_id in self._suspected:
                    self._suspected.discard(agent_id)
                    self.send(MessageType.AGENT_RECOVERED, {"agent": agent_id, "round": round_no})
                return True, fn()
            self.bus.advance(timeout)
            self.send(MessageType.TIMEOUT, {"agent": agent_id, "round": round_no, "attempt": attempt, "reason": reason})
            if attempt < attempts:
                self.send(MessageType.RETRY, {"agent": agent_id, "round": round_no, "attempt": attempt + 1})
        self._suspected.add(agent_id)
        self.send(
            MessageType.AGENT_FAILURE,
            {"agent": agent_id, "round": round_no, "attempts": attempts, "reason": reason},
        )
        return False, None

    def _request_offers(
        self,
        airline: AirlineInventoryAgent,
        owned: dict[str, int],
        round_no: int,
        report: dict[str, dict] | None = None,
        own: dict[str, int] | None = None,
    ) -> list[Offer]:
        """Ask one airline for offers. `own`: how many of the requested seats are for its own passengers, so its
        partner policy can tell them from partners' (other carriers' totals are not sent). The airline also gets its
        own debts from the interline ledger, never other airlines' balances."""
        owes = self.debts(airline.carrier)
        if self.protocol.demand_feedback and round_no > 1:
            # The airline gets its own demand report and decides flight by flight where to release more seats
            # (and reserve seats at a premium); the exchange never sees the reserve or the inventory.
            report = {fid: r for fid, r in (report or {}).items() if fid in owned}
            call = lambda: airline.respond_to_call(  # noqa: E731
                owned, feedback=report, allow_reserve=self.protocol.reserve_release, own_demand=own, ledger=owes
            )
        else:
            # From round 2, groups are still unserved after the first offers: tell the airline seats are scarce, so
            # it may release reserve seats at a premium on every flight.
            scarce = self.protocol.reserve_release and round_no > 1
            call = lambda: airline.respond_to_call(owned, scarce=scarce, own_demand=own, ledger=owes)  # noqa: E731
        seq = len(self.bus)
        ok, offers = self._call_agent(airline, call, round_no)
        if not ok:
            return []
        self._refused |= {
            m.payload.get("flight_id")
            for m in self.bus.events_since(seq)
            if m.type == MessageType.PARTNER_REFUSAL and m.sender == airline.agent_id
        }
        accepted = []
        for o in offers:
            problem = self._offer_problem(airline, o, owned)
            if problem:
                self.offers_rejected += 1
                self.send(
                    MessageType.OFFER_REJECTED,
                    {"carrier": o.carrier, "flight_id": o.flight_id, "offer_id": o.offer_id, "reason": problem},
                    recipient=airline.agent_id,
                )
                continue
            self._offer_versions[airline.carrier] = max(self._offer_versions.get(airline.carrier, 0), o.version)
            self.seats_revealed[o.flight_id] = max(self.seats_revealed.get(o.flight_id, 0), o.seats)
            accepted.append(o)
        return self._check_reciprocity(airline, accepted, owes)

    def _check_reciprocity(self, airline: AirlineInventoryAgent, offers: list[Offer], owes: dict[str, int]) -> list[Offer]:
        """An airline that owes partners seats must open at least that many to them (or all it offers, if fewer).
        The exchange keeps the ledger, so it checks this without seeing the airline's inventory. Offers that keep
        seats from partners in breach of it are refused with OFFER_REJECTED."""
        owed = max(owes.values(), default=0)
        capped = [o for o in offers if o.partner_seats is not None]
        if not owed or not capped:
            return offers
        opened = sum(o.seats if o.partner_seats is None else o.partner_seats for o in offers)
        if opened >= min(sum(o.seats for o in offers), owed):
            return offers
        for o in capped:
            self.offers_rejected += 1
            self.offers_breaking_reciprocity += 1
            self.send(
                MessageType.OFFER_REJECTED,
                {
                    "carrier": o.carrier,
                    "flight_id": o.flight_id,
                    "offer_id": o.offer_id,
                    "reason": f"breaks reciprocity: owes partners {owed} seats, opened {opened}",
                },
                recipient=airline.agent_id,
            )
        return [o for o in offers if o.partner_seats is None]

    def _connection_ok(self, inbound: Flight, outbound: Flight) -> bool:
        """The airport's rules (minimum connection time, curfews, slots) and the optional limit on the wait at the hub."""
        if not self.airport.connection_ok(inbound, outbound):
            return False
        cap = self.protocol.max_layover_minutes
        return cap is None or outbound.dep - inbound.arr <= cap

    def _tight(self, legs: list[Flight]) -> int:
        """Changes of plane within TIGHT_MARGIN_MINUTES of the hub's minimum connection time (0 without safe connections)."""
        if not self.protocol.safe_connections:
            return 0
        return sum(b.dep - a.arr < self.airport.mct(a.dest) + TIGHT_MARGIN_MINUTES for a, b in zip(legs, legs[1:]))

    def _interline_ok(self, carrier: str, original: str | None = None) -> bool:
        """Only call for capacity from carriers the original carrier has an agreement with.

        TODO: honour "economy" agreements (cabin limits) and price/volume caps.
        """
        original = original or self.original_carrier
        if carrier == original:
            return True
        return self.verifier.interline.get((original, carrier), "none") != "none"

    def _carrier_of(self, pnr: str) -> str:
        """The carrier the group was booked with. In a hub-wide disruption several carriers' passengers are
        recovered together, and each group's own agreements decide which partners it may use."""
        f = self.flights.get(self.passengers[pnr].group.original_flight)
        return f.carrier if f is not None else self.original_carrier

    def _priority_order(self, pnrs: list[str]) -> list[str]:
        """Order in which groups get first pick of seats. Set by `ProtocolConfig.priority`."""

        def key(p: str):
            g = self.passengers[p].group
            if self.protocol.priority == "largest_first":
                return (-g.size, p)
            if self.protocol.priority == "deadline_first":
                return (g.deadline is None, g.deadline or 0, p)
            if self.protocol.priority == "fifo":
                return (p,)
            return (not g.accessibility, g.deadline is None, -g.size, p)  # "default"

        return sorted(pnrs, key=key)

    def _economy_block(self, group, it: Itinerary) -> str:
        """Reason an itinerary breaks an "economy" interline agreement, or "" if it is fine.

        Economy partners accept a limited volume at a limited price (both optional, off by default).
        """
        cap_seats = self.protocol.economy_seat_cap
        cap_price = self.protocol.economy_price_cap
        if cap_seats is None and cap_price is None:
            return ""
        original = self._carrier_of(group.pnr)
        for fid in it.flight_ids:
            carrier = self.flights[fid].carrier
            if carrier == original or self.verifier.interline.get((original, carrier)) != "economy":
                continue
            quote = self._quotes.get(fid)
            if cap_price is not None and quote is not None and quote.transfer_price > cap_price:
                return f"economy price cap: {carrier} {quote.transfer_price:.0f} > {cap_price:.0f}"
            if cap_seats is not None:
                used = sum(
                    self.passengers[p].group.size
                    for p, a in self.assignments.items()
                    if a.status in ("rebooked", "pending_approval") and a.itinerary and carrier in a.itinerary.carriers
                )
                if used + group.size > cap_seats:
                    return f"economy seat cap: {carrier} {used}+{group.size} > {cap_seats}"
        return ""

    # ------------------------------------------------------------------ second chance after a refusal

    _OPENNESS = {"refuse": 0, "own_first": 1, "accept": 2}

    def _refusers_now(self, pnr: str) -> tuple:
        """(carrier, partner policy, seats it owes partners) for each airline that refused this group."""
        ledger = self.ledger()
        return tuple(
            (c, self.airlines[c].partner_policy, sum(self.debts(c, ledger).values()))
            for c in sorted(self.partner_blocked.get(pnr, ()))
            if c in self.airlines
        )

    def _reopened(self, before: tuple, now: tuple) -> list[str]:
        """Airlines that refused a group and have become more open since: they owe partners more seats than
        when the group was stranded, or their policy is softer."""
        old = {c: (pol, owed) for c, pol, owed in before}
        return [
            c
            for c, pol, owed in now
            if c in old and (owed > old[c][1] or self._OPENNESS.get(pol, 2) > self._OPENNESS.get(old[c][0], 2))
        ]

    def second_chance(self) -> list[str]:
        """A refusal is not final. Groups left stranded by a partner refusal are renegotiated, through the normal
        protocol, once an airline that refused them has become more open: it now owes partners seats (the ledger
        changed, e.g. after the controller approved its own passengers' partner seats) or it softened its policy.
        A group is retried only when something changed, so the same refusal never loops. Sends RENEGOTIATION.
        Returns the PNRs renegotiated."""
        retry, why = [], set()
        for pnr, a in sorted(self.assignments.items()):
            if a.status != "stranded" or pnr not in self._refusal_state:
                continue
            opened = self._reopened(self._refusal_state[pnr], self._refusers_now(pnr))
            if opened:
                retry.append(pnr)
                why |= set(opened)
        if not retry:
            return []
        self.send(
            MessageType.RENEGOTIATION,
            {
                "groups": len(retry),
                "passengers": sum(self.passengers[p].group.size for p in retry),
                "carriers": sorted(why),
                "reason": "an airline that refused them now owes partners seats or changed its policy",
            },
        )
        for pnr in retry:
            del self.assignments[pnr]
            self._refusal_state.pop(pnr, None)
            self.second_chance_pnrs.add(pnr)
        self.recover(retry, self._not_before)
        return retry

    def ledger(self) -> dict[str, int]:
        """Seats each carrier's passengers have taken on each partner: the prior ledger plus this run's bookings."""
        out: dict[str, int] = defaultdict(int)
        for k, n in self.prior_ledger.items():
            out[k] += n
        for pnr, a in self.assignments.items():
            if a.status != "rebooked":
                continue
            home = self._carrier_of(pnr)
            for it, n in a.pieces(self.passengers[pnr].group.size):
                for carrier in dict.fromkeys(self.flights[f].carrier for f in it.flight_ids):
                    if carrier != home:
                        out[f"{home}->{carrier}"] += n
        return dict(out)

    def debts(self, carrier: str, ledger: dict[str, int] | None = None) -> dict[str, int]:
        """Net seats `carrier` owes each partner (taken from it minus given to it), only the positive ones."""
        ledger = self.ledger() if ledger is None else ledger
        out = {}
        for key, n in ledger.items():
            a, _, b = key.partition("->")
            if a == carrier and b:
                owed = n - ledger.get(f"{b}->{a}", 0)
                if owed > 0:
                    out[b] = owed
        return out

    def _room(self, fid: str, home: str) -> int:
        """Seats left this round on a flight for a group booked with `home`: what the airline offered, and for
        another carrier's passengers no more than the airline lets partners use."""
        left = self._offer_left.get(fid, 0)
        f = self.flights.get(fid)
        if f is not None and f.carrier != home and fid in self._partner_left:
            left = min(left, self._partner_left[fid])
        return left

    def _partner_block(self, group, it: Itinerary) -> str:
        """Reason an itinerary uses seats an airline keeps for its own passengers, or "" if it is fine."""
        home = self._carrier_of(group.pnr)
        for fid in it.flight_ids:
            f = self.flights[fid]
            if f.carrier != home and fid in self._partner_left and self._partner_left[fid] < group.size:
                self.partner_blocked[group.pnr].add(f.carrier)
                return f"{f.carrier} keeps {fid} for its own passengers"
        return ""

    def _quote_block(self, pnr: str, flight_ids: list[str], size: int) -> str:
        """Self-service and controller changes: the latest offer on a partner leg must let partners use the seats."""
        home = self._carrier_of(pnr)
        for fid in flight_ids:
            q = self._quotes.get(fid)
            if q is not None and q.carrier != home and q.partner_seats is not None and q.partner_seats < size:
                return f"{q.carrier} keeps {fid} for its own passengers"
        return ""

    def _use_offer(self, it: Itinerary, seats: int, pnr: str | None = None) -> None:
        home = self._carrier_of(pnr) if pnr is not None else None
        for fid in it.flight_ids:
            self._offer_left[fid] -= seats
            if fid in self._partner_left and home is not None and self.flights[fid].carrier != home:
                self._partner_left[fid] -= seats

    VOUCHER_OPTIONS = 3  # compensated itineraries a group may bid on

    def _voucher_bids(self, bids: dict[str, list[Itinerary]], offered: dict[str, list[Itinerary]]) -> None:
        """Groups that found nothing acceptable are asked what compensation would make them take an overnight
        itinerary. Each ask is the passenger agent's own (private) price; it is added to the itinerary's price per
        seat, so J(R), the cost metrics and the controller's threshold all see it."""
        for pnr, ranked in bids.items():
            if ranked or pnr in self.assignments:
                continue
            agent = self.passengers[pnr]
            asks = [(it, agent.voucher_ask(it)) for it in offered.get(pnr, [])]
            asks = sorted(((it, a) for it, a in asks if a is not None), key=lambda p: (p[1], p[0].arrival))
            if not asks:
                continue
            size = agent.group.size
            chosen = []
            for it, ask in asks[: self.VOUCHER_OPTIONS]:
                self.voucher_asks.setdefault(pnr, {})[tuple(it.flight_ids)] = ask
                chosen.append(dataclasses.replace(it, price=round(it.price + ask / size, 2)))
            bids[pnr] = chosen
            self.send(
                MessageType.PASSENGER_BID,
                {"pnr": pnr, "size": size, "preferred": [i.flight_ids for i in chosen], "voucher": asks[0][1]},
                "coordinator",
            )

    def vouchers_paid(self) -> tuple[int, float]:
        """(passengers, total compensation) for the delivered plans that carry a voucher."""
        pax, total = 0, 0.0
        for pnr, a in self.assignments.items():
            if a.status == "rebooked" and a.itinerary:
                ask = self.voucher_asks.get(pnr, {}).get(tuple(a.itinerary.flight_ids))
                if ask is not None:
                    pax += self.passengers[pnr].group.size
                    total += ask
        return pax, round(total, 2)

    MATCH_OPTIONS = 12  # bids per group considered by the round's assignment model
    MATCH_TIME_LIMIT = 2.0

    def _optimal_choices(self, pnrs: list[str], bids: dict[str, list[Itinerary]]) -> dict[str, Itinerary]:
        """One CP-SAT assignment for the round: each group gets at most one of its own bids, no flight gets more
        seats than its airline offered this round, and the sum of J(R) terms (stranded passengers first) is
        minimised. Only offers and bids are used, so no party's private state is needed. Returns the chosen
        itinerary per group; groups left out are still tried by `_match` in priority order on what is left."""
        m = cp_model.CpModel()
        use: dict[str, list[tuple[int, Itinerary]]] = defaultdict(list)
        chosen: dict[str, list[tuple[Itinerary, cp_model.IntVar]]] = {}
        terms = []
        partner_use: dict[str, list[tuple[int, cp_model.IntVar]]] = defaultdict(list)
        for pnr in pnrs:
            group = self.passengers[pnr].group
            home = self._carrier_of(pnr)
            opts = bids.get(pnr, [])[: self.MATCH_OPTIONS]
            if not opts:
                continue
            xs = []
            for k, it in enumerate(opts):
                if any(self._room(f, home) < group.size for f in it.flight_ids):
                    continue
                x = m.NewBoolVar(f"x_{pnr}_{k}")
                xs.append((it, x))
                # served groups avoid the stranded penalty, so the model gains w.stranded * size by serving one
                terms.append(round((itinerary_cost(group, it, self.weights) - self.weights.stranded * group.size) * 100) * x)
                for f in it.flight_ids:
                    use[f].append((group.size, x))
                    if f in self._partner_left and self.flights[f].carrier != home:
                        partner_use[f].append((group.size, x))
            if xs:
                m.AddAtMostOne(x for _, x in xs)
                chosen[pnr] = xs
        if not chosen:
            return {}
        for f, users in use.items():
            m.Add(sum(size * x for size, x in users) <= self._offer_left.get(f, 0))
        for f, users in partner_use.items():  # other carriers' passengers: within the airline's partner seats
            m.Add(sum(size * x for size, x in users) <= self._partner_left[f])
        m.Minimize(sum(terms))
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1  # repeatable
        solver.parameters.max_time_in_seconds = self.MATCH_TIME_LIMIT
        status = solver.Solve(m)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {}
        return {pnr: it for pnr, xs in chosen.items() for it, x in xs if solver.Value(x)}

    def _match(self, pnr: str, ranked: list[Itinerary], not_before: int, preferred: Itinerary | None = None) -> bool:
        group = self.passengers[pnr].group
        # Coordinator ranks the passenger's acceptable options by J(R); the round's assignment goes first
        options = sorted(ranked[: self.OPTIONS_PER_ROUND], key=lambda it: itinerary_cost(group, it, self.weights))
        if preferred is not None:
            options = [preferred] + [it for it in options if it.flight_ids != preferred.flight_ids]
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked"}
        for it in options:
            if any(self._offer_left.get(fid, 0) < group.size for fid in it.flight_ids):
                # Earlier groups this round used up what the airline chose to reveal on a leg.
                self.send(MessageType.REJECT, {"pnr": pnr, "flights": it.flight_ids, "reason": "offered seats used up this round"})
                continue
            blocked = self._partner_block(group, it) or self._economy_block(group, it)
            if blocked:
                self.send(MessageType.REJECT, {"pnr": pnr, "flights": it.flight_ids, "reason": blocked})
                continue
            self.send(
                MessageType.PROVISIONAL_MATCH,
                {"pnr": pnr, "flights": it.flight_ids, "price": it.price, "route": route_label(it.flight_ids, self.flights)},
            )
            needs_approval = it.price * group.size > self.protocol.human_approval_cost_threshold
            ttl = APPROVAL_HOLD_TTL if needs_approval else self.protocol.hold_ttl_seconds
            hold_id = self.holds.try_hold(pnr, [(fid, group.size) for fid in it.flight_ids], ttl)
            if hold_id is None:
                self.send(MessageType.REJECT, {"pnr": pnr, "flights": it.flight_ids, "reason": "seat race: hold conflict"})
                continue
            self.send(MessageType.SEAT_HOLD, {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "ttl": ttl})

            violations = self.verifier.check_itinerary(group, it, self._carrier_of(pnr), not_before, committed)
            self.send(
                MessageType.CONSTRAINT_CHECK,
                {"pnr": pnr, "ok": not violations, "violations": [v.__dict__ for v in violations]},
            )
            if violations:
                self.holds.release(hold_id)
                self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "constraint violation"})
                continue

            delay = max(0, it.arrival - group.scheduled_arrival)
            if needs_approval:
                self._use_offer(it, group.size, pnr)
                req = self.approvals.add(
                    pnr,
                    reason=f"cost {it.price * group.size:.0f} exceeds threshold",
                    options=[it.to_dict()],
                    hold_id=hold_id,
                    context={"size": group.size, "delay_minutes": delay},
                )
                self.assignments[pnr] = Assignment(pnr, "pending_approval", it, delay, note=req.approval_id)
                self._hold_by_pnr[pnr] = hold_id
                self.send(MessageType.ESCALATION, req.to_dict(), recipient="human")
                return True

            if self.holds.commit(hold_id):
                self._use_offer(it, group.size, pnr)
                self.assignments[pnr] = Assignment(pnr, "rebooked", it, delay)
                self._hold_by_pnr[pnr] = hold_id
                self.send(
                    MessageType.COMMIT,
                    {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "delay": delay, "route": route_label(it.flight_ids, self.flights)},
                )
                return True
            self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "hold expired before commit"})
        if self.protocol.group_splitting and group.size > 1:
            return self._try_split(pnr, ranked, not_before)
        return False

    def _try_split(self, pnr: str, ranked: list[Itinerary], not_before: int) -> bool:
        """No single itinerary fits the whole group: ask the passenger agent for a split (it needs the group's
        consent) over the seats still offered this round, hold every part atomically, check each part, and send
        it to the controller. Returns True if a split is waiting for approval."""
        agent = self.passengers[pnr]
        group = agent.group
        candidates = list(ranked) + [it for it in self._partial.get(pnr, []) if it.flight_ids not in [r.flight_ids for r in ranked]]
        ranked = candidates
        home = self._carrier_of(pnr)
        seats_left = [(it, min(self._room(f, home) for f in it.flight_ids)) for it in candidates]
        proposal = agent.propose_split(seats_left)
        if not proposal:
            return False
        by_flights = {tuple(it.flight_ids): it for it in ranked}
        parts = [(by_flights[tuple(p["flight_ids"])], int(p["size"])) for p in proposal["parts"]]
        legs: dict[str, int] = defaultdict(int)
        for it, n in parts:
            for fid in it.flight_ids:
                legs[fid] += n
        if any(n > self._room(fid, home) for fid, n in legs.items()):
            # parts sharing a leg together need more seats on it than the airline offered this round
            self.send(MessageType.REJECT, {"pnr": pnr, "reason": "split needs more seats than offered on a shared leg"})
            return False
        hold_id = self.holds.try_hold(pnr, sorted(legs.items()), APPROVAL_HOLD_TTL)
        if hold_id is None:
            self.send(MessageType.REJECT, {"pnr": pnr, "reason": "seat race: split hold conflict"})
            return False
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked"}
        for it, _ in parts:
            violations = self.verifier.check_itinerary(group, it, self._carrier_of(pnr), not_before, committed)
            if violations:
                self.holds.release(hold_id)
                self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "constraint violation in split"})
                return False
        for it, n in parts:
            self._use_offer(it, n, pnr)
        delay = max(max(0, it.arrival - group.scheduled_arrival) for it, _ in parts)
        req = self.approvals.add(
            pnr,
            reason=f"split group of {group.size} across {len(parts)} itineraries (passengers consented)",
            options=[{**it.to_dict(), "size": n} for it, n in parts],
            hold_id=hold_id,
            context={"size": group.size, "delay_minutes": delay, "split": [n for _, n in parts]},
        )
        self.assignments[pnr] = Assignment(
            pnr, "pending_approval", parts[0][0], delay, note=req.approval_id, parts=[{"size": n, "itinerary": it} for it, n in parts]
        )
        self._hold_by_pnr[pnr] = hold_id
        self.send(MessageType.ESCALATION, req.to_dict(), recipient="human")
        return True

    # ------------------------------------------------------------------ human-in-the-loop

    def decide(self, approval_id: str, approve: bool, controller: str = "occ", note: str = "") -> bool:
        req = self.approvals.get(approval_id)
        if req is None or req.status != "pending":
            return False
        req.status = "approved" if approve else "rejected"
        req.decided_by = controller
        req.note = note
        a = self.assignments.get(req.pnr)
        if approve and req.hold_id and self.holds.commit(req.hold_id):
            a.status = "rebooked"
            routes = [route_label(it.flight_ids, self.flights) for it, _ in a.pieces(self.passengers[req.pnr].group.size)]
            self.send(MessageType.COMMIT, {"pnr": req.pnr, "hold_id": req.hold_id, "approved_by": controller, "route": "; ".join(routes)})
            self._drop_kept(req.pnr, "replaced by the approved plan")
        else:
            if req.hold_id:
                self.holds.release(req.hold_id)
            reason = "rejected by controller" if not approve else "hold expired"
            kept = self._kept.pop(req.pnr, None)
            if kept:  # the passenger's own choice was refused: they keep the booking they had
                self.assignments[req.pnr], self._hold_by_pnr[req.pnr] = kept
                reason += "; current booking kept"
            else:
                a.status = "stranded"
                a.note = reason
            self.send(MessageType.RELEASE, {"pnr": req.pnr, "hold_id": req.hold_id, "reason": reason})
        self.send(MessageType.HUMAN_DECISION, req.to_dict())
        return True

    # ------------------------------------------------------------------ replanning

    def invalidate(self, pnrs: list[str]) -> None:
        """Forget assignments for passengers whose plan was lost, so only they are replanned."""
        lost = set(pnrs)
        for req in self.approvals.list("pending"):
            if req.pnr in lost:  # the held seats are gone, so the controller can no longer approve it
                req.status = "rejected"
                req.decided_by = "system"
                req.note = "superseded: plan lost during replanning"
                self.send(MessageType.HUMAN_DECISION, req.to_dict())
        for pnr in pnrs:
            if self.assignments.pop(pnr, None) is not None:
                self.passengers_replanned += self.passengers[pnr].group.size
            hold_id = self._hold_by_pnr.pop(pnr, None)
            if hold_id:
                self.holds.cancel(hold_id)  # held or booked seats go back; no-op if already released
            kept = self._kept.pop(pnr, None)
            if kept:
                self.holds.cancel(kept[1])

    def modify(
        self, approval_id: str, flight_ids: list[str], controller: str = "occ", note: str = ""
    ) -> tuple[bool, str]:
        """Controller replaces the proposed itinerary with their own.

        The new plan must pass the same hold and constraint checks as any other. The old hold is
        released only once the new one is secured, so a bad change never strands the passenger.
        Returns (ok, message).
        """
        req = self.approvals.get(approval_id)
        if req is None or req.status != "pending":
            return False, "approval not pending or not found"
        group = self.passengers[req.pnr].group
        legs = [self.flights.get(fid) for fid in flight_ids]
        if not flight_ids or any(f is None for f in legs):
            return False, "unknown flight in the new plan"
        if any(fid not in self._quotes for fid in flight_ids):
            return False, "no airline offer exists for one of those flights"
        refused = self._quote_block(req.pnr, flight_ids, group.size)
        if refused:
            return False, refused
        it = Itinerary(
            pnr=req.pnr,
            flight_ids=list(flight_ids),
            arrival=legs[-1].arr,
            carriers=[f.carrier for f in legs],
            price=sum(self._quotes[fid].transfer_price for fid in flight_ids),
        )
        hold_id = self.holds.try_hold(req.pnr, [(fid, group.size) for fid in flight_ids], self.protocol.hold_ttl_seconds)
        if hold_id is None:
            return False, "not enough seats on the new plan"
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked" and p != req.pnr}
        violations = self.verifier.check_itinerary(group, it, self._carrier_of(req.pnr), self._not_before, committed)
        self.send(
            MessageType.CONSTRAINT_CHECK,
            {"pnr": req.pnr, "ok": not violations, "violations": [v.__dict__ for v in violations], "by": controller},
        )
        if violations:
            self.holds.release(hold_id)
            return False, "; ".join(f"{v.rule}: {v.detail}" for v in violations)
        if req.hold_id:
            self.holds.release(req.hold_id)
        if not self.holds.commit(hold_id):
            self.holds.release(hold_id)
            return False, "hold expired before commit"
        delay = max(0, it.arrival - group.scheduled_arrival)
        old_flights = req.options[0]["flight_ids"] if req.options else []
        req.status = "modified"
        req.decided_by = controller
        req.note = note
        req.options = [it.to_dict()]
        req.hold_id = hold_id
        self.assignments[req.pnr] = Assignment(req.pnr, "rebooked", it, delay, note=f"modified by {controller}")
        self._hold_by_pnr[req.pnr] = hold_id
        self._drop_kept(req.pnr, "replaced by the controller's plan")
        self.send(MessageType.PLAN_MODIFIED, {"pnr": req.pnr, "from": old_flights, "to": it.flight_ids, "by": controller})
        self.send(
            MessageType.COMMIT,
            {"pnr": req.pnr, "hold_id": hold_id, "flights": it.flight_ids, "delay": delay, "route": route_label(it.flight_ids, self.flights)},
        )
        self.send(MessageType.HUMAN_DECISION, req.to_dict())
        return True, "plan modified and committed"

    # ------------------------------------------------------------------ passenger self-service

    PREFERENCE_FIELDS = ("deadline", "accessibility", "keep_together", "overnight_ok", "prefers_refund", "max_connections")

    def _supersede_approval(self, pnr: str, reason: str) -> None:
        """A pending controller request for this passenger no longer applies (they chose something else)."""
        for req in self.approvals.list("pending"):
            if req.pnr == pnr:
                req.status = "rejected"
                req.decided_by = "system"
                req.note = reason
                self.send(MessageType.HUMAN_DECISION, req.to_dict())

    def _cancel_current(self, pnr: str) -> None:
        hold_id = self._hold_by_pnr.pop(pnr, None)
        if hold_id:
            self.holds.cancel(hold_id)
            self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "passenger changed plan"})

    def _drop_kept(self, pnr: str, reason: str) -> None:
        """Give back the booking kept while the passenger's new choice waited for approval."""
        kept = self._kept.pop(pnr, None)
        if kept:
            self.holds.cancel(kept[1])
            self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": kept[1], "reason": reason})

    def update_preferences(self, pnr: str, changes: dict[str, Any]) -> dict:
        """The passenger states (or corrects) their needs through self-service. Only the passenger agent keeps
        them; the exchange only learns which offers the agent accepts."""
        group = self.passengers[pnr].group
        applied = {k: v for k, v in changes.items() if k in self.PREFERENCE_FIELDS}
        for k, v in applied.items():
            setattr(group, k, v)
        self.send(MessageType.PASSENGER_REQUEST, {"pnr": pnr, "action": "preferences", "fields": sorted(applied)})
        return {k: getattr(group, k) for k in self.PREFERENCE_FIELDS}

    def passenger_options(self, pnr: str, limit: int = 3) -> list[dict]:
        """Alternatives a passenger can switch to now, through the normal protocol.

        The coordinator asks the airlines for fresh offers on the candidate flights, keeps the itineraries
        whose every leg is offered with enough seats, lets the passenger agent filter and rank them by its
        private preferences, and keeps only those the verifier accepts. The current plan is left out.
        """
        agent = self.passengers[pnr]
        group = agent.group
        current = self.assignments.get(pnr)
        current_flights = current.itinerary.flight_ids if current and current.itinerary else None
        self.send(MessageType.PASSENGER_REQUEST, {"pnr": pnr, "action": "options"})
        graph = build_flight_graph(self.flights.values())
        legs_list = [
            legs
            for legs in candidate_itineraries(
                graph, group.origin, group.dest, self._not_before, self._connection_ok, max_legs(self.protocol.max_connections)
            )
            if all(self._interline_ok(f.carrier, self._carrier_of(pnr)) for f in legs)
            and [f.flight_id for f in legs] != current_flights
        ]
        demand: dict[str, int] = defaultdict(int)
        for legs in legs_list:
            for f in legs:
                demand[f.flight_id] += group.size
        if not demand:
            return []
        self.send(MessageType.CALL_FOR_CAPACITY, {"round": 0, "groups": 1, "flights": len(demand), "self_service": pnr})
        offers: dict[str, Offer] = {}
        for airline in self.airlines.values():
            owned = {fid: n for fid, n in demand.items() if airline.owns(fid)}
            if owned:
                own = {fid: (n if airline.carrier == self._carrier_of(pnr) else 0) for fid, n in owned.items()}
                for o in self._request_offers(airline, owned, 0, own=own):
                    offers[o.flight_id] = o
        self._quotes.update(offers)
        its = [
            Itinerary(
                pnr=pnr,
                flight_ids=[f.flight_id for f in legs],
                arrival=legs[-1].arr,
                carriers=[f.carrier for f in legs],
                price=round(sum(offers[f.flight_id].transfer_price for f in legs), 2),
                tight_connections=self._tight(legs),
            )
            for legs in legs_list
            if all(f.flight_id in offers and offers[f.flight_id].seats >= group.size for f in legs)
            and all(self.holds.free_seats(f.flight_id) >= group.size for f in legs)
            and not self._quote_block(pnr, [f.flight_id for f in legs], group.size)
        ]
        if agent.active:
            ranked = [it for it in its if agent.acceptable(it)[0]]
            ranked.sort(key=agent.utility, reverse=True)
        else:
            ranked = sorted(its, key=lambda it: (it.arrival, len(it.flight_ids)))
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked" and p != pnr}
        usable = [
            it
            for it in ranked
            if not self.verifier.check_itinerary(group, it, self._carrier_of(pnr), self._not_before, committed)
        ][:limit]
        if usable:
            self.send(
                MessageType.PASSENGER_BID,
                {"pnr": pnr, "size": group.size, "preferred": [it.flight_ids for it in usable], "self_service": True},
                "coordinator",
            )
        return [it.to_dict() for it in usable]

    def passenger_rebook(self, pnr: str, flight_ids: list[str], actor: str = "passenger") -> tuple[bool, str]:
        """The passenger picks a new itinerary. It is held, checked by the verifier and committed like any other
        plan; above the cost threshold it waits for the controller. The old plan is given back only once the
        new one is secured. Returns (ok, status or reason)."""
        group = self.passengers[pnr].group
        legs = [self.flights.get(fid) for fid in flight_ids]
        if not flight_ids or any(f is None for f in legs):
            return False, "unknown flight in the new plan"
        if any(fid not in self._quotes for fid in flight_ids):
            return False, "no airline offer exists for one of those flights"
        refused = self._quote_block(pnr, flight_ids, group.size)
        if refused:
            return False, refused
        it = Itinerary(
            pnr=pnr,
            flight_ids=list(flight_ids),
            arrival=legs[-1].arr,
            carriers=[f.carrier for f in legs],
            price=round(sum(self._quotes[fid].transfer_price for fid in flight_ids), 2),
        )
        self.send(MessageType.PASSENGER_REQUEST, {"pnr": pnr, "action": "choose", "flights": it.flight_ids, "by": actor})
        needs_approval = it.price * group.size > self.protocol.human_approval_cost_threshold
        ttl = APPROVAL_HOLD_TTL if needs_approval else self.protocol.hold_ttl_seconds
        hold_id = self.holds.try_hold(pnr, [(fid, group.size) for fid in flight_ids], ttl)
        if hold_id is None:
            self.send(MessageType.REJECT, {"pnr": pnr, "flights": it.flight_ids, "reason": "seat race: hold conflict"})
            return False, "those seats are no longer available"
        self.send(MessageType.SEAT_HOLD, {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "ttl": ttl})
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked" and p != pnr}
        violations = self.verifier.check_itinerary(group, it, self._carrier_of(pnr), self._not_before, committed)
        self.send(
            MessageType.CONSTRAINT_CHECK,
            {"pnr": pnr, "ok": not violations, "violations": [v.__dict__ for v in violations], "by": actor},
        )
        if violations:
            self.holds.release(hold_id)
            self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "constraint violation"})
            return False, "; ".join(f"{v.rule}: {v.detail}" for v in violations)
        delay = max(0, it.arrival - group.scheduled_arrival)
        old = self.assignments.get(pnr)
        old_flights = old.itinerary.flight_ids if old and old.itinerary else []
        if needs_approval:
            self._supersede_approval(pnr, "superseded: passenger chose another plan")
            if pnr not in self._kept and old and old.status == "rebooked" and pnr in self._hold_by_pnr:
                # Keep the current booking until the controller decides: a refusal must not strand the passenger.
                self._kept[pnr] = (old, self._hold_by_pnr.pop(pnr))
            else:
                self._cancel_current(pnr)  # an earlier choice still waiting for approval, or nothing booked
            kept = self._kept.get(pnr)
            req = self.approvals.add(
                pnr,
                reason=f"passenger choice costs {it.price * group.size:.0f}, over the threshold",
                options=[it.to_dict()],
                hold_id=hold_id,
                context={
                    "size": group.size,
                    "delay_minutes": delay,
                    "by": actor,
                    "keeps_if_rejected": kept[0].itinerary.flight_ids if kept and kept[0].itinerary else None,
                },
            )
            self.assignments[pnr] = Assignment(pnr, "pending_approval", it, delay, note=req.approval_id)
            self._hold_by_pnr[pnr] = hold_id
            self.send(MessageType.ESCALATION, req.to_dict(), recipient="human")
            return True, "pending_approval"
        if not self.holds.commit(hold_id):
            self.holds.release(hold_id)
            return False, "hold expired before commit"
        self._supersede_approval(pnr, "superseded: passenger chose another plan")
        self._cancel_current(pnr)
        self._drop_kept(pnr, "passenger chose another plan")
        self.assignments[pnr] = Assignment(pnr, "rebooked", it, delay, note=f"chosen by {actor}")
        self._hold_by_pnr[pnr] = hold_id
        self.send(MessageType.PLAN_MODIFIED, {"pnr": pnr, "from": old_flights, "to": it.flight_ids, "by": actor})
        self.send(
            MessageType.COMMIT,
            {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "delay": delay, "route": route_label(it.flight_ids, self.flights)},
        )
        return True, "rebooked"

    def passenger_refund(self, pnr: str, actor: str = "passenger") -> None:
        """The passenger takes a refund instead: any held or booked seats go back to the airlines."""
        self.send(MessageType.PASSENGER_REQUEST, {"pnr": pnr, "action": "refund", "by": actor})
        self._supersede_approval(pnr, "superseded: passenger took a refund")
        self._cancel_current(pnr)
        self._drop_kept(pnr, "passenger took a refund")
        self.passengers[pnr].group.prefers_refund = True
        self.assignments[pnr] = Assignment(pnr, "refund", note=f"refund requested by {actor}")
        self.send(MessageType.REJECT, {"pnr": pnr, "reason": "passenger chose refund"})
