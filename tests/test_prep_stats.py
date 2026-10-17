import json

from scripts.prep_stats import (
    count_failures,
    latest_success,
    leaked_identifiers,
    per_thousand,
    phone_pattern,
    read_jsonl,
    redaction_summary,
    skill_extraction_summary,
    write_tables,
)


def _rec(key, required=(), nice=(), raw_required=None, **extra):
    return {"offer_key": key, "model": "qwen2.5:3b",
            "required_skills": list(required), "nice_to_have_skills": list(nice),
            "raw_required": list(raw_required if raw_required is not None else required),
            "raw_nice_to_have": list(nice), **extra}


def test_latest_success_keeps_the_last_successful_line_per_offer():
    records = [
        {"offer_key": "a", "model": "qwen2.5:3b", "error": "invalid JSON"},
        _rec("a", ["SQL"]),
        _rec("b", ["Excel"]),
        _rec("b", ["Excel", "SAP"]),
        {**_rec("c", ["Java"]), "model": "qwen2.5:7b"},
    ]
    final = latest_success(records, "qwen2.5:3b")
    assert sorted(final) == ["a", "b"]
    assert final["b"]["required_skills"] == ["Excel", "SAP"]
    assert count_failures(records, "qwen2.5:3b") == 1


def test_skill_extraction_summary_counts():
    final = {
        "a": _rec("a", ["SQL", "Excel"], ["SAP"], raw_required=["SQL", "Excel", "rigueur"],
                  retried=True, truncated=True, seconds=20.0),
        "b": _rec("b", [], [], raw_required=["autonomie"], seconds=10.0),
        "c": _rec("c", ["HACCP"], [], salvaged=True, seconds=15.0),
    }
    s = skill_extraction_summary(final)
    assert s["offers"] == 3
    assert (s["retried"], s["salvaged"], s["truncated_input"]) == (1, 1, 1)
    assert s["no_skill"] == 1 and s["with_required"] == 2 and s["with_nice"] == 1
    assert s["required_per_offer"] == {"median": 1, "min": 0, "max": 2, "unknown": 0,
                                       "q1": 0.5, "q3": 1.5}
    assert s["required_at_cap"] == 0
    assert s["seconds"]["median"] == 15.0
    # raw: 3 + 1 (a) + 1 (b) + 1 (c) = 6 items; kept: 3 + 0 + 1 = 4
    assert (s["raw_items"], s["kept_items"], s["removed_share"]) == (6, 4, 0.333)


def test_phone_pattern_ignores_spacing_and_short_numbers():
    pattern = phone_pattern("+216 22 333 444")
    assert pattern.search("Tel: 216-22-333-444")
    assert not pattern.search("ref 2162233344455")
    assert phone_pattern("2018") is None


def test_leaked_identifiers_detects_each_kind():
    text = "Jane DOE, comptable. Contact jane.doe@mail.com or 22 333 444 11, linkedin.com/in/janedoe"
    leaked = leaked_identifiers(text, "Jane Doe", ["Jane.Doe@mail.com"], ["22333444 11"],
                                ["linkedin.com/in/janedoe"])
    assert leaked == {"name", "email", "phone", "link"}


def test_leaked_identifiers_clean_text():
    text = "Comptable, 5 ans d'expérience, 2018 - 2023, Excel, SAGE."
    assert leaked_identifiers(text, "Jane Doe", ["jane@mail.com"], ["+216 22 333 444"],
                              ["github.com/janedoe"]) == set()
    # a name is matched on whole words only
    assert leaked_identifiers("Janessa Doering", "Jane Doe", [], [], []) == set()


def _cv(**over):
    base = {"method": "pdf", "pages": 1, "two_column_pages": 0, "name": True, "emails": 1,
            "phones": 1, "links": 0, "addresses": 0, "sections": ["header", "experience"],
            "leaked_in_text": [], "leaked_in_profile": [], "email_pattern_in_profile": 0,
            "url_pattern_in_profile": 0}
    return {**base, **over}


def test_redaction_summary_aggregates_counts():
    s = redaction_summary([_cv(), _cv(name=False, phones=0, two_column_pages=1, pages=2,
                                      sections=["header", "skills"], leaked_in_profile=["name"]),
                           _cv(method="docx", pages=None, links=2, addresses=1)])
    assert s["cvs"] == 3 and s["name_removed"] == 2
    assert (s["with_email"], s["with_phone"], s["with_link"], s["with_address"]) == (3, 2, 1, 1)
    assert s["identifiers_removed"] == 2 + 3 + 2 + 2 + 1
    assert (s["pdf_cvs"], s["two_column_cvs"], s["pages"], s["two_column_pages"]) == (2, 1, 3, 1)
    assert s["sections"] == {"header": 3, "skills": 1, "experience": 2}
    assert s["leaked_in_profile"] == {"name": 1}


def test_per_thousand():
    assert per_thousand(25.0, 200) == 125.0
    assert per_thousand(1.0, 0) is None


def test_read_jsonl_skips_blank_lines(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text('{"a": 1}\n\n{"a": 2}\n', encoding="utf-8")
    assert read_jsonl(path) == [{"a": 1}, {"a": 2}]
    assert read_jsonl(tmp_path / "missing.jsonl") == []


def test_write_tables_with_files_only(tmp_path):
    final = {"a": _rec("a", ["SQL"], seconds=12.0, prompt_tokens=500, output_tokens=40)}
    stats = {"offers_files": {"raw_records": 925, "parse_ok": 925,
                              "cleaning": {"unique_records": 925, "duplicates_flagged": 19,
                                           "offers_kept": 906},
                              "skills": skill_extraction_summary(final)}}
    written = write_tables(stats, tmp_path)
    assert written == ["tab_offer_pipeline.tex", "tab_offer_skills.tex"]
    pipeline = (tmp_path / "tab_offer_pipeline.tex").read_text(encoding="utf-8")
    assert "Duplicates flagged & 19" in pipeline and r"\label{tab:offer-pipeline}" in pipeline
    json.dumps(stats)   # everything stored in prep_stats.json must be serializable


def test_name_leak_shape():
    from scripts.prep_stats import name_leak_shape
    assert name_leak_shape("Profil\nJane\nDoe\nComptable", "Jane Doe") == "split across lines"
    assert name_leak_shape("Signé : Hélène Ben-Ali", "Helene Ben Ali") == "spelling variant"
    assert name_leak_shape("Contact: jane doe", "Jane Doe") == "same spelling"


def test_failure_types_and_spread():
    from scripts.prep_stats import failure_types, spread
    records = [{"model": "m", "error": "Expecting ',' delimiter: line 1"},
               {"model": "m", "error": "Read timed out. (read timeout=600)"},
               {"model": "m", "error": "500 Server Error"},
               {"model": "m", "required_skills": []},
               {"model": "other", "error": "timed out"}]
    assert failure_types(records, "m") == {"invalid JSON": 1, "timeout": 1, "other": 1}
    s = spread([1, 2, 3, 4, 12356.8])
    assert (s["median"], s["q1"], s["q3"]) == (3, 2, 4)


def test_shape_hides_content():
    from scripts.prep_stats import shape
    assert shape("Jane Doe-12 é") == "Aaaa Aaa-99 a"


def test_identifier_words_left():
    from scripts.prep_stats import identifier_words_left
    assert identifier_words_left("Comptable chez Doe Industries", ["jane", "doe"]) == 1
    assert identifier_words_left("Comptable", ["jane", "doe"]) == 0
