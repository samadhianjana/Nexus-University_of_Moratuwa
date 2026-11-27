# Team Responsibilities

FlightRescue Exchange · Team Nexus, University of Moratuwa · 23 Nov 2026

## How the work is split

Each member owns a set of modules, not a set of tasks, so the four of us can build and test in
parallel. All paths are relative to `project/` unless they start with `docs/` or the repo root.

| Member | Area | Depends on others only through |
|---|---|---|
| Samadhi | Core protocol, backend, database, integration | The agent methods and the `Scenario` object |
| Anas | Data, flight graph, baseline solvers | `models.py` and the metrics dictionary |
| Randeepa | Agent decision logic, objective, policy | `models.py`, `messages.py`, `agents/base.py` |
| Ifadha | Evaluation, statistics, dashboard | The metrics dictionary and the API JSON |

Rules that keep the work independent:

1. **Edit only the files you own.** Need a change in someone else's file? Open an issue or ask them; they make it.
2. **Shared contracts are frozen** (next section). A change goes in a small pull request that every affected member approves.
3. **Work against fakes, not unfinished code.** Use the current synthetic scenario (seed 42), the current `benchmark.json` and saved API responses until the real pieces land.
4. **One branch per task**, named `<name>/<task>` (for example `anas/bts-loader`). Merge into `main` through a pull request with at least one reviewer.
5. **Write tests for your own module** in `tests/`. Nothing merges unless `cd project && pytest` passes.
6. **15-minute daily check-in:** what merged, what contract change is needed, what is blocked.
7. **Never commit secrets.** Keys go in `project/.env`, which is gitignored.

## Shared contracts (frozen)

These files and data shapes are where the modules meet. Freeze them on 23 Nov. Samadhi looks after
the files, but every change needs approval from the members listed.

| Contract | Where | Producer | Consumers | Approvers for a change |
|---|---|---|---|---|
| Domain objects: Flight, PassengerGroup, Offer, Itinerary, Assignment | `flightrescue/models.py` | Samadhi | Everyone | All four |
| Protocol message types and the Message model | `flightrescue/messages.py` | Samadhi | Randeepa, Ifadha (event feed) | Samadhi, Randeepa, Ifadha |
| Agent interface: methods the coordinator calls on each agent | `flightrescue/agents/base.py` | Samadhi | Randeepa | Samadhi, Randeepa |
| `Scenario` object: flights, groups, airline costs, interline graph, connection times | `flightrescue/data/generator.py` (the dataclass only) | Anas | Samadhi, Randeepa, Ifadha | Anas, Samadhi |
| Baseline interface: `solve(scenario) -> metrics dict` | `flightrescue/baselines/__init__.py` | Anas | Ifadha (benchmark runner) | Anas, Ifadha |
| Metrics dictionary keys | `flightrescue/evaluation/metrics.py` (`compute_metrics`) | Ifadha | Samadhi, Anas, dashboard | Ifadha, Samadhi, Anas |
| Objective weights and protocol settings | `flightrescue/config.py` | Samadhi | Randeepa, Ifadha | Samadhi, Randeepa |
| API JSON responses | `flightrescue/api/app.py` | Samadhi | Ifadha (`frontend/src/api.js`) | Samadhi, Ifadha |
| Python dependencies | `requirements.txt` | Samadhi | Everyone | Samadhi (anyone may request) |
| JavaScript dependencies | `frontend/package.json` | Ifadha | Ifadha | Ifadha |

## Samadhi: core protocol, backend and integration

Samadhi owns the negotiation protocol, the API, the database and the joining points. These are the
only files that bring other members' modules together.

| File | Status | Responsibility |
|---|---|---|
| `main.py` | Done | CLI entry point (`serve`, `simulate`, `benchmark`, `initdb`). Add flags for new scenario options. |
| `requirements.txt` | Done | Keep dependencies pinned and minimal. Add packages members request. |
| `.env.example` | Done | Document every environment variable. No real values. |
| `flightrescue/config.py` | Done | Objective weight presets, protocol timings (hold expiry, rounds, approval threshold), paths. |
| `flightrescue/models.py` | Contract | Look after the domain objects. Change only with approval. |
| `flightrescue/messages.py` | Contract | Protocol message types. Timeout, retry, seat-loss and plan-modified types added. |
| `flightrescue/bus.py` | Done | Event bus and JSONL trace, simulated message delay and loss. |
| `flightrescue/holds.py` | Done | Atomic expiring seat holds, seat loss during negotiation. |
| `flightrescue/verifier.py` | Done | Hard-constraint checks: seats, connection times, interline rules, accessibility buffer, curfews. Groups are kept together by the holds. |
| `flightrescue/human.py` | Done | Approval queue, including the controller's "modify plan" action. |
| `flightrescue/db.py` | Done | SQLite results database and its migrations. |
| `flightrescue/simulation.py` | Done | Wires one run together: multiple cancellations, seat loss, failed agents, message loss and delay. |
| `flightrescue/agents/base.py` | Contract | Agent interface the coordinator calls. |
| `flightrescue/agents/__init__.py` | Done | Package exports. |
| `flightrescue/agents/coordinator.py` | Extend | Rounds, matching, holds, escalation, replanning, timeouts, retries, failed agents. Left: configurable passenger priority, "economy" interline limits (both marked TODO in the file), and timeouts and retries for passenger agents. |
| `flightrescue/api/app.py` | Extend | REST and Server-Sent Events endpoints, including scenario options and controller "modify". Left: `GET /api/runs/{id}/trace` (download the JSONL message trace). |
| `tests/conftest.py` | Done | Test setup (throwaway database). |
| `tests/test_holds.py`, `tests/test_db.py`, `tests/test_api.py`, `tests/test_simulation.py` | Done | Tests for the files above, including failure and replanning cases. Add tests for the two coordinator items left. |
| `README.md` (repo root) | Extend | Setup and run instructions. Add the new run options. |
| `docs/Workflow.md` | Done | Process flow and status checklist. |
| `.gitignore` (repo root) | Done | Keep secrets, data and build output out of git. |
| `.github/workflows/tests.yml` | New | CI that runs `pytest` on every pull request. |
| `docs/PROJECT_DETAILS.md` | Extend | Your parts only: API, features, limitations. |

