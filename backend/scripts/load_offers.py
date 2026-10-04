"""Load scraped offers from a JSONL file into PostgreSQL (idempotent upsert)."""
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from app.config import ROOT, settings

UPSERT = """
INSERT INTO offers (offer_key, source, url, title, company, location, contract_type,
                    description, skills, published_at, raw)
VALUES (%(offer_key)s, %(source)s, %(url)s, %(title)s, %(company)s, %(location)s,
        %(contract_type)s, %(description)s, %(skills)s, %(published_at)s, %(raw)s)
ON CONFLICT (offer_key) DO UPDATE SET
    title = EXCLUDED.title, company = EXCLUDED.company, location = EXCLUDED.location,
    contract_type = EXCLUDED.contract_type, description = EXCLUDED.description,
    published_at = EXCLUDED.published_at, raw = EXCLUDED.raw,
    is_active = TRUE, last_seen_at = now()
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
        "contract_type": rec.get("contract_type") or rec.get("employment_type"),
        "description": rec.get("description"),
        "skills": Jsonb([]),  # filled later by the parsing step
        "published_at": to_date(rec.get("published_at")),
        "raw": Jsonb(rec),
    }


def main(path: Path) -> None:
    inserted = updated = skipped = parse_failed = 0
    with psycopg.connect(settings.database_url) as conn, path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if not rec.get("source_url"):
                skipped += 1
                continue
            if rec.get("parse_ok") is False:
                parse_failed += 1
            if conn.execute(UPSERT, to_row(rec)).fetchone()[0]:
                inserted += 1
            else:
                updated += 1
    print(f"inserted={inserted} updated={updated} skipped={skipped} "
          f"parse_failed={parse_failed}")


if __name__ == "__main__":
    default = ROOT / "data" / "offers" / "keejob.jsonl"
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else default)