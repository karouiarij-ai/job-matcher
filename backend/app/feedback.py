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


# ---------------------------------------------------------------- online signals

# Reactions still in effect, counted per ranking configuration. The undo
# events themselves and the reactions they cancel are left out, so a swipe
# taken back does not count. config is JSONB: equal objects group together
# whatever their key order.
STATS_QUERY = f"""
SELECT f.config,
       count(DISTINCT f.candidate_id)                      AS candidates,
       count(*) FILTER (WHERE f.action = 'like')           AS likes,
       count(*) FILTER (WHERE f.action = 'dismiss')        AS dismisses,
       count(*) FILTER (WHERE f.action = 'save')           AS saves,
       count(*) FILTER (WHERE f.action = 'open')           AS opens,
       sum(f.position) FILTER (WHERE f.action = 'like')    AS like_positions,
       count(f.position) FILTER (WHERE f.action = 'like')  AS liked_with_position
FROM feedback f
WHERE f.action <> 'undo' AND {LIVE}
GROUP BY f.config
"""

# Distinct candidates over every configuration (one candidate may have
# reacted under two configurations: the per-config counts cannot be summed).
CANDIDATES_QUERY = f"SELECT count(DISTINCT f.candidate_id) FROM feedback f WHERE f.action <> 'undo' AND {LIVE}"


def wilson(successes: int, n: int, z: float = 1.96) -> dict | None:
    """Proportion with its Wilson score interval; None when n is 0.

    With a few dozen swipes, the usual normal interval p +- z*sqrt(p(1-p)/n)
    can leave [0, 1] and is far too narrow near 0 or 1; Wilson's interval
    stays inside [0, 1] and keeps its coverage for small n.
    """
    if n == 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return {"value": p, "low": max(0.0, centre - half), "high": min(1.0, centre + half)}


def _stats(config, candidates: int, likes: int, dismisses: int, saves: int, opens: int,
           like_positions: int, liked_with_position: int) -> dict:
    swiped = likes + dismisses + saves
    return {
        "config": config, "candidates": candidates, "swiped": swiped,
        "likes": likes, "dismisses": dismisses, "saves": saves, "opens": opens,
        "like_rate": wilson(likes, swiped), "dismiss_rate": wilson(dismisses, swiped),
        "save_rate": wilson(saves, swiped),
        "mean_like_position": like_positions / liked_with_position if liked_with_position else None,
    }


def reaction_stats(conn) -> dict:
    """Like, dismiss and save rates per configuration and overall (ReactionsOut fields).

    The rates are shares of the swiped cards, the decisions a candidate made
    on the deck. Opens are counted apart: a candidate opens an offer to read
    it, before deciding, so an open is not a decision.
    """
    rows = conn.cursor(row_factory=dict_row).execute(STATS_QUERY).fetchall()
    keys = ("likes", "dismisses", "saves", "opens", "like_positions", "liked_with_position")
    configs = [_stats(r["config"], r["candidates"], *(int(r[k] or 0) for k in keys)) for r in rows]
    configs.sort(key=lambda s: (-s["swiped"], -s["opens"]))
    totals = {k: sum(int(r[k] or 0) for r in rows) for k in keys}
    candidates = conn.execute(CANDIDATES_QUERY).fetchone()[0]
    return {"total": _stats(None, candidates, *(totals[k] for k in keys)), "configs": configs}
