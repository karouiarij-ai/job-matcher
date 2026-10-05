import sys
import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from extract_offer_skills import MAX_CHARS, build_messages, clean_skill_lists, is_noise, normalize_skills, parse_or_salvage  # noqa: E402

def test_normalize_skills_cleans_and_dedupes():
    raw = ["  Spring  Boot ", "spring boot", "- Docker.", "", None, "x" * 80]
    assert normalize_skills(raw) == ["Spring Boot", "Docker"]


def test_long_description_is_truncated():
    messages, truncated = build_messages("Dev", "a" * (MAX_CHARS + 500))
    assert truncated
    assert len(messages[1]["content"]) < MAX_CHARS + 100
    _, truncated_short = build_messages("Dev", "court")
    assert not truncated_short


def test_prompt_contains_title_and_description():
    messages, _ = build_messages("Développeur Java", "Spring Boot exigé")
    assert "Développeur Java" in messages[1]["content"]
    assert "Spring Boot exigé" in messages[1]["content"]

def test_noise_is_filtered():
    raw = ["Bac+3", "Français", "Rigueur", "Connaissances en comptabilité", "Excel", "Licence en gestion"]
    assert normalize_skills(raw) == ["comptabilité", "Excel"]

def test_traits_experience_and_spoken_languages_are_filtered():
    raw = ["Sens de l'organisation", "Esprit d'équipe", "Sérieux", "Expérience en vente",
           "Expérience similaire", "Langue française", "Maîtrise parfaite de l'anglais",
           "Bonnes connaissances en informatique",
           "Formation en gestion, administration, commerce, marketing",
           "Ingénieur en informatique", "Excel"]
    assert normalize_skills(raw) == ["vente", "informatique", "Excel"]


def test_skill_in_both_lists_is_kept_as_required_only():
    required, nice = clean_skill_lists(["Hygiène", "Sécurité"], ["hygiène", "Microbiologie"])
    assert required == ["Hygiène", "Sécurité"]
    assert nice == ["Microbiologie"]

def test_experience_prefix_is_stripped_not_dropped():
    raw = ["Expérience montage mécanique", "Expérience dans le marketing digital",
           "Expérience similaire", "Notions de CI/CD", "Régime civp", "centre d'appel"]
    assert normalize_skills(raw) == ["montage mécanique", "marketing digital", "CI/CD"]


def test_cut_off_json_keeps_the_complete_skills():
    parsed, salvaged = parse_or_salvage(
        '{"required_skills": ["Excel", "SAP"], "nice_to_have_skills": ["Wo')
    assert salvaged
    assert parsed == {"required_skills": ["Excel", "SAP"], "nice_to_have_skills": []}


def test_valid_json_is_not_marked_as_salvaged():
    parsed, salvaged = parse_or_salvage('{"required_skills": ["Excel"], "nice_to_have_skills": []}')
    assert not salvaged
    assert parsed["required_skills"] == ["Excel"]


def test_unusable_output_raises():
    with pytest.raises(ValueError):
        parse_or_salvage('{"required_sk')