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
- Direct and transit alternatives (see "Direct and transit alternatives" below): the exchange offers both, at most
  one stop, and every itinerary is labelled direct or transit with its stop and connection time.
- Unexpected weather (see "Unexpected weather" below): most of a hub's departures can be cancelled at once.
  Tomorrow's flights open, seats go in triage order, groups with no seat yet are waitlisted instead of stranded, and
  recovery flights are added when the weather clears.
- Airline partner refusal (see "Airline partner refusal" below): each airline has a private policy towards other
  carriers' passengers. The exchange routes around refusals, enforces a reciprocity ledger, and gives refused groups
  a second chance when the refusing airline becomes more open.
- Dashboard: live event stream, step-by-step replay, objective weight presets, human approval queue, run history,
  benchmark page.
- Passenger portal (`project/portal`): a fictional airline website, Nexus Air, run as a separate service. Passengers
  retrieve their booking, see verified alternatives, switch flights or request a refund, by buttons or through a
  chatbot with optional voice. It calls only the exchange's passenger API (below); changes go through fresh
  airline offers, the passenger agent's own filter, an atomic hold, the verifier and, above the cost threshold,
  the controller. Bookings and refunds need the passenger's confirmation.

## Direct and transit alternatives

The alternatives the exchange suggests are **both direct flights and transit flights**, defined as follows
(`flightrescue/routing.py`):

- **Direct:** one flight from the passenger's origin to their destination.
- **Transit:** two flights with one change of plane at a hub. Never more than one stop: this is a system rule
  (`routing.MAX_CONNECTIONS`). The flight graph never builds two-stop routes, the verifier rejects any plan with
  more than one change of plane (`max_connections` violation), and the comparison baselines follow the same rule.
- **Connections:** every change of plane must meet the hub's minimum connection time. The airport agent drops
  shorter ones while itineraries are built, and the verifier re-checks them before booking. Passengers who need
  assistance also need at least 90 minutes to connect. A connection within 30 minutes of the minimum is marked
  **tight**: it is legal, but a late first flight could break it.
- **Ranking:** direct and transit options compete in the same ranking. Each connection costs the passenger agent
  utility (more for assisted and elite travellers), and J(R) charges a connection-risk term. So a direct flight
  wins unless a connection arrives clearly sooner or no direct seat is left.
- **Safer connections** (`ProtocolConfig.safe_connections`, on by default): a tight change of plane counts as one
  more connection, both in the passenger agent's ranking and in J(R). So when arrival times are close, a connection
  with time to spare wins. On 10 seeds x 6 scenarios this roughly halved tight connections, for example from 30.5
  to 19.6 passengers per run with three airlines hit at once, with recovery and delay unchanged.
- **Long waits:** a wait of more than 4 hours at the hub is labelled "long wait". An optional hard limit exists
  (`max_layover_minutes`, `--max-layover`) but is off by default. A 4-hour limit cost up to 1.5 points of
  recovery and about 30 minutes of mean delay, because a long wait was often still the earliest way to arrive.
- **Late first flight (missed connection):** after round 1, the booked first legs carrying the most transit
  passengers can be announced late (`inbound_delay_events`, `inbound_delay_minutes`; `--late-first-legs`,
  `--late-minutes`; "Late first flights" on the dashboard). The simulator sends `FLIGHT_DELAYED` and re-checks every
  booking on that flight against the new times:
  - Connection still at least the hub's minimum (plus 30 min for assisted travellers): the booking is kept.
  - Direct passengers, or passengers whose delayed flight is their last leg: they simply arrive later.
  - Connection broken, or the later arrival misses the group's deadline: the seats go back and the group is
    replanned in the next round, like seat loss.

  `passengers_misconnected` counts the passengers whose connection broke. With two first legs 60 minutes late
  (10 seeds), about 10 passengers per run missed a connection. About 95% of them were rebooked with 90 passengers,
  80% with three airlines hit, and 40% with 250 passengers, where seats are scarce. Rule violations were 0. Safe
  connections barely change this, because a 60-minute delay is larger than the 30-minute "tight" margin. This event
  is not in the baseline benchmark, because the central planners do not model it.
- **Passenger's choice:** a group can ask for direct flights only (`PassengerGroup.max_connections = 0`; the
  default 1 allows one stop), through the portal, the chatbot ("I only want direct flights") or
  `POST /api/runs/{id}/passengers/{pnr}/preferences {"max_connections": 0}`. Its passenger agent then refuses every
  transit option ("direct flights only"). This is a preference, not a verifier rule. Assisted travellers keep their
  own rules: at most one connection and 90 minutes to connect.
