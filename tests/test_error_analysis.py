import pytest

from evaluation.error_analysis import (auc, effective_weights, field_table, fused_scores, judged_split,
                                       penalty_ratio, rank_changes, sector_means, sector_table,
                                       single_field_ranking, spread)


def test_auc_perfect_chance_and_ties():
    assert auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert auc([0.1], [0.9]) == 0.0
    assert auc([0.5], [0.5]) == 0.5
    assert auc([], [0.1]) is None


def test_auc_is_scale_free():
    rel, non = [0.3, 0.5, 0.4], [0.2, 0.45, 0.1]
    squeezed = auc([0.8 + x / 10 for x in rel], [0.8 + x / 10 for x in non])
    assert squeezed == pytest.approx(auc(rel, non))


def test_field_table_and_judged_split():
    per = field_table([(1, "skills", 0.9), (1, "title", 0.5), (2, "skills", 0.2), (3, "skills", 0.6)])
    assert per == {1: {"skills": 0.9, "title": 0.5}, 2: {"skills": 0.2}, 3: {"skills": 0.6}}
    rel, non = judged_split(per, {"1": 3, "2": 0, "3": 1, "4": 2}, "skills")
    assert rel == [0.9] and non == [0.2]          # label 1 is neither; offer 4 has no value


def test_effective_weights_follow_spread():
    # Same weights, but the title barely varies: it can hardly move the ranking.
    per = {1: {"skills": 0.9, "title": 0.80}, 2: {"skills": 0.1, "title": 0.81},
           3: {"skills": 0.5, "title": 0.80}}
    eff = effective_weights(per, {"skills": 0.5, "title": 0.5})
    assert eff["skills"] > 0.95 and sum(eff.values()) == pytest.approx(1)


def test_fused_scores_redistribute_missing_fields():
    per = {1: {"skills": 0.8, "title": 0.4}, 2: {"title": 0.6}}
    s = fused_scores(per, {"skills": 0.5, "title": 0.5})
    assert s[1] == pytest.approx(0.6) and s[2] == pytest.approx(0.6)


def test_penalty_ratio_large_when_scores_are_compressed():
    factors = {o: (0.9 if o % 2 else 1.0) for o in range(60)}
    wide = {o: 0.2 + o / 100 for o in range(60)}           # spread about 0.14 on the top 50
    narrow = {o: 0.85 + o / 2000 for o in range(60)}       # spread about 0.007
    r_wide, r_narrow = penalty_ratio(wide, factors), penalty_ratio(narrow, factors)
    assert r_narrow["ratio"] > 5 * r_wide["ratio"]
    assert r_wide["penalized_share"] == pytest.approx(0.5)
    assert penalty_ratio({1: 0.5}, {}) is None


def test_rank_changes_counts_survivors():
    scores = {o: 1 - o / 100 for o in range(20)}
    assert rank_changes(scores, {}) == 10
    hit = {o: 0.5 for o in range(5)}                       # the five best halved
    assert rank_changes(scores, hit) == 5


def test_single_field_ranking_and_spread():
    per = {1: {"title": 0.2}, 2: {"title": 0.9}, 3: {"skills": 1.0}}
    assert single_field_ranking(per, "title") == [2, 1]
    s = spread([0.0, 1.0, 0.5, 0.5])
    assert s["median"] == 0.5 and s["range_80"] == pytest.approx(0.7)


def test_sector_means_and_table():
    rows = [{"system": "tfidf", "cv_key": "a", "sector": "IT", "NDCG@10": "0.2"},
            {"system": "tfidf", "cv_key": "b", "sector": "IT", "NDCG@10": "0.4"},
            {"system": "late+rules:main", "cv_key": "a", "sector": "IT", "NDCG@10": "0.6"},
            {"system": "late+rules:main", "cv_key": "b", "sector": "IT", "NDCG@10": "0.6"},
            {"system": "tfidf", "cv_key": "c", "sector": "HR & administration", "NDCG@10": "0.7"},
            {"system": "late+rules:main", "cv_key": "c", "sector": "HR & administration", "NDCG@10": "0.5"}]
    m = sector_means(rows, systems=(("tfidf", "TF-IDF"), ("late+rules:main", "Final")))
    assert m["IT"] == {"n": 2, "tfidf": pytest.approx(0.3), "late+rules:main": pytest.approx(0.6)}
    t = sector_table(m, {"tfidf": 0.43, "late+rules:main": 0.57},
                     systems=(("tfidf", "TF-IDF"), ("late+rules:main", "Final")))
    assert r"IT & 2 & 0.300 & \textbf{0.600}" in t
    assert r"HR \& administration & 1 & \textbf{0.700} & 0.500" in t
    assert r"\textit{All CVs} & 3" in t


def test_scale_tables_render_from_analysis():
    from scripts.error_analysis import analyse, scale_tables

    def offer(i, rel):
        base = 0.6 if rel else 0.3
        return {"skills": base + i / 100, "description": base / 2 + i / 200, "title": base,
                "full": base, "coverage": 0.5 + (0.3 if rel else 0)}

    per_offer = {i: offer(i, i < 5) for i in range(30)}
    factors = {i: 0.9 for i in range(0, 30, 3)}
    data = {"main": {"cv1": (per_offer, factors)}}
    qrels = {"cv1": {str(i): (3 if i < 5 else 0) for i in range(12)}}
    res = analyse(data, qrels, ["cv1"])
    assert res["main"]["fields"]["skills"]["auc"] == 1.0
    assert res["main"]["fields"]["skills"]["ndcg_alone"] == pytest.approx(1.0)
    t1, t2 = scale_tables(res, {"late:main": {"mean": {"NDCG@10": 0.5}},
                                "late+rules:main": {"mean": {"NDCG@10": 0.48}}})
    assert r"\label{tab:field-scale}" in t1 and "Skill coverage" in t1
    assert r"\label{tab:penalty-scale}" in t2 and "$-0.020$" in t2
