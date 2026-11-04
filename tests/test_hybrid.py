import json

import pytest

from evaluation.experiments import (FINAL_V1, HYBRID_LOCO, HYBRID_TABLE_SYSTEMS, hybrid_comparisons,
                                    hybrid_lambda, hybrid_systems, is_iteration1, loco_select,
                                    method_label)
from ml.hybrid import LAMBDAS, hybrid_weights, with_tfidf
from ml.late_fusion import rank_late


# ---------------------------------------------------------------- ml/hybrid.py
def test_hybrid_weights_keep_late_fusion_proportions_and_sum_to_one():
    w = hybrid_weights(0.3)
    assert sum(w.values()) == pytest.approx(1)
    assert w["tfidf"] == pytest.approx(0.3)
    assert w["skills"] / w["description"] == pytest.approx(0.5 / 0.3)
    assert hybrid_weights(0) == pytest.approx({"skills": 0.5, "description": 0.3, "title": 0.2,
                                               "tfidf": 0})
    with pytest.raises(ValueError):
        hybrid_weights(1.5)


def test_with_tfidf_adds_one_row_per_eligible_offer_with_a_score():
    rows = [(1, "skills", 0.5), (1, "title", 0.4), (2, "skills", 0.3)]
    out = list(with_tfidf(rows, {1: 0.2, 2: 0.0, 3: 0.9}))   # 3 is not eligible
    assert out[:3] == rows
    assert out[3:] == [(1, "tfidf", 0.2), (2, "tfidf", 0.0)]


def test_the_tfidf_term_can_lift_an_offer_with_the_recruiter_s_exact_words():
    rows = [(1, "skills", 0.60), (1, "description", 0.60), (1, "title", 0.60),
            (2, "skills", 0.58), (2, "description", 0.58), (2, "title", 0.58),
            (3, "skills", 0.20), (3, "description", 0.20), (3, "title", 0.20)]
    tfidf = {1: 0.02, 2: 0.40, 3: 0.01}
    hybrid = list(with_tfidf(rows, tfidf))
    assert rank_late(hybrid, hybrid_weights(0.0), 1, normalize=True)[0][0] == 1
    assert rank_late(hybrid, hybrid_weights(0.3), 1, normalize=True)[0][0] == 2


# ---------------------------------------------------------------- systems and family
def test_hybrid_systems_and_labels():
    assert [hybrid_lambda(s.split(":")[0]) for s in hybrid_systems()] == list(LAMBDAS)
    assert hybrid_lambda("late") is None
    assert method_label("hybrid20") == r"Hybrid + TF-IDF, $\lambda = 0.2$"
    assert "leave-one-CV-out" in method_label("hybrid-loco")
    assert not any(is_iteration1(s) for s in hybrid_systems() + [HYBRID_LOCO])


def test_hybrid_family_is_fixed():
    full = hybrid_comparisons(list(HYBRID_TABLE_SYSTEMS))
    assert [(a, b) for a, b, _ in full] == [(HYBRID_LOCO, FINAL_V1),
                                            (HYBRID_LOCO, "late+rules+norm:main"),
                                            (HYBRID_LOCO, "tfidf")]


# ---------------------------------------------------------------- leave-one-CV-out
def qrels_for(cvs):
    return {cv: {1: 3, 2: 0, 3: 0} for cv in cvs}


GOOD, BAD = [1, 2, 3], [2, 3, 1]


def test_loco_picks_the_system_best_on_the_other_cvs():
    cvs = ["a", "b", "c", "d"]
    runs = {"x": {cv: GOOD for cv in cvs}, "y": {cv: BAD for cv in cvs}}
    runs["y"]["a"] = GOOD                     # y is as good as x on a only
    combined, chosen = loco_select(runs, qrels_for(cvs))
    assert set(chosen.values()) == {"x"}
    assert combined == {cv: GOOD for cv in cvs}


def test_loco_never_uses_the_held_out_cv():
    # y is far better on a, worse on b, c, d: overall y wins, but for b, c, d the
    # choice is made on the others, which include a.
    cvs = ["a", "b", "c", "d"]
    runs = {"x": {"a": BAD, "b": GOOD, "c": GOOD, "d": BAD},
            "y": {"a": GOOD, "b": BAD, "c": BAD, "d": GOOD}}
    _, chosen = loco_select(runs, qrels_for(cvs))
    # held out a: others b, c, d -> x 2 good, y 1 good -> x; held out b: a, c, d -> x 1, y 2 -> y
    assert chosen == {"a": "x", "b": "y", "c": "y", "d": "x"}


def test_loco_breaks_ties_with_the_first_system_and_covers_unevaluated_cvs():
    runs = {"x": {"a": GOOD, "z": BAD}, "y": {"a": GOOD, "z": GOOD}}
    qrels = {"a": {1: 3, 2: 0, 3: 0}, "z": {1: 0, 2: 0, 3: 0}}    # z has no relevant offer
    combined, chosen = loco_select(runs, qrels)
    assert chosen == {"a": "x", "z": "x"}
    assert set(combined) == {"a", "z"}


