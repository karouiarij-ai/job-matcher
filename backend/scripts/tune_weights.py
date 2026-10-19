"""Learn the late-fusion field weights on the labeled pairs (leave-one-CV-out).

Usage (from the backend folder, after `run_experiments rank` and `evaluate`):
    python -m scripts.tune_weights                          # best late method, main model
    python -m scripts.tune_weights --method coverage+rules --model main
    python -m scripts.run_experiments evaluate              # again, to add the learned system

For every test CV, the per-field similarities, skill coverages and penalty
factors are computed once (ml.late_fusion.late_inputs, the application's own
code path), on the frozen catalogue and with the same hard filters as
`run_experiments rank`. Each of the 66 weight vectors of the grid then ranks
them with ml.late_fusion.rank_late, and evaluation/weights.py applies the
protocol: choice on all CVs, leave-one-CV-out choice, held-out NDCG@10.

Before tuning, the hand-set weights are ranked the same way and compared with
the run file of the method: identical rankings show that the inputs are
those of the evaluation.

Writes:
    data/evaluation/runs/<method>+tuned__<model>.json   held-out rankings, a run
                                                         like any other: `evaluate`
                                                         scores it and compares it
                                                         with the hand-set weights
    data/evaluation/weights_<method>__<model>.json      every number of the tuning
    report_assets/tables/tab_weights.tex
    report_assets/figures/fig_weights_grid.pdf          NDCG@10 over the grid
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from evaluation.experiments import METHODS, MODEL_LABELS, METHOD_LABELS, latex_escape
from evaluation.metrics import evaluate_cv, evaluated_cvs
from evaluation.weights import key, simplex_grid, tune
from ml.late_fusion import DEFAULT_WEIGHTS, FIELDS, RULE_PENALTIES, late_inputs, rank_late
from scripts.run_experiments import (DEFAULT_DEPTH, EVAL_DIR, QRELS_FILE, ROOT, TABLES_DIR,
                                     read_json, run_file, shown, write_text)

FIGURES_DIR = ROOT / "report_assets" / "figures"
LATE_METHODS = [m for m in METHODS if m != "early"]
FIELD_LABELS = {"skills": "Skills", "description": "Description", "title": "Title"}
# Sequential blue ramp, light (low NDCG) to dark (high NDCG).
RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
INK, MUTED = "#1f1f1f", "#5f5f5f"


def default_method(alias: str) -> str:
    """The best late-fusion method of the last evaluation, else coverage+rules."""
    results = read_json(EVAL_DIR / "results.json") if (EVAL_DIR / "results.json").exists() else None
    if results:
        late = {m: results["summary"][f"{m}:{alias}"]["mean"]["NDCG@10"]
                for m in LATE_METHODS if f"{m}:{alias}" in results["summary"]}
        if late:
            return max(late, key=late.get)
    return "coverage+rules"


def ndcg10(ranking: list[int], judged: dict) -> float:
    return evaluate_cv(ranking, judged, ks=(10,))["NDCG@10"]


# ---------------------------------------------------------------- outputs
def weights_table(out: dict, system_label: str) -> str:
    """Booktabs table: hand-set, best on all CVs (optimistic), learned (held out)."""
    f = FIELDS
    prior, best, fs = out["prior"], out["best_all"], out["fold_summary"]
    n = len(out["cvs"])

    def triple(w):
        return " & ".join(f"{w[x]:.1f}" for x in f)

    learned = " & ".join(rf"{fs['mean'][x]:.2f} {{\scriptsize$\pm${fs['sd'][x]:.2f}}}" for x in f)
    header = " & ".join(rf"\textbf{{{FIELD_LABELS[x]}}}" for x in f)
    lines = [
        r"\begin{table}[H]", r"  \centering", r"  \small",
        rf"  \caption{{Late-fusion weights: hand-set and learned ({latex_escape(system_label)}, "
        rf"$n = {n}$ CVs)}}",
        r"  \label{tab:weights}",
        r"  \begin{tabularx}{\textwidth}{@{}>{\raggedright\arraybackslash}Xcccc@{}}",
        r"    \toprule",
        rf"    \textbf{{Weights}} & {header} & \textbf{{NDCG@10}} \\",
        r"    \midrule",
        rf"    Hand-set (rank {prior['rank']} of {len(out['grid'])} on the grid) & {triple(prior['weights'])} & "
        rf"{prior['in_sample']:.3f} \\",
        rf"    Best on all CVs (in-sample, optimistic) & {triple(best['weights'])} & {best['in_sample']:.3f} \\",
        rf"    Learned, leave-one-CV-out (mean $\pm$ sd over folds) & {learned} & "
        rf"{out['held_out']['mean']:.3f} \\",
        r"    \bottomrule", r"  \end{tabularx}",
        rf"  \par\smallskip\raggedright\footnotesize The held-out NDCG@10 ranks each CV with weights "
        rf"chosen on the {n - 1} other CVs. The same weight vector ({fs['most_common'].replace('/', ' / ')}) "
        rf"was chosen in {fs['most_common_count']} of {fs['folds']} folds; {fs['distinct']} distinct "
        r"vectors were chosen in all.",
        r"\end{table}",
    ]
    return "\n".join(lines) + "\n"


def grid_figure(out: dict, path: Path) -> bool:
    """NDCG@10 of every weight vector, on the (skills, description) triangle."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LinearSegmentedColormap
        from matplotlib.patches import Rectangle
    except ImportError:
        print("matplotlib not installed: figure skipped")
        return False
    scores = out["in_sample"]
    values = list(scores.values())
    lo, hi = min(values), max(values)
    cmap = LinearSegmentedColormap.from_list("blue", RAMP)
    fig, ax = plt.subplots(figsize=(5.4, 4.6))
    step = 0.1
    for w in out["grid"]:
        v = scores[key(w)]
        t = 0 if hi == lo else (v - lo) / (hi - lo)
        ax.add_patch(Rectangle((w["skills"] - step / 2 + 0.004, w["description"] - step / 2 + 0.004),
                               step - 0.008, step - 0.008, facecolor=cmap(t), edgecolor="none"))
    marks = [(out["prior"]["weights"], "Hand-set", "o", "white", 80),
             (out["best_all"]["weights"], "Best on all CVs", "*", "white", 190)]
    for w, label, marker, face, size in marks:
        ax.scatter([w["skills"]], [w["description"]], s=size, marker=marker, facecolor=face,
                   edgecolor=INK, linewidth=1.2, zorder=3,
                   label=f"{label} {key(w).replace('/', ' / ')}: {scores[key(w)]:.3f}")
    legend = ax.legend(loc="upper right", fontsize=8, frameon=False, handletextpad=0.4,
                       title="Title weight = 1 \u2212 skills \u2212 description",
                       title_fontsize=8, alignment="right")
    legend.get_title().set_color(MUTED)
    for text in legend.get_texts():
        text.set_color(INK)
    ax.set_xlim(-0.06, 1.06)
    ax.set_ylim(-0.06, 1.06)
    ax.set_aspect("equal")
    ax.set_xlabel("Skills weight", color=INK)
    ax.set_ylabel("Description weight", color=INK)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(lo, hi))
    bar = fig.colorbar(sm, ax=ax, fraction=0.046, pad=0.04)
    bar.set_label("Mean NDCG@10 (all CVs)", color=INK, fontsize=9)
    bar.ax.tick_params(colors=MUTED, labelsize=8)
    bar.outline.set_visible(False)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return True


