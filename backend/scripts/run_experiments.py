"""Run the ranking experiments and export their results for the report.

Usage (from the backend folder):
    python -m scripts.run_experiments rank                 # every system with embeddings
    python -m scripts.run_experiments rank --systems tfidf early:main
    python -m scripts.run_experiments evaluate
    python -m scripts.run_experiments evaluate --n-boot 2000   # quicker, for a first look

rank      Ranks the frozen catalogue of the test collection (the pool's first
          round: offers up to its highest id, after checking they did not
          change) for every test-set CV, with each system, and writes
          data/evaluation/runs/<system>.json: the ranked offer ids (top 100 by
          default) and the ranking time of each CV. Systems whose model has no
          embeddings for the test CVs are skipped with a warning.
evaluate  Scores every run against data/annotation/qrels.json and writes:
          data/evaluation/results.json   summary, comparisons, per-CV scores
          data/evaluation/per_cv.csv     one row per system and CV, with the
                                         CV's sector, for the error analysis
          report_assets/tables/tab_results.tex       main results table
          report_assets/tables/tab_results_full.tex  every metric, for the appendix
          report_assets/tables/tab_comparisons.tex   planned comparisons
          It warns when a system's top 10 contains unjudged offers: its
          scores are then lower bounds (unjudged offers count as not relevant).

The hard filters are those of the pool: the languages the candidate can read.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from evaluation.experiments import (MODELS, PRIMARY, all_systems, comparisons_table,
                                    evaluate_all, results_table, split_system, system_label)
from evaluation.metrics import metric_names

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "evaluation"
RUNS_DIR = EVAL_DIR / "runs"
TABLES_DIR = ROOT / "report_assets" / "tables"
QRELS_FILE = ROOT / "data" / "annotation" / "qrels.json"
DEFAULT_DEPTH = 100


def run_file(system: str) -> Path:
    """File of a run; ':' is not allowed in Windows file names."""
    return RUNS_DIR / f"{system.replace(':', '__')}.json"


def shown(path: Path) -> str:
    """A path relative to the project when it is inside it, as printed in messages."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- rank
def cmd_rank(args) -> None:
    import psycopg

    from app.config import settings
    from ml.embeddings import resolve_model
    from ml.recommend import Filters, candidate_languages
    from ml.tfidf import build_tfidf_index
    from scripts.annotation_kit import check_catalog, embedded_models, load_pool, run_system

    pool = load_pool()
    snapshot = pool["rounds"][0]["catalog"]
    cap = snapshot["max_offer_id"]
    systems = args.systems or all_systems()
    with psycopg.connect(settings.database_url) as conn:
        check_catalog(conn, snapshot)
        cands = [(pool["cvs"][k]["candidate_id"], k) for k in sorted(pool["cvs"])]
        index = build_tfidf_index(conn, cap) if "tfidf" in systems else None
        filters = {cid: Filters(languages=candidate_languages(conn, cid) or None, catalog_max_id=cap)
                   for cid, _ in cands}
        have = {cid: embedded_models(conn, cid) for cid, _ in cands}
        for system in systems:
            _, model = split_system(system)
            if model and any(resolve_model(model) not in have[cid] for cid, _ in cands):
                missing = sum(resolve_model(model) not in have[cid] for cid, _ in cands)
                print(f"SKIP {system}: {missing} test CVs have no embeddings for {model}")
                continue
            ranked, times = {}, {}
            for cid, cv_key in cands:
                t0 = time.perf_counter()
                ranked[cv_key] = run_system(conn, system, cid, args.depth, filters[cid], index)
                times[cv_key] = round((time.perf_counter() - t0) * 1000, 1)
            write_text(run_file(system), json.dumps({
                "format": "jobmatcher-run/1", "system": system, "depth": args.depth,
                "catalog": snapshot, "kit_id": pool["kit_id"],
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "ranking_ms": times, "runs": ranked,
            }, indent=1))
            print(f"{system:<24} {len(ranked)} CVs, median {statistics.median(times.values()):.0f} ms "
                  f"per CV -> {shown(run_file(system))}")


# ---------------------------------------------------------------- evaluate
def load_runs(kit_id: str) -> dict[str, dict]:
    runs = {}
    for path in sorted(RUNS_DIR.glob("*.json")):
        data = read_json(path)
        if data.get("kit_id") != kit_id:
            print(f"SKIP {path.name}: ranked for another pool ({data.get('kit_id')})")
            continue
        runs[data["system"]] = data
    return runs


def ordered(systems) -> list[str]:
    order = {s: i for i, s in enumerate(all_systems(MODELS))}
    return sorted(systems, key=lambda s: (order.get(s, len(order)), s))


