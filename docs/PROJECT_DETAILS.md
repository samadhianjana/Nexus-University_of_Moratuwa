# Project details

## Objectives

- Rebook disrupted passengers across independently owned inventories without requiring any party to
  reveal its full internal state.
- Maintain zero hard-constraint violations: no double-booked seats, no missed minimum connection
  times and no split of groups marked as inseparable.
- Determine, with statistical evidence, when federated coordination outperforms centralised
  optimisation and when it does not.
- Keep a human in control of costly and policy-sensitive decisions, with a complete audit trail.

## Features

- Contract-Net style protocol: `DISRUPTION_NOTICE`, `CALL_FOR_CAPACITY`, `AIRLINE_OFFER`,
  `PASSENGER_BID` / `REJECT`, `PROVISIONAL_MATCH`, `SEAT_HOLD`, `CONSTRAINT_CHECK`, `COMMIT` / `RELEASE`.
- Atomic seat holds with expiry (default 45 s), so two groups cannot claim the same last seats.
- Interline agreement graph (full, economy only, none). Fictional, generated for the simulation.
- Jurisdiction policy module (EU261, US DOT action sets) giving recommendations, not legal rulings.
- Replanning after a second disruption that touches only affected passengers, and after several
  cancellations in one run.
- Unreliable network and failures: lost and delayed messages, timeouts, retries, and airline or
  passenger agents that stop answering (from the start or mid-negotiation). A failed agent is declared
  after its retries and only probed once per round afterwards. Everything is seeded and repeatable.
- Inventory changes during negotiation: a flight can lose seats after round 1; the most recent holds are
  released and those passengers are replanned.
- Human controller can approve, reject or modify an escalated plan; a modified plan goes through the same
  hold and constraint checks.
- Verifier rules: seats, connection times, interline permission, deadlines, airport curfews and extra
  connection time for passengers needing assistance.
- Configurable seat-priority order and optional volume and price caps for "economy" interline partners.
- Dashboard: live event stream, objective weight presets, human approval queue, benchmark page.

## Agents

| Agent | Module | Private state | Decides |
|---|---|---|---|
| Airline Inventory Agent (one per carrier) | `agents/airline.py` | Seat inventory, cost model, commercial rules | Which requests to accept and at what simulated transfer price |
| Passenger Coalition Agent (one per PNR) | `agents/passenger.py` | Party size, deadline, accessibility, keep-together, refund preference, delay cost | Accepts or rejects offers by passenger benefit |
| Airport and Connection Agent | `agents/airport.py` | Minimum connection times, curfews, closures | Whether a connection is valid |
| Recovery Exchange Coordinator | `agents/coordinator.py` | None (protocol only) | Runs rounds, ranks plans by J(R), issues holds, escalates |
| Constraint and Safety Verifier | `verifier.py` | None | Deterministic hard-constraint checks |
| Human OCC Controller | `human.py`, dashboard | None | Approves, rejects or modifies escalated plans |

Objective: J(R) = λ1·N_stranded + λ2·ΣDelay + λ3·Cost + λ4·FairnessPenalty + λ5·GroupSplit + λ6·ConnectionRisk
(`objective.py`, weights in `config.py`).

### Agent decision logic

**Airline Inventory Agent** (`agents/airline.py`). Each call for capacity is answered by a small local
OR-Tools CP-SAT model built only from the carrier's private data:

