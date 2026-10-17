"""Measure the data preparation pipeline for the report (Data Preparation chapter).

Every number of that chapter that is not already printed by another script
comes from here, so the text never relies on figures copied by hand.

Inputs (all local, nothing is sent anywhere):
  - data/offers/keejob.jsonl, cleaning_report.json, offer_skills.jsonl
  - the database: offers, skill_embeddings, offer_embeddings, candidates,
    candidate_embeddings
  - the test-set CV files (data/cvs) and their parsed profiles
    (data/cvs/parsed): only to count what the redaction step removes and to
    check that no removed identifier survives. Only counts are printed or
    written; no CV text, name or identifier ever leaves the function that
    reads it.

Outputs: report_assets/prep_stats.json (every number) and LaTeX tables in
report_assets/tables; with --calibration, the threshold table and figure.

Usage (from backend/):
    python -m scripts.prep_stats
    python -m scripts.prep_stats --timing 200 --calibration     # also loads the 4 models
    python -m scripts.prep_stats --skip-db                       # files only
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

from scripts.cv_stats import describe, fmt, latex_escape, share, write_table

ROOT = Path(__file__).resolve().parents[2]
OFFERS_DIR = ROOT / "data" / "offers"
RAW_OFFERS = OFFERS_DIR / "keejob.jsonl"
CLEANING_REPORT = OFFERS_DIR / "cleaning_report.json"
OFFER_SKILLS = OFFERS_DIR / "offer_skills.jsonl"
CVS_DIR = ROOT / "data" / "cvs"
PARSED_DIR = CVS_DIR / "parsed"
OUT_DIR = ROOT / "report_assets"

SKILLS_MODEL = "qwen2.5:3b"
MAX_OFFER_SKILLS = 15          # cap of each list in processing/extract_offer_skills.py
MODEL_ALIASES = ("main", "baseline", "mpnet", "e5")
MODEL_LABELS = {
    "main": "paraphrase-multilingual-MiniLM-L12-v2",
    "baseline": "all-MiniLM-L6-v2",
    "mpnet": "paraphrase-multilingual-mpnet-base-v2",
    "e5": "multilingual-e5-base",
}
# Short names for the report tables (the full names are given in the text).
SHORT_LABELS = {"main": "MiniLM-L12 (multi.)", "baseline": "MiniLM-L6",
                "mpnet": "MPNet (multi.)", "e5": "E5-base (multi.)"}
BLOCKING_LANGUAGES = ("de", "it", "es")
SECTION_ORDER = ("header", "contact", "summary", "skills", "experience", "projects",
                 "education", "languages", "certifications", "interests")


# ---------------------------------------------------------------- pure helpers (unit-tested)

def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def latest_success(records: list[dict], model: str) -> dict[str, dict]:
    """Last successful record of each offer for one model.

    offer_skills.jsonl is append-only: a failed attempt writes a line with
    "error", and a later rerun appends the successful line. The final state
    of an offer is its last line without an error.
    """
    out: dict[str, dict] = {}
    for rec in records:
        if rec.get("model") == model and not rec.get("error") and rec.get("offer_key"):
            out[rec["offer_key"]] = rec
    return out


def count_failures(records: list[dict], model: str) -> int:
    """Failed attempts logged for this model (before reruns)."""
    return sum(1 for r in records if r.get("model") == model and r.get("error"))


def failure_types(records: list[dict], model: str) -> dict[str, int]:
    """Failed attempts grouped by cause: invalid JSON, timeout or other."""
    counts: Counter = Counter()
    for r in records:
        if r.get("model") != model or not r.get("error"):
            continue
        error = str(r["error"]).lower()
        if "timed out" in error or "timeout" in error:
            counts["timeout"] += 1
        elif any(w in error for w in ("json", "expecting", "unterminated", "delimiter")):
            counts["invalid JSON"] += 1
        else:
            counts["other"] += 1
    return dict(counts)


def spread(values) -> dict:
    """describe() plus the quartiles: robust to the few extreme values of a long run.

    A run interrupted by the computer going to sleep leaves one offer with a
    processing time of hours; the median and quartiles are unaffected.
    """
    out = describe(values)
    known = sorted(v for v in values if v is not None)
    if len(known) >= 2:
        q1, _, q3 = statistics.quantiles(known, n=4, method="inclusive")
        out.update(q1=round(q1, 1), q3=round(q3, 1))
    else:
        out.update(q1=out["median"], q3=out["median"])
    return out


def skill_extraction_summary(final: dict[str, dict]) -> dict:
    recs = list(final.values())
    n = len(recs)
    raw_items = sum(len(r.get("raw_required") or []) + len(r.get("raw_nice_to_have") or [])
                    for r in recs)
    kept_items = sum(len(r["required_skills"]) + len(r["nice_to_have_skills"]) for r in recs)
    return {
        "offers": n,
        "retried": sum(bool(r.get("retried")) for r in recs),
        "salvaged": sum(bool(r.get("salvaged")) for r in recs),
        "truncated_input": sum(bool(r.get("truncated")) for r in recs),
        "no_skill": sum(1 for r in recs if not r["required_skills"] and not r["nice_to_have_skills"]),
        "with_required": sum(1 for r in recs if r["required_skills"]),
        "with_nice": sum(1 for r in recs if r["nice_to_have_skills"]),
        "required_at_cap": sum(len(r["required_skills"]) >= MAX_OFFER_SKILLS for r in recs),
        "nice_at_cap": sum(len(r["nice_to_have_skills"]) >= MAX_OFFER_SKILLS for r in recs),
        "required_per_offer": spread([len(r["required_skills"]) for r in recs]),
        "nice_per_offer": spread([len(r["nice_to_have_skills"]) for r in recs]),
        "skills_per_offer": spread([len(r["required_skills"]) + len(r["nice_to_have_skills"])
                                    for r in recs]),
        "seconds": spread([r.get("seconds") for r in recs]),
        "prompt_tokens": spread([r.get("prompt_tokens") for r in recs]),
        "output_tokens": spread([r.get("output_tokens") for r in recs]),
        "raw_items": raw_items,
        "kept_items": kept_items,
        "removed_share": round(1 - kept_items / raw_items, 3) if raw_items else None,
    }


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def phone_pattern(phone: str) -> re.Pattern | None:
    """Regex matching the same digits with any spacing or punctuation between them."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 8:
        return None
    return re.compile(r"(?<!\d)" + r"[\s().+-]*".join(digits) + r"(?!\d)")


