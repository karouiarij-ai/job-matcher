"""Candidate endpoints: CV upload, list, profile, profile edit, and explained recommendations."""
import logging
import time
from typing import Literal

from fastapi import (APIRouter, BackgroundTasks, Depends, HTTPException, Query,
                     Response, UploadFile)
from psycopg.rows import dict_row

from app.db import get_conn, pool
from app.explain import recommendation_out
from app.models import get_models
from app.schemas import (AppliedFilters, CandidateDetail, CandidateSummary,
                         ProfileUpdate, RecommendationOut, RecommendationsOut)
from app.uploads import (INSERT_UPLOAD, MAX_BYTES, RETRY_UPLOAD, embedding_lock,
                         file_type, process_upload, store_file, upload_key)
from ml.candidate_store import embed_candidates, embed_new_skills, save_candidate
from ml.embeddings import MODELS, resolve_model
from ml.fields import candidate_field_texts
from ml.late_fusion import (DEFAULT_WEIGHTS, RULE_PENALTIES, match_offer_rules, match_offer_skills,
                            recommend_late)
from ml.profile_edit import apply_edit, periods_of
from ml.recommend import Filters, readable_languages, recommend_early

log = logging.getLogger("uvicorn.error")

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

@router.post("", status_code=202, response_model=CandidateSummary,
             responses={200: {"description": "This file was already uploaded"},
                        413: {"description": "File too large"},
                        415: {"description": "Not a PDF or DOCX file"}})
def upload_cv(file: UploadFile, background: BackgroundTasks, response: Response,
              conn=Depends(get_conn), models=Depends(get_models)):
    """Upload a CV. It is parsed and embedded in the background: poll
    GET /candidates/{id} until its status is 'ready' or 'failed'."""
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, f"File larger than {MAX_BYTES // 2**20} MB")
    ext = file_type(file.filename, content)
    if ext is None:
        raise HTTPException(415, "Only PDF and DOCX files are accepted")

    cv_key = upload_key(content)
    path = store_file(cv_key, ext, content)
    row = conn.execute(INSERT_UPLOAD, (cv_key,)).fetchone()
    if row is not None:
        candidate_id = row[0]
    else:                                   # same file uploaded before
        candidate_id, status = conn.execute(
            "SELECT id, status FROM candidates WHERE cv_key = %s", (cv_key,)).fetchone()
        if status != "failed":
            response.status_code = 200
            return _get_candidate(conn, candidate_id)
        conn.execute(RETRY_UPLOAD, (candidate_id,))   # a failed upload is retried
    conn.commit()        # the background task reads this row with another connection
    background.add_task(process_upload, pool, candidate_id, cv_key, path, models)
    response.headers["Location"] = f"/candidates/{candidate_id}"
    return _get_candidate(conn, candidate_id)

@router.get("/{candidate_id}", response_model=CandidateDetail)
def get_candidate(candidate_id: int, conn=Depends(get_conn)):
    row = _get_candidate(conn, candidate_id)
    profile = row.pop("profile")
    return CandidateDetail(
        **row,
        experiences=profile.get("experiences", []),
        experience_periods=periods_of(profile),
        education=profile.get("education", []),
        languages=profile.get("languages", []),
        readable_languages=readable_languages(row["language_codes"], row["language"]),
        summary=profile.get("summary"),
        experience_text=profile.get("experience_text"),
    )

@router.put("/{candidate_id}/profile", response_model=CandidateDetail,
            responses={403: {"description": "Test-set profiles cannot be edited"},
                       404: {"description": "Unknown candidate"},
                       409: {"description": "The candidate is not ready"}})
def update_profile(candidate_id: int, edit: ProfileUpdate,
                   conn=Depends(get_conn), models=Depends(get_models)):
    """Save the candidate's corrections; re-embed only the fields whose text changed."""
    row = _get_candidate(conn, candidate_id)
    if row["source"] == "test_set":
        raise HTTPException(403, "Test-set profiles are fixed: they are the evaluation data")
    if row["status"] != "ready":
        raise HTTPException(409, f"Candidate {candidate_id} is {row['status']}")
    profile = apply_edit(row["profile"], edit.model_dump())
    texts = candidate_field_texts(profile)
    if "full" not in texts:
        raise HTTPException(422, "The profile needs a title, skills or an experience section")

    t0 = time.perf_counter()
    # One atomic block: the profile and its vectors change together or not at all.
    with embedding_lock, conn.transaction():
        save_candidate(conn, row["cv_key"], profile, source=row["source"])
        counts = {name: embed_candidates(conn, model, name, {candidate_id: texts})
                  for name, model in models.items()}
        for name, model in models.items():
            embed_new_skills(conn, model, name, profile.get("skills") or [])
    log.info("candidate %s profile edited in %.2fs, (embedded, removed) per model: %s",
             candidate_id, time.perf_counter() - t0, counts)
    conn.commit()
    return get_candidate(candidate_id, conn)

@router.get("/{candidate_id}/recommendations", response_model=RecommendationsOut)
def get_recommendations(
    candidate_id: int,
    model: str = Query("main", description="Model alias: " + ", ".join(MODELS)),
    fusion: Literal["early", "late"] = Query(
        "early", description="early: one vector per document; late: weighted per-field similarities"),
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
    """Top-k offers for a candidate, best first.

    The default is the early-fusion ranking; fusion=late gives each offer its
    per-field breakdown. With explain (the default), every offer also carries
    its matched and missing skills and the experience and education
    requirements: with early fusion, or late fusion without rules, they only
    explain the offer and do not change its score (penalty 0).
    """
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
    penalties = RULE_PENALTIES if fusion == "late" and rules else None
    if fusion == "late":
        recs = recommend_late(conn, candidate_id, model_name, k, filters,
                              skills=skills, penalties=penalties)
    else:
        recs = recommend_early(conn, candidate_id, model_name, k, filters)

    if explain:
        attach_explanations(conn, candidate_id, model_name, recs)
    return RecommendationsOut(
        candidate_id=candidate_id, model=model_name, fusion=fusion,
        skills_mode=skills if fusion == "late" else None,
        weights=dict(DEFAULT_WEIGHTS) if fusion == "late" else None,
        penalties=dict(penalties) if penalties else None, k=k,
        filters=AppliedFilters(languages=filters.languages, cities=city,
                               contract_types=contract, min_score=min_score),
        items=[recommendation_out(r, penalties) for r in recs],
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