# ---------------------------------------------------------------- main
def main() -> None:
    import psycopg

    from app.config import settings
    from ml.embeddings import resolve_model
    from ml.recommend import Filters, candidate_languages
    from scripts.annotation_kit import check_catalog, load_pool

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--method", choices=LATE_METHODS,
                        help="late-fusion method to tune (default: the best one of the last evaluation)")
    parser.add_argument("--model", default="main", help="embedding model alias")
    parser.add_argument("--step", type=float, default=0.1, help="grid step (0.1: 66 weight vectors)")
    parser.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    method = args.method or default_method(args.model)
    base_system = f"{method}:{args.model}"
    tuned_system = f"{method}+tuned:{args.model}"
    skills = "coverage" if method.startswith("coverage") else "cosine"
    penalties = RULE_PENALTIES if method.endswith("+rules") else None

    if not QRELS_FILE.exists():
        raise SystemExit("No qrels.json: run `python -m scripts.annotation_kit freeze` first.")
    qrels_doc = read_json(QRELS_FILE)
    pool = load_pool()
    if qrels_doc["kit_id"] != pool["kit_id"]:
        raise SystemExit("qrels.json and pool.json belong to different pools")
    qrels = qrels_doc["qrels"]
    cvs, excluded = evaluated_cvs(qrels)
    snapshot = pool["rounds"][0]["catalog"]
    cap = snapshot["max_offer_id"]
    model_name = resolve_model(args.model)
    base_run = read_json(run_file(base_system)) if run_file(base_system).exists() else None

    print(f"Tuning {base_system}: {len(cvs)} CVs evaluated"
          + (f", {len(excluded)} left out ({', '.join(excluded)})" if excluded else ""))
    inputs, times = {}, {}
    with psycopg.connect(settings.database_url) as conn:
        check_catalog(conn, snapshot)
        for cv_key in sorted(pool["cvs"]):
            cid = pool["cvs"][cv_key]["candidate_id"]
            filters = Filters(languages=candidate_languages(conn, cid) or None, catalog_max_id=cap)
            t0 = time.perf_counter()
            rows, _, _, factors = late_inputs(conn, cid, model_name, filters, list(FIELDS),
                                              skills, penalties)
            inputs[cv_key] = (rows, factors)
            times[cv_key] = (time.perf_counter() - t0) * 1000

    def ranking(cv_key: str, weights: dict, k: int) -> list[int]:
        rows, factors = inputs[cv_key]
        return [oid for oid, _, _ in rank_late(rows, weights, k, None, factors)]

    # The hand-set weights must reproduce the evaluated run.
    if base_run:
        same = sum(ranking(cv, DEFAULT_WEIGHTS, base_run["depth"]) == base_run["runs"].get(cv)
                   for cv in inputs)
        print(f"Check: the hand-set weights reproduce {same}/{len(inputs)} rankings of "
              f"{shown(run_file(base_system))}")
        if same != len(inputs):
            print("WARNING: the inputs differ from the evaluated run; rank again before tuning.")
    else:
        print(f"WARNING: no run file for {base_system}; the check against the evaluation is skipped.")

    grid = simplex_grid(args.step)
    t0 = time.perf_counter()
    table = {i: {cv: ndcg10(ranking(cv, w, 10), qrels[cv]) for cv in cvs} for i, w in enumerate(grid)}
    print(f"{len(grid)} weight vectors x {len(cvs)} CVs scored in {time.perf_counter() - t0:.1f} s")
    out = tune(grid, table, cvs)

    # Held-out rankings: each CV with the weights of its fold (left-out CVs: the weights on all CVs).
    used = {cv: out["folds"].get(cv, out["best_all"]["weights"]) for cv in inputs}
    runs, ms = {}, {}
    for cv in inputs:
        t0 = time.perf_counter()
        runs[cv] = ranking(cv, used[cv], args.depth)
        ms[cv] = round(times[cv] + (time.perf_counter() - t0) * 1000, 1)
    write_text(run_file(tuned_system), json.dumps({
        "format": "jobmatcher-run/1", "system": tuned_system, "depth": args.depth,
        "catalog": snapshot, "kit_id": pool["kit_id"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "ranking_ms": ms, "runs": runs, "weights": used,
    }, indent=1))

    label = f"{METHOD_LABELS.get(method, method)}, {MODEL_LABELS.get(args.model, args.model)}"
    write_text(EVAL_DIR / f"weights_{method}__{args.model}.json", json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "system": base_system, "label": label, "step": args.step,
        "qrels_frozen_at": qrels_doc.get("frozen_at"), "excluded": excluded,
        **out, "table": {key(grid[i]): table[i] for i in table},
    }, indent=1))
    write_text(TABLES_DIR / "tab_weights.tex", weights_table(out, label))
    figure = FIGURES_DIR / "fig_weights_grid.pdf"
    drew = grid_figure(out, figure)

    fs = out["fold_summary"]
    print(f"\nHand-set {key(out['prior']['weights'])}: NDCG@10 {out['prior']['in_sample']:.3f} "
          f"(rank {out['prior']['rank']} of {len(grid)})")
    print(f"Best on all CVs {key(out['best_all']['weights'])}: {out['best_all']['in_sample']:.3f} "
          "(in-sample, optimistic)")
    print(f"Learned, leave-one-CV-out: {out['held_out']['mean']:.3f} held out; "
          f"{fs['most_common']} chosen in {fs['most_common_count']}/{fs['folds']} folds, "
          f"{fs['distinct']} distinct vectors")
    print("  mean weights: " + ", ".join(f"{f} {fs['mean'][f]:.2f} (sd {fs['sd'][f]:.2f}, "
                                          f"{fs['min'][f]:g}-{fs['max'][f]:g})" for f in FIELDS))
    print("  top 5 on all CVs: " + ", ".join(f"{k} {v:.3f}" for k, v in list(out["in_sample"].items())[:5]))
    written = [run_file(tuned_system), EVAL_DIR / f"weights_{method}__{args.model}.json",
               TABLES_DIR / "tab_weights.tex"] + ([figure] if drew else [])
    for p in written:
        print(f"Written: {shown(p)}")
    print("\nNext: python -m scripts.run_experiments evaluate  (adds the learned system and its "
          "comparison with the hand-set weights)")


if __name__ == "__main__":
    main()
