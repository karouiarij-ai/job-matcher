"""Quality diagnostic of the parsed CVs, safe to share (no personal content).

For each CV parsed by cv_parse.py --batch, prints:
- one summary line: sections found, truncation, number of skills, years;
- the extracted skills (skills are not personal identifiers);
- for CVs whose years of experience are 0 or unknown: every line of the
  experience section that contains a year, with each word replaced by "w"
  unless it is a month or a date word ("Present", "Depuis"...). This keeps
  the date format visible and hides company names and job content.
  A line is marked OK if cv_dates finds a date range in it, -- otherwise;
- for CVs with no experience section: the lines that look like headings, to
  see which heading the section splitter did not recognize.

Usage (from the job-matcher folder):
    python backend/processing/cv_diagnose.py data/cvs data/cvs/parsed
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

from processing.cv_dates import MONTHS, _normalize, find_periods
from processing.cv_sections import heading_key, redact_contact, split_sections
from processing.cv_text import extract_cv_text

YEAR = re.compile(r"(?:19|20)\d{2}")
DATE_WORDS = {
    "present", "current", "now", "today", "ongoing", "since", "from", "to", "until",
    "aujourd", "hui", "actuel", "actuellement", "depuis", "du", "au", "a", "de", "en",
    "cours", "ce", "jour", "date", "et",
}


def mask(line: str) -> str:
    """Keep digits, punctuation, month and date words; replace other words by 'w'."""
    out = []
    for token in re.findall(r"\w+|[^\w\s]", line):
        norm = _normalize(token).rstrip(".")
        if token.isdigit() or not token[0].isalnum() or norm in MONTHS or norm in DATE_WORDS:
            out.append(token)
        else:
            out.append("w")
    return " ".join(out)


def heading_candidates(text: str) -> list[str]:
    """Short lines without digits that look like section headings.

    The first lines are skipped: that is where a name the redaction missed would be.
    """
    found = []
    for line in text.splitlines()[5:]:
        line = line.strip()
        words = line.rstrip(":").split()
        if not words or len(words) > 5 or any(c.isdigit() for c in line) or "@" in line:
            continue
        if line.isupper() or line.endswith(":"):
            found.append(line)
    return found


HEADING_STEMS = (
    "exper", "parcours", "career", "carriere", "emploi", "work", "professi", "stage", "intern",
    "formation", "education", "etude", "diplom", "cursus", "academ", "competen", "skill",
    "langue", "language", "projet", "project", "certif", "profil", "summary", "resume",
    "about", "propos", "interet", "interest", "loisir", "hobb", "technolog", "outil", "tool",
    "qualification", "reference", "contact", "aptitude", "savoir", "atout",
)
STOP_WORDS = {"l", "d", "de", "des", "du", "la", "le", "les", "et", "en", "mes", "my", "of",
              "and", "a", "au", "aux", "sur", "moi", "me"}
SPACED_LETTERS = re.compile(r"^(?:\S\s){3,}\S$")


def mask_heading(line: str) -> str:
    """Keep heading words, stop words and symbols; replace other words by 'w'."""
    out = []
    for token in re.findall(r"\w+|[^\w\s]", line):
        norm = _normalize(token)
        keep = (not token[0].isalnum() or norm in STOP_WORDS
                or any(stem in norm for stem in HEADING_STEMS))
        out.append(token if keep else "w")
    return " ".join(out)


def detail(text: str) -> None:
    """Heading-like lines and year lines, each with the section it falls in."""
    section = "header"
    for line in text.splitlines():
        stripped = line.strip()
        key = heading_key(line)
        if key:
            section = key
        norm = _normalize(stripped)
        words = stripped.split()
        looks_like_heading = (0 < len(words) <= 8 and any(s in norm for s in HEADING_STEMS)) \
            or bool(SPACED_LETTERS.match(stripped))
        if key or looks_like_heading:
            mark = f"HEADING->{key}" if key else "not a heading"
            shown = mask_heading(stripped)
            if SPACED_LETTERS.match(stripped):
                shown = "spaced letters: " + mask_heading(stripped.replace(" ", ""))
            print(f"    [{section:>14}] {mark:<24} {ascii(shown)}")
        elif YEAR.search(stripped):
            status = "OK" if find_periods(stripped, date.today()) else "--"
            print(f"    [{section:>14}] year line {status:<14} {mask(stripped)}")


def main(cv_folder: Path, parsed_folder: Path) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    index = json.loads((parsed_folder / "index.json").read_text(encoding="utf-8"))
    today = date.today()

    for cid, file_name in sorted(index.items()):
        profile = json.loads((parsed_folder / f"{cid}.json").read_text(encoding="utf-8"))
        meta = profile["parse_meta"]
        years = profile["years_of_experience"]
        print(f"\n{cid} method={meta.get('text_method')} truncated={meta['truncated']} "
              f"skills={len(profile['skills'])} experiences={len(profile['experiences'])} "
              f"years={years}")
        print(f"  sections: {', '.join(meta['sections'])}")
        print(f"  skills: {' | '.join(profile['skills'])}")

        if years not in (None, 0, 0.0):
            continue
        text, contact = redact_contact(extract_cv_text(str(cv_folder / file_name)).text)
        if contact.name is None:
            print("  warning: no name detected at the top of this CV")
        experience = split_sections(text).get("experience")
        if experience is None:
            print("  no experience section; heading-like lines:")
            for line in heading_candidates(text):
                print(f"    {line}")
            continue
        print("  experience lines with a year (OK = date range recognized):")
        for line in experience.splitlines():
            if YEAR.search(line):
                status = "OK" if find_periods(line, today) else "--"
                print(f"    {status}  {mask(line)}")


def main_detail(cv_folder: Path, parsed_folder: Path, ids: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    index = json.loads((parsed_folder / "index.json").read_text(encoding="utf-8"))
    for cid in ids:
        text, _ = redact_contact(extract_cv_text(str(cv_folder / index[cid])).text)
        print(f"\n{cid}  ({len(text.splitlines())} lines)")
        detail(text)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Quality diagnostic of the parsed CVs")
    parser.add_argument("cvs", nargs="?", default="data/cvs")
    parser.add_argument("parsed", nargs="?")
    parser.add_argument("--detail", nargs="+", metavar="CV_ID",
                        help="show heading-like lines and year lines of these CVs")
    args = parser.parse_args()
    folder = Path(args.cvs)
    parsed = Path(args.parsed) if args.parsed else folder / "parsed"
    if args.detail:
        main_detail(folder, parsed, args.detail)
    else:
        main(folder, parsed)
