import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from cv_parse import (  # noqa: E402
    MAX_CHARS, SCHEMA, CVParseError, build_messages, clean_list, cv_id, drop_category_labels,
    is_language_item, language_codes,
    parse_sections,
)

TODAY = date(2026, 10, 5)

SECTIONS = {
    "header": "Full Stack Java Engineer\nTunis, Tunisia",
    "summary": "Software engineer in fintech.",
    "skills": "Java, Spring Boot, Angular, Oracle SQL",
    "experience": ("Software Engineer - Acme Bank\nAug 2023 – Present\n• Built REST APIs\n"
                   "End-of-Study Internship - Beta Soft\nFeb 2023 – Jun 2023"),
    "education": "Engineering degree in computer science 2018 - 2023",
    "languages": "Arabic (native) · French (fluent) · English (professional)",
    "interests": "Football, travel",
}

GOOD = {
    "title": "Full Stack Java Engineer",
    "skills": ["Java", "Spring Boot", " spring boot ", "Angular", "Oracle SQL", "REST APIs", "",
               "Git", "Docker", "Maven"],
    "experiences": [{"title": "Software Engineer", "company": "Acme Bank"},
                    {"title": "End-of-Study Internship", "company": ""}],
    "education": ["Engineering degree in computer science"],
    "languages": ["Arabic", "French", "English"],
    "location": "Tunis, Tunisia",
}


