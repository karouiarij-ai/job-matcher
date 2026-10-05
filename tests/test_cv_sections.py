import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from cv_sections import redact_contact, split_sections  # noqa: E402

CV = """Jane Doe
Full Stack Java Engineer (Spring Boot / Angular)
Tunis · +216 12 345 678 · jane.doe@example.com
LinkedIn · GitHub

Profile
Software engineer in fintech.

Technical Skills
- Backend: Java 8, Spring Boot
- Databases: Oracle SQL, MySQL

Professional Experience
Software Engineer
Mar 2021 – Present
- Built REST APIs

Education
Engineering Degree 2018 - 2021

Languages
Arabic (Native) · English (Professional)
"""


def test_contact_details_are_removed_and_returned():
    text, info = redact_contact(CV)
    assert "jane.doe@example.com" not in text
    assert "+216" not in text
    assert "Jane" not in text
    assert "LinkedIn" not in text
    assert "Tunis" in text                      # the city is kept: it feeds the location filter
    assert info.name == "Jane Doe"
    assert info.emails == ["jane.doe@example.com"]
    assert info.phones == ["+216 12 345 678"]


def test_years_are_not_taken_for_phone_numbers():
    text, info = redact_contact("Jane Doe\nEngineering Degree 2018 - 2021\nMar 2019 2020 2021")
    assert "2018 - 2021" in text
    assert "2019 2020 2021" in text
    assert info.phones == []


def test_first_line_title_is_not_taken_for_a_name():
    text, info = redact_contact("Développeur Java\nSkills\nJava")
    assert info.name is None
    assert text.startswith("Développeur Java")


def test_sections_are_split_in_reading_order():
    text, _ = redact_contact(CV)
    sections = split_sections(text)
    assert list(sections) == ["header", "summary", "skills", "experience", "education", "languages"]
    assert sections["header"].startswith("Full Stack Java Engineer")
    assert "Spring Boot" in sections["skills"]
    assert "Mar 2021 – Present" in sections["experience"]
    assert "Engineering Degree" in sections["education"]


def test_french_headings_and_accents():
    sections = split_sections("Compétences techniques\nJava\n\nExpérience professionnelle\nDev\n\n"
                              "Formation :\nIngénieur\n\nCentres d'intérêt\nSport")
    assert list(sections) == ["skills", "experience", "education", "interests"]


def test_bullet_lines_are_never_headings():
    sections = split_sections("Skills\n• Education\nJava")
    assert list(sections) == ["skills"]
    assert "Education" in sections["skills"]