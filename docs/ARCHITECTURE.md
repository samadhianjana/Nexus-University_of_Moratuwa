# Architecture

FlightRescue Exchange is a federated multi-agent system for airline disruption recovery. Independent airline,
passenger and airport agents negotiate seats through a neutral exchange. No agent ever sees another agent's
private state. This document shows how the parts fit together, how one recovery runs, and how the finale gaps
(weather, partner refusal, direct and transit) were built into the same protocol.

All diagrams are Mermaid, so GitHub draws them. File paths are relative to `project/`.

- [1. System overview](#1-system-overview)
- [2. Agents and what each one knows](#2-agents-and-what-each-one-knows)
- [3. One recovery, message by message](#3-one-recovery-message-by-message)
- [4. Inside the coordinator](#4-inside-the-coordinator)
- [5. Safety layers](#5-safety-layers)
- [6. Gap 2: weather cancels most flights](#6-gap-2-weather-cancels-most-flights)
- [7. Gap 3: an airline refuses partner passengers](#7-gap-3-an-airline-refuses-partner-passengers)
- [8. Gap 5: direct and transit alternatives](#8-gap-5-direct-and-transit-alternatives)
- [9. Passenger self-service (portal and chatbot)](#9-passenger-self-service-portal-and-chatbot)
- [10. Evaluation pipeline](#10-evaluation-pipeline)
- [11. Storage](#11-storage)
- [12. Code map](#12-code-map)
- [13. Design decisions](#13-design-decisions)

---

## 1. System overview

```mermaid
flowchart LR
    subgraph Users
        OCC["Operations controller<br/>(browser)"]
        PAX["Passenger<br/>(browser)"]
    end

    subgraph Frontends
        DASH["Dashboard<br/>React + Vite + Plotly<br/>frontend/"]
        PORTAL["Nexus Air portal + chatbot<br/>FastAPI, port 8100<br/>portal/"]
    end

    LLM[("OpenRouter LLM<br/>optional, talk only")]

    subgraph Exchange["FlightRescue exchange (FastAPI, port 8000)"]
        API["REST + Server-Sent Events<br/>api/app.py"]
        SIM["Simulation<br/>simulation.py"]
        BUS["Event bus + JSONL trace<br/>bus.py"]
        COORD["Coordinator<br/>agents/coordinator.py"]
        AGENTS["Airline, passenger,<br/>airport agents<br/>agents/"]
        VER["Verifier<br/>verifier.py"]
        HOLDS["Atomic seat holds<br/>holds.py (SQLite in memory)"]
        HUMAN["Approval queue<br/>human.py"]
    end

    DB[("Results database<br/>runs/flightrescue.db")]
    TRACE[("Message traces<br/>runs/*.jsonl")]
    DATA[("Scenario generator<br/>synthetic or BTS data<br/>data/")]

    OCC --> DASH
    PAX --> PORTAL
    DASH -- "REST, SSE" --> API
    PORTAL -- "passenger API only" --> API
    PORTAL -. "chat turns" .-> LLM
    API --> SIM
    SIM --> COORD
    SIM --> DATA
    COORD <--> AGENTS
    COORD --> VER
    COORD --> HOLDS
    COORD --> HUMAN
    COORD --> BUS
    AGENTS --> BUS
    BUS --> TRACE
    BUS -- "live events" --> API
    SIM --> DB
```

- **The exchange is the only service with seat logic.** The dashboard and the portal are clients of its API.
- **The portal's language model only talks.** It picks one of the portal's tools (`find_alternative_flights`, `propose_option`,
  `propose_refund`, `update_preferences`, ...), and every change still goes through fresh airline offers, the passenger agent, an atomic hold, the
  verifier and, above the cost threshold, the controller. Without an API key the chat runs in guided mode.
- **Everything is simulated.** Flights come from a seeded generator or from public BTS data. Seats, passengers,
  airline economics and interline agreements are synthetic. No PNR, GDS or personal data is used.

---

## 2. Agents and what each one knows

```mermaid
flowchart TB
    subgraph Private["Private state (never leaves the agent)"]
        direction LR
        AI["Airline<br/>inventory, reserve seats,<br/>cost model, partner policy"]
        PI["Passenger group<br/>deadline, delay cost,<br/>overnight, refund wish,<br/>direct-only wish"]
        API2["Airport<br/>connection times, curfews,<br/>closures, slot limits"]
    end

    subgraph Revealed["What reaches the exchange"]
        direction LR
        AO["Partial seat offers<br/>(seats, price, hold time,<br/>partner_seats)"]
        PB["Ranked bids or a reject<br/>with a reason"]
        AC["Connection ok / not ok"]
    end

    AI -- "CP-SAT picks what to reveal" --> AO
    PI -- "utility ranks itineraries" --> PB
    API2 --> AC
    AO --> X["Exchange coordinator<br/>(holds no private state)"]
    PB --> X
    AC --> X
    X --> V["Verifier<br/>hard rules"]
    X --> H["Human controller<br/>costly or split plans"]
```

| Agent | Module | Private state | Decides |
|---|---|---|---|
| Airline Inventory Agent (one per carrier) | `agents/airline.py` | Seat inventory, reserve, cost model, partner policy, seats owed to partners | Seats to reveal and the transfer price, with a small OR-Tools CP-SAT model per call |
| Passenger Coalition Agent (one per booking) | `agents/passenger.py` | Party size, deadline, delay cost, overnight tolerance, refund wish, direct-only wish, assistance | Which itineraries are acceptable and in what order; compensation it would accept for an overnight |
| Airport and Connection Agent | `agents/airport.py` | Minimum connection times, curfews, closures, transfer slots | Whether a connection is valid |
| Recovery Exchange Coordinator | `agents/coordinator.py` | None, protocol state only | Rounds, matching (CP-SAT over bids and offers), holds, escalation, waitlist, second chance |
| Constraint and Safety Verifier | `verifier.py` | None | Deterministic hard-rule checks before anything is booked |
| Human OCC Controller | `human.py`, dashboard | None | Approve, reject or modify escalated plans |

The objective every plan is scored by is
J(R) = λ1·stranded + λ2·delay + λ3·cost + λ4·unfairness + λ5·group splits + λ6·connection risk
(`objective.py`, weights in `config.py`).

---

## 3. One recovery, message by message

The protocol is Contract-Net style. Every message is typed (`messages.py`), goes over the event bus, is streamed
to the dashboard and is written to the run's JSONL trace.

```mermaid
sequenceDiagram
    autonumber
    participant Ops as Flight ops (simulator)
    participant X as Exchange coordinator
    participant A as Airline agents
    participant P as Passenger agents
    participant AP as Airport agent
    participant V as Verifier
    participant H as Controller

    Ops->>X: DISRUPTION_NOTICE (flight cancelled)
    X->>AP: build candidate itineraries (direct, 1 stop)
    AP-->>X: connections that meet minimum times
    loop each round, up to 5
        X->>A: CALL_FOR_CAPACITY (flights, seats needed, own-passenger demand, net debts)
        A-->>X: AIRLINE_OFFER (partial seats, price, partner_seats)
        A-->>X: PARTNER_REFUSAL (seats kept from other carriers' passengers)
        X->>P: offered itineraries
        P-->>X: PASSENGER_BID (ranked) or REJECT (reason)
        X->>X: CP-SAT assignment over bids and offered seats
        X->>P: PROVISIONAL_MATCH
        X->>A: SEAT_HOLD (atomic, expiring)
        X->>V: CONSTRAINT_CHECK
        alt plan passes and is under the cost threshold
            X->>A: COMMIT
            X->>P: COMMIT
        else plan is costly or splits the group
            X->>H: ESCALATION
            H-->>X: HUMAN_DECISION (approve, reject, modify)
        else plan breaks a rule
            X->>A: RELEASE
        end
    end
    X->>P: WAITLISTED (weather mode) or stranded with a reason
    X->>X: RENEGOTIATION (second chance for refused groups)
    X-->>Ops: RUN_FINISHED (metrics, interline ledger)
```

Messages outside this main sequence handle failures and change: `TIMEOUT`, `RETRY`, `AGENT_FAILURE`,
`AGENT_RECOVERED` (lost or late messages, silent agents), `SEAT_LOSS` (an aircraft swap shrinks a flight),
`FLIGHT_DELAYED` (a late first leg breaks connections), `PLAN_MODIFIED` (controller changed a plan),
`DEMAND_REPORT` (private per-airline demand feedback), `OFFER_REJECTED` (an offer broke the offer contract),
`PASSENGER_REQUEST` (portal or chatbot action), `CAPACITY_ADDED` (recovery flights after weather).

---

## 4. Inside the coordinator

```mermaid
flowchart TD
    S([Groups to recover]) --> R{Round ≤ 5 and<br/>groups left?}
    R -- no --> END{Weather mode?}
    END -- yes --> WL[Waitlist the rest<br/>WAITLISTED]
    END -- no --> ST[Strand the rest<br/>with a reason]
    ST --> SC{Stranded by a<br/>partner refusal?}
    SC -- "yes, and the refuser<br/>became more open" --> RN[RENEGOTIATION:<br/>one more negotiation]
    R -- yes --> CALL[Call for capacity<br/>per airline: own demand, net debts]
    CALL --> OFF[Offers checked against<br/>the offer contract and reciprocity]
    OFF --> BID[Passenger agents bid<br/>on offered itineraries]
    BID --> CPSAT[CP-SAT assignment:<br/>bids × offered seats,<br/>partner-seat limits,<br/>minimise J of R]
    CPSAT --> HOLD[Atomic hold on every leg]
    HOLD --> VER{Verifier}
    VER -- fail --> REL[Release seats]
    VER -- pass --> COST{Cost over threshold<br/>or group split?}
    COST -- yes --> ESC[Escalate to controller]
    COST -- no --> COM[Commit]
    REL --> R
    ESC --> R
    COM --> R
```

- **Matching:** each round one CP-SAT model assigns groups to the seats airlines offered that round, minimising
  J(R) with stranded passengers first. Groups it leaves out are tried in priority order on what remains.
  `matching = "greedy"` gives plain first-fit; weather mode uses it for strict triage.
- **Offers are binding for the round:** the coordinator never places more seats on a flight than its airline
  offered, and never gives seats an airline kept for its own passengers to another carrier's passengers.
- **Group splitting** needs the group's consent and always goes to the controller.
- **Failures:** a request is retried twice; an agent that still does not answer is declared failed for the round
  and only probed once in later rounds. Message loss and delay are seeded, so runs repeat exactly.

---

## 5. Safety layers

```mermaid
flowchart LR
    O[Airline offer] --> G1["Airline's own guard<br/>(never more than free,<br/>price inside its band)"]
    G1 --> G2["Exchange offer contract<br/>(own flight, not cancelled,<br/>within request, reciprocity)"]
    G2 --> M[Match]
    M --> G3["Atomic expiring hold<br/>(no seat race)"]
    G3 --> G4["Verifier<br/>(seats, connections, interline,<br/>deadline, curfew, one stop max,<br/>assistance buffer)"]
    G4 --> G5["Controller<br/>(cost threshold, splits)"]
    G5 --> B[Booked]
```

Five independent checks stand between an offer and a booking. Across every run and benchmark row the
hard-constraint violation count is 0. The verifier ablation (`flightrescue_no_verifier_no_passengers`) shows
what happens without the last automatic layer.

---

## 6. Gap 2: weather cancels most flights

*Requirement: unexpected weather cancels almost all flights.*

```mermaid
flowchart TD
    W["Weather at the hub<br/>weather_cancel_share, e.g. 0.9"] --> C["Cancel that share of today's hub<br/>departures in the window (08:00–20:00)<br/>each cancelled nonstop brings its own passengers"]
    C --> N["Open tomorrow's schedule<br/>(every flight copied +1 day, 80% sold)"]
    N --> T["Triage matching<br/>assisted → deadlines → larger groups"]
    T --> RR["Normal negotiation rounds"]
    RR --> Q{Seat found?}
    Q -- yes --> BK[Booked today or tomorrow]
    Q -- no --> WLQ["WAITLISTED<br/>(not stranded; refund still offered)"]
    WLQ --> CL["Weather clears (22:00)<br/>each carrier adds recovery flights<br/>CAPACITY_ADDED"]
    CL --> RE["Replan the waitlist only<br/>everyone else keeps their plan"]
```

| Piece | Where |
|---|---|
| Cancellations, next-day schedule | `data/generator.py: add_weather_cancellations, add_next_day_schedule` |
| Triage, recovery flights, replanning the waitlist | `simulation.py: _weather_clears`, `RunOptions.weather_*` |
| Waitlist instead of stranding | `agents/coordinator.py: recover(..., waitlist=True), _waitlist` |
| Metrics | `passengers_waitlisted`, `passengers_next_day`, `passengers_recovery_flight`, `weather_flights_cancelled` |
| Interfaces | `--weather`, `--weather-clears`, `--weather-pax`, `--recovery-flights`; `weather_cancel_share` in `POST /api/runs`; "Weather cancels" on the dashboard; benchmark scenario `weather_90` |

---

## 7. Gap 3: an airline refuses partner passengers

*Requirement: an airline may refuse another airline's passengers. Mitigate it and show why airlines should give
those passengers priority.*

Refusal is modelled as each airline's **private** choice. The exchange never sees the policy, only its effect
(fewer seats for partners), and works around it with three mechanisms.

```mermaid
flowchart TD
    subgraph Airline["Airline agent (private)"]
        POL{"partner_policy"}
        POL -- accept --> ALL["All offered seats open<br/>to any passenger"]
        POL -- own_first --> OF["Own passengers first<br/>30% of free seats protected<br/>partners pay ≥ 1.2× base"]
        POL -- refuse --> RF["No seats for<br/>other carriers' passengers"]
        DEBT["Net debt to partners<br/>(from the ledger)"] --> OVR["Must open that many<br/>seats to partners<br/>at normal prices"]
    end

    ALL --> OFFER["AIRLINE_OFFER<br/>partner_seats = None"]
    OF --> OFFER2["AIRLINE_OFFER<br/>partner_seats = N"]
    RF --> PR["PARTNER_REFUSAL<br/>(flight, seats withheld, reason)"]
    OVR --> OFFER2

    subgraph Exchange["Exchange"]
        CHK["Reciprocity check:<br/>partner seats across the call<br/>≥ seats owed, or OFFER_REJECTED"]
        ROUTE["Route around refusals:<br/>bids, CP-SAT partner-seat limit,<br/>splits, self-service, controller"]
        LED["Interline ledger<br/>prior debts + this run's<br/>partner seats, netted"]
        SEC["Second chance:<br/>RENEGOTIATION when the refuser<br/>owes seats or softens its policy"]
    end

    OFFER --> ROUTE
    OFFER2 --> CHK --> ROUTE
    PR --> ROUTE
    ROUTE --> LED
    LED -- "next disruption" --> DEBT
    ROUTE --> SEC
```

**1. Work around the refusal.** Each airline is told only how many of the requested seats are for its own
passengers. Seats it keeps for them are never given to other carriers' passengers anywhere: bids, the CP-SAT
assignment (a per-flight partner-seat constraint), group splits, portal options and controller changes.
Groups left stranded are labelled `partner refused: <carriers>`.

**2. Reciprocity ledger.** `RunOptions.interline_ledger` (`{"UA->AA": 40}` means UA owes AA 40 seats). The
coordinator adds the partner seats booked in this run and nets debts per pair. An airline that owes seats must open
that many to partners across one call's offers, whatever its policy. The exchange holds the ledger, so it can check
the total itself and reject offers that break it, without seeing any inventory.

**3. Second chance.** A refusal is not final. When a refusing airline becomes more open (it now owes partners
seats, for example after the controller approves its own passengers' partner seats, or it changes its policy),
every group it refused is renegotiated through the normal protocol (`RENEGOTIATION`). A group is retried only when
something changed, so it never loops.

**Why airlines should accept (the incentive).** Seats given to a partner are paid at a transfer price above their
value to the airline (`partner_surplus` in `evaluation/economics.py`). Refusing sets that surplus to 0, and under the
ledger the seats are owed back in the airline's own next disruption. The learning experiment
(`evaluation/learn_policy.py`) lets each airline try policies with an epsilon-greedy bandit and learn from its own
money: partner surplus, minus transfer prices paid, minus a care cost for each own passenger stranded.

| Piece | Where |
|---|---|
| Partner policy, own-demand cap, debt override | `agents/airline.py` (`partner_policy`, `_partner_cap`, `respond_to_call`) |
| Routing around refusals, ledger, reciprocity check, second chance | `agents/coordinator.py` (`_room`, `_partner_block`, `ledger`, `debts`, `_check_reciprocity`, `second_chance`) |
| Run options, live policy change, metrics | `simulation.py` (`airline_policies`, `interline_ledger`, `set_airline_policy`, `_refusal_metrics`) |
| Study and learning | `evaluation/refusal.py` (`python main.py refusal`), `evaluation/learn_policy.py` (`python main.py learn-policy`) |
| Interfaces | `--airline-policy`, `--ledger`, `--then-policy`; `airline_policies`, `interline_ledger` in `POST /api/runs`; `POST /api/runs/{id}/airlines/{carrier}/policy`; replay narration on the dashboard |

---

## 8. Gap 5: direct and transit alternatives

*Requirement: define the alternatives the system suggests, direct and transit.*

```mermaid
flowchart TD
    G["Flight graph<br/>graph.py, routing.py"] --> D["Direct:<br/>one flight origin → destination"]
    G --> T["Transit:<br/>two flights, one change at a hub<br/>(never more than one stop)"]
    T --> MCT{"Hub minimum<br/>connection time met?<br/>assisted: at least 90 min"}
    MCT -- no --> X1[Dropped by the airport agent]
    MCT -- yes --> TIGHT{"Within 30 min<br/>of the minimum?"}
    TIGHT -- yes --> TG["Tight: legal, counts as<br/>one more connection in ranking"]
    TIGHT -- no --> OK[Safe connection]
    D --> RANK["One ranking:<br/>passenger utility + J(R) connection risk"]
    TG --> RANK
    OK --> RANK
    RANK --> PREF{"Group wants<br/>direct only?"}
    PREF -- yes --> DO[Transit options rejected<br/>by the passenger agent]
    PREF -- no --> BEST[Best option wins:<br/>direct unless a connection<br/>arrives clearly sooner]
```

The full rules, settings and evidence are in [PROJECT_DETAILS.md](PROJECT_DETAILS.md#direct-and-transit-alternatives).

---

## 9. Passenger self-service (portal and chatbot)

```mermaid
sequenceDiagram
    participant U as Passenger
    participant Po as Nexus Air portal
    participant L as LLM (optional)
    participant X as Exchange passenger API
    participant A as Airline agents
    participant P as Passenger agent
    participant V as Verifier
    participant H as Controller

    U->>Po: "I only want direct flights"
    Po->>L: chat turn + tool list
    L-->>Po: tool call: update_preferences(max_connections=0)
    Po->>X: POST /passengers/{pnr}/preferences
    U->>Po: "show me other flights"
    Po->>X: GET /passengers/{pnr}/options
    X->>A: fresh CALL_FOR_CAPACITY
    A-->>X: offers
    X->>P: filter by the group's own rules
    X->>V: check each option
    X-->>Po: up to 6 verified options
    U->>Po: confirms one option
    Po->>X: POST /passengers/{pnr}/choose
    X->>X: atomic hold, verifier
    alt above the cost threshold
        X->>H: ESCALATION (booking kept meanwhile)
    else
        X-->>Po: COMMIT, new itinerary
    end
```

---

## 10. Evaluation pipeline

```mermaid
flowchart LR
    M["Scenario matrix<br/>sizes, loads, stress,<br/>weather_90, information sweep"] --> RUN["runner.py<br/>every method,<br/>same seeds"]
    RUN --> FR[FlightRescue + ablations]
    RUN --> BL["Baselines: FIFO, single agent,<br/>airlines alone, oracle,<br/>stale central"]
    FR --> ROWS[("benchmark rows<br/>runs/benchmark.json + DB")]
    BL --> ROWS
    ROWS --> ST["stats.py<br/>paired bootstrap 95% CI,<br/>permutation test, Holm"]
    ST --> REP["python main.py report<br/>tables + figures"]
    ST --> BP[Dashboard benchmark page]
    REF["refusal.py"] --> RJ[("runs/refusal.json")]
    LP["learn_policy.py"] --> LJ[("runs/learn_policy.json + .png")]
```

Every method gets the same `Scenario`, the same hard rules and the same metrics. Central planners see only the
public booking record and each plan is confirmed by the passenger agent; the oracle has full information and is
the upper bound. See [REPORT.md](REPORT.md) for the results.

---

## 11. Storage

| What | Where |
|---|---|
| Runs, options, metrics, per-passenger assignments, approval decisions, benchmark results | SQLite, `runs/flightrescue.db` (`FLIGHTRESCUE_DB` to change) |
| Every protocol message of a run | JSONL trace, `runs/<run_id>.jsonl`, also `GET /api/runs/{id}/trace` |
| Latest benchmark, refusal study, learning experiment | `runs/benchmark.json`, `runs/refusal.json`, `runs/learn_policy.json` |
| Live seat holds during a negotiation | In-memory SQLite per run (`holds.py`) |
| Cached slices of public data | `data/processed/` |

`runs/` is not committed; every number in the docs can be regenerated from the commands in the report.

---

## 12. Code map

```
project/
├── main.py                    CLI: serve, portal, simulate, benchmark, report, refusal, learn-policy, prepare-data, initdb
├── flightrescue/
│   ├── models.py              Flight, PassengerGroup, Offer, Itinerary, Assignment (shared contract)
│   ├── messages.py            protocol message types (shared contract)
│   ├── config.py              objective weights, protocol settings, thresholds
│   ├── simulation.py          one run: scenario, agents, disruptions, weather, metrics
│   ├── bus.py                 event bus, JSONL trace, simulated loss and delay
│   ├── holds.py               atomic expiring seat holds
│   ├── verifier.py            hard-constraint checks
│   ├── human.py               approval queue
│   ├── objective.py           J(R) and class fairness
│   ├── policy.py              EU261 / US DOT recommendations
│   ├── routing.py, graph.py   direct and one-stop itineraries, route labels
│   ├── db.py                  results database
│   ├── agents/                airline, passenger, airport, coordinator, ablation switches
│   ├── baselines/             FIFO, single agent, airlines alone, oracle, stale central
│   ├── data/                  synthetic generator, BTS / OurAirports loaders
│   ├── evaluation/            metrics, runner, stats, plots, stress, economics, refusal, learn_policy
│   └── api/app.py             REST + SSE
├── frontend/                  React dashboard (live replay, approvals, history, benchmark)
├── portal/                    Nexus Air website and chatbot
└── tests/                     pytest suite (272 tests)
```

---

## 13. Design decisions

| Decision | Why |
|---|---|
| Agents reveal partial offers, never inventory | Airlines will not share inventory with a competitor-run system; the exchange must work on what they choose to show |
| Each airline optimises its own offer with CP-SAT | The airline's revenue logic stays inside the airline; the exchange only matches |
| One CP-SAT assignment per round at the exchange | Finds the matching that strands fewest passengers, using only bids and offers |
| Atomic expiring holds before any check | Two groups can never book the same last seat |
| Deterministic verifier after every hold | Agents can be wrong or adversarial; the rules are checked independently |
| Human approval above a cost threshold | Costly and policy-sensitive decisions stay with a person, with an audit trail |
| Seeded randomness, logical time | Every run, including lost messages and failures, can be replayed exactly |
| Partner policy is private; the ledger is held by the exchange | Refusal is modelled honestly as a business choice, and reciprocity can be enforced without seeing inventory |
| Waitlist instead of stranding in weather mode | When capacity collapses, more capacity is expected; a group keeps its place and is still offered a refund |
| Never more than one stop | Two-stop itineraries multiply misconnection risk; the verifier enforces it for every method |