def write_per_cv(path: Path, per_cv: dict, sectors: dict[str, str], latency: dict) -> None:
    names = metric_names() + ["judged@10"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["system", "cv_key", "sector", "ranking_ms"] + names)
        for system in ordered(per_cv):
            for cv, scores in per_cv[system].items():
                w.writerow([system, cv, sectors.get(cv, ""), latency[system].get(cv, "")]
                           + [f"{scores[m]:.4f}" for m in names])


def cmd_evaluate(args) -> None:
    from scripts.cv_stats import SECTORS_CSV, load_sectors

    if not QRELS_FILE.exists():
        raise SystemExit("No qrels.json: run `python -m scripts.annotation_kit freeze` first.")
    qrels_doc = read_json(QRELS_FILE)
    runs = load_runs(qrels_doc["kit_id"])
    if not runs:
        raise SystemExit("No run: run `python -m scripts.run_experiments rank` first.")
    result = evaluate_all({s: d["runs"] for s, d in runs.items()}, qrels_doc["qrels"],
                          n_boot=args.n_boot)
    systems = ordered(result["summary"])
    summary = result["summary"]
    latency = {s: runs[s]["ranking_ms"] for s in systems}

    # console
    print(f"{len(result['cvs'])} CVs evaluated"
          + (f"; left out (no relevant offer): {', '.join(result['excluded'])}" if result["excluded"] else ""))
    print(f"\n{'system':<24}" + "".join(f"{m:>9}" for m in metric_names()) + f"{'judged':>8}{'ms':>7}")
    for s in systems:
        m = summary[s]["mean"]
        print(f"{s:<24}" + "".join(f"{m[k]:>9.3f}" for k in metric_names())
              + f"{summary[s]['judged'][10]:>8.2f}{statistics.median(latency[s].values()):>7.0f}")
    print(f"\nBest method on the main model ({PRIMARY}): {result['best_method']}")
    print(f"\nPlanned comparisons on {PRIMARY} (Holm over {len(result['comparisons'])} tests):")
    for r in result["comparisons"]:
        print(f"  {'*' if r['significant'] else ' '} {r['question']:<52} "
              f"diff {r['mean_diff']:+.3f} [{r['lo']:+.3f}, {r['hi']:+.3f}]  r {r['r']:+.2f}  "
              f"p {r['p']:.4f}  p_holm {r['p_holm']:.4f}  ({r['n_nonzero']}/{r['n']} CVs differ)")
    partial = [s for s in systems if summary[s]["judged"][10] < 1 - 1e-9]
    for s in partial:
        print(f"WARNING {s}: {1 - summary[s]['judged'][10]:.0%} of its top 10 is unjudged; "
              "its scores are lower bounds. Pool it and annotate the new pairs.")

    # files
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    write_text(EVAL_DIR / "results.json", json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "qrels_frozen_at": qrels_doc.get("frozen_at"), "kit_id": qrels_doc["kit_id"],
        "n_boot": args.n_boot, "primary": PRIMARY, "cvs": result["cvs"],
        "excluded": result["excluded"], "best_method": result["best_method"],
        "summary": {s: {**summary[s], "label": system_label(s),
                        "median_ranking_ms": statistics.median(latency[s].values())} for s in systems},
        "comparisons": result["comparisons"], "per_cv": result["per_cv"],
    }, indent=1))
    write_per_cv(EVAL_DIR / "per_cv.csv", result["per_cv"], load_sectors(SECTORS_CSV), latency)
    n = len(result["cvs"])
    write_text(TABLES_DIR / "tab_results.tex", results_table(
        summary, systems, caption=rf"Ranking results on the test set ($n = {n}$ CVs; "
                                  rf"{PRIMARY} with its 95\% bootstrap interval)"))
    write_text(TABLES_DIR / "tab_results_full.tex", results_table(
        summary, systems, metrics=metric_names(), bold_best=False, compact=True,
        caption=rf"All ranking metrics on the test set ($n = {n}$ CVs)", label="tab:results-full"))
    write_text(TABLES_DIR / "tab_comparisons.tex", comparisons_table(result["comparisons"]))
    for path in [EVAL_DIR / "results.json", EVAL_DIR / "per_cv.csv"] + [
            TABLES_DIR / n for n in ("tab_results.tex", "tab_results_full.tex", "tab_comparisons.tex")]:
        print(f"Written: {shown(path)}")


def main() -> None:
    from evaluation.stats import N_BOOT

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("rank", help="rank the frozen catalogue with every system")
    p.add_argument("--systems", nargs="+", help="default: every system (tfidf and 5 methods x 4 models)")
    p.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    p = sub.add_parser("evaluate", help="score the runs and export the tables")
    p.add_argument("--n-boot", type=int, default=N_BOOT)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    {"rank": cmd_rank, "evaluate": cmd_evaluate}[args.command](args)


if __name__ == "__main__":
    main()
