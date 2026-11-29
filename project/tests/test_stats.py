import math

import numpy as np

from flightrescue.evaluation import stats


def test_bootstrap_ci_brackets_the_mean_and_is_repeatable():
    x = [10, 12, 9, 11, 13, 10, 12, 11]
    a, b = stats.bootstrap_ci(x, seed=1), stats.bootstrap_ci(x, seed=1)
    assert a == b
    assert a["mean"] == 11.0 and a["ci_low"] < 11.0 < a["ci_high"] and a["n"] == 8


def test_bootstrap_ci_shrinks_with_more_data_and_handles_tiny_inputs():
    rng = np.random.default_rng(0)
    small = stats.bootstrap_ci(rng.normal(0, 1, 10))
    big = stats.bootstrap_ci(rng.normal(0, 1, 1000))
    assert (big["ci_high"] - big["ci_low"]) < (small["ci_high"] - small["ci_low"])
    assert stats.bootstrap_ci([5.0]) == {"mean": 5.0, "ci_low": 5.0, "ci_high": 5.0, "n": 1}
    assert math.isnan(stats.bootstrap_ci([])["mean"])


def test_paired_bootstrap_ci_of_a_constant_difference_is_that_difference():
    r = stats.paired_bootstrap_ci([5, 6, 7, 8], [3, 4, 5, 6])
    assert r["mean"] == 2.0 and r["ci_low"] == 2.0 and r["ci_high"] == 2.0


def test_paired_functions_reject_unpaired_data():
    try:
        stats.paired_bootstrap_ci([1, 2], [1])
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_exact_permutation_p_value_on_a_known_case():
    # 3 pairs, all differences +1: only the all-plus and all-minus patterns reach |mean| = 1, so p = 2/8
    assert stats.permutation_test([2, 3, 4], [1, 2, 3]) == 0.25
    # 5 pairs, all positive: p = 2/32
    assert stats.permutation_test([2] * 5, [1] * 5) == 2 / 32


def test_permutation_test_no_difference_and_symmetric_noise():
    assert stats.permutation_test([1, 2, 3], [1, 2, 3]) == 1.0
    assert stats.permutation_test([1, -1, 1, -1], [0, 0, 0, 0]) == 1.0  # mean difference is zero


def test_permutation_test_detects_a_clear_effect_and_not_a_null_one():
    rng = np.random.default_rng(1)
    base = rng.normal(50, 5, 40)
    assert stats.permutation_test(base + 10 + rng.normal(0, 1, 40), base, seed=2) < 0.001
    assert stats.permutation_test(base + rng.normal(0, 1, 40), base, seed=2) > 0.05


def test_permutation_test_is_repeatable_for_large_samples():
    a, b = list(range(30)), [x + (1 if x % 3 else -1) for x in range(30)]
    assert stats.permutation_test(a, b, seed=4) == stats.permutation_test(a, b, seed=4)


def test_holm_correction_known_values_and_monotone():
    assert stats.holm_correction([0.01, 0.04, 0.03]) == [0.03, 0.06, 0.06]
    assert stats.holm_correction([0.5]) == [0.5]
    adj = stats.holm_correction([0.2, 0.01, 0.9])
    assert all(a >= p for a, p in zip(adj, [0.2, 0.01, 0.9])) and max(adj) <= 1.0


def _rows():
    rows = []
    for seed in range(12):
        rows.append({"method": "A", "seed": seed, "scenario": "s", "x": 10 + seed % 3})
        rows.append({"method": "B", "seed": seed, "scenario": "s", "x": 7 + seed % 3})
        rows.append({"method": "C", "seed": seed, "scenario": "s", "x": 10 + seed % 3})
    rows.append({"method": "A", "seed": 99, "scenario": "s", "x": 1})  # no partner: must be ignored
    return rows


def test_compare_methods_pairs_by_seed():
    r = stats.compare_methods(_rows(), "x", "A", "B")
    assert r["pairs"] == 12 and r["mean_diff"] == 3.0 and r["ci_low"] == 3.0 and r["p_value"] < 0.001
    assert stats.compare_methods(_rows(), "x", "A", "C")["p_value"] == 1.0


def test_compare_all_adds_holm_adjusted_values():
    out = stats.compare_all(_rows(), "x", "A")
    assert [r["b"] for r in out] == ["B", "C"]
    assert all(r["p_value_holm"] >= r["p_value"] for r in out)


def test_holm_ignores_comparisons_without_pairs():
    nan = float("nan")
    adjusted = stats.holm_correction([nan, 0.01, 0.02])
    assert adjusted[0] != adjusted[0]  # stays NaN
    assert adjusted[1:] == [0.02, 0.02]


def test_compare_all_uses_only_methods_present_in_the_scenario():
    rows = []
    for s in range(8):
        rows += [
            {"method": "flightrescue", "seed": s, "scenario": "a", "recovered_pct": 90 + s},
            {"method": "fifo", "seed": s, "scenario": "a", "recovered_pct": 80},
            {"method": "flightrescue", "seed": s, "scenario": "b", "recovered_pct": 90 + s},
            {"method": "oracle", "seed": s, "scenario": "b", "recovered_pct": 99},
        ]
    res = stats.compare_all(rows, "recovered_pct", "flightrescue", "a")
    assert [r["b"] for r in res] == ["fifo"]
    assert res[0]["p_value_holm"] == res[0]["p_value"]
