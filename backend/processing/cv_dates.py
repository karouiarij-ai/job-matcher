"""Find the date ranges of a CV's experience section and compute the years of experience.

Rule-based, no LLM: dates are easy for rules and unreliable for a small model.
Handles English and French ("Aug 2023 - Present", "Sept. 2021 - Févr. 2022",
"08/2023 - 06/2024", "2018 - 2021", "Mars 2022 - Aujourd'hui", "12 Jan 2023",
"01/03/2022 - 31/05/2022", and a year written once: "Février – Juillet 2026").
A single date without a range ("Août 2021") is not counted: its duration is unknown.

Overlapping ranges are merged, so two jobs held in parallel are counted once.
A year without a month starts in January and ends in December; a range cannot
end after today (a planned end date does not count as experience).

Usage:
    python backend/processing/cv_dates.py path/to/cv.pdf
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

MONTHS = {
    "january": 1, "jan": 1, "janvier": 1, "janv": 1,
    "february": 2, "feb": 2, "fevrier": 2, "fev": 2, "fevr": 2,
    "march": 3, "mar": 3, "mars": 3,
    "april": 4, "apr": 4, "avril": 4, "avr": 4,
    "may": 5, "mai": 5,
    "june": 6, "jun": 6, "juin": 6,
    "july": 7, "jul": 7, "juillet": 7, "juil": 7,
    "august": 8, "aug": 8, "aout": 8,
    "september": 9, "sep": 9, "sept": 9, "septembre": 9,
    "october": 10, "oct": 10, "octobre": 10,
    "november": 11, "nov": 11, "novembre": 11,
    "december": 12, "dec": 12, "decembre": 12,
}

# Matched on accent-free lowercase text.
PRESENT_WORDS = ["present", "presente", "actuel", "actuelle", "actuellement", "en cours",
                 "current", "currently", "now", "ongoing", "maintenant", "ce jour", "a ce jour"]

_MONTHS_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_PRESENT_ALT = ("|".join(w.replace(" ", r"\s+") for w in sorted(PRESENT_WORDS, key=len, reverse=True))
                + r"|aujourd['’]?\s?hui")
_YEAR = r"(?<!\d)(?:19|20)\d{2}(?!\d)"
_DAY = r"(?:(?<!\d)(?:0?[1-9]|[12]\d|3[01])\s+)?"            # optional day: "12 Jan 2023"
_MONTH_WORD = rf"\b(?:{_MONTHS_ALT})\b\.?"
_POINT = (rf"(?:{_DAY}{_MONTH_WORD}\s*{_YEAR}"                  # Aug 2023, sept. 2021, 12 jan 2023
          rf"|(?<!\d)(?:0?[1-9]|[12]\d|3[01])\s*[/.]\s*(?:0?[1-9]|1[0-2])\s*[/.]\s*{_YEAR}"
          #                                                     # 31/05/2022
          rf"|(?<!\d)(?:0?[1-9]|1[0-2])\s*[/.]\s*{_YEAR}"      # 08/2023
          rf"|{_YEAR}"                                          # 2023
          rf"|\b(?:{_PRESENT_ALT})\b)")                         # present, aujourd'hui
_SEP = r"\s*(?:[-–—]|\b(?:to|a|au|jusqu['’]?a)\b)\s*"
RANGE = re.compile(rf"(?P<start>{_POINT}){_SEP}(?P<end>{_POINT})")
# "Février – Juillet 2026": the year is written once, after the second month.
SHARED_YEAR = re.compile(
    rf"(?P<smonth>{_DAY}{_MONTH_WORD}){_SEP}(?P<end>{_DAY}{_MONTH_WORD}\s*{_YEAR})")
_DMY = re.compile(r"(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[/.]\s*(?:19|20)\d{2}")
PRESENT_RE = re.compile(rf"(?:{_PRESENT_ALT})")


def normalize_text(text: str) -> str:
    """Accent-free lowercase text, in which find_ranges reports its spans."""
    return _normalize(text)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _index(text: str, role: str, current: int) -> int:
    """Month index (year * 12 + month - 1) of a date written in the CV."""
    text = text.strip()
    if PRESENT_RE.fullmatch(text):
        return current
    year = int(re.search(r"(?:19|20)\d{2}", text).group())
    word = re.search(r"[a-z]+", text)
    dmy = _DMY.fullmatch(text)
    numeric = re.match(r"(\d{1,2})\s*[/.]", text)
    if word:
        month = MONTHS[word.group()]
    elif dmy:
        month = int(dmy.group(2))
    elif numeric:
        month = int(numeric.group(1))
    else:
        month = 1 if role == "start" else 12
    index = year * 12 + month - 1
    return min(index, current) if role == "end" else index


def find_periods(text: str, today: date | None = None) -> list[tuple[int, int]]:
    """Every valid date range found in the text, as (start, end) month indexes."""
    return [(start, end) for start, end, _ in find_ranges(text, today)]


def find_ranges(text: str, today: date | None = None) -> list[tuple[int, int, tuple[int, int]]]:
    """Like find_periods, with where each range is written: (start, end, (from, to)).

    The character span is in the accent-free lowercase text (normalize_text),
    whose length can differ from the original's. It lets the profile review
    screen attach each range to the position written next to it.
    """
    today = today or date.today()
    current = today.year * 12 + today.month - 1
    normalized = _normalize(text)
    periods = []
    spans = []
    for match in RANGE.finditer(normalized):
        spans.append(match.span())
        start = _index(match.group("start"), "start", current)
        end = _index(match.group("end"), "end", current)
        if start <= end:
            periods.append((start, end, match.span()))
    for match in SHARED_YEAR.finditer(normalized):
        if any(a < match.end() and match.start() < b for a, b in spans):
            continue                                    # already read as a full range
        end = _index(match.group("end"), "end", current)
        end_year, end_month = divmod(_index(match.group("end"), "start", current), 12)
        start_month = MONTHS[re.search(r"[a-z]+", match.group("smonth")).group()] - 1
        start_year = end_year - 1 if start_month > end_month else end_year
        start = start_year * 12 + start_month
        if start <= end:
            periods.append((start, end, match.span()))
    return periods


def merge_periods(periods: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(periods):
        if merged and start <= merged[-1][1] + 1:      # overlapping or contiguous
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _label(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


@dataclass
class ExperienceSummary:
    periods: list[tuple[str, str]]   # merged ranges as "YYYY-MM"
    months: int

    @property
    def years(self) -> float:
        return round(self.months / 12, 1)


def experience_summary(text: str, today: date | None = None) -> ExperienceSummary:
    merged = merge_periods(find_periods(text, today))
    return ExperienceSummary([(_label(s), _label(e)) for s, e in merged],
                             sum(e - s + 1 for s, e in merged))


def main() -> None:
    import argparse
    import sys

    from processing.cv_sections import redact_contact, split_sections
    from processing.cv_text import CVTextError, extract_cv_text

    parser = argparse.ArgumentParser(description="Years of experience found in a CV")
    parser.add_argument("path")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        cv = extract_cv_text(args.path)
    except CVTextError as exc:
        raise SystemExit(f"error: {exc}")
    text, _ = redact_contact(cv.text)
    body = split_sections(text).get("experience")
    if body is None:
        raise SystemExit("no experience section found: dates in other sections are not counted")
    summary = experience_summary(body)
    print(f"periods={summary.periods}")
    print(f"months={summary.months} years={summary.years}")


if __name__ == "__main__":
    main()