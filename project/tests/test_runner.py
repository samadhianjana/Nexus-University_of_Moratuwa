import json

from flightrescue.db import Database
from flightrescue.evaluation import runner
from flightrescue.evaluation.metrics import compute_metrics

SMALL = [runner.Scenario("small_normal", 30), runner.Scenario("small_high", 30, True)]
STRESS = [runner.Scenario("cancel_2", 30, options={"cancellations": 2}, baselines=False)]
KEYS = set(compute_metrics({}, {}, [], 0))


def test_every_method_runs_on_every_seed_of_every_scenario():
    rows = runner.run_matrix([0, 1], SMALL, db=None)
    methods = {"flightrescue", "fifo", "single_agent", "oracle", "stale_central"}
    for sc in ("small_normal", "small_high"):
        for seed in (0, 1):
            assert {r["method"] for r in rows if r["scenario"] == sc and r["seed"] == seed} == methods
    assert all(KEYS <= set(r) and r["passengers"] == 30 and r["hard_constraint_violations"] == 0 for r in rows)


def test_stress_scenarios_run_only_the_federated_system_and_its_ablations():
    rows = runner.run_matrix([0], STRESS, ablations=True)
    assert {r["method"] for r in rows} == {"flightrescue", *runner.ABLATIONS}
    assert all(r["hard_constraint_violations"] == 0 for r in rows)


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
    assert {"cancel_2", "cancel_4", "seat_loss", "msg_loss_20", "msg_delay_3s", "airline_fails"} <= names
    quick = runner.scenario_matrix(quick=True)
    assert 0 < len(quick) < len(runner.scenario_matrix())
    assert all(not s.baselines for s in runner.stress_scenarios())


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
    assert {r["method"] for r in rows} == {"flightrescue", "fifo", "single_agent", "oracle", "stale_central"}
    assert all(r["hard_constraint_violations"] == 0 and r["passengers_total"] == 30 for r in rows)
