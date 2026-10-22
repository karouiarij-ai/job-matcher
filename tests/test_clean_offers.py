import sys
from pathlib import Path

from processing.clean_offers import clean_text, detect_language, flag_duplicates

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
    from processing.clean_offers import offer_key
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

# ---- incremental runs: flags of already published offers never change
REPOST = FR + "\nContrat CDI, poste basé à Tunis, démarrage immédiat."


def _offer(oid, date, title="Développeur Java"):
    return {"id": oid, "title": title, "company": "ACME", "description": REPOST, "published_at": date}


def test_repost_of_a_published_offer_is_flagged_as_its_duplicate():
    offers = [_offer("1", "2026-09-20"), _offer("2", "2026-10-21")]
    flagged = flag_duplicates(offers, locked={"1": (False, None)})
    assert flagged == 1
    assert not offers[0]["is_duplicate"]           # first seen stays canonical...
    assert offers[1]["duplicate_of"] == "1"        # ...even though the repost is more recent


def test_locked_flags_are_kept_as_they_are():
    # "2" was canonical in the previous run; recomputing would pick "3" (more recent).
    offers = [_offer("1", "2026-09-20"), _offer("2", "2026-09-28"), _offer("3", "2026-10-21")]
    locked = {"1": (True, "2"), "2": (False, None)}
    assert flag_duplicates(offers, locked) == 2
    assert (offers[0]["is_duplicate"], offers[0]["duplicate_of"]) == (True, "2")
    assert not offers[1]["is_duplicate"]
    assert offers[2]["duplicate_of"] == "2"


def test_cluster_of_new_offers_keeps_the_most_recent_rule():
    offers = [_offer("1", "2026-10-20"), _offer("2", "2026-10-21"), _offer("9", "2026-10-21", "Comptable")]
    assert flag_duplicates(offers, locked={"9": (False, None)}) == 1
    assert offers[0]["duplicate_of"] == "2"
    assert not offers[2]["is_duplicate"]


def test_without_lock_everything_is_recomputed():
    offers = [_offer("1", "2026-09-20"), _offer("2", "2026-10-21")]
    flag_duplicates(offers, locked=None)
    assert offers[0]["duplicate_of"] == "2"


def test_load_locked_flags(tmp_path):
    import json
    from processing.clean_offers import load_locked_flags
    path = tmp_path / "offers_clean.jsonl"
    path.write_text(json.dumps({"offer_key": "a", "is_duplicate": True, "duplicate_of": "b"}) + "\n"
                    + json.dumps({"offer_key": "b", "is_duplicate": False, "duplicate_of": None}) + "\n"
                    + json.dumps({"offer_key": "c"}) + "\n", encoding="utf-8")
    assert load_locked_flags(path) == {"a": (True, "b"), "b": (False, None)}
    assert load_locked_flags(tmp_path / "missing.jsonl") == {}
