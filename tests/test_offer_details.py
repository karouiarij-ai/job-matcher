"""Facts about the job shown on a match card (app/offer_details.py).

The pure functions always run; the query test is opt-in, because it needs a
database: set TEST_DATABASE_URL (the project's DATABASE_URL works). It runs in
a temporary schema with a minimal offers table plus migration 06 (required
languages), then drops it.
"""
import json
import os
import uuid
from datetime import date
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL") or "postgresql://unused")

from app.explain import recommendation_out  # noqa: E402
from app.offer_details import (
    clean_description, clean_salary, clean_value, details_from_row,  # noqa: E402
                               fetch_offer_details, language_needs)
from ml.recommend import Recommendation  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
INIT = Path(__file__).resolve().parents[1] / "db" / "init"


@pytest.mark.parametrize("value, expected", [
    ("Sur site", "Sur site"),
    ("  Hybride \n", "Hybride"),
    ("Non communiqué", None),
    ("non communiqué.", None),
    ("NON SPÉCIFIÉ", None),
    ("-", None),
    ("", None),
    (None, None),
    ("1 200 - 1 500   DT", "1 200 - 1 500 DT"),
])
def test_clean_value(value, expected):
    assert clean_value(value) == expected


def test_description_keeps_paragraphs_and_drops_blank_runs():
    text = "Missions :  \n\n\n\n- Développer   des API\n- Tester\n\n\nProfil : Bac+5  "
    assert clean_description(text) == "Missions :\n\n- Développer des API\n- Tester\n\nProfil : Bac+5"
    assert clean_description("  \n ") is None
    assert clean_description(None) is None


def test_language_needs_order_and_flags():
    needs = language_needs(["de", "en", "fr", "ar"], readable=["fr", "en"])
    assert [n.code for n in needs] == ["ar", "fr", "en", "de"]
    assert [n.candidate_reads for n in needs] == [False, True, True, False]
    assert [n.blocking for n in needs] == [False, False, False, True]


def test_unknown_required_languages_give_an_empty_list():
    assert language_needs(None, readable=["fr"]) == []
    assert language_needs([], readable=["fr"]) == []


def test_details_from_row():
    row = {"id": 7, "sector": "Informatique / Télécoms", "work_mode": "Hybride",
           "salary": "Non communiqué", "published_at": date(2026, 10, 20),
           "valid_through": "2026-11-19", "required_languages": ["fr", "en"],
           "description": "Nous recrutons\n\n\n un développeur Java."}
    d = details_from_row(row, readable=["fr"])
    assert d.sector == "Informatique / Télécoms" and d.work_mode == "Hybride"
    assert d.salary is None
    assert d.published_at == date(2026, 10, 20) and d.closes_at == date(2026, 11, 19)
    assert [(n.code, n.candidate_reads) for n in d.languages] == [("fr", True), ("en", False)]
    assert d.description == "Nous recrutons\n\nun développeur Java."


def test_details_from_row_with_everything_missing():
    d = details_from_row({"id": 1, "valid_through": "not a date"}, readable=[])
    assert d.model_dump() == {"sector": None, "work_mode": None, "salary": None,
                              "published_at": None, "closes_at": None, "languages": [],
                              "description": None}


def test_recommendation_carries_details_only_when_given():
    rec = Recommendation(offer_id=5, title="Comptable", company="Co", city="Tunis",
                         contract_type="CDI", language="fr", url="u5", score=0.6)
    assert recommendation_out(rec).details is None
    d = details_from_row({"id": 5, "sector": "Finance"}, readable=[])
    assert recommendation_out(rec, None, d).details.sector == "Finance"


# ---------------------------------------------------------------- database
OFFERS = """
CREATE TABLE offers (
    id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, description TEXT,
    published_at DATE, raw JSONB NOT NULL)
"""


@pytest.fixture
def conn():
    if not URL:
        pytest.skip("set TEST_DATABASE_URL to run the database tests")
    import psycopg
    schema = f"details_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute(OFFERS)
        c.execute((INIT / "06_offer_languages.sql").read_text(encoding="utf-8"))
        c.commit()
        try:
            yield c
        finally:
            c.rollback()
            c.execute(f"DROP SCHEMA {schema} CASCADE")
            c.commit()


def test_fetch_offer_details(conn):
    raws = [
        {"sector": "Banque / Finance", "work_mode": "Sur site", "salary": "1500 DT",
         "valid_through": "2026-11-30", "languages": "Arabe Français Allemand"},
        {"salary": "Non communiqué"},
    ]
    ids = [conn.execute("INSERT INTO offers (title, description, published_at, raw) "
                        "VALUES (%s, %s, %s, %s) RETURNING id",
                        (f"Offre {i}", "Texte", date(2026, 10, 1), json.dumps(raw))).fetchone()[0]
           for i, raw in enumerate(raws)]

    got = fetch_offer_details(conn, ids + [999_999], readable=["fr", "de"])
    assert set(got) == set(ids)                                     # unknown id left out
    first, second = got[ids[0]], got[ids[1]]
    assert (first.sector, first.work_mode, first.salary) == ("Banque / Finance", "Sur site", "1500 DT")
    assert first.closes_at == date(2026, 11, 30) and first.published_at == date(2026, 10, 1)
    assert [(n.code, n.candidate_reads, n.blocking) for n in first.languages] == [
        ("ar", False, False), ("fr", True, False), ("de", True, True)]
    assert second.salary is None and second.languages == [] and second.closes_at is None
    assert fetch_offer_details(conn, [], readable=["fr"]) == {}


def test_salary_placeholders_become_not_disclosed():
    assert clean_salary("800 - 1000 TND / Mois") == "800 - 1000 TND / Mois"
    assert clean_salary("1500 DT") == "1500 DT"
    assert clean_salary("2 000 - 3 000 TND / Mois") == "2 000 - 3 000 TND / Mois"
    assert clean_salary("Non communiqué") is None
    assert clean_salary("1 TND / Mois") is None
    assert clean_salary("1 - 2 TND / Mois") is None
    assert clean_salary("1111 - 2222 TND / Mois") is None
    assert clean_salary("1000 - 1111 TND / Mois") == "1000 - 1111 TND / Mois"   # one real amount is enough
    assert clean_salary("A négocier") == "A négocier"
