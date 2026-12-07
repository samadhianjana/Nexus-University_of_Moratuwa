# FlightRescue Exchange

A federated multi-agent system for airline disruption recovery. Team Nexus, University of Moratuwa.

> **Simulation only.** No live inventory, PNR, GDS or personal data is used. All passengers,
> seat inventories and airline economics are synthetic.

When a flight is cancelled, independent airline, airport and passenger agents negotiate temporary
seat commitments, secure them with atomic expiring holds, pass every plan through a deterministic
constraint verifier, and escalate costly or unclear cases to a human operations controller.

## Repository layout

```
project/
├── main.py                 entry point (serve | portal | simulate | benchmark)
├── requirements.txt        Python dependencies
├── flightrescue/           backend package
│   ├── agents/             airline, passenger, airport agents and the coordinator
│   ├── api/                FastAPI app (REST + Server-Sent Events)
│   ├── baselines/          FIFO, single agent, oracle, stale-data central optimiser
│   ├── data/               BTS/OurAirports loaders and the synthetic scenario generator
│   ├── evaluation/         metrics and benchmark harness
│   ├── bus.py              event bus + JSONL trace
│   ├── db.py               results database (SQLite): runs, assignments, approvals, benchmarks
│   ├── holds.py            atomic expiring seat holds (SQLite)
│   ├── verifier.py         constraint and safety verifier
│   └── simulation.py       wires one run together
├── frontend/               JavaScript dashboard (React + Vite + Plotly.js)
├── portal/                 Nexus Air passenger website + chatbot (separate service, calls the API)
├── data/                   raw public data (not committed)
└── tests/                  pytest suite
docs/
├── Proposal.docx / .pdf
├── Workflow.md
├── PROJECT_DETAILS.md
└── RESPONSIBILITIES.md     who owns which files
```

## Setup

Requires Python 3.11+ and Node.js 18+.

```bash
cd project
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # optional settings; never commit .env
python main.py initdb            # create the results database (also done automatically on first use)

cd frontend
npm install
```

## Running

**Development** (two terminals, hot reload):

```bash
# terminal 1: backend on http://127.0.0.1:8000
cd project && python main.py serve --reload

# terminal 2: dashboard on http://localhost:5173 (proxies /api to the backend)
cd project/frontend && npm run dev
```

**Single server** (build the dashboard once, FastAPI serves it):

```bash
cd project/frontend && npm run build
cd .. && python main.py serve        # open http://127.0.0.1:8000
```

**Passenger portal** (a fictional airline website with a rebooking chatbot, run as a separate service):

```bash
cd project && python main.py serve      # terminal 1: the exchange on :8000
cd project && python main.py portal     # terminal 2: Nexus Air on http://127.0.0.1:8100
```

Open http://127.0.0.1:8100/?demo, start a disruption, then click any booking (or type its reference, e.g.
PNR0007, under Manage / Check in or in the chat). The portal only calls the exchange's passenger API, so
every change goes through fresh airline offers, the passenger agent, an atomic hold, the verifier and, above
the cost threshold, the controller's approval queue on the dashboard.

The chatbot uses a model through OpenRouter when `OPENROUTER_API_KEY` is set in `project/.env`
(`PORTAL_LLM_MODEL`, default `anthropic/claude-haiku-5.5`). Without a key it runs in guided mode
(keywords and buttons), so the demo works offline. Voice input and read-aloud use the browser's speech
features (Chrome). Nexus Air, Skyline Airways and Coral Air are fictional names for the simulated
carriers AA, UA and WN; each flight keeps its exchange reference in a tooltip.

**Command line:**

```bash
python main.py simulate --seed 42 --passengers 90 --second-disruption
python main.py simulate --failed-airline UA
python main.py benchmark --seeds 30                         # all methods, one scenario
python main.py benchmark --matrix --ablations --seeds 30    # full scenario matrix with ablations
python main.py benchmark --matrix --scale --seeds 10        # also the 1000-passenger and 900-passenger hub cases
python main.py simulate --hub-cancellations 3 --high-load    # three carriers cancelled at once
python main.py benchmark --quick --seeds 4                  # small matrix for a fast check
python main.py report                                       # tables and figures from the latest benchmark
python main.py prepare-data --bts X.zip --date 2024-01-16   # once, to use real flights (see project/data/README.md)
python main.py simulate --data-source bts                   # a run on real BTS flights
```

