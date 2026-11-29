"""Statistics for comparing methods on the same scenarios.

All methods run on the same seeds, so results are compared as pairs: for each seed, method A's value minus
method B's. Everything here is seeded, so the same results give the same intervals and p-values.
"""

from __future__ import annotations

import itertools
from typing import Iterable

import numpy as np

EXACT_PERMUTATION_LIMIT = 16  # up to this many pairs, all 2^n sign patterns are enumerated


def _array(values: Iterable[float]) -> np.ndarray:
    return np.asarray(list(values), dtype=float)


def bootstrap_ci(values: Iterable[float], n_boot: int = 10_000, alpha: float = 0.05, seed: int = 0) -> dict:
    """Mean and percentile bootstrap (1 - alpha) interval."""
    x = _array(values)
    if x.size == 0:
        return {"mean": float("nan"), "ci_low": float("nan"), "ci_high": float("nan"), "n": 0}
    if x.size == 1:
        return {"mean": float(x[0]), "ci_low": float(x[0]), "ci_high": float(x[0]), "n": 1}
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, x.size, size=(n_boot, x.size))].mean(axis=1)
    lo, hi = np.percentile(means, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"mean": float(x.mean()), "ci_low": float(lo), "ci_high": float(hi), "n": int(x.size)}


def paired_bootstrap_ci(a: Iterable[float], b: Iterable[float], n_boot: int = 10_000, alpha: float = 0.05, seed: int = 0) -> dict:
    """Mean of (a - b) over the pairs, with a bootstrap interval over the pairs."""
    xa, xb = _array(a), _array(b)
    if xa.shape != xb.shape:
        raise ValueError(f"need paired values, got {xa.size} and {xb.size}")
    return bootstrap_ci(xa - xb, n_boot, alpha, seed)


def permutation_test(a: Iterable[float], b: Iterable[float], n_perm: int = 10_000, seed: int = 0) -> float:
    """Two-sided paired permutation (sign-flip) test of 'the mean difference is zero'.

    Under the null each pair's difference is as likely to have either sign. With up to 16 pairs every sign
    pattern is enumerated, so the p-value is exact; otherwise `n_perm` random patterns are drawn.
    """
    d = _array(a) - _array(b)
    if d.size == 0:
        return float("nan")
    observed = abs(d.mean())
    if observed == 0:
        return 1.0
    if d.size <= EXACT_PERMUTATION_LIMIT:
        signs = np.array(list(itertools.product((-1.0, 1.0), repeat=d.size)))
        stats = np.abs((signs * d).mean(axis=1))
        return float((stats >= observed - 1e-12).mean())
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(n_perm, d.size))
    stats = np.abs((signs * d).mean(axis=1))
    return float((np.sum(stats >= observed - 1e-12) + 1) / (n_perm + 1))  # +1: the observed pattern counts


def holm_correction(pvalues: list[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values (control the chance of any false positive over many comparisons)."""
    # A NaN p-value (a comparison with no pairs) is not a test: it stays NaN and does not count towards m.
    # Sorting NaN with the real values used to scramble the order and force every later value to 1.0.
    valid = [i for i, p in enumerate(pvalues) if p == p]
    m = len(valid)
    order = sorted(valid, key=lambda i: pvalues[i])
    adjusted = [float("nan")] * len(pvalues)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


def pair_by_seed(rows: list[dict], metric: str, method_a: str, method_b: str, scenario: str | None = None) -> tuple[list[float], list[float], list]:
    """Values of `metric` for the two methods on the seeds both have (and, if given, one scenario)."""

    def pick(method: str) -> dict:
        return {
            (r.get("scenario"), r["seed"]): r[metric]
            for r in rows
            if r["method"] == method and metric in r and (scenario is None or r.get("scenario") == scenario)
        }

    ra, rb = pick(method_a), pick(method_b)
    keys = sorted(set(ra) & set(rb), key=lambda k: (str(k[0]), k[1]))
    return [ra[k] for k in keys], [rb[k] for k in keys], keys


def compare_methods(
    rows: list[dict], metric: str, method_a: str, method_b: str, scenario: str | None = None, seed: int = 0
) -> dict:
    """A against B on one metric: mean difference, 95% interval and permutation p-value."""
    a, b, keys = pair_by_seed(rows, metric, method_a, method_b, scenario)
    ci = paired_bootstrap_ci(a, b, seed=seed)
    return {
        "metric": metric,
        "a": method_a,
        "b": method_b,
        "scenario": scenario,
        "pairs": len(keys),
        "mean_a": float(np.mean(a)) if a else float("nan"),
        "mean_b": float(np.mean(b)) if b else float("nan"),
        "mean_diff": ci["mean"],
        "ci_low": ci["ci_low"],
        "ci_high": ci["ci_high"],
        "p_value": permutation_test(a, b, seed=seed),
    }


def compare_all(rows: list[dict], metric: str, reference: str, scenario: str | None = None, seed: int = 0) -> list[dict]:
    """The reference method against every other method, with Holm-adjusted p-values."""
    # Only the methods that ran in this scenario: the others have no pairs and would inflate the correction.
    present = {r["method"] for r in rows if scenario is None or r.get("scenario") == scenario}
    others = sorted(present - {reference})
    results = [compare_methods(rows, metric, reference, m, scenario, seed) for m in others]
    adjusted = holm_correction([r["p_value"] for r in results])
    for r, p in zip(results, adjusted):
        r["p_value_holm"] = p
    return results
