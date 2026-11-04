"""Explained recommendations for one candidate, shared by the candidate and admin routes.

The two sides differ only in who chooses the configuration: the candidate
routes always rank with the configuration in settings (the one chosen in
the evaluation), the admin lab with whatever it asks for.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable, Literal

from fastapi import HTTPException

from app.config import settings
from app.explain import recommendation_out
from app.offer_details import fetch_offer_details
from app.schemas import AppliedFilters, RecommendationsOut
from ml.embeddings import MODELS, resolve_model
from ml.hybrid import recommend_hybrid
from ml.late_fusion import (DEFAULT_WEIGHTS, RULE_PENALTIES, match_offer_rules, match_offer_skills,
                            recommend_late)
from ml.recommend import Filters, readable_languages, recommend_early
from ml.tfidf import cached_tfidf_index


@dataclass(frozen=True)
class RankConfig:
    model: str = "main"                                # alias in ml.embeddings.MODELS
    fusion: Literal["early", "late", "hybrid"] = "late"
    skills: Literal["cosine", "coverage"] = "coverage"  # late fusion only
    rules: bool = True                                  # late fusion only

    def __post_init__(self):
        # The hybrid is one fixed configuration: cosine skills and the rules,
        # as evaluated in iteration 2.
        if self.fusion == "hybrid":
            object.__setattr__(self, "skills", "cosine")
            object.__setattr__(self, "rules", True)

    def as_dict(self) -> dict:
        return asdict(self)


def candidate_config() -> RankConfig:
    """The configuration of the candidate interface, read from settings."""
    return RankConfig(model=settings.rec_model, fusion=settings.rec_fusion,
                      skills=settings.rec_skills, rules=settings.rec_rules)


def drop_excluded(recs: list, exclude: Iterable[int], k: int) -> list:
    """Remove the offers the candidate already reacted to, keeping the top k of the rest."""
    excluded = set(exclude)
    return [r for r in recs if r.offer_id not in excluded][:k]


def rank(conn, candidate: dict, cfg: RankConfig, k: int, *, cities: list[str] = (),
         contracts: list[str] = (), min_score: float | None = None, explain: bool = True,
         language_filter: bool = True, exclude: Iterable[int] = (),
         catalog_max_id: int | None = None) -> RecommendationsOut:
    """Top-k explained offers for a candidate row (as read by the routers), best first.

    exclude: offer ids to leave out (the cards already swiped). The ranking
    asks for k more offers per excluded one, so the deck still gets k cards.
    catalog_max_id: rank the frozen catalogue of the evaluation (offers up to
    this id, expired ones included) instead of the active offers; the admin
    lab uses it so its rankings are those the evaluation scored.
    """
    if cfg.model not in MODELS:
        raise HTTPException(422, f"Unknown model {cfg.model!r}; expected one of {sorted(MODELS)}")
    candidate_id = candidate["id"]
    if candidate["status"] != "ready":
        detail = f"Candidate {candidate_id} is {candidate['status']}"
        raise HTTPException(409, detail + (f": {candidate['error']}" if candidate["error"] else ""))
    model_name = resolve_model(cfg.model)
    embedded = conn.execute(
        "SELECT 1 FROM candidate_embeddings WHERE candidate_id = %s AND model = %s "
        "AND field = 'full'", (candidate_id, model_name)).fetchone()
    if embedded is None:
        raise HTTPException(409, f"Candidate {candidate_id} has no embedding for model {cfg.model!r}")

    exclude = set(exclude)
    spoken = readable_languages(candidate["language_codes"], candidate["language"])
    filters = Filters(languages=(spoken or None) if language_filter else None,
                      cities=list(cities), contract_types=list(contracts), min_score=min_score,
                      catalog_max_id=catalog_max_id)
    late = cfg.fusion in ("late", "hybrid")
    penalties = RULE_PENALTIES if late and cfg.rules else None
    n = k + len(exclude)
    if cfg.fusion == "hybrid":
        index = cached_tfidf_index(conn, catalog_max_id)
        recs = recommend_hybrid(conn, index, candidate_id, model_name, settings.rec_hybrid_lambda,
                                n, filters, penalties)
    elif late:
        recs = recommend_late(conn, candidate_id, model_name, n, filters,
                              skills=cfg.skills, penalties=penalties)
    else:
        recs = recommend_early(conn, candidate_id, model_name, n, filters)
    recs = drop_excluded(recs, exclude, k)

    details = {}
    if explain:
        attach_explanations(conn, candidate_id, model_name, recs)
        details = fetch_offer_details(conn, [r.offer_id for r in recs], spoken)
    return RecommendationsOut(
        candidate_id=candidate_id, model=model_name, fusion=cfg.fusion,
        skills_mode=cfg.skills if late else None,
        weights=dict(DEFAULT_WEIGHTS) if late else None,
        keyword_weight=settings.rec_hybrid_lambda if cfg.fusion == "hybrid" else None,
        penalties=dict(penalties) if penalties else None, k=k,
        filters=AppliedFilters(languages=filters.languages, cities=list(cities),
                               contract_types=list(contracts), min_score=min_score),
        items=[recommendation_out(r, penalties, details.get(r.offer_id)) for r in recs],
    )


def attach_explanations(conn, candidate_id: int, model_name: str, recs) -> None:
    """Add the skills and requirements to the offers that the ranking did not explain.

    Late fusion with coverage and rules already attached them; early fusion,
    and late fusion with cosine skills or without rules, did not.
    """
    need_skills = [r.offer_id for r in recs if r.skills is None]
    if need_skills:
        matches = match_offer_skills(conn, candidate_id, model_name, need_skills)
        for r in recs:
            r.skills = r.skills or matches.get(r.offer_id)
    need_rules = [r.offer_id for r in recs if r.rules is None]
    if need_rules:
        found = match_offer_rules(conn, candidate_id, need_rules)
        for r in recs:
            r.rules = r.rules or found.get(r.offer_id)
