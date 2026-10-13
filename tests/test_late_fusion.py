import pytest

from ml.late_fusion import (DEFAULT_WEIGHTS, RULE_PENALTIES, build_late_query, check_weights, fuse,
                            rank_late, recommend_late)
from ml.recommend import Filters, build_early_query


def test_default_weights_sum_to_one_and_favor_skills():
    assert check_weights(dict(DEFAULT_WEIGHTS)) == DEFAULT_WEIGHTS
    assert max(DEFAULT_WEIGHTS, key=DEFAULT_WEIGHTS.get) == "skills"


@pytest.mark.parametrize("weights", [{"skills": 0.6, "title": 0.6},
                                     {"skills": 1.2, "title": -0.2},
                                     {"skills": 0.5, "education": 0.5}])
def test_invalid_weights_are_rejected(weights):
    with pytest.raises(ValueError):
        check_weights(weights)


def test_fuse_is_the_weighted_sum_when_every_field_is_present():
    score, breakdown = fuse({"skills": 0.8, "description": 0.6, "title": 0.4}, DEFAULT_WEIGHTS)
    assert score == pytest.approx(0.5 * 0.8 + 0.3 * 0.6 + 0.2 * 0.4)
    assert breakdown["skills"].contribution == pytest.approx(0.4)
    assert sum(fs.weight for fs in breakdown.values()) == pytest.approx(1)


def test_missing_field_weight_is_redistributed_proportionally():
    score, breakdown = fuse({"description": 0.6, "title": 0.4}, DEFAULT_WEIGHTS)
    assert breakdown["description"].weight == pytest.approx(0.6)   # 0.3 / 0.5
    assert breakdown["title"].weight == pytest.approx(0.4)         # 0.2 / 0.5
    assert score == pytest.approx(0.6 * 0.6 + 0.4 * 0.4)
    assert "skills" not in breakdown


def test_fuse_ignores_zero_weight_fields_and_returns_none_without_fields():
    weights = {"skills": 1.0, "description": 0.0, "title": 0.0}
    score, breakdown = fuse({"skills": 0.7, "title": 0.9}, weights)
    assert score == pytest.approx(0.7) and list(breakdown) == ["skills"]
    assert fuse({"title": 0.9}, weights) is None
    assert fuse({}, DEFAULT_WEIGHTS) is None


def test_rank_late_orders_by_fused_score_then_offer_id():
    rows = [(1, "skills", 0.9), (1, "title", 0.2),
            (2, "skills", 0.5), (2, "title", 0.9), (2, "description", 0.5),
            (3, "skills", 0.5), (3, "title", 0.9), (3, "description", 0.5),
            (4, "title", 0.1)]
    ranked = rank_late(rows, DEFAULT_WEIGHTS, k=10)
    assert [oid for oid, _, _ in ranked] == [1, 2, 3, 4]
    assert ranked[1][1] == ranked[2][1]                    # tie broken by id
    assert [oid for oid, _, _ in rank_late(rows, DEFAULT_WEIGHTS, k=2)] == [1, 2]
    assert [oid for oid, _, _ in rank_late(rows, DEFAULT_WEIGHTS, k=10, min_score=0.5)] == [1, 2, 3]


def test_late_query_uses_the_shared_hard_filters():
    filters = Filters(languages=["fr"], cities=["Tunis"], contract_types=["CDI"], min_score=0.5)
    late_sql, late_params = build_late_query(filters, ["skills", "title"])
    _, early_params = build_early_query(filters)
    assert late_params.pop("fields") == ["skills", "title"]
    assert late_params == {k: v for k, v in early_params.items() if k != "min_score"}
    assert "c.field = ANY(%(fields)s)" in late_sql and "NOT o.is_duplicate" in late_sql
    for placeholder in ("candidate_id", "model", "fields", "offer_languages", "cities"):
        assert f"%({placeholder})s" in late_sql


class FakeConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=None):
        if "AS similarity" in sql:
            assert params["candidate_id"] == 7 and params["model"] == "m"
            return iter(self.rows)
        if "url" in sql:
            return iter([(oid, f"Offer {oid}", "Co", "Tunis", "CDI", "fr", f"u{oid}")
                         for oid in params[0]])
        raise AssertionError(sql)


