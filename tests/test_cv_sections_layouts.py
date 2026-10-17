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


# ---- names found through the identifiers (email local part, profile handle) ----
# Invented names; the layouts reproduce real CVs of the test set.

def test_letter_spaced_template_with_a_bare_handle():
    # Letter-spaced headings and name with single gaps: the name collapses to one
    # word ("LINAHAMDI"), which the layout rule cannot take for a name. The handle
    # is printed alone next to an icon, without its URL.
    cv = ("C O N T A C T\nlina-hamdi\nlina.hamdi@mail.com\n+216 22 333 444\n"
          "S O F T S K I L L S\nTeamwork\nL I N A H A M D I\nData Analyst\n"
          "E X P E R I E N C E\nData analyst 2022 - 2024")
    text, info = redact_contact(cv)
    assert info.name_source == "evidence"
    assert "lina" not in text.lower() and "hamdi" not in text.lower()
    assert "L I N A" not in text
    assert "lina-hamdi" in info.links
    assert "Data Analyst" in text and "Teamwork" in text and "2022 - 2024" in text


def test_handle_with_profile_hash_and_lowercase_particle():
    # "ben" starts with a lowercase letter: the layout rule rejects the line.
    cv = ("Contact\nben-salah-3287aa150/\namira.bensalah@gmail.com\nPermis de conduire : B\n"
          "Compétences\nExcel\nAmira ben Salah\nComptable\n"
          "Expérience\nComptable 2019 - 2021, encadrée par Mme Amira BEN SALAH")
    text, info = redact_contact(cv)
    assert info.name == "Amira ben Salah"
    assert "3287aa150" not in text and "salah" not in text.lower()
    assert "Comptable 2019 - 2021" in text


def test_second_occurrence_with_other_accents_is_removed():
    cv = "Hélène Ben-Ali\nComptable\nHELENE BEN ALI – CV\nExpérience\nComptable 2019 - 2021"
    text, info = redact_contact(cv)
    assert info.name == "Hélène Ben-Ali"
    assert "helene" not in text.lower() and "ben" not in text.lower().split()
    assert text.startswith("Comptable\nCV")


def test_name_in_reversed_order_and_capitals():
    text, info = redact_contact("Jane Doe\nComptable\nRéférence : DOE Jane, Expérience 2019")
    assert "doe" not in text.lower()


def test_a_single_name_word_is_kept():
    # One word alone is not removed: "Doe" may be a company or a place.
    text, _ = redact_contact("Jane Doe\nExpérience\nComptable chez Doe Industries 2019 - 2021")
    assert "Doe Industries" in text


def test_header_word_with_hyphen_is_not_a_handle():
    text, info = redact_contact("Développeuse front-end\nSkills\nAngular")
    assert "front-end" in text and info.links == []


def test_handle_unrelated_to_the_email_is_kept_without_digits():
    # In the header (no Contact heading), without digits, a slash or a word shared
    # with the email, a bare lowercase hyphenated word is not taken for a handle.
    text, info = redact_contact("Développeuse\nfull-stack\njane.doe@mail.com\nSkills\nJava")
    assert "full-stack" in text and info.links == []


def test_handle_under_a_contact_heading_is_removed_even_if_unrelated_to_the_email():
    # The email does not contain the name; the handle under CONTACT does.
    cv = ("C O N T A C T\nsara-mejri\ns.m.pro@mail.com\nS K I L L S\nPython\n"
          "S A R A M E J R I\nData Scientist\nE X P E R I E N C E\nData scientist 2021 - 2024")
    text, info = redact_contact(cv)
    assert "sara-mejri" in info.links
    assert "sara" not in text.lower() and "mejri" not in text.lower()
    assert "Data Scientist" in text and "Python" in text


def test_first_name_absent_from_the_handle():
    cv = ("Contact\nben-salah-3287aa150/\nm.contact@mail.com\nCompétences\nExcel\n"
          "Mohamed Ben Salah\nComptable\nExpérience\nComptable 2019 - 2021")
    text, info = redact_contact(cv)
    assert info.name == "Mohamed Ben Salah"
    assert "Mohamed" not in text and "Salah" not in text
    assert "Comptable 2019 - 2021" in text


def test_name_after_a_long_sidebar_and_unicode_hyphen_handle():
    # Two-column template read column by column: the name comes after 30+ sidebar lines.
    sidebar = "\n".join(f"Skill {i}" for i in range(35))
    cv = ("C O N T A C T\nsara\u2011mejri\nsara.mejri9@mail.com\nS K I L L S\n" + sidebar +
          "\nSara Mejri\nData Scientist\nE X P E R I E N C E\nData scientist 2021 - 2024\n"
          "Sara Mejri")
    text, info = redact_contact(cv)
    assert info.name == "Sara Mejri"
    assert "mejri" not in text.lower()
    assert any("mejri" in link for link in info.links)
