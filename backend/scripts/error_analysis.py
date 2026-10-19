"""Error analysis of the ranking experiments (evaluation chapter).

Usage (from the backend folder):
    python -m scripts.error_analysis sectors     # no database: per_cv.csv -> table
    python -m scripts.error_analysis scale       # database: field AUC, spread, penalties
    python -m scripts.error_analysis cases       # database: the failed CVs, offer by offer
    python -m scripts.error_analysis all         # the three, in this order

sectors  NDCG@10 per sector for five systems, from data/evaluation/per_cv.csv.
         Writes report_assets/tables/tab_sectors.tex.
scale    For each embedding model and every evaluated CV, on the frozen
         catalogue with the evaluation's hard filters (the inputs of late
         fusion, computed by ml.late_fusion.late_inputs as in tune_weights):
         - AUC of each field (full text, skills, description, title, and
           skill coverage) between relevant and non-relevant judged offers;
         - spread of each field over the eligible offers;
         - effective weight of each field (evaluation/error_analysis.py);
         - NDCG@10 of each field ranking alone;
         - penalty-to-spread ratio of the rules among the 50 best offers, and
           how many of the top 10 survive the penalties.
         Writes data/evaluation/error_analysis.json,
         report_assets/tables/tab_field_scale.tex, tab_penalty_scale.tex and
         report_assets/figures/fig_field_scale.pdf.
cases    For the CVs where the final configuration fails (NDCG@10 < 0.1 by
         default, or --cvs), the top 10 of three systems with each offer's
         label and field similarities, and where the relevant offers are in
         the final ranking. Writes data/evaluation/error_cases.md (titles of
         offers only: no CV content, so the file can be shared).
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from datetime import datetime

from evaluation.error_analysis import (NON_RELEVANT, RELEVANT, auc, effective_weights,
                                       field_table, fused_scores, judged_split, mean_or_none,
                                       penalty_ratio, rank_changes, SECTOR_SYSTEMS, sector_means,
                                       sector_table,
                                       single_field_ranking, spread)
from evaluation.experiments import MODEL_LABELS, MODELS
from evaluation.metrics import evaluate_cv, evaluated_cvs
from scripts.run_experiments import (EVAL_DIR, QRELS_FILE, ROOT, TABLES_DIR, read_json, run_file,
                                     shown, write_text)

FIGURES_DIR = ROOT / "report_assets" / "figures"
PER_CV = EVAL_DIR / "per_cv.csv"
OUT_JSON = EVAL_DIR / "error_analysis.json"
CASES_MD = EVAL_DIR / "error_cases.md"
FINAL = "late+rules:main"
CASE_SYSTEMS = ("late+rules:main", "late+rules:baseline", "late:e5")
SCALE_FIELDS = ("full", "skills", "description", "title", "coverage")
FIELD_NAMES = {"full": "Full text (early)", "skills": "Skills (cosine)", "description": "Description",
               "title": "Title", "coverage": "Skill coverage"}
BLUE, ORANGE, INK, MUTED, GRID = "#256abf", "#c4772e", "#1f1f1f", "#5f5f5f", "#e6e6e3"


def read_per_cv() -> list[dict]:
    if not PER_CV.exists():
        raise SystemExit(f"No {shown(PER_CV)}: run `python -m scripts.run_experiments evaluate` first.")
    with PER_CV.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- sectors
def cmd_sectors(args) -> None:
    rows = read_per_cv()
    means = sector_means(rows)
    results = read_json(EVAL_DIR / "results.json")
    overall = {s: results["summary"][s]["mean"]["NDCG@10"]
               for s, _ in SECTOR_SYSTEMS if s in results["summary"]}
    write_text(TABLES_DIR / "tab_sectors.tex", sector_table(means, overall))
    print(f"{'sector':<30} {'n':>2} " + " ".join(f"{s:>20}" for s in overall))
    for sector, m in sorted(means.items(), key=lambda t: -t[1]["n"]):
        print(f"{sector:<30} {m['n']:>2} " + " ".join(f"{m.get(s, float('nan')):>20.3f}" for s in overall))
    print(f"Written: {shown(TABLES_DIR / 'tab_sectors.tex')}")


# ---------------------------------------------------------------- scale
def collect(conn, pool: dict, qrels: dict, cvs: list[str], cap: int) -> dict:
    """Per model and CV: field values of every eligible offer, and penalty factors."""
    from ml.embeddings import resolve_model
    from ml.late_fusion import FIELDS, RULE_PENALTIES, late_inputs
    from ml.recommend import Filters, candidate_languages

    data = {}
    for alias in MODELS:
        model = resolve_model(alias)
        data[alias] = {}
        t0 = time.perf_counter()
        for cv in cvs:
            cid = pool["cvs"][cv]["candidate_id"]
            filters = Filters(languages=candidate_languages(conn, cid) or None, catalog_max_id=cap)
            rows, _, _, factors = late_inputs(conn, cid, model, filters, list(FIELDS) + ["full"],
                                              "cosine", RULE_PENALTIES)
            per_offer = field_table(rows)
            cov_rows, _, _, _ = late_inputs(conn, cid, model, filters, ["skills"], "coverage", None)
            for oid, field, value in cov_rows:
                if field == "skills" and int(oid) in per_offer:
                    per_offer[int(oid)]["coverage"] = float(value)
            data[alias][cv] = (per_offer, factors)
        print(f"  {alias}: inputs of {len(cvs)} CVs in {time.perf_counter() - t0:.0f} s", flush=True)
    return data


def analyse(data: dict, qrels: dict, cvs: list[str]) -> dict:
    from ml.late_fusion import DEFAULT_WEIGHTS

    out = {}
    cov_weights = {"coverage": DEFAULT_WEIGHTS["skills"], "description": DEFAULT_WEIGHTS["description"],
                   "title": DEFAULT_WEIGHTS["title"]}
    for alias, per_cv in data.items():
        fields = {f: {"auc": [], "sd": [], "p10": [], "p90": [], "median": [], "ndcg_alone": [],
                      "rel_mean": [], "non_mean": []} for f in SCALE_FIELDS}
        eff_late, eff_cov, pen, kept, by_cv = [], [], [], [], {}
        for cv in cvs:
            per_offer, factors = per_cv[cv]
            judged = qrels[cv]
            cv_out = {}
            for f in SCALE_FIELDS:
                values = [x[f] for x in per_offer.values() if f in x]
                if len(values) < 2:
                    continue
                s = spread(values)
                rel, non = judged_split(per_offer, judged, f)
                a = auc(rel, non)
                ranking = single_field_ranking(per_offer, f)
                nd = evaluate_cv(ranking, judged, ks=(10,))["NDCG@10"]
                for k, v in (("auc", a), ("sd", s["sd"]), ("p10", s["p10"]), ("p90", s["p90"]),
                             ("median", s["median"]), ("ndcg_alone", nd),
                             ("rel_mean", statistics.fmean(rel) if rel else None),
                             ("non_mean", statistics.fmean(non) if non else None)):
                    fields[f][k].append(v)
                cv_out[f] = {"auc": a, "sd": s["sd"], "ndcg_alone": nd}
            late_w = dict(DEFAULT_WEIGHTS)
            e1 = effective_weights(per_offer, late_w)
            e2 = effective_weights(per_offer, cov_weights)
            scores = fused_scores(per_offer, late_w)
            p = penalty_ratio(scores, factors)
            k = rank_changes(scores, factors)
            eff_late.append(e1)
            eff_cov.append(e2)
            pen.append(p)
            kept.append(k)
            cv_out.update(eff_late=e1, eff_coverage=e2, penalty=p, top10_kept=k)
            by_cv[cv] = cv_out
        out[alias] = {
            "fields": {f: {k: mean_or_none(v) for k, v in d.items()} for f, d in fields.items()},
            "eff_late": {f: mean_or_none(e[f] for e in eff_late) for f in DEFAULT_WEIGHTS},
            "eff_coverage": {f: mean_or_none(e[f] for e in eff_cov) for f in cov_weights},
            "penalty": {k: mean_or_none(p[k] for p in pen if p) for k in ("penalty", "spread", "ratio",
                                                                         "penalized_share")},
            "top10_kept": mean_or_none(kept),
            "per_cv": by_cv,
        }
    return out


def scale_tables(res: dict, summary: dict) -> tuple[str, str]:
    def f3(x):
        return "--" if x is None else f"{x:.3f}"

    def f2(x):
        return "--" if x is None else f"{x:.2f}"

    lines = [r"\begin{table}[H]", r"  \centering", r"  \small",
             r"  \caption{Informativeness and scale of each field, per model (means over the "
             r"evaluated CVs)}",
             r"  \label{tab:field-scale}",
             r"  \begin{tabular}{@{}lccccc@{}}", r"    \toprule",
             r"    \textbf{Field} & \textbf{AUC} & \textbf{P10--P90} & \textbf{SD} & "
             r"\textbf{Eff.\ weight} & \textbf{NDCG@10 alone} \\", r"    \midrule"]
    for i, (alias, r) in enumerate(res.items()):
        if i:
            lines.append(r"    \midrule")
        lines.append(rf"    \multicolumn{{6}}{{@{{}}l}}{{\textit{{{MODEL_LABELS.get(alias, alias)}}}}} \\")
        for f in SCALE_FIELDS:
            d = r["fields"][f]
            if d["sd"] is None:
                continue
            eff = r["eff_late"].get(f) if f in r["eff_late"] else (
                r["eff_coverage"].get("coverage") if f == "coverage" else None)
            lines.append(f"    \\quad {FIELD_NAMES[f]} & {f3(d['auc'])} & "
                         f"{f2(d['p10'])}--{f2(d['p90'])} & {f3(d['sd'])} & "
                         f"{f2(eff)} & {f3(d['ndcg_alone'])} \\\\")
    lines += [r"    \bottomrule", r"  \end{tabular}",
              r"  \par\smallskip\raggedright\footnotesize AUC: probability that a relevant judged offer "
              r"(label $\geq 2$) has a higher similarity than a non-relevant one (label 0); 0.5 is chance. "
              r"P10--P90 and SD: spread of the similarity over the eligible offers of a CV. Eff.\ weight: "
              r"$w_k \cdot \mathrm{SD}_k / \sum_j w_j \cdot \mathrm{SD}_j$ with the hand-set weights, for the "
              r"cosine variant (skills, description, title) and, for coverage, in the coverage variant.",
              r"\end{table}", ""]
    t1 = "\n".join(lines)

    lines = [r"\begin{table}[H]", r"  \centering", r"  \small",
             r"  \caption{Weight of the requirement penalties and of skill coverage relative to the "
             r"spread of the content scores}",
             r"  \label{tab:penalty-scale}",
             r"  \begin{tabular}{@{}lccccc@{}}", r"    \toprule",
             r"    \textbf{Model} & \textbf{Penalty} & \textbf{Top 10} & \textbf{$\Delta$} & "
             r"\textbf{Coverage} & \textbf{$\Delta$} \\",
             r"     & \textbf{/ spread} & \textbf{kept} & \textbf{rules} & \textbf{eff.\ weight} & "
             r"\textbf{coverage} \\",
             r"    \midrule"]
    for alias, r in res.items():
        nd = lambda s: summary.get(f"{s}:{alias}", {}).get("mean", {}).get("NDCG@10")
        d_rules = (nd("late+rules") - nd("late")) if nd("late+rules") is not None and nd("late") is not None else None
        d_cov = (nd("coverage") - nd("late")) if nd("coverage") is not None and nd("late") is not None else None
        sign = lambda x: "--" if x is None else f"${x:+.3f}$"
        kept = "--" if r["top10_kept"] is None else f"{r['top10_kept']:.1f}"
        lines.append(f"    {MODEL_LABELS.get(alias, alias)} & {f2(r['penalty']['ratio'])} & {kept} & "
                     f"{sign(d_rules)} & {f2(r['eff_coverage']['coverage'])} & {sign(d_cov)} \\\\")
    lines += [r"    \bottomrule", r"  \end{tabular}",
              r"  \par\smallskip\raggedright\footnotesize Penalty / spread: mean score removed by the rules "
              r"among the 50 best offers, divided by the standard deviation of their scores before the "
              r"penalties. Top 10 kept: offers of the top 10 still in it after the penalties (of 10). "
              r"$\Delta$: change in NDCG@10 when the rules are added to late fusion (cosine), and when the "
              r"skills cosine is replaced by coverage.",
              r"\end{table}", ""]
    return t1, "\n".join(lines)


def scale_figure(data: dict, qrels: dict, cvs: list[str], path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Patch
    except ImportError:
        print("matplotlib not installed: figure skipped")
        return False
    fields = ("skills", "description", "title")
    models = list(data)
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.6), sharey=True)
    for ax, f in zip(axes, fields):
        rel_all, non_all = [], []
        for alias in models:
            rel, non = [], []
            for cv in cvs:
                r, n = judged_split(data[alias][cv][0], qrels[cv], f)
                rel += r
                non += n
            rel_all.append(rel)
            non_all.append(non)
        pos = range(len(models))
        for values, offset, color in ((rel_all, -0.18, BLUE), (non_all, 0.18, ORANGE)):
            bp = ax.boxplot(values, positions=[p + offset for p in pos], widths=0.3, patch_artist=True,
                            showfliers=False, medianprops={"color": "white", "linewidth": 1.5},
                            whiskerprops={"color": MUTED}, capprops={"color": MUTED})
            for box in bp["boxes"]:
                box.set(facecolor=color, edgecolor=color)
        ax.set_xticks(list(pos))
        ax.set_xticklabels([{"main": "MiniLM\nL12", "baseline": "MiniLM\nL6 (EN)", "mpnet": "mpnet\nbase",
                             "e5": "E5\nbase"}.get(m, m) for m in models], fontsize=8, color=INK)
        ax.set_title(FIELD_NAMES[f], fontsize=10, color=INK)
        ax.grid(axis="y", color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=MUTED)
    axes[0].set_ylabel("Cosine similarity (judged offers)", color=INK)
    fig.legend(handles=[Patch(color=BLUE, label="Relevant (label 2-3)"),
                        Patch(color=ORANGE, label="Non-relevant (label 0)")],
               loc="upper center", ncol=2, frameon=False, fontsize=9, bbox_to_anchor=(0.5, 1.02))
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return True


def load_context():
    from scripts.annotation_kit import load_pool

    if not QRELS_FILE.exists():
        raise SystemExit("No qrels.json: run `python -m scripts.annotation_kit freeze` first.")
    qrels_doc = read_json(QRELS_FILE)
    pool = load_pool()
    if qrels_doc["kit_id"] != pool["kit_id"]:
        raise SystemExit("qrels.json and pool.json belong to different pools")
    qrels = qrels_doc["qrels"]
    cvs, excluded = evaluated_cvs(qrels)
    return pool, qrels, cvs, excluded


def cmd_scale(args) -> None:
    import psycopg

    from app.config import settings
    from scripts.annotation_kit import check_catalog

    pool, qrels, cvs, excluded = load_context()
    snapshot = pool["rounds"][0]["catalog"]
    print(f"Scale analysis on {len(cvs)} CVs, {len(MODELS)} models")
    with psycopg.connect(settings.database_url) as conn:
        check_catalog(conn, snapshot)
        data = collect(conn, pool, qrels, cvs, snapshot["max_offer_id"])
    res = analyse(data, qrels, cvs)
    summary = read_json(EVAL_DIR / "results.json")["summary"]
    t1, t2 = scale_tables(res, summary)
    write_text(TABLES_DIR / "tab_field_scale.tex", t1)
    write_text(TABLES_DIR / "tab_penalty_scale.tex", t2)
    fig = FIGURES_DIR / "fig_field_scale.pdf"
    drew = scale_figure(data, qrels, cvs, fig)
    doc = read_json(OUT_JSON) if OUT_JSON.exists() else {}
    doc.update(generated_at=datetime.now().isoformat(timespec="seconds"), cvs=cvs, excluded=excluded,
               relevant_from=RELEVANT, non_relevant_at=NON_RELEVANT, scale=res)
    write_text(OUT_JSON, json.dumps(doc, indent=1))

    for alias, r in res.items():
        print(f"\n{alias}")
        for f in SCALE_FIELDS:
            d = r["fields"][f]
            if d["sd"] is None:
                continue
            print(f"  {f:<12} AUC {d['auc']:.3f}  P10-P90 {d['p10']:.2f}-{d['p90']:.2f}  SD {d['sd']:.3f}  "
                  f"rel {d['rel_mean'] or 0:.3f} vs non {d['non_mean'] or 0:.3f}  alone {d['ndcg_alone']:.3f}")
        print("  eff. weights late: " + ", ".join(f"{k} {v:.2f}" for k, v in r["eff_late"].items()))
        print("  eff. weights coverage: " + ", ".join(f"{k} {v:.2f}" for k, v in r["eff_coverage"].items()))
        p = r["penalty"]
        print(f"  penalties: mean drop {p['penalty']:.4f}, spread {p['spread']:.4f}, ratio {p['ratio']:.2f}, "
              f"penalized {p['penalized_share']:.0%} of top 50, top 10 kept {r['top10_kept']:.1f}/10")
    written = [OUT_JSON, TABLES_DIR / "tab_field_scale.tex", TABLES_DIR / "tab_penalty_scale.tex"]
    for p in written + ([fig] if drew else []):
        print(f"Written: {shown(p)}")


# ---------------------------------------------------------------- cases
def cmd_cases(args) -> None:
    import psycopg

    from app.config import settings
    from ml.embeddings import resolve_model
    from ml.late_fusion import FIELDS, RULE_PENALTIES, late_inputs
    from ml.recommend import Filters, candidate_languages

    pool, qrels, cvs, _ = load_context()
    rows = read_per_cv()
    sectors = {r["cv_key"]: r["sector"] for r in rows}
    final = {r["cv_key"]: float(r["NDCG@10"]) for r in rows if r["system"] == FINAL}
    targets = args.cvs or sorted((cv for cv, v in final.items() if v < args.below), key=final.get)
    runs = {s: read_json(run_file(s))["runs"] for s in CASE_SYSTEMS if run_file(s).exists()}
    ndcg = {(r["system"], r["cv_key"]): float(r["NDCG@10"]) for r in rows}
    cap = pool["rounds"][0]["catalog"]["max_offer_id"]
    md = [f"# Error cases: {FINAL} (NDCG@10 < {args.below})" if not args.cvs else "# Error cases",
          "", f"Generated {datetime.now().isoformat(timespec='minutes')}. Labels: 3 very relevant, "
          "2 relevant, 1 marginal, 0 not relevant, '.' not judged. Field similarities of the "
          "multilingual MiniLM-L12 (skills / description / title); P: penalty factor.", ""]
    with psycopg.connect(settings.database_url) as conn:
        model = resolve_model("main")
        for cv in targets:
            cid = pool["cvs"][cv]["candidate_id"]
            filters = Filters(languages=candidate_languages(conn, cid) or None, catalog_max_id=cap)
            r_rows, _, _, factors = late_inputs(conn, cid, model, filters, list(FIELDS), "cosine",
                                                RULE_PENALTIES)
            per_offer = field_table(r_rows)
            prof = conn.execute("SELECT profile->>'title', jsonb_array_length(COALESCE(skills,'[]'::jsonb)), "
                                "years_of_experience FROM candidates WHERE id = %s", (cid,)).fetchone()
            ids = {int(o) for s in runs.values() for o in s.get(cv, [])[:10]}
            judged = {int(o): l for o, l in qrels[cv].items()}
            relevant = sorted((o for o, l in judged.items() if l >= RELEVANT), key=lambda o: -judged[o])
            ids |= set(relevant)
            titles = dict(conn.execute("SELECT id, title FROM offers WHERE id = ANY(%s)", (list(ids),)))

            def sims(o):
                f = per_offer.get(o, {})
                return " / ".join("--" if k not in f else f"{f[k]:.2f}" for k in FIELDS)

            md += [f"## {cv} · {sectors.get(cv, '?')}", "",
                   f"CV title: {prof[0] or '(none)'} · {prof[1]} skills · {prof[2]} years · "
                   + " · ".join(f"{s} {ndcg.get((s, cv), float('nan')):.3f}" for s in CASE_SYSTEMS), ""]
            for s in CASE_SYSTEMS:
                if cv not in runs.get(s, {}):
                    continue
                md += [f"**{s}**", "", "| # | Label | Offer | Skills / desc. / title | P |", "|---|---|---|---|---|"]
                for i, o in enumerate(runs[s][cv][:10], 1):
                    lab = judged.get(int(o), ".")
                    md.append(f"| {i} | {lab} | {str(titles.get(int(o), o))[:70]} | {sims(int(o))} | "
                              f"{factors.get(int(o), 1.0):.2f} |")
                md.append("")
            full = runs.get(FINAL, {}).get(cv, [])
            pos = {int(o): i for i, o in enumerate(full, 1)}
            md += ["**Relevant offers (label ≥ 2) and their rank in the final ranking (top 100)**", "",
                   "| Label | Rank | Offer | Skills / desc. / title | P |", "|---|---|---|---|---|"]
            for o in relevant[:15]:
                md.append(f"| {judged[o]} | {pos.get(o, '>100')} | {str(titles.get(o, o))[:70]} | {sims(o)} | "
                          f"{factors.get(o, 1.0):.2f} |")
            md.append("")
    write_text(CASES_MD, "\n".join(md) + "\n")
    print(f"{len(targets)} CVs: {', '.join(targets)}")
    print(f"Written: {shown(CASES_MD)}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sectors").set_defaults(func=cmd_sectors)
    sub.add_parser("scale").set_defaults(func=cmd_scale)
    c = sub.add_parser("cases")
    c.add_argument("--cvs", nargs="*", help="CVs to show (default: the final configuration's failures)")
    c.add_argument("--below", type=float, default=0.1)
    c.set_defaults(func=cmd_cases)
    a = sub.add_parser("all")
    a.add_argument("--cvs", nargs="*")
    a.add_argument("--below", type=float, default=0.1)
    a.set_defaults(func=lambda args: (cmd_sectors(args), cmd_scale(args), cmd_cases(args)))
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
