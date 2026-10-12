from scripts.cv_stats import describe, document_frequency, latex_escape, load_sectors, skill_key


def test_skill_key_casefolds_and_collapses_spaces():
    assert skill_key("  Spring   Boot ") == "spring boot"
    assert skill_key("C#") == "c#"


def test_document_frequency_counts_each_skill_once_per_document():
    docs = [["Python", "python", "SQL"], ["Python"], ["PYTHON"], [], None]
    counts, labels = document_frequency(docs)
    assert counts["python"] == 3
    assert counts["sql"] == 1
    assert labels["python"] == "Python"


def test_describe_ignores_unknown_values():
    assert describe([3, None, 1, 2]) == {"median": 2, "min": 1, "max": 3, "unknown": 1}
    assert describe([None]) == {"median": None, "min": None, "max": None, "unknown": 1}


def test_latex_escape_special_characters():
    assert latex_escape("C# & R&D 100%_") == r"C\# \& R\&D 100\%\_"


def test_load_sectors_handles_bom(tmp_path):
    path = tmp_path / "sectors.csv"
    path.write_text("cv_id,title,sector\ncv_1,Dev,IT\ncv_2,X,\n", encoding="utf-8-sig")
    assert load_sectors(path) == {"cv_1": "IT", "cv_2": ""}
