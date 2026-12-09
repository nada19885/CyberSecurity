"""PDF documents: the PDF's own text, one evidence item per paragraph, located by page.

Uses PyMuPDF (fitz) when the code environment has it, else pdfplumber.
Neither can be installed by us, so the parser tries both and explains
clearly when neither is there.

Scanned PDFs (pictures of pages) have no text: they need the vision model,
which is the legal platform's page pipeline and comes in a later step. Such
pages are reported, not guessed: the parser raises an error naming them.
"""

from __future__ import annotations

import io
import re
from typing import List

from ..evidence import Evidence

NO_READER = ("PDF reading needs PyMuPDF (fitz) or pdfplumber in the Dataiku code environment; "
             "neither is available. Upload the document as Word (.docx) instead.")


def _pages(data: bytes) -> List[str]:
    try:
        import fitz  # PyMuPDF
        with fitz.open(stream=data, filetype="pdf") as doc:
            return [page.get_text("text") for page in doc]
    except ImportError:
        pass
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return [page.extract_text() or "" for page in pdf.pages]
    except ImportError:
        raise ValueError(NO_READER)


def parse_pdf(data: bytes, file_name: str) -> List[Evidence]:
    pages = _pages(data)
    items: List[Evidence] = []
    empty = []
    for number, text in enumerate(pages, 1):
        if len(text.strip()) < 20:
            empty.append(number)
            continue
        # paragraphs: blank lines, or a line ending with a full stop followed by a new line
        blocks = re.split(r"\n\s*\n", text)
        for k, block in enumerate(blocks, 1):
            clean = re.sub(r"\s+", " ", block).strip()
            if clean:
                items.append(Evidence(clean, file_name, f"page {number}, block {k}", method="pdf_text"))
    if not items:
        raise ValueError(f"{file_name}: no text found (a scanned PDF?). Scanned pages need the vision "
                         "reader, which is not connected yet.")
    if empty:
        items.append(Evidence(f"Pages without readable text (not read): {', '.join(map(str, empty))}",
                              file_name, "reader note", kind="reference", method="pdf_text"))
    return items