def leaked_identifiers(text: str, name: str | None, emails, phones, links) -> set[str]:
    """Kinds of removed identifiers ('name', 'email', 'phone', 'link') still in `text`."""
    leaked: set[str] = set()
    lowered = (text or "").lower()
    folded = f" {_fold(text)} "
    if name and _fold(name) and f" {_fold(name)} " in folded:
        leaked.add("name")
    if any(e.lower() in lowered for e in emails if e):
        leaked.add("email")
    if any((p := phone_pattern(ph)) and p.search(text or "") for ph in phones):
        leaked.add("phone")
    if any(link.lower().rstrip("/.,") in lowered for link in links if len(link) > 8):
        leaked.add("link")
    return leaked


def name_leak_shape(text: str, name: str) -> str:
    """Why a detected name is still in the redacted text (the name itself is never returned).

    - 'split across lines': first and last name on two lines, so no single line matched;
    - 'spelling variant': on one line, but with other accents or punctuation
      ("Hélène" written "Helene", "Ben-Ali" written "Ben Ali");
    - 'same spelling': on one line with the same spelling (a bug in the removal).
    """
    target = f" {_fold(name)} "
    lines = [line for line in (text or "").split("\n") if target in f" {_fold(line)} "]
    if not lines:
        return "split across lines"
    same = re.compile(r"\s+".join(map(re.escape, name.split())), re.I)
    return "same spelling" if any(same.search(line) for line in lines) else "spelling variant"


def identifier_words_left(text: str, evidence: list[str]) -> int:
    """Words of the redacted text that are name parts taken from the email or handles.

    0 for a CV with no name detected means its name is not in the text layer
    (drawn as an image, for example); more than 0 means a name was missed.
    """
    words = set(evidence)
    return sum(1 for w in _fold(text).split() if w in words)


