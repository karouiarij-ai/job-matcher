import json
import re
from pathlib import Path

import pytest

from evaluation.kit import (LABELS_FORMAT, TEMPLATE, build_kit, cv_sections_for_display,
                            markdown_to_html, mask_name, merge_labels, offer_for_display, profile_for_display,
                            read_export, render_tool, select_review_pairs, final_labels,
                            disagreements)
from evaluation.pooling import (extend_cv_pool, labeling_order, pair_id, pool_stats, select_subset,
                                shuffled, union_runs)

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- pooling
def test_union_keeps_the_rank_of_every_system_and_cuts_at_depth():
    runs = {"a": [1, 2, 3, 4], "b": [3, 5, 1]}
    pooled = union_runs(runs, depth=3)
    assert list(pooled) == [1, 2, 3, 5]                 # 4 is below depth 3 for a
    assert pooled[1] == {"a": 1, "b": 3}
    assert pooled[3] == {"a": 3, "b": 1}
    assert pooled[5] == {"b": 2}


def test_union_rejects_a_zero_depth():
    with pytest.raises(ValueError):
        union_runs({"a": [1]}, depth=0)


def test_shuffle_depends_only_on_the_seed():
    items = list(range(30))
    assert shuffled(items, "cv_1") == shuffled(items, "cv_1")
    assert shuffled(items, "cv_1") != shuffled(items, "cv_2")
    assert sorted(shuffled(items, "cv_1")) == items


def test_new_pool_is_shuffled_and_independent_of_system_order():
    a, _ = extend_cv_pool([], union_runs({"x": [1, 2, 3], "y": [4, 5, 6]}), "cv_1", 1)
    b, _ = extend_cv_pool([], union_runs({"y": [4, 5, 6], "x": [1, 2, 3]}), "cv_1", 1)
    assert [p["offer_id"] for p in a] == [p["offer_id"] for p in b]
    assert {p["round"] for p in a} == {1}


def test_extending_keeps_judged_pairs_in_place_and_appends_new_ones():
    first, added = extend_cv_pool([], union_runs({"x": [1, 2, 3, 4]}), "cv_1", 1)
    assert added == 4
    second, added = extend_cv_pool(first, union_runs({"x": [1, 2], "z": [9, 2, 8]}), "cv_1", 2)
    assert added == 2
    assert [p["offer_id"] for p in second[:4]] == [p["offer_id"] for p in first]
    assert {p["offer_id"] for p in second[4:]} == {8, 9}
    assert all(p["round"] == 2 for p in second[4:])
    assert second[[p["offer_id"] for p in second].index(2)]["runs"] == {"x": 2, "z": 2}
    assert first[[p["offer_id"] for p in first].index(2)]["runs"] == {"x": 2}   # input untouched


def test_extending_with_the_same_runs_adds_nothing():
    pooled = union_runs({"x": [1, 2, 3]})
    first, _ = extend_cv_pool([], pooled, "cv_1", 1)
    again, added = extend_cv_pool(first, pooled, "cv_1", 2)
    assert added == 0 and again == first


SECTORS = {f"cv_it{i}": "IT" for i in range(9)} | {
    "cv_s1": "Sales", "cv_s2": "Sales", "cv_f1": "Finance", "cv_f2": "Finance",
    "cv_h1": "Health", "cv_m1": "Marketing",
}


def test_subset_covers_sectors_before_taking_a_second_cv_from_one():
    picked = select_subset(SECTORS, 5)
    assert sorted(SECTORS[k] for k in picked) == ["Finance", "Health", "IT", "Marketing", "Sales"]
    picked = select_subset(SECTORS, 7)
    assert [SECTORS[k] for k in picked].count("IT") == 2


def test_subset_is_reproducible_and_respects_exclusions():
    picked = select_subset(SECTORS, 6)
    assert picked == select_subset(SECTORS, 6)
    warm = select_subset(SECTORS, 1, seed="warm-up", exclude=picked)
    assert warm and warm[0] not in picked and SECTORS[warm[0]] == "IT"


def test_subset_never_exceeds_the_available_cvs():
    assert len(select_subset({"a": "IT", "b": "HR"}, 10)) == 2


def test_labeling_order_puts_warmups_then_shared_cvs_first():
    subsets = {"a2": {"cvs": ["cv_d", "cv_b"], "warmup": "cv_e"}}
    assert labeling_order(["cv_a", "cv_b", "cv_c", "cv_d", "cv_e"], subsets) == \
        ["cv_e", "cv_d", "cv_b", "cv_a", "cv_c"]
    assert labeling_order(["cv_a", "cv_b"], {}) == ["cv_a", "cv_b"]
    assert labeling_order(["cv_a"], {"a2": {"cvs": ["cv_z"], "warmup": None}}) == ["cv_a"]


