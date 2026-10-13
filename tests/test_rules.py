import math

import pytest

from ml.rules import (EDUCATION_LEVELS, YearsRange, candidate_education_level, check_penalties,
                      degree_level, education_score, experience_score, match_rules,
                      parse_experience, parse_offer_education)


# ---------------------------------------------------------------- experience

@pytest.mark.parametrize("value, expected", [
    # The six Keejob categories
    ("Aucune expérience", YearsRange(0, 1)),
    ("Moins d'un an", YearsRange(0, 1)),
    ("Entre 1 et 2 ans", YearsRange(1, 2)),
    ("Entre 2 et 5 ans", YearsRange(2, 5)),
    ("Entre 5 et 10 ans", YearsRange(5, 10)),
    ("Plus que 10 ans", YearsRange(10, math.inf)),
    # Generic forms, for other sources
    ("2 à 5 ans", YearsRange(2, 5)),
    ("plus de 3 ans", YearsRange(3, math.inf)),
    ("At least 4 years", YearsRange(4, math.inf)),
    ("Moins de 2 ans", YearsRange(0, 2)),
    ("3 ans", YearsRange(3, math.inf)),
    ("Débutant", YearsRange(0, 1)),
])
def test_parse_experience(value, expected):
    assert parse_experience(value) == expected


@pytest.mark.parametrize("value", [None, "", "Confirmé", "Bac + 3", "2026"])
def test_unknown_experience_is_none(value):
    assert parse_experience(value) is None


def test_experience_score_inside_the_range_is_one():
    for years in (2, 3.7, 5):
        assert experience_score(years, YearsRange(2, 5)) == 1.0
    assert experience_score(0, YearsRange(0, 1)) == 1.0
    assert experience_score(25, YearsRange(10, math.inf)) == 1.0


def test_underqualification_penalty_follows_the_ratio():
    assert experience_score(1, YearsRange(2, 5)) == pytest.approx(2 / 3)
    assert experience_score(0, YearsRange(1, 2)) == pytest.approx(1 / 2)
    # One missing year costs less on a ten-year requirement than on a two-year one
    assert experience_score(9, YearsRange(10, math.inf)) > experience_score(1, YearsRange(2, 5))


def test_overqualification_is_penalized_less_than_underqualification():
    over = experience_score(10, YearsRange(2, 5))       # 5 years above the range
    under = experience_score(0, YearsRange(5, 10))      # 5 years below the range
    assert over == pytest.approx(math.sqrt(6 / 11))
    assert under < over < 1


def test_experience_score_is_none_when_either_side_is_unknown():
    assert experience_score(None, YearsRange(2, 5)) is None
    assert experience_score(3, None) is None


# ---------------------------------------------------------------- education

@pytest.mark.parametrize("value, level", [
    ("Primaire", 0), ("Secondaire", 1), ("Formations professionnelles", 2), ("Bac", 3),
    ("Bac + 1", 4), ("Bac + 2", 5), ("Bac + 3", 6), ("Bac + 4", 7), ("Bac + 5", 8),
    ("Doctorat", 9), ("Bac+3", 6), (None, None), ("Autre", None),
])
def test_parse_offer_education(value, level):
    assert parse_offer_education(value) == level


@pytest.mark.parametrize("entry, level", [
    ("Master en Finance — IHEC Sousse (2020)", 8),
    ("Master's in Computer Engineering", 8),
    ("Diplôme d'Ingénieur en Industries Alimentaires", 8),
    ("Engineering degree in data science & Artificial Intelligence", 8),
    ("Computer Engineering Cycle", 8),
    ("Telecommunication and Data Science Engineering", 8),
    ("ISET RADES - Civil Engineering", 6),                 # an ISET awards a Licence
    ("Bachelor's Degree in Accounting", 6),                # "bachelor" is not "bac"
    ("Bachelor’s Degree in Computer Science", 6),          # typographic apostrophe
    ("Licence appliquée en Energie et en environnement", 6),
    ("BTS en Commerce International", 5),
    ("Baccalauréat en économie et gestion, Lycée Liberté Jendouba", 3),
    ("Baccalaureate in Mathematics", 3),
    ("LYCÉE MOHAMED BRAHMI - High School Diploma", 3),
    ("Diplôme BTP en maintenance industrielle", 2),
    ("Diplôme CAP en éléctromécanique", 2),
    ("Professional Technician Certificate in Network Operations", 2),
    ("Niveau 4ème année secondaire section économie et gestion", 1),
    ("Doctorat en physique", 9),
    ("Diplôme Bac+2 en gestion", 5),
    ("ISCAE Manouba", None),
    ("Not specified", None),
    ("Formation en techniques de vente (2025)", None),
    ("Certified ISO 9001 Lead Auditor", None),
])
def test_degree_level(entry, level):
    assert degree_level(entry) == level


