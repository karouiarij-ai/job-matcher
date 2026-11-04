"""Content-based recommendation: rank job offers for a candidate.

Early fusion: the candidate's 'full' vector (title + skills + description)
is compared with each offer's 'full' vector. Both are L2-normalized, so the
cosine similarity is their dot product; pgvector's `<#>` operator returns
the negative dot product, which is why scores are `-(a <#> b)` and offers
are sorted by `a <#> b` ascending, ties broken by offer id so rankings are
reproducible (as in late fusion).

Hard filters are applied in the same SQL query, before ranking
(pre-filtering): duplicates and inactive offers are never shown, the offer
must be written in a language the candidate speaks, and optional filters
restrict cities and contract types. A minimum score hides weak matches.

The search is exact (no vector index): with about a thousand offers a full
scan takes milliseconds, and exact results keep the evaluation free of
approximation error.

Required languages: an offer requiring a foreign language other than English
(German, Italian, Spanish, Portuguese, Russian, Turkish, Dutch, Chinese) is
hidden from a candidate who does not speak it. Arabic, French and English are never
blocking: they are near-universal in the Tunisian market, CVs often omit
Arabic, and the candidate can judge an English requirement from the offer.
Offers whose required languages are unknown (NULL) are kept.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Offer languages compatible with a spoken language. "mixed" means French and
# English in the same offer, so it suits a candidate who speaks either one.
MIXED_LANGUAGES = {"fr", "en"}

# Required languages that make an offer ineligible for a candidate who does not speak them.
# Every code that db/init/13_offer_languages_more.sql can produce, except ar/fr/en.
BLOCKING_LANGUAGES = frozenset({"de", "it", "es", "pt", "ru", "tr", "nl", "zh"})


@dataclass
class Filters:
    languages: list[str] | None = None        # spoken languages (ISO codes); None = no filter
    cities: list[str] = field(default_factory=list)
    contract_types: list[str] = field(default_factory=list)
    min_score: float | None = None
    # Evaluation only: rank the frozen catalogue of the test collection, i.e.
    # the non-duplicate offers with an id up to this value, whatever their
    # current activity. Offers scraped or retired after the annotation would
    # otherwise change what the pooled systems rank. None (the application):
    # the current active catalogue.
    catalog_max_id: int | None = None


@dataclass
class Recommendation:
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    language: str | None
    url: str | None
    score: float
    # Late fusion only: {field: FieldScore}, the per-field part of the score.
    breakdown: dict | None = None
    # Skill-level explanation: a SkillMatch (matched and missing skills), see ml/skills.py.
    skills: object | None = None
    # Experience and education rules: a RuleMatch, see ml/rules.py.
    rules: object | None = None
    # Score before the requirement penalties (late fusion with rules only).
    base_score: float | None = None
    # Hybrid only: the per-CV normalized score that orders the offers (score
    # stays the absolute late-fusion score shown on the cards), and the
    # TF-IDF cosine between the CV's and the offer's full texts.
    rank_score: float | None = None
    keyword_score: float | None = None


def offer_languages(spoken: list[str]) -> list[str]:
    """Offer languages a candidate can read: their spoken languages, plus
    'mixed' when they speak French or English."""
    allowed = sorted(set(spoken))
    if MIXED_LANGUAGES & set(spoken):
        allowed.append("mixed")
    return allowed

def missing_blocking_languages(spoken: list[str]) -> list[str]:
    """Blocking languages the candidate does not speak (ISO codes, sorted)."""
    return sorted(BLOCKING_LANGUAGES - set(spoken))

def offer_conditions(filters: Filters) -> tuple[list[str], dict]:
    """Hard filters on the offers table (alias `o`), shared by every ranking method.

    Early fusion, late fusion and the TF-IDF baseline all call this function,
    so they rank exactly the same set of eligible offers and differ only in
    how they score them. The minimum score is not included: its scale
    depends on the scoring method.
    """
    params: dict = {}
    if filters.catalog_max_id is None:
        where = ["NOT o.is_duplicate", "o.is_active"]
    else:
        where = ["NOT o.is_duplicate", "o.id <= %(catalog_max_id)s"]
        params["catalog_max_id"] = filters.catalog_max_id
    if filters.languages:
        # Offers whose language is unknown are kept: the filter only removes
        # offers known to be written in a language the candidate does not speak.
        where.append("(o.language IS NULL OR o.language = 'unknown' "
                     "OR o.language = ANY(%(offer_languages)s))")
        params["offer_languages"] = offer_languages(filters.languages)
        missing = missing_blocking_languages(filters.languages)
        if missing:
            # coalesce: NULL && x is NULL, and NOT NULL would drop offers with unknown languages.
            where.append("NOT coalesce(o.required_languages && %(missing_languages)s::text[], false)")
            params["missing_languages"] = missing
        
    if filters.cities:
        where.append("lower(o.city) = ANY(%(cities)s)")
        params["cities"] = [c.lower() for c in filters.cities]
    if filters.contract_types:
        where.append("o.contract_type = ANY(%(contract_types)s)")
        params["contract_types"] = filters.contract_types
    return where, params


def build_eligible_query(filters: Filters) -> tuple[str, dict]:
    """SQL and parameters returning the ids of the offers that pass the hard filters."""
    where, params = offer_conditions(filters)
    return f"SELECT o.id FROM offers o WHERE {' AND '.join(where)} ORDER BY o.id", params


def build_early_query(filters: Filters) -> tuple[str, dict]:
    """SQL and parameters for early-fusion ranking (candidate_id, model, k bound later)."""
    where, params = offer_conditions(filters)
    where = ["c.candidate_id = %(candidate_id)s", "c.model = %(model)s", "c.field = 'full'",
             *where]
    if filters.min_score is not None:
        where.append("-(e.embedding <#> c.embedding) >= %(min_score)s")
        params["min_score"] = filters.min_score

    sql = f"""
