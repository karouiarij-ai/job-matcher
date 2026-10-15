import pytest

from evaluation.agreement import kappa_ci, weighted_kappa


def test_perfect_and_chance_agreement():
    assert weighted_kappa([0, 1, 2, 3], [0, 1, 2, 3]) == pytest.approx(1.0)
    # every combination once: the labels are independent, kappa is exactly 0
    a = [i for i in range(4) for _ in range(4)]
    b = [j for _ in range(4) for j in range(4)]
    assert weighted_kappa(a, b) == pytest.approx(0.0)


def test_quadratic_weights_punish_far_disagreements_more():
    near = weighted_kappa([3, 2, 0, 0, 1, 3], [2, 2, 0, 0, 1, 3])
    far = weighted_kappa([3, 2, 0, 0, 1, 3], [0, 2, 0, 0, 1, 3])
    assert near > far


def test_known_value():
    # same values as scikit-learn's implementation
    a, b = [0, 1, 2, 3, 3, 0], [0, 1, 3, 3, 2, 1]
    sk = pytest.importorskip("sklearn.metrics")
    assert weighted_kappa(a, b) == pytest.approx(sk.cohen_kappa_score(a, b, weights="quadratic"))
    assert weighted_kappa(a, b, weights="linear") == pytest.approx(
        sk.cohen_kappa_score(a, b, weights="linear"))


def test_bad_input():
    with pytest.raises(ValueError):
        weighted_kappa([1], [1, 2])


def test_ci_brackets_the_estimate():
    groups = {f"cv{i}": [(0, 0), (3, 3), (2, 1), (1, 1), (0, 1)] for i in range(8)}
    lo, hi = kappa_ci(groups, n_boot=300)
    point = weighted_kappa(*map(list, zip(*[p for g in groups.values() for p in g])))
    assert lo <= point <= hi
