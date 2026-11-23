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
├── main.py                 entry point (serve | simulate | benchmark)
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

**Command line:**

```bash
python main.py simulate --seed 42 --passengers 90 --second-disruption
python main.py simulate --failed-airline UA
python main.py benchmark --seeds 30
```

## Data storage

| What | Where |
|---|---|
| Runs, options, metrics, per-passenger assignments, approval decisions, benchmark results | SQLite database, `project/runs/flightrescue.db` (set `FLIGHTRESCUE_DB` to change it) |
| Every protocol message of a run | JSONL trace, `project/runs/<run_id>.jsonl` |
| Live seat holds during a negotiation | Separate in-memory SQLite store per run (`holds.py`) |

SQLite ships with Python, so there is no database server to install. The schema is created and
migrated automatically. `project/runs/` is not committed; delete it to start from an empty database.

## Tests

```bash
cd project && pytest
```

## Team

Samadhi Talagala, Anas Hussaindeen, Ifadha Imthiyas, Randeepa Appuhami
