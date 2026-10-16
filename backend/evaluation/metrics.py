"""Ranking metrics for the recommendation experiments.

Inputs
------
- qrels: the frozen ground truth, {cv_key: {offer_id: label}} with labels on
  the 0-3 scale of the annotation guide (0 not relevant, 1 marginal,
  2 relevant, 3 highly relevant). Offer ids may be ints or strings (JSON keys).
- a run: the output of one system, {cv_key: [offer_id, ...]} ranked best first.

Conventions (each one is a choice the report has to state)
-----------------------------------------------------------
- Binary relevance: an offer is relevant when its label is at least
  ``relevant_from`` (2 by default, as in qrels.json). Precision, recall and
  reciprocal rank use this binary view; NDCG uses the graded labels, so a
  marginal offer (1) still earns a small gain.
- Unjudged offers count as not relevant. This is the pooling assumption: an
  offer that no pooled system ranked in its top 10 was never judged. For the
  pooled systems every offer of the top 10 is judged by construction, so the
  assumption only matters for systems added after the pool was built. The
  share of judged offers in the top k (``judged@k``) is reported next to the
  metrics so that such a system is never compared on a hidden bias.
- MRR is cut at rank 10 (MRR@10): below the pooling depth the first relevant
  offer could be an unjudged one, so a reciprocal rank computed there would
  not be reliable.
- NDCG uses the exponential gain 2^rel - 1 and the log2(i + 1) discount of
  Jarvelin and Kekalainen; the ideal ranking is built from all the judged
  labels of the CV, not only from the offers the system retrieved.
- Recall is relative to the pool: its denominator is the number of judged
  relevant offers of the CV, the only relevant offers known.
- A CV with no relevant offer at all is left out of every metric (the
  trec_eval convention): recall and NDCG are undefined for it, and its
  precision would be 0 for every system, so it cannot separate them. The
  excluded CVs are listed, and every system is averaged over the same CVs,
  which the paired tests require.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence

RELEVANT_FROM = 2
DEFAULT_KS = (5, 10)
MRR_CUTOFF = 10

Qrels = Mapping[str, Mapping]          # {cv_key: {offer_id: label}}
Run = Mapping[str, Sequence]           # {cv_key: [offer_id, ...]}


# ---------------------------------------------------------------- one CV
def _labels(ranking: Sequence, judgments: Mapping[str, int]) -> list[int | None]:
    """Label of each ranked offer, None when the offer was never judged."""
    return [judgments.get(str(oid)) for oid in ranking]


def _normalise(judgments: Mapping) -> dict[str, int]:
    return {str(k): int(v) for k, v in judgments.items()}


def precision_at_k(labels: Sequence[int | None], k: int, relevant_from: int = RELEVANT_FROM) -> float:
    """Share of the top k positions holding a relevant offer.

    The denominator is always k: a ranking shorter than k (strict filters
    left few offers) is penalised for the empty positions, as in trec_eval.
    """
    _check_k(k)
    return sum(1 for x in labels[:k] if x is not None and x >= relevant_from) / k


def recall_at_k(labels: Sequence[int | None], k: int, n_relevant: int,
                relevant_from: int = RELEVANT_FROM) -> float:
    """Share of the CV's judged relevant offers found in the top k."""
    _check_k(k)
    if n_relevant <= 0:
        raise ValueError("recall is undefined for a CV without relevant offers")
    return sum(1 for x in labels[:k] if x is not None and x >= relevant_from) / n_relevant


def reciprocal_rank(labels: Sequence[int | None], cutoff: int = MRR_CUTOFF,
                    relevant_from: int = RELEVANT_FROM) -> float:
    """1 / rank of the first relevant offer within the cut-off, 0 if there is none."""
    _check_k(cutoff)
    for rank, x in enumerate(labels[:cutoff], 1):
        if x is not None and x >= relevant_from:
            return 1.0 / rank
    return 0.0


def gain(label: int | None) -> float:
    """Exponential gain 2^rel - 1: 0, 1, 3, 7 for labels 0-3; unjudged counts as 0."""
    return 0.0 if not label else float(2 ** label - 1)


def dcg_at_k(labels: Sequence[int | None], k: int) -> float:
    """Discounted cumulative gain: sum of gain / log2(rank + 1) over the top k."""
    _check_k(k)
    return sum(gain(x) / math.log2(rank + 1) for rank, x in enumerate(labels[:k], 1))


