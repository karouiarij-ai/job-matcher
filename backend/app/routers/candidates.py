"""Candidate endpoints: list, profile, and recommendations (early fusion)."""
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row

from app.db import get_conn
from app.schemas import (AppliedFilters, CandidateDetail, CandidateSummary,
                         RecommendationOut, RecommendationsOut)
from ml.embeddings import MODELS, resolve_model
from ml.recommend import Filters, readable_languages, recommend_early

router = APIRouter(prefix="/candidates", tags=["candidates"])

SUMMARY_COLUMNS = "id, cv_key, source, status, error, title, language, location, years_of_experience"

def _get_candidate(conn, candidate_id: int) -> dict:
    row = conn.cursor(row_factory=dict_row).execute(
        f"SELECT {SUMMARY_COLUMNS}, skills, language_codes, profile "
        "FROM candidates WHERE id = %s", (candidate_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Unknown candidate {candidate_id}")
    return row


@router.get("", response_model=list[CandidateSummary])
def list_candidates(conn=Depends(get_conn)):
    return conn.cursor(row_factory=dict_row).execute(
        f"SELECT {SUMMARY_COLUMNS} FROM candidates ORDER BY id").fetchall()


@router.get("/{candidate_id}", response_model=CandidateDetail)
def get_candidate(candidate_id: int, conn=Depends(get_conn)):
    row = _get_candidate(conn, candidate_id)
    profile = row.pop("profile")
    return CandidateDetail(
        **row,
        experiences=profile.get("experiences", []),
        education=profile.get("education", []),
        languages=profile.get("languages", []),
        readable_languages=readable_languages(row["language_codes"], row["language"]),
        summary=profile.get("summary"),
        experience_text=profile.get("experience_text"),
    )


@router.get("/{candidate_id}/recommendations", response_model=RecommendationsOut)
def get_recommendations(
    candidate_id: int,
    model: str = Query("main", description="Model alias: " + ", ".join(MODELS)),
    k: int = Query(10, ge=1, le=100),
    city: list[str] = Query(default=[]),
    contract: list[str] = Query(default=[]),
    min_score: float | None = Query(None, ge=-1, le=1),
    language_filter: bool = True,
    conn=Depends(get_conn),
):
    if model not in MODELS:
        raise HTTPException(422, f"Unknown model {model!r}; expected one of {sorted(MODELS)}")
    row = _get_candidate(conn, candidate_id)
    if row["status"] != "ready":
        detail = f"Candidate {candidate_id} is {row['status']}"
        raise HTTPException(409, detail + (f": {row['error']}" if row["error"] else ""))
    model_name = resolve_model(model)
    embedded = conn.execute(
        "SELECT 1 FROM candidate_embeddings WHERE candidate_id = %s AND model = %s "
        "AND field = 'full'", (candidate_id, model_name)).fetchone()
    if embedded is None:
        raise HTTPException(409, f"Candidate {candidate_id} has no embedding for model {model!r}")

    spoken = readable_languages(row["language_codes"], row["language"])
    filters = Filters(languages=(spoken or None) if language_filter else None,
                      cities=city, contract_types=contract, min_score=min_score)
    recs = recommend_early(conn, candidate_id, model_name, k, filters)
    return RecommendationsOut(
        candidate_id=candidate_id, model=model_name, fusion="early", k=k,
        filters=AppliedFilters(languages=filters.languages, cities=city,
                               contract_types=contract, min_score=min_score),
        items=[RecommendationOut(**asdict(r)) for r in recs],
    )