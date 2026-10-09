"""Database access for the API: one psycopg connection pool shared by all requests.

psycopg is used directly, without an ORM, because the recommendation queries
are hand-written SQL with pgvector operators (see ml/recommend.py).
"""
from collections.abc import Iterator

import psycopg
from psycopg_pool import ConnectionPool

from app.config import settings

# check: test each connection before lending it, so requests do not fail on a
# stale connection after the database container restarts.
pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, open=False,
                      check=ConnectionPool.check_connection)


def get_conn() -> Iterator[psycopg.Connection]:
    """FastAPI dependency: lend a connection for the duration of one request."""
    with pool.connection() as conn:
        yield conn