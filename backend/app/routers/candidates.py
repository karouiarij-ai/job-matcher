"""Candidate endpoints: CV upload, profile, profile edit, recommendations and reactions.

These are the routes of the candidate interface. Every one needs a signed-in
account and only reaches that account's own CVs: any other CV, including the
test set (real people's CVs, used only for the evaluation), answers 404 as if
it did not exist, so ids cannot be probed. They never take ranking
parameters: recommendations use the configuration in settings. The admin lab
has its own routes (admin.py).
"""
import logging
import time

from fastapi import (APIRouter, BackgroundTasks, Depends, HTTPException, Query,
                     Response, UploadFile)
from psycopg.rows import dict_row

from app.db import get_conn, pool
from app.models import get_models
from app.ranking import candidate_config, rank
from app import feedback
from app.accounts import User
from app.routers.auth import require_user
from app.schemas import (CandidateDetail, CandidateSummary, FeedbackIn, FeedbackOut,
                         LikedOfferOut, ProfileUpdate, RecommendationsOut, SavedOfferOut)
from app.uploads import (INSERT_UPLOAD, MAX_BYTES, RETRY_UPLOAD, embedding_lock,
                         file_type, process_upload, store_file, upload_key)
from ml.candidate_store import embed_candidates, embed_new_skills, save_candidate
from ml.fields import candidate_field_texts
from ml.profile_edit import apply_edit, dated_periods, positions_of
from ml.recommend import readable_languages

log = logging.getLogger("uvicorn.error")

router = APIRouter(prefix="/candidates", tags=["candidates"],
                   responses={401: {"description": "Not signed in"}})

SUMMARY_COLUMNS = "id, cv_key, source, status, stage, error, title, language, location, years_of_experience"
NOT_FOUND = {404: {"description": "Unknown candidate"}}


def load_candidate(conn, candidate_id: int, *, owner: User | None = None,
                   include_test_set: bool = False) -> dict:
    """The candidate's row, or 404.

    owner: the signed-in user of a candidate route; the CV must be theirs.
    None only on admin routes, which see every CV (the test set with
    include_test_set).
    """
    row = conn.cursor(row_factory=dict_row).execute(
        f"SELECT {SUMMARY_COLUMNS}, skills, language_codes, profile, owner_id "
        "FROM candidates WHERE id = %s", (candidate_id,)).fetchone()
    if (row is None
            or (row["source"] == "test_set" and not include_test_set)
            or (owner is not None and row.get("owner_id") != owner.id)):
        raise HTTPException(404, f"Unknown candidate {candidate_id}")
    return row


def candidate_detail(row: dict) -> CandidateDetail:
    row = dict(row)
    row.pop("owner_id", None)
    profile = row.pop("profile")
    positions = positions_of(profile)
    return CandidateDetail(
        **row,
        experiences=positions,
        experience_periods=dated_periods(positions),
        education=profile.get("education", []),
        languages=profile.get("languages", []),
        readable_languages=readable_languages(row["language_codes"], row["language"]),
        summary=profile.get("summary"),
        experience_text=profile.get("experience_text"),
    )


@router.get("", response_model=list[CandidateSummary])
def my_candidates(user: User = Depends(require_user), conn=Depends(get_conn)):
    """The signed-in account's CVs, newest first. The interface works on the
    newest one; uploading a CV makes it the newest."""
    return conn.cursor(row_factory=dict_row).execute(
        f"SELECT {SUMMARY_COLUMNS} FROM candidates WHERE owner_id = %s ORDER BY id DESC",
        (user.id,)).fetchall()


@router.post("", status_code=202, response_model=CandidateSummary,
             responses={200: {"description": "This file was already uploaded"},
                        413: {"description": "File too large"},
                        415: {"description": "Not a PDF or DOCX file"}})
def upload_cv(file: UploadFile, background: BackgroundTasks, response: Response,
              user: User = Depends(require_user),
              conn=Depends(get_conn), models=Depends(get_models)):
    """Upload a CV. It is parsed and embedded in the background: poll
    GET /candidates/{id} until its status is 'ready' or 'failed'."""
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, f"File larger than {MAX_BYTES // 2**20} MB")
    ext = file_type(file.filename, content)
    if ext is None:
        raise HTTPException(415, "Only PDF and DOCX files are accepted")

    cv_key = upload_key(content, user.id)
    path = store_file(cv_key, ext, content)
    row = conn.execute(INSERT_UPLOAD, (cv_key, user.id)).fetchone()
    if row is not None:
        candidate_id = row[0]
    else:                                   # same file uploaded before
        candidate_id, status = conn.execute(
            "SELECT id, status FROM candidates WHERE cv_key = %s", (cv_key,)).fetchone()
        if status != "failed":
            response.status_code = 200
            return load_candidate(conn, candidate_id, owner=user)
        conn.execute(RETRY_UPLOAD, (candidate_id,))   # a failed upload is retried
    conn.commit()        # the background task reads this row with another connection
    background.add_task(process_upload, pool, candidate_id, cv_key, path, models)
    response.headers["Location"] = f"/candidates/{candidate_id}"
    return load_candidate(conn, candidate_id, owner=user)


