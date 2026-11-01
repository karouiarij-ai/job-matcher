"""Hybrid ranking: late fusion with TF-IDF as a fourth field (iteration 2, step I4).

Embeddings and TF-IDF fail on different CVs: embeddings match synonyms
("backend developer" and "API engineer"), TF-IDF matches the exact words a
recruiter wrote (a tool, a licence, a job title). The hybrid adds the TF-IDF
cosine between the CV's full text and the offer's full text to the fields of
late fusion:

    score(c, j) = minmax( (1 - lam) * sum_k w_k z_k(c, j) + lam * z_tfidf(c, j) )
                  * (1 - sum_r alpha_r * (1 - rule_r))

with the hand-set weights of late fusion (skills 0.5, description 0.3, title
0.2) sharing 1 - lam, and the same rule penalties. The per-CV normalization
of step I2 is required here, not optional: TF-IDF cosines (mostly 0-0.3) and
embedding cosines live on different scales, and without it lam would not be
the share of TF-IDF in the ranking.

lam is taken from LAMBDAS; the evaluation chooses it by leave-one-CV-out
(evaluation/experiments.py), so the reported score does not come from
tuning on the CV it is measured on.
"""
from __future__ import annotations

from ml.fields import candidate_field_texts
from ml.late_fusion import DEFAULT_WEIGHTS, FIELDS, RULE_PENALTIES, late_inputs, rank_late
from ml.recommend import Filters, Recommendation, candidate_profile, to_recommendations

LAMBDAS = (0.1, 0.2, 0.3, 0.4, 0.5)


def hybrid_weights(lam: float) -> dict[str, float]:
    """Late-fusion weights scaled to 1 - lam, plus 'tfidf': lam (summing to 1)."""
    if not 0 <= lam <= 1:
        raise ValueError(f"lam must be in [0, 1], got {lam}")
    weights = {f: w * (1 - lam) for f, w in DEFAULT_WEIGHTS.items()}
    weights["tfidf"] = lam
    return weights


def with_tfidf(rows, tfidf_scores: dict[int, float]):
    """Late-fusion rows plus one 'tfidf' row per offer that has a TF-IDF score."""
    offers = set()
    for row in rows:
        offers.add(row[0])
        yield row
    for oid in sorted(offers):
        if oid in tfidf_scores:
            yield oid, "tfidf", tfidf_scores[oid]


def recommend_hybrid(conn, index, candidate_id: int, model: str, lam: float, k: int = 10,
                     filters: Filters | None = None,
                     penalties: dict[str, float] | None = RULE_PENALTIES) -> list[Recommendation]:
    """Top-k offers for a candidate with the hybrid score (normalized, with rule penalties)."""
    filters = filters or Filters()
    weights = hybrid_weights(lam)
    rows, _, rules, factors = late_inputs(conn, candidate_id, model, filters, list(FIELDS),
                                          "cosine", penalties)
    text = candidate_field_texts(candidate_profile(conn, candidate_id) or {}).get("full")
    tfidf = {}
    if text:
        tfidf = {int(oid): float(s) for oid, s in zip(index.offer_ids, index.scores(text))}
    ranked = rank_late(list(with_tfidf(rows, tfidf)), weights, k, filters.min_score, factors,
                       normalize=True)
    recs = to_recommendations(conn, [(oid, score) for oid, score, _ in ranked])
    breakdowns = {oid: breakdown for oid, _, breakdown in ranked}
    for rec in recs:
        rec.breakdown = breakdowns[rec.offer_id]
        rec.rules = rules.get(rec.offer_id)
    return recs
