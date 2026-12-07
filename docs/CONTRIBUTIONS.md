# Contributions

FlightRescue Exchange · Team Nexus, University of Moratuwa

FlightRescue Exchange was designed, built, researched and documented by four members. Each member owned a set
of modules, and every change was reviewed by another member before it reached `main`.

| Member | GitHub | Main areas |
|---|---|---|
| **Samadhi Talagala** | `samadhianjana` | System design, core protocol, backend and database, baselines and evaluation framework, proposal |
| **Anas Hussaindeen** | `AnasSAV` | Federation mechanisms, airline partner refusal, integration, architecture and report, live demonstration |
| **Ifadha Imthiyas** | `IfaImty` | Evaluation and metrics, dashboard and recovery replay, direct and transit alternatives, demo video |
| **Randeepa Appuhami** | `dasunrandeepa` | Agent intelligence, objective and policy rules, passenger portal and chatbot, weather recovery |

- [Samadhi Talagala](#samadhi-talagala)
- [Anas Hussaindeen](#anas-hussaindeen)
- [Ifadha Imthiyas](#ifadha-imthiyas)
- [Randeepa Appuhami](#randeepa-appuhami)
- [Shared work](#shared-work)
- [Research](#research)

---

## Samadhi Talagala

**Design**
- Designed the overall system: the agent roles, the neutral exchange that holds no private state, and the
  Contract-Net protocol and its message types.
- Defined the shared contracts every module builds on (domain objects, messages, agent interface, configuration)
  and split the work into independent modules.
- Designed the data storage: the results database, the message traces and the atomic seat-hold store.
- Designed the evaluation plan: the comparison systems, the scenario matrix and the statistics.

**Build**
- Core system: package layout, event bus and JSONL trace, atomic expiring seat holds, verifier, coordinator,
  FastAPI backend with live Server-Sent Events, SQLite results database with migrations.
- Protocol resilience: lost and delayed messages, timeouts, retries, silent airline and passenger agents, seat
  loss during negotiation, multiple cancellations and a second disruption.
- Human oversight: controller approve, reject and modify; curfew and accessibility checks in the verifier;
  configurable seat priority, economy interline caps, trace download.
- Baselines and evaluation framework: oracle, stale-data central planner, single-agent planner, FIFO; bootstrap
  intervals, permutation tests, Holm correction; the scenario-matrix benchmark and report figures.
- Real data: BTS On-Time and O&D Survey loaders and the `prepare-data` command.
- First version of the dashboard: scenario controls, run history, benchmark page, controller modify.
- Continuous integration on every pull request.

**Documentation**
- The project proposal: problem, research findings, data plan, multi-agent design, evaluation plan, ethics.
- The first README, `PROJECT_DETAILS.md` (features, API, limitations and ethics), `Workflow.md`, `PLAN.md`,
  `RESPONSIBILITIES.md` and the data README.

---

## Anas Hussaindeen

**Design**
- Designed the federation mechanisms that make the exchange worth joining: optimal matching each round, reserve
  seats released at a premium, and compensation negotiated by the passenger.
- Designed a fair comparison: what a central planner can really see (the public booking record), stale data,
  outages and seats sold during the negotiation.
- Designed the response to airline partner refusal: private partner policies, the reciprocity ledger held by the
  exchange, and the second chance for refused groups.
- Designed the integration process (rebase, tests, end-to-end run before every merge) and the finale demonstration
  flow.

**Build**
- Federation mechanisms: one CP-SAT assignment per round over bids and offered seats; reserve release under
  scarcity; public-view baselines with passenger confirmation; the airlines-alone status-quo baseline; hub-wide
  disruptions across carriers; market sales during negotiation; a central outage with exchange failover;
  overnight compensation; group splitting in the coordinator.
- Metrics: inventory revealed, reserve seats released, airline economics and interline balance, a verifier
  ablation with a rule-violation re-check, scale scenarios and the oracle's solver status.
- The dashboard redesign as an operations console, with every federation option.
- Airline partner refusal: the `accept` / `own_first` / `refuse` policies, routing around refusals everywhere
  seats are assigned, the netted reciprocity ledger enforced without seeing inventory, the refusal study, the
  policy-learning experiment (epsilon-greedy bandit), the second chance and a live policy-change endpoint.
- Integration of every member's work on `main`, and a full system check after the finale merges (test suite,
  every gap alone and combined, live API, dashboard build), with fixes to two replay labels.

**Documentation**
- `ARCHITECTURE.md` with the system, agent, protocol, safety and gap diagrams.
- `REPORT.md` with the test runs and benchmark results, the new README with screenshots and figures, and this file.
- The federation and partner-refusal sections of `PROJECT_DETAILS.md`, and the data sources and licences.

**Presentation**
- The finale presentation, told through one stranded passenger's journey, and leading the live demonstration.

---

## Ifadha Imthiyas

**Design**
- Designed the metrics the system is judged by: recovery, delay, cost, fairness, rule violations, messages, and
  the direct and transit counts.
- Designed the operations console's step-by-step replay: how a recovery is shown round by round, agent by agent,
  with each passenger's seat coloured by outcome.
- Defined the direct and transit alternatives: one stop at most, safe versus tight connections, long waits, and
  how a late first flight is handled.
- Designed the offer contract checked on both sides of the exchange.

**Build**
- Evaluation: completed metrics, every baseline under every stress scenario, and fixes for binding airline offers
  and stale metrics after controller decisions.
- The step-by-step recovery replay, the fix for duplicated live messages, and portal self-service in the replay.
- Optional private demand reports for each airline, and the offer contract (`OFFER_REJECTED`).
- Direct and transit alternatives: the one-stop system rule in the verifier and baselines, the direct-only
  passenger preference through the API, portal and chatbot, safer connections, long-wait labels, late first legs,
  route labels on every match and booking, and the direct and transit metrics, with tests.
- A passenger keeps their booking while a portal choice waits for approval.

**Documentation**
- The direct and transit section of `PROJECT_DETAILS.md`, with its benchmark evidence.
- The results tables and figures from the benchmark, and the evaluation sections of the report.

**Presentation**
- Scripted, recorded and edited the demo video: the problem, the multi-agent solution, a live run, and the
  benchmark results.

---

## Randeepa Appuhami

**Design**
- Designed how each agent decides: the airline's CP-SAT offer model (how many seats to reveal and at what price),
  the passenger utility, and the airport's connection rules.
- Designed the objective J(R) and its fairness term across priority classes.
- Designed the passenger experience: the Nexus Air portal, its booking screens and the chatbot's conversation
  flows (guided mode and LLM mode).
- Designed weather recovery: triage order when capacity collapses, waitlisting instead of stranding, and
  recovery flights once the weather clears.

**Build**
- Airline Inventory Agent with a local OR-Tools CP-SAT model that maximises the airline's expected margin and never
  reveals its full inventory.
- Passenger Coalition Agent: utility, accessibility checks, group-split proposals with consent.
- Airport and Connection Agent: closures, curfews and transfer-slot limits.
- Class fairness in the objective; EU261 and US DOT recommendations; ablation switches.
- The Nexus Air passenger portal and rebooking chatbot, and the passenger self-service API on the exchange.
- Weather mode: mass cancellations at the hub, tomorrow's schedule, priority triage, the waitlist, recovery flights,
  the weather metrics, CLI, API and dashboard controls, and the `weather_90` benchmark scenario.
- The replay shows every cancelled flight's cabin, and a run reports its real passenger total.

**Documentation**
- The agent decision-logic section of `PROJECT_DETAILS.md`, the policy rules, and the weather section.
- The portal's user guide in the README.

---

## Shared work

| Work | Lead | With |
|---|---|---|
| Problem framing and proposal | Samadhi | Everyone |
| System architecture | Samadhi | Anas (federation, architecture document), Randeepa (agents) |
| Agent design | Randeepa | Samadhi (protocol), Anas (federation) |
| Evaluation plan and benchmark | Samadhi | Ifadha (metrics, stress runs), Anas (fair comparison) |
| Dashboard | Ifadha | Samadhi (first version), Anas (console redesign) |
| Finale gaps | Randeepa (weather), Anas (partner refusal), Ifadha (direct and transit) | Each reviewed another's work |
| Testing | Each member for their own modules | Anas (system check) |
| Code review | Every change reviewed by another member | |
| Documentation | Samadhi (base), Anas (architecture, report, README) | Ifadha (evaluation, direct and transit), Randeepa (agents, policy, weather, portal) |
| Demo video | Ifadha | Everyone presents their own part |
| Live demonstration | Anas | Everyone presents their own gap |

---

## Research

| Topic | What was researched | Who | Where it shaped the system |
|---|---|---|---|
| The problem and its scale | BTS on-time and cancellation statistics, EUROCONTROL network reports, the July 2025 French ATC strike, Cirium cancellation data, IATA capacity and load factors | Samadhi | Problem statement; why spare seats are scarce in recovery |
| Existing products | Amadeus Passenger Recovery, Accelya FLX Recover | Samadhi, Anas | The gap: tools work inside one airline; nobody coordinates across airlines |
| Academic literature | Six papers on airline disruption recovery (MIP, network flows, Benders, column generation, passenger choice, agent-based simulation) | Samadhi, Randeepa | Optimisation kept as a strong baseline and inside each agent; agents used only for coordination |
| Passenger rights | US DOT automatic refund rule, EU261 interpretative guidelines | Randeepa, Samadhi | Refund and rerouting options, care thresholds by distance band |
| Public data | BTS On-Time Performance, BTS O&D Survey (DB1BMarket), OurAirports | Anas, Samadhi | Real flights on ORD–SFO, party sizes, fares behind transfer prices |
| Airline offer behaviour | Revenue management: displacement cost, acceptance falling with price, price levels | Randeepa | The airline CP-SAT model; scarce seats quoted higher |
| Fair comparison of methods | What a central planner can actually see, stale inventory, outages, market sales | Anas | Public-view baselines, information sweep, market and outage scenarios |
| Evaluation and statistics | Paired designs, bootstrap intervals, permutation tests, multiple-comparison correction | Ifadha, Samadhi | Paired 95% intervals, p-values and Holm correction on every comparison |
| Direct versus transit | Studies over six scenarios: direct-only policy, safe connections, a 4-hour layover limit, late first flights | Ifadha | Both direct and one-stop offered; safer connections on by default; layover limit off by default |
| Weather recovery | Triage order when capacity collapses, waitlisting instead of stranding, recovery capacity once weather clears | Randeepa | Weather mode, `weather_90` scenario |
| Passenger self-service | How airline websites and chat assistants handle disruption, accessible design, keeping the person in control of confirmations | Randeepa, Ifadha | Portal flows, confirmation before any change, guided mode without an LLM |
| Interline refusal | IATA Resolution 735d and the interline IROPS guidance; Flight Interruption Manifest settlement; the 2015 end of the Delta–American interline agreement over transferred passenger imbalance; Southwest's lack of interline agreements in the December 2022 meltdown; the US DOT customer-service dashboard; EU261 Article 8 and UK CAA CAP 2155 rerouting guidance; revenue sharing in airline alliances; "chips" favour-exchange mechanisms (Hauser and Hopenhayn) | Anas | Private partner policies, the premium price for `own_first`, the netted reciprocity ledger, the incentive argument |

Sources for the proposal research are listed in `docs/Proposal.pdf` (references 1–24). Interline refusal sources:

- [IATA FAQ on Resolution 735d](https://www.iata.org/contentassets/e7a533819be440edbb1e49da96e0f2a8/faqs.pdf) · [IATA interline IROPS guidance (2020)](https://www.iata.org/contentassets/e7a533819be440edbb1e49da96e0f2a8/guidance-document-interline-irops_25june2020.pdf) · [IATA multilateral interline framework](https://www.iata.org/en/programs/airline-distribution/retailing/future-of-interline/multilateral-interline-framework/)
- [View from the Wing: how airlines are paid for taking passengers in IROPS](https://viewfromthewing.com/2014/11/24/airlines-compensate-taking-passengers-irregular-operations/) · [Skift: Delta's stance on rebooking on rivals](https://skift.com/2016/08/11/deltas-hardline-stance-limits-its-ability-to-rebook-passengers-on-rival-airlines)
- [Travelers United on Southwest's lack of rebooking agreements](https://travelersunited.org/?p=117957) · [2022 Southwest Airlines scheduling crisis](https://wikipedia.com/wiki/2022_Southwest_Airlines_flight_delays)
- [US DOT Airline Customer Service Dashboard](https://www.transportation.gov/airconsumer/airline-customer-service-dashboard)
- [EU261 Article 8](https://www.legislation.gov.uk/eur/2004/261/article/8/data.pdf) · [EU interpretative guidelines 2024](https://eur-lex.europa.eu/eli/C/2024/5687/oj/eng)
- [Revenue Sharing in Airline Alliances (Management Science)](https://pubsonline.informs.org/doi/fpi/10.1287/mnsc.1120.1591) · [Tuck: better ways to share the pie](https://tuck.dartmouth.edu/news/articles/airline-alliances-better-ways-to-share-the-pie)
- [Hauser and Hopenhayn, "Trading Favors"](https://faculty.wcas.northwestern.edu/~wol737/Chip.pdf)
