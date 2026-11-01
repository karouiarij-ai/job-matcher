import sys
from pathlib import Path

from ml.fields import candidate_field_texts, offer_field_texts  
from ml.recommend import Filters, build_early_query, offer_languages, readable_languages, missing_blocking_languages
from ml.candidate_store import plan_embeddings, text_hash  

PROFILE = {
    "title": "  Full Stack Java Engineer ",
    "skills": ["Java", " Spring Boot", "Angular"],
    "summary": "Software engineer in fintech.\n\n",
    "experience_text": "Software Engineer - Bank\nAug 2023 – Present\n• Built REST APIs",
}


def test_candidate_fields_mirror_offer_fields():
    fields = candidate_field_texts(PROFILE)
    assert list(fields) == ["full", "title", "skills", "description"]
    assert fields["title"] == "Full Stack Java Engineer"
    assert fields["skills"] == "Java, Spring Boot, Angular"
    assert fields["description"] == ("Software engineer in fintech.\nSoftware Engineer - Bank\n"
                                     "Aug 2023 – Present\n• Built REST APIs")
    assert fields["full"] == "\n".join([fields["title"], fields["skills"], fields["description"]])


def test_candidate_without_experience_or_skills():
    fields = candidate_field_texts({"title": "Comptable", "skills": [], "summary": None,
                                    "experience_text": None})
    assert fields == {"full": "Comptable", "title": "Comptable"}
    assert candidate_field_texts({}) == {}


def test_offer_fields_are_unchanged():
    fields = offer_field_texts("Dev Java", "Mission :\n\n Coder. ", ["Java"], ["Docker"])
    assert fields["full"] == "Dev Java\nJava, Docker\nMission :\nCoder."


def test_offer_languages_add_mixed_for_french_or_english():
    assert offer_languages(["ar", "fr", "en"]) == ["ar", "en", "fr", "mixed"]
    assert offer_languages(["it"]) == ["it"]


def test_query_without_filters_keeps_only_mandatory_conditions():
    sql, params = build_early_query(Filters())
    assert "NOT o.is_duplicate" in sql and "o.is_active" in sql and "c.field = 'full'" in sql
    assert params == {}


def test_query_with_every_filter():
    sql, params = build_early_query(Filters(languages=["fr"], cities=["Tunis", "ARIANA"],
                                            contract_types=["CDI"], min_score=0.5))
    assert params == {"offer_languages": ["fr", "mixed"], "missing_languages": ["de", "es", "it", "nl", "pt", "ru", "tr", "zh"],
                      "cities": ["tunis", "ariana"], "contract_types": ["CDI"], "min_score": 0.5}
    for placeholder in params:
        assert f"%({placeholder})s" in sql


def test_plan_embeds_new_and_changed_fields_and_removes_empty_ones():
    texts = {1: {"full": "a", "title": "b"}, 2: {"full": "c"}}
    existing = {(1, "full"): text_hash("a"), (1, "title"): "old", (1, "skills"): text_hash("x"),
                (3, "full"): "other candidate, not in this run"}
    to_embed, to_delete = plan_embeddings(texts, existing)
    assert [(c, f) for c, f, _, _ in to_embed] == [(1, "title"), (2, "full")]
    assert to_delete == [(1, "skills")]


def test_the_cv_language_counts_as_a_readable_language():
    assert readable_languages(["ar"], "fr") == ["ar", "fr"]
    assert readable_languages(["ar", "fr"], "fr") == ["ar", "fr"]
    assert readable_languages([], "mixed") == ["en", "fr"]
    assert readable_languages(["ar"], "unknown") == ["ar"]
    assert readable_languages([], None) == []
    
def test_missing_blocking_languages():
    assert missing_blocking_languages(["fr", "en"]) == ["de", "es", "it", "nl", "pt", "ru", "tr", "zh"]
    assert missing_blocking_languages(["ar", "de", "fr", "pt"]) == ["es", "it", "nl", "ru", "tr", "zh"]
    assert missing_blocking_languages(["de", "it", "es", "pt", "ru", "tr", "nl", "zh"]) == []
    assert missing_blocking_languages([]) == ["de", "es", "it", "nl", "pt", "ru", "tr", "zh"]


def test_query_hides_offers_requiring_an_unspoken_blocking_language():
    sql, params = build_early_query(Filters(languages=["fr", "en"]))
    assert params["missing_languages"] == ["de", "es", "it", "nl", "pt", "ru", "tr", "zh"]
    assert "NOT coalesce(o.required_languages && %(missing_languages)s::text[], false)" in sql


def test_no_required_language_filter_for_a_candidate_speaking_all_blocking_languages():
    sql, params = build_early_query(Filters(languages=["fr", "de", "it", "es", "pt", "ru", "tr", "nl", "zh"]))
    assert "missing_languages" not in params and "required_languages" not in sql


def test_no_language_filter_when_languages_are_unknown():
    sql, params = build_early_query(Filters(languages=[]))
    assert params == {} and "required_languages" not in sql

def test_early_ranking_breaks_ties_by_offer_id():
    sql, _ = build_early_query(Filters())
    assert "ORDER BY e.embedding <#> c.embedding, o.id" in sql
