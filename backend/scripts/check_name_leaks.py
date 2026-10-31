"""Independent check that no candidate name survives in the parsed CVs.

Unlike the redaction audit in cv_stats.py, this script does not reuse the
redaction rules: it collects name candidates straight from the ORIGINAL files
(the local part of every email address, and the words of short lines at the top
of the first page), then searches every parsed profile (data/cvs/parsed/cv_*.json)
for them. index.json is skipped: it maps ids to file names and holds names by design.

Nothing is modified. Each hit is printed with its context so a human can judge it;
words found in many CVs are flagged as common vocabulary.

Usage (from backend/):
    python -m scripts.check_name_leaks
    python -m scripts.check_name_leaks --originals ../data/cvs --parsed ../data/cvs/parsed

Result on the 34-CV test set (31/10/2026): no candidate name in any profile; the only
name-like matches were place or company names (Ben Arous, Lycee Mohamed Brahmi,
Cabinet Ben Youssef).
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import docx
import pymupdf

ROOT = Path(__file__).resolve().parents[2]
CVS_DIR = ROOT / "data" / "cvs"
PARSED_DIR = CVS_DIR / "parsed"

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
STOPWORDS = {
    "curriculum", "vitae", "resume", "profile", "profil", "contact", "email",
    "phone", "tel", "address", "adresse", "tunis", "tunisia", "tunisie",
    "engineer", "ingenieur", "ingenieure", "developer", "developpeur",
    "developpeuse", "student", "etudiant", "etudiante", "manager", "assistant",
    "assistante", "data", "science", "full", "stack", "software", "senior",
    "junior", "stagiaire", "intern", "gmail", "yahoo", "hotmail", "outlook",
    "linkedin", "github", "com", "the", "and", "les", "des",
}
COMMON_THRESHOLD = 5  # a word found in more profiles than this is vocabulary


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def first_page_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        with pymupdf.open(path) as doc:
            return doc[0].get_text() if len(doc) else ""
    if path.suffix.lower() == ".docx":
        return "\n".join(p.text for p in docx.Document(path).paragraphs[:40])
    return ""


def name_tokens(text: str) -> dict[str, str]:
    """Return {token: 'email' | 'header'} name candidates from a CV's first page."""
    tokens: dict[str, str] = {}
    for email in EMAIL_RE.findall(text):
        for part in re.split(r"[._\-+\d]+", norm(email.split("@")[0])):
            if len(part) >= 3 and part.isalpha() and part not in STOPWORDS:
                tokens[part] = "email"
    lines = [line.strip() for line in text.splitlines() if line.strip()][:6]
    for line in lines:
        words = re.findall(r"[^\W\d_]{3,}", line)
        if 1 <= len(words) <= 4:  # name lines are short
            for word in words:
                if word[0].isupper() and norm(word) not in STOPWORDS:
                    tokens.setdefault(norm(word), "header")
    return tokens


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--originals", type=Path, default=CVS_DIR)
    ap.add_argument("--parsed", type=Path, default=PARSED_DIR)
    args = ap.parse_args()

    originals = sorted(p for p in args.originals.iterdir()
                       if p.suffix.lower() in {".pdf", ".docx"})
    parsed = sorted(args.parsed.glob("cv_*.json"))
    print(f"{len(originals)} original CVs, {len(parsed)} parsed profiles\n")
    if not originals or not parsed:
        raise SystemExit("Nothing to compare: check --originals and --parsed.")

    origin = defaultdict(set)  # token -> kinds ('email', 'header')
    for path in originals:
        try:
            for token, kind in name_tokens(first_page_text(path)).items():
                origin[token].add(kind)
        except Exception as exc:  # unreadable file: report and continue
            print(f"! could not read {path.name}: {exc}")

    texts = {p.stem: norm(json.dumps(json.loads(p.read_text(encoding="utf-8")),
                                     ensure_ascii=False)) for p in parsed}
    hits = 0
    for token, kinds in sorted(origin.items()):
        pattern = re.compile(rf"\b{re.escape(token)}\b")
        found_in = [cv for cv, text in texts.items() if pattern.search(text)]
        if not found_in or len(found_in) > COMMON_THRESHOLD:
            continue
        for cv in found_in:
            m = pattern.search(texts[cv])
            snippet = texts[cv][max(0, m.start() - 40): m.end() + 40].replace("\n", " ")
            print(f"{cv:<12} '{token}' [{','.join(sorted(kinds))}]  ...{snippet}...")
            hits += 1
    print(f"\n{len(origin)} name candidates checked, {hits} match(es) to review "
          f"(words found in more than {COMMON_THRESHOLD} profiles skipped).")


if __name__ == "__main__":
    main()
