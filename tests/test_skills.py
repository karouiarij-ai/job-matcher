import math

import numpy as np
import pytest

from ml.late_fusion import candidate_text, recommend_late, with_coverage
from ml.skill_pairs import DIFFERENT, EQUIVALENT
from ml.skills import (CandidateSkills, SkillHit, SkillMatch, SkillVectors, SkillWeights,
                       normalize_text, parse_vector, skill_key, unique_skills)
from scripts.calibrate_skill_threshold import best_threshold
from ml.skills import distinct_skills


def unit(*xs):
    v = np.array(xs, dtype=np.float32)
    return v / np.linalg.norm(v)


# Toy 3-d "embeddings": excel and microsoft excel point the same way,
# word is related to excel (cosine 0.45) but below any threshold used here, comptabilite is orthogonal.
VECTORS = SkillVectors(
    keys=["excel", "microsoft excel", "word", "comptabilite", "accounting"],
    matrix=np.vstack([unit(1, 0, 0), unit(1, 0.05, 0), unit(1, 2, 0),
                      unit(0, 0, 1), unit(0, 0.1, 1)]))


def names(hits):
    return [h.skill for h in hits]


# ---------------------------------------------------------------- normalization

def test_skill_key_normalizes_case_accents_spaces_and_bullets():
    assert skill_key("  Comptabilité  générale. ") == "comptabilite generale"
    assert skill_key("• Excel") == "excel"
    assert skill_key("C++") == "c++" and skill_key(None) == ""


def test_unique_skills_keeps_first_spelling_and_drops_empty_ones():
    assert unique_skills(["Excel", "excel ", "", "  ", "Comptabilité", "comptabilite"]) == \
        ["Excel", "Comptabilité"]


def test_normalize_text_keeps_tech_tokens_and_drops_punctuation():
    assert normalize_text("Tenue de la Comptabilité (générale) ; C++, Node.js!") == \
        "tenue de la comptabilite generale c++ node.js"


def test_parse_vector():
    assert parse_vector("[0.5,-1,2e-1]").tolist() == pytest.approx([0.5, -1, 0.2])


# ---------------------------------------------------------------- matching rules

def test_list_vector_and_missing_rules():
    cand = CandidateSkills(["Microsoft Excel", "Comptabilité"], VECTORS, threshold=0.9)
    match = cand.match(["excel", "Word", "comptabilité"], [])
    assert [(h.skill, h.via, h.cv_skill) for h in match.matched] == [
        ("excel", "vector", "Microsoft Excel"), ("comptabilité", "list", "Comptabilité")]
    assert match.matched[1].similarity == 1.0
    assert names(match.missing) == ["Word"]                 # similarity 0.49 < 0.9
    assert match.missing[0].cv_skill is None and match.missing[0].similarity == 0.0


def test_skills_mentioned_in_the_cv_text_are_matched():
    text = "Comptable\nTenue de la comptabilité générale et des déclarations fiscales."
    cand = CandidateSkills(["SAGE"], VECTORS, threshold=0.9, text=text)
    match = cand.match(["Comptabilité", "déclarations fiscales", "audit"], [])
    assert [(h.skill, h.via) for h in match.matched] == [("Comptabilité", "text"),
                                                         ("déclarations fiscales", "text")]
    assert names(match.missing) == ["audit"]


def test_text_mentions_need_whole_words_and_three_characters():
    cand = CandidateSkills([], VECTORS, threshold=0.9,
                           text="Javascript developer, R&D lab, C# and SQL Server")
    match = cand.match(["Java", "R", "C#", "SQL", "SQL Server", "Server"], [])
    assert names(match.matched) == ["SQL", "SQL Server", "Server"]
    assert names(match.missing) == ["Java", "R", "C#"]     # Java only inside Javascript


def test_the_list_takes_precedence_over_the_text():
    cand = CandidateSkills(["Excel"], VECTORS, threshold=0.9, text="Excel avancé")
    assert cand.match(["excel"], []).matched[0].via == "list"


