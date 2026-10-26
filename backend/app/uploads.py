"""Processing of CVs uploaded through the API.

The upload endpoint only validates and stores the file, then answers at once;
parsing (about a minute on CPU) and embedding run afterwards in a background
task. One upload is processed at a time: Ollama runs one model on the CPU,
and the sentence-transformer tokenizers must not be called from two threads.
"""
import hashlib
import logging
import threading
import time
from pathlib import Path

import requests

from ml.candidate_store import embed_candidates, embed_new_skills, save_candidate
from ml.fields import candidate_field_texts
from processing.cv_parse import CVParseError, parse_cv_file
from processing.cv_text import CVTextError

log = logging.getLogger("uvicorn.error")

REPO_ROOT = Path(__file__).resolve().parents[2]
# Outside backend/: saving a file there does not restart the server under --reload.
UPLOAD_DIR = REPO_ROOT / "data" / "uploads"
MAX_BYTES = 5 * 1024 * 1024

INTERRUPTED = "interrupted: the server stopped while the CV was being processed"

INSERT_UPLOAD = """
INSERT INTO candidates (cv_key, source, status, stage, profile, owner_id)
VALUES (%s, 'upload', 'processing', 'queued', '{}', %s)
ON CONFLICT (cv_key) DO NOTHING
RETURNING id
"""
RETRY_UPLOAD = """
UPDATE candidates SET status = 'processing', stage = 'queued', error = NULL, updated_at = now()
WHERE id = %s
"""
MARK_READY = """
UPDATE candidates SET status = 'ready', stage = NULL, error = NULL, updated_at = now() WHERE id = %s
"""
# The step a CV being processed has reached, for the interface's progress view:
# queued (waiting behind another CV), reading, understanding (local LLM), embedding.
SET_STAGE = "UPDATE candidates SET stage = %s WHERE id = %s AND status = 'processing'"

MARK_FAILED = """
UPDATE candidates SET status = 'failed', stage = NULL, error = %s, updated_at = now() WHERE id = %s
"""

_processing_lock = threading.Lock()
# Held while the sentence-transformer models run, by the upload task and by profile
# edits: their tokenizers must not run in two threads. Separate from _processing_lock
# so an edit does not wait behind a CV being parsed (about a minute).
# Lock order: _processing_lock, then embedding_lock.
embedding_lock = threading.Lock()

def file_type(filename: str | None, content: bytes) -> str | None:
    """'.pdf' or '.docx' if the name and the content agree, else None.

    The content is checked too (PDF signature, ZIP signature of a DOCX), so a
    renamed file of another type is rejected before it reaches the parser.
    """
    ext = Path(filename or "").suffix.lower()
    if ext == ".pdf" and content.startswith(b"%PDF"):
        return ".pdf"
    if ext == ".docx" and content.startswith(b"PK\x03\x04"):
        return ".docx"
    return None


def upload_key(content: bytes, owner_id: int) -> str:
    """Anonymous key from the file and its owner.

    The same file uploaded twice by one account gets the same key (the CV is
    not parsed again); uploaded by two accounts, it gets two keys, so one
    account can never receive another's candidate by uploading the same file.
    """
    return "up_" + hashlib.sha256(f"{owner_id}:".encode() + content).hexdigest()[:12]


def store_file(cv_key: str, ext: str, content: bytes) -> Path:
    """Save the file under its key; the original name (often the person's name) is dropped."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{cv_key}{ext}"
    path.write_bytes(content)
    return path


def process_upload(pool, candidate_id: int, cv_key: str, path: Path, models: dict) -> None:
    """Background task: parse the CV, store the profile, embed it, mark it ready."""
    try:
        with _processing_lock:
            t0 = time.perf_counter()
            def stage(name: str) -> None:
                _set_stage(pool, candidate_id, name)

            profile = parse_cv_file(path, on_stage=stage).model_dump()
            texts = candidate_field_texts(profile)
            if "full" not in texts:
                raise CVParseError("nothing to embed: no title, skills or experience found")
            stage("embedding")
            # One transaction: the candidate becomes 'ready' only with all its vectors.
            with embedding_lock, pool.connection() as conn:
                save_candidate(conn, cv_key, profile, source="upload")
                for model_name, model in models.items():
                    embed_candidates(conn, model, model_name, {candidate_id: texts})
                    embed_new_skills(conn, model, model_name, profile.get("skills") or [])
                conn.execute(MARK_READY, (candidate_id,))
        log.info("candidate %s ready in %.1fs", candidate_id, time.perf_counter() - t0)
    except (CVParseError, CVTextError) as exc:
        _mark_failed(pool, candidate_id, f"parsing failed: {exc}")
    except requests.RequestException as exc:
        log.warning("Ollama error for candidate %s: %s", candidate_id, exc)
        _mark_failed(pool, candidate_id, "the local LLM (Ollama) did not answer")
    except Exception:
        log.exception("unexpected error for candidate %s", candidate_id)
        _mark_failed(pool, candidate_id, "unexpected error during processing")


def _set_stage(pool, candidate_id: int, stage: str) -> None:
    """Record the step reached, in its own short transaction (visible to the polling interface)."""
    with pool.connection() as conn:
        conn.execute(SET_STAGE, (stage, candidate_id))


def _mark_failed(pool, candidate_id: int, reason: str) -> None:
    log.warning("candidate %s failed: %s", candidate_id, reason)
    with pool.connection() as conn:
        conn.execute(MARK_FAILED, (reason, candidate_id))


def recover_interrupted(conn) -> int:
    """Mark as failed the candidates left 'processing' by a server stop.

    Background tasks live in the server process: if it stops, the task is lost
    and the row would stay 'processing' forever. Called once at startup.
    """
    n = conn.execute(
        "UPDATE candidates SET status = 'failed', stage = NULL, error = %s, updated_at = now() "
        "WHERE status = 'processing'", (INTERRUPTED,)).rowcount
    if n:
        log.warning("%d interrupted upload(s) marked as failed", n)
    return n