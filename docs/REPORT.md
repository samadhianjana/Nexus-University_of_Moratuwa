# Report: test runs and results

FlightRescue Exchange · Team Nexus, University of Moratuwa · 7 Dec 2026

This report records how the system was tested and what the results show, on `main` after every finale gap was
merged. Every number comes from a stored run: the test suite output, the run database and traces in
`project/runs/`, and the stored study files. The command that produced each result is given with it, so anyone
can run it again.

- [1. Summary](#1-summary)
- [2. Test suite](#2-test-suite)
- [3. End-to-end runs](#3-end-to-end-runs)
- [4. Live API and dashboard check](#4-live-api-and-dashboard-check)
- [5. Gap 2: weather](#5-gap-2-weather)
- [6. Gap 3: partner refusal](#6-gap-3-partner-refusal)
- [7. Gap 5: direct and transit](#7-gap-5-direct-and-transit)
- [8. Issues found and fixed during testing](#8-issues-found-and-fixed-during-testing)
- [9. Limitations of these results](#9-limitations-of-these-results)
- [10. Reproduce](#10-reproduce)

---

## 1. Summary

| Check | Result |
|---|---|
| Test suite | **272 passed** on `main` |
| End-to-end runs (11 scenarios, every gap alone and combined) | All finish; **0 rule violations** in every run |
| Live API and dashboard | Runs, approvals, policy change, validation, trace and event stream work; the dashboard builds and every view works in Chrome |
| Gap 2: weather | 28 flights cancelled, 490 passengers: **0 stranded**, 262 rebooked on tomorrow's flights, 6 waitlisted |
| Gap 3: partner refusal | A refusal cuts recovery from 73.2% to 39.6% (250 passengers, high load, 5 seeds); a 40-seat debt in the ledger wins back 17 points; a second chance rescued 10 of 10 refused passengers |
| Gap 5: direct and transit | Allowing one stop recovers up to 45 points more than direct only; direct only stays available on request |
| Issues found | Two replay labels, both fixed (section 8) |

The comparison with central planners (FIFO, single planner, airlines alone, stale data, oracle) is the stored
benchmark of 29 Nov, described in [PROJECT_DETAILS.md](PROJECT_DETAILS.md#comparison-systems-and-evaluation) and
shown on the dashboard's Benchmark page.

---

## 2. Test suite

```
cd project && pytest -q
272 passed, 1 warning
```

The suite ran on `main` (272 passed in 157 s) and again on this branch. The same command runs in GitHub Actions on
every pull request.

| Area | Test file | Tests |
|---|---|---|
| Agents: airline offers never exceed inventory, passengers reject past-deadline plans, no split without approval | `test_agents.py` | 20 |
| API: runs, approvals, modify, trace, passenger self-service, refusal options, policy change, validation | `test_api.py` | 20 |
| Baselines: every baseline returns the metric keys; the oracle is never worse than FIFO or the single agent | `test_baselines.py` | 15 |
| CLI commands and flags | `test_cli.py` | 8 |
| Data loaders (real BTS formats) and seeded scenario generation | `test_data.py` | 16 |
| Results database | `test_db.py` | 6 |
| Private demand reports and the offer contract | `test_demand_feedback.py` | 11 |
| Gap 5: direct and transit, one-stop rule, direct-only preference, late first legs | `test_direct_transit.py` | 16 |
| Atomic seat holds and seat loss | `test_holds.py` | 6 |
| Metrics on hand-built assignments | `test_metrics.py` | 14 |
| Gap 3: partner policies, routing around refusals, ledger, reciprocity check, study, learning, second chance | `test_partner_refusal.py` | 23 |
| Report figures and tables | `test_plots.py` | 5 |
| EU261 and US DOT recommendations | `test_policy.py` | 9 |
| Passenger portal and chatbot (guided mode) | `test_portal.py` | 12 |
| Benchmark runner and stored results | `test_runner.py` | 19 |
| Full simulations: failures, replanning, multiple cancellations, seat loss, outages | `test_simulation.py` | 39 |
| Statistics: bootstrap, permutation test, Holm correction | `test_stats.py` | 13 |
| Stress events for the central methods | `test_stress.py` | 9 |
| Gap 2: weather cancellations, next-day schedule, triage, waitlist, recovery flights | `test_weather.py` | 10 |

(271 test functions; one is parametrised, giving 272 tests.)

---

## 3. End-to-end runs

Each row is one run of `python main.py simulate <flags>` on `main`. The run id points to its stored metrics and
assignments in `runs/flightrescue.db` and its full message trace in `runs/<run id>.jsonl`. "With controller" are
plans waiting for the human controller: they count as recovered only once approved.

| Case | Flags | Run | Passengers | Recovered % | Rebooked | With controller | Refund | Waitlisted | Stranded | Direct % | Mean delay (min) | Rule violations |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Default | `--seed 42` | `685967d3` | 90 | 67.78 | 59 | 29 | 2 | 0 | 0 | 89.83 | 100.5 | 0 |
| High load | `--seed 42 --high-load` | `5e60a6d6` | 90 | 91.11 | 80 | 8 | 2 | 0 | 0 | 86.25 | 309.2 | 0 |
| Gap 2: weather 90% | `--seed 42 --weather 0.9` | `00e26f5f` | 490 | 90.00 | 416 | 43 | 25 | 6 | 0 | 64.66 | 873.3 | 0 |
| Gap 5: direct only | `--seed 42 --max-connections 0` | `c1cf69e2` | 90 | 100.00 | 88 | 0 | 2 | 0 | 0 | 100.00 | 155.0 | 0 |
| Gap 5: late first legs | `--seed 42 --high-load --late-first-legs 2 --late-minutes 60` | `18aa31ab` | 90 | 91.11 | 80 | 8 | 2 | 0 | 0 | 86.25 | 306.0 | 0 |
| Gap 3: all accept | `--seed 42 --passengers 250 --high-load` | `6f778890` | 250 | 59.20 | 135 | 38 | 13 | 0 | 64 | 74.81 | 416.7 | 0 |
| Gap 3: UA refuses | `... --airline-policy UA=refuse` | `96cfaaba` | 250 | 29.60 | 61 | 30 | 13 | 0 | 146 | 81.97 | 415.7 | 0 |
| Gap 3: UA refuses, owes AA 40 | `... --airline-policy UA=refuse --ledger "UA->AA=40"` | `d505e2b6` | 250 | 49.60 | 111 | 20 | 13 | 0 | 106 | 82.88 | 372.5 | 0 |
| Gap 3: second chance | `--seed 42 --high-load --cancellations 2 --airline-policy UA=refuse --then-policy UA=accept` | `82b459c7` | 90 | 57.78 → 68.89 | 50 | 28 | 2 | 0 | 10 → 0 | 76.00 | 458.1 | 0 |
| Gaps 2 + 3 + 5 combined | `--seed 42 --weather 0.9 --airline-policy UA=refuse,WN=own_first --ledger "UA->AA=20" --max-connections 0` | `25789225` | 490 | 90.00 | 416 | 24 | 25 | 25 | 0 | 100.00 | 945.4 | 0 |
| Stress: airline fails, 20% messages lost | `--seed 42 --high-load --failed-airline UA --message-loss 0.2` | `f569186b` | 90 | 68.89 | 60 | 28 | 2 | 0 | 0 | 80.00 | 421.9 | 0 |

What the runs show:

- **Rule violations are 0 in every run**, including the combined case with all three gaps switched on at once.
- **Default vs direct only:** with the default settings 29 passengers are on one-stop or costly plans waiting
  for the controller, so recovered shows 67.78% until they are approved. Direct-only plans on this seed need no
  approval, so all are recovered at once. That is a property of the approval rule, not a better result: across
  scenarios direct only recovers fewer passengers (section 7).
- **Gap 2:** 28 flights cancelled by weather, 490 passengers. 262 were rebooked on tomorrow's flights, 0 were
  stranded and 6 were waitlisted. Those 6 (3 groups) rejected every offer, recovery flights included, on their own
  limits; they stay on the waitlist with a refund offered.
- **Gap 3:** UA refusing partners halves recovery on this seed (59.2% → 29.6%, 146 passengers stranded by the
  refusal, 474 partner seats withheld). A 40-seat debt to AA brings it back to 49.6%. With the second chance, UA
  changing its mind rescues all 10 refused passengers (57.78% → 68.89%: "7 refused groups renegotiated, 10 of 10
  passengers rescued").
- **Combined:** weather, two non-accepting airlines, a ledger and direct-only together still strand nobody; the
  waitlist grows from 6 to 25 passengers and 1,172 partner seats are withheld.
- **Late first legs:** 5 passengers missed a connection and were replanned in the next round; outcomes match the
  high-load run.
- **Failures:** with UA's agent down and 20% of messages lost, retries and timeouts still give 68.89%, 0 stranded.

---

## 4. Live API and dashboard check

The exchange was started with `python main.py serve` and driven over HTTP, as the dashboard and portal do:

| Check | Result |
|---|---|
| `GET /api/health` | `{"status": "ok", "simulation": true}` |
| `POST /api/runs` with 250 passengers, high load, weather 0.5, UA refuses, UA owes AA 10, one stop allowed | Finished: 92.68% recovered, 0 stranded, 16 waitlisted, 16 weather cancellations, 0 rule violations |
| `GET /api/runs/{id}/approvals`, then approve all 4 | 200 each; recovered rises to 96.1%, 0 pending |
| `POST /api/runs/{id}/airlines/UA/policy {"policy": "accept"}` | 200; nothing to renegotiate in this run (no group was stranded by the refusal) |
| Invalid ledger `{"UA-AA": 5}` | 400 "bad ledger entry 'UA-AA'=5; use 'UA->AA': seats" |
| Invalid policy `"maybe"` | 422 |
| `GET /api/runs/{id}/trace` | 4,963 messages, including 143 `PARTNER_REFUSAL`, 14 `WAITLISTED`, 1 `CAPACITY_ADDED`, 4 `ESCALATION` and 4 `HUMAN_DECISION` |
| `GET /api/runs/{id}/events` | `text/event-stream` |
| Dashboard `npm run build` | Builds (the Plotly bundle-size warning is expected) |
| Dashboard in Chrome | Live run, replay, message log, approvals, history and stored-run replay all work (screenshots in the README) |
| Portal (`python main.py portal`) | Booking retrieval, new itinerary and chatbot in guided mode work against the same exchange |

---

## 5. Gap 2: weather

From the end-to-end run `00e26f5f` (`--seed 42 --weather 0.9`) and the live API run (section 4):

| | Weather 90%, 90 + 400 passengers | Weather 50%, 250 passengers, high load, UA refuses (API) |
|---|---|---|
| Flights cancelled by weather | 28 | 16 |
| Passengers affected | 490 | 410 |
| Recovered (before approvals) | 90.0% | 92.7% |
| Rebooked on tomorrow's flights | 262 | 246 |
| Waitlisted at the end | 6 | 16 |
| Stranded | 0 | 0 |
| Rule violations | 0 | 0 |

![Weather run replayed on the dashboard](images/gap2-weather.png)

- Nobody is stranded: a group with no seat is waitlisted and told why, with a refund still offered.
- Tomorrow's schedule absorbs most of the demand; seats go in triage order (assisted travellers, then deadlines,
  then larger groups).
- When the weather clears, recovery flights are added and only the waitlist is replanned. The groups left on the
  waitlist rejected every offer, recovery flights included, on their own limits (for example a deadline).

---

## 6. Gap 3: partner refusal

**Refusal study** (`python main.py refusal --seeds 5`, stored in `runs/refusal.json`; the federated system with a
simulated controller that approves escalated plans):

![Partner refusal: recovered % and partner surplus for four policies](images/refusal-study.png)

| Case | Variant | Recovered % | Stranded by refusal | Partner surplus | Rule violations |
|---|---|---|---|---|---|
| 250 passengers, high load | all accept | 73.2 | 0 | 27,517 | 0 |
| 250 passengers, high load | UA own_first | 68.6 | 78.6 | 23,463 | 0 |
| 250 passengers, high load | UA refuses | 39.6 | 151.0 | 0 | 0 |
| 250 passengers, high load | UA refuses, owes AA 40 | 56.7 | 108.2 | 10,416 | 0 |
| 3 airlines hit, high load | all accept | 94.2 | 0 | 35,239 | 0 |
| 3 airlines hit, high load | UA own_first | 94.3 | 7.4 | 16,629 | 0 |
| 3 airlines hit, high load | UA refuses | 94.3 | 7.4 | 16,629 | 0 |
| 3 airlines hit, high load | UA refuses, owes AA 40 | 94.2 | 8.0 | 30,543 | 0 |

- **A refusal is expensive for passengers.** When one disrupted airline needs partners, UA refusing cuts recovery
  from 73.2% to 39.6%.
- **The ledger mitigates it.** A 40-seat debt forces UA to open seats and wins back 17 points (56.7%).
- **Refusing costs the airlines money.** Partner surplus falls from 27,517 to 0 when UA refuses. When three
  airlines are hit at once, each carries its own passengers, so recovery barely moves, but partner surplus still
  halves; with the ledger it is mostly restored (30,543).
- **`own_first` is the middle ground:** only 4.6 points of recovery lost, most surplus kept, because the premium
  price unlocks partner seats on scarce flights. In the 3-airline case it behaved exactly like `refuse`, because
  every protected seat was needed by UA's own passengers.

**Learning experiment** (`python main.py learn-policy`, stored in `runs/learn_policy.json`): each airline picks a
policy per hub-wide disruption with an epsilon-greedy bandit and learns from its own money only.

![Mean reward per policy for each airline, with and without the ledger](images/learn-policy.png)

The result is **inconclusive**. Without the ledger AA learned `refuse`, UA `own_first` and WN `accept`. With the
ledger all three learned `refuse`, which under the ledger acts like strict tit-for-tat: an airline gives exactly
what it owes. Some arms were tried only 1 to 4 times, so the estimates are noisy. It is a tool for testing
policies, not evidence about what airlines would choose.

---

## 7. Gap 5: direct and transit

From the end-to-end runs: with one stop allowed, seed 42 rebooks 53 passengers direct and 6 with one stop (89.8%
direct); with `--max-connections 0` every rebooked passenger flies direct. From the Gap 5 study in [PROJECT_DETAILS.md](PROJECT_DETAILS.md#direct-and-transit-alternatives) (10 seeds per
scenario, the same seeds for both policies):

| Scenario | Recovered (one stop allowed → direct only) | Mean delay, min | Transit share |
|---|---|---|---|
| 90 passengers, high load | 99.6% → 99.6% | 285 → 414 | 36% |
| 250 passengers, high load | 75.4% → 43.9% | 443 → 442 | 46% |
| 2 cancellations | 97.8% → 92.0% | 315 → 448 | 42% |
| 3 airlines hit at once | 95.2% → 50.6% | 411 → 444 | 50% |
| 30% seat loss | 99.6% → 93.6% | 289 → 430 | 42% |
| An airline fails | 95.9% → 56.7% | 433 → 446 | 45% |

Direct flights alone run out quickly: recovery falls by up to 45 points, and even when everyone fits, delay grows
by about two hours, because a one-stop itinerary often arrives sooner than the next free direct flight. That is why
the exchange offers both, at most one stop, and lets each passenger ask for direct only.

---

## 8. Issues found and fixed during testing

| Issue | Where | Fix |
|---|---|---|
| In weather runs the replay drew a phantom airline column labelled "[o" | `frontend/src/lib/replay.js` | `CAPACITY_ADDED` lists whole flights, not flight ids; the replay now reads `flight_id` from them |
| When an airline only refused partners in a round, its offer arrow had an empty label ("UA:") | `frontend/src/lib/replay.js` | The arrow now reads, for example, "UA: 15 flights kept from partners" |

Things that look odd but are correct, worth knowing when presenting:

- `passengers_blocked_by_refusal` counts every group a refusal touched at least once, which is nearly every
  group when one airline refuses. Quote `passengers_stranded_by_refusal` and recovered % instead.
- Recovered % excludes plans still waiting for the controller; approve them (dashboard or simulated controller)
  before comparing runs.

---

## 9. Limitations of these results

- Everything is simulated: seats, passengers, airline economics and interline agreements are synthetic, even on
  real BTS flights. The results describe the model, not real airlines.
- Results depend on modelling assumptions: the market sales rate, the stale planner's hidden share, the reserve
  premium, voucher amounts and the weather settings. Each is listed in `PROJECT_DETAILS.md`.
- The batch benchmark uses a simulated controller that approves every escalated plan.
- Central baselines ignore partner policies and never see recovery flights after weather.
- The end-to-end runs use one seed each; the refusal study uses 5 seeds; the learning experiment is inconclusive.
- The stored central-planner benchmark is from 29 Nov (5 seeds per scenario), before the finale gaps.

---

## 10. Reproduce

```bash
cd project
pytest -q                                                  # test suite
python main.py simulate --seed 42                          # any row of section 3, with its flags
python main.py refusal --seeds 5                           # section 6 (runs/refusal.json)
python main.py learn-policy                                # section 6 (runs/learn_policy.json)
python ../docs/make_figures.py                             # the Gap 3 figures in docs/images from those files
python main.py benchmark --matrix --ablations --seeds 30   # the central-planner benchmark (long)
python main.py report                                      # tables and figures from the stored benchmark
```
