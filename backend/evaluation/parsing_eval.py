"""Evaluation of the CV parser against hand-corrected profiles.

The parser's output for a sample of CVs is shown to an annotator next to the
CV's redacted text (parsing_tool.html). For every list field she judges each
extracted item and adds the items the parser missed; for the years of
experience she writes the correct total. This module holds the pure parts:
choosing the sample, building the kit, and scoring the exported verdicts.

Verdicts on an extracted item:

    ok      correct: the item is in the CV and belongs to the field
    noise   in the CV but not an item of the field (a personality trait, a
            spoken language or a section heading among the skills...)
    absent  not supported by the CV: invented, or a wrong reading
    dup     a near-duplicate of another item already counted (SpringBoot
            next to Spring Boot): harmless for matching, still an error of
            the output

Metrics per field, pooled over the CVs (micro average):

    precision = ok / (ok + noise + absent + dup)
    recall    = ok / (ok + missed)
    F1        = harmonic mean of the two

Duplicates count as errors in the main figure (conservative); a lenient
precision without them is reported next to it. Why micro rather than macro:
the success criterion is about the extracted skills as a whole, and a CV
with 50 skills says more about the extractor than one with 8. The macro
average (mean of per-CV F1) is reported too, and every figure gets a 95%
bootstrap interval obtained by resampling CVs, the unit that was sampled.

Years of experience are a number, not a list. A value counts as correct
when it is within YEARS_TOLERANCE of the annotated one, which turns the
field into the usual slot-filling precision (correct / values given) and
recall (correct / values that exist). The mean absolute error is reported
as well, on the CVs where both values exist.
"""
from __future__ import annotations

import math
import random
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone

import numpy as np

KIT_FORMAT = "jobmatcher-parsing-kit/1"
LABELS_FORMAT = "jobmatcher-parsing-labels/1"

LIST_FIELDS = ("skills", "experiences", "education", "languages")
REQUIRED_FIELDS = ("skills", "years")       # what the success criterion needs
VERDICTS = ("ok", "noise", "absent", "dup")
YEARS_TOLERANCE = 0.5                       # years: six months either way

N_BOOT, LEVEL, SEED = 10_000, 0.95, 42