def redaction_summary(per_cv: list[dict]) -> dict:
    """Aggregate per-CV redaction results (counts only)."""
    n = len(per_cv)
    sections = Counter(s for cv in per_cv for s in cv["sections"])
    leaks_text = Counter(k for cv in per_cv for k in cv["leaked_in_text"])
    leaks_profile = Counter(k for cv in per_cv for k in cv["leaked_in_profile"])
    return {
        "cvs": n,
        "name_removed": sum(cv["name"] for cv in per_cv),
        "name_source": dict(Counter(cv.get("name_source") or "none" for cv in per_cv)),
        "with_email": sum(cv["emails"] > 0 for cv in per_cv),
        "with_phone": sum(cv["phones"] > 0 for cv in per_cv),
        "with_link": sum(cv["links"] > 0 for cv in per_cv),
        "with_address": sum(cv["addresses"] > 0 for cv in per_cv),
        "identifiers_removed": sum(cv["emails"] + cv["phones"] + cv["links"] + cv["addresses"]
                                   + cv["name"] for cv in per_cv),
        "pdf_cvs": sum(cv["method"] == "pdf" for cv in per_cv),
        "two_column_cvs": sum(cv["two_column_pages"] > 0 for cv in per_cv),
        "pages": sum(cv["pages"] or 0 for cv in per_cv),
        "two_column_pages": sum(cv["two_column_pages"] for cv in per_cv),
        "sections": {s: sections.get(s, 0) for s in SECTION_ORDER if sections.get(s)},
        "leaked_in_text": dict(leaks_text),
        "leaked_in_profile": dict(leaks_profile),
        "cvs_with_identifier_words_left": sum(cv.get("identifier_words_left", 0) > 0
                                              for cv in per_cv),
        "email_pattern_in_profile": sum(cv["email_pattern_in_profile"] for cv in per_cv),
        "url_pattern_in_profile": sum(cv["url_pattern_in_profile"] for cv in per_cv),
    }


def per_thousand(seconds: float, n: int) -> float | None:
    return round(seconds * 1000 / n, 1) if n else None


# ---------------------------------------------------------------- offers (files)

def offer_files_stats() -> dict:
    raw = read_jsonl(RAW_OFFERS)
    stats: dict = {"raw_records": len(raw),
                   "parse_ok": sum(bool(r.get("parse_ok")) for r in raw),
                   "anonymous_company": sum(bool(r.get("company_anonymous")) for r in raw)}
    if CLEANING_REPORT.exists():
        stats["cleaning"] = json.loads(CLEANING_REPORT.read_text(encoding="utf-8"))
    else:
        print(f"WARNING {CLEANING_REPORT.name} not found: run processing/clean_offers.py")
    records = read_jsonl(OFFER_SKILLS)
    final = latest_success(records, SKILLS_MODEL)
    stats["skills"] = skill_extraction_summary(final) if final else None
    if stats["skills"]:
        stats["skills"]["failed_attempts_logged"] = count_failures(records, SKILLS_MODEL)
        stats["skills"]["failed_attempts_by_type"] = failure_types(records, SKILLS_MODEL)
    return stats


# ---------------------------------------------------------------- database

