"""Apply a candidate's corrections to a parsed profile (PUT /candidates/{id}/profile).

The review screen lets the candidate correct what the parser extracted. The
same rules as the parser then recompute the derived fields, so an edited
profile has exactly the shape of a parsed one:
- language_codes from the spoken languages (cv_parse.language_codes);
- years of experience from the experience periods, merged with the parser's
  own interval merging (cv_dates.merge_periods): parallel jobs count once and
  no period counts beyond the current month.

The verbatim CV texts (summary, experience section) and the written language
are never edited: they are the CV itself, not something extracted from it.

Periods are stored in the profile only once the candidate edits them; before
that they are derived on read from the experience section, so profiles parsed
earlier need no migration and the parser is unchanged.
"""
from __future__ import annotations

import copy
from datetime import date

from processing.cv_dates import experience_summary, merge_periods
from processing.cv_parse import language_codes


def _month_index(label: str) -> int:
    """'YYYY-MM' -> year * 12 + month - 1, the index used by cv_dates."""
    year, month = label.split("-")
    return int(year) * 12 + int(month) - 1


def periods_of(profile: dict, today: date | None = None) -> list[dict]:
    """Experience periods of a profile: the edited ones if any, else those found
    in the experience section (merged ranges, as computed by the parser)."""
    if "experience_periods" in profile:
        return profile["experience_periods"]
    text = profile.get("experience_text")
    if not text:
        return []
    return [{"start": s, "end": e} for s, e in experience_summary(text, today).periods]


def years_from_periods(periods: list[dict], today: date | None = None) -> float | None:
    """Years covered by the periods (end None = present).

    None when no valid period remains: unknown, the same convention as the parser.
    """
    today = today or date.today()
    current = today.year * 12 + today.month - 1
    ranges = []
    for period in periods:
        start = _month_index(period["start"])
        end = current if period.get("end") is None else min(_month_index(period["end"]), current)
        if start <= end:
            ranges.append((start, end))
    if not ranges:
        return None
    return round(sum(e - s + 1 for s, e in merge_periods(ranges)) / 12, 1)


def _text(value) -> str | None:
    return " ".join(value.split()) or None if value else None


def _unique(items) -> list[str]:
    """Collapse spaces, drop empty items and case-insensitive duplicates, keep the order.

    Lighter than cv_parse.clean_list on purpose: the candidate typed these values,
    so punctuation is kept (".NET", "C#") and nothing is filtered out.
    """
    seen, out = set(), []
    for item in items:
        value = " ".join(item.split())
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            out.append(value)
    return out


def apply_edit(profile: dict, edit: dict, today: date | None = None) -> dict:
    """Return a new profile with the edited fields and the derived fields recomputed."""
    languages = _unique(edit["languages"])
    periods = [{"start": p["start"], "end": p.get("end")} for p in edit["experience_periods"]]
    new = copy.deepcopy(profile)
    new.update(
        title=_text(edit["title"]),
        location=_text(edit["location"]),
        skills=_unique(edit["skills"]),
        experiences=[{"title": _text(e["title"]), "company": _text(e.get("company"))}
                     for e in edit["experiences"]],
        education=_unique(edit["education"]),
        languages=languages,
        language_codes=language_codes(languages),
        experience_periods=periods,
        years_of_experience=years_from_periods(periods, today),
    )
    new["parse_meta"] = {**profile.get("parse_meta", {}), "edited": True}
    return new