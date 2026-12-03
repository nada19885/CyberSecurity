"""The technical questionnaire: question list, answers, and a best-effort workbook reader.

We were not given a technical questionnaire workbook, only the ISRA template whose
sections 2.2 and 2.9-2.14 reproduce its questions. So:

* the **question list** is read from the template (single source of truth);
* **answers** can be read from an uploaded workbook by anchoring on the question text
  (layout independent, but *unverified against a real file*), or typed by the analyst;
* every answer remembers where it came from, and anything the reader could not match
  or is unsure about is reported, never guessed.
"""
from __future__ import annotations

import io
import re
import warnings
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

import docx
import openpyxl

from . import docx_ops as ops
from .docx_ops import q, norm

CONTROL_SECTIONS = (
    ("access_control", "Access Control"),
    ("cryptography", "Cryptography"),
    ("infrastructure", "Infrastructure Security"),
    ("source_code", "Source Code Review"),
    ("logging", "Logging and Monitoring"),
    ("people", "People Dimension"),
)

TRUTHY = {"yes", "y", "true", "checked", "x", "1", "☑", "☒", "✓", "✔", "selected", "on"}
FALSY = {"no", "n", "false", "unchecked", "0", "☐", "□", "off", ""}


class TechnicalSpecError(Exception):
    """The template does not contain the expected questionnaire tables."""


# ---------------------------------------------------------------------------
# Question list (from the template)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AppInfoQuestion:
    number: int
    label: str                 # as printed in the template
    options: tuple             # non-empty for "select all that apply" questions

    @property
    def key(self) -> str:
        return "app_info.%d" % self.number

    @property
    def match_label(self) -> str:
        """Label without instructional parentheses, used to find it in a workbook."""
        return norm(re.sub(r"\([^)]*\)", " ", self.label))


@dataclass(frozen=True)
class ControlQuestion:
    section_key: str
    section: str
    index: int                 # 1-based position in the template's table
    text: str

    @property
    def id(self) -> str:
        return "%s.%d" % (self.section_key, self.index)

    @property
    def short(self) -> str:
        t = re.sub(r"\s+", " ", self.text)
        m = re.search(r"\?", t)
        t = t[: m.end()] if m else t
        return t if len(t) <= 140 else t[:137] + "..."


@dataclass(frozen=True)
class TechnicalSpec:
    app_info: tuple
    controls: tuple            # ControlQuestion in template order

    def control(self, cid: str) -> ControlQuestion:
        return next(c for c in self.controls if c.id == cid)

    def app_question(self, number: int) -> AppInfoQuestion:
        return next(a for a in self.app_info if a.number == number)


