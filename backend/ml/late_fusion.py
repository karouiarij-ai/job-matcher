"""Late fusion: rank offers by a weighted sum of per-field similarities.

Each field of the CV is compared with the same field of the offer, using the
vectors already stored for early fusion's sibling fields (ml/fields.py):

    CV field      offer field     weight   what it measures
    skills        skills          0.5      skill overlap, the core of a match
    description   description     0.3      experience and summary vs the job's tasks
    title         title           0.2      current or target role vs the job title

    score(c, j) = sum_k w_k * cos(c_k, j_k),   sum_k w_k = 1

These are the hand-set weights of experiment E2. They follow the order of
importance a recruiter would give (skills first, then experience, then the
title), and are later tuned on labeled pairs (experiment E3). Education is
not an embedded field of the offers: it is handled as a rule component.

Missing fields: when a field is empty on either side (an offer whose skills
could not be extracted, a CV without a title), its weight is redistributed
over the fields both sides have, in proportion to their weights. A field the
extraction missed is not evidence of a bad match, so it should not pull the
score to zero.

Every recommendation keeps its per-field breakdown (similarity, effective
weight, contribution), which the interface shows to explain the score.

Hard filters are the same as for every other method (offer_conditions).
"""
from __future__ import annotations

from dataclasses import dataclass

from ml.recommend import Filters, Recommendation, offer_conditions, to_recommendations

DEFAULT_WEIGHTS = {"skills": 0.5, "description": 0.3, "title": 0.2}


@dataclass
class FieldScore:
    similarity: float     # cosine similarity between the CV field and the offer field
    weight: float         # effective weight after redistribution (weights sum to 1)

    @property
    def contribution(self) -> float:
        return self.weight * self.similarity


def check_weights(weights: dict[str, float]) -> dict[str, float]:
    """Validate weights: known fields, non-negative, summing to 1."""
    unknown = set(weights) - set(DEFAULT_WEIGHTS)
    if unknown:
        raise ValueError(f"unknown late-fusion fields: {sorted(unknown)}")
    if any(w < 0 for w in weights.values()):
        raise ValueError("late-fusion weights must be non-negative")
    if abs(sum(weights.values()) - 1) > 1e-6:
        raise ValueError(f"late-fusion weights must sum to 1, got {sum(weights.values()):.4f}")
    return weights


def fuse(similarities: dict[str, float], weights: dict[str, float]) -> tuple[float, dict[str, FieldScore]] | None:
    """Combine per-field similarities into one score.

    `similarities` holds the fields present on both sides. Their weights are
    renormalized to sum to 1. Returns None when no weighted field is present.
    """
    present = {f: s for f, s in similarities.items() if weights.get(f, 0) > 0}
    total = sum(weights[f] for f in present)
    if total == 0:
        return None
    breakdown = {f: FieldScore(similarity=s, weight=weights[f] / total) for f, s in present.items()}
    return sum(fs.contribution for fs in breakdown.values()), breakdown


def build_late_query(filters: Filters, fields: list[str]) -> tuple[str, dict]:
    """SQL returning (offer_id, field, similarity) for every eligible offer and field.

    One row per field present on both sides; candidate_id and model are bound later.
    """
    where, params = offer_conditions(filters)
    where = ["c.candidate_id = %(candidate_id)s", "c.model = %(model)s",
             "c.field = ANY(%(fields)s)", *where]
    params["fields"] = list(fields)
    sql = f"""
SELECT o.id, c.field, -(e.embedding <#> c.embedding) AS similarity
FROM candidate_embeddings c
JOIN offer_embeddings e ON e.model = c.model AND e.field = c.field
JOIN offers o ON o.id = e.offer_id
WHERE {' AND '.join(where)}
"""
    return sql, params


def rank_late(rows, weights: dict[str, float], k: int,
              min_score: float | None = None) -> list[tuple[int, float, dict[str, FieldScore]]]:
    """Fuse (offer_id, field, similarity) rows and return the top k, best first.

    Ties are broken by offer id, so the ranking is deterministic.
    """
    per_offer: dict[int, dict[str, float]] = {}
    for oid, field, similarity in rows:
        per_offer.setdefault(oid, {})[field] = float(similarity)
    scored = []
    for oid, sims in per_offer.items():
        fused = fuse(sims, weights)
        if fused and (min_score is None or fused[0] >= min_score):
            scored.append((oid, fused[0], fused[1]))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return scored[:k]


def recommend_late(conn, candidate_id: int, model: str, k: int = 10,
                   filters: Filters | None = None,
                   weights: dict[str, float] | None = None) -> list[Recommendation]:
    """Top-k offers for a candidate with late fusion, each with its score breakdown."""
    filters = filters or Filters()
    weights = check_weights(dict(weights or DEFAULT_WEIGHTS))
    sql, params = build_late_query(filters, [f for f, w in weights.items() if w > 0])
    params.update(candidate_id=candidate_id, model=model)
    ranked = rank_late(conn.execute(sql, params), weights, k, filters.min_score)
    recs = to_recommendations(conn, [(oid, score) for oid, score, _ in ranked])
    breakdowns = {oid: breakdown for oid, _, breakdown in ranked}
    for rec in recs:
        rec.breakdown = breakdowns[rec.offer_id]
    return recs