def db_stats() -> dict:
    import psycopg

    from app.config import settings
    from ml.embeddings import MODELS
    from ml.skills import distinct_skills

    out: dict = {}
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute("""
            SELECT count(*),
                   count(*) FILTER (WHERE NOT is_duplicate),
                   count(*) FILTER (WHERE NOT is_duplicate AND required_languages IS NULL),
                   count(*) FILTER (WHERE NOT is_duplicate AND required_languages && %s::text[]),
                   count(*) FILTER (WHERE NOT is_duplicate
                                    AND jsonb_array_length(coalesce(required_skills, '[]')) > 0)
            FROM offers
        """, (list(BLOCKING_LANGUAGES),)).fetchone()
        out["offers"] = {"in_database": row[0], "not_duplicate": row[1],
                         "required_languages_unknown": row[2],
                         "requires_de_it_es": row[3], "with_required_skill": row[4]}

        offer_skills = [r[0] for r in conn.execute("""
            SELECT jsonb_array_elements_text(coalesce(required_skills, '[]') ||
                                             coalesce(nice_to_have_skills, '[]'))
            FROM offers WHERE NOT is_duplicate""")]
        cv_skills = [r[0] for r in conn.execute("""
            SELECT jsonb_array_elements_text(skills) FROM candidates WHERE source = 'test_set'""")]
        of_keys, cv_keys = set(distinct_skills(offer_skills)), set(distinct_skills(cv_skills))
        out["skills"] = {"offer_occurrences": len(offer_skills), "offer_distinct": len(of_keys),
                         "cv_occurrences": len(cv_skills), "cv_distinct": len(cv_keys),
                         "shared_distinct": len(of_keys & cv_keys),
                         "distinct_total": len(of_keys | cv_keys)}

        out["test_set_candidates"] = conn.execute(
            "SELECT count(*) FROM candidates WHERE source = 'test_set'").fetchone()[0]

        models = {}
        for alias, name in MODELS.items():
            m: dict = {"name": name}
            m["skill_vectors"] = conn.execute(
                "SELECT count(*) FROM skill_embeddings WHERE model = %s", (name,)).fetchone()[0]
            dim = conn.execute("SELECT vector_dims(embedding) FROM offer_embeddings "
                               "WHERE model = %s LIMIT 1", (name,)).fetchone()
            m["dim"] = dim[0] if dim else None
            m["offer_fields"] = {
                field: {"vectors": n, "chunks": int(total), "mean_chunks": round(float(mean), 2)}
                for field, n, total, mean in conn.execute("""
                    SELECT e.field, count(*), sum(e.n_chunks), avg(e.n_chunks)
                    FROM offer_embeddings e JOIN offers o ON o.id = e.offer_id
                    WHERE e.model = %s AND NOT o.is_duplicate
                    GROUP BY e.field ORDER BY e.field""", (name,))}
            m["cv_fields"] = {
                field: {"vectors": n, "chunks": int(total), "mean_chunks": round(float(mean), 2)}
                for field, n, total, mean in conn.execute("""
                    SELECT e.field, count(*), sum(e.n_chunks), avg(e.n_chunks)
                    FROM candidate_embeddings e JOIN candidates c ON c.id = e.candidate_id
                    WHERE e.model = %s AND c.source = 'test_set'
                    GROUP BY e.field ORDER BY e.field""", (name,))}
            models[alias] = m
        out["models"] = models
    return out


# ---------------------------------------------------------------- CV redaction (counts only)

def _two_column_pages(path: Path) -> tuple[int, int]:
    """(pages, pages where a two-column layout is detected) of a PDF."""
    import pymupdf

    from processing.cv_text import _page_blocks, find_column_split

    with pymupdf.open(str(path)) as doc:
        flags = [find_column_split(_page_blocks(p), p.rect.width) is not None for p in doc]
    return len(flags), sum(flags)


def cv_redaction_stats(parsed_dir: Path, diagnose: bool = False) -> dict | None:
    from processing.cv_parse import cv_id
    from processing.cv_sections import (EMAIL, URL, find_name_by_layout, heading_key,
                                        name_evidence, redact_contact, split_sections)
    from processing.cv_text import CVTextError, extract_cv_text

    test_ids = {p.stem for p in parsed_dir.glob("cv_*.json")}
    files = sorted(p for p in CVS_DIR.iterdir()
                   if p.suffix.lower() in {".pdf", ".docx"} and cv_id(p) in test_ids)
    if not files:
        print(f"WARNING no test-set CV file found in {CVS_DIR}")
        return None
    per_cv = []
    for path in files:
        try:
            cv = extract_cv_text(path)
        except CVTextError as exc:
            print(f"WARNING {cv_id(path)}: {exc}")
            continue
        text, info = redact_contact(cv.text)
        profile_text = (parsed_dir / f"{cv_id(path)}.json").read_text(encoding="utf-8")
        pages, two_col = _two_column_pages(path) if cv.method == "pdf" else (cv.n_pages, 0)
        ids = (info.name, info.emails, info.phones, info.links)
        sections = split_sections(text)
        evidence = name_evidence(cv.text.split("\n"))
        words_left = identifier_words_left(text, evidence)
        if diagnose:
            if words_left or not info.name:
                locals_ = ", ".join(shape(e.split("@")[0]) for e in info.emails) or "none"
                print(f"  {cv_id(path)}: name words from the identifiers: {len(evidence)}, "
                      f"still in the text: {words_left} (email local part: {locals_})")
                current = "header"
                for number, line in enumerate(text.split("\n"), 1):
                    current = heading_key(line) or current
                    hits = [w for w in _fold(line).split() if w in set(evidence)]
                    if hits:
                        print(f"      line {number:>3} [{current}] {len(hits)} word(s): "
                              f"{shape(line[:80])}")
            _diagnose(cv_id(path), text, sections, info.name, leaked_identifiers(text, *ids),
                      find_name_by_layout(cv.text.split("\n")), info.name_source)
        per_cv.append({
            "method": cv.method, "pages": pages, "two_column_pages": two_col,
            "name": info.name is not None, "name_source": info.name_source,
            "identifier_words_left": words_left,
            "emails": len(info.emails),
            "phones": len(info.phones), "links": len(info.links),
            "addresses": len(info.addresses),
            "sections": list(sections),
            "leaked_in_text": sorted(leaked_identifiers(text, *ids)),
            "leaked_in_profile": sorted(leaked_identifiers(profile_text, *ids)),
            "email_pattern_in_profile": len(EMAIL.findall(profile_text)),
            "url_pattern_in_profile": len(URL.findall(profile_text)),
        })
    missing = len(test_ids) - len(per_cv)
    if missing:
        print(f"WARNING {missing} test-set CV(s) without a readable file")
    return redaction_summary(per_cv)