def test_candidate_level_is_the_highest_recognized_degree():
    assert candidate_education_level(["Diplôme BTP en comptabilité", "BTS en Finance",
                                      "Baccalaureat Economie et Gestion"]) == 5
    assert candidate_education_level(["ESPRIT, Tunisia", "Engineering Degree"]) == 8
    assert candidate_education_level([]) is None
    assert candidate_education_level(None) is None
    assert candidate_education_level(["Not specified"]) is None


def test_education_score():
    assert education_score(8, 6) == 1.0          # overqualified: no penalty
    assert education_score(6, 6) == 1.0
    assert education_score(6, 8) == 0.5          # Licence for a Bac + 5 offer
    assert education_score(3, 6) == 0.25         # Bac for a Bac + 3 offer
    assert education_score(0, 9) == 0.0
    assert education_score(None, 6) is None and education_score(6, None) is None


def test_every_level_has_a_label():
    assert sorted(EDUCATION_LEVELS) == list(range(10))


# ---------------------------------------------------------------- per offer

def test_match_rules_scores_and_description():
    m = match_rules(3.7, 8, "Entre 2 et 5 ans", "Bac + 3")
    assert m.scores() == {"experience": 1.0, "education": 1.0}
    assert m.describe() == "exp 3.7 vs 2-5 yrs; edu Bac+5 vs Bac+3"


def test_match_rules_keeps_only_known_components():
    m = match_rules(None, 6, "Plus que 10 ans", "Bac + 5")
    assert m.scores() == {"education": 0.5}
    assert m.describe() == "exp ?; edu Bac+3 vs Bac+5"
    assert match_rules(2.0, None, None, "Bac").scores() == {}


PENALTIES = {"experience": 0.1, "education": 0.1}


def test_factor_removes_alpha_times_the_missing_fit():
    m = match_rules(14.2, 3, "Entre 2 et 5 ans", "Bac + 3")      # the accountant case
    assert m.losses(PENALTIES)["education"] == pytest.approx(0.075)
    assert m.factor(PENALTIES) == pytest.approx(1 - 0.1 * (1 - m.experience) - 0.075)
    assert m.describe(PENALTIES) == \
        "exp 14.2 vs 2-5 yrs (0.63, -3.7%); edu Bac vs Bac+3 (0.25, -7.5%)"


def test_factor_is_one_for_a_perfect_fit_or_unknown_rules():
    assert match_rules(3.0, 8, "Entre 2 et 5 ans", "Bac + 5").factor(PENALTIES) == 1.0
    assert match_rules(None, None, "Entre 2 et 5 ans", "Bac + 5").factor(PENALTIES) == 1.0
    assert match_rules(0.0, 0, "Plus que 10 ans", "Doctorat").factor({}) == 1.0


def test_factor_stays_in_zero_one():
    worst = match_rules(0.0, 0, "Plus que 10 ans", "Doctorat")
    assert worst.factor({"experience": 0.5, "education": 0.5}) == pytest.approx(
        1 - 0.5 * (1 - 1 / 11) - 0.5)


@pytest.mark.parametrize("penalties", [{"salary": 0.1}, {"experience": -0.1},
                                       {"experience": 0.6, "education": 0.6}])
def test_invalid_penalties_are_rejected(penalties):
    with pytest.raises(ValueError):
        check_penalties(penalties)