def test_pool_stats_counts_pairs_rounds_and_unique_contributions():
    pairs, _ = extend_cv_pool([], union_runs({"x": [1, 2], "y": [2, 3]}), "cv_1", 1)
    pool = {"cvs": {"cv_1": {"pairs": pairs}, "cv_2": {"pairs": pairs[:1]}}}
    stats = pool_stats(pool)
    assert stats["pairs"] == 4 and stats["per_cv"] == (1, 3, 3)
    assert stats["per_round"] == {1: 4}
    assert stats["per_system"]["x"] + stats["per_system"]["y"] >= 4


# ---------------------------------------------------------------- display data
def test_profile_display_hides_location_and_parser_metadata():
    profile = {"title": "Comptable", "location": "Sfax", "language_codes": ["fr"],
               "parse_meta": {"model": "qwen"}, "skills": ["Sage"], "education": None,
               "experiences": [{"title": "Comptable", "company": "X", "years": 3}],
               "years_of_experience": 3.2, "summary": "Comptable", "experience_text": "..."}
    shown = profile_for_display(profile)
    assert "location" not in shown and "parse_meta" not in shown and "language_codes" not in shown
    assert shown["education"] == [] and shown["languages"] == []
    assert shown["experiences"] == [{"title": "Comptable", "company": "X"}]


def test_offer_display_shows_the_job_board_text_not_computed_fields():
    raw = {"experience": "Entre 2 et 5 ans", "education_level": "Bac + 3",
           "languages": "Français Anglais", "location": "Tunis", "salary": "1500"}
    shown = offer_for_display(7, "Comptable", "ACME", "CDI", "Tenue des comptes", raw)
    assert shown == {"id": 7, "title": "Comptable", "company": "ACME", "contract_type": "CDI",
                     "experience": "Entre 2 et 5 ans", "education_level": "Bac + 3",
                     "languages": "Français Anglais", "description": "Tenue des comptes"}


def test_cv_sections_keep_the_cv_order_and_hide_personal_parts():
    sections = {
        "header": "Consultant Test et Validation\nNé le 12/03/1990\nNationalité : tunisienne\n"
                  "Célibataire\nTunis 2000",
        "summary": "Testeur expérimenté.",
        "contact": "Ariana",
        "experience": "Komax Testing Tunisia\n2015 - présent\nContrôle qualité produit",
        "education": "Ingénieur en génie électrique, 2013",
        "interests": "Football",
        "skills": "  ",
    }
    shown = cv_sections_for_display(sections)
    assert [s["name"] for s in shown] == ["En-tête", "Profil", "Expérience", "Formation"]
    assert shown[0]["text"] == "Consultant Test et Validation"
    assert "Contrôle qualité produit" in shown[2]["text"]


def test_header_without_a_title_line_is_dropped():
    assert cv_sections_for_display({"header": "28 ans\nMariée", "experience": "x"}) == \
        [{"name": "Expérience", "text": "x"}]


def test_every_word_of_the_name_is_masked():
    sections = [{"name": "Profil", "text": "Mme Doe, comptable. Contact : J. Doe-Martin"},
                {"name": "Expérience", "text": "Doelan SARL 2019"}]
    out = mask_name(sections, "Jane Doe-Martin")
    assert out[0]["text"] == "Mme [nom], comptable. Contact : J. [nom]-[nom]"
    assert out[1]["text"] == "Doelan SARL 2019"                 # whole words only
    assert mask_name(sections, None) == sections


def test_kit_carries_cv_sections_when_available():
    kit = build_kit(make_pool(), "a2", ["cv_a", "cv_b"], PROFILES, OFFERS,
                    cv_texts={"cv_a": [{"name": "Expérience", "text": "x"}]})
    assert kit["cvs"][0]["sections"] == [{"name": "Expérience", "text": "x"}]
    assert kit["cvs"][1]["sections"] is None             # fallback: the parsed profile


# ---------------------------------------------------------------- guide
def test_markdown_subset():
    out = markdown_to_html("# Titre\n\nUn **gras** et *italique* <b>.\n\n- un\n- deux\n\n"
                           "1. premier\n2. second\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n---")
    assert "<h1>Titre</h1>" in out
    assert "<p>Un <strong>gras</strong> et <em>italique</em> &lt;b&gt;.</p>" in out
    assert "<ul><li>un</li><li>deux</li></ul>" in out
    assert "<ol><li>premier</li><li>second</li></ol>" in out
    assert "<thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr>" in out
    assert "<hr>" in out


