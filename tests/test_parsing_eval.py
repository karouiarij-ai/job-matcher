from collections import Counter
from pathlib import Path

import pytest

from evaluation.kit import render_tool
from evaluation.parsing_eval import (LABELS_FORMAT, build_kit, check_labels, field_counts,
                                     latex_per_cv, latex_summary, predicted_items, prf, score,
                                     select_sample, years_metrics, years_outcome)

ROOT = Path(__file__).resolve().parents[1]


def profile(skills, years=3.0, language="fr"):
    return {"title": "Comptable", "language": language, "skills": skills,
            "experiences": [{"title": "Comptable", "company": "Cabinet X"},
                            {"title": "Stagiaire", "company": None}],
            "education": ["Licence en comptabilité"], "languages": ["Arabe", "Français"],
            "years_of_experience": years}


def verdicts(items, codes):
    return [{"item": i, "verdict": c} for i, c in zip(items, codes)]


# ---------------------------------------------------------------- sample
def test_select_sample_covers_sectors_first_and_balances_languages():
    cvs = {}
    for i in range(6):
        cvs[f"it{i}"] = {"sector": "IT", "language": "fr" if i < 5 else "en"}
    for s in ("Health", "Finance", "Sales"):
        cvs[f"{s}0"] = {"sector": s, "language": "fr"}
    sample = select_sample(cvs, n=5, seed=1)
    assert len(sample) == 5
    assert {cvs[k]["sector"] for k in sample} == {"IT", "Health", "Finance", "Sales"}
    it = [k for k in sample if cvs[k]["sector"] == "IT"]
    assert "it5" in it                          # the only English CV is preferred in IT


def test_select_sample_is_reproducible_and_respects_include_exclude():
    cvs = {f"cv{i}": {"sector": "IT" if i % 2 else "Health", "language": "fr"} for i in range(10)}
    a = select_sample(cvs, n=4, seed=7, include=("cv3",), exclude=("cv0",))
    assert a == select_sample(cvs, n=4, seed=7, include=("cv3",), exclude=("cv0",))
    assert a[0] == "cv3" and "cv0" not in a and len(set(a)) == 4


def test_select_sample_stops_when_cvs_run_out():
    cvs = {"a": {"sector": "IT", "language": "fr"}, "b": {"sector": "HR", "language": "en"}}
    assert sorted(select_sample(cvs, n=10)) == ["a", "b"]


# ---------------------------------------------------------------- counts and metrics
def test_predicted_items_formats_experiences():
    p = predicted_items(profile(["Excel"]))
    assert p["experiences"] == ["Comptable — Cabinet X", "Stagiaire"]
    assert p["skills"] == ["Excel"]


def test_field_counts_drops_missed_items_already_found():
    entry = {"verdicts": verdicts(["Excel", "Dynamique", "Python", "MS Excel"],
                                  ["ok", "noise", "absent", "dup"]),
             "missed": ["Sage", "sage ", "EXCEL", "Fiscalité"]}
    c = field_counts(entry)
    assert c == Counter(ok=1, noise=1, absent=1, dup=1, missed=2)


def test_prf_strict_and_lenient():
    c = Counter(ok=6, noise=1, absent=1, dup=2, missed=2)
    strict, lenient = prf(c), prf(c, lenient=True)
    assert strict["precision"] == pytest.approx(0.6)
    assert lenient["precision"] == pytest.approx(0.75)
    assert strict["recall"] == pytest.approx(0.75)
    assert strict["f1"] == pytest.approx(2 * 0.6 * 0.75 / 1.35)


def test_prf_empty_and_zero_cases():
    assert prf(Counter(ok=0, noise=0, absent=0, dup=0, missed=0)) == \
        {"precision": None, "recall": None, "f1": None}
    zero = prf(Counter(ok=0, noise=2, absent=0, dup=0, missed=3))
    assert zero == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


def test_years_outcome_tolerance_and_unknowns():
    assert years_outcome(3.7, 3.3)["correct"]               # 0.4 year apart
    assert not years_outcome(3.7, 3.1)["correct"]
    assert years_outcome(3.5, 3.0)["correct"]               # exactly six months
    assert years_outcome(None, None)["both_unknown"]
    o = years_outcome(None, 2.0)
    assert not o["given"] and o["exists"] and o["abs_error"] is None


def test_years_metrics():
    m = years_metrics([years_outcome(3.7, 3.6), years_outcome(5.0, 2.0),
                       years_outcome(None, 1.0), years_outcome(None, None)])
    assert m["given"] == 2 and m["exists"] == 3 and m["correct"] == 1
    assert m["precision"] == pytest.approx(0.5)
    assert m["recall"] == pytest.approx(1 / 3)
    assert m["accuracy"] == pytest.approx(0.5)              # 1 correct + 1 both unknown, of 4
    assert m["mae"] == pytest.approx((0.1 + 3.0) / 2)


