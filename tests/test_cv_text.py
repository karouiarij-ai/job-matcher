import sys
from pathlib import Path

import pymupdf
import pytest
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from cv_text import (  # noqa: E402
    Block, CVTextError, extract_cv_text, find_column_split, order_blocks, tidy,
)

W = 600.0


def B(x0, y0, x1, y1, text):
    return Block(x0, y0, x1, y1, text)


def texts(blocks):
    return [b.text for b in blocks]


def _two_columns():
    left = [B(50, y, 250, y + 40, f"L{i}") for i, y in enumerate((100, 300, 500), 1)]
    right = [B(350, y, 550, y + 40, f"R{i}") for i, y in enumerate((100, 300, 500), 1)]
    return left, right


def test_tidy_collapses_spaces_and_blank_lines():
    assert tidy("a  b\u00a0c\r\n\n\n\n d \n") == "a b c\n\nd"


def test_two_columns_are_read_column_by_column():
    left, right = _two_columns()
    row_by_row = [left[0], right[0], left[1], right[1], left[2], right[2]]
    assert texts(order_blocks(row_by_row, W)) == ["L1", "L2", "L3", "R1", "R2", "R3"]


def test_full_width_header_stays_first():
    left, right = _two_columns()
    header = B(100, 20, 500, 60, "HEADER")
    blocks = [right[0], header, left[0], left[1], right[1], left[2], right[2]]
    assert texts(order_blocks(blocks, W)) == ["HEADER", "L1", "L2", "L3", "R1", "R2", "R3"]


def test_single_column_is_read_top_to_bottom():
    blocks = [B(50, 300, 550, 340, "C"), B(50, 100, 550, 140, "A"),
              B(50, 200, 550, 240, "B"), B(50, 400, 550, 440, "D")]
    assert find_column_split(blocks, W) is None
    assert texts(order_blocks(blocks, W)) == ["A", "B", "C", "D"]


def test_dates_on_the_right_do_not_make_a_column():
    rows = []
    for i, y in enumerate((100, 200, 300), 1):
        rows += [B(50, y, 400, y + 40, f"job{i}"), B(450, y, 550, y + 40, f"date{i}")]
    assert find_column_split(rows, W) is None
    assert texts(order_blocks(rows, W)) == ["job1", "date1", "job2", "date2", "job3", "date3"]


def test_narrow_sidebar_is_a_column():
    sidebar = [B(30, 100, 190, 140, "S1"), B(30, 300, 190, 340, "S2")]
    main = [B(230, 100, 560, 140, "M1"), B(230, 200, 560, 240, "M2"), B(230, 300, 560, 340, "M3")]
    mixed = [main[0], sidebar[0], main[1], main[2], sidebar[1]]
    assert texts(order_blocks(mixed, W)) == ["S1", "S2", "M1", "M2", "M3"]


def _pdf(path, boxes):
    doc = pymupdf.open()
    page = doc.new_page()
    for rect, text in boxes:
        assert page.insert_textbox(pymupdf.Rect(*rect), text) >= 0   # negative = does not fit
    doc.save(str(path))
    doc.close()


def test_pdf_single_column(tmp_path):
    path = tmp_path / "cv.pdf"
    text = "Ingénieur logiciel avec cinq ans d'expérience en développement web, Angular et Spring Boot. " * 3
    _pdf(path, [((50, 50, 545, 250), text)])
    result = extract_cv_text(path)
    assert result.method == "pdf" and result.n_pages == 1
    assert "Spring Boot" in " ".join(result.text.split())


def test_pdf_two_columns_reading_order(tmp_path):
    path = tmp_path / "two_columns.pdf"
    boxes = []
    for i, y in enumerate((100, 300, 500), 1):    # written row by row on purpose
        boxes.append(((50, y, 250, y + 60), f"LEFTBLOCK{i} " + "alpha beta gamma delta " * 4))
        boxes.append(((330, y, 545, y + 60), f"RIGHTBLOCK{i} " + "alpha beta gamma delta " * 4))
    _pdf(path, boxes)
    text = extract_cv_text(path).text
    positions = ([text.index(f"LEFTBLOCK{i}") for i in (1, 2, 3)]
                 + [text.index(f"RIGHTBLOCK{i}") for i in (1, 2, 3)])
    assert positions == sorted(positions)


def test_pdf_without_text_needs_ocr(tmp_path, monkeypatch):
    path = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(path))
    doc.close()
    monkeypatch.setenv("TESSERACT_CMD", "tesseract-not-installed")
    with pytest.raises(CVTextError, match="OCR"):
        extract_cv_text(path)


def test_docx_keeps_document_order_including_tables(tmp_path):
    doc = Document()
    doc.add_paragraph("Intro paragraph")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Cell A"
    table.cell(0, 1).text = "Cell B"
    doc.add_paragraph("Outro paragraph")
    path = tmp_path / "cv.docx"
    doc.save(str(path))
    result = extract_cv_text(path)
    assert result.method == "docx"
    positions = [result.text.index(s) for s in ("Intro", "Cell A", "Cell B", "Outro")]
    assert positions == sorted(positions)


def test_unsupported_and_missing_files(tmp_path):
    other = tmp_path / "cv.doc"
    other.write_bytes(b"x")
    with pytest.raises(CVTextError, match="unsupported"):
        extract_cv_text(other)
    with pytest.raises(CVTextError, match="not found"):
        extract_cv_text(tmp_path / "missing.pdf")