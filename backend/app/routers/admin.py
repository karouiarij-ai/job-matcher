"""Admin lab: every candidate, live ranking settings, and the logged reactions.

Every route requires the X-Admin-Token header (app/security.py). The lab
sees the test-set CVs and can rank with any embedding model, fusion method
and skill scoring, to compare configurations live, for instance during the
defense. Candidates never reach these settings.
"""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from psycopg.rows import dict_row

from app.db import get_conn
from app.ranking import RankConfig, candidate_config, rank
from app.routers.candidates import SUMMARY_COLUMNS, candidate_detail, load_candidate
from app.schemas import (AdminConfigOut, CandidateDetail, CandidateSummary, RankConfigOut,
                         RecommendationsOut)
from app.security import require_admin
from ml.embeddings import MODELS

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)],
                   responses={401: {"description": "Missing or wrong X-Admin-Token header"},
                              503: {"description": "Admin routes disabled (no ADMIN_TOKEN)"}})


@router.get("/config", response_model=AdminConfigOut)
def get_config(conn=Depends(get_conn)):
    """The candidate interface's configuration and the models the lab can use."""
    stored = {r[0] for r in conn.execute(
        "SELECT DISTINCT model FROM candidate_embeddings").fetchall()}
    return AdminConfigOut(
        candidate_config=RankConfigOut(**candidate_config().as_dict()),
        models=dict(MODELS),
        embedded_models=[alias for alias, name in MODELS.items() if name in stored],
    )


@router.get("/candidates", response_model=list[CandidateSummary])
def list_candidates(source: Literal["test_set", "upload"] | None = None, conn=Depends(get_conn)):
    """Every candidate, test set included; filter with ?source=."""
    sql = f"SELECT {SUMMARY_COLUMNS} FROM candidates"
    params: tuple = ()
    if source:
        sql, params = sql + " WHERE source = %s", (source,)
    return conn.cursor(row_factory=dict_row).execute(sql + " ORDER BY id", params).fetchall()


@router.get("/candidates/{candidate_id}", response_model=CandidateDetail)
def get_candidate(candidate_id: int, conn=Depends(get_conn)):
    return candidate_detail(load_candidate(conn, candidate_id, include_test_set=True))


@router.get("/candidates/{candidate_id}/recommendations", response_model=RecommendationsOut)
def get_recommendations(
    candidate_id: int,
    model: str = Query("main", description="Model alias: " + ", ".join(MODELS)),
    fusion: Literal["early", "late"] = Query(
        "late", description="early: one vector per document; late: weighted per-field similarities"),
    skills: Literal["cosine", "coverage"] = Query(
        "coverage", description="Late fusion: score the skills field by cosine or by skill coverage"),
    rules: bool = Query(True, description="Late fusion: lower scores by the experience and "
                                          "education requirement penalties"),
    explain: bool = Query(True, description="Attach matched and missing skills and the "
                                            "requirements to every offer, whatever the fusion"),
    k: int = Query(10, ge=1, le=100),
    city: list[str] = Query(default=[]),
    contract: list[str] = Query(default=[]),
    min_score: float | None = Query(None, ge=-1, le=1),
    language_filter: bool = True,
    conn=Depends(get_conn),
):
    """Top-k offers with any configuration, best first. Reactions are not
    excluded: the lab shows the full ranking, to compare configurations."""
    row = load_candidate(conn, candidate_id, include_test_set=True)
    cfg = RankConfig(model=model, fusion=fusion, skills=skills, rules=rules)
    return rank(conn, row, cfg, k, cities=city, contracts=contract, min_score=min_score,
                explain=explain, language_filter=language_filter)