def test_the_guide_converts_without_leftover_markdown():
    out = markdown_to_html((ROOT / "docs" / "annotation_guide.md").read_text(encoding="utf-8"))
    text = re.sub(r"<[^>]+>", "", out)
    assert "**" not in text and "|---" not in text
    assert out.count("<table>") == 1 and "<h2>Cas particuliers</h2>" in out


# ---------------------------------------------------------------- kit
def make_pool():
    pairs1, _ = extend_cv_pool([], union_runs({"x": [10, 11, 12]}), "cv_a", 1)
    pairs2, _ = extend_cv_pool([], union_runs({"x": [11, 13]}), "cv_b", 1)
    return {"kit_id": "pool-test", "cvs": {"cv_a": {"pairs": pairs1}, "cv_b": {"pairs": pairs2}}}


OFFERS = {i: offer_for_display(i, f"Offre {i}", None, None, "texte </script> <b>", {})
          for i in (10, 11, 12, 13)}
PROFILES = {"cv_a": profile_for_display({"title": "A"}), "cv_b": profile_for_display({"title": "B"})}


def test_kit_puts_the_warmup_first_and_carries_no_score_or_system():
    kit = build_kit(make_pool(), "a2", ["cv_a"], PROFILES, OFFERS, warmup="cv_b")
    assert [c["cv_key"] for c in kit["cvs"]] == ["cv_b", "cv_a"]
    assert [c["warmup"] for c in kit["cvs"]] == [True, False]
    assert set(kit["offers"]) == {"10", "11", "12", "13"}
    dumped = json.dumps(kit)
    assert '"runs"' not in dumped and '"rank"' not in dumped and '"score"' not in dumped
    assert kit["cvs"][1]["pairs"][0]["id"] == pair_id("cv_a", kit["cvs"][1]["pairs"][0]["offer_id"])


def test_kit_fails_loudly_on_missing_offers_or_cvs():
    with pytest.raises(KeyError):
        build_kit(make_pool(), "a2", ["cv_a"], PROFILES, {10: OFFERS[10]})
    with pytest.raises(KeyError):
        build_kit(make_pool(), "a2", ["cv_z"], PROFILES, OFFERS)


def test_rendered_tool_embeds_data_safely():
    kit = build_kit(make_pool(), "a2", ["cv_a", "cv_b"], PROFILES, OFFERS)
    page = render_tool(kit, "# Guide\n\nTexte")
    assert "__KIT_JSON__" not in page and "__GUIDE_HTML__" not in page
    assert "<h1>Guide</h1>" in page
    block = re.search(r'<script id="kit-data" type="application/json">(.*?)</script>', page, re.S)
    assert json.loads(block.group(1)) == kit            # the "</script>" in an offer did not end it


def test_template_markers_are_checked():
    with pytest.raises(ValueError):
        render_tool({"cvs": []}, "", template="<html>__KIT_JSON__</html>")
    assert TEMPLATE.read_text(encoding="utf-8").count("__KIT_JSON__") == 1


# ---------------------------------------------------------------- labels
def entry(label, at):
    return {"label": label, "unsure": False, "note": "", "at": at, "seconds": 20}


def test_merge_keeps_the_latest_judgment_and_skips_bad_entries():
    known = {"cv_a:1", "cv_a:2", "cv_a:3"}
    stored = {"cv_a:1": entry(2, "2026-10-14T10:00:00Z"), "cv_a:2": entry(1, "2026-10-14T12:00:00Z")}
    incoming = {
        "cv_a:1": entry(3, "2026-10-14T11:00:00Z"),      # newer: replaces
        "cv_a:2": entry(0, "2026-10-14T09:00:00Z"),      # older: kept as stored
        "cv_a:3": entry(1, "2026-10-14T11:00:00Z"),      # new
        "cv_z:9": entry(1, "2026-10-14T11:00:00Z"),      # not in the pool
        "cv_a:4": {"label": 5, "at": "x"},               # not in the pool either
    }
    incoming["cv_a:3b"] = None
    known.add("cv_a:3b")
    merged, counts = merge_labels(stored, incoming, known)
    assert merged["cv_a:1"]["label"] == 3 and merged["cv_a:2"]["label"] == 1
    assert merged["cv_a:3"]["label"] == 1 and "cv_z:9" not in merged
    assert counts == {"added": 1, "updated": 1, "unchanged": 1, "unknown_pair": 2, "invalid": 1}


