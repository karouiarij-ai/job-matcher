import pytest

from evaluation.kit import pending_review
from evaluation.pooling import catalog_snapshot, check_snapshot, extend_cv_pool, round_pairs, union_runs
from ml.recommend import Filters, offer_conditions


def two_round_pool():
    pool = {"rounds": [{"round": 1, "catalog": {"max_offer_id": 900, "eligible_offers": 850}}],
            "cvs": {}}
    pairs, _ = extend_cv_pool([], union_runs({"early:main": [1, 2, 3]}), "cv_a", 1)
    pairs, _ = extend_cv_pool(pairs, union_runs({"early:e5": [3, 4, 5]}), "cv_a", 2)
    pool["cvs"]["cv_a"] = {"pairs": pairs}
    pool["rounds"].append({"round": 2, "catalog": dict(pool["rounds"][0]["catalog"])})
    return pool


def test_round_pairs_are_only_the_offers_new_in_that_round():
    pool = two_round_pool()
    assert round_pairs(pool, 1) == {"cv_a:1", "cv_a:2", "cv_a:3"}
    assert round_pairs(pool, 2) == {"cv_a:4", "cv_a:5"}     # offer 3 was already judged
    with pytest.raises(ValueError):
        round_pairs(pool, 3)


def test_every_round_ranks_the_first_rounds_catalogue():
    pool = two_round_pool()
    now = {"max_offer_id": 1200, "eligible_offers": 1100}     # offers scraped since
    assert catalog_snapshot(pool, now) == {"max_offer_id": 900, "eligible_offers": 850}
    assert catalog_snapshot({"rounds": []}, now) == now      # a new pool takes today's


def test_a_changed_snapshot_is_refused():
    snap = {"max_offer_id": 900, "eligible_offers": 850}
    check_snapshot(snap, 850)
    with pytest.raises(ValueError, match="changed"):
        check_snapshot(snap, 849)


def test_frozen_catalogue_filter_ignores_activity_but_caps_ids():
    live, _ = offer_conditions(Filters())
    assert "o.is_active" in live
    frozen, params = offer_conditions(Filters(catalog_max_id=900))
    assert "o.is_active" not in frozen and "NOT o.is_duplicate" in frozen
    assert "o.id <= %(catalog_max_id)s" in frozen and params["catalog_max_id"] == 900


def test_review_skips_pairs_already_reviewed():
    reasons = {"fast_positive": ["a:1", "a:2"], "fast_one": ["a:3"], "all_zero": []}
    assert pending_review(reasons, {"a:1": {"label": 2}}) == {
        "fast_positive": ["a:2"], "fast_one": ["a:3"], "all_zero": []}
