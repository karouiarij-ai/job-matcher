"""Apply a candidate's corrections to a parsed profile (PUT /candidates/{id}/profile).

The review screen lets the candidate correct what the parser extracted. The
same rules as the parser then recompute the derived fields, so an edited
profile has exactly the shape of a parsed one:
- language_codes from the spoken languages (cv_parse.language_codes);
- years of experience from the dates of the positions, merged with the
  parser's own interval merging (cv_dates.merge_periods): parallel jobs count
  once and no period counts beyond the current month.

The verbatim CV texts (summary, experience section) and the written language
are never edited: they are the CV itself, not something extracted from it.

Dates belong to positions. The parser does not date each position: it reads
the positions with the LLM and the date ranges with rules, separately. On
read, each date range found in the experience section is attached to the
position written next to it (positions_of). Profiles parsed earlier therefore
need no migration and the parser is unchanged; dates are stored on the
positions once the candidate saves the profile.
"""
from __future__ import annotations

import copy
import re
from datetime import date

from processing.cv_dates import (PRESENT_RE, experience_summary, find_ranges, merge_periods,
                                 normalize_text)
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


# ---------------------------------------------------------------- positions and their dates

# A date range is attached to a position whose title or company is written at
# most this many characters away: on a CV the dates sit on the line of the job
# title, just above or just below it.
MAX_GAP = 300


def _label(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


def _anchors(norm: str, *names: str | None) -> list[tuple[int, int]]:
    """Where the position's title or company appears in the normalized text."""
    spans = []
    for name in names:
        words = normalize_text(name or "").split()
        if words:
            pattern = r"\b" + r"\s+".join(map(re.escape, words)) + r"\b"
            spans += [m.span() for m in re.finditer(pattern, norm)]
    return spans


def _gap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, max(a[0], b[0]) - min(a[1], b[1]))


def _text_ranges(norm: str, text: str, today: date | None) -> list[dict]:
    """The date ranges written in the experience section, with where they are."""
    current = (today or date.today()).year * 12 + (today or date.today()).month - 1
    ranges = []
    for start, end, span in find_ranges(text, today):
        present = PRESENT_RE.search(norm[span[0]:span[1]]) is not None
        ranges.append({"start": _label(start), "end": None if present and end == current else _label(end),
                       "span": span})
    return ranges


def link_dates(positions: list[dict], text: str | None, today: date | None = None,
               periods: list[dict] | None = None) -> list[dict]:
    """Attach date ranges to positions.

    The ranges are those written in the experience section, or `periods` when
    given (dates stored by the first version of the review screen, which kept
    them apart from the positions). A stored period written as such in the CV
    gets the place where it is written; one the candidate typed has none.

    Each range with a place goes to the position whose title or company is
    written closest to it (one range per position, closest pairs first, within
    MAX_GAP characters). When the ranges left over and the positions still
    without dates are equally many, they are paired in the CV's order: by place
    in the text, or, for ranges without one, by date in the direction the CV
    lists its jobs (most CVs put the latest job first). A range that still has
    no position becomes an untitled position, so no date is lost and the years
    of experience stay the same.

    A range ending with "present", "aujourd'hui"... gets end None ("still there").
    """
    out = [{"title": p["title"], "company": p.get("company"), "start": None, "end": None}
           for p in positions]
    norm = normalize_text(text) if text else ""
    written = _text_ranges(norm, text, today) if text else []
    if periods is None:
        ranges = written
    else:
        places = {(r["start"], r["end"]): r["span"] for r in written}
        ranges = [{"start": p["start"], "end": p.get("end"), "span": places.get((p["start"], p.get("end")))}
                  for p in periods]
    if not ranges:
        return out

    pairs = sorted((_gap(r["span"], a), ri, pi)
                   for pi, p in enumerate(out) for a in _anchors(norm, p["title"], p["company"])
                   for ri, r in enumerate(ranges) if r["span"] is not None)
    used_r, used_p = set(), set()
    for gap, ri, pi in pairs:
        if gap <= MAX_GAP and ri not in used_r and pi not in used_p:
            out[pi].update(start=ranges[ri]["start"], end=ranges[ri]["end"])
            used_r.add(ri)
            used_p.add(pi)

    left_r = [r for i, r in enumerate(ranges) if i not in used_r]
    left_p = [i for i in range(len(out)) if i not in used_p]
    if len(left_r) == len(left_p):
        if all(r["span"] is not None for r in left_r):
            left_r.sort(key=lambda r: r["span"][0])
        else:
            by_place = sorted(written, key=lambda r: r["span"][0])
            oldest_first = len(by_place) > 1 and by_place[0]["start"] < by_place[-1]["start"]
            left_r.sort(key=lambda r: r["start"], reverse=not oldest_first)
        for r, pi in zip(left_r, left_p):
            out[pi].update(start=r["start"], end=r["end"])
    else:
        out += [{"title": "", "company": None, "start": r["start"], "end": r["end"]} for r in left_r]
    return out


def positions_of(profile: dict, today: date | None = None) -> list[dict]:
    """The positions of a profile, each with its dates ('YYYY-MM'; start None = no dates)."""
    experiences = profile.get("experiences") or []
    if any("start" in e for e in experiences):          # saved from the review screen
        return [{"title": e["title"], "company": e.get("company"),
                 "start": e.get("start"), "end": e.get("end")} for e in experiences]
    # Saved by the first version of the screen: its periods, attached to the positions.
    periods = profile.get("experience_periods")
    return link_dates(experiences, profile.get("experience_text"), today, periods)


def dated_periods(positions: list[dict]) -> list[dict]:
    """The date ranges of the positions that have dates."""
    return [{"start": p["start"], "end": p.get("end")} for p in positions if p.get("start")]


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
    experiences = [{"title": _text(e["title"]), "company": _text(e.get("company")),
                    "start": e.get("start"), "end": e.get("end") if e.get("start") else None}
                   for e in edit["experiences"]]
    periods = dated_periods(experiences)
    new = copy.deepcopy(profile)
    new.update(
        title=_text(edit["title"]),
        location=_text(edit["location"]),
        skills=_unique(edit["skills"]),
        experiences=experiences,
        education=_unique(edit["education"]),
        languages=languages,
        language_codes=language_codes(languages),
        experience_periods=periods,
        years_of_experience=years_from_periods(periods, today),
    )
    new["parse_meta"] = {**profile.get("parse_meta", {}), "edited": True}
    return new
