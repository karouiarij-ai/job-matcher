"""Profile edits: derived fields, dates of positions, request validation, re-embedding plan."""
import copy
from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas import ExperienceIn, Period, ProfileUpdate
from ml.candidate_store import plan_embeddings, text_hash
from ml.fields import candidate_field_texts
from ml.profile_edit import (apply_edit, dated_periods, link_dates, periods_of, positions_of,
                              years_from_periods)

TODAY = date(2026, 10, 12)
EDITABLE = ("title", "location", "skills", "education", "languages")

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
    edit["experiences"] = positions_of(profile, TODAY)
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
                   experiences=[{"title": "Data Analyst", "company": "Acme",
                                 "start": "2020-01", "end": "2021-12"},
                                {"title": "Data Scientist", "company": None,
                                 "start": "2022-01", "end": None},
                                {"title": "Freelance", "company": None, "start": None, "end": None}])
    new = apply_edit(PROFILE, edit, TODAY)
    assert new["language_codes"] == ["en", "ar"]
    assert new["skills"] == ["Python", ".NET"]
    assert new["years_of_experience"] == 6.8                  # 2020-01 .. 2026-10 = 82 months
    assert new["experience_periods"] == [{"start": "2020-01", "end": "2021-12"},
                                         {"start": "2022-01", "end": None}]
    assert positions_of(new, TODAY)[1] == {"title": "Data Scientist", "company": None,
                                           "start": "2022-01", "end": None}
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

# ---------------------------------------------------------------- dates attached to positions

def test_parsed_profile_dates_go_to_their_position():
    assert positions_of(PROFILE, TODAY) == [
        {"title": "Data Analyst", "company": "Acme", "start": "2020-01", "end": "2021-12"}]


def test_each_range_goes_to_the_nearest_title():
    text = ("Mar 2024 - Présent\nDéveloppeuse Full Stack, IID Tunis\nAngular, Spring Boot\n\n"
            "Stagiaire PFE - Sofrecom\nFévrier – Juin 2023\nDashboard Power BI")
    positions = [{"title": "Stagiaire PFE", "company": "Sofrecom"},
                 {"title": "Développeuse Full Stack", "company": "IID Tunis"}]
    linked = link_dates(positions, text, TODAY)
    assert [(p["start"], p["end"]) for p in linked] == [("2023-02", "2023-06"), ("2024-03", None)]


def test_matching_ignores_accents_and_case():
    linked = link_dates([{"title": "Ingénieur Qualité", "company": None}],
                        "INGENIEUR QUALITE (2019 - 2021)", TODAY)
    assert (linked[0]["start"], linked[0]["end"]) == ("2019-01", "2021-12")


def test_leftover_ranges_pair_in_reading_order():
    text = "Agent commercial\nOoredoo\n2018 - 2019\n\nConseiller\nOrange\n2020 - 2022"
    positions = [{"title": "Sales agent", "company": None}, {"title": "Advisor", "company": None}]
    linked = link_dates(positions, text, TODAY)       # titles translated by the parser: no anchor
    assert [p["start"] for p in linked] == ["2018-01", "2020-01"]


def test_unlinked_range_becomes_untitled_position_and_years_are_kept():
    profile = {**PROFILE, "experiences": [],
               "experience_text": "Jan 2020 - Dec 2021\nMar 2022 - Jun 2022"}
    positions = positions_of(profile, TODAY)
    assert [p["title"] for p in positions] == ["", ""]
    expected = years_from_periods(periods_of(profile, TODAY), TODAY)
    assert years_from_periods(dated_periods(positions), TODAY) == expected


def test_profile_saved_by_first_screen_attaches_its_periods():
    profile = {**PROFILE, "experience_periods": [{"start": "2021-01", "end": None}]}
    assert positions_of(profile, TODAY) == [
        {"title": "Data Analyst", "company": "Acme", "start": "2021-01", "end": None}]


def test_first_screen_periods_follow_the_cv_order():
    # Two positions, two stored periods typed on the first screen (not written in
    # the CV as such): paired by date in the CV's direction, latest job first.
    profile = {**PROFILE,
               "experiences": [{"title": "Software Engineer", "company": "IID Tunis"},
                               {"title": "End-of-Study Internship", "company": None}],
               "experience_text": "Software Engineer, IID Tunis\nAug 2023 - Present\n\n"
                                  "End-of-Study Internship\nFeb 2023 - Jul 2023",
               "experience_periods": [{"start": "2023-08", "end": "2026-05"},
                                      {"start": "2026-06", "end": None}]}
    positions = positions_of(profile, TODAY)
    assert [(p["start"], p["end"]) for p in positions] == [("2026-06", None), ("2023-08", "2026-05")]
    assert years_from_periods(dated_periods(positions), TODAY) == \
        years_from_periods(profile["experience_periods"], TODAY)


def test_first_screen_period_written_in_the_cv_goes_to_its_job():
    profile = {**PROFILE,
               "experiences": [{"title": "Stagiaire PFE", "company": "Sofrecom"},
                               {"title": "Développeuse", "company": "IID Tunis"}],
               "experience_text": "Développeuse, IID Tunis\nMar 2024 - Dec 2025\n\n"
                                  "Stagiaire PFE, Sofrecom\nFévrier – Juin 2023",
               "experience_periods": [{"start": "2024-03", "end": "2025-12"},
                                      {"start": "2023-02", "end": "2023-06"}]}
    assert [p["start"] for p in positions_of(profile, TODAY)] == ["2023-02", "2024-03"]


def test_first_screen_extra_period_stays_untitled():
    profile = {**PROFILE, "experience_periods": [{"start": "2019-01", "end": "2019-06"},
                                                 {"start": "2021-01", "end": None}]}
    positions = positions_of(profile, TODAY)
    assert len(positions) == 3 and [p["title"] for p in positions[1:]] == ["", ""]


def test_first_screen_without_periods_keeps_positions_undated():
    profile = {**PROFILE, "experience_periods": []}      # the candidate removed every period
    assert positions_of(profile, TODAY) == [
        {"title": "Data Analyst", "company": "Acme", "start": None, "end": None}]


def test_position_dates_are_validated():
    ExperienceIn(title="Analyst", start="2021-01", end=None)
    with pytest.raises(ValidationError):
        ExperienceIn(title="Analyst", start="2021-05", end="2021-01")
    with pytest.raises(ValidationError):
        ExperienceIn(title="Analyst", start=None, end="2021-01")
    with pytest.raises(ValidationError):
        ExperienceIn(title="Analyst", start="2021-13")
