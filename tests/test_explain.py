import json

import pytest

from app.explain import recommendation_out
from app.schemas import RecommendationsOut
from ml.candidate_store import embed_new_skills
from ml.late_fusion import FieldScore
from ml.recommend import Recommendation
from ml.rules import match_rules
from ml.skills import SkillHit, SkillMatch

PENALTIES = {"experience": 0.1, "education": 0.1}


def make_rec(**extra) -> Recommendation:
    return Recommendation(offer_id=5, title="Comptable", company="Co", city="Tunis",
                          contract_type="CDI", language="fr", url="u5", score=0.6, **extra)


def test_early_recommendation_has_no_explanation_by_default():
    out = recommendation_out(make_rec())
    assert out.score == 0.6
    assert out.breakdown is None and out.skills is None and out.requirements is None


def test_late_recommendation_with_breakdown_skills_and_penalties():
    rules = match_rules(14.2, 3, "Entre 2 et 5 ans", "Bac + 3")
    skills = SkillMatch([SkillHit("Sage", True, 1.0, "list", "Sage", 1.0),
                         SkillHit("comptabilité", True, 1.0, "text", None, 1.0),
                         SkillHit("SAP", True, 1.0),
                         SkillHit("Excel", False, 0.5, "vector", "MS Excel", 0.8)])
    rec = make_rec(breakdown={"title": FieldScore(0.8, 0.2), "description": FieldScore(0.6, 0.3),
                              "skills": FieldScore(0.7, 0.5)},              # any input order
                   skills=skills, rules=rules, base_score=0.69)
    out = recommendation_out(rec, PENALTIES)

    assert [f.field for f in out.breakdown] == ["skills", "description", "title"]
    assert out.breakdown[0].contribution == pytest.approx(0.35)
    assert [s.skill for s in out.skills.matched] == ["Sage", "comptabilité"]
    assert out.skills.matched[1].via == "text" and out.skills.matched[1].cv_skill is None
    assert [s.skill for s in out.skills.missing] == ["SAP"]
    assert out.skills.matched_nice[0].cv_skill == "MS Excel" and out.skills.missing_nice == []
    assert out.skills.coverage == pytest.approx(skills.coverage)

    exp, edu = out.requirements.experience, out.requirements.education
    assert (exp.min_years, exp.max_years, exp.candidate_years) == (2, 5, 14.2)
    assert exp.penalty == pytest.approx(0.1 * (1 - rules.experience))
    assert (edu.candidate_level, edu.required_level, edu.fit) == ("Bac", "Bac+3", 0.25)
    assert edu.penalty == pytest.approx(0.075)
    assert out.base_score == 0.69


def test_rules_that_only_explain_have_no_penalty_and_open_ranges_have_no_max():
    rec = make_rec(rules=match_rules(12.0, None, "Plus que 10 ans", "Bac + 5"))
    out = recommendation_out(rec)                      # early fusion: no penalties applied
    assert out.requirements.experience.max_years is None
    assert out.requirements.experience.penalty == 0.0
    assert out.requirements.education is None          # candidate level unknown


def test_response_is_valid_json():
    rec = make_rec(rules=match_rules(1.0, 6, "Plus que 10 ans", "Bac + 5"),
                   skills=SkillMatch([]))
    body = RecommendationsOut(candidate_id=1, model="m", fusion="late", skills_mode="coverage",
                              weights={"skills": 0.5, "description": 0.3, "title": 0.2},
                              penalties=PENALTIES, k=10,
                              filters={"languages": ["fr"], "cities": [], "contract_types": [],
                                       "min_score": None},
                              items=[recommendation_out(rec, PENALTIES)])
    data = json.loads(body.model_dump_json())
    assert data["items"][0]["requirements"]["experience"]["max_years"] is None
    assert data["items"][0]["skills"]["coverage"] == pytest.approx(0.5)   # no skill: neutral


# ---------------------------------------------------------------- skill embeddings

class SkillConn:
    """Answers the 'already embedded' query and records the inserted rows."""

    def __init__(self, embedded_keys):
        self.embedded = set(embedded_keys)
        self.inserted = []

    def execute(self, sql, params=None):
        assert "FROM skill_embeddings" in sql
        return iter([(k,) for k in params[1] if k in self.embedded])

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def executemany(self, sql, rows):
        self.inserted.extend(rows)


def test_embed_new_skills_embeds_only_missing_keys(monkeypatch):
    import numpy as np

    import ml.candidate_store as store
    calls = []

    def fake_embed(model, texts, prefix=""):
        calls.append(list(texts))
        return np.ones((len(texts), 3), np.float32), [1] * len(texts)

    monkeypatch.setattr(store, "embed_texts", fake_embed)
    conn = SkillConn({"excel"})
    n = embed_new_skills(conn, None, "m", ["Excel", "Sage", "sage", " Comptabilité ", ""])
    assert n == 2
    assert calls == [["Sage", "Comptabilité"]]
    assert [(model, text) for model, _, text, _ in conn.inserted] == [("m", "Sage"), ("m", "Comptabilité")]
    assert embed_new_skills(SkillConn(set()), None, "m", []) == 0


# ---------------------------------------------------------------- endpoint helper

def test_attach_explanations_fills_only_what_the_ranking_did_not_explain(monkeypatch):
    import app.routers.candidates as router

    asked = {}

    def fake_skills(conn, cid, model, offer_ids):
        asked["skills"] = offer_ids
        return {oid: SkillMatch([]) for oid in offer_ids}

    def fake_rules(conn, cid, offer_ids):
        asked["rules"] = offer_ids
        return {oid: match_rules(2.0, 6, "Entre 1 et 2 ans", "Bac") for oid in offer_ids}

    monkeypatch.setattr(router, "match_offer_skills", fake_skills)
    monkeypatch.setattr(router, "match_offer_rules", fake_rules)
    explained = make_rec(skills=SkillMatch([SkillHit("Sage", True, 1.0)]),
                         rules=match_rules(1.0, 3, "Entre 2 et 5 ans", "Bac + 3"))
    bare = make_rec()
    bare.offer_id = 6
    router.attach_explanations(None, 7, "m", [explained, bare])
    assert asked == {"skills": [6], "rules": [6]}
    assert explained.skills.hits[0].skill == "Sage"            # kept, not recomputed
    assert explained.rules.required_level == 6
    assert bare.skills is not None and bare.rules.required_level == 3
