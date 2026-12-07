"""Passenger Coalition Agent: one per PNR or travelling group.

Scores offers by passenger benefit rather than airline profit, and rejects offers
that break its own constraints. Only this agent sees the full preference profile.

Utility (higher is better) combines:
* delay            minutes late times the group's own delay cost per minute
* deadline slack   arriving close to a hard deadline is risky, so the last hour is penalised
* overnight        arriving after midnight costs a night away, even when it is accepted
* connections      each connection costs effort and misconnect risk; more for assisted
                   travellers, and elite travellers are more risk averse
"""

from __future__ import annotations

from ..bus import EventBus
from ..messages import MessageType
from ..models import Flight, Itinerary, PassengerGroup
from .base import Agent

OVERNIGHT_CUTOFF = 24 * 60
DEADLINE_SAFETY_MINUTES = 60  # slack below this is penalised
DEADLINE_SLACK_PENALTY = 2.0  # per minute of missing slack
OVERNIGHT_PENALTY = 300.0
CONNECTION_PENALTY = 30.0
ASSISTED_CONNECTION_PENALTY = 120.0
ELITE_RISK_FACTOR = 1.5
# Assisted travellers need this much time between legs (their own requirement; the
# verifier separately enforces the airport's minimum connection time plus a buffer).
ASSISTED_MIN_CONNECTION = 90
# Compensation for an overnight arrival the group would otherwise refuse: hotel and meals plus the group's own
# value of the lost evening. Private: only the passenger agent knows its ask.
VOUCHER_BASE = 100.0  # per passenger
VOUCHER_PER_DELAY_COST = 50.0  # per passenger, per unit of delay_cost_per_min


