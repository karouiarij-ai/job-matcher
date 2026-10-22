"""Load cleaned offers from a JSONL file into PostgreSQL (idempotent upsert).

Reads data/offers/offers_clean.jsonl, produced by backend/processing/clean_offers.py.
Offers flagged as duplicates are loaded too (is_duplicate = TRUE) so they stay
countable; the recommender filters them out at query time.
"""
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from app.config import ROOT, settings

# Columns deliberately absent from the DO UPDATE list, because another step
# owns them and reloading offers must not overwrite them:
# - skills: filled by the parsing step;
# - is_active, last_seen_at, expired_at: owned by scripts/expire_offers.py;
# - is_duplicate, duplicate_of: fixed when the offer is first inserted, so
#   feedback, saved offers and the frozen evaluation catalogue keep referring
#   to the same canonical offers.
# A new offer flagged as a duplicate of an offer that has already expired is
# inserted as canonical instead: a repost of a closed offer is a new opening.
UPSERT = """
INSERT INTO offers (offer_key, source, url, title, company, location, city,
                    contract_type, description, skills, published_at, language,
                    is_duplicate, duplicate_of, raw)
SELECT %(offer_key)s, %(source)s, %(url)s, %(title)s, %(company)s, %(location)s,
       %(city)s, %(contract_type)s, %(description)s, %(skills)s, %(published_at)s,
       %(language)s, dup.flag, CASE WHEN dup.flag THEN %(duplicate_of)s END, %(raw)s
FROM (SELECT %(is_duplicate)s AND NOT EXISTS (
          SELECT 1 FROM offers c WHERE c.offer_key = %(duplicate_of)s AND NOT c.is_active
      ) AS flag) dup
ON CONFLICT (offer_key) DO UPDATE SET
    title = EXCLUDED.title, company = EXCLUDED.company, location = EXCLUDED.location,
    city = EXCLUDED.city, contract_type = EXCLUDED.contract_type,
    description = EXCLUDED.description, published_at = EXCLUDED.published_at,
    language = EXCLUDED.language, raw = EXCLUDED.raw
RETURNING (xmax = 0) AS inserted
"""


def to_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def to_row(rec: dict) -> dict:
    url = rec["source_url"].strip()
    return {
        "offer_key": rec.get("offer_key") or hashlib.sha256(url.encode()).hexdigest(),
        "source": rec.get("source") or "keejob",
        "url": url,
        "title": rec.get("title") or "(untitled)",
        "company": rec.get("company"),
        "location": rec.get("location") or rec.get("city"),
        "city": rec.get("city"),
        "contract_type": rec.get("contract_type") or rec.get("employment_type"),
        "description": rec.get("description"),
        "skills": Jsonb([]),  # filled later by the parsing step
        "published_at": to_date(rec.get("published_at")),
        "language": rec.get("language"),
        "is_duplicate": bool(rec.get("is_duplicate")),
        "duplicate_of": rec.get("duplicate_of"),
        "raw": Jsonb(rec),
    }


def load(conn, path: Path) -> dict:
    """Upsert every offer of a cleaned JSONL file; return the counts (no commit)."""
    inserted = updated = skipped = parse_failed = duplicates = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if not rec.get("source_url"):
                skipped += 1
                continue
            if rec.get("parse_ok") is False:
                parse_failed += 1
            duplicates += bool(rec.get("is_duplicate"))
            if conn.execute(UPSERT, to_row(rec)).fetchone()[0]:
                inserted += 1
            else:
                updated += 1
    return {"inserted": inserted, "updated": updated, "skipped": skipped,
            "parse_failed": parse_failed, "duplicates_flagged": duplicates}


def main(path: Path) -> None:
    with psycopg.connect(settings.database_url) as conn:
        counts = load(conn, path)
    print(" ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    default = ROOT / "data" / "offers" / "offers_clean.jsonl"
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else default)