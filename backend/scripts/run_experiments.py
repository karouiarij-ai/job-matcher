"""Run the ranking experiments and export their results for the report.

Usage (from the backend folder):
    python -m scripts.run_experiments rank                 # every system with embeddings
    python -m scripts.run_experiments rank --systems tfidf early:main
    python -m scripts.run_experiments evaluate
    python -m scripts.run_experiments evaluate --n-boot 2000   # quicker, for a first look
    python -m scripts.run_experiments rank --iteration2    # the normalized systems of iteration 2
    python -m scripts.run_experiments evaluate-it2
    python -m scripts.run_experiments fuse                 # RRF of existing runs (step I3)
    python -m scripts.run_experiments evaluate-it2 --step rrf
    python -m scripts.run_experiments rank --hybrid        # late fusion + TF-IDF (step I4)
    python -m scripts.run_experiments evaluate-it2 --step hybrid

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

evaluate-it2  Scores the iteration 2 table (each late method of each model next
          to its normalized variant, '+norm') and tests the iteration 2
          family of planned comparisons (evaluation/experiments.py). Writes
          data/evaluation/results_it2.json, per_cv_it2.csv and
          report_assets/tables/tab_it2_results.tex, tab_it2_comparisons.tex.
          `evaluate` ignores the '+norm' runs, so the iteration 1 tables are
          reproduced unchanged. With --step rrf: the rank fusions of step I3
          and their family; files suffixed _rrf (results_it2_rrf.json,
          tab_it2_rrf_results.tex, ...).
          With --step hybrid: the hybrid systems of step I4 (one per weight of
          TF-IDF) and hybrid-loco:main, which ranks each CV with the weight that
          is best on the other CVs (written to runs/ with the weight chosen for
          each CV); files suffixed _hybrid.
fuse      Builds the Reciprocal Rank Fusion runs of step I3 (evaluation/fusion.py)
          from the existing run files, with no database: runs/rrf-*.json. Their
          ranking time is the sum of their sources' (the systems run one after
          the other; the fusion itself is negligible).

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

from evaluation.experiments import (HYBRID_LOCO, HYBRID_TABLE_SYSTEMS, MODELS, PRIMARY, RRF_SYSTEMS,
                                    RRF_TABLE_SYSTEMS, all_systems, hybrid_comparisons,
                                    hybrid_systems, loco_select,
                                    comparisons_table, evaluate_all, evaluate_iteration2,
                                    is_iteration1, iteration2_comparisons, iteration2_systems,
                                    iteration2_table_systems, results_table, rrf_comparisons,
                                    split_system, system_label, system_order)
from evaluation.metrics import metric_names

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "evaluation"
RUNS_DIR = EVAL_DIR / "runs"
TABLES_DIR = ROOT / "report_assets" / "tables"
QRELS_FILE = ROOT / "data" / "annotation" / "qrels.json"          # iteration 1 (v1.0)
QRELS_IT2_FILE = ROOT / "data" / "annotation" / "qrels_it2.json"  # iteration 2, once round 3 is frozen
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
    from scripts.annotation_kit import (check_catalog, embedded_models, load_pool, needs_tfidf,
                                        run_system)

    pool = load_pool()
    snapshot = pool["rounds"][0]["catalog"]
    cap = snapshot["max_offer_id"]
    if sum(map(bool, (args.systems, args.iteration2, args.hybrid))) > 1:
        raise SystemExit("give only one of --systems, --iteration2 and --hybrid")
    systems = (iteration2_systems() if args.iteration2 else hybrid_systems() if args.hybrid
               else args.systems or all_systems())
    with psycopg.connect(settings.database_url) as conn:
        check_catalog(conn, snapshot)
        cands = [(pool["cvs"][k]["candidate_id"], k) for k in sorted(pool["cvs"])]
        index = build_tfidf_index(conn, cap) if needs_tfidf(systems) else None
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
    return sorted(systems, key=system_order)


def write_per_cv(path: Path, per_cv: dict, sectors: dict[str, str], latency: dict,
                 order: list[str] | None = None) -> None:
    names = metric_names() + ["judged@10"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["system", "cv_key", "sector", "ranking_ms"] + names)
        for system in order or ordered(per_cv):
            for cv, scores in per_cv[system].items():
                w.writerow([system, cv, sectors.get(cv, ""), latency[system].get(cv, "")]
                           + [f"{scores[m]:.4f}" for m in names])


def cmd_evaluate(args) -> None:
    from scripts.cv_stats import SECTORS_CSV, load_sectors

    if not QRELS_FILE.exists():
        raise SystemExit("No qrels.json: run `python -m scripts.annotation_kit freeze` first.")
    qrels_doc = read_json(QRELS_FILE)
    runs = {s: d for s, d in load_runs(qrels_doc["kit_id"]).items() if is_iteration1(s)}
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


# ---------------------------------------------------------------- evaluate-it2
STEPS = {
    # step: (systems to rank first, table, family, file suffix, caption, how to produce them)
    "norm": (iteration2_systems, iteration2_table_systems, iteration2_comparisons, "",
             "Iteration 2: late fusion with and without per-CV normalization",
             "python -m scripts.run_experiments rank --iteration2"),
    "rrf": (lambda: list(RRF_SYSTEMS), lambda: list(RRF_TABLE_SYSTEMS), rrf_comparisons, "_rrf",
            "Iteration 2: Reciprocal Rank Fusion against its sources",
            "python -m scripts.run_experiments fuse"),
    "hybrid": (hybrid_systems, lambda: list(HYBRID_TABLE_SYSTEMS), hybrid_comparisons, "_hybrid",
               "Iteration 2: late fusion with TF-IDF as a fourth field",
               "python -m scripts.run_experiments rank --hybrid"),
}


def build_loco_run(runs: dict, qrels_doc: dict) -> dict | None:
    """Write runs/hybrid-loco__main.json: each CV ranked with the TF-IDF weight that is
    best (NDCG@10) on the other CVs. Depends on the ground truth, which it records."""
    sources = hybrid_systems()
    if any(s not in runs for s in sources):
        return None
    combined, chosen = loco_select({s: runs[s]["runs"] for s in sources}, qrels_doc["qrels"])
    data = {
        "format": "jobmatcher-run/1", "system": HYBRID_LOCO,
        "depth": min(runs[s]["depth"] for s in sources),
        "catalog": runs[sources[0]]["catalog"], "kit_id": runs[sources[0]]["kit_id"],
        "selection": {"method": "leave-one-CV-out", "metric": PRIMARY, "among": sources,
                      "qrels_frozen_at": qrels_doc.get("frozen_at"), "chosen": chosen},
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "ranking_ms": {cv: runs[chosen[cv]]["ranking_ms"][cv] for cv in combined},
        "runs": combined,
    }
    write_text(run_file(HYBRID_LOCO), json.dumps(data, indent=1))
    counts = {s: sum(c == s for c in chosen.values()) for s in sources}
    print("Leave-one-CV-out weight of TF-IDF, number of CVs: "
          + ", ".join(f"{s.split(':')[0]} {n}" for s, n in counts.items()))
    return data


def unjudged_warning(system: str, judged: float) -> str | None:
    if judged >= 1 - 1e-9:
        return None
    return (f"WARNING {system}: {100 * (1 - judged):.1f}% of its top 10 is unjudged; "
            "its scores are lower bounds.")


def cmd_evaluate_it2(args) -> None:
    from scripts.cv_stats import SECTORS_CSV, load_sectors

    new_systems, table_of, family_of, suffix, caption, how = STEPS[args.step]
    qrels_file = QRELS_IT2_FILE if QRELS_IT2_FILE.exists() else QRELS_FILE
    if not qrels_file.exists():
        raise SystemExit("No qrels.json: run `python -m scripts.annotation_kit freeze` first.")
    qrels_doc = read_json(qrels_file)
    print(f"Ground truth: {shown(qrels_file)} (frozen {qrels_doc.get('frozen_at')})")
    runs = load_runs(qrels_doc["kit_id"])
    if args.step == "hybrid":
        loco = build_loco_run(runs, qrels_doc)
        if loco:
            runs[HYBRID_LOCO] = loco
    missing = [s for s in new_systems() if s not in runs]
    if missing:
        print(f"Not produced yet ({len(missing)}): {', '.join(missing)}\n  run `{how}`")
    result = evaluate_iteration2({s: d["runs"] for s, d in runs.items()}, qrels_doc["qrels"],
                                 n_boot=args.n_boot, table=table_of(), family_of=family_of)
    systems, summary = result["systems"], result["summary"]
    latency = {s: runs[s]["ranking_ms"] for s in systems}
    width = max(26, max(map(len, systems)) + 2)

    print(f"{len(result['cvs'])} CVs evaluated"
          + (f"; left out (no relevant offer): {', '.join(result['excluded'])}" if result["excluded"] else ""))
    print(f"\n{'system':<{width}}" + "".join(f"{m:>9}" for m in metric_names()) + f"{'judged':>8}{'ms':>7}")
    for s in systems:
        m = summary[s]["mean"]
        print(f"{s:<{width}}" + "".join(f"{m[k]:>9.3f}" for k in metric_names())
              + f"{summary[s]['judged'][10]:>8.3f}{statistics.median(latency[s].values()):>7.0f}")
    print(f"\nPlanned comparisons ({args.step}) on {PRIMARY} (Holm over {len(result['comparisons'])} tests):")
    for r in result["comparisons"]:
        print(f"  {'*' if r['significant'] else ' '} {r['question']:<58} "
              f"diff {r['mean_diff']:+.3f} [{r['lo']:+.3f}, {r['hi']:+.3f}]  r {r['r']:+.2f}  "
              f"p {r['p']:.4f}  p_holm {r['p_holm']:.4f}  ({r['n_nonzero']}/{r['n']} CVs differ)")
    for s in systems:
        warning = unjudged_warning(s, summary[s]["judged"][10])
        if warning:
            print(warning)

    files = {"results": EVAL_DIR / f"results_it2{suffix}.json",
             "per_cv": EVAL_DIR / f"per_cv_it2{suffix}.csv",
             "table": TABLES_DIR / f"tab_it2{suffix}_results.tex",
             "comparisons": TABLES_DIR / f"tab_it2{suffix}_comparisons.tex"}
    write_text(files["results"], json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"), "step": args.step,
        "qrels_file": qrels_file.name, "qrels_frozen_at": qrels_doc.get("frozen_at"), "kit_id": qrels_doc["kit_id"],
        "n_boot": args.n_boot, "primary": PRIMARY, "cvs": result["cvs"],
        "excluded": result["excluded"],
        "summary": {s: {**summary[s], "label": system_label(s),
                        "median_ranking_ms": statistics.median(latency[s].values())} for s in systems},
        "comparisons": result["comparisons"], "per_cv": result["per_cv"],
    }, indent=1))
    write_per_cv(files["per_cv"], result["per_cv"], load_sectors(SECTORS_CSV), latency, order=systems)
    n = len(result["cvs"])
    tag = "it2" + suffix.replace("_", "-")
    write_text(files["table"], results_table(
        summary, systems, label=f"tab:{tag}-results",
        caption=rf"{caption} ($n = {n}$ CVs; {PRIMARY} with its 95\% bootstrap interval)"))
    write_text(files["comparisons"], comparisons_table(
        result["comparisons"], label=f"tab:{tag}-comparisons",
        caption=rf"{caption.split(':')[0]}: planned comparisons on NDCG@10 (paired, over CVs)"))
    for path in files.values():
        print(f"Written: {shown(path)}")


# ---------------------------------------------------------------- fuse
def cmd_fuse(args) -> None:
    from evaluation.fusion import K, rrf_runs

    for system, sources in RRF_SYSTEMS.items():
        missing = [s for s in sources if not run_file(s).exists()]
        if missing:
            print(f"SKIP {system}: no run for {', '.join(missing)} (rank them first)")
            continue
        data = [read_json(run_file(s)) for s in sources]
        if len({d["kit_id"] for d in data}) != 1 or len({json.dumps(d["catalog"], sort_keys=True)
                                                          for d in data}) != 1:
            raise SystemExit(f"{system}: its sources were ranked for different pools or catalogues")
        depth = min(d["depth"] for d in data)
        fused = rrf_runs([d["runs"] for d in data], K, depth)
        ms = {cv: round(sum(d["ranking_ms"][cv] for d in data), 1) for cv in fused}
        write_text(run_file(system), json.dumps({
            "format": "jobmatcher-run/1", "system": system, "depth": depth,
            "catalog": data[0]["catalog"], "kit_id": data[0]["kit_id"],
            "fusion": {"method": "rrf", "k": K, "sources": list(sources)},
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "ranking_ms": ms, "runs": fused,
        }, indent=1))
        print(f"{system:<20} RRF (k = {K}) of {', '.join(sources)}: {len(fused)} CVs, "
              f"median {statistics.median(ms.values()):.0f} ms per CV -> {shown(run_file(system))}")


def main() -> None:
    from evaluation.stats import N_BOOT

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("rank", help="rank the frozen catalogue with every system")
    p.add_argument("--systems", nargs="+", help="default: every system (tfidf and 5 methods x 4 models)")
    p.add_argument("--iteration2", action="store_true",
                   help="rank the normalized systems of iteration 2 (4 methods x 4 models)")
    p.add_argument("--hybrid", action="store_true",
                   help="rank the hybrid systems of step I4 (late fusion + TF-IDF, 5 weights)")
    p.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    p = sub.add_parser("evaluate", help="score the iteration 1 runs and export the tables")
    p.add_argument("--n-boot", type=int, default=N_BOOT)
    p = sub.add_parser("evaluate-it2", help="score an iteration 2 table and its planned comparisons")
    p.add_argument("--step", choices=sorted(STEPS), default="norm",
                   help="norm: per-CV normalization (I2); rrf: rank fusion (I3); "
                        "hybrid: late fusion + TF-IDF (I4)")
    p.add_argument("--n-boot", type=int, default=N_BOOT)
    sub.add_parser("fuse", help="build the RRF runs of step I3 from the existing runs")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    {"rank": cmd_rank, "evaluate": cmd_evaluate, "evaluate-it2": cmd_evaluate_it2,
     "fuse": cmd_fuse}[args.command](args)


if __name__ == "__main__":
    main()
