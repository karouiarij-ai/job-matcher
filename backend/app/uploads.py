"""Processing of CVs uploaded through the API (background parsing and embedding)."""
import logging

log = logging.getLogger("uvicorn.error")

INTERRUPTED = "interrupted: the server stopped while the CV was being processed"


def recover_interrupted(conn) -> int:
    """Mark as failed the candidates left 'processing' by a server stop.

    Background tasks live in the server process: if it stops, the task is lost
    and the row would stay 'processing' forever. Called once at startup.
    """
    n = conn.execute(
        "UPDATE candidates SET status = 'failed', error = %s, updated_at = now() "
        "WHERE status = 'processing'", (INTERRUPTED,)).rowcount
    if n:
        log.warning("%d interrupted upload(s) marked as failed", n)
    return n