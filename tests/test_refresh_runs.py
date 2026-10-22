"""Run history read by the admin lab, and the scheduler's catch-up rule."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
os.environ.setdefault("DATABASE_URL", URL or "postgresql://unused")

from app.refresh_runs import summarize, totals          # noqa: E402
from scripts.scheduler import needs_catch_up            # noqa: E402

T0 = datetime(2026, 10, 22, 12, 30, tzinfo=timezone.utc)

STATS = {
    "scrape": {"status": "ok", "seconds": 13.6, "fetched": 5, "fetch_errors": 1, "left_for_next_run": 508},
    "expire": {"status": "ok", "seconds": 0.0, "expired": 1, "reactivated": 0},
    "clean": {"status": "ok", "seconds": 45.4},
    "load": {"status": "ok", "seconds": 3.5, "inserted": 5},
    "skills": {"status": "failed", "seconds": 0.1, "error": "ConnectionError: Ollama"},
    "load_skills": {"status": "skipped", "because": ["skills"]},
    "embed:main": {"status": "skipped", "because": ["load_skills"]},
    "catalog": {"open_offers": 274, "open_embedded_main": 270, "all_offers": 935},
}


def row(i=1, status="partial", stats=STATS, minutes=4, error=None):
    return {"id": i, "trigger": "schedule", "status": status, "started_at": T0,
            "finished_at": T0 + timedelta(minutes=minutes) if minutes is not None else None,
            "stats": stats, "error": error}


def test_summary_of_a_partial_run():
    s = summarize(row())
    assert (s["fetched"], s["fetch_errors"], s["new_offers"], s["expired"]) == (5, 1, 5, 1)
    assert (s["open_offers"], s["open_embedded"], s["seconds"]) == (274, 270, 240)
    assert [st["name"] for st in s["steps"]] == ["scrape", "expire", "clean", "load", "skills",
                                                "load_skills", "embed:main"]
    assert s["steps"][4] == {"name": "skills", "status": "failed", "seconds": 0.1}
    assert s["error"] == "skills: ConnectionError: Ollama"     # the step that failed is named


def test_running_or_interrupted_runs():
    running = summarize(row(status="running", stats={}, minutes=None))
    assert running["seconds"] is None and running["steps"] == [] and running["fetched"] is None
    dead = summarize(row(status="failed", stats={}, error="interrupted: the process stopped"))
    assert dead["error"].startswith("interrupted")


def test_totals_and_page_success_rate():
    ok = dict(STATS, skills={"status": "ok"}, scrape=dict(STATS["scrape"], fetched=95, fetch_errors=0))
    runs = [summarize(row(1)), summarize(row(2, "ok", ok, minutes=10)),
            summarize(row(3, "failed", {}, minutes=1))]
    t = totals(runs)
    assert (t["runs"], t["ok"], t["partial"], t["failed"]) == (3, 1, 1, 1)
    assert (t["fetched"], t["fetch_errors"]) == (100, 1)
    assert t["page_success_rate"]["value"] == pytest.approx(100 / 101)
    assert t["median_seconds"] == 420.0                      # failed runs are left out
    assert t["last_success_at"] == T0 + timedelta(minutes=10)
    assert totals([])["page_success_rate"] is None


def test_catch_up_rule():
    now = T0
    assert needs_catch_up(None, now)
    assert not needs_catch_up(now - timedelta(hours=19), now)
    assert needs_catch_up(now - timedelta(hours=21), now)


def test_route_with_a_database(monkeypatch):
    if not URL:
        pytest.skip("set TEST_DATABASE_URL to run the database tests")
    import psycopg
    from psycopg.types.json import Jsonb

    from app.routers.admin import get_refresh_runs
    from app.schemas import RefreshRunsOut
    schema = f"runs_test_{uuid.uuid4().hex[:8]}"
    init = Path(__file__).resolve().parents[1] / "db" / "init"
    with psycopg.connect(URL) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute("CREATE TABLE offers (id BIGSERIAL PRIMARY KEY)")
        c.execute((init / "12_offer_refresh.sql").read_text(encoding="utf-8"))
        c.commit()
        try:
            c.execute("INSERT INTO scrape_runs (trigger, status, started_at, finished_at, stats) "
                      "VALUES ('schedule', 'partial', %s, %s, %s)",
                      (T0, T0 + timedelta(minutes=4), Jsonb(STATS)))
            c.execute("INSERT INTO scrape_runs DEFAULT VALUES")           # still running
            out = RefreshRunsOut.model_validate(get_refresh_runs(limit=30, conn=c))
            assert [r.status for r in out.runs] == ["running", "partial"]  # most recent first
            assert out.totals.running == 1 and out.totals.fetched == 5
            assert out.schedule.models == ["main", "baseline", "mpnet", "e5"]
        finally:
            c.rollback()
            c.execute(f"DROP SCHEMA {schema} CASCADE")
            c.commit()