# ---------------------------------------------------------------- kit and scoring
def make_kit():
    profiles = {"cv_a": profile(["Excel", "Dynamique", "Sage"], 3.7),
                "cv_b": profile(["Java", "Spring Boot", "SpringBoot", "Python"], None, "en")}
    meta = {"cv_a": {"sector": "Finance"}, "cv_b": {"sector": "IT"}}
    sections = {"cv_a": [{"name": "Compétences", "text": "Excel, Sage"}]}
    kit = build_kit(["cv_a", "cv_b"], profiles, meta, sections,
                    {"cv_a": [("2022-01", "2025-08")]}, kit_id="k1")
    return kit, {cv["cv_key"]: cv for cv in kit["cvs"]}


def make_labels(kit_cvs):
    a, b = kit_cvs["cv_a"]["predicted"], kit_cvs["cv_b"]["predicted"]
    return {"format": LABELS_FORMAT, "kit_id": "k1", "annotator": "arij", "cvs": {
        "cv_a": {"fields": {
            "skills": {"verdicts": verdicts(a["skills"], ["ok", "noise", "ok"]),
                       "missed": ["Fiscalité"], "done": True},
            "languages": {"verdicts": verdicts(a["languages"], ["ok", None]), "missed": [], "done": False}},
            "years": {"gold": 3.6, "unknown": False, "done": True}},
        "cv_b": {"fields": {
            "skills": {"verdicts": verdicts(b["skills"], ["ok", "ok", "dup", "absent"]),
                       "missed": ["Git", "Docker"], "done": True}},
            "years": {"gold": None, "unknown": True, "done": True}},
    }}


def test_build_kit_contents():
    kit, cvs = make_kit()
    assert kit["kit_id"] == "k1" and len(kit["cvs"]) == 2
    assert cvs["cv_a"]["periods"] == [("2022-01", "2025-08")]
    assert cvs["cv_b"]["sections"] == [] and cvs["cv_b"]["years"] is None
    assert cvs["cv_b"]["language"] == "en"


def test_check_labels_flags_mismatch_and_unjudged_done():
    kit, cvs = make_kit()
    labels = make_labels(cvs)
    assert check_labels(labels, cvs) == []
    labels["cvs"]["cv_a"]["fields"]["skills"]["verdicts"][0]["item"] = "Word"
    labels["cvs"]["cv_b"]["fields"]["skills"]["verdicts"][0]["verdict"] = None
    problems = check_labels(labels, cvs)
    assert any("cv_a/skills" in p and "differ" in p for p in problems)
    assert any("cv_b/skills" in p and "not judged" in p for p in problems)


def test_score_end_to_end():
    kit, cvs = make_kit()
    result = score(make_labels(cvs), cvs)
    sk = result["fields"]["skills"]
    assert sk["n_cvs"] == 2
    assert sk["counts"] == {"ok": 4, "noise": 1, "absent": 1, "dup": 1, "missed": 3}
    assert sk["micro"]["precision"] == pytest.approx(4 / 7)
    assert sk["micro_lenient"]["precision"] == pytest.approx(4 / 6)
    assert sk["micro"]["recall"] == pytest.approx(4 / 7)
    lo, hi = sk["ci"]["f1"]
    assert lo <= sk["micro"]["f1"] <= hi
    assert "languages" not in result["fields"]              # not marked done
    y = result["years"]
    assert y["n"] == 2 and y["correct"] == 1 and y["accuracy"] == 1.0
    assert set(result["skills_by_sector"]) == {"Finance", "IT"}
    assert result["error_types"]["skills/missed"] == 3
    assert {e["item"] for e in result["errors"] if e["error"] == "missed"} == {"Fiscalité", "Git", "Docker"}


def test_latex_tables_render():
    kit, cvs = make_kit()
    result = score(make_labels(cvs), cvs)
    summary = latex_summary(result)
    assert "\\label{tab:parsing-eval}" in summary and "Skills & 2 & 7 & 7" in summary
    assert "Years of experience" in summary
    per_cv = latex_per_cv(result, cvs)
    assert "\\label{tab:parsing-per-cv}" in per_cv and "Finance & FR" in per_cv
    assert per_cv.count("\\\\") >= 4


def test_tool_template_renders_with_kit():
    kit, _ = make_kit()
    template = (ROOT / "backend" / "evaluation" / "parsing_tool.html").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "parsing_annotation_guide.md").read_text(encoding="utf-8")
    page = render_tool(kit, guide, template)
    assert "__KIT_JSON__" not in page and "__GUIDE_HTML__" not in page
    assert '"kit_id": "k1"' in page and "jobmatcher-parsing-labels/1" in page


def test_score_keeps_zero_counts_for_latex():
    kit, cvs = make_kit()
    labels = make_labels(cvs)
    del labels["cvs"]["cv_b"]
    labels["cvs"]["cv_a"]["fields"]["skills"]["verdicts"] = verdicts(
        cvs["cv_a"]["predicted"]["skills"], ["ok", "ok", "ok"])
    result = score(labels, cvs)
    assert result["fields"]["skills"]["counts"]["absent"] == 0
    assert result["skills_by_sector"]["Finance"]["dup"] == 0
    assert "Skills & 1 & 3 & 4" in latex_summary(result)
    assert "Finance & FR & 3 & 3 & 1" in latex_per_cv(result, cvs)
