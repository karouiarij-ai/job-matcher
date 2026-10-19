"""Separation between the candidate routes and the admin lab, and the reaction schema."""
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import app.security as security
from app.config import settings
from app.ranking import RankConfig, candidate_config, drop_excluded
from app.routers.candidates import load_candidate
from app.schemas import FeedbackIn


# ---------------------------------------------------------------- admin token

def test_token_must_match_exactly():
    assert security.token_matches("s3cret", "s3cret")
    assert not security.token_matches("s3cre", "s3cret")
    assert not security.token_matches(None, "s3cret")
    assert not security.token_matches("", "")          # an empty token never opens the lab


def test_admin_routes_disabled_without_a_configured_token(monkeypatch):
    monkeypatch.setattr(settings, "admin_token", None)
    with pytest.raises(HTTPException) as err:
        security.require_admin("anything")
    assert err.value.status_code == 503


def test_admin_routes_need_the_right_token(monkeypatch):
    monkeypatch.setattr(settings, "admin_token", "s3cret")
    with pytest.raises(HTTPException) as err:
        security.require_admin("wrong")
    assert err.value.status_code == 401
    with pytest.raises(HTTPException):
        security.require_admin(None)
    assert security.require_admin("s3cret") is None


# ---------------------------------------------------------------- candidate configuration

def test_candidate_configuration_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "rec_fusion", "early")
    monkeypatch.setattr(settings, "rec_model", "baseline")
    cfg = candidate_config()
    assert (cfg.model, cfg.fusion) == ("baseline", "early")
    assert cfg.as_dict() == {"model": "baseline", "fusion": "early",
                             "skills": settings.rec_skills, "rules": settings.rec_rules}


def test_candidates_get_the_configuration_chosen_in_the_evaluation():
    fresh = type(settings)(_env_file=None, database_url="postgresql://x")   # code defaults, not .env
    assert (fresh.rec_model, fresh.rec_fusion, fresh.rec_skills, fresh.rec_rules) == \
        ("main", "late", "cosine", True)


def test_default_configuration_is_late_fusion_with_coverage_and_rules():
    assert RankConfig() == RankConfig(model="main", fusion="late", skills="coverage", rules=True)


# ---------------------------------------------------------------- swiped cards

class Rec:
    def __init__(self, offer_id):
        self.offer_id = offer_id


def test_swiped_offers_are_left_out_and_the_deck_keeps_k_cards():
    recs = [Rec(i) for i in (5, 3, 9, 1, 7)]
    assert [r.offer_id for r in drop_excluded(recs, {3, 1}, 3)] == [5, 9, 7]
    assert [r.offer_id for r in drop_excluded(recs, [], 2)] == [5, 3]
    assert drop_excluded(recs, {5, 3, 9, 1, 7}, 3) == []


# ---------------------------------------------------------------- test-set privacy

class OneRowConn:
    """Answers the candidate query with a fixed row (or None)."""
    def __init__(self, row):
        self.row = row

    def cursor(self, row_factory=None):
        return self

    def execute(self, sql, params=None):
        return self

    def fetchone(self):
        return self.row


def test_test_set_cvs_are_invisible_on_candidate_routes():
    row = {"id": 4, "source": "test_set"}
    with pytest.raises(HTTPException) as err:
        load_candidate(OneRowConn(row), 4)
    assert err.value.status_code == 404                # same answer as an unknown id
    assert load_candidate(OneRowConn(row), 4, include_test_set=True) is row


def test_uploaded_cvs_are_visible_and_unknown_ids_are_404():
    row = {"id": 40, "source": "upload"}
    assert load_candidate(OneRowConn(row), 40) is row
    with pytest.raises(HTTPException) as err:
        load_candidate(OneRowConn(None), 41, include_test_set=True)
    assert err.value.status_code == 404


# ---------------------------------------------------------------- reaction schema

def test_feedback_accepts_the_five_actions():
    for action in ("like", "dismiss", "save", "unsave", "open"):
        assert FeedbackIn(offer_id=1, action=action).action == action


def test_feedback_rejects_unknown_actions_extra_fields_and_bad_values():
    with pytest.raises(ValidationError):
        FeedbackIn(offer_id=1, action="apply")
    with pytest.raises(ValidationError):
        FeedbackIn(offer_id=1, action="like", fusion="early")   # the server records the config
    with pytest.raises(ValidationError):
        FeedbackIn(offer_id=1, action="like", position=0)
    with pytest.raises(ValidationError):
        FeedbackIn(offer_id=1, action="like", score=1.5)


def test_an_undo_is_only_written_by_the_server():
    # The interface undoes through POST .../feedback/{id}/undo, which checks the
    # undo rules; posting the action itself would skip them.
    with pytest.raises(ValidationError):
        FeedbackIn(offer_id=1, action="undo")
