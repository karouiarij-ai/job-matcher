import pytest

from ml.late_fusion import (DEFAULT_WEIGHTS, RULE_PENALTIES, build_late_query, check_weights, fuse,
                            min_max, rank_late, recommend_late, standardize)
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


# ---------------------------------------------------------------- per-CV normalization (iteration 2)
FIELD_ROWS = [  # (offer, field, similarity) for 5 offers on a "wide" scale
    (1, "skills", 0.70), (1, "description", 0.60), (1, "title", 0.50),
    (2, "skills", 0.65), (2, "description", 0.55), (2, "title", 0.60),
    (3, "skills", 0.40), (3, "description", 0.45), (3, "title", 0.20),
    (4, "skills", 0.30), (4, "description", 0.50),                     # no title
    (5, "skills", 0.20), (5, "description", 0.25), (5, "title", 0.10),
]


def squeezed(rows, scale=0.05, shift=0.80):
    """The same similarities on a narrow, shifted scale, like E5's (0.79-0.84)."""
    return [(o, f, shift + scale * s) for o, f, s in rows]


def test_standardize_centres_and_scales_each_field():
    per_offer = {}
    for o, f, s in FIELD_ROWS:
        per_offer.setdefault(o, {})[f] = s
    z = standardize(per_offer)
    for field in ("skills", "description", "title"):
        xs = [z[o][field] for o in z if field in z[o]]
        assert sum(xs) / len(xs) == pytest.approx(0, abs=1e-9)
        assert (sum(x * x for x in xs) / len(xs)) ** 0.5 == pytest.approx(1)
    assert "title" not in z[4]                       # a missing field stays missing


def test_standardize_gives_zero_to_a_field_without_spread():
    z = standardize({1: {"skills": 0.5}, 2: {"skills": 0.5}})
    assert z == {1: {"skills": 0.0}, 2: {"skills": 0.0}}


def test_min_max_is_bounded_and_handles_equal_scores():
    assert min_max({1: -2.0, 2: 0.0, 3: 2.0}) == {1: 0.0, 2: 0.5, 3: 1.0}
    assert min_max({1: 0.3, 2: 0.3}) == {1: 1.0, 2: 1.0}
    assert min_max({}) == {}


def test_normalized_ranking_ignores_the_scale_of_the_model():
    factors = {1: 0.9, 2: 1.0, 3: 0.8, 4: 1.0, 5: 1.0}
    wide = rank_late(FIELD_ROWS, DEFAULT_WEIGHTS, 5, factors=factors, normalize=True)
    narrow = rank_late(squeezed(FIELD_ROWS), DEFAULT_WEIGHTS, 5, factors=factors, normalize=True)
    assert [o for o, _, _ in wide] == [o for o, _, _ in narrow]
    assert [s for _, s, _ in wide] == pytest.approx([s for _, s, _ in narrow])


def test_raw_penalties_overpower_a_squeezed_scale_but_not_a_normalized_one():
    # Offer 1 is clearly the better match; offer 2 has a better rule fit.
    rows = [(1, "skills", 0.9), (1, "description", 0.9), (1, "title", 0.9),
            (2, "skills", 0.5), (2, "description", 0.5), (2, "title", 0.5),
            (3, "skills", 0.1), (3, "description", 0.1), (3, "title", 0.1)]
    factors = {1: 0.8, 2: 1.0, 3: 1.0}             # offer 1 misses both rules
    raw_wide = rank_late(rows, DEFAULT_WEIGHTS, 3, factors=factors)
    raw_narrow = rank_late(squeezed(rows), DEFAULT_WEIGHTS, 3, factors=factors)
    norm_narrow = rank_late(squeezed(rows), DEFAULT_WEIGHTS, 3, factors=factors, normalize=True)
    assert raw_wide[0][0] == 1                      # wide scale: relevance wins
    assert raw_narrow[0][0] == 2                    # squeezed scale: the rules decide
    assert norm_narrow[0][0] == 1                   # normalized: relevance wins again


def test_normalization_gives_each_field_its_nominal_weight():
    # Coverage spread widely, the other fields squeezed: raw scores follow coverage only.
    rows = [(1, "skills", 0.9), (1, "description", 0.800), (1, "title", 0.800),
            (2, "skills", 0.1), (2, "description", 0.840), (2, "title", 0.840),
            (3, "skills", 0.5), (3, "description", 0.820), (3, "title", 0.820)]
    weights = {"skills": 0.2, "description": 0.4, "title": 0.4}
    assert rank_late(rows, weights, 1)[0][0] == 1          # skills dominate despite 0.2
    assert rank_late(rows, weights, 1, normalize=True)[0][0] == 2   # the 0.8 majority wins


def test_normalized_ranking_keeps_the_raw_breakdown():
    ranked = rank_late(FIELD_ROWS, DEFAULT_WEIGHTS, 1, normalize=True)
    oid, _, breakdown = ranked[0]
    raw = {f: s for o, f, s in FIELD_ROWS if o == oid}
    assert {f: fs.similarity for f, fs in breakdown.items()} == raw


def test_normalize_false_is_unchanged():
    assert rank_late(FIELD_ROWS, DEFAULT_WEIGHTS, 5) == rank_late(FIELD_ROWS, DEFAULT_WEIGHTS, 5,
                                                                normalize=False)
