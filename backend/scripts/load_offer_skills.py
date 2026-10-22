"""Load LLM-extracted offer skills into the offers table (idempotent).

Reads data/offers/offer_skills.jsonl, produced by
backend/processing/extract_offer_skills.py, and fills the columns
required_skills, nice_to_have_skills and skills_model, matched on offer_key.

If an offer appears on several lines (for example after a retry), the last
valid line wins. Re-running the script gives the same result.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "data" / "offers" / "offer_skills.jsonl"

UPDATE = """
UPDATE offers
SET required_skills = %(required)s,
    nice_to_have_skills = %(nice)s,
    skills_model = %(model)s
WHERE offer_key = %(offer_key)s
"""


def clean_skills(values) -> list[str]:
    """Strip, drop empty or non-text items, remove case-insensitive repeats."""
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        skill = " ".join(value.split())
        if skill and skill.casefold() not in seen:
            seen.add(skill.casefold())
            result.append(skill)
    return result


def is_valid(rec: dict) -> bool:
    """A usable record has an offer_key and both skill lists."""
    return (
        bool(rec.get("offer_key"))
        and isinstance(rec.get("required_skills"), list)
        and isinstance(rec.get("nice_to_have_skills"), list)
    )


def latest_records(lines) -> tuple[dict[str, dict], int, int]:
    """Keep the last valid record per offer_key.

    Returns (records by offer_key, number of non-empty lines, invalid lines).
    """
    records: dict[str, dict] = {}
    n_lines = invalid = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        n_lines += 1
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            invalid += 1
            continue
        if not is_valid(rec):
            invalid += 1
            continue
        records[rec["offer_key"]] = rec
    return records, n_lines, invalid


def to_params(rec: dict) -> dict:
    return {
        "offer_key": rec["offer_key"],
        "required": clean_skills(rec["required_skills"]),
        "nice": clean_skills(rec["nice_to_have_skills"]),
        "model": rec.get("model"),
    }


def load(conn, path: Path) -> dict:
    """Fill the skill columns from an extraction file; return the counts (no commit)."""
    from psycopg.types.json import Jsonb

    with path.open(encoding="utf-8") as f:
        records, n_lines, invalid = latest_records(f)
    updated = not_found = empty = 0
    for rec in records.values():
        params = to_params(rec)
        if not params["required"] and not params["nice"]:
            empty += 1
        params["required"] = Jsonb(params["required"])
        params["nice"] = Jsonb(params["nice"])
        if conn.execute(UPDATE, params).rowcount:
            updated += 1
        else:
            not_found += 1
    return {"lines": n_lines, "invalid": invalid, "unique_offers": len(records),
            "updated": updated, "not_found": not_found, "no_skills": empty}


def main(path: Path) -> None:
    # Database imports stay here so the functions above can be tested
    # without a database or a .env file.
    import psycopg

    from app.config import settings

    with psycopg.connect(settings.database_url) as conn:
        counts = load(conn, path)
    print(" ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_INPUT)