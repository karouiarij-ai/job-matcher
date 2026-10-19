"""Evaluate the CV parser on a hand-corrected sample (experiment E6).

Usage (from the backend folder):
    python -m scripts.parsing_eval kit                 # 10 CVs spread over the sectors
    python -m scripts.parsing_eval kit --n 12 --include cv_1234abcd
    python -m scripts.parsing_eval score path/to/parsing_labels_arij_....json

kit     Chooses the sample (evaluation.parsing_eval.select_sample: one CV per
        sector in turn, written languages balanced, seeded, blind to the
        parser's output) and writes into data/evaluation/parsing/:
          kit.json            the sample and the parser's output, frozen
          parsing_tool.html   the offline annotation tool (open it in a browser)
        The parser's output is read from data/cvs/parsed/cv_*.json, the files
        the profiles in the database were loaded from; the CV text is read
        again from the source files and redacted as for parsing. Running kit
        again overwrites both files: do it before annotating, not after.
score   Scores an export of the tool against kit.json and writes:
          data/evaluation/parsing/results.json   every metric, per CV included
          data/evaluation/parsing/errors.csv     each wrong, duplicate or missed item
          report_assets/tables/tab_parsing_eval.tex
          report_assets/tables/tab_parsing_per_cv.tex
        Only fields marked done in the tool are scored.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from evaluation.kit import render_tool
from evaluation.parsing_eval import (KIT_FORMAT, LIST_FIELDS, YEARS_TOLERANCE, build_kit,
                                     check_labels, latex_per_cv, latex_summary, score,
                                     select_sample)

ROOT = Path(__file__).resolve().parents[2]
CVS_DIR = ROOT / "data" / "cvs"
PARSED_DIR = CVS_DIR / "parsed"
SECTORS_CSV = CVS_DIR / "sectors.csv"
OUT_DIR = ROOT / "data" / "evaluation" / "parsing"
TABLES_DIR = ROOT / "report_assets" / "tables"
TEMPLATE = ROOT / "backend" / "evaluation" / "parsing_tool.html"
GUIDE = ROOT / "docs" / "parsing_annotation_guide.md"
SKILLS_TARGET = 0.80          # success criterion of chapter 1


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def load_profiles() -> dict[str, dict]:
    profiles = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                for p in sorted(PARSED_DIR.glob("cv_*.json"))}
    if not profiles:
        raise SystemExit(f"No parsed CV in {PARSED_DIR}.")
    return profiles


def cmd_kit(args) -> None:
    from processing.cv_dates import experience_summary
    from scripts.annotation_kit import load_cv_texts
    from scripts.cv_stats import load_sectors

    profiles = load_profiles()
    sectors = load_sectors(SECTORS_CSV)
    meta = {k: {"sector": sectors.get(k, ""), "language": p.get("language")}
            for k, p in profiles.items()}
    unassigned = [k for k in profiles if not sectors.get(k)]
    if unassigned:
        print(f"WARNING no sector in sectors.csv for {len(unassigned)} CVs: {', '.join(unassigned)}")
    sample = select_sample(meta, n=args.n, seed=args.seed,
                           include=tuple(args.include), exclude=tuple(args.exclude))

    texts = load_cv_texts(sample)
    periods = {}
    for key in sample:
        text = profiles[key].get("experience_text")
        if text:
            periods[key] = experience_summary(text).periods

    kit = build_kit(sample, profiles, meta, texts, periods)
    write_json(OUT_DIR / "kit.json", kit)
    page = render_tool(kit, GUIDE.read_text(encoding="utf-8"),
                       TEMPLATE.read_text(encoding="utf-8"))
    (OUT_DIR / "parsing_tool.html").write_text(page, encoding="utf-8")

    print(f"{len(sample)} CVs chosen (seed {args.seed}):")
    for cv in kit["cvs"]:
        p = cv["predicted"]
        print(f"  {cv['cv_key']}  {cv['sector'] or '?':<30} {cv['language']:<3} "
              f"skills={len(p['skills']):<3} exp={len(p['experiences'])} "
              f"degrees={len(p['education'])} langs={len(p['languages'])} years={cv['years']}")
    total = sum(len(cv["predicted"]["skills"]) for cv in kit["cvs"])
    print(f"skills to judge: {total}")
    print(f"tool: {OUT_DIR / 'parsing_tool.html'}")


def cmd_score(args) -> None:
    kit = json.loads((OUT_DIR / "kit.json").read_text(encoding="utf-8"))
    if kit.get("format") != KIT_FORMAT:
        raise SystemExit("kit.json has an unexpected format")
    labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    if labels.get("kit_id") != kit["kit_id"]:
        print(f"WARNING labels are for kit {labels.get('kit_id')!r}, kit.json is {kit['kit_id']!r}")
    kit_cvs = {cv["cv_key"]: cv for cv in kit["cvs"]}
    problems = check_labels(labels, kit_cvs)
    for p in problems:
        print("PROBLEM", p)
    if problems and not args.force:
        raise SystemExit("fix the problems above, or pass --force to score anyway")

    result = score(labels, kit_cvs, args.tolerance)
    result["kit_id"], result["annotator"] = kit["kit_id"], labels.get("annotator")
    errors = result.pop("errors")
    write_json(OUT_DIR / "results.json", result)
    with (OUT_DIR / "errors.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["cv_key", "sector", "field", "error", "item"])
        w.writeheader()
        w.writerows(errors)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    (TABLES_DIR / "tab_parsing_eval.tex").write_text(latex_summary(result), encoding="utf-8")
    (TABLES_DIR / "tab_parsing_per_cv.tex").write_text(latex_per_cv(result, kit_cvs), encoding="utf-8")

    pct = lambda x: "--" if x is None else f"{x:.3f}"
    print(f"{'field':<12} {'CVs':>3} {'P':>6} {'R':>6} {'F1':>6}  F1 95% CI     P lenient  macro F1")
    for field in LIST_FIELDS:
        r = result["fields"].get(field)
        if not r:
            continue
        ci = r["ci"]["f1"]
        print(f"{field:<12} {r['n_cvs']:>3} {pct(r['micro']['precision']):>6} "
              f"{pct(r['micro']['recall']):>6} {pct(r['micro']['f1']):>6}  "
              f"[{ci[0]:.2f}, {ci[1]:.2f}]   {pct(r['micro_lenient']['precision']):>6}     "
              f"{pct(r['macro_f1'])}")
    y = result.get("years")
    if y:
        print(f"years: {y['correct']}/{y['n']} within ±{y['tolerance']:g} yr, P={pct(y['precision'])} "
              f"R={pct(y['recall'])} F1={pct(y['f1'])} MAE={pct(y['mae'])} max={pct(y['max_abs_error'])}")
    print("errors:", ", ".join(f"{k}={v}" for k, v in result["error_types"].items()) or "none")
    sk = result["fields"].get("skills")
    if sk:
        f1 = sk["micro"]["f1"]
        verdict = "met" if f1 >= SKILLS_TARGET else "NOT met"
        print(f"skill F1 {f1:.3f}: target F1 >= {SKILLS_TARGET} {verdict}")
    missing = [k for k in kit_cvs if not (labels.get("cvs") or {}).get(k)]
    if missing:
        print(f"CVs not annotated yet: {', '.join(missing)}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("kit", help="choose the sample and write the annotation tool")
    k.add_argument("--n", type=int, default=10)
    k.add_argument("--seed", type=int, default=42)
    k.add_argument("--include", nargs="*", default=[], help="CVs that must be in the sample")
    k.add_argument("--exclude", nargs="*", default=[], help="CVs left out of the draw")
    k.set_defaults(func=cmd_kit)
    s = sub.add_parser("score", help="score an export of the tool")
    s.add_argument("labels")
    s.add_argument("--tolerance", type=float, default=YEARS_TOLERANCE)
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_score)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