def shape(text: str) -> str:
    """Layout of a line without its content: letters become a/A, digits 9."""
    return re.sub(r"\d", "9", re.sub(r"[^\W\d_]", lambda m: "A" if m.group().isupper() else "a",
                                     text))


def _diagnose(cid: str, text: str, sections: dict, name: str | None, leaked: set,
              layout_name: str | None = None, source: str | None = None) -> None:
    """Console-only details for a CV whose redaction needs a look. Never written to a
    file, and no CV content is printed: lines are shown as shapes (Aaaa Aaa)."""
    if name and layout_name and source == "evidence" and _fold(name) != _fold(layout_name):
        print(f"  {cid}: the email points to another line than the layout rule: "
              f"{shape(name)} instead of {shape(layout_name)}")
    if name and "name" in leaked:
        where = [s for s, body in sections.items() if f" {_fold(name)} " in f" {_fold(body)} "]
        print(f"  {cid}: name still in the text ({name_leak_shape(text, name)}), "
              f"sections: {', '.join(where) or 'across sections'}")
    if other := sorted(leaked - {"name"}):
        print(f"  {cid}: still in the text: {', '.join(other)}")
    if not name:
        head = [line for line in text.split("\n") if line.strip()][:3]
        print(f"  {cid}: no name detected; shape of the first redacted lines:")
        for line in head:
            print(f"      | {shape(line[:80])}")


# ---------------------------------------------------------------- models (optional)

def embedding_timing(n_offers: int) -> dict:
    """Embed the descriptions of a fixed sample of offers with each model."""
    import psycopg
    from sentence_transformers import SentenceTransformer

    from app.config import settings
    from ml.embeddings import embed_texts, prefix_for, resolve_model
    from ml.fields import offer_field_texts

    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute("""SELECT id, title, description, required_skills, nice_to_have_skills
                               FROM offers WHERE NOT is_duplicate ORDER BY id""").fetchall()
    rows = random.Random(42).sample(rows, min(n_offers, len(rows)))
    texts = [offer_field_texts(*r[1:])["description"] for r in rows]
    texts = [t for t in texts if t]
    out = {"sample_offers": len(texts)}
    for alias in MODEL_ALIASES:
        name = resolve_model(alias)
        model = SentenceTransformer(name, device="cpu")
        prefix = prefix_for(name, "passage")
        embed_texts(model, texts[:4], prefix=prefix)                 # warm-up, not timed
        t0 = time.perf_counter()
        _, chunks = embed_texts(model, texts, prefix=prefix)
        seconds = time.perf_counter() - t0
        out[alias] = {"max_seq_length": model.max_seq_length, "seconds": round(seconds, 1),
                      "seconds_per_1000_offers": per_thousand(seconds, len(texts)),
                      "mean_chunks": round(statistics.mean(chunks), 2)}
        print(f"  {alias:<9} {seconds:6.1f} s for {len(texts)} descriptions, "
              f"{out[alias]['mean_chunks']} chunks each")
    return out


