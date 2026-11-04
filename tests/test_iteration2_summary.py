import csv
import json

import pytest

from evaluation.experiments import FINAL_V1, HYBRID_LOCO

FIELDS = ["system", "cv_key", "sector", "ranking_ms", "NDCG@10", "MRR@10", "judged@10"]


def write_step(d, suffix, rows, comparisons, qrels_file="qrels_it2.json"):
    with (d / f"per_cv_it2{suffix}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)
    (d / f"results_it2{suffix}.json").write_text(json.dumps(
        {"qrels_file": qrels_file, "qrels_frozen_at": "t", "comparisons": comparisons}), encoding="utf-8")


def row(system, cv, sector, ndcg, ms=30, judged=1.0):
    return [system, cv, sector, ms, ndcg, ndcg, judged]


CVS = [("a", "IT"), ("b", "IT"), ("c", "Health"), ("d", "Health"), ("e", "Other")]


@pytest.fixture
def eval_dir(tmp_path):
    v1 = {"a": 0.5, "b": 0.5, "c": 0.5, "d": 0.5, "e": 0.5}
    hybrid = {"a": 0.8, "b": 0.7, "c": 0.45, "d": 0.5, "e": 0.0}     # Other (1 CV) drops, not tested
    rrf = {"a": 0.9, "b": 0.9, "c": 0.2, "d": 0.3, "e": 0.6}         # Health collapses
    base = [row(FINAL_V1, cv, sec, v1[cv]) for cv, sec in CVS] + \
           [row("tfidf", cv, sec, 0.4, ms=15) for cv, sec in CVS]
    win = {"b": FINAL_V1, "mean_diff": 0.1, "lo": 0.01, "hi": 0.2, "p": 0.01, "p_holm": 0.03,
           "significant": True, "question": "q"}
    write_step(tmp_path, "", base, [])
    write_step(tmp_path, "_rrf", base + [row("rrf-main+e5+tfidf", cv, s, rrf[cv], ms=140) for cv, s in CVS],
               [{**win, "a": "rrf-main+e5+tfidf"}])
    write_step(tmp_path, "_hybrid", base + [row(HYBRID_LOCO, cv, s, hybrid[cv]) for cv, s in CVS],
               [{**win, "a": HYBRID_LOCO}])
    return tmp_path


def test_rules_flag_a_collapsed_sector_but_not_a_single_cv_sector(eval_dir):
    from scripts.iteration2_summary import load_all, summarize

    summary = summarize(*load_all(eval_dir))
    hybrid, rrf = summary["systems"][HYBRID_LOCO], summary["systems"]["rrf-main+e5+tfidf"]
    assert (hybrid["better"], hybrid["equal"], hybrid["worse"]) == (2, 1, 2)
    assert hybrid["adoptable"] and hybrid["collapsed_sectors"] == []
    assert rrf["collapsed_sectors"] == ["Health"] and not rrf["adoptable"]
    assert summary["sectors"] == {"IT": 2, "Health": 2, "Other": 1}
    assert "rules" not in summary["systems"]["tfidf"]
    assert summary["systems"]["tfidf"]["sector_drop"]["IT"] == pytest.approx(0.1)


def test_tables_are_written_with_the_best_value_in_bold(eval_dir):
    from scripts.iteration2_summary import load_all, sectors_table, summarize, summary_table

    summary = summarize(*load_all(eval_dir))
    t = summary_table(summary)
    assert r"\label{tab:it2-summary}" in t and "0.030$^{*}$" in t and "2 / 1 / 2" in t
    s = sectors_table(summary)
    assert r"\label{tab:it2-sectors}" in s and r"\textbf{0.900}" in s


def test_steps_scored_on_different_ground_truths_are_refused(eval_dir):
    from scripts.iteration2_summary import load_all

    write_step(eval_dir, "_rrf", [row(FINAL_V1, "a", "IT", 0.5)], [], qrels_file="qrels.json")
    with pytest.raises(SystemExit):
        load_all(eval_dir)
