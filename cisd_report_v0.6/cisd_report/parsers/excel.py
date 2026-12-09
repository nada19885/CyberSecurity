"""Excel workbooks, read faithfully with openpyxl: what a person sees, nothing guessed.

General by design. Nothing here knows any questionnaire's layout, wording,
sheet names or placeholder texts. Python only records FACTS about the cells;
the model reads the rows (like a person reading the sheet) and decides what is
a header, a question, an answer or an unanswered prompt. Every answer it gives
is then checked against these rows (validation.py) and verified (isra/verify.py).

What is extracted, and why:
  - one evidence item per non-empty visible row, every value with its cell
    address: "A15: 11 | B15: Application Access | C15: Internal Application".
    The address lets each answer be traced to its cell, and makes quotes unique;
  - hidden sheets, rows and columns are not shown (they hold helper lists and
    lookups, not what the person filling the form sees); they are still used
    to resolve dropdown options;
  - formulas give their saved result (what Excel displays);
  - merged cells: a label merged DOWN over several rows is repeated on each
    row, so every row keeps its question; a cell merged ACROSS is shown once;
  - cell comments are part of the content (a person wrote them);
  - legacy checkboxes (form controls) are shown as [x] / [ ] with their label,
    at the cell they sit on.

Facts the model sees next to the row, but that are NOT part of the quotable
text (so a value cannot be "quoted" from a list of options):
  - a dropdown cell's allowed options;
  - a formula cell whose result only copies hidden cells: pre-set text of the
    form, not typed by a person (e.g. "To be filled" copied from a hidden
    column). Such values are also listed in meta["preset_values"], and an
    answer equal to one of them is never confirmed (validation.py).
"""

from __future__ import annotations

import datetime as _dt
import io
import posixpath
import re
import zipfile
from typing import Dict, List, Optional, Set, Tuple

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter

from ..evidence import Evidence

_REF = re.compile(r"(?:(?:'((?:[^']|'')+)'|([A-Za-z0-9_.]+))!)?\$?([A-Z]{1,3})\$?(\d+)(?![\d(])")
_RANGE = re.compile(r"^(?:(?:'((?:[^']|'')+)'|([^!]+))!)?\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?$")


