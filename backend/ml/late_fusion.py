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
title), and are later tuned on labeled pairs (experiment E3).

Requirement penalties (ml/rules.py): two rules compare the offer's
requirements with the profile, because they are quantities that embeddings
do not compare: years of experience against the required range, and the
highest degree against the required education level. Each gives a fit in
[0, 1], which lowers the similarity score S above:

    score(c, j) = S(c, j) * (1 - sum_r alpha_r * (1 - rule_r))

with alpha = 0.1 for both rules (RULE_PENALTIES): a full mismatch on one
rule removes 10% of the score. The rules are penalties rather than more
terms of the weighted sum because a requirement only matters for a relevant
offer: added to the sum, meeting the degree of an unrelated job raised it
as much as a relevant one, and a Bac-level CV saw unrelated low-requirement
offers overtake offers of its own field. As a factor, the rules can only
lower a score, in proportion to its relevance. They are not hard filters
either: requirements are often loose in practice, and an offer slightly
above the candidate's experience is still worth showing, lower down.

Missing fields: when a field is empty on either side (an offer whose skills
could not be extracted, a CV without a title), its weight is redistributed
over the fields both sides have, in proportion to their weights. A field the
extraction missed is not evidence of a bad match, so it should not pull the
score to zero.

Two variants of the skills component are compared in the experiments:

    skills="cosine"     cosine between the two skill lists, each embedded as
                        one vector (like the other fields)
    skills="coverage"   IDF-weighted, smoothed share of the offer's skills the
                        CV covers, matched skill by skill (ml/skills.py)