def timed(label, seconds):
    return {"label": label, "at": "2026-10-13T20:00:00Z", "seconds": seconds}


def test_review_selects_fast_positive_labels_and_all_zero_cvs():
    labels = {
        "cv_a:1": timed(3, 2.0), "cv_a:2": timed(3, 9.0), "cv_a:3": timed(2, 3.9),
        "cv_a:4": timed(1, 1.5), "cv_a:5": timed(1, 3.5), "cv_a:6": timed(0, 0.5),
    } | {f"cv_z:{i}": timed(0, 0.8) for i in range(12)} | {f"cv_s:{i}": timed(0, 0.8) for i in range(3)}
    reasons = select_review_pairs(labels)
    assert reasons["fast_2_or_3"] == ["cv_a:1", "cv_a:3"]
    assert reasons["fast_1"] == ["cv_a:4"]
    assert len(reasons["all_zero_cv"]) == 12 and all(p.startswith("cv_z:") for p in reasons["all_zero_cv"])
    # a fast 0 alone is kept, and a short all-zero CV is too small to flag


def test_review_kit_keeps_only_the_selected_pairs():
    kit = build_kit(make_pool(), "arij-review", ["cv_a", "cv_b"], PROFILES, OFFERS,
                    only_pairs={"cv_a:11"})
    assert [c["cv_key"] for c in kit["cvs"]] == ["cv_a"]
    assert [p["id"] for p in kit["cvs"][0]["pairs"]] == ["cv_a:11"]
    assert set(kit["offers"]) == {"11"} and kit["min_seconds_positive"] == 3.0


def test_read_export_checks_the_format(tmp_path):
    good = tmp_path / "labels.json"
    good.write_text(json.dumps({"format": LABELS_FORMAT, "kit_id": "k", "annotator": "a", "labels": {}}))
    assert read_export(good)["annotator"] == "a"
    bad = tmp_path / "other.json"
    bad.write_text(json.dumps({"labels": {}}))
    with pytest.raises(ValueError):
        read_export(bad)


def test_final_labels_layer_review_and_adjudication():
    first = {"x:1": timed(3, 2), "x:2": timed(0, 1), "x:3": timed(2, 9)}
    review = {"x:1": timed(2, 9)}
    adjudicated = {"x:1": timed(1, 20), "x:3": timed(3, 20)}
    assert final_labels(first, review, adjudicated) == {"x:1": 1, "x:2": 0, "x:3": 3}
    assert final_labels(first, None) == {"x:1": 3, "x:2": 0, "x:3": 2}


def test_disagreements_keep_only_large_gaps_on_shared_pairs():
    a = {"x:1": 3, "x:2": 1, "x:3": 0, "x:4": 2}
    b = {"x:1": 0, "x:2": 2, "x:3": 2}
    assert disagreements(a, b) == ["x:1", "x:3"]
    assert disagreements(a, b, min_diff=1) == ["x:1", "x:2", "x:3"]


def test_shown_labels_reach_the_kit_only_when_given():
    kit = build_kit(make_pool(), "arij-adjudicated", ["cv_a"], PROFILES, OFFERS,
                    only_pairs={"cv_a:10"}, shown_labels={"cv_a:10": {"arij": 3, "a2": 0}})
    assert kit["shown_labels"] == {"cv_a:10": {"arij": 3, "a2": 0}}
    assert build_kit(make_pool(), "a2", ["cv_a"], PROFILES, OFFERS)["shown_labels"] == {}


def test_qrels_take_the_last_layer_and_require_every_pair():
    from scripts.annotation_kit import build_qrels
    pool = make_pool() | {"rounds": [{"catalog": {"max_offer_id": 99}}]}
    first = {p: timed(0, 5) for p in ["cv_a:10", "cv_a:11", "cv_a:12", "cv_b:11", "cv_b:13"]}
    q = build_qrels(pool, "arij", {"arij": first, "arij-review": {"cv_a:10": timed(3, 9)},
                                   "arij-adjudicated": {"cv_b:13": timed(2, 9)}})
    assert q["qrels"] == {"cv_a": {"10": 3, "11": 0, "12": 0}, "cv_b": {"11": 0, "13": 2}}
    assert q["source_counts"] == {"arij": 3, "arij-review": 1, "arij-adjudicated": 1}
    assert q["catalog"] == {"max_offer_id": 99}
    del first["cv_b:13"]
    with pytest.raises(SystemExit):
        build_qrels(pool, "arij", {"arij": first})
