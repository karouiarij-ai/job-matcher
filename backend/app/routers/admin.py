"""Admin lab: every candidate, live ranking settings, and the logged reactions.

Every route requires a signed-in account with the admin role. The lab
sees the test-set CVs and can rank with any embedding model, fusion method
and skill scoring, to compare configurations live, for instance during the
defense. Candidates never reach these settings.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row

from app import feedback, refresh_runs
from app.config import settings
from app.db import get_conn
from app.judgments import load_judgments, score_ranking
from app.ranking import RankConfig, candidate_config, rank
from app.routers.candidates import SUMMARY_COLUMNS, candidate_detail, load_candidate
from app.schemas import (AdminConfigOut, CandidateDetail, CandidateSummary, GroundTruthOut,
                         LabEvaluationOut,
                         LabRecommendationsOut, RankConfigOut, ReactionsOut, RefreshRunsOut)
from app.routers.auth import require_admin_user
from ml.embeddings import MODELS

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin_user)],
                   responses={401: {"description": "Not signed in"},
                              403: {"description": "Not an admin account"}})


@router.get("/config", response_model=AdminConfigOut)
def get_config(conn=Depends(get_conn)):
    """The candidate interface's configuration and the models the lab can use."""
    stored = {r[0] for r in conn.execute(
        "SELECT DISTINCT model FROM candidate_embeddings").fetchall()}
    judgments = load_judgments(settings.qrels_file)
    return AdminConfigOut(
        candidate_config=RankConfigOut(**candidate_config().as_dict()),
        models=dict(MODELS),
        embedded_models=[alias for alias, name in MODELS.items() if name in stored],
        ground_truth=GroundTruthOut(frozen_at=judgments.frozen_at, cvs=sorted(judgments.qrels),
                                    catalog_max_id=judgments.catalog_max_id) if judgments else None,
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


@router.get("/candidates/{candidate_id}/recommendations", response_model=LabRecommendationsOut)
def get_recommendations(
    candidate_id: int,
    model: str = Query("main", description="Model alias: " + ", ".join(MODELS)),
    fusion: Literal["early", "late", "hybrid"] = Query(
        "late", description="early: one vector per document; late: weighted per-field similarities; "
                            "hybrid: late fusion + TF-IDF on normalized scores (cosine skills, rules)"),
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
    catalog: Literal["live", "frozen"] = Query(
        "live", description="live: the active offers; frozen: the catalogue the annotators "
                            "judged (needs qrels.json), so the metrics match the evaluation's"),
    conn=Depends(get_conn),
):
    """Top-k offers with any configuration, best first. Reactions are not
    excluded: the lab shows the full ranking, to compare configurations.

    For a test-set CV, when qrels.json exists, each judged offer carries its
    label and the ranking is scored with the evaluation's metrics."""
    row = load_candidate(conn, candidate_id, include_test_set=True)
    judgments = load_judgments(settings.qrels_file)
    judged = judgments.for_cv(row["cv_key"]) if judgments else None
    cap = None
    if catalog == "frozen":
        if judgments is None or judgments.catalog_max_id is None:
            raise HTTPException(409, "No frozen catalogue: qrels.json is missing or has no catalog")
        cap = judgments.catalog_max_id
    cfg = RankConfig(model=model, fusion=fusion, skills=skills, rules=rules)
    out = rank(conn, row, cfg, k, cities=city, contracts=contract, min_score=min_score,
               explain=explain, language_filter=language_filter, catalog_max_id=cap)
    lab = LabRecommendationsOut(**out.model_dump())
    if judged is not None:
        lab.labels, lab.evaluation = lab_evaluation(
            [item.offer_id for item in out.items], judged, judgments, row["cv_key"], catalog,
            comparable=(catalog == "frozen" and language_filter and not city and not contract
                        and min_score is None))
    return lab


def lab_evaluation(ranking: list[int], judged: dict[str, int], judgments, cv_key: str,
                   catalog: str, comparable: bool) -> tuple[dict[int, int], LabEvaluationOut]:
    """Labels of the judged offers shown, and the ranking's scores against its CV's ground truth."""
    labels = {oid: judged[str(oid)] for oid in ranking if str(oid) in judged}
    return labels, LabEvaluationOut(
        cv_key=cv_key, frozen_at=judgments.frozen_at, catalog=catalog, comparable=comparable,
        relevant_from=judgments.relevant_from, judged_offers=len(judged),
        relevant_offers=sum(l >= judgments.relevant_from for l in judged.values()),
        metrics=score_ranking(ranking, judged, judgments.relevant_from),
    )


@router.get("/reactions", response_model=ReactionsOut)
def get_reactions(conn=Depends(get_conn)):
    """The online signals: like, dismiss and save rates of the candidates' reactions,
    per ranking configuration (the one each card was shown with) and overall."""
    return feedback.reaction_stats(conn)


@router.get("/refresh-runs", response_model=RefreshRunsOut)
def get_refresh_runs(limit: int = Query(30, ge=1, le=200), conn=Depends(get_conn)):
    """The latest catalogue refreshes, the daily schedule, and the page success rate."""
    runs = refresh_runs.refresh_history(conn, limit)
    return {
        "schedule": {"hour": settings.refresh_hour, "minute": settings.refresh_minute,
                     "timezone": settings.refresh_timezone, "models": settings.refresh_models},
        "totals": refresh_runs.totals(runs),
        "runs": runs,
    }