def _clean(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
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
            lo, hi = dim.min or 0, dim.max or 0
            if not lo:
                lo = hi = column_index_from_string(key)
            hidden.update(range(lo, max(lo, hi) + 1))
    return hidden


def _hidden_rows(ws) -> Set[int]:
    return {r for r, dim in ws.row_dimensions.items() if dim.hidden}


def _merged_map(ws) -> Dict[Tuple[int, int], Tuple[int, int, str]]:
    """(row, col) -> (top row, left col, 'v' if merged down / 'h' across only)."""
    out = {}
    for rng in ws.merged_cells.ranges:
        kind = "v" if rng.max_row > rng.min_row else "h"
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                out[(r, c)] = (rng.min_row, rng.min_col, kind)
    return out


class _Book:
    """Both views of the workbook: saved values (what Excel shows) and formulas."""

    def __init__(self, data: bytes) -> None:
        self.values = load_workbook(io.BytesIO(data), data_only=True)
        self.formulas = load_workbook(io.BytesIO(data), data_only=False)
        self.hidden_cols = {ws.title: _hidden_columns(ws) for ws in self.formulas.worksheets}
        self.hidden_rows = {ws.title: _hidden_rows(ws) for ws in self.formulas.worksheets}
        self.hidden_sheets = {ws.title for ws in self.formulas.worksheets if ws.sheet_state != "visible"}

    def is_hidden(self, sheet: str, row: int, col: int) -> bool:
        return (sheet in self.hidden_sheets or col in self.hidden_cols.get(sheet, set())
                or row in self.hidden_rows.get(sheet, set()))

    def range_values(self, ref: str, sheet: str) -> Optional[List[str]]:
        """Values of a range such as "$E$1:$E$3", "Lists!$A$1:$A$9" or a defined name."""
        ref = ref.strip().lstrip("=")
        m = _RANGE.match(ref)
        if not m:
            target = self._defined_name(ref, sheet)
            return self.range_values(target, sheet) if target and target != ref else None
        name = (m.group(1) or "").replace("''", "'") or m.group(2) or sheet
        if name not in self.values.sheetnames:
            return None
        ws = self.values[name]
        c1, r1 = column_index_from_string(m.group(3)), int(m.group(4))
        c2 = column_index_from_string(m.group(5)) if m.group(5) else c1
        r2 = int(m.group(6)) if m.group(6) else r1
        r2 = min(r2, ws.max_row)
        out = []
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                t = _clean(ws.cell(r, c).value)
                if t is not None:
                    out.append(t)
        return out

    def _defined_name(self, name: str, sheet: str) -> Optional[str]:
        try:
            ws = self.formulas[sheet]
            dn = getattr(ws, "defined_names", {}).get(name) or self.formulas.defined_names.get(name)
            return dn.attr_text if dn is not None else None
        except Exception:
            return None

    def dropdowns(self, ws) -> List[Tuple[List[Tuple[int, int, int, int]], List[str]]]:
        """[(cell ranges, options)] for the sheet's list validations."""
        out = []
        for dv in ws.data_validations.dataValidation:
            if dv.type != "list" or not dv.formula1:
                continue
            f = dv.formula1.strip()
            if f.startswith('"') and f.endswith('"'):
                options = [o.strip() for o in f[1:-1].split(",") if o.strip()]
            else:
                options = self.range_values(f, ws.title)
            if not options:
                continue
            ranges = [(r.min_row, r.max_row, r.min_col, r.max_col) for r in dv.sqref.ranges]
            out.append((ranges, options))
        return out

    def preset_source(self, sheet: str, formula) -> Optional[str]:
        """The hidden cells a formula copies, if it refers ONLY to hidden cells."""
        if not isinstance(formula, str) or not formula.startswith("="):
            return None
        refs = []
        for m in _REF.finditer(formula):
            name = (m.group(1) or "").replace("''", "'") or m.group(2) or sheet
            refs.append((name, int(m.group(4)), column_index_from_string(m.group(3)), m.group(3) + m.group(4)))
        if not refs or not all(self.is_hidden(n, r, c) for n, r, c, _ in refs):
            return None
        return ", ".join(dict.fromkeys((f"{n}!{a}" if n != sheet else a) for n, _, _, a in refs))


# --------------------------------------------------------------------------- legacy checkboxes
def _sheet_vml_paths(z: zipfile.ZipFile) -> Dict[str, List[str]]:
    """sheet name -> its VML drawing parts (where legacy form controls live)."""
    def rels(path: str) -> Dict[str, Tuple[str, str]]:
        rp = posixpath.join(posixpath.dirname(path), "_rels", posixpath.basename(path) + ".rels")
        if rp not in z.namelist():
            return {}
        xml = z.read(rp).decode("utf-8", "replace")
        out = {}
        for m in re.finditer(r"<Relationship\b([^>]*)/?>", xml):
            a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
            target = a.get("Target", "")
            full = posixpath.normpath(posixpath.join(posixpath.dirname(path), target)) if not target.startswith("/") else target.lstrip("/")
            out[a.get("Id", "")] = (a.get("Type", ""), full)
        return out

    out: Dict[str, List[str]] = {}
    try:
        wb_xml = z.read("xl/workbook.xml").decode("utf-8", "replace")
    except KeyError:
        return out
    wb_rels = rels("xl/workbook.xml")
    for m in re.finditer(r"<(?:\w+:)?sheet\b([^>]*)/?>", wb_xml):
        attrs = m.group(1)
        name = re.search(r'name="([^"]*)"', attrs)
        rid = re.search(r'r:id="([^"]*)"', attrs) or re.search(r'\bid="([^"]*)"', attrs)
        if not name or not rid or rid.group(1) not in wb_rels:
            continue
        sheet_path = wb_rels[rid.group(1)][1]
        vml = [t for typ, t in rels(sheet_path).values() if typ.endswith("/vmlDrawing")]
        if vml:
            out[_unescape(name.group(1))] = vml
    return out


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))