def _clean_label(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def extract_spec(doc) -> TechnicalSpec:
    app_tbl = None
    for tbl in doc.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if len(rows) > 20 and ops.norm(ops.row_texts(rows[0])[0]) == "application information":
            app_tbl = tbl
            break
    if app_tbl is None:
        raise TechnicalSpecError("template has no 'Application Information' questionnaire table")
    questions: dict = {}
    order = []
    current = None
    for tr in ops.tbl_rows(app_tbl)[2:]:
        cells = ops.tr_cells(tr)
        number_text = ops.cell_text(cells[0]).strip()
        label_text = ops.cell_text(cells[1]).strip() if len(cells) > 1 else ""
        if number_text.isdigit():
            current = int(number_text)
            questions[current] = {"label": _clean_label(label_text), "options": []}
            order.append(current)
        if current is None:
            continue
        if len(cells) >= 4 and any(ops.sdt_kind(s) == "checkbox" for s in ops.cell_sdts(cells[3])):
            opt = _clean_label(ops.cell_text(cells[2]))
            if opt:
                questions[current]["options"].append(opt)
    if len(order) < 20:
        raise TechnicalSpecError("expected about 23 application questions, found %d" % len(order))
    app_info = tuple(AppInfoQuestion(n, questions[n]["label"], tuple(questions[n]["options"])) for n in order)

    controls = []
    for key, title in CONTROL_SECTIONS:
        tbl = None
        for t in doc.element.body.iter(ops.W_TBL):
            rows = ops.tbl_rows(t)
            if len(rows) > 2 and ops.norm(ops.row_texts(rows[0])[0]) == ops.norm(title) and \
                    "question" in ops.norm(" ".join(ops.row_texts(rows[1]))):
                tbl = t
                break
        if tbl is None:
            raise TechnicalSpecError("template has no %r questionnaire table" % title)
        for i, tr in enumerate(ops.tbl_rows(tbl)[2:], start=1):
            controls.append(ControlQuestion(key, title, i, _clean_label(ops.cell_text(ops.tr_cells(tr)[1]))))
    return TechnicalSpec(app_info=app_info, controls=tuple(controls))


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------
@dataclass
class TechnicalAnswers:
    app_info: dict = field(default_factory=dict)     # number -> str, or list[str] of selected options
    controls: dict = field(default_factory=dict)     # control id -> answer text
    source: dict = field(default_factory=dict)       # key -> where the answer came from

    def set(self, key: str, value, source: str) -> None:
        if key.startswith("app_info."):
            self.app_info[int(key.split(".")[1])] = value
        else:
            self.controls[key] = value
        self.source[key] = source

    def get_app(self, number: int):
        return self.app_info.get(number)

    def merge(self, other: "TechnicalAnswers") -> "TechnicalAnswers":
        """Overlay *other* (e.g. the analyst's edits) on top of these answers."""
        merged = TechnicalAnswers(dict(self.app_info), dict(self.controls), dict(self.source))
        for number, v in other.app_info.items():
            merged.set("app_info.%d" % number, v, other.source.get("app_info.%d" % number, "analyst"))
        for cid, v in other.controls.items():
            merged.set(cid, v, other.source.get(cid, "analyst"))
        return merged


# ---------------------------------------------------------------------------
# Best-effort workbook reader (layout independent, unverified on a real file)
# ---------------------------------------------------------------------------
@dataclass
class ReadReport:
    matched: dict = field(default_factory=dict)       # key -> source cell
    unmatched: list = field(default_factory=list)     # keys not found in the workbook
    uncertain: list = field(default_factory=list)     # human-readable notes


def _cells(wb):
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.strip():
                    out.append((ws.title, c.row, c.column, norm(c.value), c))
    return out


def _clean_answer(v) -> Optional[str]:
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()
    if not s or re.match(r"^(to be filled\b.*|select|choose an item\.?|choose one)$", s, re.I):
        return None
    return s


def _right_of(ws, row, col, span=4, skip_texts=()):
    for c in range(col + 1, col + 1 + span):
        v = _clean_answer(ws.cell(row=row, column=c).value)
        if v and norm(v) not in skip_texts:
            return v, ws.cell(row=row, column=c).coordinate
    return None, None


def read_technical_workbook(data, spec: TechnicalSpec):
    """Read answers from an uploaded workbook by finding each question's text.

    Returns ``(TechnicalAnswers, ReadReport)``. Nothing is assumed: a question that
    cannot be found, or an option whose tick-box cannot be located, is reported."""
    if isinstance(data, (bytes, bytearray)):
        data = io.BytesIO(data)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(data, data_only=True)
    cells = _cells(wb)
    answers, report = TechnicalAnswers(), ReadReport()

    # control questions: match on the question text (prefix or high similarity)
    for qn in spec.controls:
        target = norm(qn.text)
        prefix = target[:70]
        hit = None
        for sheet, row, col, text, cell in cells:
            if len(text) < 20:
                continue
            if text.startswith(prefix) or prefix.startswith(text[:70]) or \
                    SequenceMatcher(None, target[:200], text[:200]).ratio() >= 0.9:
                hit = (sheet, row, col, cell)
                break
        if hit is None:
            report.unmatched.append(qn.id)
            continue
        sheet, row, col, cell = hit
        value, coord = _right_of(wb[sheet], row, col, skip_texts=(norm(qn.text),))
        if value is None:
            report.uncertain.append("%s: question found at %s!%s but no answer next to it." % (qn.id, sheet, cell.coordinate))
            report.unmatched.append(qn.id)
            continue
        answers.set(qn.id, value, "%s!%s" % (sheet, coord))
        report.matched[qn.id] = "%s!%s" % (sheet, coord)

    # application information questions
    for aq in spec.app_info:
        label = aq.match_label
        hit = None
        for sheet, row, col, text, cell in cells:
            if re.sub(r"\([^)]*\)", " ", text).strip() == label or norm(re.sub(r"\([^)]*\)", " ", text)) == label:
                hit = (sheet, row, col, cell)
                break
        if hit is None:
            report.unmatched.append(aq.key)
            continue
        sheet, row, col, cell = hit
        ws = wb[sheet]
        if not aq.options:
            value, coord = _right_of(ws, row, col)
            if value is None:
                report.unmatched.append(aq.key)
                continue
            answers.set(aq.key, value, "%s!%s" % (sheet, coord))
            report.matched[aq.key] = "%s!%s" % (sheet, coord)
            continue
        selected, found_any = [], False
        for opt in aq.options:
            for r in range(row, row + 12):
                for c in range(col, col + 4):
                    v = ws.cell(row=r, column=c).value
                    if isinstance(v, str) and norm(v) == norm(opt):
                        marker = None
                        for cc in range(c + 1, c + 4):
                            raw = ws.cell(row=r, column=cc).value
                            if raw is not None and str(raw).strip() != "":
                                marker = norm(str(raw))
                                break
                        found_any = True
                        if marker in TRUTHY:
                            selected.append(opt)
                        elif marker is None:
                            report.uncertain.append("%s: option %r found at %s!%s but no tick-box value next to it; treated as not selected."
                                                    % (aq.key, opt, sheet, ws.cell(row=r, column=c).coordinate))
                        elif marker not in FALSY:
                            report.uncertain.append("%s: option %r has an unrecognised marker %r; treated as not selected."
                                                    % (aq.key, opt, marker))
                        break
                else:
                    continue
                break
        if found_any:
            answers.set(aq.key, selected, "%s!%s" % (sheet, cell.coordinate))
            report.matched[aq.key] = "%s!%s" % (sheet, cell.coordinate)
        else:
            report.unmatched.append(aq.key)
    return answers, report
