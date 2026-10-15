"""Agreement between two sets of graded relevance labels.

Weighted Cohen's kappa compares observed disagreement with the disagreement
expected by chance from each annotator's own label distribution. With
quadratic weights a 3-vs-0 disagreement costs nine times a 3-vs-2 one, which
suits an ordinal 0-3 scale: neighbouring grades are close judgments.
"""
from __future__ import annotations

import random


def weighted_kappa(a: list[int], b: list[int], n_labels: int = 4,
                   weights: str = "quadratic") -> float:
    """Cohen's kappa with linear or quadratic weights (1 = perfect, 0 = chance)."""
    if len(a) != len(b) or not a:
        raise ValueError("two non-empty label lists of the same length are needed")
    k = n_labels
    power = {"linear": 1, "quadratic": 2}[weights]
    w = [[abs(i - j) ** power / (k - 1) ** power for j in range(k)] for i in range(k)]
    n = len(a)
    observed = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b):
        observed[x][y] += 1
    row = [sum(r) for r in observed]
    col = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    obs = sum(w[i][j] * observed[i][j] for i in range(k) for j in range(k))
    exp = sum(w[i][j] * row[i] * col[j] / n for i in range(k) for j in range(k))
    return 1.0 if exp == 0 else 1 - obs / exp


def kappa_ci(pairs_by_group: dict[str, list[tuple[int, int]]], n_boot: int = 2000,
             seed: int = 0, level: float = 0.95) -> tuple[float, float]:
    """Bootstrap confidence interval of the quadratic kappa, resampling whole groups (CVs).

    Pairs of the same CV are not independent (same reader, same profile), so
    the CVs are resampled, not the pairs.
    """
    rng = random.Random(seed)
    groups = sorted(pairs_by_group)
    values = []
    for _ in range(n_boot):
        pick = [rng.choice(groups) for _ in groups]
        pairs = [p for g in pick for p in pairs_by_group[g]]
        a, b = zip(*pairs)
        if len(set(a) | set(b)) > 1:
            values.append(weighted_kappa(list(a), list(b)))
    values.sort()
    lo = values[int((1 - level) / 2 * len(values))]
    hi = values[min(len(values) - 1, int((1 + level) / 2 * len(values)))]
    return lo, hi