def test_skills_without_embedding_match_only_by_list_or_text():
    cand = CandidateSkills(["Sage", "Excel"], VECTORS, threshold=0.5, text="logiciel Ciel")
    match = cand.match(["sage", "Ciel Compta", "Ciel"], [])
    assert [(h.skill, h.via) for h in match.matched] == [("sage", "list"), ("Ciel", "text")]
    assert names(match.missing) == ["Ciel Compta"]


def test_required_wins_over_nice_to_have():
    cand = CandidateSkills(["Excel"], VECTORS, threshold=0.9)
    match = cand.match(["Comptabilité"], ["excel", "Comptabilité", "accounting"])
    assert names(match.missing) == ["Comptabilité"] and match.matched == []
    assert names(match.matched_nice) == ["excel"]
    assert names(match.missing_nice) == ["accounting"]


# ---------------------------------------------------------------- weights and coverage

def test_idf_weights_favor_rare_skills_and_average_one():
    lists = [["Communication", "Excel"], ["communication", "Sage"], ["Communication"],
             ["Communication", "Excel"]]
    w = SkillWeights(lists)
    assert w("Sage") > w("Excel") > w("communication")
    occurrences = [s for lst in lists for s in lst]
    assert sum(w(s) for s in occurrences) / len(occurrences) == pytest.approx(1.0)
    assert w("Kubernetes") == pytest.approx((math.log(5) + 1) / w.scale)   # unseen: df = 0
    assert w("Kubernetes") >= w("Sage")


def test_coverage_is_smoothed_toward_one_half():
    def cov(matched, total):
        hits = [SkillHit(f"s{i}", True, 1.0, "list" if i < matched else None) for i in range(total)]
        return SkillMatch(hits).coverage
    assert cov(0, 0) == 0.5                                  # no skill: neutral
    assert cov(1, 1) == pytest.approx(2 / 3)                 # one out of one is weak evidence
    assert cov(8, 10) == pytest.approx(9 / 12)
    assert cov(8, 10) > cov(1, 1) and cov(0, 1) == pytest.approx(1 / 3)


def test_coverage_uses_weights_and_halves_nice_to_have():
    weights = SkillWeights([["communication"]] * 9 + [["sage"]])
    cand = CandidateSkills(["Sage"], VECTORS, threshold=0.9, weights=weights)
    rare_matched = cand.match(["Sage", "Communication"], [])
    cand2 = CandidateSkills(["Communication"], VECTORS, threshold=0.9, weights=weights)
    common_matched = cand2.match(["Sage", "Communication"], [])
    assert rare_matched.coverage > 0.5 > common_matched.coverage
    nice = cand.match([], ["Sage"])
    assert nice.matched_nice[0].weight == pytest.approx(weights("Sage") / 2)


# ---------------------------------------------------------------- calibration and loading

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


def test_candidate_text_joins_title_summary_and_experience():
    assert candidate_text({"title": "Comptable", "summary": None, "experience_text": "Sage",
                           "skills": ["x"]}) == "Comptable\nSage"
    assert candidate_text(None) == ""


# ---------------------------------------------------------------- late fusion with coverage

def test_with_coverage_gives_every_matched_offer_a_value():
    cand = CandidateSkills(["Excel"], VECTORS, threshold=0.9)
    matches = {1: cand.match(["excel", "word"], []), 2: cand.match([], [])}
    rows = [(1, "skills", 0.7), (1, "title", 0.4), (2, "skills", 0.6), (2, "title", 0.5)]
    out = sorted(with_coverage(rows, matches))
    assert out == [(1, "skills", 0.5), (1, "title", 0.4), (2, "skills", 0.5), (2, "title", 0.5)]