def ndcg_at_k(labels: Sequence[int | None], k: int, all_labels: Iterable[int]) -> float:
    """DCG@k divided by the DCG@k of the ideal ranking of all the CV's judged labels."""
    ideal = dcg_at_k(sorted(all_labels, reverse=True), k)
    if ideal == 0:
        raise ValueError("NDCG is undefined for a CV whose judged offers all have gain 0")
    return dcg_at_k(labels, k) / ideal


def judged_at_k(labels: Sequence[int | None], k: int) -> float:
    """Share of the top k positions holding a judged offer (empty positions count as judged)."""
    _check_k(k)
    top = labels[:k]
    unjudged = sum(1 for x in top if x is None)
    return 1.0 - unjudged / k


def _check_k(k: int) -> None:
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")


# ---------------------------------------------------------------- metric names
def metric_names(ks: Sequence[int] = DEFAULT_KS) -> list[str]:
    """Column order of the result tables: P@k, R@k, NDCG@k for each k, then MRR@10."""
    names = [f"{m}@{k}" for k in ks for m in ("P", "R", "NDCG")]
    return names + [f"MRR@{MRR_CUTOFF}"]


def evaluate_cv(ranking: Sequence, judgments: Mapping, ks: Sequence[int] = DEFAULT_KS,
                relevant_from: int = RELEVANT_FROM) -> dict[str, float]:
    """Every metric for one CV, plus judged@k. The CV must have a relevant offer."""
    judged = _normalise(judgments)
    n_rel = sum(1 for v in judged.values() if v >= relevant_from)
    if n_rel == 0:
        raise ValueError("the CV has no relevant offer: leave it out (see evaluated_cvs)")
    seen: set[str] = set()
    unique = []
    for oid in ranking:                    # a duplicated offer would be counted twice
        if str(oid) not in seen:
            seen.add(str(oid))
            unique.append(oid)
    labels = _labels(unique, judged)
    out: dict[str, float] = {}
    for k in ks:
        out[f"P@{k}"] = precision_at_k(labels, k, relevant_from)
        out[f"R@{k}"] = recall_at_k(labels, k, n_rel, relevant_from)
        out[f"NDCG@{k}"] = ndcg_at_k(labels, k, judged.values())
        out[f"judged@{k}"] = judged_at_k(labels, k)
    out[f"MRR@{MRR_CUTOFF}"] = reciprocal_rank(labels, MRR_CUTOFF, relevant_from)
    return out


# ---------------------------------------------------------------- a whole run
def evaluated_cvs(qrels: Qrels, relevant_from: int = RELEVANT_FROM) -> tuple[list[str], list[str]]:
    """(CVs that are evaluated, CVs left out because no judged offer is relevant), sorted."""
    kept, dropped = [], []
    for cv in sorted(qrels):
        has_rel = any(int(v) >= relevant_from for v in qrels[cv].values())
        (kept if has_rel else dropped).append(cv)
    return kept, dropped


def evaluate_run(run: Run, qrels: Qrels, ks: Sequence[int] = DEFAULT_KS,
                 relevant_from: int = RELEVANT_FROM) -> dict[str, dict[str, float]]:
    """Per-CV metrics of a run, {cv_key: {metric: value}}, over the evaluated CVs.

    A CV of the ground truth that the run does not rank gets an empty ranking
    (all metrics 0), never a silent omission: a system that fails on a CV
    must pay for it.
    """
    cvs, _ = evaluated_cvs(qrels, relevant_from)
    return {cv: evaluate_cv(run.get(cv, []), qrels[cv], ks, relevant_from) for cv in cvs}


def mean_scores(per_cv: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """Mean of each metric over the CVs (the 'M' of MRR, the macro-average of the others)."""
    if not per_cv:
        raise ValueError("no CV to average")
    names = next(iter(per_cv.values())).keys()
    return {m: sum(s[m] for s in per_cv.values()) / len(per_cv) for m in names}


def column(per_cv: Mapping[str, Mapping[str, float]], metric: str,
           cvs: Sequence[str] | None = None) -> list[float]:
    """One metric for every CV, in a fixed CV order (the order pairs two systems)."""
    keys = sorted(per_cv) if cvs is None else list(cvs)
    return [per_cv[cv][metric] for cv in keys]
