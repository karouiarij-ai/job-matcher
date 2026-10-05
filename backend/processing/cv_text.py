"""Text extraction from CV files (PDF and DOCX).

PDF : PyMuPDF text blocks, re-ordered column by column for two-column templates.
      A PDF with almost no embedded text is treated as a scan and read with
      Tesseract OCR (run as a command-line program).
DOCX: python-docx, paragraphs and table cells in document order.

Everything runs locally: no CV text leaves the machine.

Usage:
    python backend/processing/cv_text.py path/to/cv.pdf
    python backend/processing/cv_text.py path/to/cv.pdf --ocr   # force OCR (test)
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[2]

MIN_CHARS_PER_PAGE = 100   # fewer characters per page on average: the PDF is a scan
MAX_OCR_PAGES = 4          # a CV is short; bounds the OCR time
OCR_DPI = 200
OCR_LANGS = "fra+eng"
OCR_TIMEOUT = 120          # seconds per page

# Column detection (positions in PDF points, sizes as a share of the page width)
SPLIT_WINDOW = (0.25, 0.72)   # the gap between two columns lies in this share of the width
MIN_GAP = 8.0                 # empty strip between the two columns
MIN_COLUMN = 0.2              # each column is at least 20% of the page wide
MAX_CROSSING = 0.25           # share of blocks allowed to span both columns (headers, titles)


class CVTextError(Exception):
    """The CV file cannot be turned into text (unsupported, protected, empty, no OCR)."""


@dataclass(frozen=True)
class Block:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class CVText:
    text: str
    method: str                      # "pdf", "ocr" or "docx"
    n_pages: int | None = None
    warnings: list[str] = field(default_factory=list)


def tidy(text: str) -> str:
    """Normalize spaces and line breaks; keep at most one blank line in a row."""
    text = text.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in (" ".join(raw.split()) for raw in text.split("\n")):
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _top_down(block: Block) -> tuple[float, float]:
    return (block.y0, block.x0)


def find_column_split(blocks: list[Block], page_width: float) -> float | None:
    """Return the x position separating two text columns, or None for a single column."""
    n = len(blocks)
    if n < 4:
        return None
    low, high = SPLIT_WINDOW
    best: tuple[int, float, float] | None = None   # (crossing blocks, -gap, centre)
    for c in range(int(low * page_width), int(high * page_width) + 1, 2):
        left = [b for b in blocks if b.x1 <= c]
        right = [b for b in blocks if b.x0 >= c]
        crossing = n - len(left) - len(right)
        if len(left) < 2 or len(right) < 2 or crossing > MAX_CROSSING * n:
            continue
        left_edge = max(b.x1 for b in left)
        right_edge = min(b.x0 for b in right)
        gap = right_edge - left_edge
        left_width = left_edge - min(b.x0 for b in left)
        right_width = max(b.x1 for b in right) - right_edge
        if gap < MIN_GAP or min(left_width, right_width) < MIN_COLUMN * page_width:
            continue
        candidate = (crossing, -gap, (left_edge + right_edge) / 2)
        if best is None or candidate < best:
            best = candidate
    return None if best is None else best[2]


def order_blocks(blocks: list[Block], page_width: float) -> list[Block]:
    """Reading order: top to bottom, or column by column when two columns are found.

    Blocks spanning both columns (a header, a section title) split the page into
    bands: each band is read left column first, then right column.
    """
    split = find_column_split(blocks, page_width)
    if split is None:
        return sorted(blocks, key=_top_down)
    left: list[Block] = []
    right: list[Block] = []
    spanning: list[Block] = []
    for b in sorted(blocks, key=_top_down):
        if b.x1 <= split:
            left.append(b)
        elif b.x0 >= split:
            right.append(b)
        else:
            spanning.append(b)
    ordered: list[Block] = []
    li = ri = 0
    for s in spanning:
        while li < len(left) and left[li].y0 < s.y0:
            ordered.append(left[li])
            li += 1
        while ri < len(right) and right[ri].y0 < s.y0:
            ordered.append(right[ri])
            ri += 1
        ordered.append(s)
    ordered.extend(left[li:])
    ordered.extend(right[ri:])
    return ordered


def _page_blocks(page) -> list[Block]:
    blocks = []
    for item in page.get_text("blocks"):
        x0, y0, x1, y1, text, _, kind = item[:7]
        if kind == 0 and text.strip():          # kind 0 = text, 1 = image
            blocks.append(Block(x0, y0, x1, y1, text.strip()))
    return blocks


def _ocr_pages(doc) -> str:
    cmd = os.environ.get("TESSERACT_CMD") or "tesseract"
    parts = []
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(min(doc.page_count, MAX_OCR_PAGES)):
            png = Path(tmp) / f"page{i}.png"
            doc[i].get_pixmap(dpi=OCR_DPI).save(str(png))
            try:
                result = subprocess.run(
                    [cmd, str(png), "stdout", "-l", OCR_LANGS],
                    capture_output=True, text=True, encoding="utf-8", timeout=OCR_TIMEOUT,
                )
            except (FileNotFoundError, PermissionError) as exc:
                raise CVTextError(f"OCR unavailable: Tesseract not found ({cmd})") from exc
            except subprocess.TimeoutExpired as exc:
                raise CVTextError("OCR timed out") from exc
            if result.returncode != 0:
                raise CVTextError(f"OCR failed: {result.stderr.strip()[:200]}")
            parts.append(result.stdout)
    return tidy("\n\n".join(parts))


def extract_pdf(path: Path, force_ocr: bool = False) -> CVText:
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:    # corrupted file, not a PDF...
        raise CVTextError(f"cannot open the PDF ({exc.__class__.__name__})") from exc
    try:
        if doc.needs_pass:
            raise CVTextError("the PDF is password-protected")
        n_pages = doc.page_count
        warnings: list[str] = []
        text = ""
        if not force_ocr:
            pages = ["\n\n".join(b.text for b in order_blocks(_page_blocks(p), p.rect.width))
                     for p in doc]
            text = tidy("\n\n".join(pages))
        if force_ocr or len(text) < MIN_CHARS_PER_PAGE * n_pages:
            if not force_ocr:
                warnings.append("almost no embedded text: scanned PDF, read with OCR")
            if n_pages > MAX_OCR_PAGES:
                warnings.append(f"only the first {MAX_OCR_PAGES} pages were read with OCR")
            text = _ocr_pages(doc)
            method = "ocr"
        else:
            method = "pdf"
    finally:
        doc.close()
    if not text:
        raise CVTextError("no text could be extracted")
    return CVText(text, method, n_pages, warnings)


def extract_docx(path: Path) -> CVText:
    try:
        doc = Document(str(path))
    except Exception as exc:
        raise CVTextError(f"cannot open the DOCX ({exc.__class__.__name__})") from exc
    parts: list[str] = []
    for child in doc.element.body.iterchildren():       # body order: paragraphs and tables
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            parts.append(Paragraph(child, doc).text)
        elif tag == "tbl":
            for row in Table(child, doc).rows:
                seen, cells = [], []
                for cell in row.cells:                  # merged cells repeat: keep one copy
                    if any(cell._tc is tc for tc in seen):
                        continue
                    seen.append(cell._tc)
                    cells.append(cell.text.strip())
                parts.append("\n".join(c for c in cells if c))
    text = tidy("\n".join(parts))
    if not text:
        raise CVTextError("no text could be extracted")
    return CVText(text, "docx")


def extract_cv_text(path: str | Path, force_ocr: bool = False) -> CVText:
    path = Path(path)
    if not path.is_file():
        raise CVTextError(f"file not found: {path.name}")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path, force_ocr)
    if suffix == ".docx":
        return extract_docx(path)
    raise CVTextError(f"unsupported file type '{suffix}': a PDF or DOCX is expected")


def _load_env_file(path: Path) -> None:
    """Minimal .env reader so the command line finds TESSERACT_CMD."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract the text of a CV (PDF or DOCX)")
    parser.add_argument("path", type=Path)
    parser.add_argument("--ocr", action="store_true", help="force OCR (PDF only)")
    parser.add_argument("--chars", type=int, default=1500, help="characters to print")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _load_env_file(ROOT / ".env")
    try:
        result = extract_cv_text(args.path, force_ocr=args.ocr)
    except CVTextError as exc:
        raise SystemExit(f"error: {exc}")
    print(f"method={result.method} pages={result.n_pages} chars={len(result.text)}")
    for warning in result.warnings:
        print("warning:", warning)
    print("-" * 60)
    print(result.text[: args.chars])


if __name__ == "__main__":
    main()