# Workflow

## Process flow of one recovery run

1. **Scenario.** `data/generator.py` builds a deterministic scenario from a seed: a flight network
   (synthetic, or real BTS flights with `--data-source bts`), synthetic passenger groups (PNRs) from the
   disrupted flight, private airline economics and the interline agreement graph. In weather mode, a share of
   the hub's departures is cancelled as well and tomorrow's flights are opened.
2. **Disruption.** The simulator cancels the flight (or every flight hit) and publishes `DISRUPTION_NOTICE` on
   the event bus.
3. **Call for capacity.** The coordinator enumerates candidate itineraries on the flight graph
   (direct and one-stop, checked against minimum connection times by the airport agent), keeps only
   carriers covered by an interline agreement, and sends `CALL_FOR_CAPACITY`.
4. **Offers.** Each airline agent answers from its own private inventory with partial
   `AIRLINE_OFFER`s (flight, seats, transfer price, hold time, version, and how many seats other carriers'
   passengers may use). An airline that keeps seats from partners says so in `PARTNER_REFUSAL`; one that owes
   partners seats under the reciprocity ledger must open them. The exchange checks every offer against the offer
   contract and the ledger.
5. **Bids.** Each passenger agent filters itineraries against its own constraints (deadline,
   overnight tolerance, refund preference) and sends a ranked `PASSENGER_BID` or a `REJECT`.
6. **Match and hold.** One CP-SAT assignment per round matches bids to offered seats, minimising the
   objective J(R) and never giving seats an airline kept for its own passengers to another carrier's
   passengers (weather mode uses strict priority triage instead). The coordinator sends `PROVISIONAL_MATCH`
   and places an atomic expiring `SEAT_HOLD` on every leg. A hold conflict is a seat race and is rejected.
7. **Verify.** The verifier runs `CONSTRAINT_CHECK`. Any violation releases the hold (`RELEASE`).
8. **Commit or escalate.** Valid plans are committed (`COMMIT`). Plans above the cost threshold are
   escalated to the human controller (`ESCALATION`), whose decision is logged (`HUMAN_DECISION`).
9. **Repeat.** Unresolved groups go into another round, up to the round limit; the rest are stranded with a
   reason (in weather mode they are waitlisted instead, and replanned on recovery flights when the weather
   clears). Groups stranded by a partner refusal get a second chance (`RENEGOTIATION`) once the refusing
   airline becomes more open.
10. **Second disruption (optional).** A rebooked flight is cancelled; only affected passengers are
    released and replanned.
11. **Metrics and storage.** Metrics are computed from the assignments. The run, its metrics,
    assignments and approval decisions are saved to the SQLite results database; every protocol
    message is in the JSONL trace.

## Implementation steps

| Dates | Work |
|---|---|
| 21–22 Nov | Problem formulation, data schema and metrics. BTS subset and flight graph. Scenario and PNR generators with deterministic replay. |
| 23 Nov | FIFO baseline and global optimisation oracle. Agents are not started until the central problem solves reliably. |
| 24–25 Nov | Airline, passenger and coordinator agents, atomic holds with expiry, interline matrix, connection checks and group constraints. |
| 26–27 Nov | Single-agent baseline, logging, retries, timeouts and failed-agent handling. Dashboard, second-disruption injection and human override. |
| 28–29 Nov | Benchmark matrix and ablations, tables and plots from stored results, documentation and demo video, clean-environment test. |
| 7 Dec (Phase 2) | Finale gaps: weather (Gap 2), partner refusal (Gap 3), direct and transit (Gap 5); passenger portal and replay; architecture, report and README; live demonstration. |

## Status

- [x] Boilerplate: package layout, event bus, JSONL trace, atomic holds, verifier, agents, coordinator
- [x] Synthetic scenario generator (toy network)
- [x] FIFO baseline
- [x] FastAPI backend with SSE event stream and approval queue
- [x] SQLite results database: runs, assignments, approvals, benchmark results (migrations, survives restarts)
- [x] JavaScript dashboard: scenario controls, live log, approval queue, benchmark page
- [x] BTS On-Time / O&D / OurAirports loaders wired into the generator (`--data-source bts`; `python main.py prepare-data`)
- [x] OR-Tools local optimiser inside airline agents (CP-SAT: seats to reveal and price level)
- [x] Passenger utility (delay, deadline slack, overnight, connections), accessibility checks, split proposals with consent
- [x] Airport agent: closures, curfews, transfer slot limits; class fairness in J(R); EU261 / US DOT policy rules
- [x] Ablation switches: negotiation off, passenger agents off (`agents/ablation.py`)
- [x] Global oracle, stale-data central optimiser, single-agent baseline (`baselines/`)
- [x] Group splitting with consent and human approval, called by the coordinator (`Assignment.parts`)
- [x] Federation mechanisms: optimal round matching, reserve seats released at a premium under scarcity, overnight
      compensation asked by passenger agents (`agents/`)
- [x] Fair comparison: public view of passengers for central planners, airlines-alone status quo baseline, hub-wide
      multi-carrier disruptions, market sales during negotiation, outages with failover, one sales rate for all
- [x] Metrics: inventory revealed, airline economics and interline balance, rule violations (verifier ablation),
      oracle solver status; scale scenarios (`--scale`)
- [x] Delayed and lost messages, timeouts, retries, failed and late-failing airline agents (`bus.py`, `coordinator.py`)
- [x] Seat loss during negotiation, multiple cancellations (`holds.py`, `simulation.py`)
- [x] Controller "modify plan" action (`human.py`, `coordinator.py`, `/api/runs/{id}/approvals/{id}/modify`)
- [x] Verifier: airport curfews and extra connection time for accessibility groups
- [x] CI runs `pytest` on every pull request; failed passenger agents, configurable priority, economy interline caps, trace download
- [x] Integrate every member's branch on `main` (PRs #1 to #10)
- [ ] Clean-environment test on a fresh clone
- [x] Benchmark matrix, ablations, paired bootstrap intervals, permutation tests, report tables and figures, dashboard views
- [x] Report with test runs and gap results ([REPORT.md](REPORT.md))
- [ ] Rerun the full benchmark (30 seeds) on the merged `main`
- [ ] Review the modelling assumptions listed in `docs/PROJECT_DETAILS.md` (sales rate, hidden share, reserve premium, weather settings)
- [x] Passenger self-service API and the Nexus Air portal with a rebooking chatbot (OpenRouter model or guided mode), voice input (PR #6)
- [x] Step-by-step recovery replay, private demand reports, offer contract (PR #7)
- [x] Gap 5: direct and transit alternatives, never more than one stop, safer connections, late first legs (PR #9)
- [x] Gap 2: weather mode with triage, waitlist, next-day flights and recovery flights (PR #8)
- [x] Gap 3: private partner policies, routing around refusals, reciprocity ledger, second chance, learning experiment (PR #10)
- [x] Architecture document with diagrams, report with test runs, contributions, README with screenshots