- Variables: seats revealed per requested flight, and one price level per flight (1.0, 1.1, 1.2 or 1.3 × the
  carrier's base transfer price).
- Limits: never more than requested, never more than free seats minus the carrier's reserve, at most 90% of a
  flight's free seats, and at most 85% of the free seats across all requested flights in one call. The
  exchange therefore never sees the full inventory.
- Objective: maximise expected margin, seats × (price × acceptance − displacement cost). Acceptance falls with
  price on emptier flights; displacement cost (the value of keeping a seat for the airline's own sales) grows
  with the load factor. As a result, scarce seats are quoted higher and the seat budget goes first to flights
  with spare room.
- The solver runs single-threaded, so the same seed always gives the same offers. If it ever gives no answer,
  a greedy rule is used instead.
- Price levels are capped at 1.3×. With up to 1.5×, more family bookings crossed the controller's cost
  threshold, and under high load (250 passengers, seeds 0–9) recovery fell from 61.7% to 55.3%.

**Passenger Coalition Agent** (`agents/passenger.py`).

- Hard rejections: the deadline, overnight arrival when not accepted, and for assisted travellers more than
  one connection or less than 90 minutes to connect (checked when the public timetable is given).
- Utility: delay × the group's own cost per minute, a penalty for less than 60 minutes of slack before a
  deadline, a penalty for a night away, and a cost per connection. That cost is 4× higher for assisted
  travellers and 1.5× higher for elite travellers.
- Group splitting: `propose_split` offers to spread a group across itineraries only when no single itinerary
  fits it. This needs the group's consent (`keep_together` is false), never applies to an assisted group, and
  always needs controller approval.

**Airport and Connection Agent** (`agents/airport.py`).

- Minimum connection times, airport closures, curfews (they may wrap midnight) and hours with no spare
  transfer slots.
- `connection_ok` applies all of these while candidate itineraries are built, so bad connections are dropped
  before any seats are held. `itinerary_ok` also checks direct flights.
- The curfew table is shared with the verifier.

**Objective** (`objective.py`).

- Per itinerary: delay, cost and connection risk. An assisted connection counts as twice the risk.
- `class_fairness` reports mean delay and the stranded share per priority class. Stranded passengers count
  with the worst delay in the run.
- The fairness term of J(R) is the delay Gini plus the relative delay gap and the stranded-share gap between
  classes.

**Policy** (`policy.py`). Simplified, non-binding recommendations after a cancellation:

- EU261: reimbursement or rerouting; meals at 2 h, 3 h or 4 h by distance band; a hotel when an overnight
  stay is needed; compensation reported as "may apply" by band, unless the cause was extraordinary or
  notice was given 14 or more days ahead.
- US DOT: automatic refund if rebooking is declined; partner rerouting only where agreed; care only for
  delays the airline controls (meals at 3 h, hotel overnight).
- No money amounts are calculated.

**Ablation switches** (`agents/ablation.py`). Call `apply_ablations(sim, negotiation=..., passenger_agents=...)`
after building a `Simulation` and before `run()`:

- `negotiation=False`: airlines post all free seats at the base price, with no optimisation.
- `passenger_agents=False`: no passenger preferences. Every offered itinerary is accepted, ranked by arrival
  time, and nobody takes a refund. The verifier still enforces hard limits.

## Technical stack

| Component | Choice |
|---|---|
| Backend and agents | Python 3.11+, FastAPI, lightweight agent classes |
| Simulation and graph | Custom event loop, NetworkX |
| Optimisation | Google OR-Tools (CP-SAT, min-cost flow) |
| State and concurrency | SQLite transactions for atomic holds (in memory, per run) |
| Results database | SQLite file (`runs/flightrescue.db`): runs, assignments, approvals, benchmark results |
| Interface | JavaScript: React (Vite) with Plotly.js, served by FastAPI |
| Live updates | Server-Sent Events |
| Logging | Structured JSONL traces in `project/runs/` |
| Data | BTS On-Time Performance, BTS O&D Survey, OurAirports, synthetic generator |

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| GET | `/api/weights/presets` | Objective weight presets |
| POST | `/api/runs` | Start a run (seed, passengers, high load, cancellations, seat loss, failed airline or passengers, message loss and delay, priority, economy caps, weights) |
| GET | `/api/runs` | Run history (from the database) |
| GET | `/api/runs/{id}` | Status, metrics and assignments (live, or from the database) |
| DELETE | `/api/runs/{id}` | Delete a stored run |
| GET | `/api/runs/{id}/events` | Server-Sent Events stream of protocol messages |
| GET | `/api/runs/{id}/approvals` | Human approval queue |
| POST | `/api/runs/{id}/approvals/{approval_id}` | Approve or reject |
| POST | `/api/runs/{id}/approvals/{approval_id}/modify` | Replace the proposed plan with the controller's own flights (checked and committed, or refused with the reason) |
| GET | `/api/runs/{id}/trace` | Download the run's full message log as JSON Lines |
| GET | `/api/benchmark` | Quick benchmark over a few seeds (stored) |
| GET | `/api/benchmark/latest` | Most recent stored benchmark |

## Third-party libraries, data and AI tools

All third-party resources used in the project are listed here, as the submission guidelines require.

**Python:** FastAPI, Uvicorn, Pydantic, python-dotenv, NetworkX, Google OR-Tools, NumPy, pandas, SciPy, pytest, HTTPX.

**JavaScript:** React, React DOM, Vite, @vitejs/plugin-react, Plotly.js.

**Data:** BTS On-Time Performance, BTS Origin and Destination Survey (DB1B/DB1C), OurAirports open data.

**AI models and services:** none in the running system yet. *(List any LLM used for policy interpretation or explanations here.)*

**AI coding assistants:** Claude Code (Anthropic) was used to draft the proposal formatting and the initial project boilerplate, and to help write the protocol resilience features (timeouts, retries, seat loss, controller modify) and their tests, and to help write the agent decision logic (airline CP-SAT model,
passenger utility and group splitting, airport constraints, class fairness, policy rules, ablation switches)
and its tests.

## Limitations and ethics

- Inventories, agreements and passenger attributes are synthetic; results describe simulated behaviour only.
- The system gives recommendations and policy checks. It is not a legal compliance tool or a booking authority.
- Priority rules can produce unfair outcomes; priority is configurable and the gap between classes is measured.
- Only synthetic identifiers are used. No names, contact details, passport numbers or payment data.
- No credentials are committed; secrets are read from `.env` only.
- Message delay and loss are simulated (logical time, seeded), not measured on a real network.
- Economy interline caps and the accessibility connection buffer are simple modelling assumptions, not
  airline rules. Curfews are enforced only once an airport has one set.
- A passenger agent that never answers leaves its group stranded; there is no fallback contact channel.
- Approval decisions need the live seat holds, so they can only be made while the run is in the server
  process that started it. After a restart, stored approvals are read-only.