def calibration(figure_path: Path) -> dict:
    """Recompute the skill thresholds of the four models and draw the pair similarities."""
    from sentence_transformers import SentenceTransformer

    from ml.embeddings import embed_texts, prefix_for, resolve_model
    from ml.skill_pairs import DIFFERENT, EQUIVALENT
    from ml.skills import THRESHOLDS
    from scripts.calibrate_skill_threshold import best_threshold

    out: dict = {"equivalent_pairs": len(EQUIVALENT), "different_pairs": len(DIFFERENT)}
    sims_by_model = {}
    for alias in MODEL_ALIASES:
        name = resolve_model(alias)
        model = SentenceTransformer(name, device="cpu")
        prefix = prefix_for(name, "symmetric")
        sims = {}
        for label, pairs in (("equivalent", EQUIVALENT), ("different", DIFFERENT)):
            a, _ = embed_texts(model, [p[0] for p in pairs], prefix=prefix)
            b, _ = embed_texts(model, [p[1] for p in pairs], prefix=prefix)
            sims[label] = (a * b).sum(axis=1)
        pos, neg = sims["equivalent"], sims["different"]
        best, acc = best_threshold(pos, neg)
        used = THRESHOLDS[name]
        out[alias] = {
            "threshold_used": used, "threshold_best": round(best, 3),
            "balanced_accuracy": round(acc, 3),
            "equivalent_kept": round(float((pos >= used).mean()), 3),
            "different_rejected": round(float((neg < used).mean()), 3),
            "equivalent_median": round(float(statistics.median(pos)), 3),
            "different_median": round(float(statistics.median(neg)), 3),
        }
        sims_by_model[alias] = (pos, neg, used)
    plot_calibration(sims_by_model, figure_path)
    return out


