# Plan

Status of FlightRescue Exchange: what is done and what is left. Last updated 7 Dec 2026 (finale day).

## Done (all on `main`)

| PR | What | Author |
|---|---|---|
| #1 | Protocol resilience: lost and delayed messages, timeouts, retries, silent agents, seat loss, multiple cancellations, controller modify, curfews, accessibility buffer, priority and economy caps, trace download, CI | Samadhi |
| #2 | Agent intelligence: airline CP-SAT offers, passenger utility and splits, airport constraints, class fairness, EU261 / US DOT policy, ablations | Randeepa |
| #3 | Baselines (oracle, stale-data, single agent), statistics, scenario-matrix benchmark, real BTS data, report, dashboard views | Samadhi |
| #4 | Complete evaluation metrics, every baseline under stress, binding offers fix | Ifadha |
| #5 | Federation mechanisms: optimal round matching, reserve release, public-view baselines, hub-wide disruptions, airlines-alone baseline, market sales, outages, overnight compensation, group splitting, airline economics, scale scenarios, operations console | Anas |
| #6 | Nexus Air passenger portal and rebooking chatbot | Randeepa |
| #7 | Step-by-step replay, private demand reports, offer contract | Ifadha |
| #9 | Gap 5: direct and transit alternatives | Ifadha |
| #8 | Gap 2: weather cancels most flights | Randeepa |
| #10 | Gap 3: airlines refusing partner passengers | Anas |

Also: the demo video (29 Nov), and on 7 Dec a check of the merged `main` (272 tests pass; every gap works alone
and combined from the CLI and the live API; the dashboard builds), the architecture document, the report, the
contributions file and the new README.

## What the results say

The test runs and gap results are in [REPORT.md](REPORT.md). In short:

- 272 tests pass, and every end-to-end run, with each gap alone and all of them combined, has 0 rule violations.
- Weather (seed 42, 90% of hub departures cancelled): 490 passengers, 0 stranded, 262 rebooked on tomorrow's
  flights, 6 waitlisted.
- A partner refusal is costly (250 passengers, high load: 73.2% → 39.6% recovered); a 40-seat debt in the
  reciprocity ledger wins back 17 points, and a second chance rescues the refused groups when the airline relents.
- Direct only recovers up to 45 points fewer passengers than allowing one stop, so both are offered.

## Remaining

- Clean-environment test on a fresh clone.
- Rerun the 30-seed benchmark on the merged `main` (the stored one is from 29 Nov, 5 seeds, before the gaps).
- Review the modelling assumptions in `PROJECT_DETAILS.md` (market sales rate, stale planner's hidden share,
  reserve premium, weather settings).
- The Gap 3 learning experiment is inconclusive; a sturdier design (more exploration, or paired counterfactual
  runs per seed) would be needed before quoting it.
- Partner policies in the central baselines (they ignore refusals today).
- Two-stop routes are deliberately excluded (a system rule), so `graph.py` will not grow them.
- `.github/CODEOWNERS` still needs the team's GitHub usernames.

## Open risks

- Real-data results depend on one route and day (ORD–SFO). Seats, load, reserves and interline agreements are
  synthetic even then.
- Results depend on modelling assumptions (sales rate, reserve premium, voucher amounts, weather settings); each
  is listed in `PROJECT_DETAILS.md` with its sensitivity case where one exists.
