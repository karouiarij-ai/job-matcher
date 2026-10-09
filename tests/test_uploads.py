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


def test_upload_key_depends_only_on_content():
    key = upload_key(b"abc")
    assert key == upload_key(b"abc")
    assert key != upload_key(b"abd")
    assert key.startswith("up_") and len(key) == 15