class FakeLLM:
    """Returns the given answers in order and records each call's options."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.options = []
        self.schemas = []

    def __call__(self, model, messages, options, schema=None):
        self.options.append(options)
        self.schemas.append(schema)
        answer = self.answers.pop(0)
        content = answer if isinstance(answer, str) else json.dumps(answer)
        return {"message": {"content": content}, "prompt_eval_count": 500, "eval_count": 120}


def test_schema_requires_every_key_and_has_no_refs():
    assert "$ref" not in json.dumps(SCHEMA)
    assert set(SCHEMA["required"]) == {"title", "skills", "experiences", "education",
                                       "languages", "location"}


def test_prompt_keeps_section_order_and_leaves_out_interests():
    messages, truncated = build_messages(SECTIONS)
    user = messages[1]["content"]
    assert not truncated
    assert "Football" not in user
    positions = [user.index(f"## {name}") for name in
                 ("header", "summary", "skills", "experience", "education", "languages")]
    assert positions == sorted(positions)


def test_long_cv_is_truncated_and_flagged():
    messages, truncated = build_messages({"experience": "x " * MAX_CHARS})
    assert truncated
    assert len(messages[1]["content"]) <= MAX_CHARS + len("CV:\n\n")


def test_profile_combines_llm_fields_and_rules():
    llm = FakeLLM(GOOD)
    profile = parse_sections(SECTIONS, today=TODAY, call=llm)
    assert profile.title == "Full Stack Java Engineer"
    assert profile.skills == ["Java", "Spring Boot", "Angular", "Oracle SQL", "REST APIs",
                              "Git", "Docker", "Maven"]
    assert [e.title for e in profile.experiences] == ["Software Engineer", "End-of-Study Internship"]
    assert profile.experiences[1].company is None
    assert profile.language_codes == ["ar", "fr", "en"]
    assert profile.years_of_experience == 3.7          # from the rules, not from the LLM
    assert profile.experience_text == SECTIONS["experience"]   # verbatim
    assert profile.summary == "Software engineer in fintech."
    assert profile.parse_meta["attempts"] == 1
    assert profile.parse_meta["sections"] == list(SECTIONS)
    assert len(llm.options) == 1


def test_invalid_answer_is_retried_with_a_repetition_penalty():
    llm = FakeLLM('{"title": "Dev", "skills": ["Java", "Ja', GOOD)
    profile = parse_sections(SECTIONS, today=TODAY, call=llm)
    assert profile.parse_meta["attempts"] == 2
    assert "repeat_penalty" not in llm.options[0]
    assert llm.options[1]["repeat_penalty"] > 1


def test_wrong_types_count_as_invalid():
    bad = {**GOOD, "skills": "Java, Spring Boot"}
    with pytest.raises(CVParseError):
        parse_sections(SECTIONS, today=TODAY, call=FakeLLM(bad, bad))


def test_missing_title_falls_back_to_the_latest_role():
    profile = parse_sections(SECTIONS, today=TODAY, call=FakeLLM({**GOOD, "title": " "}))
    assert profile.title == "Software Engineer"


def test_no_experience_section_means_unknown_years():
    sections = {k: v for k, v in SECTIONS.items() if k != "experience"}
    profile = parse_sections(sections, today=TODAY, call=FakeLLM(GOOD))
    assert profile.years_of_experience is None
    assert profile.experience_text is None


def test_empty_cv_is_refused_without_calling_the_llm():
    llm = FakeLLM()
    with pytest.raises(CVParseError):
        parse_sections({"interests": "Football"}, call=llm)
    assert llm.options == []


def test_language_codes_from_french_and_english_names():
    assert language_codes(["Français (natif)", "Anglais : courant", "Arabic native",
                           "Allemand/Italien", "Klingon"]) == ["fr", "en", "ar", "de", "it"]


def test_clean_list_limit_and_duplicates():
    assert clean_list(["A", "a", " B. ", None, "x" * 200, "C"], limit=2) == ["A", "B"]


def test_cv_id_is_stable_and_hides_the_file_name():
    a = cv_id(Path("Jane_Doe_CV.pdf"))
    assert a == cv_id(Path("other/folder/Jane_Doe_CV.pdf"))
    assert a.startswith("cv_") and "Jane" not in a


def test_colon_labels_are_dropped_unless_listed_as_items():
    sections = {
        "skills": ("• Backend: Java 8, Spring Boot\n• Databases: Oracle SQL\n"
                   "• DevOps & Cloud: CI/CD, AWS\nWeb: Angular, Backend"),
        "experience": "Built backend services",
    }
    skills = ["Backend", "Java 8", "Spring Boot", "Databases", "Oracle SQL",
              "DevOps & Cloud", "CI/CD", "AWS", "Web", "Angular"]
    # "Backend" is also listed as an item (in "Web: Angular, Backend") but it is a
    # category word, so it goes too. Being used in the experience no longer saves a label.
    assert drop_category_labels(skills, sections) == [
        "Java 8", "Spring Boot", "Oracle SQL", "CI/CD", "AWS", "Angular"]


def test_section_headings_and_category_words_are_dropped():
    skills = ["Technologies", "Tools", "DBMS", "Languages", "Compétences", "Git", "DevOps"]
    assert drop_category_labels(skills, {"skills": "Technologies\nGit"}) == ["Git", "DevOps"]


def test_spoken_languages_move_from_skills_to_languages():
    profile = parse_sections(SECTIONS, today=TODAY, call=FakeLLM({
        **GOOD, "skills": GOOD["skills"] + ["Arabe", "Français (courant)", "Anglais : B2"],
        "languages": ["Arabic"]}))
    assert "Arabe" not in profile.skills and "Anglais : B2" not in profile.skills
    assert profile.languages == ["Arabic", "Arabe", "Français (courant)", "Anglais : B2"]
    assert profile.language_codes == ["ar", "fr", "en"]


def test_language_item_detection():
    assert is_language_item("French (fluent)")
    assert is_language_item("Arabe : langue maternelle")
    assert not is_language_item("C#")
    assert not is_language_item("English teaching")


def test_few_skills_trigger_a_second_pass_on_the_experience():
    first = {**GOOD, "skills": ["Technologies", "Git"]}
    second = {"skills": ["Java", "Spring Boot", "git", "Kafka"]}
    llm = FakeLLM(first, second)
    profile = parse_sections(SECTIONS, today=TODAY, call=llm)
    assert profile.skills == ["Git", "Java", "Spring Boot", "Kafka"]
    assert profile.parse_meta["attempts"] == 1
    assert profile.parse_meta["skills_second_pass"] is True
    assert set(llm.schemas[1]["properties"]) == {"skills"}


def test_no_second_pass_without_experience_or_projects():
    sections = {k: v for k, v in SECTIONS.items() if k not in ("experience", "projects")}
    llm = FakeLLM({**GOOD, "skills": ["Git"]})
    profile = parse_sections(sections, today=TODAY, call=llm)
    assert profile.skills == ["Git"]
    assert profile.parse_meta["skills_second_pass"] is False
    assert len(llm.options) == 1


def test_cap_is_applied_after_removing_headings():
    many = [f"Skill {i}" for i in range(70)]
    profile = parse_sections(SECTIONS, today=TODAY,
                             call=FakeLLM({**GOOD, "skills": ["Tools", "Databases"] + many}))
    assert len(profile.skills) == 60 and profile.skills[0] == "Skill 0"


def test_long_sentences_are_not_skills():
    long_item = "Excellente compréhension des normes et réglementations du secteur"
    assert clean_list([long_item, "Excel"], limit=10) == ["Excel"]


def test_experience_without_any_date_means_unknown_years():
    sections = {**SECTIONS, "experience": "Commercial - Acme\nVente et prospection"}
    profile = parse_sections(sections, today=TODAY, call=FakeLLM(GOOD))
    assert profile.years_of_experience is None


def test_cv_language_is_detected():
    profile = parse_sections(SECTIONS, today=TODAY, call=FakeLLM(GOOD))
    assert profile.language == "en"
    french = {"experience": "Développeur chez une banque, conception des services et "
                            "maintenance des applications internes depuis plusieurs années.",
              "skills": "Java, Spring"}
    profile = parse_sections(french, today=TODAY, call=FakeLLM(GOOD))
    assert profile.language == "fr"


def test_no_headings_means_no_change():
    assert drop_category_labels(["Java", "SQL"], {"skills": "Java, SQL"}) == ["Java", "SQL"]


def test_headings_are_removed_from_the_parsed_profile():
    sections = {**SECTIONS, "skills": "Backend: Java, Spring Boot\nFrontend: Angular"}
    answer = {**GOOD, "skills": ["Backend", "Java", "Spring Boot", "Frontend", "Angular",
                                 "Git", "Docker", "Maven", "Kafka", "Redis"]}
    profile = parse_sections(sections, today=TODAY, call=FakeLLM(answer))
    assert profile.skills == ["Java", "Spring Boot", "Angular", "Git", "Docker", "Maven",
                              "Kafka", "Redis"]


def test_job_titles_are_not_skills():
    answer = {**GOOD, "title": "Data Scientist",
              "skills": GOOD["skills"] + ["Data Scientist", "software engineer"]}
    profile = parse_sections(SECTIONS, today=TODAY, call=FakeLLM(answer))
    assert "Data Scientist" not in profile.skills
    assert "software engineer" not in profile.skills     # a role title, any case