def test_recommend_late_attaches_the_breakdown_to_each_offer():
    conn = FakeConn([(10, "skills", 0.4), (10, "title", 0.4),
                     (11, "skills", 0.8), (11, "description", 0.6), (11, "title", 0.5)])
    recs = recommend_late(conn, candidate_id=7, model="m", k=5)
    assert [r.offer_id for r in recs] == [11, 10]
    assert recs[0].score == pytest.approx(0.5 * 0.8 + 0.3 * 0.6 + 0.2 * 0.5)
    assert set(recs[0].breakdown) == {"skills", "description", "title"}
    assert recs[1].breakdown["skills"].weight == pytest.approx(0.5 / 0.7)



def test_rank_late_applies_factors_before_the_minimum_score():
    rows = [(1, "skills", 0.8), (2, "skills", 0.7)]
    weights = {"skills": 1.0}
    ranked = rank_late(rows, weights, k=10, factors={1: 0.8})
    assert [(oid, round(score, 3)) for oid, score, _ in ranked] == [(2, 0.7), (1, 0.64)]
    assert ranked[1][2]["skills"].similarity == 0.8            # breakdown stays the similarity
    assert [oid for oid, _, _ in rank_late(rows, weights, k=10, min_score=0.65,
                                           factors={1: 0.8})] == [2]


class RulesConn(FakeConn):
    """FakeConn that also answers the two queries of match_offer_rules."""

    def __init__(self, rows, candidate):
        super().__init__(rows)
        self.candidate = candidate

    def execute(self, sql, params=None):
        if "years_of_experience" in sql:
            return FakeResult(self.candidate)
        if "raw->>'experience'" in sql:
            req = {10: ("Entre 1 et 2 ans", "Bac"), 11: ("Entre 5 et 10 ans", "Bac + 5"),
                   12: ("Entre 1 et 2 ans", "Bac + 3")}
            return iter([(oid, *req[oid]) for oid in params[0]])
        return super().execute(sql, params)


class FakeResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


def test_penalties_lower_scores_in_proportion_and_attach_the_details():
    # Candidate: 1 year, Licence (Bac + 3).
    rows = [(10, "skills", 0.60), (10, "description", 0.60), (10, "title", 0.60),
            (11, "skills", 0.62), (11, "description", 0.62), (11, "title", 0.62)]
    conn = RulesConn(rows, (1.0, ["Licence en gestion"]))
    without = recommend_late(conn, candidate_id=7, model="m", k=5)
    assert [r.offer_id for r in without] == [11, 10]
    assert without[0].rules is None and without[0].base_score is None
    recs = recommend_late(conn, candidate_id=7, model="m", k=5, penalties=RULE_PENALTIES)
    assert [r.offer_id for r in recs] == [10, 11]
    assert recs[0].score == pytest.approx(0.60)                # fits both rules: no penalty
    # Offer 11 asks for 5-10 years (fit 2/6) and a Bac + 5 (fit 0.5).
    factor = 1 - 0.1 * (1 - 2 / 6) - 0.1 * (1 - 0.5)
    assert recs[1].base_score == pytest.approx(0.62)
    assert recs[1].score == pytest.approx(0.62 * factor)
    assert set(recs[1].breakdown) == {"skills", "description", "title"}


def test_a_requirement_does_not_lift_an_unrelated_offer():
    # Candidate with a Bac only: the relevant offer (12) asks for a Bac + 3,
    # the unrelated one (10) only for a Bac. The penalty is proportional to
    # the score, so it cannot reverse a clear similarity gap.
    rows = [(10, "skills", 0.50), (12, "skills", 0.60)]
    conn = RulesConn(rows, (1.5, ["Baccalauréat économie et gestion"]))
    recs = recommend_late(conn, candidate_id=7, model="m", k=5, weights={"skills": 1.0},
                          penalties=RULE_PENALTIES)
    assert [r.offer_id for r in recs] == [12, 10]
    assert recs[0].score == pytest.approx(0.60 * (1 - 0.1 * 0.75))


def test_rules_are_not_late_fusion_fields():
    with pytest.raises(ValueError):
        check_weights({"skills": 0.9, "experience": 0.1})
    with pytest.raises(ValueError):
        recommend_late(RulesConn([], (1.0, [])), 7, "m", penalties={"salary": 0.1})
