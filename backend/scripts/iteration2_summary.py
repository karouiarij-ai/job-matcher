"""Iteration 2, step I5: the candidates side by side, by sector, and the adoption rules.

Usage (from the backend folder, after the three `evaluate-it2` steps):
    python -m scripts.iteration2_summary

Reads the per-CV scores written by `run_experiments evaluate-it2` for the
three steps (data/evaluation/per_cv_it2*.csv, all scored on the same ground
truth, qrels_it2.json) and writes:

    report_assets/tables/tab_it2_summary.tex   the candidates: NDCG@10, MRR@10,
                                               CVs better / equal / worse than
                                               the final configuration of v1.0,
                                               ranking time
    report_assets/tables/tab_it2_sectors.tex   NDCG@10 of each candidate per sector
    data/evaluation/it2_summary.json           the same numbers and the rule checks

Adoption rules, fixed before the results of iteration 2 were seen. A
candidate replaces the final configuration of v1.0 only if:

    1. its NDCG@10 is higher, significantly after Holm correction within its
       step's planned family (read from results_it2_<step>.json);
    2. judged@10 >= 0.95 (its score is not a lower bound);
    3. no sector collapses: no sector with 2+ CVs loses more than
       SECTOR_COLLAPSE (0.10) of mean NDCG@10 against v1.0 (sectors of a
       single CV are shown but not tested: one CV is not a sector);
    4. it stays real-time: median ranking time <= MAX_MS (500 ms) per CV.

The per-sector numbers are descriptive: 1 to 9 CVs per sector are too few
for tests.
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

from evaluation.experiments import FINAL_V1, HYBRID_LOCO, latex_escape, signed, system_label
from scripts.cv_stats import SECTORS

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "evaluation"
TABLES_DIR = ROOT / "report_assets" / "tables"
STEP_FILES = {"norm": "", "rrf": "_rrf", "hybrid": "_hybrid"}

# The candidates compared, with the step whose planned family tests them against v1.0.
CANDIDATES = {
    "tfidf": None,
    FINAL_V1: None,
    "late:e5": None,
    "late+rules+norm:main": "norm",
    "late+rules+norm:e5": "norm",
    "rrf-main+e5+tfidf": "rrf",
    HYBRID_LOCO: "hybrid",
}
SHORT = {
    "tfidf": "TF-IDF",
    FINAL_V1: "Final v1.0 (late + rules)",
    "late:e5": "E5, late fusion",
    "late+rules+norm:main": "Final v1.0, normalized",
    "late+rules+norm:e5": "E5, late + rules, normalized",
    "rrf-main+e5+tfidf": "RRF: final + E5 + TF-IDF",
    HYBRID_LOCO: "Hybrid: late + rules + TF-IDF",
}
METRIC = "NDCG@10"
SECTOR_COLLAPSE = 0.10
MAX_MS = 500
MIN_JUDGED = 0.95


def read_per_cv(path: Path) -> dict[str, dict[str, dict]]:
    """{system: {cv: row}} from a per_cv CSV (floats for the metric columns)."""
    out: dict[str, dict[str, dict]] = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            for k, v in list(row.items()):
                if k not in ("system", "cv_key", "sector") and v != "":
                    row[k] = float(v)
            out.setdefault(row["system"], {})[row["cv_key"]] = row
    return out


def load_all(eval_dir: Path = EVAL_DIR) -> tuple[dict, dict]:
    """Per-CV rows of every step merged (a system scored by two steps gives the same
    numbers, the steps sharing the ground truth), and each step's results JSON."""
    rows, results = {}, {}
    for step, suffix in STEP_FILES.items():
        csv_path, json_path = eval_dir / f"per_cv_it2{suffix}.csv", eval_dir / f"results_it2{suffix}.json"
        if not csv_path.exists() or not json_path.exists():
            raise SystemExit(f"Missing {csv_path.name} or {json_path.name}: run "
                             f"`python -m scripts.run_experiments evaluate-it2 --step {step}` first.")
        rows.update(read_per_cv(csv_path))
        results[step] = json.loads(json_path.read_text(encoding="utf-8"))
    files = {r.get("qrels_file") for r in results.values()}
    stamps = {r.get("qrels_frozen_at") for r in results.values()}
    if len(files) != 1 or len(stamps) != 1:
        raise SystemExit("The three steps were scored on different ground truths: run them again.")
    return rows, results


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def summarize(rows: dict, results: dict) -> dict:
    systems = [s for s in CANDIDATES if s in rows]
    if FINAL_V1 not in rows:
        raise SystemExit(f"{FINAL_V1} is missing from the per-CV scores")
    ref = rows[FINAL_V1]
    cvs = sorted(ref)
    sector_of = {cv: ref[cv]["sector"] or "Other" for cv in cvs}
    sectors = [s for s in SECTORS if s in sector_of.values()] + \
        sorted(set(sector_of.values()) - set(SECTORS))
    ref_sectors = {sec: mean(ref[cv][METRIC] for cv in cvs if sector_of[cv] == sec) for sec in sectors}
    tests = {r["a"]: r for res in results.values() for r in res["comparisons"] if r["b"] == FINAL_V1}

    out = {"cvs": len(cvs), "qrels_file": next(iter(results.values())).get("qrels_file"),
           "sectors": {s: sum(v == s for v in sector_of.values()) for s in sectors},
           "systems": {}}
    for s in systems:
        r = rows[s]
        diffs = [r[cv][METRIC] - ref[cv][METRIC] for cv in cvs]
        per_sector = {sec: mean(r[cv][METRIC] for cv in cvs if sector_of[cv] == sec) for sec in sectors}
        entry = {
            "label": system_label(s), "short": SHORT.get(s, s),
            METRIC: mean(r[cv][METRIC] for cv in cvs),
            "MRR@10": mean(r[cv]["MRR@10"] for cv in cvs),
            "judged@10": mean(r[cv]["judged@10"] for cv in cvs),
            "median_ms": statistics.median(r[cv]["ranking_ms"] for cv in cvs),
            "better": sum(d > 1e-9 for d in diffs), "equal": sum(abs(d) <= 1e-9 for d in diffs),
            "worse": sum(d < -1e-9 for d in diffs),
            "sectors": per_sector,
        }
        if s != FINAL_V1:
            drops = {sec: ref_sectors[sec] - per_sector[sec] for sec in sectors}
            entry["sector_drop"] = drops
            if CANDIDATES.get(s):
                test = tests.get(s)
                collapsed = [sec for sec in sectors
                             if out["sectors"][sec] >= 2 and drops[sec] > SECTOR_COLLAPSE]
                entry["test"] = test and {k: test[k] for k in ("mean_diff", "lo", "hi", "p", "p_holm",
                                                               "significant", "question")}
                entry["rules"] = {
                    "1_better_significant": bool(test and test["mean_diff"] > 0 and test["significant"]),
                    "2_judged": entry["judged@10"] >= MIN_JUDGED,
                    "3_no_sector_collapse": not collapsed,
                    "4_real_time": entry["median_ms"] <= MAX_MS,
                }
                entry["collapsed_sectors"] = collapsed
                entry["adoptable"] = all(entry["rules"].values())
        out["systems"][s] = entry
    return out