- **Generated passengers:** the `direct_pref` preference profile makes 20% of groups, plus every group whose delay
  cost is in the top quartile (business travellers), ask for direct flights only. It uses its own random stream, so
  everything else stays as generated. In the `strict` profile every group has a deadline and wants direct flights
  only. The default `mixed` profile is unchanged.
- **Network setting:** `ProtocolConfig.max_connections` is 1 (the default: direct and one-stop) or 0 (direct
  flights only). The same setting is available as `--max-connections` on the CLI, `max_connections` in
  `POST /api/runs` and "Alternatives offered" on the dashboard.
- **Shown everywhere:** every `PROVISIONAL_MATCH` and `COMMIT` message carries `route`: "direct" or
  "1 stop via DEN", so the event log and the replay say which kind each booking is. Each itinerary in the API
  carries a `route` field: type, stops, airports, connection minutes and whether it is tight. The portal shows
  "Direct" or "1 stop via Denver · 1 h 20 min to change planes". Run metrics count `passengers_direct`,
  `passengers_one_stop`, `direct_share_pct` (direct as a share of rebooked passengers) and
  `passengers_tight_connection`.

With the default settings, seed 42 gives the same recovery as before this work (67.78% base, 91.11% high load).
Seed 42 rebooks 53 direct and 6 one-stop passengers (90% direct) in the base case, and 69 direct and 11 one-stop
(86% direct) under high load.

**Why both.** On 10 seeds per scenario, the same seeds for both policies:

| Scenario | Recovered (`max_connections` 1 → 0) | Mean delay, min (1 → 0) | Transit share with 1 |
|---|---|---|---|
| 90 passengers, high load | 99.6% → 99.6% | 285 → 414 | 36% |
| 250 passengers, high load | 75.4% → 43.9% | 443 → 442 | 46% |
| 2 cancellations | 97.8% → 92.0% | 315 → 448 | 42% |
| 3 airlines hit at once | 95.2% → 50.6% | 411 → 444 | 50% |
| 30% seat loss | 99.6% → 93.6% | 289 → 430 | 42% |
| An airline fails | 95.9% → 56.7% | 433 → 446 | 45% |

Direct flights alone run out quickly: recovery falls by up to 45 percentage points, and even when everyone fits they
add about two hours of delay, because a one-stop itinerary often arrives sooner than the next free direct flight.
About one transit passenger in five had a tight connection. Rule violations were 0 under both policies.

## Unexpected weather

*Finale gap 2: unexpected weather cancels almost all flights.*

Weather mode is off by default (`RunOptions.weather_cancel_share = 0`). With a share above 0:

- **Cancellations** (`data/generator.py: add_weather_cancellations`). That share of today's departures from the
  disrupted hub inside `weather_window` (08:00 to 20:00) is cancelled, the disrupted flight among them. Each
  cancelled nonstop to the destination is full and brings its own passengers (`weather_passengers_per_flight`,
  default 40); cancelled one-stop legs only remove capacity. The choice uses its own random stream, so the base
  scenario stays exactly as generated.
- **Tomorrow's schedule** (`add_next_day_schedule`). Every flight of today is copied one day later (id suffix
  `D2`), with 80% of its seats already sold. A passenger may be rebooked tomorrow; `passengers_next_day` counts them.
- **Triage.** When capacity collapses, seats go strictly in the coordinator's priority order: assisted travellers,
  then groups with hard deadlines, then larger groups. Weather mode therefore switches matching to `greedy`, and
  says so in `RUN_STARTED`.
- **Waitlist, not stranding** (`coordinator.recover(..., waitlist=True)`). A group with no seat at the end of the
  rounds is `waitlisted` (`WAITLISTED` message): it keeps its place, is told why, and is still offered a refund.
  A passenger agent that never answered is still stranded, because nobody can be told.
- **The weather clears** (`simulation._weather_clears`, at `weather_clears_at`, default 22:00). Each carrier adds
  `recovery_flights_per_carrier` recovery flights (default 1, 180 seats) on the disrupted route (`CAPACITY_ADDED`).
  Only the waitlisted groups are replanned; everyone else keeps their plan. `passengers_recovery_flight` counts
  those who fly on one.
- **Metrics:** `weather_flights_cancelled`, `passengers_waitlisted`, `passengers_next_day`,
  `passengers_recovery_flight`. Waitlisted passengers do not count as recovered.
- **Interfaces:** `--weather 0.9`, `--weather-clears 22:00`, `--weather-pax 40`, `--recovery-flights 1` on the CLI;
  the same fields in `POST /api/runs`; "Weather cancels" on the dashboard. The benchmark scenario `weather_90` runs
  every method on the same weather. Central methods plan once, so they get tomorrow's flights but not the recovery
  flights added when the weather clears.

The oracle minimises J(R), where a stranded passenger costs 1000 and a minute of delay 1, so it prefers stranding to
a next-day trip of about 1500 minutes. In `weather_90` it is therefore not an upper bound on recovered passengers.

