from contextlib import asynccontextmanager

from fastapi import FastAPI
from psycopg_pool import ConnectionPool

from app.config import settings

pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, open=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True, timeout=10)
    yield
    pool.close()


app = FastAPI(title="Job Matcher API", lifespan=lifespan)


@app.get("/health")
def health():
    with pool.connection() as conn:
        pg = conn.execute("SHOW server_version").fetchone()[0]
        vec = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
    return {"status": "ok", "postgres": pg, "pgvector": vec[0] if vec else None}


@app.get("/offers/stats")
def offer_stats():
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT source, count(*) FILTER (WHERE is_active), count(*) "
            "FROM offers GROUP BY source"
        ).fetchall()
    return [{"source": s, "active": a, "total": t} for s, a, t in rows]