class PassengerCoalitionAgent(Agent):
    def __init__(
        self,
        group: PassengerGroup,
        bus: EventBus,
        schedule: dict[str, Flight] | None = None,
        active: bool = True,
    ) -> None:
        super().__init__(f"passenger:{group.pnr}", bus)
        self.group = group  # private: only this agent sees the full preference profile
        self._schedule = schedule  # optional public timetable, used to check connection gaps
        # Ablation switch: False means no passenger preferences are used. Every offered
        # itinerary is accepted and ranked by arrival time; hard limits stay with the verifier.
        self.active = active
        self.last_also_wanted: list[Itinerary] = []  # acceptable unoffered itineraries named in the last bid

    # ------------------------------------------------------------------ constraints

    def _connection_gaps(self, it: Itinerary) -> list[int] | None:
        if self._schedule is None:
            return None
        legs = [self._schedule.get(fid) for fid in it.flight_ids]
        if any(f is None for f in legs):
            return None
        return [b.dep - a.arr for a, b in zip(legs, legs[1:])]

    def acceptable(self, it: Itinerary) -> tuple[bool, str]:
        g = self.group
        if g.deadline is not None and it.arrival > g.deadline:
            return False, "misses hard arrival deadline"
        if len(it.flight_ids) - 1 > g.max_connections:
            return False, "direct flights only" if g.max_connections == 0 else f"at most {g.max_connections} connection"
        if not g.overnight_ok and it.arrival >= OVERNIGHT_CUTOFF:
            return False, "overnight not acceptable"
        if g.accessibility:
            if len(it.flight_ids) > 2:
                return False, "assisted travel: at most one connection"
            gaps = self._connection_gaps(it)
            if gaps and min(gaps) < ASSISTED_MIN_CONNECTION:
                return False, f"assisted travel needs {ASSISTED_MIN_CONNECTION} min to connect"
        return True, ""

    # ------------------------------------------------------------------ preferences

    def utility(self, it: Itinerary) -> float:
        """Higher is better. Passenger-side view: delay, risk and nights away hurt; price does not."""
        g = self.group
        delay = max(0, it.arrival - g.scheduled_arrival)
        u = -delay * g.delay_cost_per_min
        if g.deadline is not None:
            slack = g.deadline - it.arrival
            if slack < DEADLINE_SAFETY_MINUTES:
                u -= (DEADLINE_SAFETY_MINUTES - max(0, slack)) * DEADLINE_SLACK_PENALTY
        if it.arrival >= OVERNIGHT_CUTOFF:
            u -= OVERNIGHT_PENALTY
        connections = len(it.flight_ids) - 1
        per_connection = ASSISTED_CONNECTION_PENALTY if g.accessibility else CONNECTION_PENALTY
        if g.priority_class == "elite":
            per_connection *= ELITE_RISK_FACTOR
        u -= per_connection * (connections + it.tight_connections)  # a tight change of plane counts twice
        return u

    WISHLIST_SIZE = 50  # most unoffered itineraries a group names as acceptable, best first

    def bid(self, candidates: list[Itinerary], unoffered: list[Itinerary] | None = None) -> list[Itinerary]:
        """Return acceptable itineraries in preference order and publish PASSENGER_BID or REJECT.

        `unoffered`: itineraries the group could fly but that no airline offered enough seats on this round. The
        group names the ones it would accept (`also_wanted`), so the exchange can tell airlines where demand went
        unmet. Only "acceptable or not" leaves the agent; the preference profile stays private."""
        self.last_also_wanted: list[Itinerary] = []
        if not self.active:
            ranked = sorted(candidates, key=lambda it: (it.arrival, len(it.flight_ids)))
        else:
            if self.group.prefers_refund:
                self.send(MessageType.REJECT, {"pnr": self.group.pnr, "reason": "prefers refund"}, "coordinator")
                return []
            ranked = [it for it in candidates if self.acceptable(it)[0]]
            ranked.sort(key=self.utility, reverse=True)
            if unoffered:
                # acceptable as they are, or only for an overnight voucher (the ask itself stays private)
                ok = [it for it in unoffered if self.acceptable(it)[0] or self.voucher_ask(it) is not None]
                wished = sorted(ok, key=self.utility, reverse=True)
                self.last_also_wanted = wished[: self.WISHLIST_SIZE]
        also = {"also_wanted": [i.flight_ids for i in self.last_also_wanted]} if self.last_also_wanted else {}
        if ranked:
            self.send(
                MessageType.PASSENGER_BID,
                {"pnr": self.group.pnr, "size": self.group.size, "preferred": [i.flight_ids for i in ranked[:3]], **also},
                "coordinator",
            )
        else:
            self.send(MessageType.REJECT, {"pnr": self.group.pnr, "reason": "no acceptable offer", "size": self.group.size, **also}, "coordinator")
        return ranked

    def voucher_ask(self, it: Itinerary) -> float | None:
        """The compensation (for the whole group) this group asks to take an itinerary it would otherwise refuse
        only because it arrives overnight, or None. Deadlines and assisted-travel limits are never traded for
        money, and an assisted group is never asked. The ask comes from the group's private delay cost."""
        g = self.group
        if not self.active or g.prefers_refund or g.accessibility:
            return None
        ok, reason = self.acceptable(it)
        if ok or reason != "overnight not acceptable":
            return None
        return round(g.size * (VOUCHER_BASE + VOUCHER_PER_DELAY_COST * g.delay_cost_per_min), 2)

    # ------------------------------------------------------------------ group splitting

    def split_consent(self) -> bool:
        """A group may be split only if it did not ask to stay together, and never an assisted
        group (the companion travels with the assisted passenger)."""
        g = self.group
        return g.size > 1 and not g.keep_together and not g.accessibility

    def propose_split(self, options: list[tuple[Itinerary, int]]) -> dict | None:
        """Propose splitting the group across itineraries when no single one has enough seats.

        `options` pairs each itinerary with the seats offered on it (its tightest leg).
        Returns a proposal that always needs human approval, or None if the group does not
        consent or no split covers everyone. Larger parts go on the better itineraries, and
        the group is split into as few parts as possible.
        """
        if not self.active or not self.split_consent():
            return None
        usable = [(it, seats) for it, seats in options if seats > 0 and self.acceptable(it)[0]]
        usable.sort(key=lambda p: self.utility(p[0]), reverse=True)
        if any(seats >= self.group.size for _, seats in usable):
            return None  # the group fits on one itinerary: no reason to split
        parts: list[dict] = []
        remaining = self.group.size
        for it, seats in usable:
            if remaining <= 0:
                break
            take = min(seats, remaining)
            parts.append({"size": take, "flight_ids": list(it.flight_ids), "arrival": it.arrival})
            remaining -= take
        if remaining > 0 or len(parts) < 2:
            return None
        proposal = {
            "pnr": self.group.pnr,
            "parts": parts,
            "consent": True,
            "requires_approval": True,  # a split is never committed without the controller
        }
        self.send(MessageType.PASSENGER_BID, {**proposal, "split": True}, "coordinator")
        return proposal