SELECT o.id, o.title, o.company, o.city, o.contract_type, o.language, o.url,
       -(e.embedding <#> c.embedding) AS score
FROM candidate_embeddings c
JOIN offer_embeddings e ON e.model = c.model AND e.field = c.field
JOIN offers o ON o.id = e.offer_id
WHERE {' AND '.join(where)}
ORDER BY e.embedding <#> c.embedding, o.id
LIMIT %(k)s
"""
    return sql, params


def recommend_early(conn, candidate_id: int, model: str, k: int = 10,
                    filters: Filters | None = None) -> list[Recommendation]:
    """Top-k offers for a candidate with early fusion."""
    filters = filters or Filters()
    sql, params = build_early_query(filters)
    params.update(candidate_id=candidate_id, model=model, k=k)
    return [Recommendation(*row[:7], score=float(row[7])) for row in conn.execute(sql, params)]


def readable_languages(spoken: list[str], cv_language: str | None) -> list[str]:
    """Languages a candidate can read: the spoken languages listed in the CV,
    plus the language the CV itself is written in.

    Many CVs omit French or English from their languages section (or the parser
    misses it), yet a CV written in French proves its author reads French.
    """
    codes = list(dict.fromkeys(spoken))
    written = sorted(MIXED_LANGUAGES) if cv_language == "mixed" else [cv_language]
    for code in written:
        if code and code != "unknown" and code not in codes:
            codes.append(code)
    return codes


def candidate_languages(conn, candidate_id: int) -> list[str]:
    """Languages a candidate can read (empty list if nothing is known)."""
    row = conn.execute("SELECT language_codes, language FROM candidates WHERE id = %s",
                       (candidate_id,)).fetchone()
    if row is None:
        return []
    return readable_languages(list(row[0] or []), row[1])


SELECT_OFFER_CARDS = """
SELECT id, title, company, city, contract_type, language, url
FROM offers WHERE id = ANY(%s)
"""


def eligible_offer_ids(conn, filters: Filters) -> set[int]:
    """Ids of the offers that pass the hard filters."""
    sql, params = build_eligible_query(filters)
    return {row[0] for row in conn.execute(sql, params)}


def to_recommendations(conn, scored: list[tuple[int, float]]) -> list[Recommendation]:
    """Turn ranked (offer_id, score) pairs into Recommendations, keeping their order.

    Used by the methods that score offers in Python rather than in SQL.
    """
    if not scored:
        return []
    cards = {row[0]: row for row in conn.execute(SELECT_OFFER_CARDS, ([oid for oid, _ in scored],))}
    return [Recommendation(*cards[oid], score=score) for oid, score in scored if oid in cards]


def candidate_profile(conn, candidate_id: int) -> dict | None:
    """The parsed profile of a candidate, or None if the candidate does not exist."""
    row = conn.execute("SELECT profile FROM candidates WHERE id = %s", (candidate_id,)).fetchone()
    return row[0] if row else None