def plot_calibration(sims_by_model: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams.update({"pdf.fonttype": 42, "font.size": 9})
    colors = {"equivalent": "#2a78d6", "different": "#eb6834"}     # blue / orange
    markers = {"equivalent": "o", "different": "s"}                 # shape as second encoding
    aliases = list(sims_by_model)
    fig, ax = plt.subplots(figsize=(7.5, 0.9 * len(aliases) + 1.0))
    rng = np.random.default_rng(0)
    for row, alias in enumerate(aliases):
        pos, neg, threshold = sims_by_model[alias]
        y = len(aliases) - 1 - row
        for offset, (label, values) in ((0.15, ("equivalent", pos)), (-0.15, ("different", neg))):
            jitter = rng.uniform(-0.07, 0.07, len(values))
            ax.scatter(values, y + offset + jitter, s=16, marker=markers[label],
                       color=colors[label], alpha=0.75, linewidths=0,
                       label=label.capitalize() + " pairs" if row == 0 else None)
        ax.plot([threshold, threshold], [y - 0.38, y + 0.38], color="#333333", linewidth=1.5)
        ax.text(threshold, y + 0.42, f"{threshold:g}", ha="center", va="bottom", fontsize=8)
    ax.set_yticks(range(len(aliases)))
    ax.set_yticklabels([MODEL_LABELS[a] for a in reversed(aliases)])
    ax.set_xlabel("Cosine similarity between the two skills of a pair")
    ax.set_ylim(-0.6, len(aliases) - 0.2)
    ax.grid(axis="x", alpha=0.3)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# ---------------------------------------------------------------- tables

def _row(label: str, value) -> str:
    return f"{label} & {latex_escape(str(value))} \\\\"


def _stat_row(label: str, d: dict | None) -> str:
    d = d or {}
    return (f"{label} & {fmt(d.get('median'))} & {fmt(d.get('q1'))} & "
            f"{fmt(d.get('q3'))} \\\\")


def write_tables(stats: dict, tables: Path) -> list[str]:
    written = []
    files, db = stats.get("offers_files") or {}, stats.get("database") or {}
    cleaning = files.get("cleaning") or {}

    if cleaning:
        offers = db.get("offers") or {}
        body = [_row("Offer pages scraped", files["raw_records"]),
                _row("Pages passing the parsing check", files["parse_ok"]),
                _row("Unique offers", cleaning.get("unique_records")),
                _row("Duplicates flagged", cleaning.get("duplicates_flagged")),
                _row("Offers kept", cleaning.get("offers_kept"))]
        if offers:
            body += [r"\midrule",
                     _row("Offers with no stated language requirement",
                          offers["required_languages_unknown"]),
                     _row("Offers requiring German, Italian or Spanish",
                          offers["requires_de_it_es"])]
        write_table(tables / "tab_offer_pipeline.tex",
                    "Job offers at each step of the collection and cleaning pipeline",
                    "tab:offer-pipeline", "@{}lr@{}", ["Step", "Offers"], body)
        written.append("tab_offer_pipeline.tex")

    sk = files.get("skills")
    if sk:
        n = sk["offers"]
        body = [_stat_row("Required skills per offer", sk["required_per_offer"]),
                _stat_row("Nice-to-have skills per offer", sk["nice_per_offer"]),
                _stat_row("Processing time per offer (s)", sk["seconds"]),
                _stat_row("Prompt tokens", sk["prompt_tokens"]),
                _stat_row("Output tokens", sk["output_tokens"]),
                r"\midrule"]
        for label, value in (("Offers processed", str(n)),
                             ("Description truncated to 3{,}000 characters",
                              share(sk["truncated_input"], n)),
                             ("Second attempt (repetition penalty)", share(sk["retried"], n)),
                             ("Truncated JSON salvaged", share(sk["salvaged"], n)),
                             ("At least one required skill", share(sk["with_required"], n)),
                             ("At least one nice-to-have skill", share(sk["with_nice"], n)),
                             ("Required list at the 15-skill cap", share(sk["required_at_cap"], n)),
                             ("No skill after filtering", share(sk["no_skill"], n))):
            body.append(f"{label} & \\multicolumn{{3}}{{r}}{{{latex_escape(value)}}} \\\\")
        if sk["removed_share"] is not None:
            removed = f"{sk['raw_items'] - sk['kept_items']} of {sk['raw_items']} " \
                      f"({100 * sk['removed_share']:.1f}\\%)"
            body.append(f"Items removed by the rule filter & \\multicolumn{{3}}{{r}}{{{removed}}} \\\\")
        write_table(tables / "tab_offer_skills.tex",
                    f"Skill extraction from job offers with {SKILLS_MODEL}",
                    "tab:offer-skills", "@{}lrrr@{}", ["Indicator", "Median", "Q1", "Q3"], body)
        written.append("tab_offer_skills.tex")

    red = stats.get("redaction")
    if red:
        n = red["cvs"]
        leaks = sum(red["leaked_in_text"].values()) + sum(red["leaked_in_profile"].values())
        body = [_row("Name detected and removed", share(red["name_removed"], n)),
                _row("At least one email removed", share(red["with_email"], n)),
                _row("At least one phone number removed", share(red["with_phone"], n)),
                _row("At least one link removed", share(red["with_link"], n)),
                _row("Street address removed", share(red["with_address"], n)),
                r"\midrule",
                _row("PDFs with a two-column page detected",
                     f"{red['two_column_cvs']} of {red['pdf_cvs']}"),
                r"\midrule",
                _row("Removed identifiers found again (text and stored profiles)", leaks),
                _row("CVs with name words from the identifiers left in the text",
                     red.get("cvs_with_identifier_words_left", 0)),
                _row("Email or URL patterns in stored profiles",
                     red["email_pattern_in_profile"] + red["url_pattern_in_profile"])]
        write_table(tables / "tab_cv_redaction.tex",
                    f"Text extraction layout and redaction of personal identifiers ($n = {n}$ CVs)",
                    "tab:cv-redaction", "@{}lr@{}", ["Indicator", "CVs"], body)
        written.append("tab_cv_redaction.tex")

    models, timing = db.get("models") or {}, stats.get("timing") or {}
    if models:
        header = ["Model", "Dim.", r"\shortstack[r]{Skill\\vectors}",
                  r"\shortstack[r]{Chunks per\\description}"]
        colspec = "@{}lrrr"
        if timing:
            header += [r"\shortstack[r]{Input limit\\(tokens)}",
                       r"\shortstack[r]{Seconds per\\1{,}000 offers}"]
            colspec += "rr"
        body = []
        for alias in MODEL_ALIASES:
            m = models.get(alias) or {}
            desc = (m.get("offer_fields") or {}).get("description") or {}
            cells = [SHORT_LABELS[alias], fmt(m.get("dim")),
                     fmt(m.get("skill_vectors") or None), fmt(desc.get("mean_chunks"))]
            if timing:
                t = timing.get(alias) or {}
                cells += [fmt(t.get("max_seq_length")), fmt(t.get("seconds_per_1000_offers"))]
            body.append(" & ".join(cells) + r" \\")
        write_table(tables / "tab_embeddings.tex",
                    "Embeddings stored for each model (non-duplicate offers)",
                    "tab:embeddings", colspec + "@{}", header, body)
        written.append("tab_embeddings.tex")

    cal = stats.get("calibration")
    if cal:
        body = []
        for alias in MODEL_ALIASES:
            c = cal[alias]
            body.append(" & ".join([SHORT_LABELS[alias], f"{c['threshold_used']:g}",
                                    f"{c['balanced_accuracy']:.3f}",
                                    f"{100 * c['equivalent_kept']:.0f}\\%",
                                    f"{100 * c['different_rejected']:.0f}\\%",
                                    f"{c['equivalent_median']:.3f}",
                                    f"{c['different_median']:.3f}"]) + r" \\")
        write_table(tables / "tab_skill_thresholds.tex",
                    f"Skill-matching thresholds calibrated on {cal['equivalent_pairs']} equivalent "
                    f"and {cal['different_pairs']} different skill pairs",
                    "tab:skill-thresholds", "@{}lrrrrrr@{}",
                    ["Model", "Threshold", r"\shortstack[r]{Balanced\\accuracy}",
                     r"\shortstack[r]{Equiv.\\kept}", r"\shortstack[r]{Diff.\\rejected}",
                     r"\shortstack[r]{Median\\equiv.}", r"\shortstack[r]{Median\\diff.}"], body)
        written.append("tab_skill_thresholds.tex")
    for name in ("tab_embeddings.tex", "tab_skill_thresholds.tex"):
        path = tables / name
        if name in written:        # wide tables: smaller font
            path.write_text(path.read_text(encoding="utf-8").replace(
                "\\centering\n", "\\centering\n  \\small\n", 1), encoding="utf-8")
    return written


# ---------------------------------------------------------------- main

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--parsed", type=Path, default=PARSED_DIR)
    parser.add_argument("--skip-db", action="store_true", help="files only, no database")
    parser.add_argument("--skip-cvs", action="store_true", help="skip the redaction check")
    parser.add_argument("--diagnose-redaction", action="store_true",
                        help="print, on the console only, the CVs whose redaction needs a look")
    parser.add_argument("--timing", type=int, metavar="N", default=0,
                        help="time the embedding of N offer descriptions with each model")
    parser.add_argument("--calibration", action="store_true",
                        help="recompute the skill thresholds and draw their figure")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")         # the models are in the local cache

    tables, figures = args.out / "tables", args.out / "figures"
    tables.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)

    stats: dict = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    print("Offers (files)...")
    stats["offers_files"] = offer_files_stats()
    if not args.skip_db:
        print("Database...")
        stats["database"] = db_stats()
    if not args.skip_cvs:
        print("CV redaction (counts only)...")
        stats["redaction"] = cv_redaction_stats(args.parsed, args.diagnose_redaction)
    if args.timing:
        print(f"Embedding timing on {args.timing} offers...")
        stats["timing"] = embedding_timing(args.timing)
    if args.calibration:
        print("Skill threshold calibration...")
        stats["calibration"] = calibration(figures / "prep_skill_thresholds.pdf")

    json_path = args.out / "prep_stats.json"
    json_path.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    written = write_tables(stats, tables)
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    print(f"\nWritten: {json_path.resolve()}, tables: {', '.join(written) or 'none'}"
          + (", figures/prep_skill_thresholds.pdf" if args.calibration else ""))


if __name__ == "__main__":
    main()
