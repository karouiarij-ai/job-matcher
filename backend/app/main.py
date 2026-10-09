from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request

from app.db import get_conn, pool
from app.models import load_models
from app.routers import candidates
from app.uploads import recover_interrupted

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True, timeout=10)
    with pool.connection() as conn:                   # new
        recover_interrupted(conn)                     # new (committed on exit)
    app.state.models = load_models()
    yield
    pool.close()

app = FastAPI(title="Job Matcher API", lifespan=lifespan)
app.include_router(candidates.router)


@app.get("/health")
def health(request: Request, conn=Depends(get_conn)):
    pg = conn.execute("SHOW server_version").fetchone()[0]
    vec = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
    return {"status": "ok", "postgres": pg, "pgvector": vec[0] if vec else None,
            "models": sorted(request.app.state.models)}

@app.get("/offers/stats")
def offer_stats(conn=Depends(get_conn)):
    rows = conn.execute("SELECT source, count(*) FILTER (WHERE is_active), count(*) "
                        "FROM offers GROUP BY source").fetchall()
    return [{"source": s, "active": a, "total": t} for s, a, t in rows]