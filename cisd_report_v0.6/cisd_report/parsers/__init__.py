"""Step 2: one parser per input type. Each returns a list of Evidence items."""

from __future__ import annotations

from pathlib import Path
from typing import List

from ..evidence import Evidence


def parse_file(data: bytes, file_name: str) -> List[Evidence]:
    """Route a file to its parser by extension. Scanned PDFs and images need
    the vision reader (the legal platform's page pipeline), not connected yet."""
    ext = Path(file_name).suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from .excel import parse_workbook
        return parse_workbook(data, file_name)
    if ext in (".txt", ".md", ".csv"):
        from .text import parse_text
        return parse_text(data, file_name)
    if ext == ".docx":
        from .docx import parse_docx
        return parse_docx(data, file_name)
    if ext == ".pdf":
        from .pdf import parse_pdf
        return parse_pdf(data, file_name)
    raise ValueError(f"No parser yet for '{ext}' files ({file_name}).")
