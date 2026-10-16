"""Offer endpoints used by the interface: catalogue statistics and filter values."""
from fastapi import APIRouter, Depends

from app.db import get_conn
from app.schemas import FacetsOut, FacetValue

router = APIRouter(prefix="/offers", tags=["offers"])

# Same eligibility as the recommendations (ml.recommend.offer_conditions):
# active, non-duplicate offers. Cities are grouped case-insensitively, like
# the city filter, and shown with their most frequent spelling.
CITY_FACETS = """
SELECT (array_agg(city ORDER BY n DESC))[1] AS value, sum(n)::int AS count
FROM (SELECT city, count(*) AS n FROM offers
      WHERE is_active AND NOT is_duplicate AND nullif(trim(city), '') IS NOT NULL
      GROUP BY city) AS spelled
GROUP BY lower(city)
ORDER BY count DESC, value
"""
CONTRACT_FACETS = """
SELECT contract_type AS value, count(*)::int AS count FROM offers
WHERE is_active AND NOT is_duplicate AND nullif(trim(contract_type), '') IS NOT NULL
GROUP BY contract_type
ORDER BY count DESC, value
"""


@router.get("/stats")
def offer_stats(conn=Depends(get_conn)):
    rows = conn.execute("SELECT source, count(*) FILTER (WHERE is_active), count(*) "
                        "FROM offers GROUP BY source").fetchall()
    return [{"source": s, "active": a, "total": t} for s, a, t in rows]


@router.get("/facets", response_model=FacetsOut)
def offer_facets(conn=Depends(get_conn)):
    """Cities and contract types of the active catalogue, most frequent first."""
    def facets(sql: str) -> list[FacetValue]:
        return [FacetValue(value=v, count=c) for v, c in conn.execute(sql).fetchall()]
    return FacetsOut(cities=facets(CITY_FACETS), contract_types=facets(CONTRACT_FACETS))