# ---------------------------------------------------------------- pooling from run files
def test_pool_from_run_files_adds_new_top_offers_and_checks_the_pool(tmp_path, monkeypatch):
    import scripts.run_experiments as rx
    from scripts.annotation_kit import needs_tfidf, pool_from_run_files

    monkeypatch.setattr(rx, "RUNS_DIR", tmp_path)
    catalog = {"max_offer_id": 100}
    pool = {"kit_id": "k", "rounds": [{"round": 1, "catalog": catalog}],
            "cvs": {"cv1": {"candidate_id": 1, "pairs": [{"offer_id": 1, "round": 1, "runs": {}}]}}}
    rx.run_file("rrf-main+e5").write_text(json.dumps(
        {"kit_id": "k", "catalog": catalog, "runs": {"cv1": [1, 5, 6, 7]}}), encoding="utf-8")
    added, missing = pool_from_run_files(pool, ["rrf-main+e5", "hybrid10:main"], 3, 2)
    assert (added, missing) == (2, ["hybrid10:main"])
    assert {p["offer_id"] for p in pool["cvs"]["cv1"]["pairs"]} == {1, 5, 6}
    rx.run_file("late:e5").write_text(json.dumps(
        {"kit_id": "other", "catalog": catalog, "runs": {"cv1": [9]}}), encoding="utf-8")
    with pytest.raises(SystemExit):
        pool_from_run_files(pool, ["late:e5"], 3, 3)
    assert needs_tfidf(["hybrid30:main"]) and needs_tfidf(["tfidf"]) and not needs_tfidf(["late:e5"])


def test_freeze_keeps_the_iteration1_ground_truth_once_round_3_exists(tmp_path, monkeypatch):
    import scripts.annotation_kit as ak

    pool = {"kit_id": "k", "rounds": [{"round": r} for r in (1, 2, 3)],
            "cvs": {"cv1": {"candidate_id": 1, "pairs": [
                {"offer_id": 1, "round": 1, "runs": {}}, {"offer_id": 2, "round": 3, "runs": {}}]}}}
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "arij.json").write_text(json.dumps({"labels": {}}), encoding="utf-8")
    written = {}
    monkeypatch.setattr(ak, "load_pool", lambda: pool)
    monkeypatch.setattr(ak, "LABELS_DIR", labels)
    monkeypatch.setattr(ak, "ROOT", tmp_path)
    monkeypatch.setattr(ak, "QRELS_FILE", tmp_path / "qrels.json")
    monkeypatch.setattr(ak, "QRELS_IT2_FILE", tmp_path / "qrels_it2.json")
    monkeypatch.setattr(ak, "build_qrels", lambda *a: {"qrels": {"cv1": {"1": 3, "2": 0}},
                                                        "source_counts": {"arij": 2}})
    monkeypatch.setattr(ak, "write_json", lambda path, data: written.setdefault(path.name, data))

    class Args:
        reference = "arij"
    ak.cmd_freeze(Args())
    assert list(written) == ["qrels_it2.json"]


# ---------------------------------------------------------------- recommend_hybrid (display score)
class FakeIndex:
    def __init__(self, scores):
        import numpy as np
        self.offer_ids = np.array(list(scores))
        self._scores = np.array(list(scores.values()))

    def scores(self, text):
        return self._scores


ROWS = [(1, "skills", 0.60), (1, "description", 0.60), (1, "title", 0.60),
        (2, "skills", 0.58), (2, "description", 0.58), (2, "title", 0.58),
        (3, "skills", 0.20), (3, "description", 0.20), (3, "title", 0.20)]


def run_hybrid(monkeypatch, tfidf, factors=None, **kw):
    import ml.hybrid as hy
    from ml.recommend import Filters, Recommendation

    monkeypatch.setattr(hy, "late_inputs", lambda *a, **k: (list(ROWS), {}, {}, factors or {}))
    monkeypatch.setattr(hy, "candidate_profile", lambda conn, cid: {"title": "x"})
    monkeypatch.setattr(hy, "candidate_field_texts", lambda p: {"full": "text"})
    monkeypatch.setattr(hy, "to_recommendations", lambda conn, scored: [
        Recommendation(oid, f"offer {oid}", None, None, None, None, None, score=sc) for oid, sc in scored])
    return hy.recommend_hybrid(None, FakeIndex(tfidf), 7, "model", 0.3, filters=Filters(**kw), k=3)


def test_hybrid_orders_by_its_score_but_shows_the_absolute_score(monkeypatch):
    recs = run_hybrid(monkeypatch, {1: 0.02, 2: 0.40, 3: 0.01})
    assert [r.offer_id for r in recs] == [2, 1, 3]          # TF-IDF moved offer 2 up
    assert recs[0].score == pytest.approx(0.58)             # absolute late-fusion score
    assert recs[1].score == pytest.approx(0.60)             # higher than the card before it
    assert recs[0].rank_score == pytest.approx(1.0)         # normalized: the best is 1
    assert recs[0].keyword_score == pytest.approx(0.40)
    assert {f for f in recs[0].breakdown} == {"skills", "description", "title"}


def test_hybrid_min_score_applies_to_the_absolute_score(monkeypatch):
    recs = run_hybrid(monkeypatch, {1: 0.02, 2: 0.40, 3: 0.01}, min_score=0.5)
    assert [r.offer_id for r in recs] == [2, 1]             # 3 (0.20) is filtered, the order kept


def test_hybrid_penalties_lower_the_shown_score_and_keep_the_base(monkeypatch):
    from ml.rules import RuleMatch  # noqa: F401  (rules are attached as given)
    recs = run_hybrid(monkeypatch, {1: 0.0, 2: 0.0, 3: 0.0}, factors={1: 0.9})
    one = next(r for r in recs if r.offer_id == 1)
    assert one.score == pytest.approx(0.54)
