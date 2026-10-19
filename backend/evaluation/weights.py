"""Learning the late-fusion field weights from the labeled pairs.

The hand-set weights (skills 0.5, description 0.3, title 0.2) encode a
recruiter's order of importance. This module searches for better ones, with
a protocol that keeps the evaluation honest:

- Search space: a grid over the simplex w_skills + w_description + w_title = 1
  with a step of 0.1 (66 vectors), each weight allowed to reach 0. The
  penalty strengths of the rules stay fixed, to keep the search small for a
  few dozen CVs.
- Objective: mean NDCG@10 over the evaluated CVs, the primary metric.
- Validation: leave-one-CV-out. For each CV, the weights are chosen on the
  other CVs and then used to rank the CV left out; the learned configuration
  is scored on these held-out rankings only, so no CV is ever ranked with
  weights chosen on its own labels.
- Ties (several vectors with the same mean) go to the vector closest to the
  hand-set weights (L1 distance), then to the first in grid order: without
  evidence for a change, the prior stays.

The functions here are pure: they take a table of scores
{weight index: {cv: NDCG@10}} computed elsewhere (scripts/tune_weights.py).
"""
from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Mapping, Sequence

from ml.late_fusion import DEFAULT_WEIGHTS, FIELDS

Weights = dict[str, float]


def simplex_grid(step: float = 0.1, fields: Sequence[str] = FIELDS) -> list[Weights]:
    """Every weight vector on the simplex with the given step, in a fixed order."""
    n = round(1 / step)
    if abs(n * step - 1) > 1e-9:
        raise ValueError("1 must be a multiple of the step")
    if len(fields) != 3:
        raise ValueError("the grid is defined for three fields")
    out = []
    for i in range(n + 1):
        for j in range(n + 1 - i):
            out.append({fields[0]: round(i / n, 10), fields[1]: round(j / n, 10),
                        fields[2]: round((n - i - j) / n, 10)})
    return out


def distance(a: Weights, b: Weights) -> float:
    return sum(abs(a.get(f, 0) - b.get(f, 0)) for f in set(a) | set(b))


def key(w: Weights, fields: Sequence[str] = FIELDS) -> str:
    """'0.5/0.3/0.2', in field order."""
    return "/".join(f"{w[f]:g}" for f in fields)


def mean_over(scores: Mapping[str, float], cvs: Sequence[str]) -> float:
    return statistics.fmean(scores[cv] for cv in cvs) if cvs else 0.0


def choose(grid: Sequence[Weights], table: Mapping[int, Mapping[str, float]],
           cvs: Sequence[str], prior: Weights = DEFAULT_WEIGHTS) -> int:
    """Index of the best weight vector on these CVs (ties: closest to the prior)."""
    if not cvs:
        raise ValueError("no CV to choose the weights on")
    return min(range(len(grid)),
               key=lambda i: (-round(mean_over(table[i], cvs), 12), round(distance(grid[i], prior), 9), i))


def leave_one_out(grid: Sequence[Weights], table: Mapping[int, Mapping[str, float]],
                  cvs: Sequence[str], prior: Weights = DEFAULT_WEIGHTS) -> dict[str, int]:
    """For each CV, the index of the weights chosen on all the other CVs."""
    if len(cvs) < 2:
        raise ValueError("leave-one-out needs at least two CVs")
    return {cv: choose(grid, table, [c for c in cvs if c != cv], prior) for cv in cvs}


def fold_summary(grid: Sequence[Weights], folds: Mapping[str, int],
                 fields: Sequence[str] = FIELDS) -> dict:
    """How stable the chosen weights are across the folds."""
    chosen = [grid[i] for i in folds.values()]
    counts = Counter(key(w, fields) for w in chosen)
    return {
        "mean": {f: statistics.fmean(w[f] for w in chosen) for f in fields},
        "sd": {f: statistics.pstdev(w[f] for w in chosen) for f in fields},
        "min": {f: min(w[f] for w in chosen) for f in fields},
        "max": {f: max(w[f] for w in chosen) for f in fields},
        "distinct": len(counts),
        "most_common": counts.most_common(1)[0][0],
        "most_common_count": counts.most_common(1)[0][1],
        "folds": len(chosen),
    }


def tune(grid: Sequence[Weights], table: Mapping[int, Mapping[str, float]],
         cvs: Sequence[str], prior: Weights = DEFAULT_WEIGHTS) -> dict:
    """The whole protocol on a score table; every number of the report's weights table.

    - in_sample: mean NDCG@10 of every grid vector on all CVs (optimistic);
    - prior: the hand-set weights, their in-sample mean and rank in the grid;
    - best_all: the vector chosen on all CVs, the configuration to deploy;
    - folds: the vector chosen for each held-out CV, and how stable it is;
    - held_out: per-CV NDCG@10 of the held-out rankings and their mean, the
      honest estimate of the learned configuration.
    """
    in_sample = {i: mean_over(table[i], cvs) for i in range(len(grid))}
    order = sorted(in_sample, key=lambda i: (-in_sample[i], distance(grid[i], prior), i))
    prior_i = next((i for i, w in enumerate(grid) if distance(w, prior) < 1e-9), None)
    best_i = choose(grid, table, cvs, prior)
    folds = leave_one_out(grid, table, cvs, prior)
    held = {cv: table[folds[cv]][cv] for cv in cvs}
    return {
        "cvs": list(cvs),
        "grid": [dict(w) for w in grid],
        "in_sample": {key(grid[i]): in_sample[i] for i in order},
        "prior": {"weights": dict(prior),
                  "in_sample": in_sample[prior_i] if prior_i is not None else None,
                  "rank": order.index(prior_i) + 1 if prior_i is not None else None},
        "best_all": {"weights": dict(grid[best_i]), "in_sample": in_sample[best_i]},
        "folds": {cv: dict(grid[i]) for cv, i in folds.items()},
        "fold_summary": fold_summary(grid, folds),
        "held_out": {"per_cv": held, "mean": mean_over(held, cvs)},
    }
