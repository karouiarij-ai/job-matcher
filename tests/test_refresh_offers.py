"""The refresh orchestrator: step dependencies, run status, lock and run log."""
import os
import uuid

import pytest

os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL") or "postgresql://unused")

from scripts.refresh_offers import Step, build_steps, run_steps   # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")


def ok(**out):
    return lambda: out


def boom():
    raise RuntimeError("Ollama is not running")


def test_all_steps_ok():
    calls = []
    result = run_steps([Step("a", ok(n=1)), Step("b", ok(), requires=("a",))],
                       on_done=lambda: calls.append("commit"))
    assert result.status == "ok"
    assert result.steps["a"]["n"] == 1 and result.steps["a"]["status"] == "ok"
    assert calls == ["commit", "commit"]


def test_failed_step_skips_its_dependents_but_not_the_others():
    calls = []
    result = run_steps([
        Step("load", ok()),
        Step("skills", boom, requires=("load",)),
        Step("load_skills", ok(), requires=("skills",)),
        Step("embed:main", ok(), requires=("load_skills",)),
        Step("expire", ok()),
    ], on_done=lambda: calls.append("commit"), on_error=lambda: calls.append("rollback"))
    assert result.status == "partial"
    assert result.steps["skills"]["status"] == "failed"
    assert "Ollama" in result.steps["skills"]["error"]
    assert result.steps["load_skills"] == {"status": "skipped", "because": ["skills"]}
    assert result.steps["embed:main"] == {"status": "skipped", "because": ["load_skills"]}
    assert result.steps["expire"]["status"] == "ok"
    assert calls == ["commit", "rollback", "commit"]


def test_nothing_succeeds_means_failed():
    result = run_steps([Step("a", boom), Step("b", ok(), requires=("a",))])
    assert result.status == "failed"


def test_pipeline_order_and_dependencies():
    steps = build_steps(None, max_new=5, skip_scrape=False, models=["main", "e5"],
                        skills_model="qwen2.5:3b", protect_max_id=None)
    assert [s.name for s in steps] == ["scrape", "expire", "clean", "load", "skills",
                                       "load_skills", "embed:main", "embed:e5"]
    deps = {s.name: s.requires for s in steps}
    assert deps["embed:e5"] == ("load_skills",) and deps["skills"] == ("load",)
    assert deps["expire"] == ()          # closing dates still work when scraping failed


def test_skip_scrape_removes_the_only_network_step():
    steps = build_steps(None, max_new=None, skip_scrape=True, models=["main"],
                        skills_model="qwen2.5:3b", protect_max_id=None)
    assert steps[0].name == "expire"


# ---------------------------------------------------------- with a database
@pytest.fixture
def db(monkeypatch, tmp_path):
    if not URL:
        pytest.skip("set TEST_DATABASE_URL to run the database tests")
    import psycopg
    from pathlib import Path

    from app.config import settings
    schema = f"run_test_{uuid.uuid4().hex[:8]}"
    init = Path(__file__).resolve().parents[1] / "db" / "init"
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute("CREATE TABLE offers (id BIGSERIAL PRIMARY KEY, is_active BOOLEAN DEFAULT TRUE, "
                  "is_duplicate BOOLEAN DEFAULT FALSE)")
        c.execute("CREATE TABLE offer_embeddings (offer_id BIGINT, model TEXT, field TEXT)")
        c.execute((init / "12_offer_refresh.sql").read_text(encoding="utf-8"))
        c.execute("INSERT INTO offers DEFAULT VALUES")
    sep = "&" if "?" in URL else "?"
    monkeypatch.setattr(settings, "database_url", f"{URL}{sep}options=-csearch_path%3D{schema}")
    monkeypatch.setattr(settings, "qrels_file", tmp_path / "missing.json")
    try:
        yield settings.database_url
    finally:
        with psycopg.connect(URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {schema} CASCADE")


def test_run_is_logged_with_its_steps(db, monkeypatch):
    import psycopg

    from scripts import refresh_offers
    monkeypatch.setattr(refresh_offers, "build_steps",
                        lambda conn, **kw: [Step("expire", ok(expired=2)), Step("skills", boom)])
    run_id, result = refresh_offers.refresh(trigger="schedule")
    assert result.status == "partial"
    with psycopg.connect(db) as c:
        trigger, status, stats, finished = c.execute(
            "SELECT trigger, status, stats, finished_at FROM scrape_runs WHERE id = %s",
            (run_id,)).fetchone()
    assert (trigger, status) == ("schedule", "partial") and finished is not None
    assert stats["expire"]["expired"] == 2 and stats["skills"]["status"] == "failed"
    assert stats["catalog"] == {"open_offers": 1, "open_embedded_main": 0, "all_offers": 1}


def test_two_runs_never_overlap(db, monkeypatch):
    import psycopg

    from scripts import refresh_offers
    monkeypatch.setattr(refresh_offers, "build_steps", lambda conn, **kw: [Step("expire", ok())])
    with psycopg.connect(db, autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (refresh_offers.LOCK_KEY,))
        with pytest.raises(refresh_offers.AlreadyRunning):
            refresh_offers.refresh()
    run_id, result = refresh_offers.refresh()          # lock released: runs normally
    assert result.status == "ok"


def test_interrupted_run_is_closed_by_the_next_one(db, monkeypatch):
    import psycopg

    from scripts import refresh_offers
    monkeypatch.setattr(refresh_offers, "build_steps", lambda conn, **kw: [Step("expire", ok())])
    with psycopg.connect(db, autocommit=True) as c:
        dead = c.execute("INSERT INTO scrape_runs DEFAULT VALUES RETURNING id").fetchone()[0]
    refresh_offers.refresh()
    with psycopg.connect(db) as c:
        status, error = c.execute("SELECT status, error FROM scrape_runs WHERE id = %s",
                                  (dead,)).fetchone()
    assert status == "failed" and error.startswith("interrupted")


def test_repost_of_a_closed_offer_gets_its_skills(tmp_path, monkeypatch):
    import json

    from processing import extract_offer_skills as x
    path = tmp_path / "offers_clean.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [
        {"offer_key": "old", "is_duplicate": False, "description": "d"},
        {"offer_key": "repost", "is_duplicate": True, "duplicate_of": "old", "description": "d"},
    ]), encoding="utf-8")
    seen = []
    monkeypatch.setattr(x, "extract", lambda offer, model: seen.append(offer["offer_key"]) or {
        "offer_key": offer["offer_key"], "model": model, "seconds": 1.0,
        "required_skills": [], "nice_to_have_skills": []})
    x.extract_pending(path, tmp_path / "skills.jsonl", only_keys={"repost"})
    assert seen == ["repost"]