**Result** (seed 42, `--weather 0.9`): 28 flights cancelled, 490 passengers affected. 90.0% recovered before the
controller's approvals, 262 passengers rebooked on tomorrow's flights, 6 waitlisted, 0 stranded, 0 rule violations.
The groups left waitlisted rejected every offer, recovery flights included, on their own limits. Run-by-run figures
are in [REPORT.md](REPORT.md#5-gap-2-weather).

## Airline partner refusal

*Finale gap 3: an airline may refuse to accept another airline's passengers. The system must mitigate the
refusal and show why airlines should give those passengers priority.*

**Refusal is a private choice.** Each airline agent has a `partner_policy` in its private commercial rules
(`agents/airline.py`):

| Policy | What the airline does |
|---|---|
| `accept` (default) | Every offered seat may go to any passenger. Nothing changes from before this work |
| `own_first` | Own passengers first: 30% of free seats are protected (`own_first_protect_share`), and partners get seats only at 1.2× base price or more (`partner_min_price_level`). On scarce flights it quotes that premium, so the premium unlocks partner seats |
| `refuse` | No seats for other airlines' passengers |

Offers carry `partner_seats`: the most of the offered seats that other carriers' passengers may use (`None` means
anyone). Seats kept back are reported in a `PARTNER_REFUSAL` message (flight, seats withheld, reason), never the
free-seat count. The exchange never learns the policy itself.

**1. The exchange works around refusals** (`agents/coordinator.py`). In each call for capacity an airline is told
only how many of the requested seats are for its own passengers. Seats it keeps for them never go to another
carrier's passengers: not in bids, not in the CP-SAT assignment (a per-flight partner-seat constraint), not in group
splits, portal options or controller changes. Groups left stranded are labelled `partner refused: <carriers>`.

**2. Reciprocity ledger.** `RunOptions.interline_ledger` holds seats owed from earlier disruptions
(`{"UA->AA": 40}`: UA owes AA 40 seats). The coordinator adds this run's booked partner seats on top and nets each
pair (`ledger()`, `debts()`); each airline is sent only its own net debts. An airline that owes seats must open that
many to partners across one call's offers, at normal prices, whatever its policy. The exchange holds the ledger, so
it checks the total itself and rejects an offer set that breaks it (`OFFER_REJECTED`, "breaks reciprocity",
counted in `offers_breaking_reciprocity`), without ever seeing inventory. The final ledger is in `RUN_FINISHED` and
on every benchmark row.