# ---------------------------------------------------------------- LaTeX
def summary_table(summary: dict) -> str:
    n = summary["cvs"]
    lines = [
        r"\begin{table}[H]", r"  \centering", r"  \small",
        rf"  \caption{{Iteration 2: the candidates against the final configuration of v1.0 ($n = {n}$ CVs, extended ground truth)}}",
        r"  \label{tab:it2-summary}",
        r"  \begin{tabularx}{\textwidth}{@{}>{\raggedright\arraybackslash}Xcccccc@{}}",
        r"    \toprule",
        r"    \textbf{System} & \textbf{NDCG@10} & \textbf{MRR@10} & \textbf{$\Delta$ v1.0} & "
        r"\textbf{$p_{\text{Holm}}$} & \textbf{Better / eq. / worse} & \textbf{ms} \\",
        r"    \midrule",
    ]
    best = max(e[METRIC] for e in summary["systems"].values())
    for s, e in summary["systems"].items():
        ndcg = f"{e[METRIC]:.3f}"
        if abs(e[METRIC] - best) < 1e-12:
            ndcg = rf"\textbf{{{ndcg}}}"
        delta = "--" if s == FINAL_V1 else signed(e[METRIC] - summary["systems"][FINAL_V1][METRIC])
        test = e.get("test")
        p = "--" if not test else (f"{test['p_holm']:.3f}" + (r"$^{*}$" if test["significant"] else ""))
        counts = "--" if s == FINAL_V1 else f"{e['better']} / {e['equal']} / {e['worse']}"
        lines.append(f"    {latex_escape(e['short'])} & {ndcg} & {e['MRR@10']:.3f} & {delta} & {p} & "
                     f"{counts} & {e['median_ms']:.0f} \\\\")
    lines += [
        r"    \bottomrule", r"  \end{tabularx}",
        r"  \par\smallskip\raggedright\footnotesize $\Delta$ v1.0: mean difference of NDCG@10 with the "
        r"final configuration of v1.0; $p_{\text{Holm}}$: its planned comparison, corrected within its "
        r"step ($^{*}$ significant at $\alpha = 0.05$; -- when it was not a planned comparison); "
        r"better / eq.\ / worse: CVs on which NDCG@10 is higher, equal, lower; ms: median ranking "
        r"time per CV (for RRF, the sum of its three systems).",
        r"\end{table}",
    ]
    return "\n".join(lines) + "\n"


