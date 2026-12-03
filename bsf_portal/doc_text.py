"""Plain-text extraction from uploaded documents (used by the CR & BRD analyser)."""
from __future__ import annotations

import io
import warnings
from typing import Optional

import docx
import pandas as pd


class ExtractionError(Exception):
    pass


def spreadsheet_to_text(name: str, data: bytes) -> str:
    """A text dump of a workbook or CSV: every sheet, merged-cell groups forward-filled."""
    if name.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(data))
        return "--- Dataset: %s ---\n%s" % (name, df.to_string(index=False))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            book = pd.ExcelFile(io.BytesIO(data), engine="openpyxl")
        except ImportError as exc:
            raise ExtractionError("openpyxl is not installed in this code environment") from exc
        except Exception as exc:
            raise ExtractionError("cannot read %s: %s" % (name, exc)) from exc
        parts = ["--- File: %s ---" % name]
        for sheet in book.sheet_names:
            df = pd.read_excel(book, sheet_name=sheet, header=None).ffill(axis=0)
            parts.append("\n--- Sheet: %s ---" % sheet)
            parts.append(df.dropna(how="all").fillna("").to_string(index=False, header=False))
    return "\n".join(parts).strip()


def document_to_text(name: str, data: bytes) -> str:
    low = name.lower()
    if low.endswith(".docx"):
        d = docx.Document(io.BytesIO(data))
        text = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                text.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(text).strip()
    if low.endswith(".pdf"):
        try:
            import pdfplumber
        except ImportError as exc:
            raise ExtractionError("pdfplumber is not installed; upload a .docx instead") from exc
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join(filter(None, (page.extract_text() for page in pdf.pages))).strip()
    raise ExtractionError("unsupported document type: %s" % name)
