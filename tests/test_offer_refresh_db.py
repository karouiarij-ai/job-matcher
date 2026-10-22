"""Catalogue refresh against a real PostgreSQL: loader guarantees, expiry, reposts.

Opt-in, because it needs a database: set TEST_DATABASE_URL (the project's
DATABASE_URL works). Everything happens in a temporary schema with a minimal
offers table, then dropped; migration 12 is run from db/init as it is.
"""
import json
import os
import uuid
from datetime import date
from pathlib import Path

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run the database tests")
os.environ.setdefault("DATABASE_URL", URL or "postgresql://unused")   # app.config needs one

INIT = Path(__file__).resolve().parents[1] / "db" / "init"
TODAY = date(2026, 10, 22)

OFFERS = """
CREATE TABLE offers (
    id BIGSERIAL PRIMARY KEY, offer_key TEXT NOT NULL UNIQUE, source TEXT NOT NULL,
    url TEXT NOT NULL, title TEXT NOT NULL, company TEXT, location TEXT, city TEXT,
    contract_type TEXT, description TEXT, skills JSONB NOT NULL DEFAULT '[]',
    published_at DATE, language TEXT, is_active BOOLEAN NOT NULL DEFAULT TRUE,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(), last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    raw JSONB NOT NULL, is_duplicate BOOLEAN NOT NULL DEFAULT FALSE, duplicate_of TEXT)
"""


@pytest.fixture
def conn():
    import psycopg
    schema = f"refresh_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute(OFFERS)
        c.execute((INIT / "12_offer_refresh.sql").read_text(encoding="utf-8"))
        c.commit()
        try:
            yield c
        finally:
            c.rollback()
            c.execute(f"DROP SCHEMA {schema} CASCADE")
            c.commit()


def rec(sid, *, dup_of=None, vt=None, title="Développeur Java", date_="2026-10-01"):
    return {"source": "keejob", "source_id": sid, "offer_key": f"k{sid}",
            "source_url": f"https://www.keejob.com/offres-emploi/{sid}/x/", "title": title,
            "description": "desc", "published_at": date_, "valid_through": vt,
            "is_duplicate": dup_of is not None, "duplicate_of": f"k{dup_of}" if dup_of else None}


def write(tmp_path, records):
    path = tmp_path / "offers_clean.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def flags(conn):
    return {k: (a, d, dup) for k, a, d, dup in conn.execute(
        "SELECT offer_key, is_active, is_duplicate, duplicate_of FROM offers ORDER BY id")}


def test_reload_keeps_activity_and_duplicate_flags(conn, tmp_path):
    from scripts.load_offers import load
    assert load(conn, write(tmp_path, [rec("1"), rec("2")]))["inserted"] == 2
    conn.execute("UPDATE offers SET is_active = FALSE WHERE offer_key = 'k1'")
    # A later cleaning output (e.g. recomputed) says k1 is a duplicate of k2: ignored for existing rows.
    counts = load(conn, write(tmp_path, [rec("1", dup_of="2", title="Nouveau titre"), rec("2")]))
    assert counts == {"inserted": 0, "updated": 2, "skipped": 0, "parse_failed": 0,
                      "duplicates_flagged": 1}
    assert flags(conn)["k1"] == (False, False, None)
    assert conn.execute("SELECT title FROM offers WHERE offer_key = 'k1'").fetchone()[0] == "Nouveau titre"


def test_repost_of_an_expired_offer_is_inserted_as_canonical(conn, tmp_path):
    from scripts.load_offers import load
    load(conn, write(tmp_path, [rec("1"), rec("2")]))
    conn.execute("UPDATE offers SET is_active = FALSE WHERE offer_key = 'k1'")
    load(conn, write(tmp_path, [rec("1"), rec("2"), rec("3", dup_of="1"), rec("4", dup_of="2")]))
    f = flags(conn)
    assert f["k3"] == (True, False, None)       # its original is closed: a new opening
    assert f["k4"] == (True, True, "k2")        # its original is open: hidden duplicate


def test_expire_marks_offers_and_records_the_reason(conn, tmp_path):
    from scripts.expire_offers import expire
    from scripts.load_offers import load
    load(conn, write(tmp_path, [rec("1"), rec("2", vt="2026-10-01"), rec("3")]))
    conn.execute("UPDATE offers SET is_active = FALSE WHERE offer_key = 'k3'")
    _, counts = expire(conn, {"2", "3"}, today=TODAY)
    assert counts["expired_left_sitemap"] == 1 and counts["expired_valid_through"] == 1
    assert counts["reactivated"] == 1
    rows = dict((k, (a, r)) for k, a, r in conn.execute(
        "SELECT offer_key, is_active, expiry_reason FROM offers"))
    assert rows == {"k1": (False, "left_sitemap"), "k2": (False, "valid_through_passed"),
                    "k3": (True, None)}


def test_dry_run_changes_nothing(conn, tmp_path):
    from scripts.expire_offers import expire
    from scripts.load_offers import load
    load(conn, write(tmp_path, [rec("1"), rec("2")]))
    plan, _ = expire(conn, {"2"}, today=TODAY, apply=False)
    assert plan.expire == {1: "left_sitemap"}
    assert all(a for a, _, _ in flags(conn).values())


def test_open_duplicate_takes_over_when_its_canonical_expires(conn, tmp_path):
    from scripts.expire_offers import expire
    from scripts.load_offers import load
    load(conn, write(tmp_path, [rec("1"), rec("2", dup_of="1", date_="2026-10-05"),
                                rec("3", dup_of="1", date_="2026-10-09")]))
    _, counts = expire(conn, {"2", "3"}, today=TODAY)          # k1 left the sitemap
    assert counts["promoted"] == 1 and counts["repointed"] == 1
    f = flags(conn)
    assert f["k3"] == (True, False, None)       # most recent open duplicate becomes canonical
    assert f["k2"] == (True, True, "k3")


def test_frozen_catalogue_offers_are_never_promoted(conn, tmp_path):
    from scripts.expire_offers import expire
    from scripts.load_offers import load
    load(conn, write(tmp_path, [rec("1"), rec("2", dup_of="1")]))
    frozen = conn.execute("SELECT max(id) FROM offers").fetchone()[0]
    _, counts = expire(conn, {"2"}, today=TODAY, protect_max_id=frozen)
    assert counts["promoted"] == 0
    assert flags(conn)["k2"] == (True, True, "k1")


def test_frozen_max_id(tmp_path):
    from scripts.expire_offers import frozen_max_id
    path = tmp_path / "qrels.json"
    path.write_text(json.dumps({"catalog": {"max_offer_id": 931}}), encoding="utf-8")
    assert frozen_max_id(path) == 931
    assert frozen_max_id(tmp_path / "missing.json") is None
