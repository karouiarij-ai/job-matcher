import json
import random

import pytest

from evaluation.experiments import (METHODS, all_systems, best_method, comparisons_table,
                                    evaluate_all, latex_escape, planned_comparisons,
                                    results_table, system_label)

pytest.importorskip("scipy.stats")


def test_system_list_and_labels():
    systems = all_systems()
    assert systems[0] == "tfidf" and len(systems) == 1 + 5 * 4
    assert system_label("tfidf") == "TF-IDF"
    assert system_label("coverage+rules:main") == \
        "Late fusion (coverage) + rules, Multilingual MiniLM-L12"


def test_best_method_prefers_the_simpler_method_on_ties():
    means = {f"{m}:main": {"NDCG@10": 0.5} for m in METHODS}
    assert best_method(means) == "early"
    means["coverage:main"]["NDCG@10"] = 0.6
    assert best_method(means) == "coverage"
    with pytest.raises(ValueError):
        best_method(means, model="e5")


def test_planned_family_drops_missing_systems_and_duplicates():
    two_models = all_systems(("main", "baseline"))
    family = planned_comparisons(two_models, best="early")
    pairs = [(a, b) for a, b, _ in family]
    assert len(pairs) == len(set(pairs))               # E4 early listed once, not twice
    assert ("early:main", "early:baseline") in pairs
    assert not any("mpnet" in a or "e5" in a for a, _ in pairs)   # not ranked yet
    full = planned_comparisons(all_systems(), best="coverage")
    assert ("coverage:e5", "coverage:main") in [(a, b) for a, b, _ in full]
    assert len(full) == 11


def test_latex_escape():
    assert latex_escape("R&D 50% a_b #1 $") == r"R\&D 50\% a\_b \#1 \$"


# ---------------------------------------------------------------- synthetic experiment
def collection(n_cvs=30, n_offers=40, seed=0):
    rng = random.Random(seed)
    qrels = {}
    for c in range(n_cvs):
        offers = rng.sample(range(1, 2000), n_offers)
        qrels[f"cv_{c:02d}"] = {str(o): rng.choices((0, 1, 2, 3), (60, 15, 13, 12))[0]
                                for o in offers}
    qrels["cv_none"] = {"5000": 0, "5001": 1}            # no relevant offer: left out
    return qrels


def noisy_run(qrels, noise, seed):
    """Rank by label plus noise: the smaller the noise, the better the system."""
    rng = random.Random(seed)
    return {cv: sorted(j, key=lambda o: -(j[o] + rng.gauss(0, noise))) for cv, j in qrels.items()}


@pytest.fixture(scope="module")
def experiment():
    qrels = collection()
    quality = {"tfidf": 3.0, "early:main": 1.2, "late:main": 1.0, "coverage:main": 0.6,
               "late+rules:main": 1.0, "coverage+rules:main": 0.6,
               "early:baseline": 2.0, "late:baseline": 1.8,
               "coverage:baseline": 1.5, "late+rules:baseline": 1.8, "coverage+rules:baseline": 1.5}
    runs = {s: noisy_run(qrels, q, i) for i, (s, q) in enumerate(quality.items())}
    return evaluate_all(runs, qrels, n_boot=1000)


def test_evaluation_uses_the_same_cvs_for_every_system(experiment):
    assert experiment["excluded"] == ["cv_none"] and len(experiment["cvs"]) == 30
    assert all(list(scores) == experiment["cvs"] for scores in experiment["per_cv"].values())


def test_evaluation_ranks_the_systems_by_their_quality(experiment):
    s = experiment["summary"]
    assert s["coverage:main"]["mean"]["NDCG@10"] > s["early:main"]["mean"]["NDCG@10"] \
        > s["tfidf"]["mean"]["NDCG@10"]
    lo, hi = s["early:main"]["ci"]["NDCG@10"]
    assert lo <= s["early:main"]["mean"]["NDCG@10"] <= hi
    assert s["tfidf"]["judged"][10] == 1.0
    assert experiment["best_method"] in ("coverage", "coverage+rules")


def test_comparisons_are_holm_corrected(experiment):
    comps = {(c["a"], c["b"]): c for c in experiment["comparisons"]}
    big = comps[("early:main", "tfidf")]
    assert big["mean_diff"] > 0 and big["significant"] and big["p_holm"] >= big["p"]
    assert all(c["p_holm"] >= c["p"] for c in comps.values())
    # rules change nothing in the synthetic data (same noise level): not significant
    assert not comps[("late+rules:main", "late:main")]["significant"]


def test_tables_have_one_row_per_system_and_bold_the_best(experiment):
    systems = list(experiment["summary"])
    tex = results_table(experiment["summary"], systems)
    rows = [l for l in tex.splitlines() if l.strip().endswith(r"\\") and "&" in l
            and r"\textbf{Method}" not in l]
    assert len(rows) == len(systems)
    assert tex.count(r"\textbf{") >= 1 + 5                # header cells + best of each metric
    assert r"\multicolumn{5}{@{}l}{\textit{Multilingual MiniLM-L12}}" in tex
    comp = comparisons_table(experiment["comparisons"])
    assert comp.count(r"\\") >= len(experiment["comparisons"]) + 1
    json.dumps(experiment)                                # results.json must be serialisable


