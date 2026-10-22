"""Mark expired offers inactive (and reactivate offers listed again).

Reads the Keejob job sitemap, plans the changes with processing/expiry.py and
applies them. Runs as a dry run by default: it prints what would change, so
the rules can be checked against the live sitemap before anything is written.

After expiry, a duplicate whose canonical offer expired while the duplicate
is still open is promoted to canonical (promote_reposts), so the opening
stays in the active catalogue. Offers of the frozen evaluation catalogue are
never promoted: the evaluation counts its eligible offers by their duplicate
flag, and changing one would make the experiments impossible to reproduce.

Usage (from the backend folder):
    python -m scripts.expire_offers                 # dry run
    python -m scripts.expire_offers --apply
    python -m scripts.expire_offers --no-sitemap    # closing dates only
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from processing.expiry import ExpiryPlan, OfferState, parse_date, plan_expiry

SELECT_STATES = """
SELECT id, raw->>'source_id', is_active, raw->>'valid_through'
FROM offers WHERE source = %s ORDER BY id
"""

EXPIRE = """
UPDATE offers SET is_active = FALSE, expired_at = now(), expiry_reason = %s
WHERE id = ANY(%s) AND is_active
"""

REACTIVATE = """
UPDATE offers SET is_active = TRUE, expired_at = NULL, expiry_reason = NULL
WHERE id = ANY(%s) AND NOT is_active
"""

TOUCH = "UPDATE offers SET last_seen_at = now() WHERE id = ANY(%s)"

# For every expired canonical offer that still has open duplicates, the most
# recent open duplicate becomes canonical and the other open duplicates are
# re-pointed to it. Offers up to protect_max_id (the frozen catalogue) keep
# their flag; only their duplicate_of pointer may follow the new canonical.
PROMOTE = """
WITH orphans AS (
    SELECT DISTINCT ON (d.duplicate_of) d.id, d.duplicate_of AS old_key
    FROM offers d
    JOIN offers c ON c.offer_key = d.duplicate_of
    WHERE d.is_duplicate AND d.is_active AND NOT c.is_active
      AND (%(protect_max_id)s::bigint IS NULL OR d.id > %(protect_max_id)s::bigint)
    ORDER BY d.duplicate_of, d.published_at DESC NULLS LAST, d.id DESC
), promoted AS (
    UPDATE offers o SET is_duplicate = FALSE, duplicate_of = NULL
    FROM orphans p WHERE o.id = p.id
    RETURNING o.id, o.offer_key, p.old_key
), repointed AS (
    UPDATE offers o SET duplicate_of = p.offer_key
    FROM promoted p
    WHERE o.duplicate_of = p.old_key AND o.is_duplicate AND o.is_active AND o.id <> p.id
    RETURNING o.id
)
SELECT (SELECT count(*) FROM promoted), (SELECT count(*) FROM repointed)
"""


def load_states(conn, source: str = "keejob") -> list[OfferState]:
    return [OfferState(id=i, source_id=sid, is_active=active, valid_through=parse_date(vt))
            for i, sid, active, vt in conn.execute(SELECT_STATES, (source,))]


def apply_plan(conn, plan: ExpiryPlan) -> None:
    by_reason: dict[str, list[int]] = {}
    for oid, reason in plan.expire.items():
        by_reason.setdefault(reason, []).append(oid)
    for reason, ids in by_reason.items():
        conn.execute(EXPIRE, (reason, ids))
    if plan.reactivate:
        conn.execute(REACTIVATE, (plan.reactivate,))
    if plan.seen:
        conn.execute(TOUCH, (plan.seen,))


def promote_reposts(conn, protect_max_id: int | None) -> dict:
    promoted, repointed = conn.execute(PROMOTE, {"protect_max_id": protect_max_id}).fetchone()
    return {"promoted": promoted, "repointed": repointed}


def frozen_max_id(qrels_file: Path) -> int | None:
    """Highest offer id of the frozen evaluation catalogue, or None without one."""
    try:
        doc = json.loads(Path(qrels_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (doc.get("catalog") or {}).get("max_offer_id")


def expire(conn, sitemap_ids: set[str] | None, *, today: date | None = None,
           protect_max_id: int | None = None, apply: bool = True,
           source: str = "keejob") -> tuple[ExpiryPlan, dict]:
    """Plan and (optionally) apply expiry for one source; return the plan and its counts."""
    plan = plan_expiry(load_states(conn, source), sitemap_ids, today or date.today())
    counts = plan.counts()
    if apply:
        apply_plan(conn, plan)
        counts.update(promote_reposts(conn, protect_max_id))
    return plan, counts


def read_keejob_sitemap() -> set[str]:
    from scraper.keejob import PoliteClient, read_sitemap
    return {e["id"] for e in read_sitemap(PoliteClient())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    parser.add_argument("--no-sitemap", action="store_true", help="use closing dates only")
    args = parser.parse_args()

    import psycopg

    from app.config import settings

    sitemap = None if args.no_sitemap else read_keejob_sitemap()
    protect = frozen_max_id(settings.qrels_file)
    with psycopg.connect(settings.database_url) as conn:
        states = load_states(conn)
        plan, counts = expire(conn, sitemap, protect_max_id=protect, apply=args.apply)

        # Agreement of the two signals on the offers active today: if closing
        # dates and sitemap disagree a lot, one of them is not a good signal.
        today = date.today()
        cross = Counter()
        for o in states:
            if o.is_active:
                closed = o.valid_through is not None and o.valid_through < today
                listed = sitemap is not None and o.source_id in sitemap
                cross[("closed" if closed else "open", "listed" if listed else "unlisted")] += 1
        no_date = sum(o.is_active and o.valid_through is None for o in states)

        print(json.dumps(counts, indent=2))
        print(f"frozen catalogue protected up to offer id {protect}")
        print("active offers by closing date x sitemap:")
        for (closed, listed), n in sorted(cross.items()):
            print(f"  {closed:<6} {listed:<8} {n}")
        print(f"  active offers without a closing date: {no_date}")
        if plan.expire:
            ids = list(plan.expire)[:10]
            rows = conn.execute("SELECT id, title, raw->>'valid_through' FROM offers "
                                "WHERE id = ANY(%s) ORDER BY id", (ids,)).fetchall()
            print("examples:")
            for oid, title, vt in rows:
                print(f"  {oid:>5} {plan.expire[oid]:<21} valid_through={vt} | {(title or '')[:60]}")
        if not args.apply:
            conn.rollback()
            print("dry run: nothing written (add --apply)")


if __name__ == "__main__":
    main()
