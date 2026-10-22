"""History of the catalogue refreshes (scrape_runs), read by the admin lab.

summarize() turns the per-step JSON a run stores into the few numbers the
lab shows; it is a pure function so the reading rules are tested without a
database. The success rate is the share of fetched offer pages that were
saved: a page error (timeout, HTTP error) counts as a failure.
"""
from __future__ import annotations

from app.feedback import wilson

SELECT_RUNS = """
SELECT id, trigger, status, started_at, finished_at, stats, error
FROM scrape_runs ORDER BY started_at DESC LIMIT %s
"""

STEP_ORDER = ("scrape", "expire", "clean", "load", "skills", "load_skills")


def _int(step: dict, key: str) -> int | None:
    value = step.get(key) if step.get("status") == "ok" else None
    return value if isinstance(value, int) else None


def summarize(row: dict) -> dict:
    """One run as the lab shows it: outcome, counts and the status of each step."""
    stats = row.get("stats") or {}
    steps = {name: s for name, s in stats.items() if isinstance(s, dict) and "status" in s}
    names = [n for n in STEP_ORDER if n in steps] + sorted(
        n for n in steps if n not in STEP_ORDER)
    scrape = steps.get("scrape", {})
    expire = steps.get("expire", {})
    catalog = stats.get("catalog") or {}
    error = row.get("error") or next(
        (f"{name}: {s['error']}" for name, s in steps.items() if s.get("error")), None)
    started, finished = row.get("started_at"), row.get("finished_at")
    return {
        "id": row["id"],
        "trigger": row["trigger"],
        "status": row["status"],
        "started_at": started,
        "finished_at": finished,
        "seconds": round((finished - started).total_seconds()) if started and finished else None,
        "fetched": _int(scrape, "fetched"),
        "fetch_errors": _int(scrape, "fetch_errors"),
        "left_for_next_run": _int(scrape, "left_for_next_run"),
        "new_offers": _int(steps.get("load", {}), "inserted"),
        "expired": _int(expire, "expired"),
        "reactivated": _int(expire, "reactivated"),
        "open_offers": catalog.get("open_offers"),
        "open_embedded": catalog.get("open_embedded_main"),
        "steps": [{"name": n, "status": steps[n]["status"], "seconds": steps[n].get("seconds")}
                  for n in names],
        "error": error,
    }


def totals(runs: list[dict]) -> dict:
    """Counts over the listed runs, and the page success rate with its 95 % interval."""
    fetched = sum(r["fetched"] or 0 for r in runs)
    errors = sum(r["fetch_errors"] or 0 for r in runs)
    finished = [r for r in runs if r["status"] in ("ok", "partial")]
    return {
        "runs": len(runs),
        "ok": sum(r["status"] == "ok" for r in runs),
        "partial": sum(r["status"] == "partial" for r in runs),
        "failed": sum(r["status"] == "failed" for r in runs),
        "running": sum(r["status"] == "running" for r in runs),
        "fetched": fetched,
        "fetch_errors": errors,
        "page_success_rate": wilson(fetched, fetched + errors),
        "last_success_at": max((r["finished_at"] for r in finished if r["finished_at"]),
                               default=None),
        "median_seconds": _median([r["seconds"] for r in finished if r["seconds"] is not None]),
    }


def _median(values: list[int]) -> float | None:
    if not values:
        return None
    values = sorted(values)
    mid = len(values) // 2
    return float(values[mid]) if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def refresh_history(conn, limit: int = 30) -> list[dict]:
    from psycopg.rows import dict_row
    rows = conn.cursor(row_factory=dict_row).execute(SELECT_RUNS, (limit,)).fetchall()
    return [summarize(r) for r in rows]
