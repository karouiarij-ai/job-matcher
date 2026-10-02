import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from clean_offers import clean_text, detect_language, flag_duplicates  # noqa: E402

FR = ("Nous recherchons un développeur pour rejoindre notre équipe à Tunis.\n"
      "Vous participerez à la conception et au développement des applications web.\n"
      "Une bonne maîtrise des bases de données relationnelles est exigée.")
EN = ("We are looking for a software engineer to join our growing team.\n"
      "You will design and build scalable web applications for our clients.\n"
      "Strong knowledge of relational databases is required for this role.")


def test_clean_text_html_list():
    raw = "<p>Profil&nbsp;:</p><ul><li>Java</li><li><strong>Spring</strong> Boot</li></ul>"
    assert clean_text(raw) == "Profil :\n- Java\n- Spring Boot"


def test_clean_text_escaped_html_and_bullets():
    assert clean_text("&lt;p&gt;Bonjour&lt;/p&gt;") == "Bonjour"
    assert clean_text("• Docker\n\n\n●  Git") == "- Docker\n- Git"


def test_language_detection():
    assert detect_language(FR)[0] == "fr"
    assert detect_language(EN)[0] == "en"
    assert detect_language(FR + "\n" + EN)[0] == "mixed"
    assert detect_language("Java")[0] == "unknown"


def test_duplicates_flagged_but_template_offers_kept():
    desc = FR + "\nContrat CDI, poste basé à Tunis, démarrage immédiat."
    offers = [
        {"id": "1", "title": "Développeur Java", "company": "ACME", "description": desc, "published_at": "2026-09-20"},
        {"id": "2", "title": "Développeur Java", "company": "Acme", "description": desc, "published_at": "2026-09-28"},
        {"id": "3", "title": "Comptable", "company": "ACME", "description": desc, "published_at": "2026-09-28"},
    ]
    assert flag_duplicates(offers) == 1
    assert offers[0]["duplicate_of"] == "2"   # most recent repost is canonical
    assert not offers[2]["is_duplicate"]      # same template, different job


def test_offer_key_fallbacks():
    from clean_offers import offer_key
    assert offer_key({"source_url": "https://x/1"}) == "https://x/1"
    a = offer_key({"title": "Dev Java", "company": "ACME", "published_at": "2026-10-01"})
    b = offer_key({"title": "Comptable", "company": "ACME", "published_at": "2026-10-01"})
    assert a.startswith("h:") and a != b


def test_same_job_in_two_cities_is_not_a_duplicate():
    desc = FR + "\nContrat CDI, démarrage immédiat."
    offers = [
        {"offer_key": "1", "title": "Chargé de crédit", "company": "CFE", "city": "Sfax", "description": desc},
        {"offer_key": "2", "title": "Chargé de crédit", "company": "CFE", "city": "Tunis", "description": desc},
    ]
    assert flag_duplicates(offers) == 0