The cosine variant averages a long skill list into one generic vector, so
unrelated lists still score 0.55-0.75; coverage keeps every skill separate
and is asymmetric (the offer's requirements against the CV). With coverage,
every recommendation also carries its matched and missing skills.

Per-CV normalization (normalize=True, iteration 2): the models do not use
the cosine scale the same way. E5 puts every offer between 0.79 and 0.84,
so a 10% penalty (about 0.08) removes several times the spread of its
scores and the rules, not the content, decide the ranking; and skill
coverage, spread over 0.1-0.5, outweighs E5's narrow field similarities
whatever the weights say. Normalization makes both scale-free, per CV:

    z_k(c, j) = (cos(c_k, j_k) - mean_k) / sd_k      over the CV's eligible offers
    Z(c, j)   = sum_k w_k z_k(c, j)                   (same redistribution)
    score     = minmax(Z)(c, j) * (1 - sum_r alpha_r * (1 - rule_r))

so a weight w_k is the field's real share of the ranking, and a 10% penalty
means the same for every model. Without penalties the min-max step does
not change the order; with them it gives the factor a positive, bounded
score to act on. Weights and alpha are unchanged (nothing is tuned). The
breakdown keeps the raw similarities, which is what the interface shows.

Every recommendation keeps its per-field breakdown (similarity, effective
weight, contribution), which the interface shows to explain the score.

Hard filters are the same as for every other method (offer_conditions).
"""
from __future__ import annotations

from dataclasses import dataclass

from ml.recommend import Filters, Recommendation, offer_conditions, to_recommendations
from ml.rules import RuleMatch, candidate_education_level, check_penalties, match_rules
from ml.skills import (CandidateSkills, SkillMatch, SkillVectors, SkillWeights, load_skill_vectors,
                       threshold_for)

FIELDS = ("skills", "description", "title")
DEFAULT_WEIGHTS = {"skills": 0.5, "description": 0.3, "title": 0.2}
RULE_PENALTIES = {"experience": 0.1, "education": 0.1}
SKILL_MODES = ("cosine", "coverage")


@dataclass
class FieldScore:
    similarity: float     # cosine similarity between the CV field and the offer field
    weight: float         # effective weight after redistribution (weights sum to 1)

    @property
    def contribution(self) -> float:
        return self.weight * self.similarity


def check_weights(weights: dict[str, float]) -> dict[str, float]:
    """Validate weights: known fields, non-negative, summing to 1."""
    unknown = set(weights) - set(FIELDS)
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


def standardize(per_offer: dict[int, dict[str, float]]) -> dict[int, dict[str, float]]:
    """Each field's similarity as a z-score over the offers that have the field.

    A field with fewer than two values or no spread gives 0 (no information).
    """
    values: dict[str, list[float]] = {}
    for sims in per_offer.values():
        for field, s in sims.items():
            values.setdefault(field, []).append(s)
    stats = {}
    for field, xs in values.items():
        mean = sum(xs) / len(xs)
        sd = (sum((x - mean) ** 2 for x in xs) / len(xs)) ** 0.5
        stats[field] = (mean, sd)
    return {oid: {f: (s - stats[f][0]) / stats[f][1] if stats[f][1] > 1e-12 else 0.0
                  for f, s in sims.items()}
            for oid, sims in per_offer.items()}


def min_max(scores: dict[int, float]) -> dict[int, float]:
    """Scores rescaled to [0, 1]; all equal gives 1."""
    if not scores:
        return {}
    lo, hi = min(scores.values()), max(scores.values())
    if hi - lo <= 1e-12:
        return {oid: 1.0 for oid in scores}
    return {oid: (v - lo) / (hi - lo) for oid, v in scores.items()}


def rank_late(rows, weights: dict[str, float], k: int, min_score: float | None = None,
              factors: dict[int, float] | None = None,
              normalize: bool = False) -> list[tuple[int, float, dict[str, FieldScore]]]:
    """Fuse (offer_id, field, similarity) rows and return the top k, best first.

    `factors` multiplies each offer's fused score (requirement penalties);
    the minimum score applies to the final score. normalize=True ranks on
    per-CV standardized fields and a min-max-scaled fused score (see the
    module docstring); the breakdown keeps the raw similarities. Ties are
    broken by offer id, so the ranking is deterministic.
    """
    factors = factors or {}
    per_offer: dict[int, dict[str, float]] = {}
    for oid, field, similarity in rows:
        per_offer.setdefault(oid, {})[field] = float(similarity)
    raw = {oid: fuse(sims, weights) for oid, sims in per_offer.items()}
    raw = {oid: f for oid, f in raw.items() if f is not None}
    if normalize:
        z = standardize(per_offer)
        base = min_max({oid: fuse(z[oid], weights)[0] for oid in raw})
    else:
        base = {oid: f[0] for oid, f in raw.items()}
    scored = []
    for oid, fused in raw.items():
        score = base[oid] * factors.get(oid, 1.0)
        if min_score is None or score >= min_score:
            scored.append((oid, score, fused[1]))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return scored[:k]


_skill_vectors: dict[str, tuple[int, SkillVectors]] = {}


def skill_vectors(conn, model: str) -> SkillVectors:
    """Skill embeddings of a model, cached and reloaded when new skills were embedded."""
    count = conn.execute("SELECT count(*) FROM skill_embeddings WHERE model = %s",
                         (model,)).fetchone()[0]
    cached = _skill_vectors.get(model)
    if cached is None or cached[0] != count:
        _skill_vectors[model] = (count, load_skill_vectors(conn, model))
    return _skill_vectors[model][1]


_skill_weights: dict[str, object] = {}


CATALOG_WHERE = "NOT is_duplicate AND (%(max_id)s::bigint IS NULL OR id <= %(max_id)s::bigint)"


def skill_weights(conn, max_offer_id: int | None = None) -> SkillWeights:
    """IDF weights of skills across the offer catalogue, recomputed when offers change.

    max_offer_id restricts the catalogue to the frozen evaluation catalogue
    (Filters.catalog_max_id), like the hard filters.
    """
    params = {"max_id": max_offer_id}
    stamp = (max_offer_id,) + tuple(conn.execute(
        f"SELECT count(*), max(id) FROM offers WHERE {CATALOG_WHERE}", params).fetchone())
    if _skill_weights.get("stamp") != stamp:
        lists = ((req or []) + (nice or []) for req, nice in conn.execute(
            f"SELECT required_skills, nice_to_have_skills FROM offers WHERE {CATALOG_WHERE}",
            params))
        _skill_weights.update(stamp=stamp, weights=SkillWeights(lists))
    return _skill_weights["weights"]


def candidate_text(profile: dict | None) -> str:
    """CV text searched for skill mentions: title, summary and experience."""
    profile = profile or {}
    return "\n".join(str(profile[k]) for k in ("title", "summary", "experience_text")
                     if profile.get(k))


def match_offer_skills(conn, candidate_id: int, model: str, offer_ids: list[int],
                       max_offer_id: int | None = None) -> dict[int, SkillMatch]:
    """Matched and missing skills of each offer for a candidate.

    Usable with any ranking method, to explain the offers it returned.
    A candidate with neither a skill list nor any CV text gets no match
    (an empty dict).
    """
    row = conn.execute("SELECT skills, profile FROM candidates WHERE id = %s",
                       (candidate_id,)).fetchone()
    if not row or not offer_ids:
        return {}
    cv_skills, text = row[0] or [], candidate_text(row[1])
    if not cv_skills and not text:
        return {}
    cand = CandidateSkills(cv_skills, skill_vectors(conn, model), threshold_for(model),
                           text=text, weights=skill_weights(conn, max_offer_id))
    rows = conn.execute("SELECT id, required_skills, nice_to_have_skills FROM offers "
                        "WHERE id = ANY(%s)", (list(offer_ids),))
    return {oid: cand.match(req or [], nice or []) for oid, req, nice in rows}


def match_offer_rules(conn, candidate_id: int, offer_ids: list[int]) -> dict[int, RuleMatch]:
    """Experience and education rules of each offer for a candidate.

    Usable with any ranking method, to explain the offers it returned. The
    candidate's level and years are read once; the offers' requirements come
    from the "Détails de l'annonce" block stored in offers.raw.
    """
    row = conn.execute("SELECT years_of_experience, profile->'education' FROM candidates "
                       "WHERE id = %s", (candidate_id,)).fetchone()
    if not row or not offer_ids:
        return {}
    years, level = row[0], candidate_education_level(row[1])
    rows = conn.execute("SELECT id, raw->>'experience', raw->>'education_level' FROM offers "
                        "WHERE id = ANY(%s)", (list(offer_ids),))
    return {oid: match_rules(years, level, exp, edu) for oid, exp, edu in rows}


def with_coverage(rows, matches: dict[int, SkillMatch]):
    """Replace the 'skills' similarity of each offer by its skill coverage.

    Every matched offer gets a coverage, a neutral 0.5 when it lists no
    skill (smoothing, see ml/skills.py), so the skills field is never
    dropped for an offer whose skills could not be extracted.
    """
    offers = set()
    for oid, field, similarity in rows:
        offers.add(oid)
        if field != "skills":
            yield oid, field, similarity
    for oid in offers:
        if oid in matches:
            yield oid, "skills", matches[oid].coverage


def late_inputs(conn, candidate_id: int, model: str, filters: Filters,
                fields: list[str] = FIELDS, skills: str = "cosine",
                penalties: dict[str, float] | None = None):
    """Everything late fusion needs for one candidate, before the weights are applied.

    Returns (rows, matches, rules, factors): the (offer_id, field, similarity)
    rows of every eligible offer, with the skills similarity replaced by the
    coverage when skills="coverage"; the skill matches and rule matches; and
    the penalty factor of each offer. The weights only enter in rank_late, so
    the weight tuning (scripts/tune_weights.py) computes these inputs once
    per CV and ranks them with every weight vector, exactly as the
    application would.
    """
    if skills not in SKILL_MODES:
        raise ValueError(f"skills must be one of {SKILL_MODES}, got {skills!r}")
    penalties = check_penalties(dict(penalties or {}))
    sql, params = build_late_query(filters, list(fields))
    params.update(candidate_id=candidate_id, model=model)
    rows = list(conn.execute(sql, params))
    matches: dict[int, SkillMatch] = {}
    if skills == "coverage":
        matches = match_offer_skills(conn, candidate_id, model, sorted({r[0] for r in rows}),
                                     filters.catalog_max_id)
        rows = list(with_coverage(rows, matches)) if matches else \
            [r for r in rows if r[1] != "skills"]
    rules: dict[int, RuleMatch] = {}
    if any(a > 0 for a in penalties.values()):
        rules = match_offer_rules(conn, candidate_id, sorted({r[0] for r in rows}))
    factors = {oid: m.factor(penalties) for oid, m in rules.items()}
    return rows, matches, rules, factors


def recommend_late(conn, candidate_id: int, model: str, k: int = 10,
                   filters: Filters | None = None,
                   weights: dict[str, float] | None = None,
                   skills: str = "cosine",
                   penalties: dict[str, float] | None = None,
                   normalize: bool = False) -> list[Recommendation]:
    """Top-k offers for a candidate with late fusion, each with its score breakdown.

    skills="coverage" scores the skills field by skill coverage instead of
    cosine similarity, and attaches the matched and missing skills.
    penalties (e.g. RULE_PENALTIES) lowers each score by the experience and
    education rules and attaches their details; base_score keeps the score
    before the penalties. normalize=True ranks on per-CV normalized scores
    (iteration 2 experiments; see the module docstring).
    """
    filters = filters or Filters()
    weights = check_weights(dict(weights or DEFAULT_WEIGHTS))
    fields = [f for f, w in weights.items() if w > 0]
    rows, matches, rules, factors = late_inputs(conn, candidate_id, model, filters, fields,
                                                skills, penalties)
    ranked = rank_late(rows, weights, k, filters.min_score, factors, normalize)
    recs = to_recommendations(conn, [(oid, score) for oid, score, _ in ranked])
    breakdowns = {oid: breakdown for oid, _, breakdown in ranked}
    for rec in recs:
        rec.breakdown = breakdowns[rec.offer_id]
        rec.skills = matches.get(rec.offer_id)
        rec.rules = rules.get(rec.offer_id)
        if rec.rules is not None:
            rec.base_score = sum(fs.contribution for fs in rec.breakdown.values())
    return recs
