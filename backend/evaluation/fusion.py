"""Reciprocal Rank Fusion (RRF) of several rankings (iteration 2, step I3).

Each offer receives, from every system that ranked it, 1 / (k + rank), and
the offers are sorted by the sum (Cormack, Clarke and Buettcher, 2009):

    RRF(j) = sum_s 1 / (k + rank_s(j)),   k = 60

Why ranks rather than scores: the systems fused here do not share a scale
(TF-IDF cosines, MiniLM cosines around 0.3-0.6, E5 cosines around 0.8), so
adding their scores would let one scale dominate. Ranks are on the same
scale for every system. An offer placed well by two systems overtakes one
placed first by a single system, which is what combining systems that win
on different sectors needs.

Why k = 60: it is the value of the original paper, used as the standard
default; it flattens the gap between the first ranks so that no single
system decides the top alone. It is not tuned on the test set.

An offer outside a system's ranking (deeper than the run's depth) gets
nothing from that system. Ties are broken by offer id, so the fused ranking
is deterministic.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

K = 60


def rrf(rankings: Sequence[Sequence[int]], k: int = K, depth: int | None = None) -> list[int]:
    """Fuse ranked lists of offer ids (best first) into one ranked list."""
    if k < 0:
        raise ValueError("k must be non-negative")
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, oid in enumerate(ranking, start=1):
            scores[oid] = scores.get(oid, 0.0) + 1.0 / (k + rank)
    fused = sorted(scores, key=lambda oid: (-scores[oid], oid))
    return fused[:depth] if depth is not None else fused


def rrf_runs(runs: Sequence[Mapping[str, Sequence[int]]], k: int = K,
             depth: int | None = None) -> dict[str, list[int]]:
    """Fuse several runs ({cv: ranked offer ids}) CV by CV; every run must cover the same CVs."""
    if not runs:
        raise ValueError("no run to fuse")
    cvs = set(runs[0])
    if any(set(r) != cvs for r in runs[1:]):
        raise ValueError("the runs to fuse do not cover the same CVs")
    return {cv: rrf([r[cv] for r in runs], k, depth) for cv in sorted(cvs)}
