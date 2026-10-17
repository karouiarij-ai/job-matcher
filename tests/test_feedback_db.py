"""The reaction log against a real PostgreSQL: undo rules and the readers.

Opt-in, because it needs a database: set TEST_DATABASE_URL (the project's
DATABASE_URL works). Everything happens in a temporary schema, created with
minimal candidates and offers tables, then dropped: the project's own tables
are never touched. Migrations 09 and 11 are run from db/init as they are.
"""
import os
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import feedback

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run the database tests")

INIT = Path(__file__).resolve().parents[1] / "db" / "init"
CONFIG = {"model": "main", "fusion": "late", "skills": "coverage", "rules": True}


@pytest.fixture
def conn():
    import psycopg
    schema = f"fb_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute("CREATE TABLE candidates (id BIGSERIAL PRIMARY KEY)")
        c.execute("CREATE TABLE offers (id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, company TEXT, "
                  "city TEXT, contract_type TEXT, url TEXT, is_active BOOLEAN NOT NULL DEFAULT TRUE)")
        c.execute("INSERT INTO candidates DEFAULT VALUES; INSERT INTO candidates DEFAULT VALUES")
        c.execute("INSERT INTO offers (title) SELECT 'Offer ' || i FROM generate_series(1, 5) i")
        c.execute((INIT / "09_feedback.sql").read_text(encoding="utf-8"))
        c.execute((INIT / "11_feedback_undo.sql").read_text(encoding="utf-8"))
        c.commit()
        try:
            yield c
        finally:
            c.rollback()
            c.execute(f"DROP SCHEMA {schema} CASCADE")
            c.commit()


def react(conn, offer_id, action, candidate_id=1):
    """One reaction in its own transaction, as the API does: created_at is the
    transaction's start time, so events in one transaction would tie."""
    event = feedback.record(conn, candidate_id, offer_id, action, CONFIG)["id"]
    conn.commit()
    return event


def status(err) -> int:
    return err.value.status_code


def test_migration_can_run_twice(conn):
    conn.execute((INIT / "11_feedback_undo.sql").read_text(encoding="utf-8"))


def test_undo_brings_the_card_back_and_stays_in_the_log(conn):
    like = react(conn, 1, "like")
    react(conn, 2, "dismiss")
    undo_dismiss = feedback.undo_reaction(conn, 1, like + 1)
    assert (undo_dismiss["action"], undo_dismiss["undoes"], undo_dismiss["offer_id"]) == ("undo", like + 1, 2)
    assert feedback.swiped_offers(conn, 1) == [1]
    actions = [r[0] for r in conn.execute("SELECT action FROM feedback ORDER BY id")]
    assert actions == ["like", "dismiss", "undo"]


def test_only_the_most_recent_reaction_can_be_undone_then_the_one_before(conn):
    a = react(conn, 1, "like")
    b = react(conn, 2, "like")
    react(conn, 2, "open")                    # an open does not count as the latest reaction
    with pytest.raises(HTTPException) as err:
        feedback.undo_reaction(conn, 1, a)
    assert status(err) == 409 and "most recent" in err.value.detail
    feedback.undo_reaction(conn, 1, b)
    feedback.undo_reaction(conn, 1, a)        # now the latest still in effect
    assert feedback.swiped_offers(conn, 1) == []


def test_a_reaction_is_undone_once(conn):
    a = react(conn, 1, "dismiss")
    feedback.undo_reaction(conn, 1, a)
    with pytest.raises(HTTPException) as err:
        feedback.undo_reaction(conn, 1, a)
    assert status(err) == 409 and "already undone" in err.value.detail


def test_open_and_unsave_cannot_be_undone(conn):
    for action in ("open", "unsave"):
        event = react(conn, 3, action)
        with pytest.raises(HTTPException) as err:
            feedback.undo_reaction(conn, 1, event)
        assert status(err) == 409


def test_another_candidates_reaction_is_unknown(conn):
    theirs = react(conn, 1, "like", candidate_id=2)
    with pytest.raises(HTTPException) as err:
        feedback.undo_reaction(conn, 1, theirs)
    assert status(err) == 404


def test_an_undone_save_leaves_the_saved_list(conn):
    react(conn, 1, "save")
    s2 = react(conn, 2, "save")
    assert [r["offer_id"] for r in feedback.saved_offers(conn, 1)] == [2, 1]
    feedback.undo_reaction(conn, 1, s2)
    assert [r["offer_id"] for r in feedback.saved_offers(conn, 1)] == [1]
    react(conn, 1, "unsave")
    assert feedback.saved_offers(conn, 1) == []


def test_liked_offers_skip_undone_likes_and_list_each_offer_once(conn):
    react(conn, 1, "like")
    react(conn, 1, "like")
    last = react(conn, 2, "like")
    assert [r["offer_id"] for r in feedback.liked_offers(conn, 1)] == [2, 1]
    feedback.undo_reaction(conn, 1, last)
    liked = feedback.liked_offers(conn, 1)
    assert [r["offer_id"] for r in liked] == [1]
    assert liked[0]["title"] == "Offer 1" and liked[0]["is_active"] is True


def test_the_schema_refuses_an_undo_without_a_target(conn):
    import psycopg
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO feedback (candidate_id, offer_id, action, config) "
                     "VALUES (1, 1, 'undo', '{}'::jsonb)")


# ---------------------------------------------------------------- reaction rates

EARLY = {"model": "main", "fusion": "early", "skills": "coverage", "rules": True}


def test_reaction_stats_count_reactions_in_effect_per_configuration(conn):
    for offer, action, position in ((1, "like", 1), (2, "dismiss", 2), (3, "like", 3), (4, "open", None)):
        feedback.record(conn, 1, offer, action, CONFIG, position=position)
        conn.commit()
    undone = react(conn, 5, "dismiss")
    feedback.undo_reaction(conn, 1, undone)                       # taken back: not counted
    conn.commit()
    feedback.record(conn, 2, 1, "save", EARLY, position=1)
    conn.commit()
    stats = feedback.reaction_stats(conn)

    late, early = stats["configs"]                                # most swiped first
    assert late["config"] == CONFIG and early["config"] == EARLY
    assert (late["swiped"], late["likes"], late["dismisses"], late["opens"]) == (3, 2, 1, 1)
    assert late["like_rate"]["value"] == pytest.approx(2 / 3)
    assert late["mean_like_position"] == 2
    assert early["save_rate"]["value"] == 1 and early["like_rate"]["value"] == 0
    total = stats["total"]
    assert (total["config"], total["candidates"], total["swiped"]) == (None, 2, 4)


def test_reaction_stats_without_reactions(conn):
    stats = feedback.reaction_stats(conn)
    assert stats["configs"] == [] and stats["total"]["like_rate"] is None
