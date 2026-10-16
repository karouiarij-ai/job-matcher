import math
import random

import pytest

from evaluation.metrics import (dcg_at_k, evaluate_cv, evaluate_run, evaluated_cvs, gain,
                                judged_at_k, mean_scores, metric_names, ndcg_at_k,
                                precision_at_k, recall_at_k, reciprocal_rank, column)


# ---------------------------------------------------------------- single metrics
def test_precision_counts_labels_from_two():
    labels = [3, 0, 2, None, 1]
    assert precision_at_k(labels, 5) == pytest.approx(2 / 5)
    assert precision_at_k(labels, 1) == 1.0
    assert precision_at_k(labels, 2) == pytest.approx(0.5)
    # a marginal offer (1) becomes relevant if the threshold is lowered
    assert precision_at_k(labels, 5, relevant_from=1) == pytest.approx(3 / 5)


def test_short_ranking_is_penalised_for_empty_positions():
    assert precision_at_k([3, 2], 10) == pytest.approx(0.2)


def test_recall_is_relative_to_the_judged_relevant_offers():
    assert recall_at_k([3, 0, 2], 3, n_relevant=4) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        recall_at_k([0], 1, n_relevant=0)


def test_reciprocal_rank_and_its_cutoff():
    assert reciprocal_rank([0, 1, 2, 3]) == pytest.approx(1 / 3)
    assert reciprocal_rank([None, 3]) == pytest.approx(1 / 2)
    beyond = [0] * 10 + [3]
    assert reciprocal_rank(beyond) == 0.0                    # first relevant at rank 11
    assert reciprocal_rank(beyond, cutoff=11) == pytest.approx(1 / 11)


def test_exponential_gain():
    assert [gain(x) for x in (None, 0, 1, 2, 3)] == [0, 0, 1, 3, 7]


def test_dcg_by_hand():
    expected = 7 / math.log2(2) + 0 + 3 / math.log2(4) + 0 + 1 / math.log2(6)
    assert dcg_at_k([3, 0, 2, None, 1], 5) == pytest.approx(expected)


def test_ndcg_uses_all_judged_labels_for_the_ideal():
    # the system retrieved only [2, 0]; an unretrieved 3 exists in the judgments
    judged = [3, 2, 0, 0]
    ideal = 7 + 3 / math.log2(3)
    assert ndcg_at_k([2, 0], 2, judged) == pytest.approx(3 / ideal)
    assert ndcg_at_k([3, 2], 2, judged) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        ndcg_at_k([0], 1, [0, 0])


def test_ndcg_rewards_order_within_the_relevant_offers():
    judged = [3, 2, 1, 0]
    assert ndcg_at_k([3, 2, 1, 0], 4, judged) > ndcg_at_k([2, 3, 1, 0], 4, judged) \
        > ndcg_at_k([0, 1, 2, 3], 4, judged)


def test_judged_share():
    assert judged_at_k([3, None, 0, None], 4) == pytest.approx(0.5)
    assert judged_at_k([3], 5) == 1.0          # empty positions are not unjudged offers


def test_bad_k():
    with pytest.raises(ValueError):
        precision_at_k([1], 0)


# ---------------------------------------------------------------- one CV
JUDGED = {"10": 3, "11": 2, "12": 1, "13": 0, "14": 0, "15": 2}


def test_evaluate_cv_accepts_int_or_string_ids():
    a = evaluate_cv([10, 13, 11, 99], JUDGED, ks=(5,))
    b = evaluate_cv(["10", "13", "11", "99"], {int(k): v for k, v in JUDGED.items()}, ks=(5,))
    assert a == b
    assert a["P@5"] == pytest.approx(2 / 5)
    assert a["R@5"] == pytest.approx(2 / 3)
    assert a["MRR@10"] == 1.0
    assert a["judged@5"] == pytest.approx(4 / 5)   # 99 was never judged


def test_duplicated_offer_counts_once():
    once = evaluate_cv([10, 13], JUDGED, ks=(5,))
    twice = evaluate_cv([10, 10, 13], JUDGED, ks=(5,))
    assert once == twice


def test_cv_without_relevant_offer_is_refused():
    with pytest.raises(ValueError):
        evaluate_cv([1], {"1": 1, "2": 0})


def test_metric_names_order():
    assert metric_names((5, 10)) == ["P@5", "R@5", "NDCG@5", "P@10", "R@10", "NDCG@10", "MRR@10"]


# ---------------------------------------------------------------- a run
QRELS = {
    "cv_a": {"1": 3, "2": 0, "3": 2},
    "cv_b": {"4": 1, "5": 0},          # no relevant offer: left out
    "cv_c": {"6": 2, "7": 0},
}


def test_cvs_without_relevant_offers_are_left_out():
    kept, dropped = evaluated_cvs(QRELS)
    assert kept == ["cv_a", "cv_c"] and dropped == ["cv_b"]
    assert set(evaluate_run({"cv_a": [1]}, QRELS)) == {"cv_a", "cv_c"}


def test_cv_missing_from_the_run_scores_zero():
    per_cv = evaluate_run({"cv_a": [1, 3]}, QRELS)
    assert per_cv["cv_c"]["P@10"] == 0 and per_cv["cv_c"]["NDCG@10"] == 0
    assert per_cv["cv_c"]["MRR@10"] == 0


def test_mean_and_column():
    per_cv = evaluate_run({"cv_a": [1, 3], "cv_c": [7, 6]}, QRELS)
    means = mean_scores(per_cv)
    assert means["MRR@10"] == pytest.approx((1 + 0.5) / 2)
    assert column(per_cv, "MRR@10") == [1.0, 0.5]
    assert column(per_cv, "MRR@10", ["cv_c", "cv_a"]) == [0.5, 1.0]
    with pytest.raises(ValueError):
        mean_scores({})


# ---------------------------------------------------------------- synthetic collection
def synthetic_collection(n_cvs=30, n_offers=40, seed=0):
    """Pooled-like judgments: per CV, 40 judged offers with a skewed 0-3 distribution."""
    rng = random.Random(seed)
    qrels = {}
    for c in range(n_cvs):
        offers = rng.sample(range(1, 1000), n_offers)
        qrels[f"cv_{c:02d}"] = {str(o): rng.choices((0, 1, 2, 3), (60, 15, 13, 12))[0]
                                for o in offers}
    return qrels


def test_oracle_beats_random_on_every_metric():
    qrels = synthetic_collection()
    oracle = {cv: sorted(j, key=lambda o: -j[o]) for cv, j in qrels.items()}
    rng = random.Random(1)
    shuffled = {cv: rng.sample(list(j), len(j)) for cv, j in qrels.items()}
    best = mean_scores(evaluate_run(oracle, qrels))
    rand = mean_scores(evaluate_run(shuffled, qrels))
    for k in (5, 10):
        assert best[f"NDCG@{k}"] == pytest.approx(1.0)
        assert best[f"P@{k}"] > rand[f"P@{k}"]
        assert best[f"R@{k}"] > rand[f"R@{k}"]
    assert best["MRR@10"] >= rand["MRR@10"]
    assert all(0 <= v <= 1 for v in rand.values())
