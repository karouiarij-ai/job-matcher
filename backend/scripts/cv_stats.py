"""Describe the CV test set for the data understanding chapter.

Inputs: parsed CVs (data/cvs/parsed/cv_*.json), index.json (only the file
extension is read, never the file name), sectors.csv, and the active,
non-duplicate offers in the database.
Outputs: a console summary, three LaTeX tables and the top-skills figure.
Every run rebuilds the outputs from the current files.

Usage (from backend/):
    python -m scripts.cv_stats [--out ../report_assets] [--top 20]
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CVS_DIR = ROOT / "data" / "cvs"
PARSED_DIR = CVS_DIR / "parsed"
SECTORS_CSV = CVS_DIR / "sectors.csv"
OUT_DIR = ROOT / "report_assets"

SECTORS = [
    "IT",
    "Customer service",
    "Sales & commerce",
    "Finance, banking & insurance",
    "Health",
    "Engineering & industry",
    "HR & administration",
    "Marketing & communication",
    "Other",
]
LANGUAGE_NAMES = {"fr": "French", "en": "English"}
TEXT_METHOD_NAMES = {"pdf": "PDF text layer", "ocr": "OCR (scanned)", "docx": "DOCX"}
INTERNAL_KEYS = {"parse_meta", "_id", "_format"}


# ---------- pure helpers (unit-tested) ----------

def skill_key(skill: str) -> str:
    """Comparison key: case-folded, inner whitespace collapsed. No synonym mapping."""
    return " ".join(skill.split()).casefold()


def document_frequency(docs):
    """Count the documents mentioning each skill (once per document).

    Returns (counts by key, display label by key); the label is the most
    frequent original spelling of the skill.
    """
    counts: Counter = Counter()
    spellings: dict[str, Counter] = defaultdict(Counter)
    for skills in docs:
        keys = set()
        for skill in skills or []:
            if not isinstance(skill, str) or not skill.strip():
                continue
            key = skill_key(skill)
            keys.add(key)
            spellings[key][skill.strip()] += 1
        counts.update(keys)
    labels = {key: c.most_common(1)[0][0] for key, c in spellings.items()}
    return counts, labels


def describe(values):
    """Median, min and max of the known values, plus the number of unknown ones."""
    known = [v for v in values if v is not None]
    if not known:
        return {"median": None, "min": None, "max": None, "unknown": len(values)}
    return {
        "median": statistics.median(known),
        "min": min(known),
        "max": max(known),
        "unknown": len(values) - len(known),
    }


def ranked(counts: Counter, top: int):
    """Top items by count, ties broken alphabetically so runs are reproducible."""
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top]


_LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def latex_escape(text: str) -> str:
    return "".join(_LATEX_SPECIAL.get(ch, ch) for ch in text)


def fmt(value) -> str:
    if value is None:
        return "--"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.1f}"
    return str(value)


def share(count: int, total: int) -> str:
    return f"{count} ({100 * count / total:.1f}%)" if total else str(count)


# ---------- loading ----------

def load_cvs(parsed_dir: Path) -> list[dict]:
    index_path = parsed_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    cvs = []
    for path in sorted(parsed_dir.glob("cv_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        name = index.get(path.stem)
        data["_id"] = path.stem
        data["_format"] = Path(name).suffix.lower().lstrip(".") if name else "unknown"
        cvs.append(data)
    return cvs


def load_sectors(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {
            row["cv_id"].strip(): (row.get("sector") or "").strip()
            for row in csv.DictReader(f)
            if row.get("cv_id")
        }


def load_offer_skills() -> list[list]:
    """Required + nice-to-have skills of every active, non-duplicate offer."""
    import psycopg

    from app.config import settings

    query = """
        SELECT COALESCE(required_skills, '[]'::jsonb)
               || COALESCE(nice_to_have_skills, '[]'::jsonb)
        FROM offers
        WHERE is_active AND NOT COALESCE(is_duplicate, false)
    """
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(query).fetchall()
    return [row[0] if isinstance(row[0], list) else [] for row in rows]


# ---------- statistics ----------

def corpus_groups(cvs, sectors):
    fmt_counts = Counter(cv["_format"] for cv in cvs)
    method_counts = Counter((cv.get("parse_meta") or {}).get("text_method", "unknown") for cv in cvs)
    lang_counts = Counter(cv.get("language") or "unknown" for cv in cvs)
    sector_counts = Counter(sectors.get(cv["_id"]) or "Unassigned" for cv in cvs)
    sector_order = [s for s in SECTORS if sector_counts.get(s)]
    sector_order += sorted(s for s in sector_counts if s not in SECTORS)
    return [
        ("File format", [(k.upper(), v) for k, v in fmt_counts.most_common()]),
        ("Text extraction", [(TEXT_METHOD_NAMES.get(k, k), v) for k, v in method_counts.most_common()]),
        ("Written language", [(LANGUAGE_NAMES.get(k, k), v) for k, v in lang_counts.most_common()]),
        ("Sector", [(s, sector_counts[s]) for s in sector_order]),
    ]


def parsing_rows(cvs):
    meta = [cv.get("parse_meta") or {} for cv in cvs]

    def lengths(key):
        return [len(cv.get(key) or []) for cv in cvs]

    return [
        ("Skills per CV", describe(lengths("skills"))),
        ("Experiences per CV", describe(lengths("experiences"))),
        ("Degrees per CV", describe(lengths("education"))),
        ("Languages per CV", describe(lengths("languages"))),
        ("Years of experience", describe([cv.get("years_of_experience") for cv in cvs])),
        ("Parse time (s)", describe([m.get("seconds") for m in meta])),
        ("Prompt tokens", describe([m.get("prompt_tokens") for m in meta])),
        ("Output tokens", describe([m.get("output_tokens") for m in meta])),
    ]


def flag_rows(cvs):
    meta = [cv.get("parse_meta") or {} for cv in cvs]
    return [
        ("Skills second pass", sum(bool(m.get("skills_second_pass")) for m in meta)),
        ("Input truncated", sum(bool(m.get("truncated")) for m in meta)),
        ("More than one attempt", sum((m.get("attempts") or 1) > 1 for m in meta)),
    ]


# ---------- outputs ----------

def write_table(path: Path, caption: str, label: str, colspec: str, header: list[str], body: list[str]):
    lines = [
        r"\begin{table}[H]",
        r"  \centering",
        f"  \\caption{{{caption}}}",
        f"  \\label{{{label}}}",
        f"  \\begin{{tabular}}{{{colspec}}}",
        r"    \toprule",
        "    " + " & ".join(rf"\textbf{{{h}}}" for h in header) + r" \\",
        r"    \midrule",
        *("    " + line for line in body),
        r"    \bottomrule",
        r"  \end{tabular}",
        r"\end{table}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def plot_top_skills(of_top, cv_top, of_labels, cv_labels, n_of, n_cv, path: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"pdf.fonttype": 42, "font.size": 9})
    rows = max(len(of_top), len(cv_top), 1)
    fig, axes = plt.subplots(1, 2, figsize=(10, 0.28 * rows + 1.2))
    panels = [
        (axes[0], of_top, of_labels, n_of, f"Job offers (n = {n_of})"),
        (axes[1], cv_top, cv_labels, n_cv, f"CVs (n = {n_cv})"),
    ]
    for ax, data, labels, n, title in panels:
        data = data[::-1]
        names = [labels[k] if len(labels[k]) <= 30 else labels[k][:29] + "…" for k, _ in data]
        values = [100 * c / n if n else 0 for _, c in data]
        positions = range(len(data))
        ax.barh(positions, values, color="#3b6ea5")
        ax.set_yticks(list(positions))
        ax.set_yticklabels(names)
        ax.set_title(title)
        ax.set_xlabel("Share of documents (%)")
        ax.grid(axis="x", alpha=0.3)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parsed", type=Path, default=PARSED_DIR)
    parser.add_argument("--sectors", type=Path, default=SECTORS_CSV)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args()

    cvs = load_cvs(args.parsed)
    if not cvs:
        raise SystemExit(f"No parsed CVs found in {args.parsed}")
    sectors = load_sectors(args.sectors)
    offer_docs = load_offer_skills()
    n_cv, n_of = len(cvs), len(offer_docs)

    tables_dir, figures_dir = args.out / "tables", args.out / "figures"
    tables_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    content_fields = sorted(set().union(*(cv.keys() for cv in cvs)) - INTERNAL_KEYS)
    print(f"CVs: {n_cv}   content fields per CV: {len(content_fields)} ({', '.join(content_fields)})")
    print(f"Offers (active, not duplicate): {n_of}")

    # Sector consistency
    ids = {cv["_id"] for cv in cvs}
    missing = sorted(i for i in ids if not sectors.get(i))
    unknown = sorted({sectors[i] for i in ids if sectors.get(i) and sectors[i] not in SECTORS})
    stale = sorted(set(sectors) - ids)
    if missing:
        print(f"WARNING CVs without a sector ({len(missing)}): {', '.join(missing)}")
    if unknown:
        print(f"WARNING sector labels not in the list: {', '.join(unknown)}")
    if stale:
        print(f"WARNING sectors.csv rows with no parsed CV: {', '.join(stale)}")

    # Corpus composition
    groups = corpus_groups(cvs, sectors)
    body = []
    for i, (group, items) in enumerate(groups):
        print(f"\n{group}")
        if i:
            body.append(r"\midrule")
        body.append(rf"\multicolumn{{2}}{{@{{}}l}}{{\textit{{{group}}}}} \\")
        for name, count in items:
            print(f"  {name:<32} {share(count, n_cv)}")
            body.append(rf"\quad {latex_escape(name)} & {latex_escape(share(count, n_cv))} \\")
    write_table(tables_dir / "tab_cv_corpus.tex", f"Composition of the CV test set ($n = {n_cv}$)",
                "tab:cv-corpus", "@{}lr@{}", ["Category", "CVs"], body)

    # Parsing output
    print(f"\n{'Indicator':<24} {'median':>8} {'min':>8} {'max':>8} {'unknown':>8}")
    body = []
    for name, d in parsing_rows(cvs):
        print(f"{name:<24} {fmt(d['median']):>8} {fmt(d['min']):>8} {fmt(d['max']):>8} {d['unknown']:>8}")
        body.append(f"{name} & {fmt(d['median'])} & {fmt(d['min'])} & {fmt(d['max'])} & {d['unknown']} \\\\")
    body.append(r"\midrule")
    for name, count in flag_rows(cvs):
        print(f"{name:<24} {share(count, n_cv)}")
        body.append(rf"{name} & \multicolumn{{4}}{{c}}{{{latex_escape(share(count, n_cv))}}} \\")
    write_table(tables_dir / "tab_cv_parsing.tex", "Output of the CV parser on the test set",
                "tab:cv-parsing", "@{}lrrrr@{}", ["Indicator", "Median", "Min", "Max", "Unknown"], body)

    # Skills: offers vs CVs (raw, case-folded only)
    cv_counts, cv_labels = document_frequency(cv.get("skills") for cv in cvs)
    of_counts, of_labels = document_frequency(offer_docs)
    cv_top, of_top = ranked(cv_counts, args.top), ranked(of_counts, args.top)
    overlap = {k for k, _ in cv_top} & {k for k, _ in of_top}
    covered = sum(1 for k in cv_counts if k in of_counts)
    print(f"\nDistinct skills (raw, case-folded): CVs {len(cv_counts)}, offers {len(of_counts)}")
    print(f"CV skills found verbatim in at least one offer: {share(covered, len(cv_counts))}")
    print(f"Skills shared by both top-{args.top} lists: {len(overlap)}")

    print(f"\n{'#':>3} {'Offers':<30} {'%':>6}   {'CVs':<30} {'%':>6}")
    body = []
    for rank in range(max(len(of_top), len(cv_top))):
        o = (of_labels[of_top[rank][0]], 100 * of_top[rank][1] / n_of) if rank < len(of_top) else ("", None)
        c = (cv_labels[cv_top[rank][0]], 100 * cv_top[rank][1] / n_cv) if rank < len(cv_top) else ("", None)
        o_pct = f"{o[1]:.1f}" if o[1] is not None else ""
        c_pct = f"{c[1]:.1f}" if c[1] is not None else ""
        print(f"{rank + 1:>3} {o[0][:30]:<30} {o_pct:>6}   {c[0][:30]:<30} {c_pct:>6}")
        body.append(f"{rank + 1} & {latex_escape(o[0])} & {o_pct} & {latex_escape(c[0])} & {c_pct} \\\\")
    write_table(tables_dir / "tab_top_skills.tex",
                f"Top {args.top} skills in job offers and in CVs (share of documents, raw skill names)",
                "tab:top-skills", "@{}rlrlr@{}",
                ["\\#", "Offers", "\\% offers", "CVs", "\\% CVs"], body)

    plot_top_skills(of_top, cv_top, of_labels, cv_labels, n_of, n_cv, figures_dir / "eda_top_skills.pdf")
    print(f"\nWritten: {tables_dir} (3 tables), {figures_dir / 'eda_top_skills.pdf'}")


if __name__ == "__main__":
    main()
