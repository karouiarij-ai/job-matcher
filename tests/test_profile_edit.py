"""Profile edits: derived fields, experience periods, request validation, re-embedding plan."""
import copy
from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas import Period, ProfileUpdate
from ml.candidate_store import plan_embeddings, text_hash
from ml.fields import candidate_field_texts
from ml.profile_edit import apply_edit, periods_of, years_from_periods

TODAY = date(2026, 10, 12)
EDITABLE = ("title", "location", "skills", "experiences", "education", "languages")

PROFILE = {
    "title": "Data Analyst", "language": "fr",
    "skills": ["Python", "SQL"],
    "experiences": [{"title": "Data Analyst", "company": "Acme"}],
    "education": ["Master Data Science"],
    "languages": ["Français", "Anglais"], "language_codes": ["fr", "en"],
    "location": "Tunis", "years_of_experience": 2.0,
    "experience_text": "Data Analyst, Acme\nJan 2020 - Dec 2021",
    "summary": "Analyste de données.",
    "parse_meta": {"model": "qwen2.5:3b"},
}


def edit_of(profile, **changes):
    edit = {k: copy.deepcopy(profile[k]) for k in EDITABLE}
    edit["experience_periods"] = periods_of(profile, TODAY)
    edit.update(changes)
    return edit


def test_years_merge_overlapping_periods():
    periods = [{"start": "2020-01", "end": "2020-12"}, {"start": "2020-06", "end": "2021-05"}]
    assert years_from_periods(periods, TODAY) == 1.4          # 17 months, counted once


def test_open_period_counts_to_current_month():
    assert years_from_periods([{"start": "2026-01", "end": None}], TODAY) == 0.8   # 10 months


def test_end_after_today_is_clipped():
    assert years_from_periods([{"start": "2026-09", "end": "2027-06"}], TODAY) == 0.2


def test_no_valid_period_means_unknown():
    assert years_from_periods([], TODAY) is None
    assert years_from_periods([{"start": "2027-01", "end": None}], TODAY) is None


def test_periods_derived_from_experience_section_match_parser():
    periods = periods_of(PROFILE, TODAY)
    assert periods == [{"start": "2020-01", "end": "2021-12"}]
    assert years_from_periods(periods, TODAY) == PROFILE["years_of_experience"]


def test_stored_periods_take_precedence():
    assert periods_of({**PROFILE, "experience_periods": []}, TODAY) == []


def test_apply_edit_recomputes_derived_fields_and_keeps_cv_text():
    edit = edit_of(PROFILE, languages=["English", "Arabe"],
                   skills=["Python", " python ", ".NET"],
                   experience_periods=[{"start": "2020-01", "end": "2021-12"},
                                       {"start": "2022-01", "end": None}])
    new = apply_edit(PROFILE, edit, TODAY)
    assert new["language_codes"] == ["en", "ar"]
    assert new["skills"] == ["Python", ".NET"]
    assert new["years_of_experience"] == 6.8                  # 2020-01 .. 2026-10 = 82 months
    for key in ("experience_text", "summary", "language"):
        assert new[key] == PROFILE[key]
    assert new["parse_meta"] == {"model": "qwen2.5:3b", "edited": True}
    assert PROFILE["skills"] == ["Python", "SQL"]              # input not mutated


def _existing_hashes(profile):
    return {(1, f): text_hash(t) for f, t in candidate_field_texts(profile).items()}


def test_unchanged_edit_reembeds_nothing():
    new = apply_edit(PROFILE, edit_of(PROFILE), TODAY)
    assert plan_embeddings({1: candidate_field_texts(new)}, _existing_hashes(PROFILE)) == ([], [])


def test_skills_edit_reembeds_only_skills_and_full():
    new = apply_edit(PROFILE, edit_of(PROFILE, skills=["Python", "SQL", "Power BI"]), TODAY)
    to_embed, to_delete = plan_embeddings({1: candidate_field_texts(new)}, _existing_hashes(PROFILE))
    assert {field for _, field, _, _ in to_embed} == {"skills", "full"}
    assert to_delete == []


def test_period_end_before_start_rejected():
    with pytest.raises(ValidationError):
        Period(start="2023-05", end="2023-01")


def test_period_month_format_checked():
    with pytest.raises(ValidationError):
        Period(start="2023-13")


def test_profile_update_accepts_profile_and_forbids_server_fields():
    ProfileUpdate.model_validate(edit_of(PROFILE))
    with pytest.raises(ValidationError):
        ProfileUpdate.model_validate({**edit_of(PROFILE), "status": "ready"})