import random

import pytest

from evaluation.stats import bootstrap_ci, compare, holm, paired_bootstrap, wilcoxon_test

scipy_stats = pytest.importorskip("scipy.stats")


def scores(n=30, mean=0.5, spread=0.2, seed=0):
    rng = random.Random(seed)
    return [min(1.0, max(0.0, rng.gauss(mean, spread))) for _ in range(n)]


# ---------------------------------------------------------------- bootstrap
def test_interval_brackets_the_mean_and_is_reproducible():
    x = scores()
    lo, hi = bootstrap_ci(x, n_boot=2000)
    assert lo < sum(x) / len(x) < hi
    assert bootstrap_ci(x, n_boot=2000) == (lo, hi)            # fixed seed


def test_interval_narrows_with_more_cvs():
    small = bootstrap_ci(scores(n=10), n_boot=2000)
    large = bootstrap_ci(scores(n=200), n_boot=2000)
    assert large[1] - large[0] < small[1] - small[0]


def test_constant_values_give_a_point_interval():
    assert bootstrap_ci([0.4] * 12, n_boot=500) == pytest.approx((0.4, 0.4))


def test_bad_input():
    with pytest.raises(ValueError):
        bootstrap_ci([])
    with pytest.raises(ValueError):
        bootstrap_ci([0.1, 0.2], level=1.5)
    with pytest.raises(ValueError):
        paired_bootstrap([0.1, 0.2], [0.1])


def test_paired_bootstrap_of_a_constant_shift():
    a = scores()
    b = [v - 0.1 for v in a]
    res = paired_bootstrap(a, b, n_boot=1000)
    assert res["mean_diff"] == pytest.approx(0.1)
    assert (res["lo"], res["hi"]) == pytest.approx((0.1, 0.1))
    assert res["p_not_better"] == 0.0


def test_pairing_detects_a_small_consistent_gain():
    # per-CV scores vary a lot, but A beats B by 0.02 on every CV:
    # unpaired intervals overlap, the paired interval excludes 0
    b = scores(spread=0.25, seed=3)
    a = [v + 0.02 for v in b]
    lo_a, hi_a = bootstrap_ci(a, n_boot=2000)
    lo_b, hi_b = bootstrap_ci(b, n_boot=2000)
    assert lo_a < hi_b                                          # overlapping intervals
    assert paired_bootstrap(a, b, n_boot=2000)["lo"] > 0


# ---------------------------------------------------------------- Wilcoxon
def test_identical_systems():
    x = scores()
    res = wilcoxon_test(x, x)
    assert res["p"] == 1.0 and res["r"] == 0.0 and res["n_nonzero"] == 0


def test_clear_winner_is_significant_with_full_effect():
    b = scores(seed=4)
    a = [v + 0.05 + 0.01 * i for i, v in enumerate(b)]
    res = wilcoxon_test(a, b)
    assert res["p"] < 0.001
    assert res["r"] == pytest.approx(1.0)
    assert wilcoxon_test(b, a)["r"] == pytest.approx(-1.0)     # sign follows A vs B


def test_same_p_value_as_scipy_with_ties_and_zeros():
    a = [0.3, 0.5, 0.5, 0.7, 0.2, 0.9, 0.4, 0.6, 0.6, 0.1, 0.8, 0.5]
    b = [0.2, 0.5, 0.4, 0.5, 0.3, 0.6, 0.4, 0.5, 0.3, 0.1, 0.6, 0.6]
    ref = scipy_stats.wilcoxon(a, b, zero_method="pratt")
    res = wilcoxon_test(a, b)
    assert res["p"] == pytest.approx(ref.pvalue)
    assert res["n"] == 12 and res["n_nonzero"] == 9
    assert 0 < res["r"] <= 1


def test_rank_biserial_by_hand():
    # differences +3, +2, -1: ranks 3, 2, 1 -> W+ = 5, W- = 1, r = 4/6
    res = wilcoxon_test([3.0, 2.0, 0.0], [0.0, 0.0, 1.0])
    assert res["r"] == pytest.approx(4 / 6)


# ---------------------------------------------------------------- Holm
def test_holm_by_hand():
    adj = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    # sorted: a 0.01*3 = 0.03; c 0.03*2 = 0.06; b 0.04*1 = 0.04 -> raised to 0.06
    assert adj == pytest.approx({"a": 0.03, "c": 0.06, "b": 0.06})


def test_holm_caps_at_one_and_keeps_a_single_test():
    assert holm({"x": 0.7, "y": 0.6}) == pytest.approx({"y": 1.0, "x": 1.0})
    assert holm({"only": 0.02}) == {"only": 0.02}
    assert holm({}) == {}


def test_holm_is_never_below_the_raw_p_values():
    rng = random.Random(7)
    ps = {f"t{i}": rng.random() ** 3 for i in range(8)}
    adj = holm(ps)
    assert all(adj[t] >= ps[t] for t in ps)


def test_compare_merges_both_records():
    b = scores(seed=5)
    a = [v + 0.05 for v in b]
    res = compare(a, b, n_boot=500)
    assert {"mean_diff", "lo", "hi", "p_not_better", "n", "n_nonzero", "statistic", "p", "r"} <= set(res)
