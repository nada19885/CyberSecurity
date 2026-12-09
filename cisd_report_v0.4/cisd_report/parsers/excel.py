"""Excel questionnaires and spreadsheets, read with openpyxl.

What this fixes compared with the old pandas `to_string()` dump:
  - hidden sheets, rows and columns are skipped (the questionnaire keeps its
    dropdown option lists in hidden columns; they are not answers);
  - formula cells give their saved result (data_only=True);
  - merged cells give their top-left value; a question label merged down over
    several option rows is repeated on each option row, so every option keeps
    its question;
  - placeholders ("Select", "To be filled...") are written as "(not answered)"
    so the LLM sees the question exists but has no answer;
  - no column padding: one compact line per row, with the column headers;
  - every row is one evidence item located as Sheet!A3:D3.

Header rows: a row whose first filled cell is "#" names the columns of the
rows below it (until the next header row). Rows without a header are written
as their values joined by " | ".
"""

from __future__ import annotations

import datetime as _dt
import io
import re
from typing import Dict, List, Optional, Set, Tuple

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from ..config import EXCEL_PLACEHOLDERS, EXCEL_REFERENCE_SHEETS
from ..evidence import Evidence

NOT_ANSWERED = "(not answered)"


def _is_placeholder(text: str) -> bool:
    t = text.strip().lower()
    return any(t == p or t.startswith(p + " ") for p in EXCEL_PLACEHOLDERS)


def _clean(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, _dt.datetime):
        return value.date().isoformat() if value.time() == _dt.time(0) else value.isoformat(sep=" ")
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = re.sub(r"[ \t]+", " ", str(value)).strip()
    text = re.sub(r"\s*\n\s*", " ; ", text)
    return text or None


def _hidden_columns(ws) -> Set[int]:
    hidden = set()
    for key, dim in ws.column_dimensions.items():
        if dim.hidden:
            lo = dim.min or 0
            hi = dim.max or 0
            if not lo:
                from openpyxl.utils import column_index_from_string
                lo = hi = column_index_from_string(key)
            hidden.update(range(lo, min(hi, ws.max_column) + 1))
    return hidden


def _merged_map(ws) -> Dict[Tuple[int, int], Tuple[int, int, str]]:
    """(row, col) -> (top row, left col, 'v' if merged down / 'h' across only)."""
    out = {}
    for rng in ws.merged_cells.ranges:
        kind = "v" if rng.max_row > rng.min_row else "h"
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                out[(r, c)] = (rng.min_row, rng.min_col, kind)
    return out


def parse_workbook(data: bytes, file_name: str) -> List[Evidence]:
    wb = load_workbook(io.BytesIO(data), data_only=True)
    items: List[Evidence] = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        kind = "reference" if ws.title.strip().lower() in EXCEL_REFERENCE_SHEETS else "content"
        hidden_cols = _hidden_columns(ws)
        merged = _merged_map(ws)
        headers: Dict[int, str] = {}

        for r in range(1, ws.max_row + 1):
            if ws.row_dimensions[r].hidden:
                continue
            cells: List[Tuple[int, str]] = []
            own_value = False                         # at least one cell that is not a label merged down from above
            seen_origins = set()
            for c in range(1, ws.max_column + 1):
                if c in hidden_cols:
                    continue
                origin = merged.get((r, c))
                if origin:
                    top, left, mkind = origin
                    if (top, left) in seen_origins:
                        continue                      # same merged cell already taken in this row
                    seen_origins.add((top, left))
                    if left in hidden_cols:
                        continue
                    value = ws.cell(top, left).value
                    if top != r and mkind != "v":
                        continue
                else:
                    value = ws.cell(r, c).value
                text = _clean(value)
                if text is None:
                    continue
                if not origin or origin[0] == r:
                    own_value = True
                cells.append((c, NOT_ANSWERED if _is_placeholder(text) else text))

            if not cells or not own_value:
                continue
            first = cells[0][1]
            if first == "#":                          # header row: names the columns below
                headers = {c: t for c, t in cells}
                items.append(Evidence("Columns: " + " | ".join(t for _, t in cells), file_name,
                                      f"{ws.title}!{get_column_letter(cells[0][0])}{r}:{get_column_letter(cells[-1][0])}{r}",
                                      kind=kind, method="openpyxl", meta={"row": r, "header": True}))
                continue
            if len(cells) == 1 and cells[0][1] != NOT_ANSWERED and not headers.get(cells[0][0]):
                headers = {}                          # a lone title row ends the previous table

            parts = []
            for c, t in cells:
                h = headers.get(c)
                if not h and headers:                 # a column the header row does not name
                    h = f"Column {get_column_letter(c)}"
                parts.append(f"{h}: {t}" if h else t)
            text = " | ".join(parts)
            if all(t == NOT_ANSWERED for c, t in cells if headers.get(c) != "#"):
                continue                              # only a row number and placeholders: an empty spare row
            loc = f"{ws.title}!{get_column_letter(cells[0][0])}{r}"
            if len(cells) > 1:
                loc += f":{get_column_letter(cells[-1][0])}{r}"
            items.append(Evidence(text, file_name, loc, kind=kind, method="openpyxl",
                                  meta={"sheet": ws.title, "row": r,
                                        "unanswered": any(t == NOT_ANSWERED for _, t in cells)}))
    return items
