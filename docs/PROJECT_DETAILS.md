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
- Replanning after a second disruption that touches only affected passengers.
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
| POST | `/api/runs` | Start a run (seed, passengers, high load, second disruption, failed airline, weights) |
| GET | `/api/runs` | Run history (from the database) |
| GET | `/api/runs/{id}` | Status, metrics and assignments (live, or from the database) |
| DELETE | `/api/runs/{id}` | Delete a stored run |
| GET | `/api/runs/{id}/events` | Server-Sent Events stream of protocol messages |
| GET | `/api/runs/{id}/approvals` | Human approval queue |
| POST | `/api/runs/{id}/approvals/{approval_id}` | Approve or reject |
| GET | `/api/benchmark` | Quick benchmark over a few seeds (stored) |
| GET | `/api/benchmark/latest` | Most recent stored benchmark |

## Third-party libraries, data and AI tools

All third-party resources used in the project are listed here, as the submission guidelines require.

**Python:** FastAPI, Uvicorn, Pydantic, python-dotenv, NetworkX, Google OR-Tools, NumPy, pandas, SciPy, pytest, HTTPX.

**JavaScript:** React, React DOM, Vite, @vitejs/plugin-react, Plotly.js.

**Data:** BTS On-Time Performance, BTS Origin and Destination Survey (DB1B/DB1C), OurAirports open data.

**AI models and services:** none in the running system yet. *(List any LLM used for policy interpretation or explanations here.)*

**AI coding assistants:** Claude Code (Anthropic) was used to draft the proposal formatting and the initial project boilerplate.

## Limitations and ethics

- Inventories, agreements and passenger attributes are synthetic; results describe simulated behaviour only.
- The system gives recommendations and policy checks. It is not a legal compliance tool or a booking authority.
- Priority rules can produce unfair outcomes; priority is configurable and the gap between classes is measured.
- Only synthetic identifiers are used. No names, contact details, passport numbers or payment data.
- No credentials are committed; secrets are read from `.env` only.
- Approval decisions need the live seat holds, so they can only be made while the run is in the server
  process that started it. After a restart, stored approvals are read-only.
