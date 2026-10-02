from fastapi import FastAPI
from sqlalchemy import text

from app.db import engine

app = FastAPI(title="Job Matcher API", version="0.1.0")


@app.get("/health")
def health() -> dict:
    """Checks that the API reaches PostgreSQL and that pgvector is installed."""
    with engine.connect() as conn:
        pgvector = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        offers = conn.execute(text("SELECT count(*) FROM job_offers")).scalar()
    return {"status": "ok", "pgvector": pgvector, "job_offers": offers}
