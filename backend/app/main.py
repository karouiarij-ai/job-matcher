from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app.db import get_conn, pool
from app.routers import candidates


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True, timeout=10)
    yield
    pool.close()


app = FastAPI(title="Job Matcher API", lifespan=lifespan)
app.include_router(candidates.router)


@app.get("/health")
def health(conn=Depends(get_conn)):
    pg = conn.execute("SHOW server_version").fetchone()[0]
    vec = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    return {"status": "ok", "postgres": pg, "pgvector": vec[0] if vec else None}


@app.get("/offers/stats")
def offer_stats(conn=Depends(get_conn)):
    rows = conn.execute("SELECT source, count(*) FILTER (WHERE is_active), count(*) "
                        "FROM offers GROUP BY source").fetchall()
    return [{"source": s, "active": a, "total": t} for s, a, t in rows]