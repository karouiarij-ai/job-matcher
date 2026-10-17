"""Admin lab: ground-truth labels, metrics of lab rankings, and reaction rates."""
import json

import os

import pytest
from fastapi import HTTPException

import app.routers.admin as admin
from app import feedback, judgments
from app.config import settings
from app.schemas import AppliedFilters, RecommendationOut, RecommendationsOut
from evaluation.metrics import evaluate_cv

QRELS = {
    "format": "jobmatcher-qrels/1", "kit_id": "kit-1", "frozen_at": "2026-10-16T21:00:00",
    "relevant_from": 2, "catalog": {"max_offer_id": 900},
    "qrels": {"cv_a": {"1": 3, "2": 0, "3": 2, "4": 1}, "cv_none": {"5": 0, "6": 1}},
}


@pytest.fixture
def qrels_file(tmp_path, monkeypatch):
    path = tmp_path / "qrels.json"
    path.write_text(json.dumps(QRELS), encoding="utf-8")
    monkeypatch.setattr(settings, "qrels_file", path)
    return path


# ---------------------------------------------------------------- qrels.json

def test_parse_reads_labels_catalogue_and_threshold():
    j = judgments.parse(QRELS)
    assert j.for_cv("cv_a") == {"1": 3, "2": 0, "3": 2, "4": 1}
    assert (j.catalog_max_id, j.relevant_from, j.kit_id) == (900, 2, "kit-1")
    assert j.for_cv("cv_unknown") is None


def test_parse_refuses_another_file():
    with pytest.raises(ValueError):
        judgments.parse({"format": "jobmatcher-run/1", "qrels": {}})


def test_missing_file_means_no_ground_truth(tmp_path):
    assert judgments.load_judgments(tmp_path / "absent.json") is None


def test_file_is_read_again_only_when_it_changes(qrels_file):
    first = judgments.load_judgments(qrels_file)
    assert judgments.load_judgments(qrels_file) is first          # cached
    doc = dict(QRELS, frozen_at="2026-10-20T10:00:00")
    qrels_file.write_text(json.dumps(doc), encoding="utf-8")
    st = qrels_file.stat()
    os.utime(qrels_file, (st.st_atime, st.st_mtime + 5))          # a new freeze
    assert judgments.load_judgments(qrels_file).frozen_at == "2026-10-20T10:00:00"


# ---------------------------------------------------------------- metrics of a lab ranking

def test_scores_are_the_evaluation_scores():
    judged = QRELS["qrels"]["cv_a"]
    ranking = [3, 2, 1, 4, 7, 8, 9, 10, 11, 12]
    assert judgments.score_ranking(ranking, judged) == evaluate_cv(ranking, judged)


def test_short_ranking_reports_only_the_cutoffs_it_reaches():
    scores = judgments.score_ranking([1, 2, 3, 4, 5, 6], QRELS["qrels"]["cv_a"])
    assert "P@5" in scores and "P@10" not in scores and "MRR@10" not in scores
    tiny = judgments.score_ranking([1, 2, 3], QRELS["qrels"]["cv_a"])
    assert tiny["P@3"] == pytest.approx(2 / 3)


def test_cv_without_relevant_offer_has_no_scores():
    assert judgments.score_ranking([5, 6], QRELS["qrels"]["cv_none"]) is None


def test_empty_ranking_has_empty_scores():
    assert judgments.score_ranking([], QRELS["qrels"]["cv_a"]) == {}


# ---------------------------------------------------------------- the lab route

def _out(ids):
    return RecommendationsOut(
        candidate_id=1, model="m", fusion="late", skills_mode="coverage", weights=None,
        penalties=None, k=len(ids),
        filters=AppliedFilters(languages=["fr"], cities=[], contract_types=[], min_score=None),
        items=[RecommendationOut(offer_id=i, title=f"Offer {i}", company=None, city=None,
                                 contract_type=None, language="fr", url=None, score=0.9 - i / 100)
               for i in ids])


@pytest.fixture
def lab(monkeypatch):
    """Calls the route function directly, with a fake ranking and candidate row
    (no database, no HTTP client: the route's own logic is what is tested)."""
    calls, cv = [], {"cv_key": "cv_a"}

    def fake_rank(conn, row, cfg, k, **kw):
        calls.append(kw)
        return _out([3, 2, 1, 4, 7, 8, 9, 10, 11, 12][:k])

    monkeypatch.setattr(admin, "rank", fake_rank)
    monkeypatch.setattr(admin, "load_candidate", lambda conn, cid, include_test_set: dict(cv, id=cid))

    def call(**params):
        args = dict(candidate_id=1, model="main", fusion="late", skills="coverage", rules=True,
                    explain=True, k=10, city=[], contract=[], min_score=None,
                    language_filter=True, catalog="live", conn=None)
        return admin.get_recommendations(**{**args, **params}).model_dump()

    call.calls, call.cv = calls, cv
    return call


def test_lab_ranking_carries_labels_and_metrics(lab, qrels_file):
    body = lab(catalog="frozen")
    assert body["labels"] == {3: 2, 2: 0, 1: 3, 4: 1}
    ev = body["evaluation"]
    assert (ev["judged_offers"], ev["relevant_offers"], ev["comparable"]) == (4, 2, True)
    assert ev["metrics"]["P@5"] == pytest.approx(2 / 5)
    assert lab.calls[-1]["catalog_max_id"] == 900


def test_filters_make_the_ranking_not_comparable(lab, qrels_file):
    assert lab(catalog="frozen", city=["Tunis"])["evaluation"]["comparable"] is False
    live = lab()
    assert live["evaluation"]["catalog"] == "live" and live["evaluation"]["comparable"] is False
    assert lab.calls[-1]["catalog_max_id"] is None


def test_uploaded_cv_has_no_ground_truth(lab, qrels_file):
    lab.cv["cv_key"] = "upload_123"
    body = lab()
    assert body["labels"] == {} and body["evaluation"] is None


def test_frozen_catalogue_needs_qrels(lab, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "qrels_file", tmp_path / "absent.json")
    with pytest.raises(HTTPException) as err:
        lab(catalog="frozen")
    assert err.value.status_code == 409
    assert lab()["evaluation"] is None


# ---------------------------------------------------------------- reaction rates

def test_wilson_interval_stays_in_bounds_and_contains_the_rate():
    r = feedback.wilson(0, 5)
    assert r["value"] == 0 and r["low"] == 0 and 0 < r["high"] < 0.6
    r = feedback.wilson(7, 10)
    assert r["low"] < 0.7 < r["high"]
    assert r["low"] == pytest.approx(0.3968, abs=1e-3) and r["high"] == pytest.approx(0.8922, abs=1e-3)
    assert feedback.wilson(0, 0) is None


class FakeConn:
    def execute(self, sql, params=None):
        class Rows:
            def fetchall(self):
                return [(name,) for name in ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",)]
        return Rows()


def test_config_announces_the_ground_truth(qrels_file):
    gt = admin.get_config(FakeConn()).ground_truth
    assert gt.cvs == ["cv_a", "cv_none"] and gt.catalog_max_id == 900


def test_config_without_ground_truth(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "qrels_file", tmp_path / "absent.json")
    cfg = admin.get_config(FakeConn())
    assert cfg.ground_truth is None and cfg.embedded_models == ["main"]
