"""Wires a scenario, the agents and the protocol together for one run."""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field

from .agents import (
    AirlineInventoryAgent,
    AirportConnectionAgent,
    PassengerCoalitionAgent,
    RecoveryExchangeCoordinator,
)
from .bus import EventBus
from .config import RUNS_DIR, ObjectiveWeights, ProtocolConfig
from .data.generator import CARRIERS, Scenario, generate_scenario
from .db import Database
from .evaluation.metrics import compute_metrics
from .holds import HoldStore
from .human import ApprovalQueue
from .messages import Message, MessageType
from .verifier import ConstraintVerifier


@dataclass
class RunOptions:
    seed: int = 42
    passengers: int = 90
    high_load: bool = False
    second_disruption: bool = False
    failed_airline: str | None = None
    weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    protocol: ProtocolConfig = field(default_factory=ProtocolConfig)
    write_trace: bool = True


class Simulation:
    def __init__(self, opts: RunOptions, db: Database | None = None, source: str = "api") -> None:
        self.opts = opts
        self.run_id = uuid.uuid4().hex[:8]
        self.status = "created"
        self.metrics: dict = {}
        self.db = db
        self.scenario: Scenario = generate_scenario(opts.seed, opts.passengers, opts.high_load)
        trace = RUNS_DIR / f"{self.run_id}.jsonl" if opts.write_trace else None
        if db is not None:
            options = {k: v for k, v in asdict(opts).items() if k not in ("seed", "passengers", "write_trace")}
            db.create_run(self.run_id, opts.seed, opts.passengers, options, str(trace) if trace else None, source)
        self.bus = EventBus(self.run_id, trace)
        self.holds = HoldStore()
        self.approvals = ApprovalQueue()

        sc = self.scenario
        for f in sc.flights.values():
            self.holds.register_flight(f.flight_id, f.seats_free)

        self.airport = AirportConnectionAgent(self.bus, sc.min_connection)
        self.airlines = {
            c: AirlineInventoryAgent(c, self.bus, sc.flights, self.holds, sc.airline_costs[c], opts.protocol.hold_ttl_seconds)
            for c in CARRIERS
        }
        if opts.failed_airline in self.airlines:
            self.airlines[opts.failed_airline].failed = True
        self.passengers = {p: PassengerCoalitionAgent(g, self.bus) for p, g in sc.groups.items()}
        self.verifier = ConstraintVerifier(sc.flights, sc.interline, sc.min_connection)
        self.coordinator = RecoveryExchangeCoordinator(
            self.bus,
            sc.flights,
            self.airlines,
            self.passengers,
            self.airport,
            self.verifier,
            self.holds,
            self.approvals,
            opts.weights,
            opts.protocol,
            original_carrier=sc.flights[sc.disrupted_flight].carrier,
        )

    # ------------------------------------------------------------------

    def cancel_flight(self, flight_id: str) -> list[str]:
        """Inject a cancellation. Returns the PNRs whose current plan used the flight."""
        f = self.scenario.flights[flight_id]
        f.cancelled = True
        affected = self.holds.release_flight(flight_id)
        self.holds.set_available(flight_id, 0)
        self.bus.publish(
            Message(
                type=MessageType.DISRUPTION_NOTICE,
                sender="simulator",
                payload={"flight_id": flight_id, "route": f"{f.origin}-{f.dest}", "dep": f.dep, "affected_pnrs": len(affected)},
            )
        )
        return affected

    def run(self) -> dict:
        self.status = "running"
        if self.db is not None:
            self.db.set_status(self.run_id, "running")
        try:
            metrics = self._run()
        except Exception as exc:
            self.status = "failed"
            self.bus.close()
            if self.db is not None:
                self.db.set_status(self.run_id, "failed", error=repr(exc))
            raise
        return metrics

    def persist(self) -> None:
        """Write final metrics, assignments and approvals to the results database."""
        if self.db is None:
            return
        sizes = {p: g.size for p, g in self.scenario.groups.items()}
        self.db.finish_run(self.run_id, self.metrics, [a.to_dict() for a in self.coordinator.assignments.values()], sizes)
        for req in self.approvals.list():
            self.db.save_approval(self.run_id, req.to_dict())

    def _run(self) -> dict:
        sc = self.scenario
        disrupted = sc.flights[sc.disrupted_flight]
        self.bus.publish(
            Message(
                type=MessageType.RUN_STARTED,
                sender="simulator",
                payload={"seed": sc.seed, "passengers": self.opts.passengers, "groups": len(sc.groups), "simulated": True},
            )
        )
        self.cancel_flight(disrupted.flight_id)
        self.coordinator.recover(list(sc.groups), not_before=disrupted.dep)

        if self.opts.second_disruption:
            used = Counter(
                fid
                for a in self.coordinator.assignments.values()
                if a.status == "rebooked" and a.itinerary
                for fid in a.itinerary.flight_ids
            )
            if used:
                target = used.most_common(1)[0][0]
                affected = self.cancel_flight(target)
                self.coordinator.invalidate(affected)
                self.coordinator.recover(affected, not_before=disrupted.dep)

        self.metrics = compute_metrics(
            sc.groups, self.coordinator.assignments, self.verifier.audit(self.coordinator.assignments, sc.groups), len(self.bus)
        )
        self.bus.publish(Message(type=MessageType.RUN_FINISHED, sender="simulator", payload=self.metrics))
        self.bus.close()
        if self.db is not None:
            self.persist()
        self.status = "finished"
        return self.metrics