The benchmark compares the federated system with FIFO, a single planner, a full-information oracle and a
stale-data central optimiser on the same seeds, under the same stress events, plus a sweep over how stale or
partial the central planner's data is. It writes paired confidence intervals and p-values. Escalated
plans are approved by a simulated controller in batch runs (`--no-auto-approve` to turn that off).

Scenario options for `simulate` (the same options are fields of `POST /api/runs`):

| Flag | Effect |
|---|---|
| `--cancellations N` | Cancel N flights in total: the original, then the busiest rebooked flights, replanning after each |
| `--seat-loss-events N` | After round 1, the N busiest flights lose seats; bumped passengers are replanned |
| `--seat-loss-fraction F` | ...each losing its spare seats plus a share F of the rebooked seats on it (default 0.5) |
| `--preferences P` | Passenger flexibility: `mixed` (generated), `strict` (arrive within 6 h, no overnight, direct flights only), `flexible` (no deadlines) or `direct_pref` (20% of groups and business travellers want direct flights only) |
| `--failed-airline UA` | That airline's agent stops answering |
| `--failed-airline-round R` | ...from negotiation round R (default 1, from the start) |
| `--failed-passengers F` | A share F (0 to 1) of passenger agents never answer |
| `--message-loss P` | Probability P that a request to an agent is lost (timeout, then retry) |
| `--message-delay S` | Mean message latency in seconds; replies slower than the 5 s timeout count as timeouts |
| `--priority ORDER` | Who picks seats first: `default`, `largest_first`, `deadline_first` or `fifo` |
| `--economy-seat-cap N` / `--economy-price-cap X` | Limit the seats / transfer price per seat on "economy" interline partners (off by default) |
| `--hub-cancellations N` | Cancel the first morning flight of up to N carriers at once (a hub-wide disruption, each with its own passengers) |
| `--outage-minutes M` | The exchange is down for M minutes when the disruption hits; another party takes over after 2 minutes |
| `--market-sales R` | Other customers buy a share R of each flight's capacity per minute during the negotiation (e.g. 0.002) |
| `--matching greedy` | Match groups to seats in priority order instead of one CP-SAT assignment per round |
| `--max-connections 0` | Offer direct flights only, instead of direct and one-stop transit flights (never more than one stop) |
| `--no-safe-connections` | Rank connections by number only, without preferring ones with time to spare over tight ones |
| `--max-layover 240` | Never wait longer than this many minutes at a hub (default: no limit) |
| `--late-first-legs 2 --late-minutes 60` | After round 1, two booked first legs land 60 min late; broken connections are replanned |
| `--no-reserve-release` / `--no-vouchers` / `--no-splitting` | Turn off reserve seats at a premium, overnight compensation, or group splitting |
| `--demand-feedback` | Each airline gets a private per-flight demand report between rounds, instead of only a blanket "seats are scarce" from round 2 |

Message delay and loss use logical time and a seeded generator, so a run is repeatable and never sleeps.
A request is retried twice; an agent that still does not answer is declared failed for that round and
only probed once in later rounds.

## Data storage

| What | Where |
|---|---|
| Runs, options, metrics, per-passenger assignments, approval decisions, benchmark results | SQLite database, `project/runs/flightrescue.db` (set `FLIGHTRESCUE_DB` to change it) |
| Every protocol message of a run | JSONL trace, `project/runs/<run_id>.jsonl` (also downloadable at `/api/runs/<run_id>/trace`) |
| Small slices cut from the large BTS files | `project/data/processed/` (rebuilt on demand) |
| Live seat holds during a negotiation | Separate in-memory SQLite store per run (`holds.py`) |

SQLite ships with Python, so there is no database server to install. The schema is created and
migrated automatically. `project/runs/` is not committed; delete it to start from an empty database.

## Tests

```bash
cd project && pytest
```

The same command runs on every pull request through GitHub Actions (`.github/workflows/tests.yml`).

## Team

Samadhi Talagala, Anas Hussaindeen, Ifadha Imthiyas, Randeepa Appuhami
