"""Section and redaction cases found in real CVs (fake content)."""
import sys
from pathlib import Path

from processing.cv_sections import collapse_spaced_letters, heading_key, redact_contact, split_sections


def test_letter_spaced_headings_are_recognized():
    assert collapse_spaced_letters("C O M P É T E N C E S") == "COMPÉTENCES"
    assert heading_key("E X P E R I E N C E  P R O F E S S I O N N E L L E") == "experience"
    assert heading_key("E X P E R I E N C E P R O F E S S I O N N E L L E") == "experience"
    assert heading_key("T E C H N I C A L S K I L L S") == "skills"
    assert heading_key("C E N T E R O F I N T E R E S T") == "interests"
    assert heading_key("A C A D E M I C P R O J E C T S") == "projects"


def test_leading_articles_and_variants():
    assert heading_key("L'EXPÉRIENCE PROFESSIONNELLE") == "experience"
    assert heading_key("Mes compétences") == "skills"
    assert heading_key("Expérience professionnel") == "experience"
    assert heading_key("Stages") == "experience"
    assert heading_key("Expertise") == "skills"
    assert heading_key("Certificates") == "certifications"
    assert heading_key("Contact") == "contact"


def test_ordinary_lines_are_not_headings():
    assert heading_key("Java, Spring Boot") is None
    assert heading_key("J a v a") is None          # joined back to "Java": not a heading word
    assert heading_key("Le stage de fin d'études chez une banque") is None


def test_internships_join_the_experience_section():
    sections = split_sections("Expérience professionnel\nVendeur 2019 - 2021\n"
                              "Stages\nStage 2018 - 2018\nLangues\nArabe")
    assert list(sections) == ["experience", "languages"]
    assert "Vendeur" in sections["experience"] and "Stage 2018" in sections["experience"]


def test_name_after_a_contact_sidebar_is_removed_everywhere():
    cv = ("Contact\n12 Rue des Jasmins, 2050 Hammam-Lif\njane.doe@example.com\n"
          "Compétences\nExcel\nJane Doe\nComptable\nExpérience\nComptable 2019 - 2021\nJane Doe")
    text, info = redact_contact(cv)
    assert info.name == "Jane Doe"
    assert "Jane" not in text
    assert info.addresses == ["12 Rue des Jasmins, 2050 Hammam-Lif"]
    assert "Jasmins" not in text
    assert "Comptable 2019 - 2021" in text


def test_letter_spaced_name_is_removed():
    text, info = redact_contact("J A N E  D O E\nDéveloppeuse\nSkills\nJava")
    assert info.name == "JANE DOE"
    assert "J A N E" not in text


def test_street_words_in_experience_are_kept():
    cv = "Jane Doe\nExpérience\nAgent, Avenue Habib Bourguiba branch 2019 - 2021"
    text, info = redact_contact(cv)
    assert info.addresses == []
    assert "Avenue Habib Bourguiba" in text


def test_contact_section_is_split_out():
    sections = split_sections("Contact\nTunis\nCompétences\nExcel")
    assert sections["contact"] == "Tunis"
    assert sections["skills"] == "Excel"


def test_a_cv_printed_twice_keeps_one_copy():
    sections = split_sections("Expérience\nDéveloppeur Java chez Acme\n2019 - 2021\n"
                              "Expérience\nDéveloppeur Java chez Acme\n2019 - 2021")
    assert sections["experience"].count("Développeur Java chez Acme") == 1


def test_ampersand_and_connectors_in_headings():
    assert heading_key("EDUCATION & TRAINING") == "education"
    assert heading_key("Education and Training") == "education"
    assert heading_key("LANGUAGE SKILLS") == "languages"
    assert heading_key("Professional Skills") == "skills"


def test_academic_experience_is_not_professional_experience():
    sections = split_sections("Work Experience\nIntern 2022 - 2022\n"
                              "Academic Experience\nProject 2021 - 2022")
    assert "Project" not in sections["experience"]
    assert "Project" in sections["projects"]


def test_weak_heading_does_not_send_interests_back_to_skills():
    sections = split_sections("Skills\nPython\nInterests\nTravel\nTechnologies\n"
                              "Following new technologies")
    assert sections["skills"] == "Python"
    assert "Following new technologies" in sections["interests"]


def test_weak_heading_can_still_open_a_new_section():
    sections = split_sections("Profil\nJunior\nTechnologies\nJava, Spring")
    assert sections["skills"] == "Java, Spring"

def test_name_inside_a_title_line_is_removed():
    cv = ("CV – Jane Doe – Accounting Assistant (EN, junior)\nJunior Accounting Assistant\n"
          "Tunis, Tunisia\nExperience\nAccounting assistant 2022 - 2024\nJane Doe")
    text, info = redact_contact(cv)
    assert info.name == "Jane Doe"
    assert "Jane" not in text and "Doe" not in text
    assert text.startswith("CV – Accounting Assistant (EN, junior)\n")
    assert "Accounting assistant 2022 - 2024" in text


def test_name_and_title_separated_by_a_bar():
    text, info = redact_contact("Jane Doe | Comptable\nExpérience\nComptable 2019 - 2021")
    assert info.name == "Jane Doe" and "Jane" not in text and "Comptable" in text


def test_place_names_in_a_title_line_are_not_a_name():
    _, info = redact_contact("Tunis | Ariana\nExpérience\nComptable 2019 - 2021")
    assert info.name is None