Everything left for Samadhi can be done in one day, using only files Samadhi owns and without waiting
for anyone else: the CI workflow, README run options, the API / features / limitations parts of
`docs/PROJECT_DETAILS.md`, the two coordinator items marked TODO (with tests), and two small additions:
(1) failed passenger agents, so a passenger agent that stops answering gets the same timeout, retry and
failure handling as an airline, with tests; (2) a trace download endpoint, `GET /api/runs/{id}/trace`,
for the report and the demo, with a test.

Handed over to Anas because they need everyone's finished work: merging pull requests, integrating
the other members' branches, the clean-environment test, the final repository check against the
submission guidelines, and leading the Phase 2 live demonstration (see Anas's section).
`.github/CODEOWNERS` is also waiting on the team's GitHub usernames (open question at the end).

## Anas: data and baselines

Anas owns everything that produces a scenario and every method the system is compared against.
Baselines take only a `Scenario` and return a metrics dictionary, so they never depend on the agents.

| File | Status | Responsibility |
|---|---|---|
| `flightrescue/data/loaders.py` | Stub | Load BTS On-Time Performance (one operating day), BTS O&D Survey (DB1B/DB1C) and OurAirports into pandas tables. |
| `flightrescue/data/generator.py` | Extend | Build the `Scenario` from a seed: use the BTS flights for one hub instead of the made-up network, then add synthetic seat inventory, passenger groups, airline costs and interline agreements. Keep runs reproducible from the seed. |
| `flightrescue/data/__init__.py` | Done | Package exports. |
| `data/README.md` | Done | Download links and file names for the raw data. Keep up to date. |
| `data/raw/` | Not committed | Raw CSV files, each member downloads locally. |
| `flightrescue/graph.py` | Extend | Flight graph (NetworkX) and candidate itineraries. Add two-stop routes and limits for larger networks. |
| `flightrescue/baselines/__init__.py` | Contract | Baseline interface: `solve(scenario) -> metrics dict`. |
| `flightrescue/baselines/fifo.py` | Done | First-come, first-served rebooking baseline. |
| `flightrescue/baselines/oracle.py` | Stub | Global optimiser with full information (OR-Tools CP-SAT or min-cost flow). Upper bound on what any method can achieve. |
| `flightrescue/baselines/stale_central.py` | Stub | Central optimiser working from inventory that is out of date by a set delay. Shows the cost of stale data. |
| `flightrescue/baselines/single_agent.py` | Stub | One agent that sees everything and plans alone, without negotiation. |
| `tests/test_data.py` | New | Loaders parse sample files; the same seed gives the same scenario. |
| `tests/test_baselines.py` | New | Each baseline returns the metrics keys; the oracle is never worse than FIFO on the same seed. |

Also responsible for (handed over from Samadhi): merging pull requests, integrating every member's
branch into `main` (rebase, resolve conflicts, check that `pytest` passes and a run works end to end),
the clean-environment test on a fresh clone, the final repository check against the submission
guidelines, and leading the Phase 2 live demonstration on 7 Dec.

Also responsible for: listing data sources and licences in `docs/PROJECT_DETAILS.md`, and running
the benchmark seeds on 28 Nov.

## Randeepa: agent intelligence and policy

Randeepa owns what each agent decides from its private state, and how plans are scored. The
coordinator calls these agents only through the methods in `agents/base.py`, so the decision logic
can change freely behind them.

| File | Status | Responsibility |
|---|---|---|
| `flightrescue/agents/airline.py` | Extend | Airline Inventory Agent. Replace the simple offer rule with a local OR-Tools CP-SAT model: which requests to accept, how many seats to reveal, and the transfer price. Reveal partial offers only, never the full inventory. |
| `flightrescue/agents/passenger.py` | Extend | Passenger Coalition Agent. Utility from delay, deadline, overnight stays and refund preference. Add group splitting (with consent and human approval) and accessibility needs. |
| `flightrescue/agents/airport.py` | Extend | Airport and Connection Agent. Minimum connection times; add curfews, closures and gate or slot limits. |
| `flightrescue/objective.py` | Extend | Objective J(R): stranded passengers, delay, cost, fairness, group splits, connection risk. Add a proper fairness measure across priority classes. |
| `flightrescue/policy.py` | Extend | EU261 and US DOT action sets: what each passenger is owed (rebooking, refund, care). Recommendations only, not legal rulings. |
| `tests/test_agents.py` | New | Airline agents never offer more seats than they hold; passengers reject itineraries past their deadline; groups are never split without approval. |
| `tests/test_policy.py` | New | Correct actions for sample EU261 and US DOT cases. |

Also responsible for: the ablation switches inside the agents (negotiation off, passenger agents
off) that Ifadha's runner turns on and off, and the agents section of `docs/PROJECT_DETAILS.md`.

## Ifadha: evaluation and dashboard

Ifadha owns how results are measured, compared and shown. The evaluation code reads only metrics
dictionaries and the frontend reads only the API, so both can be built from saved results before the
other modules are finished.

| File | Status | Responsibility |
|---|---|---|
| `flightrescue/evaluation/metrics.py` | Contract | Metrics from assignments: recovered %, stranded, delay, cost, fairness (Gini), group splits, constraint violations, messages. Add any new metric the evaluation plan needs. |
| `flightrescue/evaluation/runner.py` | Extend | Benchmark harness. Add the scenario matrix (30/90/250/500 passengers; 1, 2 and 4 cancellations; seat loss; delayed messages) and the ablations, and call every baseline on the same seeds. |
| `flightrescue/evaluation/stats.py` | New | Paired bootstrap 95% confidence intervals and permutation tests on per-scenario differences. |
| `flightrescue/evaluation/plots.py` | New | Tables and figures for the report, generated from stored results in the database. |
| `flightrescue/evaluation/__init__.py` | Done | Package exports. |
| `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.js`, `frontend/index.html` | Done | Build setup (React + Vite). |
| `frontend/src/main.jsx`, `frontend/src/App.jsx` | Extend | App shell and tabs. Add a History tab. |
| `frontend/src/api.js` | Extend | API calls. Add run history, run deletion and the latest stored benchmark. |
| `frontend/src/styles.css` | Extend | Styling. |
| `frontend/src/components/ScenarioControls.jsx` | Done | Run settings and weight presets. Add new scenario options as the backend gains them. |
| `frontend/src/components/EventFeed.jsx` | Extend | Live negotiation log. Add filtering by message type and passenger group. |
| `frontend/src/components/MetricsSummary.jsx` | Done | Outcome numbers for a run. |
| `frontend/src/components/ApprovalQueue.jsx` | Done | Controller approves or rejects escalated plans. |
| `frontend/src/components/BenchmarkPage.jsx` | Extend | Benchmark charts (Plotly.js). Show confidence intervals and every baseline. |
| `frontend/src/components/RunHistory.jsx` | New | Past runs from the database, open or delete a run. |
| `tests/test_metrics.py` | New | Metrics on hand-built assignments; the statistics functions give known results on fixed inputs. |

Also responsible for: the results section of the report and recording `project-demo.mp4` (with the
whole team).

## Shared deliverables and timeline

Submission files have one owner who compiles them; everyone contributes their own part.

| Deliverable | Owner | Contributors |
|---|---|---|
| `docs/Proposal.docx` / `.pdf` | Samadhi | Done |
| `docs/PROJECT_DETAILS.md` | Samadhi | Each member writes the section for their own modules |
| `docs/Workflow.md` | Samadhi | Each member ticks off their own items |
| `README.md` | Samadhi | Anas adds the data download steps |
| `project-demo.mp4` | Ifadha | Everyone presents their own part |
| Final report results and figures | Ifadha | Anas (baseline runs), Randeepa (ablations) |
| Phase 2 live demonstration (7 Dec) | Anas | Everyone |

| Dates | Samadhi | Anas | Randeepa | Ifadha |
|---|---|---|---|---|
| 23 Nov | Freeze contracts (done) | BTS and OurAirports loaders | Read `agents/base.py`, design the airline CP-SAT model | Metrics review, `RunHistory.jsx` |
| 24–25 Nov | Message delay and loss, seat loss in `holds.py` (done) | Generator on real BTS flights, two-stop routes | Airline CP-SAT optimiser, passenger utility | Scenario matrix in `runner.py` |
| 26–27 Nov | Timeouts, retries, failed agents, controller "modify" action (done) | Oracle, stale central, single-agent baselines; integrate all branches | Group splitting, accessibility, curfews, policy rules | `stats.py`, `plots.py`, benchmark page with intervals |
| 28–29 Nov | One-day set: CI workflow, README, `PROJECT_DETAILS.md`, coordinator TODOs, failed passenger agents, trace endpoint, all with tests | Run benchmark seeds, clean-environment test, final repo check | Ablation switches, agent tests | Results tables, demo video |
| 7 Dec | Support the demo (backend questions, fixes) | Lead the Phase 2 live demo, scalability runs | Feature additions | Demo dashboard |

Open question: GitHub usernames for each member, needed for the `.github/CODEOWNERS` file.