class FakeConn:
    def __init__(self, rows, cv_skills, offer_skills, profile=None):
        self.rows, self.cv_skills, self.offer_skills = rows, cv_skills, offer_skills
        self.profile = profile or {}

    def execute(self, sql, params=None):
        if "AS similarity" in sql:
            return iter(self.rows)
        if "count(*) FROM skill_embeddings" in sql:
            return _Result([(len(VECTORS.keys),)])
        if "skill_key, embedding::text" in sql:
            return iter([(k, "[" + ",".join(map(str, v)) + "]")
                         for k, v in zip(VECTORS.keys, VECTORS.matrix)])
        if "count(*), max(id) FROM offers" in sql:
            return _Result([(len(self.offer_skills), max(self.offer_skills, default=0))])
        if "SELECT required_skills, nice_to_have_skills FROM offers" in sql:
            return iter(list(self.offer_skills.values()))
        if "SELECT skills, profile FROM candidates" in sql:
            return _Result([(self.cv_skills, self.profile)])
        if "required_skills" in sql:
            return iter([(oid, *self.offer_skills[oid]) for oid in params[0]])
        if "url" in sql:
            return iter([(oid, f"Offer {oid}", "Co", "Tunis", "CDI", "fr", f"u{oid}")
                         for oid in params[0]])
        raise AssertionError(sql)


class _Result(list):
    def fetchone(self):
        return self[0] if self else None


@pytest.fixture(autouse=True)
def fresh_caches(monkeypatch):
    from ml import late_fusion, skills
    late_fusion._skill_vectors.clear()
    late_fusion._skill_weights.clear()
    # the toy model "m" needs a threshold, like any real model
    monkeypatch.setitem(skills.THRESHOLDS, "m", 0.60)


def test_coverage_variant_ranks_by_covered_skills_and_explains_them():
    # Offer 1 has the higher skill-list cosine, offer 2 actually asks for the CV's skills.
    rows = [(1, "skills", 0.9), (1, "title", 0.5), (2, "skills", 0.4), (2, "title", 0.5)]
    offer_skills = {1: (["word"], []), 2: (["excel", "comptabilité"], [])}
    conn = FakeConn(rows, ["Excel", "Comptabilité"], offer_skills)
    weights = {"skills": 0.5, "title": 0.5, "description": 0.0}
    assert [r.offer_id for r in recommend_late(conn, 1, "m", weights=weights)] == [1, 2]
    recs = recommend_late(conn, 1, "m", weights=weights, skills="coverage")
    assert [r.offer_id for r in recs] == [2, 1]
    assert recs[0].breakdown["skills"].similarity > 0.5 > recs[1].breakdown["skills"].similarity
    assert names(recs[1].skills.missing) == ["word"]


def test_coverage_finds_skills_in_the_experience_text():
    rows = [(1, "title", 0.5), (2, "title", 0.5)]
    offer_skills = {1: (["comptabilité"], []), 2: (["audit"], [])}
    profile = {"title": "Comptable", "experience_text": "Tenue de la comptabilité générale"}
    conn = FakeConn(rows, ["SAGE"], offer_skills, profile)
    recs = recommend_late(conn, 1, "m", skills="coverage")
    assert [r.offer_id for r in recs] == [1, 2]
    assert recs[0].skills.matched[0].via == "text"


def test_coverage_for_a_candidate_without_skills_or_text_falls_back_to_other_fields():
    rows = [(1, "skills", 0.9), (1, "title", 0.3), (2, "title", 0.6)]
    conn = FakeConn(rows, [], {1: (["word"], []), 2: ([], [])})
    recs = recommend_late(conn, 1, "m", skills="coverage")
    assert [r.offer_id for r in recs] == [2, 1]
    assert all(set(r.breakdown) == {"title"} and r.skills is None for r in recs)


def test_unknown_skill_mode_is_rejected():
    with pytest.raises(ValueError):
        recommend_late(FakeConn([], [], {}), 1, "m", skills="jaccard")