**3. A refusal is not final (second chance).** A group stranded by a refusal is renegotiated through the normal
protocol (`RENEGOTIATION`) once a refusing airline becomes more open: it now owes partners seats (for example after
the controller approves its own passengers' partner seats), or it changes its policy. A group is retried only when
something changed, so a refusal never loops. Live runs: `POST /api/runs/{id}/airlines/{carrier}/policy`; CLI:
`simulate --then-policy UA=accept`.

**Why airlines should give partner passengers priority.**

- *Money now:* a partner pays a transfer price above the seat's value to the airline. `partner_surplus`
  (`evaluation/economics.py`) is that margin; refusing sets it to 0.
- *Seats later:* under the ledger, seats taken from partners are owed back in the airline's own next disruption.
- *Real practice:* Delta ended its interline agreement with American in 2015, citing the imbalance of IROPS
  passengers transferred, which is what the ledger addresses. IATA Resolution 735d governs involuntary rerouting
  between carriers, and the accepting carrier is paid through interline settlement. The US DOT customer-service
  dashboard lists the airlines that commit to rebook on other carriers at no cost.
- *Learning experiment* (`evaluation/learn_policy.py`, `python main.py learn-policy`): each airline picks its policy
  per hub-wide disruption with an epsilon-greedy bandit (exploration 0.4 falling to 0.05) and learns only from its
  own money: partner surplus, minus transfer prices it paid, minus a care cost of 400 per own passenger stranded.
  It runs with and without the ledger, offline only; recovery itself stays deterministic. The stored result is
  **inconclusive**: without the ledger AA learned `refuse`, UA `own_first` and WN `accept`; with the ledger all three
  learned `refuse`, which under the ledger behaves like strict tit-for-tat (give exactly what is owed). The
  `accept` arm was tried only 3 to 4 times for some airlines, so the estimates are noisy. Treat it as a tool for
  testing policies, not as evidence.

**Results** (`python main.py refusal --seeds 5`, stored in `runs/refusal.json`; federated system, a simulated
controller approves escalated plans, 5 seeds):

| Case | Variant | Recovered % | Stranded by refusal | Partner surplus |
|---|---|---|---|---|
| 250 passengers, high load | all accept | 73.2 | 0 | 27,517 |
| 250 passengers, high load | UA own_first | 68.6 | 78.6 | 23,463 |
| 250 passengers, high load | UA refuses | 39.6 | 151.0 | 0 |
| 250 passengers, high load | UA refuses, owes AA 40 | 56.7 | 108.2 | 10,416 |
| 3 airlines hit, high load | all accept | 94.2 | 0 | 35,239 |
| 3 airlines hit, high load | UA own_first | 94.3 | 7.4 | 16,629 |
| 3 airlines hit, high load | UA refuses | 94.3 | 7.4 | 16,629 |
| 3 airlines hit, high load | UA refuses, owes AA 40 | 94.2 | 8.0 | 30,543 |

Hard-constraint violations were 0 in every run. When UA refuses, recovery at 250 passengers falls from 73.2% to
39.6%; a 40-seat debt to AA wins back 17 points. When three airlines are hit at once, each carrier has its own
passengers to carry, so a refusal costs little recovery but halves partner surplus. Second chance on seed 42 (90
passengers, high load, 2 cancellations, UA refuses, then accepts): 7 refused groups renegotiated, 10 of 10 passengers
rescued, recovered 57.78% → 68.89%.

**Metrics** (all 0 by default): `partner_seats_withheld`, `passengers_blocked_by_refusal` (groups a refusal touched
at least once; it counts almost every group when one airline refuses, so quote `passengers_stranded_by_refusal`
instead), `passengers_stranded_by_refusal`, `offers_breaking_reciprocity`, `passengers_second_chance`,
`passengers_rescued_second_chance`.

**Interfaces:** `simulate --airline-policy UA=refuse,WN=own_first --ledger "UA->AA=40" --then-policy UA=accept`;
`airline_policies` and `interline_ledger` in `POST /api/runs` (a malformed ledger gives 400); the dashboard replay
narrates `PARTNER_REFUSAL` and `RENEGOTIATION`. With default settings every metric and every assignment is
identical to before this work (checked on seed 42, seed 42 high load, seed 3 with three airlines hit, and seed 7
with 250 passengers at high load).

## Agents

| Agent | Module | Private state | Decides |
|---|---|---|---|
| Airline Inventory Agent (one per carrier) | `agents/airline.py` | Seat inventory, cost model, commercial rules, partner policy, seats owed to partners | Which requests to accept, how many seats other carriers' passengers may use, and at what simulated transfer price |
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
- Scarcity (from round 2, when the exchange reports that the first offers did not cover demand): each price
  level reveals its own share of the free seats (85% at 1.0× up to 100% at 1.3×), the per-call budget is lifted,
  and the airline may add seats from its private reserve at `RESERVE_PREMIUM` (1.6×) its base price. The offer
  carries the average price per seat. The exchange never learns the reserve; the airline decides whether to sell.
  `ProtocolConfig.reserve_release = False` turns this off.
- Demand feedback (`ProtocolConfig.demand_feedback`, off by default): from round 2 the exchange sends each airline
  a private `DEMAND_REPORT` on its own flights only: seats offered and taken last round, and seats still wanted by
  unserved groups. Those come from the groups' bids and from the unoffered itineraries each passenger agent says
  it would accept (`also_wanted` in its bid; only "acceptable or not" leaves the agent). The airline then applies
  scarcity flight by flight instead of everywhere. A flight is "hot" if more seats are wanted than last round's
  offer has left: the scarcity rules above apply. It is "covered" if the leftover offer is enough: same rules, but
  never more seats than last round. It is "cold" if nobody took the offer and nobody is waiting: no more seats than
  last time, at the lowest price level. With `demand_feedback = False` the airline hears only the blanket "seats
  are scarce" from round 2, as before.
- Offer contract: every offer passes the airline's own guard before it leaves (never more seats than are free or
  were asked for, never a price outside the airline's band) and the exchange's check when it arrives (own and
  requested flight, not cancelled, seats within the request, a valid price and hold time, no older version). An
  offer that fails is dropped with an `OFFER_REJECTED` message to that airline. Runs report `offers_guarded` and
  `offers_rejected`; both are 0 for the built-in airlines.
- The offer is binding for the round: the coordinator never places more seats on a flight than its airline
  offered in that round (before 29 Nov it only checked each group against the offer, so several groups together
  could take more seats than were offered, including the airline's reserve).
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
  always needs controller approval. The coordinator calls it when no whole-group option is left, over the seats
  still offered (including itineraries too small for the whole group), holds every part in one atomic hold, checks
  each part, never lets parts that share a leg exceed what was offered on it, and escalates the split. A split plan
  is stored in `Assignment.parts`; metrics count each part with its own size, delay and cost (`groups_split`).
- Overnight compensation (`voucher_ask`): a group whose only objection to an itinerary is an overnight arrival
  states what compensation would make it accept (hotel and meals plus its own value of the lost evening, from its
  private delay cost). Deadlines and assisted-travel limits are never traded for money, and an assisted group is
  never asked. When a group finds nothing acceptable, the coordinator lets it bid on up to three compensated
  itineraries, with the ask added to the price per seat (so J(R), cost and the approval threshold include it).

**Airport and Connection Agent** (`agents/airport.py`).

- Minimum connection times, airport closures, curfews (they may wrap midnight) and hours with no spare
  transfer slots.
- `connection_ok` applies all of these while candidate itineraries are built, so bad connections are dropped
  before any seats are held. `itinerary_ok` also checks direct flights.
- The curfew table is shared with the verifier.

**Coordinator matching** (`agents/coordinator.py: _optimal_choices`). Each round the coordinator solves one
CP-SAT assignment over every group's bids (up to 12) and the seats each airline offered that round, minimising
J(R) with stranded passengers first. It uses only offers and bids, no private state. That choice is tried first;
holds, the verifier and escalation then run as before, and groups the model left out are tried in priority order
on what remains. `ProtocolConfig.matching = "greedy"` restores the old first-fit matching.

**Hub-wide disruptions** (`data/generator.py: add_hub_disruption`, `RunOptions.hub_cancellations`). Weather can
cancel several carriers' flights at once: the first morning nonstop of each other carrier is cancelled together
with the disrupted flight, each full and with its own passengers. Every group keeps the carrier it was booked with,
and that carrier's interline agreements decide its partners (coordinator, verifier and baselines). Recovery starts
at the earliest cancelled departure.

**Market and outages.** The market does not stop during recovery. `ProtocolConfig.background_sales_per_minute`
lets other customers buy unheld free seats after every negotiation round (2 logical minutes each); holds and
bookings are never taken. `RunOptions.outage_minutes` takes the planning system down when the disruption hits:
a central system starts only after it, while seats sell and flights depart; the exchange's coordinator fails over
after `failover_minutes` (2), because the protocol state lives in the holds and the message log. One sales rate,
`config.MARKET_SALES_PER_MINUTE` (0.2% of capacity per minute, 12% per hour), is used for the stale-data snapshot,
for sales during a negotiation and for outages; `HIGH_MARKET_SALES_PER_MINUTE` (1%/min) is the sensitivity case.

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
- `verifier=False`: the coordinator skips CONSTRAINT_CHECK and commits every held plan. Every benchmark row of the
  federated system carries `rule_violations`, the delivered plans that break a hard rule when re-checked after the
  run (0 with the verifier on).

Further switches in `ProtocolConfig`: `matching` ("optimal" or "greedy"), `max_connections` (1 or 0), `safe_connections`, `max_layover_minutes`, `reserve_release`, `demand_feedback`,
`vouchers`, `group_splitting`. All are also fields of `POST /api/runs` and controls on the dashboard.

## Comparison systems and evaluation

Every method is given the same `Scenario` and the same hard rules (interline permission, connection times,
deadlines, curfews, assisted-travel and overnight rules, refunds), and is scored with the same metrics.

| Method | What it is |
|---|---|
| `flightrescue` | The federated system: airline, passenger and airport agents negotiating through the coordinator |
| `fifo` | Central, booking-reference order, earliest legal itinerary that still has seats |
| `single_agent` | One planner that sees all sellable inventory and plans alone with no negotiation: groups in priority order, each given the legal itinerary with the lowest J(R). It plans from the public booking record and has each plan confirmed by the passenger (see "Public view" below). Deterministic; it uses no language model |
| `single_agent_informed` | The same planner reading every passenger's private preferences directly, as the baselines did before 29 Nov. Shows what that information is worth; not a realistic opponent |
| `airlines_alone` | The status quo: every disrupted airline replans its own passengers alone (single-agent planner) on the same view of partner seats; bookings reach partners interleaved, and failed ones are replanned on what is left, twice. Equal to the single agent when one carrier is disrupted |
| `oracle` | Full information. A global CP-SAT model chooses one itinerary per group (or stranded) to minimise the linear terms of J(R) under every flight's true free seats. An upper bound only when `solver_status` is OPTIMAL: at 10 s it can stop with a FEASIBLE plan on large cases. Started from a greedy plan, so a short time limit never returns nothing |
| `stale_central` | The oracle's optimiser working from an out-of-date snapshot (seats sold since, at `MARKET_SALES_PER_MINUTE`) with a share of partner inventory hidden, then replayed against the true seats; groups whose planned seats are gone are stranded and counted in `replay_failures` |
| `flightrescue_no_negotiation`, `_no_passengers`, `_no_negotiation_no_passengers` | Ablations: airlines post every free seat at the base price; passenger agents express no preferences and nobody opts for a refund |
| `stale_central_retry` | The stale-data planner that replans the groups whose seats turned out to be gone, on a new (equally stale) snapshot, up to 3 times. Each retry is counted in `passengers_replanned` |
| `stale_age_NN`, `stale_hidden_NN` | Information sweep: the stale-data planner with NN minutes of staleness and nothing hidden (0, 5, 10, 20, 30), or fresh data with NN% of partner flights hidden (0, 30, 60, 90); `stale_age_05_high`, `_10_high` at the 1%/min sales rate |
| `flightrescue_no_verifier_no_passengers` | Ablation: no constraint check and no passenger preferences, so nothing but the verifier would stop a rule-breaking plan |

**Scenarios** (proposal 5.3). Every scenario runs every method on the same seeds.

- Size: 30, 90, 250 and 500 passengers, normal and high load.
- Stress, at 90 passengers and high load (with spare seats everywhere every method recovers everyone and the
  stress shows nothing): 2 and 4 cancellations; seat loss of 5%, 15% and 30%; 20% and 50% lost messages; 3 s message
  delay; a failed airline; strict and flexible passengers (strict passengers now also want direct flights only; the
  stored `prefs_strict` results predate that); a hub-wide disruption of 3 carriers (`hub_3`, 270
  passengers); market sales during the negotiation (`market_sales`, `market_sales_high`); a 30-minute outage
  (`outage_30`, `outage_30_high`); unexpected weather cancelling 90% of the hub's departures (`weather_90`).
- Scale (`--scale`, not in the default matrix): 1000 passengers at normal and high load, and a hub-wide disruption
  with 300 passengers per cancelled flight.
- Information: the information sweep at 90 passengers and high load, next to FlightRescue and the oracle.

The same matrix can run on real flights with `--data-source bts`.

**Stress events for the central methods** (`evaluation/stress.py`). The baselines face the same events as the
federated system, following the simulation's own rules:

- Failed airline: nobody can book its seats, so a central planner cannot plan onto them. It is down from the
  start (a central plan has no later round to fail in).
- Seat loss: after the first plan, the two busiest flights in that plan lose all their spare seats plus the given
  share of the seats the plan put on them. The most recently planned groups are bumped (last in, first out, as in
  `holds.py`) and replanned.
- Extra cancellations: the flight carrying the most rebooked groups is cancelled and its groups are replanned on
  what is left, until the given number of flights is cancelled.
- Lost and delayed messages only exist in a message protocol, so they leave the central methods unchanged. The
  comparison then shows what the protocol costs.
- Strict passengers must arrive within 6 hours and never overnight; flexible passengers have no deadline and
  accept an overnight arrival (`apply_preferences` in `data/generator.py`). Flights and party sizes stay the same.

After a later disruption the oracle is no longer an upper bound: it replans with full knowledge of the present,
not of the events still to come.

**Airline reserves.** Each airline keeps a few seats per flight back (its private `reserve_seats`, 0 to 4). An
airline never gives them to a central planner, so FIFO, the single agent and the stale-data planner can only book
the sellable seats (`baselines/common.py: sellable_seats`). In FlightRescue an airline may sell them itself, at a
premium, when the exchange reports scarcity (see the airline agent above). The oracle may use them, as the upper
bound. This is a modelling assumption: a bilateral, priced request is how reserve inventory is released, and a
central planner without a price mechanism has none.

**Public view of passengers** (`baselines/common.py: public_scenario, with_passenger_confirmation`). A central
planner sees what a booking record holds: party size, route, original flight, assistance requests and status
tier. Deadlines, overnight tolerance, delay cost and refund wishes are private. FIFO, the single agent and the
stale-data planners plan on that public view; each plan is then put to the passenger, who answers from their real
preferences. A refund-seeker takes the refund and the seats go back; a rejected plan is banned and the group is
planned again on what is left, up to two more times, then stranded. `passengers_rejected_plan` counts the
passengers who rejected at least one plan. The oracle keeps full information.

**Inventory revealed** (`inventory_revealed_pct`): the share of the network's free seats a method had to be shown.
For FlightRescue, the most seats any airline offered per flight; for a central planner, every sellable seat on the
flights it can see (all free seats for the oracle). Plot it against recovered % to show the privacy-efficiency
trade-off. `reserve_seats_released` counts the reserve seats airlines sold at the premium.

**Recomputation** (`passengers_replanned`, on every benchmark row): passengers whose plan was lost and had to be
made again, after a cancellation, seat loss or (for the stale-data planner with retries) a failed booking.

**Assumption to check:** the stale-data, market-sales and outage results depend on the assumed sales rate
(`config.MARKET_SALES_PER_MINUTE`, 0.2% of capacity per minute). It was 1% per minute (60% of a flight per hour)
before 29 Nov; that value is kept as the `_high` sensitivity case. Report both.

**Airline economics** (`evaluation/economics.py`). For every seat a partner airline gives to another carrier's
passenger: the transfer price it receives (vouchers excluded) and the value of the seat to it, from its private
cost model (base price x displacement factor x load², the load rising with each seat; a reserve seat valued as on
a full flight). The same rule for every method. Row keys: `partner_revenue`, `partner_displacement_cost`,
`partner_surplus`, `airlines_below_cost` and `interline_balance` (seats given minus taken per carrier: the balance a
seat-credit scheme between airlines would settle later). FlightRescue's higher transfer cost is revenue for the
partners, which is what makes releasing reserve seats worth it to them.

**Controller in batch runs.** Plans above the cost threshold wait for a human. A batch run has no human, so the
benchmark uses a simulated controller that approves them (`--no-auto-approve` turns this off; those passengers
then count as unrecovered). Without it the federated system looked several points worse on high-load runs we tried (94.7% against 100% over four seeds at 90 passengers).

**Statistics.** Methods are compared on the same seeds, so differences are paired: mean difference with a
paired bootstrap 95% interval, a paired permutation (sign-flip) test (exact up to 16 seeds), and Holm correction
across the comparisons. Only the methods that ran in a scenario enter its correction, and a comparison with no
pairs (NaN p-value) is left out. With few seeds the smallest possible p-value is large (4 seeds: 0.125), so use 30.
`python main.py report` writes the tables (Markdown, CSV) and figures (PNG) from the stored results.

## Data

| Source | Used for |
|---|---|
| BTS On-Time Performance (one operating day) | Real flights: carriers, schedules and distances for one route (default ORD to SFO) |
| BTS O&D Survey, DB1BMarket | Party sizes (passengers per record, capped at 6) and each carrier's median fare, from which the base transfer price is set (60% of the fare, clipped to $100 to $450) |
| OurAirports | Airport names and positions |
| Synthetic | Seat inventory and load, passenger attributes, airline reserve, interline agreements. The toy network is the default |

BTS times are local to each airport, so they are put on one timeline using each airport's offset, measured from
the data (arrival minus departure minus scheduled elapsed time). The network is the route's nonstop flights plus
one-stop options through up to three hubs that add at most 30% to the nonstop distance, for the three busiest
carriers on the route. Raw files are large, so each loader streams them once into a small cached slice in
`project/data/processed/`. Download steps are in `project/data/README.md`.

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
| Data | BTS On-Time Performance (real flights), BTS O&D Survey DB1BMarket (party sizes, fares), OurAirports, synthetic generator |
| Statistics and report | NumPy (bootstrap, permutation tests), matplotlib (report figures) |

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| GET | `/api/weights/presets` | Objective weight presets |
| POST | `/api/runs` | Start a run (seed, passengers, high load, cancellations, hub-wide cancellations, seat loss, late first legs, failed airline or passengers, message loss and delay, outage, market sales, priority, economy caps, matching, max connections, safe connections, max layover, reserve release, demand feedback, vouchers, group splitting, data source, weights, weather, airline partner policies, interline ledger) |
| GET | `/api/runs` | Run history (from the database) |
| GET | `/api/runs/{id}` | Status, metrics and assignments (live, or from the database) |
| DELETE | `/api/runs/{id}` | Delete a stored run |
| GET | `/api/runs/{id}/events` | Server-Sent Events stream of protocol messages |
| GET | `/api/runs/{id}/approvals` | Human approval queue |
| POST | `/api/runs/{id}/approvals/{approval_id}` | Approve or reject |
| POST | `/api/runs/{id}/approvals/{approval_id}/modify` | Replace the proposed plan with the controller's own flights (checked and committed, or refused with the reason) |
| POST | `/api/runs/{id}/airlines/{carrier}/policy` | An airline changes its partner policy after the run (`{"policy": "accept"}`); groups it refused are renegotiated at once and the result says how many were rescued |
| GET | `/api/runs/{id}/trace` | Download the run's full message log as JSON Lines |
| GET | `/api/benchmark` | Quick benchmark over a few seeds (stored) |
| GET | `/api/benchmark/latest` | Most recent stored benchmark: rows, a summary for the default scenario, a summary per scenario, and paired comparisons with p-values |
| GET | `/api/runs/{id}/passengers` | Bookings of a live run (portal demo panel) |
| GET | `/api/runs/{id}/passengers/{pnr}` | One booking: cancelled flight, current plan, stated needs |
| POST | `/api/runs/{id}/passengers/{pnr}/preferences` | Passenger states needs (arrival deadline, assistance, keep together, overnight) |
| GET | `/api/runs/{id}/passengers/{pnr}/options` | Fresh airline offers, filtered by the passenger agent and the verifier (up to 6) |
| POST | `/api/runs/{id}/passengers/{pnr}/choose` | Switch to an option: hold, verify, commit (or the controller above the threshold) |
| POST | `/api/runs/{id}/passengers/{pnr}/refund` | Take a refund; held or booked seats go back to the airlines |

## Third-party libraries, data and AI tools

All third-party resources used in the project are listed here, as the submission guidelines require.

**Python:** FastAPI, Uvicorn, Pydantic, python-dotenv, NetworkX, Google OR-Tools, NumPy, pandas, SciPy, matplotlib, pytest, HTTPX.

**JavaScript:** React, React DOM, Vite, @vitejs/plugin-react, Plotly.js.

**Data:** BTS On-Time Performance, BTS Origin and Destination Survey (DB1BMarket), OurAirports open data. Public US government and open data; no personal data. Raw files are not committed.

**AI models and services:** the exchange and its agents use none; the single-agent baseline is a deterministic planner, not a language model. The passenger portal's chatbot (`project/portal`) calls a language model through OpenRouter, by default Anthropic Claude Haiku 5.5 (`anthropic/claude-haiku-5.5`, set with `PORTAL_LLM_MODEL`), only to talk with the passenger and choose among its tools. It never decides feasibility: every change goes through the exchange's hold, verifier and controller, and bookings need the passenger's confirmation. The key is read from `OPENROUTER_API_KEY` in `project/.env` and never committed; without it the chat runs in guided mode with no model.

**AI coding assistants:** Claude Code (Anthropic) was used to draft the proposal formatting and the initial project boilerplate, and to help write the protocol resilience features (timeouts, retries, seat loss, controller modify) and their tests, and to help write the agent decision logic (airline CP-SAT model,
passenger utility and group splitting, airport constraints, class fairness, policy rules, ablation switches)
and its tests, and to help write the oracle, stale-data and single-agent baselines, the statistics, the benchmark
runner, the report plots, the real-data loaders and the dashboard changes, with their tests, and to help write the
optimal round matching, reserve release under scarcity, public-view baselines with passenger confirmation and the
inventory-revealed metric, the hub-wide disruption and airlines-alone baseline, market sales and outages,
overnight compensation, group splitting in the coordinator, airline economics, the verifier ablation and the
scale scenarios, with their tests, and to write the passenger self-service API and the Nexus Air portal with
its chatbot, with their tests.

## Limitations and ethics

- Seat inventory, load factors, passenger attributes, airline reserves and interline agreements are synthetic,
  even on real flights (BTS has no seat data: capacity follows stage length). Results describe simulated behaviour only.
- The O&D Survey is a 10% ticket sample from one quarter; "passengers per record" is used as a stand-in for
  party size, and fares are one-way market fares, not interline settlement prices.
- The oracle is an upper bound on the linear terms of J(R) only when it proves optimality; it does not model
  fairness. The market sales rate, the stale-data planner's hidden share, the reserve premium (1.6x), the voucher
  asks and the standard voucher (150 per passenger) are modelling assumptions, and results depend on them.
- Message loss and delay exist only in a message protocol; central methods are unchanged in those scenarios.
- Reserve seats are released only through the exchange's priced request: the model assumes an airline never gives
  them to a central planner. The central baselines' standard voucher is fixed, while passenger agents state their
  own ask; a central call centre that negotiated each voucher would narrow that gap.
- The system gives recommendations and policy checks. It is not a legal compliance tool or a booking authority.
- Priority rules can produce unfair outcomes; priority is configurable and the gap between classes is measured.
- Only synthetic identifiers are used. No names, contact details, passport numbers or payment data.
- No credentials are committed; secrets are read from `.env` only.
- Message delay and loss are simulated (logical time, seeded), not measured on a real network.
- Weather mode: the cancelled share, the next-day load (80%), the clearing time and the recovery flights (one
  180-seat flight per carrier) are assumptions. Central baselines plan once and never see the recovery flights.
- Partner refusal: seats opened to repay a debt to one partner can be used by any partner's passengers (one shared
  pool per offer). An airline could dodge reciprocity by offering fewer seats in total; the exchange cannot see
  inventory, so an audit at settlement would be needed. "Partner refused" means the group was refused at least once;
  it might have been stranded anyway. Central baselines ignore partner policies. The learning experiment is
  inconclusive (see "Airline partner refusal").
- Economy interline caps and the accessibility connection buffer are simple modelling assumptions, not
  airline rules. Curfews are enforced only once an airport has one set.
- A passenger agent that never answers leaves its group stranded; there is no fallback contact channel.
- Approval decisions need the live seat holds, so they can only be made while the run is in the server
  process that started it. After a restart, stored approvals are read-only.
