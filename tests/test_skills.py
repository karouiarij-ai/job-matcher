import numpy as np
import pytest

from ml.late_fusion import recommend_late, with_coverage
from ml.skill_pairs import DIFFERENT, EQUIVALENT
from ml.skills import (CandidateSkills, SkillMatch, SkillVectors, parse_vector, skill_key,
                       unique_skills)
from scripts.calibrate_skill_threshold import best_threshold
from scripts.embed_skills import distinct_skills


def unit(*xs):
    v = np.array(xs, dtype=np.float32)
    return v / np.linalg.norm(v)


# Toy 3-d "embeddings": excel and microsoft excel point the same way,
# word is related to excel (cosine 0.45) but below any threshold used here, comptabilite is orthogonal.
VECTORS = SkillVectors(
    keys=["excel", "microsoft excel", "word", "comptabilite", "accounting"],
    matrix=np.vstack([unit(1, 0, 0), unit(1, 0.05, 0), unit(1, 2, 0),
                      unit(0, 0, 1), unit(0, 0.1, 1)]))


def test_skill_key_normalizes_case_accents_spaces_and_bullets():
    assert skill_key("  Comptabilité  générale. ") == "comptabilite generale"
    assert skill_key("• Excel") == "excel"
    assert skill_key("C++") == "c++" and skill_key(None) == ""


def test_unique_skills_keeps_first_spelling_and_drops_empty_ones():
    assert unique_skills(["Excel", "excel ", "", "  ", "Comptabilité", "comptabilite"]) == \
        ["Excel", "Comptabilité"]


def test_parse_vector():
    assert parse_vector("[0.5,-1,2e-1]").tolist() == pytest.approx([0.5, -1, 0.2])


def test_identical_and_close_skills_match_and_others_are_missing():
    cand = CandidateSkills(["Microsoft Excel", "Comptabilité"], VECTORS, threshold=0.9)
    match = cand.match(["excel", "Word", "comptabilité"], [])
    assert [(o, c) for o, c, _ in match.matched] == [("excel", "Microsoft Excel"),
                                                     ("comptabilité", "Comptabilité")]
    assert match.matched[1][2] == 1.0                     # same key: exact match
    assert match.missing == ["Word"]                      # similarity 0.49 < 0.9
    assert match.coverage == pytest.approx(2 / 3)


def test_nice_to_have_skills_count_half_and_required_wins_over_nice():
    cand = CandidateSkills(["Excel"], VECTORS, threshold=0.9)
    match = cand.match(["Comptabilité"], ["excel", "Comptabilité", "accounting"])
    assert match.missing == ["Comptabilité"] and match.matched == []
    assert [o for o, _, _ in match.matched_nice] == ["excel"]
    assert match.missing_nice == ["accounting"]           # Comptabilité counted once, as required
    assert match.coverage == pytest.approx(0.5 / (1 + 0.5 * 2))


def test_skills_without_embedding_only_match_identically():
    cand = CandidateSkills(["Sage", "Excel"], VECTORS, threshold=0.5)
    match = cand.match(["sage", "Ciel Compta"], [])
    assert [o for o, _, _ in match.matched] == ["sage"] and match.missing == ["Ciel Compta"]


def test_offer_without_skills_has_no_coverage():
    assert CandidateSkills(["Excel"], VECTORS, 0.9).match([], []).coverage is None
    assert SkillMatch([], [], [], []).coverage is None


def test_best_threshold_separates_and_takes_the_middle_of_the_gap():
    t, acc = best_threshold(np.array([0.9, 0.8, 0.85]), np.array([0.5, 0.6, 0.4]))
    assert acc == 1.0 and t == pytest.approx(0.7)          # between 0.6 and 0.8
    t, acc = best_threshold(np.array([0.9, 0.55]), np.array([0.6, 0.3]))
    assert acc == pytest.approx(0.75)


def test_calibration_pairs_are_balanced_and_not_duplicated():
    assert abs(len(EQUIVALENT) - len(DIFFERENT)) <= 2 and len(EQUIVALENT) >= 40
    for pairs in (EQUIVALENT, DIFFERENT):
        keys = [tuple(sorted(map(skill_key, p))) for p in pairs]
        assert len(keys) == len(set(keys))
        assert all(a != b for a, b in keys)


def test_distinct_skills_for_embedding():
    assert distinct_skills(["Excel", "excel", " Comptabilité ", "", None]) == \
        {"excel": "Excel", "comptabilite": "Comptabilité"}


def test_with_coverage_replaces_skill_cosine_and_drops_offers_without_skills():
    cand = CandidateSkills(["Excel"], VECTORS, threshold=0.9)
    matches = {1: cand.match(["excel", "word"], []), 2: cand.match([], [])}
    rows = [(1, "skills", 0.7), (1, "title", 0.4), (2, "skills", 0.6), (2, "title", 0.5)]
    out = sorted(with_coverage(rows, matches))
    assert out == [(1, "skills", 0.5), (1, "title", 0.4), (2, "title", 0.5)]


class FakeConn:
    def __init__(self, rows, cv_skills, offer_skills):
        self.rows, self.cv_skills, self.offer_skills = rows, cv_skills, offer_skills

    def execute(self, sql, params=None):
        if "AS similarity" in sql:
            return iter(self.rows)
        if "count(*) FROM skill_embeddings" in sql:
            return _Result([(len(VECTORS.keys),)])
        if "skill_key, embedding::text" in sql:
            return iter([(k, "[" + ",".join(map(str, v)) + "]")
                         for k, v in zip(VECTORS.keys, VECTORS.matrix)])
        if "SELECT skills FROM candidates" in sql:
            return _Result([(self.cv_skills,)])
        if "required_skills" in sql:
            return iter([(oid, *self.offer_skills[oid]) for oid in params[0]])
        if "url" in sql:
            return iter([(oid, f"Offer {oid}", "Co", "Tunis", "CDI", "fr", f"u{oid}")
                         for oid in params[0]])
        raise AssertionError(sql)


class _Result(list):
    def fetchone(self):
        return self[0] if self else None


def test_coverage_variant_ranks_by_covered_skills_and_explains_them():
    # Offer 1 has the higher skill-list cosine, offer 2 actually asks for the CV's skills.
    rows = [(1, "skills", 0.9), (1, "title", 0.5), (2, "skills", 0.4), (2, "title", 0.5)]
    offer_skills = {1: (["word"], []), 2: (["excel", "comptabilité"], [])}
    conn = FakeConn(rows, ["Excel", "Comptabilité"], offer_skills)
    weights = {"skills": 0.5, "title": 0.5, "description": 0.0}
    assert [r.offer_id for r in recommend_late(conn, 1, "m", weights=weights)] == [1, 2]
    recs = recommend_late(conn, 1, "m", weights=weights, skills="coverage")
    assert [r.offer_id for r in recs] == [2, 1]
    assert recs[0].breakdown["skills"].similarity == pytest.approx(1.0)
    assert recs[1].skills.missing == ["word"]


def test_coverage_for_a_candidate_without_skills_falls_back_to_other_fields():
    rows = [(1, "skills", 0.9), (1, "title", 0.3), (2, "title", 0.6)]
    conn = FakeConn(rows, [], {1: (["word"], []), 2: ([], [])})
    recs = recommend_late(conn, 1, "m", skills="coverage")
    assert [r.offer_id for r in recs] == [2, 1]
    assert all(set(r.breakdown) == {"title"} and r.skills is None for r in recs)


def test_unknown_skill_mode_is_rejected():
    with pytest.raises(ValueError):
        recommend_late(FakeConn([], [], {}), 1, "m", skills="jaccard")