def _checkboxes(data: bytes) -> Dict[str, Dict[Tuple[int, int], List[str]]]:
    """sheet -> {(row, col): ["[x] label", ...]} for legacy checkbox controls.
    VML is often not well-formed XML, so it is read with patterns."""
    out: Dict[str, Dict[Tuple[int, int], List[str]]] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for sheet, parts in _sheet_vml_paths(z).items():
                for part in parts:
                    if part not in z.namelist():
                        continue
                    vml = z.read(part).decode("utf-8", "replace")
                    for shape in re.findall(r"<v:shape\b.*?</v:shape>", vml, flags=re.S | re.I):
                        if not re.search(r'ObjectType="Checkbox"', shape, flags=re.I):
                            continue
                        anchor = re.search(r"<x:Anchor>\s*([^<]+)</x:Anchor>", shape, flags=re.I)
                        if not anchor:
                            continue
                        nums = [int(n) for n in re.findall(r"-?\d+", anchor.group(1))]
                        if len(nums) < 4:
                            continue
                        col, row = nums[0] + 1, nums[2] + 1
                        checked = re.search(r"<x:Checked>\s*(\d)\s*</x:Checked>", shape, flags=re.I)
                        state = "[x]" if checked and checked.group(1) == "1" else "[-]" if checked else "[ ]"
                        box = re.search(r"<v:textbox\b.*?>(.*?)</v:textbox>", shape, flags=re.S | re.I)
                        label = _unescape(re.sub(r"<[^>]+>", " ", box.group(1))) if box else ""
                        label = re.sub(r"\s+", " ", label).strip()
                        out.setdefault(sheet, {}).setdefault((row, col), []).append(f"{state} {label}".strip())
    except (zipfile.BadZipFile, KeyError):
        return out
    return out


# --------------------------------------------------------------------------- main
def parse_workbook(data: bytes, file_name: str) -> List[Evidence]:
    book = _Book(data)
    boxes = _checkboxes(data)
    items: List[Evidence] = []
    for ws_f in book.formulas.worksheets:
        sheet = ws_f.title
        if sheet in book.hidden_sheets:
            continue
        ws_v = book.values[sheet]
        hidden_cols, hidden_rows = book.hidden_cols[sheet], book.hidden_rows[sheet]
        merged = _merged_map(ws_f)
        dropdowns = book.dropdowns(ws_f)
        sheet_boxes = boxes.get(sheet, {})
        max_row = max([ws_f.max_row] + [r for r, _ in sheet_boxes])
        max_col = max([ws_f.max_column] + [c for _, c in sheet_boxes])

        def options_for(r: int, c: int) -> Optional[List[str]]:
            for ranges, options in dropdowns:
                if any(r1 <= r <= r2 and c1 <= c <= c2 for r1, r2, c1, c2 in ranges):
                    return options
            return None

        for r in range(1, max_row + 1):
            if r in hidden_rows:
                continue
            parts: List[str] = []
            notes: List[str] = []
            presets: List[str] = []
            own_value = False             # at least one value that is not a label merged down from above
            first_col = last_col = None
            seen = set()
            for c in range(1, max_col + 1):
                if c in hidden_cols:
                    continue
                origin = merged.get((r, c))
                top, left = (origin[0], origin[1]) if origin else (r, c)
                if origin:
                    if (top, left) in seen or left in hidden_cols:
                        continue
                    seen.add((top, left))
                    if top != r and origin[2] != "v":
                        continue
                addr = f"{get_column_letter(left)}{top}"
                cell_v, cell_f = ws_v.cell(top, left), ws_f.cell(top, left)
                text = _clean(cell_v.value)
                if cell_f.comment is not None and cell_f.comment.text and top == r:
                    note = _clean(cell_f.comment.text)
                    text = f"{text} (comment: {note})" if text else f"(comment: {note})"
                if (r, c) in sheet_boxes:
                    text = " ".join(([text] if text else []) + sheet_boxes[(r, c)])
                options = options_for(top, left)
                if text is None and options is None:
                    continue
                if text is not None:
                    parts.append(f"{addr}: {text}")
                    if top == r:
                        own_value = True
                else:
                    parts.append(f"{addr}: (empty)")
                if options is not None and top == r:
                    notes.append(f"{addr} is a dropdown with options: " + ", ".join(f'"{o}"' for o in options))
                source = book.preset_source(sheet, cell_f.value)
                if source and top == r:
                    notes.append(f"{addr} shows pre-set text copied from hidden cell(s) {source} (not typed by a person)")
                    if text is not None:
                        presets.append(text)
                elif isinstance(cell_f.value, str) and cell_f.value.startswith("=") and top == r:
                    notes.append(f"{addr} is a formula result")
                first_col = left if first_col is None else first_col
                last_col = left
            if not parts or not own_value:
                continue
            loc = f"{sheet}!{get_column_letter(first_col)}{r}"
            if last_col != first_col:
                loc += f":{get_column_letter(last_col)}{r}"
            meta = {"sheet": sheet, "row": r}
            if notes:
                meta["notes"] = notes
            if presets:
                meta["preset_values"] = presets
            items.append(Evidence(" | ".join(parts), file_name, loc, method="openpyxl", meta=meta))
    return items
