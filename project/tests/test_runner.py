import json

from flightrescue.db import Database
from flightrescue.evaluation import runner
from flightrescue.evaluation.metrics import compute_metrics

SMALL = [runner.Scenario("small_normal", 30), runner.Scenario("small_high", 30, True)]
STRESS = [runner.Scenario("cancel_2", 30, options={"cancellations": 2}, baselines=False)]
KEYS = set(compute_metrics({}, {}, [], 0))


def test_every_method_runs_on_every_seed_of_every_scenario():
    rows = runner.run_matrix([0, 1], SMALL, db=None)
    methods = {"flightrescue", "fifo", "single_agent", "single_agent_informed", "oracle", "stale_central", "stale_central_retry", "airlines_alone"}
    for sc in ("small_normal", "small_high"):
        for seed in (0, 1):
            assert {r["method"] for r in rows if r["scenario"] == sc and r["seed"] == seed} == methods
    assert all(KEYS <= set(r) and r["passengers"] == 30 and r["hard_constraint_violations"] == 0 for r in rows)


def test_a_scenario_without_baselines_runs_only_the_federated_system_and_its_ablations():
    rows = runner.run_matrix([0], STRESS, ablations=True)
    assert {r["method"] for r in rows} == {"flightrescue", *runner.ABLATIONS}
    assert all(r["hard_constraint_violations"] == 0 for r in rows)


def test_stress_scenarios_run_every_method_under_the_same_events():
    scenarios = [runner.Scenario("c2", 30, True, options={"cancellations": 2}), runner.Scenario("fail", 30, True, options={"failed_airline": "UA"})]
    rows = runner.run_matrix([0], scenarios)
    for sc in ("c2", "fail"):
        assert {r["method"] for r in rows if r["scenario"] == sc} == {"flightrescue", *runner.BASELINES}
    assert all(r["hard_constraint_violations"] == 0 for r in rows)


def test_the_information_sweep_runs_the_stale_planner_at_every_level():
    sc = runner.information_scenarios()[0]
    assert set(runner.methods_for(sc)) == {"flightrescue", *runner.BASELINES, *runner.INFORMATION_SWEEP}
    fresh = runner.run_central_method("stale_age_00", 0, sc)
    oracle = runner.run_central_method("oracle", 0, sc)
    assert fresh["replay_failures"] == 0 and fresh["recovered_pct"] <= oracle["recovered_pct"]
    stale = runner.run_central_method("stale_age_30", 0, sc)
    assert stale["replay_failures"] > 0 and stale["recovered_pct"] < fresh["recovered_pct"]
    retry = runner.run_central_method("stale_central_retry", 0, sc)
    assert retry["passengers_replanned"] > 0


def test_every_row_reports_the_passengers_replanned():
    rows = runner.run_matrix([0], [runner.Scenario("c2", 30, True, options={"cancellations": 2})])
    assert all(isinstance(r["passengers_replanned"], int) for r in rows)
    assert next(r for r in rows if r["method"] == "flightrescue")["passengers_replanned"] > 0  # the 2nd cancellation


def test_preference_profiles_reach_both_the_simulation_and_the_baselines():
    strict = runner.Scenario("s", 30, True, options={"preferences": "strict"})
    flexible = runner.Scenario("f", 30, True, options={"preferences": "flexible"})
    for method in ("flightrescue", "fifo"):
        assert runner.run_method(method, 0, strict)["recovered_pct"] <= runner.run_method(method, 0, flexible)["recovered_pct"]


def without_runtime(rows):
    return [{k: v for k, v in r.items() if k != "runtime_seconds"} for r in rows]


def test_results_are_repeatable():
    a = runner.run_matrix([0, 1], SMALL[:1])
    b = runner.run_matrix([0, 1], SMALL[:1])
    assert without_runtime(a) == without_runtime(b)  # everything except the wall-clock time


def test_every_row_records_its_run_time():
    rows = runner.run_matrix([0], SMALL[:1], ablations=True)
    assert all(isinstance(r["runtime_seconds"], float) and r["runtime_seconds"] >= 0 for r in rows)


def test_matrix_covers_the_planned_sizes_and_stress_cases():
    names = {s.name for s in runner.scenario_matrix()}
    assert {"n030_normal", "n090_high", "n250_normal", "n500_high"} <= names
    assert {
        "cancel_2", "cancel_4", "seat_loss_05", "seat_loss_15", "seat_loss_30", "msg_loss_20", "msg_delay_3s",
        "airline_fails", "prefs_strict", "prefs_flexible", "info_n090_high",
    } <= names  # fmt: skip
    quick = runner.scenario_matrix(quick=True)
    assert 0 < len(quick) < len(runner.scenario_matrix())
    assert all(s.baselines and s.high_load for s in runner.stress_scenarios())


def test_stress_options_reach_the_simulation():
    m2 = runner.run_flightrescue(0, 30, sc=runner.Scenario("c", 30, options={"cancellations": 3}))
    m1 = runner.run_flightrescue(0, 30)
    assert m2["messages_exchanged"] > m1["messages_exchanged"]
    lossy = runner.run_flightrescue(0, 30, sc=runner.Scenario("l", 30, protocol={"message_loss_probability": 0.5}))
    assert lossy["messages_exchanged"] != m1["messages_exchanged"]