# ---------------------------------------------------------------- helpers
def item_key(text) -> str:
    """Same normalization as ml.skills.skill_key: accents, case and spaces ignored."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return " ".join(s.split()).strip(" .,;:-–•*")


def experience_item(exp: dict) -> str:
    title = " ".join(str(exp.get("title") or "").split())
    company = " ".join(str(exp.get("company") or "").split())
    return f"{title} — {company}" if company else title


def predicted_items(profile: dict) -> dict[str, list[str]]:
    """The list fields of a parsed profile, as the strings the annotator judges."""
    return {
        "skills": [str(s) for s in profile.get("skills") or []],
        "experiences": [experience_item(e) for e in profile.get("experiences") or []],
        "education": [str(s) for s in profile.get("education") or []],
        "languages": [str(s) for s in profile.get("languages") or []],
    }


# ---------------------------------------------------------------- sample
def select_sample(cvs: dict[str, dict], n: int = 10, seed: int = SEED,
                  include: tuple[str, ...] = (), exclude: tuple[str, ...] = ()) -> list[str]:
    """Choose n CVs covering as many sectors as possible, languages balanced.

    cvs: {cv_key: {"sector": str, "language": str}}. Round-robin over the
    sectors, largest first: each round takes one CV per sector, preferring
    the written language seen less so far, ties broken by a seeded draw.
    The choice is reproducible and does not look at the parser's output, so
    it cannot favour CVs the parser handled well.
    """
    rng = random.Random(seed)
    chosen = [k for k in include if k in cvs]
    pools: dict[str, list[str]] = defaultdict(list)
    for key in sorted(cvs):
        if key not in chosen and key not in exclude:
            pools[cvs[key].get("sector") or "Unassigned"].append(key)
    for keys in pools.values():
        rng.shuffle(keys)
    order = sorted(pools, key=lambda s: (-len(pools[s]), s))
    lang_count = Counter(cvs[k].get("language") for k in chosen)
    while len(chosen) < n and any(pools.values()):
        for sector in order:
            if len(chosen) >= n or not pools[sector]:
                continue
            keys = pools[sector]
            best = min(range(len(keys)), key=lambda i: (lang_count[cvs[keys[i]].get("language")], i))
            key = keys.pop(best)
            chosen.append(key)
            lang_count[cvs[key].get("language")] += 1
    return chosen


# ---------------------------------------------------------------- kit
def build_kit(sample: list[str], profiles: dict[str, dict], meta: dict[str, dict],
              sections: dict[str, list[dict]], periods: dict[str, list] | None = None,
              kit_id: str | None = None) -> dict:
    """Everything the tool shows, embedded as JSON in the HTML page.

    meta: {cv_key: {"sector", "language"}}. sections: redacted CV text,
    section by section. periods: date ranges found by the rules, shown to
    help the annotator check the years.
    """
    periods = periods or {}
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "format": KIT_FORMAT,
        "kit_id": kit_id or "parsing-" + created[:10],
        "created": created,
        "years_tolerance": YEARS_TOLERANCE,
        "cvs": [{
            "cv_key": key,
            "sector": meta.get(key, {}).get("sector") or "",
            "language": profiles[key].get("language") or "",
            "title": profiles[key].get("title") or "",
            "sections": sections.get(key) or [],
            "predicted": predicted_items(profiles[key]),
            "years": profiles[key].get("years_of_experience"),
            "periods": periods.get(key) or [],
        } for key in sample],
    }


# ---------------------------------------------------------------- labels
def check_labels(labels: dict, kit_cvs: dict[str, dict]) -> list[str]:
    """Problems that make an export unusable or doubtful, as readable lines."""
    problems = []
    if labels.get("format") != LABELS_FORMAT:
        problems.append(f"unexpected format {labels.get('format')!r}")
    for key, entry in (labels.get("cvs") or {}).items():
        if key not in kit_cvs:
            problems.append(f"{key}: not in the kit")
            continue
        for field in LIST_FIELDS:
            f = (entry.get("fields") or {}).get(field)
            if not f:
                continue
            items = [v.get("item") for v in f.get("verdicts") or []]
            if items != kit_cvs[key]["predicted"][field]:
                problems.append(f"{key}/{field}: judged items differ from the parser's output")
            bad = [v for v in f.get("verdicts") or [] if v.get("verdict") not in VERDICTS]
            if f.get("done") and bad:
                problems.append(f"{key}/{field}: marked done with {len(bad)} items not judged")
    return problems


def field_counts(field_entry: dict) -> Counter:
    """ok / noise / absent / dup / missed counts of one field of one CV.

    Missed items are deduplicated by key, and an item the annotator added as
    missed although the parser found it (same key, judged ok) is dropped:
    it would be counted twice.
    """
    c = Counter({k: 0 for k in VERDICTS + ("missed",)})
    found = set()
    for v in field_entry.get("verdicts") or []:
        if v.get("verdict") in VERDICTS:
            c[v["verdict"]] += 1
            if v["verdict"] == "ok":
                found.add(item_key(v.get("item")))
    missed = {item_key(m) for m in field_entry.get("missed") or [] if item_key(m)}
    c["missed"] = len(missed - found)
    return c


def zero_counts(c) -> dict:
    """All five counts, zeros included (Counter arithmetic drops them)."""
    return {k: int(c.get(k, 0)) for k in VERDICTS + ("missed",)}


def prf(c: Counter | dict, lenient: bool = False) -> dict[str, float | None]:
    """Precision, recall, F1 from counts; None when a denominator is zero."""
    extracted = c["ok"] + c["noise"] + c["absent"] + (0 if lenient else c["dup"])
    p = c["ok"] / extracted if extracted else None
    r = c["ok"] / (c["ok"] + c["missed"]) if (c["ok"] + c["missed"]) else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and (p + r) else (
        0.0 if p is not None and r is not None else None)
    return {"precision": p, "recall": r, "f1": f}


def years_outcome(predicted: float | None, gold: float | None,
                  tolerance: float = YEARS_TOLERANCE) -> dict:
    """One CV: value given, value exists, correct, absolute error."""
    given, exists = predicted is not None, gold is not None
    error = abs(predicted - gold) if given and exists else None
    return {"given": given, "exists": exists,
            "correct": bool(error is not None and error <= tolerance + 1e-9),
            "both_unknown": not given and not exists, "abs_error": error}


def years_metrics(outcomes: list[dict]) -> dict:
    given = sum(o["given"] for o in outcomes)
    exists = sum(o["exists"] for o in outcomes)
    correct = sum(o["correct"] for o in outcomes)
    p = correct / given if given else None
    r = correct / exists if exists else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    errors = [o["abs_error"] for o in outcomes if o["abs_error"] is not None]
    return {"n": len(outcomes), "given": given, "exists": exists, "correct": correct,
            "precision": p, "recall": r, "f1": f,
            "accuracy": (correct + sum(o["both_unknown"] for o in outcomes)) / len(outcomes)
                        if outcomes else None,
            "mae": float(np.mean(errors)) if errors else None,
            "median_abs_error": float(np.median(errors)) if errors else None,
            "max_abs_error": max(errors) if errors else None}


# ---------------------------------------------------------------- bootstrap
def _interval(samples: list[float]) -> tuple[float, float] | None:
    s = [x for x in samples if x is not None and not math.isnan(x)]
    if not s:
        return None
    a = (1 - LEVEL) / 2
    lo, hi = np.quantile(s, [a, 1 - a])
    return float(lo), float(hi)


def bootstrap_counts(per_cv: list[Counter], metric: str, lenient: bool = False,
                     n_boot: int = N_BOOT, seed: int = SEED) -> tuple[float, float] | None:
    """Interval of a pooled (micro) metric, resampling CVs with replacement."""
    if not per_cv:
        return None
    rng = np.random.default_rng(seed)
    keys = VERDICTS + ("missed",)
    m = np.array([[c[k] for k in keys] for c in per_cv], dtype=float)
    out = []
    for idx in rng.integers(0, len(per_cv), size=(n_boot, len(per_cv))):
        out.append(prf(dict(zip(keys, m[idx].sum(axis=0))), lenient)[metric])
    return _interval(out)


def bootstrap_mean(values: list[float], n_boot: int = N_BOOT, seed: int = SEED):
    x = np.array([v for v in values if v is not None], dtype=float)
    if x.size == 0:
        return None
    rng = np.random.default_rng(seed)
    return _interval(list(x[rng.integers(0, x.size, size=(n_boot, x.size))].mean(axis=1)))


# ---------------------------------------------------------------- scoring
def score(labels: dict, kit_cvs: dict[str, dict], tolerance: float = YEARS_TOLERANCE) -> dict:
    """All metrics from an export. Only fields marked done are scored.

    kit_cvs: {cv_key: kit entry}, for the parser's years, sector and language.
    """
    per_field: dict[str, dict[str, Counter]] = {f: {} for f in LIST_FIELDS}
    years: dict[str, dict] = {}
    errors = []
    for key, entry in sorted((labels.get("cvs") or {}).items()):
        if key not in kit_cvs:
            continue
        kc = kit_cvs[key]
        for field in LIST_FIELDS:
            f = (entry.get("fields") or {}).get(field)
            if not f or not f.get("done"):
                continue
            per_field[field][key] = field_counts(f)
            for v in f.get("verdicts") or []:
                if v.get("verdict") in ("noise", "absent", "dup"):
                    errors.append({"cv_key": key, "sector": kc["sector"], "field": field,
                                   "error": v["verdict"], "item": v.get("item")})
            found = {item_key(v.get("item")) for v in f.get("verdicts") or [] if v.get("verdict") == "ok"}
            for m in dict.fromkeys(item_key(x) for x in f.get("missed") or []):
                if m and m not in found:
                    original = next(x for x in f["missed"] if item_key(x) == m)
                    errors.append({"cv_key": key, "sector": kc["sector"], "field": field,
                                   "error": "missed", "item": original})
        y = entry.get("years") or {}
        if y.get("done"):
            gold = None if y.get("unknown") else y.get("gold")
            years[key] = {**years_outcome(kc.get("years"), gold, tolerance),
                          "predicted": kc.get("years"), "gold": gold}

    fields = {}
    for field, cvs in per_field.items():
        if not cvs:
            continue
        counts = Counter({k: 0 for k in VERDICTS + ("missed",)})
        for c in cvs.values():
            counts.update(c)
        per_cv_f1 = {k: prf(c)["f1"] for k, c in cvs.items()}
        fields[field] = {
            "n_cvs": len(cvs), "counts": dict(counts),
            "micro": prf(counts), "micro_lenient": prf(counts, lenient=True),
            "ci": {m: bootstrap_counts(list(cvs.values()), m) for m in ("precision", "recall", "f1")},
            "macro_f1": float(np.mean([v for v in per_cv_f1.values() if v is not None]))
                        if any(v is not None for v in per_cv_f1.values()) else None,
            "macro_f1_ci": bootstrap_mean(list(per_cv_f1.values())),
            "per_cv": {k: {**zero_counts(c), **prf(c)} for k, c in cvs.items()},
        }

    zero = {k: 0 for k in VERDICTS + ("missed",)}
    by_sector, by_language = defaultdict(lambda: Counter(zero)), defaultdict(lambda: Counter(zero))
    for k, c in per_field["skills"].items():
        by_sector[kit_cvs[k]["sector"] or "Unassigned"].update(c)
        by_language[kit_cvs[k]["language"] or "unknown"].update(c)

    return {
        "fields": fields,
        "years": {**years_metrics(list(years.values())), "tolerance": tolerance,
                  "per_cv": years} if years else None,
        "skills_by_sector": {s: {"n_cvs": sum(kit_cvs[k]["sector"] == s for k in per_field["skills"]),
                                 **dict(c), **prf(c)} for s, c in sorted(by_sector.items())},
        "skills_by_language": {lang: {**dict(c), **prf(c)} for lang, c in sorted(by_language.items())},
        "errors": errors,
        "error_types": {f"{f}/{t}": n for (f, t), n in
                        Counter((e["field"], e["error"]) for e in errors).most_common()},
    }


# ---------------------------------------------------------------- LaTeX
FIELD_NAMES = {"skills": "Skills", "experiences": "Positions",
               "education": "Degrees", "languages": "Spoken languages"}


def _f(x, digits: int = 3) -> str:
    return "--" if x is None else f"{x:.{digits}f}"


def _ci(ci) -> str:
    return "" if not ci else f" {{\\scriptsize[{ci[0]:.2f}, {ci[1]:.2f}]}}"


def latex_summary(result: dict) -> str:
    rows = []
    for field in LIST_FIELDS:
        r = result["fields"].get(field)
        if not r:
            continue
        c = r["counts"]
        extracted = c["ok"] + c["noise"] + c["absent"] + c["dup"]
        rows.append(f"    {FIELD_NAMES[field]} & {r['n_cvs']} & {extracted} & {c['ok'] + c['missed']} & "
                    f"{_f(r['micro']['precision'])} & {_f(r['micro']['recall'])} & "
                    f"{_f(r['micro']['f1'])}{_ci(r['ci']['f1'])} \\\\")
    y = result.get("years")
    if y:
        rows.append(f"    Years ($\\pm${y['tolerance']:g} yr) & {y['n']} & {y['given']} & "
                    f"{y['exists']} & {_f(y['precision'])} & {_f(y['recall'])} & {_f(y['f1'])} \\\\")
    n = max([r["n_cvs"] for r in result["fields"].values()] + [y["n"] if y else 0])
    return "\n".join([
        "\\begin{table}[H]",
        "  \\centering",
        "  \\small",
        f"  \\caption{{CV parsing quality on hand-corrected profiles ($n = {n}$ CVs; pooled counts, "
        "F1 with its 95\\% bootstrap interval)}",
        "  \\label{tab:parsing-eval}",
        "  \\setlength{\\tabcolsep}{4pt}",
        "  \\begin{tabular}{@{}lrrrccc@{}}",
        "    \\toprule",
        "    \\textbf{Field} & \\textbf{CVs} & \\textbf{Extracted} & \\textbf{Gold} & "
        "\\textbf{Precision} & \\textbf{Recall} & \\textbf{F1} \\\\",
        "    \\midrule",
        *rows,
        "    \\bottomrule",
        "  \\end{tabular}",
        "\\end{table}",
        "",
    ])


def latex_per_cv(result: dict, kit_cvs: dict[str, dict]) -> str:
    skills = result["fields"].get("skills", {}).get("per_cv", {})
    years = (result.get("years") or {}).get("per_cv", {})
    keys = sorted(set(skills) | set(years), key=lambda k: (kit_cvs[k]["sector"], k))
    lang = {"fr": "FR", "en": "EN"}
    rows = []
    for k in keys:
        s, y = skills.get(k), years.get(k)
        yp = "--" if not y or y["predicted"] is None else f"{y['predicted']:.1f}"
        yg = "--" if not y or y["gold"] is None else f"{y['gold']:.1f}"
        sector = kit_cvs[k]["sector"].replace("&", "\\&")
        language = lang.get(kit_cvs[k]["language"], kit_cvs[k]["language"])
        rows.append(
            f"    {sector} & {language} & "
            + (f"{s['ok'] + s['noise'] + s['absent'] + s['dup']} & {s['ok']} & {s['missed']} & "
               f"{_f(s['precision'], 2)} & {_f(s['recall'], 2)} & {_f(s['f1'], 2)}" if s else "-- & -- & -- & -- & -- & --")
            + f" & {yp} & {yg} \\\\")
    return "\n".join([
        "\\begin{table}[H]",
        "  \\centering",
        "  \\small",
        "  \\caption{Skill extraction and years of experience per annotated CV}",
        "  \\label{tab:parsing-per-cv}",
        "  \\setlength{\\tabcolsep}{4pt}",
        "  \\begin{tabular}{@{}>{\\raggedright\\arraybackslash}p{3.2cm}lrrrcccrr@{}}",
        "    \\toprule",
        "    & & \\multicolumn{6}{c}{\\textbf{Skills}} & \\multicolumn{2}{c}{\\textbf{Years}} \\\\",
        "    \\cmidrule(lr){3-8} \\cmidrule(l){9-10}",
        "    \\textbf{Sector} & \\textbf{Lang.} & \\textbf{Extr.} & \\textbf{OK} & \\textbf{Missed} & "
        "\\textbf{P} & \\textbf{R} & \\textbf{F1} & \\textbf{Parser} & \\textbf{Gold} \\\\",
        "    \\midrule",
        *rows,
        "    \\bottomrule",
        "  \\end{tabular}",
        "\\end{table}",
        "",
    ])
