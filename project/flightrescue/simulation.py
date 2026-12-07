"""Wires a scenario, the agents and the protocol together for one run."""

from __future__ import annotations

import dataclasses
import random
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field

from .agents import (
    AirlineInventoryAgent,
    AirportConnectionAgent,
    PassengerCoalitionAgent,
    RecoveryExchangeCoordinator,
)
from .agents.airline import PARTNER_POLICIES
from .bus import EventBus, NetworkModel
from .config import MARKET_SALES_PER_MINUTE, RUNS_DIR, ObjectiveWeights, ProtocolConfig
from .data.generator import (
    Scenario,
    add_weather_cancellations,
    apply_preferences,
    disrupted_flights,
    generate_scenario,
    recovery_start,
)
from .db import Database
from .evaluation.metrics import compute_metrics
from .holds import HoldStore
from .human import ApprovalQueue
from .messages import Message, MessageType
from .models import Flight
from .verifier import ConstraintVerifier


@dataclass
class RunOptions:
    seed: int = 42
    passengers: int = 90
    high_load: bool = False
    data_source: str = "synthetic"  # "bts": real BTS flights (see data/README.md)
    second_disruption: bool = False  # same as cancellations=2
    cancellations: int = 1  # flights cancelled in total: the original, then the busiest rebooked flights
    failed_airline: str | None = None
    failed_airline_round: int = 1  # negotiation round in which the airline stops answering (1 = from the start)
    failed_passenger_fraction: float = 0.0  # share of passenger agents that never answer
    seat_loss_events: int = 0  # busiest flights that lose inventory after round 1
    seat_loss_fraction: float = 0.5  # share of the booked rebooked seats that disappear on each such flight
    # Late first legs: after round 1, the flights carrying the most transit passengers on their first leg are
    # announced late by this many minutes. Connections that no longer meet the hub's minimum are replanned.
    inbound_delay_events: int = 0
    inbound_delay_minutes: int = 60
    preferences: str = "mixed"  # passenger flexibility: "mixed", "strict" or "flexible" (data/generator.py)
    hub_cancellations: int = 1  # flights of different carriers cancelled at once (a hub-wide disruption)
    # The coordinator is down for this long when the disruption hits; it fails over after
    # protocol.failover_minutes, while other customers buy seats at outage_sales_per_minute of capacity.
    outage_minutes: int = 0
    outage_sales_per_minute: float = MARKET_SALES_PER_MINUTE
    weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    protocol: ProtocolConfig = field(default_factory=ProtocolConfig)
    write_trace: bool = True
    # Unexpected weather (off at 0): this share of today's hub departures in `weather_window` (minutes) is
    # cancelled, tomorrow's flights are opened, and when the weather clears each carrier adds recovery flights.
    weather_cancel_share: float = 0.0
    weather_window: tuple[int, int] = (8 * 60, 20 * 60)
    weather_passengers_per_flight: int = 40  # passengers on each additional cancelled nonstop
    weather_clears_at: int = 22 * 60  # when airlines can add recovery flights
    recovery_flights_per_carrier: int = 1  # recovery flights each carrier adds when the weather clears
    # Gap 3: each airline's private partner policy, e.g. {"UA": "refuse", "WN": "own_first"} (default "accept").
    airline_policies: dict[str, str] = field(default_factory=dict)
    # Interline seat ledger from earlier disruptions: {"UA->AA": 40} = UA's passengers took 40 seats on AA, so UA
    # owes AA and may not refuse partner passengers until that is repaid.
    interline_ledger: dict[str, int] = field(default_factory=dict)


