from app.uploads import file_type, upload_key


def test_pdf_and_docx_accepted():
    assert file_type("cv.PDF", b"%PDF-1.7 rest") == ".pdf"
    assert file_type("cv.docx", b"PK\x03\x04rest") == ".docx"


def test_extension_must_match_content():
    assert file_type("cv.pdf", b"PK\x03\x04rest") is None
    assert file_type("cv.docx", b"%PDF-1.7") is None


def test_other_files_rejected():
    assert file_type("cv.txt", b"hello") is None
    assert file_type(None, b"%PDF-1.7") is None
    assert file_type("cv.pdf", b"") is None


def test_upload_key_depends_on_the_content_and_the_owner():
    key = upload_key(b"abc", 7)
    assert key == upload_key(b"abc", 7)                # same file, same account: same CV
    assert key != upload_key(b"abd", 7)
    assert key != upload_key(b"abc", 8)                # another account never gets this CV
    assert key.startswith("up_") and len(key) == 15

# ---------------------------------------------------------------- processing stages

class RecordingPool:
    """Stands in for the connection pool: records every statement executed."""
    def __init__(self):
        self.sql = []

    def connection(self):
        pool = self

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                pool.sql.append((" ".join(sql.split()), params))

        return Conn()


def test_stages_are_recorded_in_order_then_cleared(monkeypatch):
    import app.uploads as uploads

    class Profile:
        def model_dump(self):
            return {"title": "Comptable", "skills": ["Sage"]}

    def fake_parse(path, on_stage=None):
        on_stage("reading")
        on_stage("understanding")
        return Profile()

    monkeypatch.setattr(uploads, "parse_cv_file", fake_parse)
    monkeypatch.setattr(uploads, "save_candidate", lambda *a, **k: None)
    monkeypatch.setattr(uploads, "embed_candidates", lambda *a, **k: (1, 0))
    monkeypatch.setattr(uploads, "embed_new_skills", lambda *a, **k: 0)
    pool = RecordingPool()
    uploads.process_upload(pool, 7, "up_x", "cv.pdf", {"m": object()})
    stages = [params[0] for sql, params in pool.sql if sql.startswith("UPDATE candidates SET stage")]
    assert stages == ["reading", "understanding", "embedding"]
    assert "stage = NULL" in pool.sql[-1][0] and "status = 'ready'" in pool.sql[-1][0]


def test_a_failure_clears_the_stage(monkeypatch):
    import app.uploads as uploads
    from processing.cv_parse import CVParseError

    def failing_parse(path, on_stage=None):
        on_stage("reading")
        raise CVParseError("no text")

    monkeypatch.setattr(uploads, "parse_cv_file", failing_parse)
    pool = RecordingPool()
    uploads.process_upload(pool, 7, "up_x", "cv.pdf", {})
    last_sql, params = pool.sql[-1]
    assert "status = 'failed'" in last_sql and "stage = NULL" in last_sql
    assert params == ("parsing failed: no text", 7)
