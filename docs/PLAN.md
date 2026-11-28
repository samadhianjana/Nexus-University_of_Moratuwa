# Plan

Status of FlightRescue Exchange, what is done and what is left. Last updated 28 Nov 2026.

## Done

### On `main` (merged)
- **PR #1, protocol and backend:** lost and delayed messages, timeouts, retries, silent airline or passenger agents, seat loss during negotiation, multiple cancellations, controller approve, reject and modify, curfew and accessibility checks, configurable priority and economy-partner caps, trace download, CI workflow.
- **PR #2, agent intelligence (Randeepa):** airline, passenger and airport agents, with the airline plan built by OR-Tools CP-SAT.

### On branch `samadhi/baselines-and-evaluation` (committed locally, not pushed)
- **Fixes from the PR #2 review:** the "passenger agents off" ablation still gave refunds, passenger agents did not get the timetable, and a benchmark test was flaky.
- **Baselines:** FIFO (rebuilt so all methods follow the same rules and prices), single-agent planner, oracle (global CP-SAT), stale-data central planner.
- **Statistics:** paired bootstrap intervals, paired permutation test, Holm correction.
- **Benchmark:** scenario matrix (30, 90, 250 and 500 passengers; normal and high load; 2 and 4 cancellations; seat loss; lost and delayed messages; failed airline), ablations, simulated controller so batch runs are not stuck on pending approvals.
- **Report:** `python main.py report` writes tables (Markdown, CSV) and figures.
- **Real data:** BTS flights and O&D Survey loaders, `--data-source bts`, `prepare-data` command.
- **Dashboard:** new scenario controls, History tab, benchmark view, controller Modify, log filters. A crash in the event log that was already on `main` is fixed. Checked in a real browser.
- **Docs:** README, `PROJECT_DETAILS.md`, `project/data/README.md`, `RESPONSIBILITIES.md`.
- **Tests:** 145 pass.
- **Full benchmark run (30 seeds, all 14 scenarios, about 29 minutes), mean recovered %:**

  | Scenario | FIFO | FlightRescue | Single-agent | Oracle | Stale-data |
  |---|---|---|---|---|---|
  | 90 passengers, high load | 95.4 | 99.6 | 99.7 | 100 | 41.1 |
  | 500 passengers, high load | 39.7 | 37.6 | 39.6 | 39.7 | 30.8 |

  Not committed. It has to be rerun on the merged `main`.

## What the results say so far
- Stale-data does far worse than the rest, but it depends on an assumed 1% of capacity sold per minute.
- At 500 passengers and high load, seats run out, so even the oracle recovers only 39.7%.
- FlightRescue is not better than the single-agent planner at 90 passengers (99.6 against 99.7). The report must say this plainly. The benefit of negotiation is not established on this data.
- Turning off passenger agents costs about 5 points in the large scenarios. Turning off negotiation changes nothing.
- Lost messages and a failed airline both gave 100% for FlightRescue. The other methods were not run in those scenarios.

## To do

### Now
1. **Push the branch and open the PR** (the push was blocked by a permission check):
   - `git push -u origin samadhi/baselines-and-evaluation`
   - `gh pr create --base main --head samadhi/baselines-and-evaluation --title "Baselines, statistics, benchmark matrix, real BTS data, report and dashboard" --body-file <pr_body.md>`
2. **Tell the team** their files were built ahead and are theirs to review. Tell Randeepa and Ifadha about the `messages.py` and API changes.
3. **Get a teammate to review and merge.** Nothing merges without a reviewer.

### Remaining work
- Review the data loaders and baselines, especially the stale-data assumptions (1% sold per minute, share of partner flights hidden).
- Review the evaluation code and dashboard.
- Add two-stop routes in `graph.py`.
- Wire group splitting into the coordinator. It needs a `models.py` change that all four members must approve. `propose_split` is ready.
- Run the other methods in the lost-message and failed-airline scenarios, so those results can be compared.
- Run CI on the PR, then the clean-environment test.
- Integrate everything on `main`.
- Rerun the full 30-seed benchmark on the merged `main`.
- Write the results section, including the single-agent finding above.
- Add GitHub usernames to `.github/CODEOWNERS`.
- Final repo check against the submission guidelines.
- Record the demo video.
- Lead the 7 Dec live demo.

## Open risks
- Real-data results depend on one route and day (ORD-SFO). Seats, load, reserves and interline agreements are still synthetic.
- CI has not yet run on the new branch on GitHub.
