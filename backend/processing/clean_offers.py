"""
Clean scraped job offers: HTML removal, text normalization, language
detection and duplicate flagging.

Input : data/offers/keejob.jsonl          (one scraped offer per line)
Output: data/offers/offers_clean.jsonl    (one cleaned offer per line)
        data/offers/cleaning_report.json  (counts reused in the report)

The output is rebuilt from the full input on every run, so the script is
idempotent and can be re-run after each scraping pass. Duplicates are
flagged, never deleted, so they stay countable for data understanding.

Usage:
    python backend/processing/clean_offers.py
    python backend/processing/clean_offers.py --inputs data/offers/keejob.jsonl data/offers/tuniemploi.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup
from langdetect import DetectorFactory, LangDetectException, detect

DetectorFactory.seed = 0  # langdetect is randomized; a fixed seed makes runs reproducible

ROOT = Path(__file__).resolve().parents[2]
OFFERS_DIR = ROOT / "data" / "offers"
DEFAULT_INPUTS = [OFFERS_DIR / "keejob.jsonl"]
OUTPUT = OFFERS_DIR / "offers_clean.jsonl"
REPORT = OFFERS_DIR / "cleaning_report.json"

# Keys used by the scraper's records. Adjust here if the schema uses other names.
F_ID, F_URL, F_TITLE, F_COMPANY = "id", "url", "title", "company"
F_LOCATION, F_DESCRIPTION, F_DATE = "location", "description", "published_at"
F_CITY = "city"
TEXT_FIELDS = (F_TITLE, F_COMPANY, F_LOCATION, F_DESCRIPTION, "contract_type")
LIST_FIELDS = ("skills",)

MIXED_MIN_SHARE = 0.20            # minority fr/en share above which an offer is "mixed"
TITLE_JACCARD = 0.80              # duplicate thresholds (see flag_duplicates)
DESC_JACCARD = 0.85

BLOCK_TAGS = ["p", "div", "br", "li", "ul", "ol", "tr", "table", "section",
              "h1", "h2", "h3", "h4", "h5", "h6"]
ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
BULLETS = re.compile(r"^(?:[•●▪◦‣∙·*–\-\uf0b7\uf0a7\uf0d8]\s*)+")

log = logging.getLogger("clean_offers")


# ---------------------------------------------------------------- cleaning
def clean_text(value):
    """Turn an HTML or plain-text field into normalized plain text.

    Line structure is kept (one block or list item per line) because later
    steps split descriptions into sections and chunks. Case and accents are
    kept: embedding models are trained on natural text.
    """
    if not isinstance(value, str):
        return value
    text = html.unescape(value)  # JSON-LD often carries escaped HTML (&lt;p&gt;)
    if re.search(r"<[a-zA-Z/][^>]*>", text):
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.find_all(BLOCK_TAGS):
            tag.insert_before("\n- " if tag.name == "li" else "\n")
            tag.insert_after("\n")
        text = soup.get_text()
    text = unicodedata.normalize("NFKC", text)  # non-breaking spaces, ligatures
    text = ZERO_WIDTH.sub("", text)
    lines = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        line = BULLETS.sub("- ", line).strip()
        if line and line != "-":
            lines.append(line)
    return "\n".join(lines)


# ------------------------------------------------------- language detection
def detect_language(text: str) -> tuple[str, dict[str, float]]:
    """Return (language, shares) where language is fr, en, ar, mixed or unknown.

    Detection runs per line and is weighted by word count, so a French offer
    with an English requirements list is labeled "mixed" instead of being
    forced into one language. Every detected language is counted: the
    catalog also holds offers written in Italian (call centers), and the
    occasional misdetected short line stays a small minority share.
    """
    segments = [s for s in text.splitlines() if len(s.split()) >= 4]
    if not segments and len(text.split()) >= 3:
        segments = [text]
    words = Counter()
    for seg in segments:
        try:
            lang = detect(seg)
        except LangDetectException:
            continue
        words[lang] += len(seg.split())
    total = sum(words.values())
    if total == 0:
        return "unknown", {}
    shares = {lang: round(n / total, 3) for lang, n in words.most_common()}
    if min(shares.get("fr", 0), shares.get("en", 0)) >= MIXED_MIN_SHARE:
        return "mixed", shares
    return next(iter(shares)), shares


# ------------------------------------------------------------ deduplication
def norm_key(text) -> str:
    """Lowercase, accent-free, punctuation-free form used only for comparisons."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", text).strip()


