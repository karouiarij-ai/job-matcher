"""The frozen ground truth (qrels.json), read by the admin lab.

The lab shows, next to each offer it ranks for a test-set CV, the label the
annotators gave the pair, and scores the ranking with the metrics of the
evaluation (evaluation/metrics.py). The numbers on screen are then the same
as in the report, computed by the same code, for any configuration the lab
tries.

qrels.json stays out of Git (data/ is private), so the file may be missing:
the lab then works without labels. It is read again only when it changes on
disk (a new freeze after an annotation round), not on every request.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from evaluation.metrics import MRR_CUTOFF, RELEVANT_FROM, evaluate_cv

KS = (5, 10)


@dataclass(frozen=True)
class Judgments:
    qrels: dict[str, dict[str, int]]     # {cv_key: {offer_id as str: label 0-3}}
    frozen_at: str | None
    kit_id: str | None
    catalog_max_id: int | None           # highest offer id of the judged catalogue
    relevant_from: int

    def for_cv(self, cv_key: str) -> dict[str, int] | None:
        return self.qrels.get(cv_key)


_cache: dict[Path, tuple[float, Judgments | None]] = {}


def parse(doc: dict) -> Judgments:
    """A qrels.json document (format jobmatcher-qrels/1) as Judgments."""
    if doc.get("format") != "jobmatcher-qrels/1":
        raise ValueError(f"not a qrels file: format {doc.get('format')!r}")
    catalog = doc.get("catalog") or {}
    return Judgments(
        qrels={cv: {str(o): int(l) for o, l in labels.items()} for cv, labels in doc["qrels"].items()},
        frozen_at=doc.get("frozen_at"),
        kit_id=doc.get("kit_id"),
        catalog_max_id=catalog.get("max_offer_id"),
        relevant_from=int(doc.get("relevant_from", RELEVANT_FROM)),
    )


def load_judgments(path: Path) -> Judgments | None:
    """The ground truth in path, or None when the file does not exist."""
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        _cache.pop(path, None)
        return None
    cached = _cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    judgments = parse(json.loads(path.read_text(encoding="utf-8")))
    _cache[path] = (mtime, judgments)
    return judgments


def score_ranking(ranking: Sequence[int], judged: dict[str, int],
                  relevant_from: int = RELEVANT_FROM) -> dict[str, float] | None:
    """The evaluation's metrics for one ranking, or None when no judged offer is relevant.

    Only the cut-offs the ranking reaches are reported: a top 5 has no P@10.
    MRR@10 needs a ranking of at least 10 offers, like P@10, or it would
    reward a short list for not going deep enough to miss.
    """
    if not any(l >= relevant_from for l in judged.values()):
        return None
    depth = len(ranking)
    if depth == 0:
        return {}
    ks = [k for k in KS if k <= depth] or [depth]
    scores = evaluate_cv(list(ranking), judged, ks, relevant_from)
    if depth < MRR_CUTOFF:
        scores.pop(f"MRR@{MRR_CUTOFF}", None)
    return scores
