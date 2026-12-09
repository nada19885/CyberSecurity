"""Word documents (.docx): one evidence item per paragraph and per table row.

Standard library only (zipfile + ElementTree), like the report filler.
Headings are kept as their own items and remembered, so each item's location
says where it is ("Section 'Scope' > paragraph 12", "table 2, row 4").
Table rows are written "Header: value | Header: value" so a row can be
quoted with its labels, the same way questionnaire rows are.
Text boxes, headers and footers are not read (they rarely hold content and
often repeat on every page).
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import List

from ..evidence import Evidence

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _text(el) -> str:
    """Visible text of a paragraph or cell, without text boxes (drawings inside
    a paragraph, e.g. the cover page, which Word also stores twice)."""
    out = []

    def walk(node):
        for child in node:
            if child.tag == W + "txbxContent" or child.tag.endswith("}AlternateContent"):
                continue
            if child.tag == W + "t" and child.text:
                out.append(child.text)
            elif child.tag in (W + "tab", W + "br", W + "cr"):
                out.append(" ")
            walk(child)
    walk(el)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _style(p) -> str:
    ps = p.find(f"{W}pPr/{W}pStyle")
    return ps.get(W + "val", "") if ps is not None else ""


def _rows(tbl):
    for tr in tbl.iter(W + "tr"):
        yield [_text(tc) for tc in tr.iter(W + "tc")]


def parse_docx(data: bytes, file_name: str) -> List[Evidence]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(W + "body")
    items: List[Evidence] = []
    heading, para_no, table_no = "", 0, 0
    for el in body:
        if el.tag == W + "p":
            text = _text(el)
            if not text:
                continue
            para_no += 1
            style = _style(el)
            if style.lower().startswith("heading") or style.lower() == "title":
                heading = text
                items.append(Evidence(text, file_name, f"heading (paragraph {para_no})", method="docx"))
                continue
            where = f"section '{heading}' > paragraph {para_no}" if heading else f"paragraph {para_no}"
            items.append(Evidence(text, file_name, where, method="docx"))
        elif el.tag == W + "tbl":
            table_no += 1
            rows = list(_rows(el))
            if not rows:
                continue
            header = rows[0]
            width = max(len(r) for r in rows)
            # 2-column tables are label | value lists; wider tables have a header row
            labelled = width > 2 and len(rows) > 1 and all(h and len(h) < 60 for h in header)
            for r, row in enumerate(rows, 1):
                if not any(row):
                    continue
                if labelled and r > 1:
                    cells = [f"{h}: {v}" if h else v for h, v in zip(header, row) if v]
                else:
                    cells = [v for v in row if v]
                text = " | ".join(dict.fromkeys(cells))       # merged cells repeat their text
                where = f"table {table_no}, row {r}" + (f" (section '{heading}')" if heading else "")
                items.append(Evidence(text, file_name, where, method="docx"))
    return items
