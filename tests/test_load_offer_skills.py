import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "scripts"))

from load_offer_skills import clean_skills, latest_records, to_params  # noqa: E402


def line(**rec) -> str:
    return json.dumps(rec, ensure_ascii=False)


def test_clean_skills_strips_dedupes_and_keeps_order():
    raw = ["  Java ", "java", "Spring  Boot", "", None, 3, "SQL"]
    assert clean_skills(raw) == ["Java", "Spring Boot", "SQL"]


def test_clean_skills_rejects_non_lists():
    assert clean_skills(None) == []
    assert clean_skills("Java") == []


def test_last_valid_line_wins_for_a_repeated_offer():
    lines = [
        line(offer_key="a", required_skills=["old"], nice_to_have_skills=[]),
        line(offer_key="b", required_skills=["x"], nice_to_have_skills=["y"]),
        line(offer_key="a", required_skills=["new"], nice_to_have_skills=[]),
    ]
    records, n_lines, invalid = latest_records(lines)
    assert n_lines == 3 and invalid == 0
    assert set(records) == {"a", "b"}
    assert records["a"]["required_skills"] == ["new"]


def test_an_invalid_retry_does_not_erase_a_good_line():
    lines = [
        line(offer_key="a", required_skills=["Java"], nice_to_have_skills=[]),
        line(offer_key="a", error="truncated JSON"),
        "{not json",
        "",
    ]
    records, n_lines, invalid = latest_records(lines)
    assert n_lines == 3 and invalid == 2
    assert records["a"]["required_skills"] == ["Java"]


def test_to_params_keeps_empty_lists_and_the_model():
    rec = {"offer_key": "a", "model": "qwen2.5:3b",
           "required_skills": [], "nice_to_have_skills": ["Excel", "excel"]}
    assert to_params(rec) == {"offer_key": "a", "required": [],
                              "nice": ["Excel"], "model": "qwen2.5:3b"}