def test_the_simulated_controller_clears_pending_approvals():
    sc = runner.Scenario("h", 90, True)
    pending = runner.run_flightrescue(0, 90, sc=sc, auto_approve=False)
    cleared = runner.run_flightrescue(0, 90, sc=sc, auto_approve=True)
    assert pending["passengers_pending_approval"] > 0  # the test really has escalated plans
    assert cleared["passengers_pending_approval"] == 0
    assert cleared["recovered_pct"] > pending["recovered_pct"]
    assert cleared["hard_constraint_violations"] == 0


def test_rows_are_stored_with_their_scenario_and_read_back(tmp_path):
    db = Database(tmp_path / "b.db")
    rows = runner.run_matrix([0], SMALL, db=db)
    stored = db.latest_benchmark()
    assert len(stored) == len(rows)
    assert {r["scenario"] for r in stored} == {"small_normal", "small_high"}
    one = next(r for r in rows if r["method"] == "oracle" and r["scenario"] == "small_high")
    back = next(r for r in stored if r["method"] == "oracle" and r["scenario"] == "small_high")
    assert back == one
    assert json.loads((runner.RUNS_DIR / "benchmark.json").read_text())


def test_summaries_use_bootstrap_intervals_per_scenario():
    rows = runner.run_matrix([0, 1, 2], SMALL)
    s = runner.summarise(rows, scenario="small_high")
    assert set(s["oracle"]) == {"mean", "ci_low", "ci_high", "n"} and s["oracle"]["n"] == 3
    assert s["oracle"]["ci_low"] <= s["oracle"]["mean"] <= s["oracle"]["ci_high"]
    by = runner.summarise_by_scenario(rows)
    assert set(by) == {"small_high", "small_normal"}
    assert runner.headline_scenario(rows) == "small_high"
    assert runner.headline_scenario([{"scenario": "base"}, {"scenario": "a"}]) == "base"
    assert runner.headline_scenario([]) is None


def test_comparisons_pair_methods_by_seed_and_skip_empty_scenarios():
    rows = runner.run_matrix([0, 1, 2, 3], SMALL + STRESS)
    comp = runner.comparisons(rows)
    assert set(comp) == {"small_normal", "small_high"}  # the stress scenario has nothing to compare against
    first = comp["small_high"][0]
    assert first["a"] == "flightrescue" and first["pairs"] == 4 and 0 <= first["p_value_holm"] <= 1
    assert json.dumps(comp)  # no NaN: it has to be valid JSON for the API


def test_matrix_can_run_on_real_flights(tmp_path, monkeypatch):
    from sample_data import write_bts_csv

    from flightrescue.data import loaders

    names = {s.name for s in runner.scenario_matrix(data_source="bts")}
    assert "bts_n090_normal" in names and "bts_cancel_2" in names and "n090_normal" not in names
    assert all(s.data_source == "bts" for s in runner.scenario_matrix(data_source="bts"))
    assert all(s.data_source == "synthetic" for s in runner.scenario_matrix())

    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    monkeypatch.setattr("flightrescue.data.generator.BTS_PATH", write_bts_csv(tmp_path / "bts.csv"))
    monkeypatch.setattr("flightrescue.data.generator.BTS_DATE", "2024-01-16")
    rows = runner.run_matrix([0, 1], [runner.Scenario("bts_n030_normal", 30, data_source="bts")])
    assert {r["method"] for r in rows} == {"flightrescue", *runner.BASELINES}
    assert all(r["hard_constraint_violations"] == 0 and r["passengers_total"] == 30 for r in rows)


def test_inventory_revealed_is_lower_for_the_federated_system():
    from flightrescue.evaluation.runner import Scenario, run_method

    sc = Scenario("n090_high", 90, True)
    fr = run_method("flightrescue", 0, sc)
    central = run_method("single_agent", 0, sc)
    oracle = run_method("oracle", 0, sc)
    assert 0 < fr["inventory_revealed_pct"] < central["inventory_revealed_pct"] <= oracle["inventory_revealed_pct"] == 100.0


def test_verifier_ablation_lets_rule_breaking_plans_through():
    from flightrescue.evaluation.runner import Scenario, run_method

    sc = Scenario("prefs_strict", 90, True, options={"preferences": "strict"})
    assert run_method("flightrescue", 1, sc)["rule_violations"] == 0
    assert run_method("flightrescue_no_verifier_no_passengers", 1, sc)["rule_violations"] > 0


def test_scale_scenarios_are_optional_and_the_oracle_reports_its_status():
    from flightrescue.evaluation.runner import Scenario, run_method, scale_scenarios, scenario_matrix

    names = {s.name for s in scale_scenarios()}
    assert {"n1000_normal", "hub_3_x300_normal"} <= names
    assert not names & {s.name for s in scenario_matrix()}
    assert names <= {s.name for s in scenario_matrix(scale=True)}
    assert run_method("oracle", 0, Scenario("small", 30, False))["solver_status"] == "OPTIMAL"


def test_weather_scenario_gives_the_baselines_the_same_weather():
    sc = runner.Scenario("w", 30, True, options={"weather_cancel_share": 0.9, "weather_passengers_per_flight": 10})
    fr, fifo = runner.run_method("flightrescue", 0, sc), runner.run_method("fifo", 0, sc)
    assert fr["passengers_total"] == fifo["passengers_total"] > 30  # the extra cancelled flights' passengers too
    assert fifo["passengers_next_day"] > 0  # tomorrow's flights are open to the central planner as well
    assert fifo["passengers_recovery_flight"] == 0  # recovery flights are added during the federated run only
    assert fr["hard_constraint_violations"] == fifo["hard_constraint_violations"] == 0
    assert "weather_90" in {s.name for s in runner.stress_scenarios()}
