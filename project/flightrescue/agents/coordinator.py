"""Recovery Exchange Coordinator.

Manages the protocol only: announces demand, runs bidding rounds, ranks provisional plans,
issues holds, detects conflicts and escalates. It does not own private inventory or
passenger data and does not compute the operational answer by itself.
"""

from __future__ import annotations

from collections import defaultdict

from ..bus import EventBus
from ..config import ObjectiveWeights, ProtocolConfig
from ..graph import build_flight_graph, candidate_itineraries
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

    # ------------------------------------------------------------------ protocol

    def recover(self, pnrs: list[str], not_before: int) -> None:
        unresolved = list(pnrs)
        for round_no in range(1, self.protocol.max_rounds + 1):
            if not unresolved:
                break
            progressed = self._run_round(round_no, unresolved, not_before)
            unresolved = [p for p in unresolved if p not in self.assignments]
            if not progressed:
                break
        for pnr in unresolved:
            self.assignments[pnr] = Assignment(pnr, "stranded", note="no feasible offer within round limit")

    def _run_round(self, round_no: int, pnrs: list[str], not_before: int) -> bool:
        graph = build_flight_graph(self.flights.values())
        candidates: dict[str, list[list[Flight]]] = {}
        demand: dict[str, int] = defaultdict(int)
        for pnr in pnrs:
            g = self.passengers[pnr].group
            legs_list = [
                legs
                for legs in candidate_itineraries(graph, g.origin, g.dest, not_before, self.airport.connection_ok)
                if all(self._interline_ok(f.carrier) for f in legs)
            ]
            candidates[pnr] = legs_list
            for legs in legs_list:
                for f in legs:
                    demand[f.flight_id] += g.size

        self.send(MessageType.CALL_FOR_CAPACITY, {"round": round_no, "groups": len(pnrs), "flights": len(demand)})

        offers: dict[str, Offer] = {}
        for airline in self.airlines.values():
            owned = {fid: n for fid, n in demand.items() if airline.owns(fid)}
            if not owned:
                continue
            if airline.failed:
                self.send(MessageType.AGENT_FAILURE, {"agent": airline.agent_id, "round": round_no})
                continue
            for o in airline.respond_to_call(owned):
                offers[o.flight_id] = o

        # Passenger agents bid on itineraries whose every leg is offered
        bids: dict[str, list[Itinerary]] = {}
        for pnr in pnrs:
            agent = self.passengers[pnr]
            its = []
            for legs in candidates[pnr]:
                if all(f.flight_id in offers and offers[f.flight_id].seats >= agent.group.size for f in legs):
                    its.append(
                        Itinerary(
                            pnr=pnr,
                            flight_ids=[f.flight_id for f in legs],
                            arrival=legs[-1].arr,
                            carriers=[f.carrier for f in legs],
                            price=sum(offers[f.flight_id].transfer_price for f in legs),
                        )
                    )
            bids[pnr] = agent.bid(its)
            if agent.group.prefers_refund:
                self.assignments[pnr] = Assignment(pnr, "refund", note="passenger chose refund")

        progressed = False
        for pnr in self._priority_order([p for p in pnrs if p not in self.assignments]):
            if self._match(pnr, bids.get(pnr, []), not_before):
                progressed = True
        return progressed or any(p in self.assignments for p in pnrs)

    def _interline_ok(self, carrier: str) -> bool:
        """Only call for capacity from carriers the original carrier has an agreement with.

        TODO: honour "economy" agreements (cabin limits) and price/volume caps.
        """
        if carrier == self.original_carrier:
            return True
        return self.verifier.interline.get((self.original_carrier, carrier), "none") != "none"

    def _priority_order(self, pnrs: list[str]) -> list[str]:
        """TODO: make priority configurable and measure the outcome gap between classes."""

        def key(p: str):
            g = self.passengers[p].group
            return (not g.accessibility, g.deadline is None, -g.size, p)

        return sorted(pnrs, key=key)

    def _match(self, pnr: str, ranked: list[Itinerary], not_before: int) -> bool:
        group = self.passengers[pnr].group
        # Coordinator ranks the passenger's acceptable options by J(R)
        options = sorted(ranked[: self.OPTIONS_PER_ROUND], key=lambda it: itinerary_cost(group, it, self.weights))
        committed = {p for p, a in self.assignments.items() if a.status == "rebooked"}
        for it in options:
            self.send(MessageType.PROVISIONAL_MATCH, {"pnr": pnr, "flights": it.flight_ids, "price": it.price})
            needs_approval = it.price * group.size > self.protocol.human_approval_cost_threshold
            ttl = APPROVAL_HOLD_TTL if needs_approval else self.protocol.hold_ttl_seconds
            hold_id = self.holds.try_hold(pnr, [(fid, group.size) for fid in it.flight_ids], ttl)
            if hold_id is None:
                self.send(MessageType.REJECT, {"pnr": pnr, "flights": it.flight_ids, "reason": "seat race: hold conflict"})
                continue
            self.send(MessageType.SEAT_HOLD, {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "ttl": ttl})

            violations = self.verifier.check_itinerary(group, it, self.original_carrier, not_before, committed)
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
                self.assignments[pnr] = Assignment(pnr, "rebooked", it, delay)
                self._hold_by_pnr[pnr] = hold_id
                self.send(MessageType.COMMIT, {"pnr": pnr, "hold_id": hold_id, "flights": it.flight_ids, "delay": delay})
                return True
            self.send(MessageType.RELEASE, {"pnr": pnr, "hold_id": hold_id, "reason": "hold expired before commit"})
        return False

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
            self.send(MessageType.COMMIT, {"pnr": req.pnr, "hold_id": req.hold_id, "approved_by": controller})
        else:
            if req.hold_id:
                self.holds.release(req.hold_id)
            a.status = "stranded"
            a.note = "rejected by controller" if not approve else "hold expired"
            self.send(MessageType.RELEASE, {"pnr": req.pnr, "hold_id": req.hold_id, "reason": a.note})
        self.send(MessageType.HUMAN_DECISION, req.to_dict())
        return True

    # ------------------------------------------------------------------ replanning

    def invalidate(self, pnrs: list[str]) -> None:
        """Forget assignments for passengers hit by a second disruption, so only they are replanned."""
        for pnr in pnrs:
            self.assignments.pop(pnr, None)
            self._hold_by_pnr.pop(pnr, None)