class Simulation:
    def __init__(self, opts: RunOptions, db: Database | None = None, source: str = "api") -> None:
        self.opts = opts
        self.run_id = uuid.uuid4().hex[:8]
        self.status = "created"
        self.metrics: dict = {}
        self.db = db
        self.scenario: Scenario = apply_preferences(
            generate_scenario(
                opts.seed, opts.passengers, opts.high_load, source=opts.data_source, hub_cancellations=opts.hub_cancellations
            ),
            opts.preferences,
        )
        self.weather = opts.weather_cancel_share > 0
        if self.weather:  # before holds, agents and the coordinator are built, so they all see the new schedule
            add_weather_cancellations(
                self.scenario, opts.weather_cancel_share, tuple(opts.weather_window), opts.weather_passengers_per_flight
            )
            apply_preferences(self.scenario, opts.preferences)  # the new groups get the same preference profile
            # Triage: when capacity collapses, seats go strictly in the coordinator's priority order (assisted
            # travellers, then hard deadlines, then larger groups) instead of the assignment that serves the most.
            opts.protocol = dataclasses.replace(opts.protocol, matching="greedy")
        trace = RUNS_DIR / f"{self.run_id}.jsonl" if opts.write_trace else None
        if db is not None:
            options = {k: v for k, v in asdict(opts).items() if k not in ("seed", "passengers", "write_trace")}
            db.create_run(self.run_id, opts.seed, opts.passengers, options, str(trace) if trace else None, source)
        net = NetworkModel(opts.protocol.message_loss_probability, opts.protocol.message_delay_seconds, opts.seed)
        self.bus = EventBus(self.run_id, trace, net)
        self.holds = HoldStore()
        self.approvals = ApprovalQueue()

        sc = self.scenario
        for f in sc.flights.values():
            self.holds.register_flight(f.flight_id, f.seats_free)
        for carrier, policy in opts.airline_policies.items():  # written into the airline's own private costs
            if policy not in PARTNER_POLICIES:
                raise ValueError(f"unknown partner policy {policy!r} for {carrier}; use one of {PARTNER_POLICIES}")
            if carrier in sc.airline_costs:
                sc.airline_costs[carrier]["partner_policy"] = policy

        self.airport = AirportConnectionAgent(self.bus, sc.min_connection)
        self.airlines = {
            c: AirlineInventoryAgent(c, self.bus, sc.flights, self.holds, sc.airline_costs[c], opts.protocol.hold_ttl_seconds)
            for c in sc.airline_costs  # the carriers of this scenario
        }
        if opts.failed_airline in self.airlines and opts.failed_airline_round <= 1:
            self.airlines[opts.failed_airline].failed = True
        self.passengers = {p: PassengerCoalitionAgent(g, self.bus, schedule=sc.flights) for p, g in sc.groups.items()}
        if opts.failed_passenger_fraction > 0:
            pnrs = sorted(self.passengers)
            k = round(len(pnrs) * min(1.0, opts.failed_passenger_fraction))
            for pnr in random.Random(opts.seed + 1).sample(pnrs, k):
                self.passengers[pnr].failed = True
        self.verifier = ConstraintVerifier(sc.flights, sc.interline, sc.min_connection, curfews=self.airport.curfews)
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
        for key, n in opts.interline_ledger.items():
            a, sep, b = key.partition("->")
            if not sep or not a or not b or a == b or int(n) < 0:
                raise ValueError(f"bad ledger entry {key!r}={n!r}; use 'UA->AA': seats")
        self.coordinator.prior_ledger = {k: int(n) for k, n in opts.interline_ledger.items()}
        self.coordinator.on_round_start = self._round_start
        self.coordinator.on_round_end = self._round_end
        self._seat_loss_done = False
        self._delays_done = False
        self.passengers_misconnected = 0  # passengers whose booked connection a late first flight broke
        self.seats_sold_to_market = 0  # free seats other customers bought during the negotiation
        self.recovery_flights: list[str] = []  # flights the airlines added once the weather cleared

    # ------------------------------------------------------------------

    def cancel_flight(self, flight_id: str, cause: str | None = None) -> list[str]:
        """Inject a cancellation. Returns the PNRs whose current plan used the flight.
        `cause` (e.g. "weather", an extraordinary circumstance) is added to the notice when given."""
        f = self.scenario.flights[flight_id]
        f.cancelled = True
        affected = self.holds.release_flight(flight_id)
        self.holds.set_available(flight_id, 0)
        payload = {"flight_id": flight_id, "route": f"{f.origin}-{f.dest}", "dep": f.dep, "affected_pnrs": len(affected)}
        if cause:
            payload["cause"] = cause
        self.bus.publish(Message(type=MessageType.DISRUPTION_NOTICE, sender="simulator", payload=payload))
        return affected

    RECOVERY_FLIGHT_CAPACITY = 180

    def _weather_clears(self) -> None:
        """The weather clears: each carrier adds recovery flights on the disrupted route, and the exchange asks for
        capacity again for the waitlisted passengers only. Everyone else keeps their plan."""
        sc, o = self.scenario, self.opts
        first = sc.flights[sc.disrupted_flight]
        added = []
        for carrier in sorted(self.airlines):
            for k in range(o.recovery_flights_per_carrier):
                dep = o.weather_clears_at + 30 * k
                f = Flight(
                    f"{carrier}9{k:02d}R", carrier, first.origin, first.dest, dep, dep + first.arr - first.dep,
                    self.RECOVERY_FLIGHT_CAPACITY, 0,
                )
                if f.flight_id in sc.flights:
                    continue
                sc.flights[f.flight_id] = f  # the coordinator, verifier and passenger agents share this schedule
                self.holds.register_flight(f.flight_id, f.seats_free)
                self.airlines[carrier].add_flight(f)
                self.recovery_flights.append(f.flight_id)
                added.append({"flight_id": f.flight_id, "carrier": carrier, "route": f"{f.origin}-{f.dest}", "dep": f.dep, "seats": f.seats_free})
        waiting = [p for p, a in self.coordinator.assignments.items() if a.status == "waitlisted"]
        self.bus.publish(
            Message(
                type=MessageType.CAPACITY_ADDED,
                sender="simulator",
                payload={"cause": "weather cleared", "at": o.weather_clears_at, "flights": added, "waitlisted_pnrs": len(waiting)},
            )
        )
        if waiting:
            self.coordinator.invalidate(waiting)
            self.coordinator.recover(waiting, not_before=o.weather_clears_at, waitlist=True)

    def _round_start(self, round_no: int) -> None:
        o = self.opts
        if o.failed_airline in self.airlines and o.failed_airline_round > 1 and round_no == o.failed_airline_round:
            self.airlines[o.failed_airline].failed = True  # goes silent in the middle of the negotiation

    def _outage(self) -> int:
        """The coordinator is down when the disruption hits; another party takes over after the failover time.
        Returns the minutes lost. Other customers buy free seats meanwhile (same draw as the central outage)."""
        from .evaluation.stress import market_sales

        lost = int(min(self.opts.outage_minutes, self.opts.protocol.failover_minutes))
        self.bus.publish(
            Message(
                type=MessageType.AGENT_FAILURE,
                sender="simulator",
                payload={"agent": "coordinator", "round": 0, "reason": f"exchange down; failover after {lost} min"},
            )
        )
        sold = market_sales(self.scenario, lost, self.opts.outage_sales_per_minute, random.Random(self.opts.seed * 613 + 5))
        for fid, n in sold.items():
            n = min(n, self.holds.free_seats(fid))
            if n > 0:
                self.holds.lose_seats(fid, n)
                self.seats_sold_to_market += n
        return lost

    def _market_sales(self, round_no: int) -> None:
        """Other customers buy free seats while the round ran (ProtocolConfig.background_sales_per_minute).
        Each flight sells a random number of its unheld free seats, on average rate x capacity x round length.
        Holds and bookings are never taken: that is what holding seats during a negotiation buys."""
        rate = self.opts.protocol.background_sales_per_minute
        if rate <= 0:
            return
        rng = random.Random(self.opts.seed * 7907 + 31 * round_no + len(self.bus))
        minutes = self.opts.protocol.round_minutes
        for fid in sorted(self.scenario.flights):
            f = self.scenario.flights[fid]
            if f.cancelled:
                continue
            want = rng.randint(0, 2 * round(rate * f.capacity * minutes))
            sold = min(want, self.holds.free_seats(fid))
            if sold > 0:
                self.holds.lose_seats(fid, sold)  # never bumps: only free seats are sold
                self.seats_sold_to_market += sold

    def _round_end(self, round_no: int) -> list[str]:
        """Other customers' sales after every round; seat loss and late first legs once, after the first round."""
        self._market_sales(round_no)
        if round_no != 1:
            return []
        lost = self._seat_loss()
        return lost + [p for p in self._inbound_delays() if p not in lost]

    def _inbound_delays(self) -> list[str]:
        """Delay the first legs carrying the most transit passengers. A booking whose connection still meets the
        hub's minimum connection time (plus the assisted-travel buffer) is kept; a direct or final-leg booking just
        arrives later; a broken connection gives its seats back and the group is replanned. Returns those PNRs."""
        if self._delays_done or self.opts.inbound_delay_events <= 0:
            return []
        self._delays_done = True
        sc = self.scenario
        late = self.opts.inbound_delay_minutes
        missed: list[str] = []
        delayed: set[str] = set()
        for _ in range(self.opts.inbound_delay_events):
            load = Counter()
            for pnr, a in self.coordinator.assignments.items():
                if a.status in ("rebooked", "pending_approval") and a.itinerary and len(a.itinerary.flight_ids) > 1:
                    first = a.itinerary.flight_ids[0]
                    if first not in delayed and pnr not in missed:
                        load[first] += sc.groups[pnr].size
            if not load:
                break
            fid = load.most_common(1)[0][0]
            delayed.add(fid)
            f = sc.flights[fid]
            f.dep += late
            f.arr += late
            kept = broken = 0
            for pnr, a in self.coordinator.assignments.items():
                if a.status not in ("rebooked", "pending_approval") or not a.itinerary or pnr in missed:
                    continue
                if fid not in a.itinerary.flight_ids:
                    continue
                g = sc.groups[pnr]
                legs = [sc.flights[x] for x in a.itinerary.flight_ids]
                buffer = self.verifier.accessibility_buffer if g.accessibility else 0
                connects = all(b.dep - x.arr >= self.airport.mct(x.dest) + buffer for x, b in zip(legs, legs[1:]))
                if connects and (g.deadline is None or legs[-1].arr <= g.deadline):
                    a.itinerary.arrival = legs[-1].arr  # later only if the delayed flight is the last leg
                    a.delay_minutes = max(0, a.itinerary.arrival - g.scheduled_arrival)
                    kept += len(legs) > 1
                else:  # a broken connection, or a later arrival that now misses the group's deadline
                    missed.append(pnr)
                    if not connects:
                        broken += 1
                        self.passengers_misconnected += g.size
            self.bus.publish(
                Message(
                    type=MessageType.FLIGHT_DELAYED,
                    sender="simulator",
                    payload={
                        "flight_id": fid,
                        "route": f"{f.origin}-{f.dest}",
                        "minutes": late,
                        "missed_connections": broken,
                        "connections_kept": kept,
                    },
                )
            )
        return missed

    def _seat_loss(self) -> list[str]:
        if self._seat_loss_done or self.opts.seat_loss_events <= 0:
            return []
        self._seat_loss_done = True
        bumped: list[str] = []
        hit: set[str] = set()
        for _ in range(self.opts.seat_loss_events):
            load = Counter()
            for pnr, a in self.coordinator.assignments.items():
                if a.status in ("rebooked", "pending_approval") and a.itinerary and pnr not in bumped:
                    for fid in a.itinerary.flight_ids:
                        if fid not in hit:
                            load[fid] += self.scenario.groups[pnr].size
            if not load:
                break
            fid, booked = load.most_common(1)[0]
            hit.add(fid)
            lost = self.holds.free_seats(fid) + max(1, int(booked * self.opts.seat_loss_fraction))
            self.scenario.flights[fid].capacity -= lost
            affected = self.holds.lose_seats(fid, lost)
            bumped += [p for p in affected if p not in bumped]
            self.bus.publish(
                Message(
                    type=MessageType.SEAT_LOSS,
                    sender="simulator",
                    payload={"flight_id": fid, "seats_lost": lost, "affected_pnrs": len(affected)},
                )
            )
        return bumped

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

    def _compute_metrics(self) -> dict:
        sc = self.scenario
        metrics = compute_metrics(
            sc.groups,
            self.coordinator.assignments,
            self.verifier.audit(self.coordinator.assignments, sc.groups),
            len(self.bus),
            flights=sc.flights,
            min_connection=sc.min_connection,
            recovery_flights=set(self.recovery_flights),
        ) | {"passengers_misconnected": self.passengers_misconnected}
        metrics["weather_flights_cancelled"] = len(disrupted_flights(sc)) if self.weather else 0
        metrics.setdefault("voucher_passengers", self.coordinator.vouchers_paid()[0])
        metrics.update(self._refusal_metrics())
        return metrics

    def _refusal_metrics(self) -> dict:
        """Gap 3: what airlines' partner refusals cost, and how reciprocity was enforced."""
        c, groups = self.coordinator, self.scenario.groups
        return {
            "partner_seats_withheld": sum(a.partner_seats_withheld for a in self.airlines.values()),
            "passengers_blocked_by_refusal": sum(groups[p].size for p, kept in c.partner_blocked.items() if kept),
            "passengers_stranded_by_refusal": sum(
                groups[p].size
                for p, a in c.assignments.items()
                if a.status == "stranded" and a.note.startswith("partner refused")
            ),
            "offers_breaking_reciprocity": c.offers_breaking_reciprocity,
            "passengers_second_chance": sum(groups[p].size for p in c.second_chance_pnrs),
            # of those, groups that now have a plan (booked, or waiting for the controller)
            "passengers_rescued_second_chance": sum(
                groups[p].size
                for p in c.second_chance_pnrs
                if c.assignments.get(p) is not None and c.assignments[p].status in ("rebooked", "pending_approval")
            ),
        }

    def set_airline_policy(self, carrier: str, policy: str) -> list[str]:
        """An airline changes its own partner policy during a live run (it decides, in its private costs). Groups
        it refused get a second chance at once. Returns the PNRs renegotiated."""
        if policy not in PARTNER_POLICIES:
            raise ValueError(f"unknown partner policy {policy!r}; use one of {PARTNER_POLICIES}")
        if carrier not in self.airlines:
            raise ValueError(f"unknown airline {carrier!r}")
        self.scenario.airline_costs[carrier]["partner_policy"] = policy
        retried = self.coordinator.second_chance()
        self.refresh_results()
        return retried

    def resolve_approvals(self, approve: bool = True, controller: str = "simulated-controller") -> int:
        """Decide every pending approval request, as a controller would, then recompute the metrics.

        A batch run has no human to answer, so escalated plans would stay "pending" and count as
        unrecovered. The benchmark calls this with approve=True. Returns the number decided.
        """
        decided = 0
        for _ in range(4):  # approvals can change the interline ledger and give refused groups a second chance
            pending = self.approvals.list("pending")
            if not pending:
                break
            decided += sum(self.coordinator.decide(req.approval_id, approve, controller, "automatic decision") for req in pending)
            if self.status == "finished":
                self.coordinator.second_chance()
        if decided:
            self.refresh_results()
        return decided

    def refresh_results(self) -> None:
        """After a controller decision on a finished run: recompute the metrics and store them with the
        assignments, so the run history shows the outcome after the decision, not before it."""
        if self.status != "finished":
            return  # a running simulation computes its metrics when it ends
        self.coordinator.second_chance()  # a decision may have made a refusing airline owe partners seats
        self.metrics = self._compute_metrics()
        self.persist()

    def _run(self) -> dict:
        sc = self.scenario
        payload = {"seed": sc.seed, "passengers": self.opts.passengers, "groups": len(sc.groups), "simulated": True}
        # Everyone to recover, including the passengers of extra flights cancelled at the hub or by weather
        payload["passengers_total"] = sum(g.size for g in sc.groups.values())
        if self.weather:
            payload["weather"] = {
                **sc.meta["weather"],
                "matching": self.opts.protocol.matching,
                "triage": "weather mode: seats go in priority order (assisted, then deadlines, then larger groups)",
            }
        self.bus.publish(Message(type=MessageType.RUN_STARTED, sender="simulator", payload=payload))
        for fid in disrupted_flights(sc):  # one flight, or several carriers' flights in a hub-wide disruption
            self.cancel_flight(fid, cause="weather" if self.weather else None)
        start = recovery_start(sc)
        if self.opts.outage_minutes > 0:
            start += self._outage()
        self.coordinator.recover(list(sc.groups), not_before=start, waitlist=self.weather)

        for _ in range(max(self.opts.cancellations, 2 if self.opts.second_disruption else 1) - 1):
            used = Counter(
                fid
                for a in self.coordinator.assignments.values()
                if a.status == "rebooked" and a.itinerary
                for fid in a.itinerary.flight_ids
            )
            if not used:
                break
            affected = self.cancel_flight(used.most_common(1)[0][0])
            self.coordinator.invalidate(affected)
            self.coordinator.recover(affected, not_before=start, waitlist=self.weather)

        if self.weather:
            self._weather_clears()
        self.coordinator.second_chance()  # later rounds may have made a refusing airline owe partners seats

        self.metrics = self._compute_metrics()
        self.bus.publish(
            Message(
                type=MessageType.RUN_FINISHED,
                sender="simulator",
                payload={**self.metrics, "interline_ledger": self.coordinator.ledger()},
            )
        )
        self.bus.close()
        if self.db is not None:
            self.persist()
        self.status = "finished"
        return self.metrics