@router.get("/{candidate_id}", response_model=CandidateDetail, responses=NOT_FOUND)
def get_candidate(candidate_id: int, user: User = Depends(require_user), conn=Depends(get_conn)):
    return candidate_detail(load_candidate(conn, candidate_id, owner=user))


@router.put("/{candidate_id}/profile", response_model=CandidateDetail,
            responses={**NOT_FOUND, 409: {"description": "The candidate is not ready"}})
def update_profile(candidate_id: int, edit: ProfileUpdate, user: User = Depends(require_user),
                   conn=Depends(get_conn), models=Depends(get_models)):
    """Save the candidate's corrections; re-embed only the fields whose text changed.

    Test-set profiles cannot be reached here (404): they are the evaluation data.
    """
    row = load_candidate(conn, candidate_id, owner=user)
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
    return get_candidate(candidate_id, user, conn)


@router.get("/{candidate_id}/recommendations", response_model=RecommendationsOut,
            responses={**NOT_FOUND, 409: {"description": "The candidate is not ready"}})
def get_recommendations(
    candidate_id: int,
    k: int = Query(10, ge=1, le=100),
    city: list[str] = Query(default=[]),
    contract: list[str] = Query(default=[]),
    min_score: float | None = Query(None, ge=-1, le=1),
    include_reacted: bool = Query(False, description="Keep offers already liked, "
                                                     "dismissed or saved"),
    user: User = Depends(require_user),
    conn=Depends(get_conn),
):
    """Top-k explained offers, best first, ranked with the candidate interface's
    configuration. Offers the candidate already swiped are left out by default,
    so the deck shows new cards."""
    row = load_candidate(conn, candidate_id, owner=user)
    exclude = [] if include_reacted else feedback.swiped_offers(conn, candidate_id)
    return rank(conn, row, candidate_config(), k, cities=city, contracts=contract,
                min_score=min_score, exclude=exclude)


@router.post("/{candidate_id}/feedback", status_code=201, response_model=FeedbackOut,
             responses={404: {"description": "Unknown candidate or offer"}})
def post_feedback(candidate_id: int, event: FeedbackIn, user: User = Depends(require_user),
                  conn=Depends(get_conn)):
    """Log one reaction (like, dismiss, save, unsave, open) to an offer.

    The ranking configuration is recorded by the server, not sent by the
    interface: candidates always see the configuration in settings.
    """
    load_candidate(conn, candidate_id, owner=user)
    if conn.execute("SELECT 1 FROM offers WHERE id = %s", (event.offer_id,)).fetchone() is None:
        raise HTTPException(404, f"Unknown offer {event.offer_id}")
    row = feedback.record(conn, candidate_id, event.offer_id, event.action,
                          candidate_config().as_dict(), event.position, event.score)
    conn.commit()
    return row


@router.post("/{candidate_id}/feedback/{event_id}/undo", status_code=201,
             response_model=FeedbackOut,
             responses={404: {"description": "Unknown candidate or reaction"},
                        409: {"description": "This reaction cannot be undone"}})
def undo_feedback(candidate_id: int, event_id: int, user: User = Depends(require_user),
                  conn=Depends(get_conn)):
    """Undo a like, dismiss or save: the most recent one still in effect.

    The reaction stays in the log and an undo event points at it, so the
    offer comes back to the deck (and leaves the saved list for a save)
    while the log keeps both events. Calling it again undoes the reaction
    before, one at a time.
    """
    load_candidate(conn, candidate_id, owner=user)
    row = feedback.undo_reaction(conn, candidate_id, event_id)
    conn.commit()
    return row


@router.get("/{candidate_id}/saved", response_model=list[SavedOfferOut], responses=NOT_FOUND)
def get_saved(candidate_id: int, user: User = Depends(require_user), conn=Depends(get_conn)):
    """Offers saved and not unsaved since, most recently saved first."""
    load_candidate(conn, candidate_id, owner=user)
    return feedback.saved_offers(conn, candidate_id)


@router.get("/{candidate_id}/liked", response_model=list[LikedOfferOut], responses=NOT_FOUND)
def get_liked(candidate_id: int, user: User = Depends(require_user), conn=Depends(get_conn)):
    """Offers liked and not undone, most recently liked first: a liked card
    leaves the deck, and this is where the candidate finds it again."""
    load_candidate(conn, candidate_id, owner=user)
    return feedback.liked_offers(conn, candidate_id)