# ---------------------------------------------------------------- learned weights

def test_learned_system_is_labeled_ordered_and_compared():
    from evaluation.experiments import planned_comparisons, system_label, system_order
    tuned = "coverage+rules+tuned:main"
    assert system_label(tuned) == "Late fusion (coverage) + rules, learned weights, Multilingual MiniLM-L12"
    systems = ["coverage+rules:baseline", tuned, "tfidf", "coverage+rules:main", "early:main"]
    assert sorted(systems, key=system_order) == [
        "tfidf", "early:main", "coverage+rules:main", tuned, "coverage+rules:baseline"]
    pairs = planned_comparisons(systems, "coverage+rules")
    assert (tuned, "coverage+rules:main", "E3: learned vs hand-set late-fusion weights") in pairs


def test_best_method_ignores_the_learned_system():
    from evaluation.experiments import best_method
    means = {"coverage:main": {"NDCG@10": 0.5}, "coverage+tuned:main": {"NDCG@10": 0.9}}
    assert best_method(means) == "coverage"


# ---------------------------------------------------------------- iteration 2
from evaluation.experiments import (FINAL_V1, ITERATION2_METHODS, evaluate_iteration2,  # noqa: E402
                                    iteration2_comparisons, iteration2_systems,
                                    iteration2_table_systems, method_label)


def test_iteration2_methods_are_kept_apart_from_iteration1():
    assert not set(ITERATION2_METHODS) & set(METHODS)
    assert all(s.split(":")[0].endswith("+norm") for s in iteration2_systems())
    assert not any(s.split(":")[0].endswith("+norm") for s in all_systems())
    assert len(iteration2_systems()) == 16


def test_normalized_methods_are_labeled():
    assert method_label("late+rules+norm", short=True) == "Late (cosine) + rules, normalized"


def test_iteration2_family_is_fixed_and_skips_missing_systems():
    full = iteration2_comparisons(iteration2_table_systems())
    assert len(full) == 5 and all(q.startswith("I2:") for _, _, q in full)
    assert ("late+rules+norm:main", FINAL_V1) in [(a, b) for a, b, _ in full]
    partial = iteration2_comparisons(["late+rules+norm:main", FINAL_V1])
    assert [(a, b) for a, b, _ in partial] == [("late+rules+norm:main", FINAL_V1)]


def test_evaluate_iteration2_scores_only_its_table():
    qrels = collection()
    runs = {s: noisy_run(qrels, 1.0, i) for i, s in enumerate(
        ["tfidf", "early:main", FINAL_V1, "late+rules+norm:main", "late+rules:e5",
         "late+rules+norm:e5"])}
    result = evaluate_iteration2(runs, qrels, n_boot=500)
    assert "early:main" not in result["summary"]
    assert result["systems"] == ["tfidf", FINAL_V1, "late+rules+norm:main",
                                 "late+rules:e5", "late+rules+norm:e5"]
    assert {(r["a"], r["b"]) for r in result["comparisons"]} == {
        ("late+rules+norm:main", FINAL_V1), ("late+rules+norm:e5", "late+rules:e5"),
        ("late+rules+norm:e5", FINAL_V1)}


# ---------------------------------------------------------------- iteration 2, step I3
from evaluation.experiments import (RRF_SYSTEMS, RRF_TABLE_SYSTEMS, is_iteration1,  # noqa: E402
                                    rrf_comparisons, system_label)


def test_iteration1_systems_exclude_every_iteration2_system():
    assert all(is_iteration1(s) for s in all_systems())
    assert is_iteration1("late+rules+tuned:main")
    assert not any(is_iteration1(s) for s in iteration2_systems())
    assert not any(is_iteration1(s) for s in RRF_SYSTEMS)


def test_rrf_systems_have_labels_and_iteration1_sources():
    for system, sources in RRF_SYSTEMS.items():
        assert system_label(system).startswith("RRF")
        assert all(is_iteration1(s) for s in sources)


def test_rrf_family_is_fixed():
    full = rrf_comparisons(list(RRF_TABLE_SYSTEMS))
    assert len(full) == 4 and all(q.startswith("I3:") for _, _, q in full)
    assert sum(b == FINAL_V1 for _, b, _ in full) == 3
    assert rrf_comparisons(["tfidf", FINAL_V1]) == []


def test_evaluate_iteration2_runs_the_rrf_step():
    qrels = collection()
    runs = {s: noisy_run(qrels, 1.0, i) for i, s in enumerate(RRF_TABLE_SYSTEMS)}
    runs["late+rules+norm:main"] = noisy_run(qrels, 1.0, 99)
    result = evaluate_iteration2(runs, qrels, n_boot=500, table=RRF_TABLE_SYSTEMS,
                                 family_of=rrf_comparisons)
    assert result["systems"] == list(RRF_TABLE_SYSTEMS)
    assert len(result["comparisons"]) == 4