def shingles(text, n: int = 3) -> set[str]:
    words = norm_key(text).split()
    if len(words) < n:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


KEY_CANDIDATES = ("offer_key", F_ID, "offer_id", "job_id", F_URL, "source_url", "link")


def offer_key(offer: dict) -> str:
    """Unique key of an offer: its id or source URL, else a hash of
    title + company + date (the fallback key defined in the specification)."""
    for field in KEY_CANDIDATES:
        if offer.get(field):
            return str(offer[field])
    basis = "|".join(norm_key(offer.get(f)) for f in (F_TITLE, F_COMPANY, F_DATE))
    if not basis.strip("|"):
        raise ValueError(f"Offer without id, URL, title, company or date: keys={sorted(offer)}")
    return "h:" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


def _sort_date(value) -> str:
    """ISO date string for ordering; accepts ISO and dd/mm/yyyy."""
    value = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _recency(offer: dict) -> tuple[str, int]:
    return _sort_date(offer.get(F_DATE)), len(offer.get(F_DESCRIPTION) or "")


def flag_duplicates(offers: list[dict], locked: dict[str, tuple[bool, str | None]] | None = None) -> int:
    """Flag reposted offers; return how many were flagged.

    locked: {offer_key: (is_duplicate, duplicate_of)} of the offers already
    published by a previous run. Their flags never change, so the ids that
    feedback, saved offers and the frozen evaluation catalogue reference stay
    valid. A new offer in a cluster that holds a locked canonical offer is
    flagged as a duplicate of it ("first seen stays canonical"); clusters of
    new offers only follow the rule below. Without `locked`, every flag is
    recomputed (the behaviour of the first, batch cleaning).

    Blocking: only offers of the same company are compared (by title when the
    company is missing), which keeps comparisons cheap and works across sites.
    Two offers are duplicates when they are in the same city and their titles
    AND descriptions are near-identical: the title test avoids merging a
    company's template offers for different jobs, and the city test keeps the
    same job posted for several cities, which are distinct openings for a
    candidate. The most recent offer of each cluster is kept as canonical.
    """
    blocks = defaultdict(list)
    for i, o in enumerate(offers):
        key = norm_key(o.get(F_COMPANY)) or "title:" + norm_key(o.get(F_TITLE))
        blocks[key].append(i)

    parent = list(range(len(offers)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for idxs in blocks.values():
        if len(idxs) < 2:
            continue
        cities = {i: norm_key(offers[i].get(F_CITY) or offers[i].get(F_LOCATION)) for i in idxs}
        titles = {i: set(norm_key(offers[i].get(F_TITLE)).split()) for i in idxs}
        descs = {i: shingles(offers[i].get(F_DESCRIPTION)) for i in idxs}
        for pos, a in enumerate(idxs):
            for b in idxs[pos + 1:]:
                if cities[a] and cities[b] and cities[a] != cities[b]:
                    continue
                if (jaccard(titles[a], titles[b]) >= TITLE_JACCARD
                        and jaccard(descs[a], descs[b]) >= DESC_JACCARD):
                    parent[find(a)] = find(b)

    clusters = defaultdict(list)
    for i in range(len(offers)):
        clusters[find(i)].append(i)

    locked = locked or {}
    keys = [offer_key(o) for o in offers]
    flagged = 0
    for members in clusters.values():
        old = [i for i in members if keys[i] in locked]
        new = [i for i in members if keys[i] not in locked]
        for i in old:
            offers[i]["is_duplicate"], offers[i]["duplicate_of"] = locked[keys[i]]
            flagged += bool(offers[i]["is_duplicate"])
        if not new:
            continue
        old_canonical = [i for i in old if not locked[keys[i]][0]]
        if old_canonical:
            canonical = max(old_canonical, key=lambda i: _recency(offers[i]))
        else:
            canonical = max(new, key=lambda i: _recency(offers[i]))
        for i in new:
            is_dup = i != canonical
            offers[i]["is_duplicate"] = is_dup
            offers[i]["duplicate_of"] = keys[canonical] if is_dup else None
            flagged += is_dup
    return flagged


def load_locked_flags(path: Path) -> dict[str, tuple[bool, str | None]]:
    """Duplicate flags of a previous cleaning output, keyed by offer key ({} if none)."""
    locked: dict[str, tuple[bool, str | None]] = {}
    if not path.exists():
        return locked
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                if "is_duplicate" in rec:
                    locked[offer_key(rec)] = (bool(rec["is_duplicate"]), rec.get("duplicate_of"))
    return locked


# --------------------------------------------------------------- pipeline
def load(paths: list[Path]) -> tuple[list[dict], int]:
    """Read JSONL files; the same offer seen twice keeps its last version."""
    by_key, raw = {}, 0
    for path in paths:
        with path.open(encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("%s:%d invalid JSON, skipped", path.name, n)
                    continue
                raw += 1
                rec.setdefault("source", path.stem)
                by_key[offer_key(rec)] = rec
    return list(by_key.values()), raw


def clean_offer(rec: dict) -> dict:
    for field in TEXT_FIELDS:
        if field in rec:
            rec[field] = clean_text(rec[field])
    for field in LIST_FIELDS:
        if isinstance(rec.get(field), list):
            rec[field] = [s for s in (clean_text(x) for x in rec[field]) if s]
    text = f"{rec.get(F_TITLE) or ''}\n{rec.get(F_DESCRIPTION) or ''}"
    rec["language"], rec["language_shares"] = detect_language(text)
    rec["description_words"] = len((rec.get(F_DESCRIPTION) or "").split())
    return rec


def build_report(offers: list[dict], raw: int, flagged: int) -> dict:
    words = [o["description_words"] for o in offers if not o["is_duplicate"]]
    missing = {f: sum(1 for o in offers if not o.get(f))
               for f in (F_TITLE, F_COMPANY, F_LOCATION, F_DESCRIPTION, F_DATE)}
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "input_records": raw,
        "unique_records": len(offers),
        "repeated_records": raw - len(offers),
        "duplicates_flagged": flagged,
        "offers_kept": len(offers) - flagged,
        "languages_kept": dict(Counter(o["language"] for o in offers if not o["is_duplicate"])),
        "missing_fields": missing,
        "anonymous_company": sum(1 for o in offers if o.get("company_anonymous")),
        "description_words_kept": {
            "min": min(words, default=0), "median": statistics.median(words) if words else 0,
            "mean": round(statistics.mean(words), 1) if words else 0, "max": max(words, default=0),
        },
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--inputs", nargs="+", type=Path, default=DEFAULT_INPUTS)
    parser.add_argument("--recompute-duplicates", action="store_true",
                        help="ignore the flags of the previous output and recompute them all")
    args = parser.parse_args()
    run(args.inputs, recompute_duplicates=args.recompute_duplicates)


def run(inputs: list[Path], recompute_duplicates: bool = False) -> dict:
    """Clean the input files into OUTPUT and REPORT; return the report."""
    locked = {} if recompute_duplicates else load_locked_flags(OUTPUT)
    offers, raw = load(inputs)
    if not offers:
        raise SystemExit("No offers found in the input files.")
    for field in (F_TITLE, F_DESCRIPTION):
        if not any(field in o for o in offers):
            log.warning("Field '%s' absent from every record: check the F_* names.", field)

    offers = [clean_offer(o) for o in offers]
    flagged = flag_duplicates(offers, locked)

    tmp = OUTPUT.with_suffix(".tmp")   # written aside, then swapped: a crash never truncates OUTPUT
    with tmp.open("w", encoding="utf-8") as f:
        for o in offers:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    tmp.replace(OUTPUT)
    report = build_report(offers, raw, flagged)
    report["new_offers"] = sum(offer_key(o) not in locked for o in offers)
    report["duplicate_flags_locked"] = len(locked)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if raw > 10 and len(offers) < 0.5 * raw:
        log.warning("Only %d unique offers out of %d records: check the offer key "
                    "fields (KEY_CANDIDATES).", len(offers), raw)
    log.info("%d records read, %d unique, %d duplicates flagged, %d kept",
             raw, len(offers), flagged, report["offers_kept"])
    log.info("Languages (kept offers): %s", report["languages_kept"])
    log.info("Written %s and %s", OUTPUT.relative_to(ROOT), REPORT.relative_to(ROOT))
    return report


if __name__ == "__main__":
    main()