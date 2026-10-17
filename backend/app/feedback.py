"""The reaction log (table feedback): recording, undoing and reading reactions.

The log is append-only (db/init/09_feedback.sql): every reaction is a new
row, and the current state of an offer for a candidate is read from its
events. An undo is an event too (db/init/11_feedback_undo.sql): it points at
the event it cancels, and every reader below skips cancelled events, through
the same NOT EXISTS clause (LIVE).

Undo rules, checked in undo_reaction():
- only like, dismiss and save can be undone: the reactions that take a card
  off the deck (SWIPE_ACTIONS). An unsave is already its own correction,
  and an open cannot be taken back;
- only the candidate's most recent reaction still in effect can be undone.
  Undoing again then reaches the one before, one swipe at a time, which is
  how the deck's "undo" behaves in swipe apps. It also keeps the log
  readable: an undo always follows the reaction it cancels.
"""
from __future__ import annotations

import json

from fastapi import HTTPException
from psycopg import errors
from psycopg.rows import dict_row

from app.schemas import SWIPE_ACTIONS

# An event f still in effect: no undo points at it.
LIVE = "NOT EXISTS (SELECT 1 FROM feedback u WHERE u.undoes = f.id)"

INSERT_EVENT = """
INSERT INTO feedback (candidate_id, offer_id, action, position, score, config, undoes)
VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
RETURNING id, candidate_id, offer_id, action, undoes, created_at
"""

# Offers taken off the deck by a reaction still in effect.
SWIPED_QUERY = f"""
SELECT DISTINCT f.offer_id FROM feedback f
WHERE f.candidate_id = %s AND f.action = ANY(%s) AND {LIVE}
"""

# The latest save or unsave in effect of each offer decides whether it is saved.
SAVED_QUERY = f"""
SELECT o.id AS offer_id, o.title, o.company, o.city, o.contract_type, o.url, o.is_active,
       last.created_at AS saved_at
FROM (SELECT DISTINCT ON (f.offer_id) f.offer_id, f.action, f.created_at
      FROM feedback f
      WHERE f.candidate_id = %s AND f.action IN ('save', 'unsave') AND {LIVE}
      ORDER BY f.offer_id, f.created_at DESC, f.id DESC) AS last
JOIN offers o ON o.id = last.offer_id
WHERE last.action = 'save'
ORDER BY last.created_at DESC
"""

# Liked offers, most recent first; an offer liked twice appears once.
LIKED_QUERY = f"""
SELECT o.id AS offer_id, o.title, o.company, o.city, o.contract_type, o.url, o.is_active,
       last.created_at AS liked_at
FROM (SELECT DISTINCT ON (f.offer_id) f.offer_id, f.created_at
      FROM feedback f
      WHERE f.candidate_id = %s AND f.action = 'like' AND {LIVE}
      ORDER BY f.offer_id, f.created_at DESC, f.id DESC) AS last
JOIN offers o ON o.id = last.offer_id
ORDER BY last.created_at DESC
"""

# The candidate's most recent swipe still in effect.
LATEST_SWIPE = f"""
SELECT f.id FROM feedback f
WHERE f.candidate_id = %s AND f.action = ANY(%s) AND {LIVE}
ORDER BY f.created_at DESC, f.id DESC
LIMIT 1
"""


def record(conn, candidate_id: int, offer_id: int, action: str, config: dict,
           position: int | None = None, score: float | None = None,
           undoes: int | None = None) -> dict:
    """Append one event and return it (FeedbackOut fields). The caller commits."""
    return conn.cursor(row_factory=dict_row).execute(
        INSERT_EVENT, (candidate_id, offer_id, action, position, score,
                       json.dumps(config), undoes)).fetchone()


def swiped_offers(conn, candidate_id: int) -> list[int]:
    """Offers the candidate liked, dismissed or saved, and did not undo."""
    rows = conn.execute(SWIPED_QUERY, (candidate_id, list(SWIPE_ACTIONS))).fetchall()
    return [r[0] for r in rows]


def saved_offers(conn, candidate_id: int) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(SAVED_QUERY, (candidate_id,)).fetchall()


def liked_offers(conn, candidate_id: int) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(LIKED_QUERY, (candidate_id,)).fetchall()


def undo_reaction(conn, candidate_id: int, event_id: int) -> dict:
    """Cancel one of the candidate's reactions; returns the undo event. The caller commits.

    404: no such event for this candidate (another candidate's event is
    reported the same way, so ids cannot be probed). 409: the event cannot
    be undone, with the reason.
    """
    target = conn.cursor(row_factory=dict_row).execute(
        f"SELECT f.id, f.offer_id, f.action, f.config, {LIVE} AS live FROM feedback f "
        "WHERE f.id = %s AND f.candidate_id = %s", (event_id, candidate_id)).fetchone()
    if target is None:
        raise HTTPException(404, f"Unknown reaction {event_id}")
    if target["action"] not in SWIPE_ACTIONS:
        raise HTTPException(409, f"A {target['action']} cannot be undone, only a like, "
                                 "a dismiss or a save")
    if not target["live"]:
        raise HTTPException(409, f"Reaction {event_id} is already undone")
    latest = conn.execute(LATEST_SWIPE, (candidate_id, list(SWIPE_ACTIONS))).fetchone()
    if latest is None or latest[0] != event_id:
        raise HTTPException(409, "Only the most recent reaction can be undone")
    try:
        return record(conn, candidate_id, target["offer_id"], "undo", target["config"],
                      undoes=event_id)
    except errors.UniqueViolation:
        # A second undo of the same event arrived first (feedback_undoes_idx).
        conn.rollback()
        raise HTTPException(409, f"Reaction {event_id} is already undone")
