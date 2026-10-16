"""Uncertainty and significance for the comparison of ranking systems.

The test collection has a few dozen CVs, so a difference of a few NDCG points
between two systems can be noise. Every comparison therefore reports three
things, all computed over CVs (the unit that was sampled), never over pairs:

1. A confidence interval for each system's mean, by the percentile bootstrap:
   the CVs are resampled with replacement and the mean recomputed many times.
   The bootstrap makes no assumption on the shape of the distribution, which
   matters here because per-CV scores are bounded in [0, 1] and often skewed.
2. A paired comparison of two systems: the per-CV differences are bootstrapped
   (both systems on the same resampled CVs), which gives an interval for the
   mean difference, and the Wilcoxon signed-rank test gives a p-value. Both are
   paired because the same CVs are ranked by every system: a hard CV is hard
   for all of them, and pairing removes that shared variation.
3. The Holm-Bonferroni correction over the family of planned comparisons, so
   that running many tests does not inflate the chance of a false "significant"
   result. Holm controls the family-wise error rate like Bonferroni but is
   uniformly more powerful.

Choices for the Wilcoxon test: two-sided; zero differences (a CV on which both
systems score the same, frequent with P@10 whose values are multiples of 0.1)
are handled by Pratt's method, which keeps them in the ranking instead of
discarding them, so ties count as evidence of "no difference" rather than
vanishing. The effect size is the matched-pairs rank-biserial correlation,
r = (W+ - W-) / (W+ + W-) in [-1, 1]: the share of the rank mass that favours
system A minus the share that favours system B.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

N_BOOT = 10_000
LEVEL = 0.95
SEED = 20261016


def _array(values: Sequence[float]) -> np.ndarray:
    x = np.asarray(values, dtype=float)
    if x.ndim != 1 or x.size == 0:
        raise ValueError("a non-empty list of per-CV values is needed")
    return x


def _percentile_interval(samples: np.ndarray, level: float) -> tuple[float, float]:
    if not 0 < level < 1:
        raise ValueError(f"level must be in (0, 1), got {level}")
    alpha = (1 - level) / 2
    lo, hi = np.quantile(samples, [alpha, 1 - alpha])
    return float(lo), float(hi)


def _resampled_means(x: np.ndarray, n_boot: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, x.size, size=(n_boot, x.size))
    return x[idx].mean(axis=1)


def bootstrap_ci(values: Sequence[float], n_boot: int = N_BOOT, level: float = LEVEL,
                 seed: int = SEED) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean of per-CV values."""
    return _percentile_interval(_resampled_means(_array(values), n_boot, seed), level)


def paired_bootstrap(a: Sequence[float], b: Sequence[float], n_boot: int = N_BOOT,
                     level: float = LEVEL, seed: int = SEED) -> dict[str, float]:
    """Mean of a - b over the CVs, its bootstrap interval, and P(resampled mean <= 0).

    a and b must list the same CVs in the same order (metrics.column does it).
    'p_not_better' is the share of resamples in which A does not beat B: a
    descriptive figure for the report, the test itself is the Wilcoxon.
    """
    x, y = _array(a), _array(b)
    if x.size != y.size:
        raise ValueError("the two systems must be scored on the same CVs")
    d = x - y
    means = _resampled_means(d, n_boot, seed)
    lo, hi = _percentile_interval(means, level)
    return {"mean_diff": float(d.mean()), "lo": lo, "hi": hi,
            "p_not_better": float((means <= 0).mean())}


def _signed_rank_sums(d: np.ndarray) -> tuple[float, float]:
    """W+ and W- with Pratt's treatment of zeros: zeros are ranked, then their ranks dropped."""
    from scipy.stats import rankdata

    ranks = rankdata(np.abs(d))           # average ranks for ties, zeros included (Pratt)
    w_plus = float(ranks[d > 0].sum())
    w_minus = float(ranks[d < 0].sum())
    return w_plus, w_minus


def wilcoxon_test(a: Sequence[float], b: Sequence[float]) -> dict[str, float]:
    """Two-sided paired Wilcoxon signed-rank test of A against B, with its effect size.

    Returns n (CVs), n_nonzero (CVs where the systems differ), the statistic,
    the p-value and the rank-biserial correlation (positive when A is better).
    When the two systems score every CV identically, there is nothing to test:
    p = 1 and r = 0.
    """
    from scipy.stats import wilcoxon

    x, y = _array(a), _array(b)
    if x.size != y.size:
        raise ValueError("the two systems must be scored on the same CVs")
    d = x - y
    nonzero = int(np.count_nonzero(d))
    if nonzero == 0:
        return {"n": int(d.size), "n_nonzero": 0, "statistic": 0.0, "p": 1.0, "r": 0.0}
    res = wilcoxon(x, y, zero_method="pratt", alternative="two-sided")
    w_plus, w_minus = _signed_rank_sums(d)
    r = (w_plus - w_minus) / (w_plus + w_minus)
    return {"n": int(d.size), "n_nonzero": nonzero, "statistic": float(res.statistic),
            "p": float(res.pvalue), "r": float(r)}


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adjusted p-values for a family of tests ({name: p} -> {name: p_adj}).

    The i-th smallest p-value (i from 0) is multiplied by (m - i); the
    adjusted values are then made non-decreasing in that order and capped at 1.
    A test is significant at level alpha when its adjusted p-value is <= alpha.
    """
    m = len(p_values)
    order = sorted(p_values, key=lambda name: (p_values[name], name))
    adjusted: dict[str, float] = {}
    running = 0.0
    for i, name in enumerate(order):
        running = max(running, min(1.0, (m - i) * p_values[name]))
        adjusted[name] = running
    return adjusted


def compare(a: Sequence[float], b: Sequence[float], n_boot: int = N_BOOT,
            level: float = LEVEL, seed: int = SEED) -> dict[str, float]:
    """Paired bootstrap and Wilcoxon test of A against B, in one record for the result tables."""
    out = paired_bootstrap(a, b, n_boot, level, seed)
    out.update(wilcoxon_test(a, b))
    return out
