"""The language codes of the offers (SQL) and of the CVs (Python) must stay in sync.

The required languages of an offer come from lang_names_to_codes in the latest
migration that defines it; the blocking list and the CV parser live in Python.
A code the SQL can produce but the Python lists miss would never block a
candidate (or never match a candidate who speaks it), silently.
"""
import re
from pathlib import Path

from ml.recommend import BLOCKING_LANGUAGES
from processing.cv_parse import _LANGUAGE_CODES, language_codes

INIT = Path(__file__).resolve().parents[1] / "db" / "init"
NEVER_BLOCKING = {"ar", "fr", "en"}


def sql_language_codes() -> dict[str, str]:
    """Name -> code pairs of the newest lang_names_to_codes definition."""
    newest = sorted(f for f in INIT.glob("*.sql")
                    if "FUNCTION lang_names_to_codes" in f.read_text(encoding="utf-8"))[-1]
    body = newest.read_text(encoding="utf-8").split("FUNCTION lang_names_to_codes", 1)[1]
    return dict(re.findall(r"\('([^']+)','([a-z]{2})'\)", body))


def test_newest_migration_maps_the_names_seen_in_the_catalogue():
    codes = sql_language_codes()
    for name, code in {"portugais": "pt", "russe": "ru", "allemand": "de",
                       "français": "fr", "arabe": "ar"}.items():
        assert codes[name] == code


def test_every_foreign_code_from_the_offers_is_blocking():
    assert set(sql_language_codes().values()) - NEVER_BLOCKING == set(BLOCKING_LANGUAGES)


def test_cv_parser_knows_every_code_an_offer_can_require():
    assert set(sql_language_codes().values()) <= set(_LANGUAGE_CODES.values())


def test_cv_parser_maps_dutch():
    assert language_codes(["Néerlandais (B2)", "Dutch", "Nederlands"]) == ["nl"]
