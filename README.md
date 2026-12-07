<div align="center">

<img src="docs/images/logo.png" alt="FlightRescue" width="420">

### A federated multi-agent exchange that rebooks disrupted airline passengers across competing airlines, without any airline revealing its inventory

[![tests](https://github.com/samadhianjana/Nexus-University_of_Moratuwa/actions/workflows/tests.yml/badge.svg)](https://github.com/samadhianjana/Nexus-University_of_Moratuwa/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20SSE-009688?logo=fastapi&logoColor=white)
![OR-Tools](https://img.shields.io/badge/OR--Tools-CP--SAT-4285F4?logo=google&logoColor=white)
![React](https://img.shields.io/badge/React-Vite%20%2B%20Plotly-61DAFB?logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/pytest-272%20passing-2ea44f)
![Simulation only](https://img.shields.io/badge/data-synthetic%20%2F%20public%20only-lightgrey)

**Team Nexus · University of Moratuwa**

[How it works](#how-it-works) · [Finale gaps](#finale-gaps) · [Results](#results) · [Screenshots](#screenshots) · [Quick start](#quick-start) · [Docs](#documentation) · [Team](#team)

</div>

---

<img src="docs/images/dashboard-live.png" alt="The operations console replaying a recovery step by step: outcome cards, the message sequence between agents, and the cabin of the cancelled flight coloured by each passenger's outcome" width="100%">

When a flight is cancelled, its passengers need seats that belong to other airlines. Each airline guards its
inventory, prices and passenger list, so today nobody coordinates across them. **FlightRescue Exchange** lets
independent **airline, passenger and airport agents** negotiate temporary seat commitments through a neutral
exchange. Every plan is secured with an **atomic expiring hold**, checked by a **deterministic verifier**, and
escalated to a **human controller** when it is costly or unusual.

> **Simulation only.** No live inventory, PNR, GDS or personal data is used. Flights come from a seeded
> generator or public BTS data; seats, passengers, airline economics and interline agreements are synthetic.

## Highlights

| | |
|---|---|
| 🤝 **Federated, not central** | Airlines reveal partial, priced offers chosen by their own CP-SAT model, never their inventory |
| 🧠 **Real agents** | Each passenger group ranks options by its own private utility; airports enforce connection times, curfews and slots |
| 🔒 **Five safety layers** | Airline guard → exchange offer contract → atomic hold → verifier → human controller. **0 rule violations** in every run |
| 🌩️ **Weather mode** | Most of a hub's flights cancelled at once: triage, waitlist, tomorrow's flights, recovery flights |
| ✈️ **Partner refusal** | Airlines may refuse each other's passengers; a reciprocity ledger and a second chance mitigate it |
| 🛫 **Direct or transit** | Direct flights and one-stop transit, never more; passengers can ask for direct only |
| 💬 **Passenger portal** | A fictional airline site with a rebooking chatbot (LLM optional) that goes through the same checks |
| 📊 **Evidence** | Benchmark against FIFO, a single planner, airlines alone, a stale-data planner and a full-information oracle, with paired 95% intervals and p-values (`python main.py benchmark`) |

## How it works

```mermaid
flowchart LR
    D([Flight cancelled]) --> X[Exchange coordinator]
    X -- "CALL_FOR_CAPACITY" --> A[Airline agents<br/>private inventory,<br/>CP-SAT offers]
    A -- "partial offers" --> X
    X -- "options" --> P[Passenger agents<br/>private preferences]
    P -- "ranked bids" --> X
    X -- "CP-SAT match" --> H[Atomic seat hold]
    H --> V{Verifier}
    V -- pass --> C{Costly or<br/>split?}
    C -- no --> B([Booked])
    C -- yes --> O[Human controller] --> B
    V -- fail --> X
```

One recovery runs in rounds of the Contract-Net protocol: the exchange calls for capacity, airlines answer with
partial offers, passenger agents bid, one CP-SAT assignment matches bids to offered seats, and each plan is held,
verified and committed or escalated. Every message is typed, streamed live to the dashboard and written to a
replayable trace. The exchange itself holds **no private state**.

➡️ Full diagrams: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

| Agent | Private state | Decides |
|---|---|---|
| **Airline** (one per carrier) | Inventory, reserve, cost model, partner policy | Seats to reveal and the price (OR-Tools CP-SAT) |
| **Passenger group** (one per booking) | Deadline, delay cost, overnight, refund wish, direct-only wish, assistance | Which itineraries are acceptable, in what order |
| **Airport** | Connection times, curfews, closures, slots | Whether a connection is valid |
| **Coordinator** | None | Rounds, matching, holds, escalation, waitlist, second chance |
| **Verifier** | None | Hard rules, deterministically |
| **Human controller** | None | Approve, reject or modify escalated plans |

## Finale gaps

At the finale (7 Dec 2026) the judges set gaps for the system to cover. These are built into the same protocol:

| Gap | What was built | Try it |
|---|---|---|
| **2 · Weather cancels almost all flights** | Mass cancellation at the hub, tomorrow's schedule opened, priority triage, waitlist instead of stranding, recovery flights when the weather clears | `simulate --weather 0.9` |
| **3 · An airline refuses partner passengers** | Private partner policy (`accept`, `own_first`, `refuse`), routing around refusals, a netted reciprocity ledger enforced by the exchange, a second chance for refused groups, a policy-learning experiment | `simulate --airline-policy UA=refuse --ledger "UA->AA=40"` |
| **5 · Direct vs transit alternatives** | Direct and one-stop only (a verifier rule), safer connections preferred, late first legs replanned, direct-only on request, every booking labelled | `simulate --max-connections 0` |

<table>
<tr>
<td width="50%"><img src="docs/images/gap2-weather.png" alt="Weather run: 28 flights cancelled, 490 passengers, 90% recovered, 6 waitlisted, the cabin of every cancelled flight"><br><sub><b>Gap 2.</b> Weather cancels 28 flights at once: 490 passengers, 0 stranded, 6 waitlisted for recovery flights.</sub></td>
<td width="50%"><img src="docs/images/gap3-refusal.png" alt="Partner refusal run: UA keeps 15 flights from partners, 106 passengers stranded with the reason partner refused"><br><sub><b>Gap 3.</b> UA refuses partner passengers; the replay shows the refusal and who it stranded.</sub></td>
</tr>
</table>

Details: [Unexpected weather](docs/PROJECT_DETAILS.md#unexpected-weather) ·
[Airline partner refusal](docs/PROJECT_DETAILS.md#airline-partner-refusal) ·
[Direct and transit alternatives](docs/PROJECT_DETAILS.md#direct-and-transit-alternatives)

## Results

| | Result |
|---|---|
| ✅ **Tests** | 272 passing |
| 🛡️ **Safety** | 0 rule violations in every run, including weather, refusal and direct-only all switched on together |
| 🌩️ **Weather (seed 42)** | 28 flights cancelled, 490 passengers: 0 stranded, 262 rebooked on tomorrow's flights, 6 waitlisted |
| ✈️ **Partner refusal (5 seeds)** | UA refusing cuts recovery from 73.2% to 39.6%; a 40-seat debt in the ledger brings it back to 56.7% |
| 🔁 **Second chance** | UA changes its mind: 10 of 10 refused passengers rescued, 57.78% → 68.89% |
| 🛫 **Direct vs transit** | Allowing one stop recovers up to 45 points more than direct only, with up to two hours less delay |

<img src="docs/images/refusal-study.png" alt="Partner refusal at 250 passengers and high load: recovered % and partner surplus for four policies" width="100%">

All numbers come from stored runs; the runs, the commands and more results are in [docs/REPORT.md](docs/REPORT.md).

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/images/dashboard-approvals.png" alt="Controller approvals: escalated plans with approve, reject and modify"><br><sub><b>Controller approvals.</b> Costly plans and group splits wait for a person, who can approve, reject or replace the plan.</sub></td>
<td width="50%"><img src="docs/images/gap3-refusal-log.png" alt="Message log filtered to PARTNER_REFUSAL messages from airline UA"><br><sub><b>Message log.</b> Every protocol message, filterable by type, group or agent; here UA's partner refusals.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/images/portal-booking.png" alt="Nexus Air portal showing a cancelled flight and the confirmed new itinerary"><br><sub><b>Passenger portal.</b> The passenger sees the cancellation and their new, verified itinerary.</sub></td>
<td width="50%"><img src="docs/images/portal-chat.png" alt="Nexus Air chatbot answering a passenger about their rebooked flight"><br><sub><b>Rebooking chatbot.</b> Works with an LLM or in guided mode; every change still goes through the exchange.</sub></td>
</tr>
</table>

## Quick start

Requires Python 3.11+ and Node.js 18+.

```bash
cd project
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # optional settings; never commit .env

cd frontend && npm install && npm run build && cd ..
python main.py serve             # dashboard and API on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000, press **Cancel flight and start recovery**, and watch the agents negotiate.

<details>
<summary><b>Development mode, passenger portal, and data</b></summary>

**Development** (two terminals, hot reload):

```bash
cd project && python main.py serve --reload          # backend on :8000
cd project/frontend && npm run dev                   # dashboard on http://localhost:5173 (proxies /api)
```

**Passenger portal** (a fictional airline website, run as a separate service):

```bash
cd project && python main.py serve      # terminal 1: the exchange on :8000
cd project && python main.py portal     # terminal 2: Nexus Air on http://127.0.0.1:8100
```

Open http://127.0.0.1:8100/?demo, start a disruption, then click any booking (or type its reference, e.g.
PNR0007, under Manage / Check in or in the chat). The portal only calls the exchange's passenger API, so every
change goes through fresh airline offers, the passenger agent, an atomic hold, the verifier and, above the cost
threshold, the controller's approval queue on the dashboard.

The chatbot uses a model through OpenRouter when `OPENROUTER_API_KEY` is set in `project/.env`
(`PORTAL_LLM_MODEL`, default `anthropic/claude-haiku-5.5`). Without a key it runs in guided mode (keywords and
buttons), so the demo works offline. Voice input and read-aloud use the browser's speech features (Chrome).
Nexus Air, Skyline Airways and Coral Air are fictional names for the simulated carriers AA, UA and WN.

**Real flights:** `python main.py prepare-data --bts X.zip --date 2024-01-16` once (see
[project/data/README.md](project/data/README.md)), then `python main.py simulate --data-source bts`.

</details>

## Command line

```bash
python main.py simulate --seed 42                                   # one recovery, metrics as JSON
python main.py simulate --seed 42 --weather 0.9                     # Gap 2: weather cancels 90% of hub departures
python main.py simulate --seed 42 --passengers 250 --high-load \
       --airline-policy UA=refuse --ledger "UA->AA=40"              # Gap 3: refusal, mitigated by a seat debt
python main.py simulate --seed 42 --high-load --cancellations 2 \
       --airline-policy UA=refuse --then-policy UA=accept           # Gap 3: second chance for refused groups
python main.py simulate --seed 42 --max-connections 0               # Gap 5: direct flights only
python main.py benchmark --matrix --ablations --seeds 30            # every method, every scenario
python main.py report                                               # tables and figures from the latest benchmark
python main.py refusal --seeds 5                                    # Gap 3 refusal study
python main.py learn-policy                                         # Gap 3 policy-learning experiment
```

<details>
<summary><b>All scenario options</b> (the same options are fields of <code>POST /api/runs</code>)</summary>

| Flag | Effect |
|---|---|
| `--passengers N`, `--high-load` | Passengers on the cancelled flight; a 95%-sold network |
| `--cancellations N` | Cancel N flights in total: the original, then the busiest rebooked flights, replanning after each |
| `--second-disruption` | Cancel one rebooked flight after recovery; only its passengers are replanned |
| `--hub-cancellations N` | Cancel the first morning flight of up to N carriers at once, each with its own passengers |
| `--weather S` | Weather cancels a share S of today's hub departures; tomorrow's flights open, unplaced groups are waitlisted |
| `--weather-clears HH:MM`, `--weather-pax N`, `--recovery-flights N` | When the weather clears, passengers per extra cancelled flight, recovery flights per carrier |
| `--airline-policy UA=refuse,WN=own_first` | Each airline's private partner policy (default `accept`) |
| `--ledger "UA->AA=40"` | Seats owed from earlier disruptions (UA owes AA 40) |
| `--then-policy UA=accept` | After the run an airline changes its mind; the groups it refused get a second chance |
| `--max-connections 0` | Offer direct flights only, instead of direct and one-stop transit |
| `--no-safe-connections`, `--max-layover 240` | Rank connections by number only; never wait longer than this at a hub |
| `--late-first-legs 2 --late-minutes 60` | After round 1, two booked first legs land late; broken connections are replanned |
| `--seat-loss-events N`, `--seat-loss-fraction F` | After round 1 the N busiest flights lose seats; bumped passengers are replanned |
| `--preferences P` | `mixed`, `strict` (6 h deadline, no overnight, direct only), `flexible` or `direct_pref` |
| `--failed-airline UA`, `--failed-airline-round R` | That airline's agent stops answering (from round R) |
| `--failed-passengers F` | A share F of passenger agents never answer |
| `--message-loss P`, `--message-delay S` | Lost and late messages (timeouts, retries); seeded, logical time |
| `--outage-minutes M` | The exchange is down for M minutes; another party takes over after 2 minutes |
| `--market-sales R` | Other customers buy a share R of capacity per minute during the negotiation |
| `--priority ORDER` | `default`, `largest_first`, `deadline_first` or `fifo` |
| `--matching greedy` | First-fit in priority order instead of one CP-SAT assignment per round |
| `--economy-seat-cap N`, `--economy-price-cap X` | Caps for "economy" interline partners |
| `--no-reserve-release`, `--no-vouchers`, `--no-splitting` | Turn off reserve seats at a premium, overnight compensation or group splitting |
| `--demand-feedback` | Private per-flight demand reports to each airline between rounds |
| `--data-source bts` | Real BTS flights instead of the synthetic network |

</details>

## Repository layout

```
├── README.md
├── docs/
│   ├── ARCHITECTURE.md        diagrams: system, agents, protocol, gaps, evaluation
│   ├── REPORT.md              test runs and results
│   ├── CONTRIBUTIONS.md       who did what, including research
│   ├── PROJECT_DETAILS.md     features, agent logic, gaps, evaluation, data, API, limitations
│   ├── RESPONSIBILITIES.md    module ownership
│   ├── Workflow.md, PLAN.md   process flow and status
│   ├── Proposal.docx / .pdf
│   └── images/                screenshots and figures
└── project/
    ├── main.py                CLI: serve, portal, simulate, benchmark, report, refusal, learn-policy, prepare-data
    ├── flightrescue/          agents, coordinator, verifier, holds, bus, simulation, API, baselines, evaluation, data
    ├── frontend/              React dashboard (live replay, approvals, history, benchmark)
    ├── portal/                Nexus Air passenger website and chatbot
    └── tests/                 pytest suite
```

## Tests

```bash
cd project && pytest            # 272 tests
```

The same command runs on every pull request through GitHub Actions (`.github/workflows/tests.yml`).

## Documentation

| Document | What is in it |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | System and agent diagrams, the protocol sequence, the coordinator, safety layers, each finale gap, storage, design decisions |
| [REPORT.md](docs/REPORT.md) | Test suite, end-to-end runs, live API check, weather, refusal and direct/transit results, with commands to reproduce |
| [PROJECT_DETAILS.md](docs/PROJECT_DETAILS.md) | Features, agent decision logic, the gaps in detail, comparison systems, data, API, third-party resources, limitations |
| [CONTRIBUTIONS.md](docs/CONTRIBUTIONS.md) | Who designed, built, researched and documented what |
| [Workflow.md](docs/Workflow.md) | One recovery run step by step, status checklist |

## Data storage

| What | Where |
|---|---|
| Runs, options, metrics, per-passenger assignments, approval decisions, benchmark results | SQLite, `project/runs/flightrescue.db` (`FLIGHTRESCUE_DB` to change it) |
| Every protocol message of a run | JSONL trace, `project/runs/<run_id>.jsonl` (also `/api/runs/<run_id>/trace`) |
| Small slices cut from the large BTS files | `project/data/processed/` (rebuilt on demand) |
| Live seat holds during a negotiation | Separate in-memory SQLite store per run (`holds.py`) |

SQLite ships with Python, so there is no database server to install. `project/runs/` is not committed.

## Team

| | Member | Areas |
|---|---|---|
| 🧩 | **Samadhi Talagala** | Proposal, core protocol, backend, database, baselines and evaluation framework, CI |
| 🔗 | **Anas Hussaindeen** | Federation mechanisms, integration, Gap 3 partner refusal, finale demo and docs |
| 📈 | **Ifadha Imthiyas** | Evaluation, recovery replay, offer contract, Gap 5 direct and transit, demo video |
| 🤖 | **Randeepa Appuhami** | Agent intelligence, passenger portal, Gap 2 weather |

See [CONTRIBUTIONS.md](docs/CONTRIBUTIONS.md) for the full breakdown, including research.

---

<sub>Built for a university competition. Simulation only: every airline, passenger and booking is synthetic, and
the system gives recommendations, not legal rulings. Third-party libraries, data and AI tools are listed in
[PROJECT_DETAILS.md](docs/PROJECT_DETAILS.md#third-party-libraries-data-and-ai-tools).</sub>
