"""What a match card shows about the job itself, next to the explanation.

The ranking (ml/) reads only what it scores: titles, skills, descriptions and
their embeddings. A candidate deciding on a card also wants the practical
facts of the offer: sector, work mode, salary, how recent it is, when it
closes, the languages it asks for and its description. They come from the
offer row and its raw scraped record, read in one query for the k offers on
screen, after the ranking, so ranking code and evaluation stay untouched.

Optional publisher fields are often empty or set to a placeholder (Keejob
writes "Non communiqué" when the salary is not given); both become None, so
the card simply leaves the line out.
"""
from __future__ import annotations

import re
from datetime import date

from app.schemas import LanguageNeedOut, OfferDetailsOut
from ml.recommend import BLOCKING_LANGUAGES

# Values that mean "not given" (compared case-insensitively, accents kept).
PLACEHOLDERS = frozenset({"", "-", "—", "n/a", "na", "non communiqué", "non communique",
                          "non spécifié", "non specifie", "non précisé", "non precise",
                          "non renseigné", "non renseigne", "aucun", "aucune"})

# Order of the required languages on the card: the usual ones first, then blocking ones.
LANGUAGE_ORDER = ["ar", "fr", "en", "de", "it", "es", "pt", "ru", "tr", "nl", "zh"]

QUERY = """
SELECT id, description, published_at, required_languages,
       raw->>'sector' AS sector, raw->>'work_mode' AS work_mode,
       raw->>'salary' AS salary, raw->>'valid_through' AS valid_through
FROM offers
WHERE id = ANY(%s)
"""


def clean_value(value) -> str | None:
    """A publisher field as shown on the card, or None when empty or a placeholder."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if text.casefold().strip(" .") in PLACEHOLDERS:
        return None
    return text


def clean_salary(value) -> str | None:
    """The published salary, or None when it is a placeholder.

    Besides "Non communiqué", some recruiters fill Keejob's salary range with
    dummy amounts to get past the form: "1 TND / Mois", "1 - 2 TND / Mois",
    "1111 - 2222 TND / Mois". A monthly amount under 100 TND is not a salary,
    and a range made only of repeated digits is not one either; both are
    treated as not disclosed rather than shown as a fact.
    """
    text = clean_value(value)
    if text is None:
        return None
    amounts = [a.replace(" ", "") for a in re.findall(r"\d[\d ]*\d|\d", text)]
    if not amounts:
        return text
    monthly = re.search(r"/\s*mois\b", text, re.IGNORECASE) is not None
    if monthly and max(int(a) for a in amounts) < 100:
        return None
    if all(len(a) >= 3 and len(set(a)) == 1 for a in amounts):
        return None
    return text


def parse_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def language_needs(required: list[str] | None, readable: list[str]) -> list[LanguageNeedOut]:
    """Required languages of an offer against the languages the candidate reads.

    required None means the offer does not say (an empty list on the card),
    not that it requires nothing. Every language other than Arabic, French
    and English is blocking: the ranking already hides those offers from candidates who do
    not read them, so a blocking language left on a card is one they read.
    See ml/recommend.py BLOCKING_LANGUAGES for the list.
    """
    known = set(readable)
    codes = sorted(set(required or []),
                   key=lambda c: (LANGUAGE_ORDER.index(c) if c in LANGUAGE_ORDER else 99, c))
    return [LanguageNeedOut(code=c, candidate_reads=c in known, blocking=c in BLOCKING_LANGUAGES)
            for c in codes]


def details_from_row(row: dict, readable: list[str]) -> OfferDetailsOut:
    """Card details of one offer row (as returned by QUERY)."""
    return OfferDetailsOut(
        sector=clean_value(row.get("sector")),
        work_mode=clean_value(row.get("work_mode")),
        salary=clean_salary(row.get("salary")),
        published_at=parse_date(row.get("published_at")),
        closes_at=parse_date(row.get("valid_through")),
        languages=language_needs(row.get("required_languages"), readable),
        description=clean_description(row.get("description")),
    )


def clean_description(text) -> str | None:
    """The description with its paragraphs kept, blank runs and trailing spaces removed."""
    if not text:
        return None
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in str(text).splitlines()]
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined or None


def fetch_offer_details(conn, offer_ids: list[int], readable: list[str]) -> dict[int, OfferDetailsOut]:
    """{offer_id: details} for the given offers (missing ids are left out)."""
    if not offer_ids:
        return {}
    cur = conn.execute(QUERY, (list(offer_ids),))
    names = [d.name for d in cur.description]
    rows = [r if isinstance(r, dict) else dict(zip(names, r)) for r in cur.fetchall()]
    return {row["id"]: details_from_row(row, readable) for row in rows}