def sectors_table(summary: dict) -> str:
    systems = list(summary["systems"])
    cols = "c" * len(systems)
    head = " & ".join(rf"\rotatebox{{90}}{{{latex_escape(summary['systems'][s]['short'])}}}" for s in systems)
    lines = [
        r"\begin{table}[H]", r"  \centering", r"  \footnotesize", r"  \setlength{\tabcolsep}{4pt}",
        r"  \caption{Iteration 2: NDCG@10 of each candidate per sector (descriptive)}",
        r"  \label{tab:it2-sectors}",
        rf"  \begin{{tabular}}{{@{{}}lc{cols}@{{}}}}", r"    \toprule",
        rf"    \textbf{{Sector}} & \textbf{{CVs}} & {head} \\", r"    \midrule",
    ]
    for sec, n in summary["sectors"].items():
        vals = [summary["systems"][s]["sectors"][sec] for s in systems]
        top = max(vals)
        cells = [rf"\textbf{{{v:.3f}}}" if abs(v - top) < 1e-12 else f"{v:.3f}" for v in vals]
        lines.append(f"    {latex_escape(sec)} & {n} & " + " & ".join(cells) + r" \\")
    lines.append(r"    \midrule")
    lines.append(rf"    All & {summary['cvs']} & "
                 + " & ".join(f"{summary['systems'][s][METRIC]:.3f}" for s in systems) + r" \\")
    lines += [r"    \bottomrule", r"  \end{tabular}",
              r"  \par\smallskip\raggedright\footnotesize Best value of each sector in bold. "
              r"Sectors have 1 to 9 CVs: the differences are descriptive, not tested.",
              r"\end{table}"]
    return "\n".join(lines) + "\n"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows, results = load_all()
    summary = summarize(rows, results)
    systems = summary["systems"]
    print(f"{summary['cvs']} CVs, ground truth {summary['qrels_file']}\n")
    print(f"{'system':<24}{METRIC:>9}{'MRR@10':>9}{'judged':>8}{'ms':>7}   better/eq/worse vs v1.0")
    for s, e in systems.items():
        counts = "" if s == FINAL_V1 else f"{e['better']:>3} /{e['equal']:>3} /{e['worse']:>3}"
        print(f"{s:<24}{e[METRIC]:>9.3f}{e['MRR@10']:>9.3f}{e['judged@10']:>8.3f}{e['median_ms']:>7.0f}   {counts}")
    secs = list(summary["sectors"])
    print(f"\n{METRIC} per sector")
    print(f"{'sector':<30}{'CVs':>4}" + "".join(f"{s[:13]:>14}" for s in systems))
    for sec in secs:
        print(f"{sec:<30}{summary['sectors'][sec]:>4}"
              + "".join(f"{systems[s]['sectors'][sec]:>14.3f}" for s in systems))
    print("\nAdoption rules (1 significant gain, 2 judged >= 0.95, 3 no sector collapse, 4 real time)")
    for s, e in systems.items():
        if "rules" not in e:
            continue
        marks = " ".join(f"{k[0]}:{'ok' if v else 'NO'}" for k, v in e["rules"].items())
        extra = f"  collapsed: {', '.join(e['collapsed_sectors'])}" if e["collapsed_sectors"] else ""
        print(f"  {'ADOPTABLE ' if e['adoptable'] else '          '}{s:<24} {marks}{extra}")
    files = {EVAL_DIR / "it2_summary.json": json.dumps(summary, indent=1),
             TABLES_DIR / "tab_it2_summary.tex": summary_table(summary),
             TABLES_DIR / "tab_it2_sectors.tex": sectors_table(summary)}
    for path, text in files.items():
        write_text(path, text)
        print(f"Written: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
