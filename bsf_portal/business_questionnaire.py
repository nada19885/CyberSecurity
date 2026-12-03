"""Deterministic parser for the business risk-assessment questionnaire workbook.

The workbook is dropdown based (no checkboxes), so no language model is needed to read
it. The parser keys every answer by its *label* (the numbering in the workbook has
duplicates and gaps) and treats the template's placeholder text ("To be filled",
"Select") as *unanswered*, never as an answer.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
import warnings
from dataclasses import dataclass, field
from typing import Optional

import openpyxl

from .docx_ops import norm


class QuestionnaireError(Exception):
    """The uploaded file is not a business questionnaire of the expected shape."""


REQUIRED_SHEETS = ("Introduction", "Application Information", "Data Elements")
_PLACEHOLDER = re.compile(r"^(to be filled\b.*|select|choose an item\.?|choose one)$", re.I)

# Application Information labels -> field keys (matched on the normalised label)
APP_INFO_KEYS = {
    "application name": "application_name",
    "introduction to the application": "introduction",
    "business objective of the application": "business_objective",
    "technical application information": "technical_information",
    "business owner": "business_owner",
    "business owner point of contact": "business_owner_contact",
    "technical owner": "technical_owner",
    "business owner group name": "business_group_name",
    "project manager name": "project_manager",
    "no. of users in the application (in number)": "users_count",
    "intended users of the application": "intended_users",
    "application access": "application_access",
    "nature of application": "nature",
    "application used by": "used_by",
}
INTEGRITY_PREFIX = "does this application handle information that requires a high level of integrity"
INTRO_KEYS = {
    "application name": "intro_application_name",
    "filled by": "filled_by",
    "role": "filled_by_role",
    "fill date": "fill_date",
    "e-mail": "filled_by_email",
    "phone": "filled_by_phone",
}
CLASSIFICATION_ORDER = ("Public", "Internal Use", "Confidential", "Strictly Confidential")


@dataclass
class Answer:
    value: Optional[str]
    cell: str

    @property
    def answered(self) -> bool:
        return self.value is not None


@dataclass
class DataElement:
    number: int
    name: str
    present: Optional[bool]        # Yes/No answer; None = unanswered
    level: Optional[str]           # classification level; None = unanswered
    cell: str


@dataclass
class BusinessQuestionnaire:
    fields: dict = field(default_factory=dict)       # key -> Answer
    nature: dict = field(default_factory=dict)       # option label -> Answer ("Yes"/"No"/None)
    data_elements: list = field(default_factory=list)
    custom_elements: list = field(default_factory=list)   # DataElement with number >= 1 (user supplied rows)
    interfaces: list = field(default_factory=list)   # (name, Answer) from the valuation sheet
    labels: dict = field(default_factory=dict)       # key -> question text as printed in the workbook
    issues: list = field(default_factory=list)

    def value(self, key: str) -> Optional[str]:
        a = self.fields.get(key)
        return a.value if a else None

    @property
    def application_name(self) -> Optional[str]:
        return self.value("application_name") or self.value("intro_application_name")

    def unanswered(self) -> list:
        return [k for k, a in self.fields.items() if not a.answered]


def _clean(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%Y-%m-%d")
    s = re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()
    if not s or _PLACEHOLDER.match(s):
        return None
    return s


def _load(data) -> openpyxl.Workbook:
    if isinstance(data, (bytes, bytearray)):
        data = io.BytesIO(data)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return openpyxl.load_workbook(data, data_only=True)
        except Exception as exc:
            raise QuestionnaireError("could not open the file as an .xlsx workbook: %s" % exc) from exc


def looks_like_business_questionnaire(data) -> bool:
    try:
        wb = _load(data)
    except QuestionnaireError:
        return False
    return all(s in wb.sheetnames for s in REQUIRED_SHEETS)


def parse_business_questionnaire(data) -> BusinessQuestionnaire:
    wb = _load(data)
    missing = [s for s in REQUIRED_SHEETS if s not in wb.sheetnames]
    if missing:
        raise QuestionnaireError(
            "this does not look like the business questionnaire: missing sheet(s) %s (found: %s)"
            % (", ".join(missing), ", ".join(wb.sheetnames)))
    bq = BusinessQuestionnaire()
    _parse_introduction(wb["Introduction"], bq)
    _parse_application_information(wb["Application Information"], bq)
    _parse_data_elements(wb["Data Elements"], bq)
    if "Application Security Valuation" in wb.sheetnames:
        _parse_interfaces(wb["Application Security Valuation"], bq)
    _cross_checks(bq)
    return bq


def _parse_introduction(ws, bq):
    for row in ws.iter_rows(min_row=1, max_col=2):
        label = norm(str(row[0].value or ""))
        key = INTRO_KEYS.get(label)
        if key and key not in bq.fields:
            bq.fields[key] = Answer(_clean(row[1].value), "%s!%s" % (ws.title, row[1].coordinate))
            bq.labels[key] = "%s (introduction)" % str(row[0].value).strip() if key == "intro_application_name" else str(row[0].value).strip()


def _parse_application_information(ws, bq):
    header = None
    for row in ws.iter_rows(min_row=1, max_row=12):
        if norm(str(row[1].value or "")) == "application information" and norm(str(row[2].value or "")) == "answer":
            header = row[0].row
            break
    if header is None:
        raise QuestionnaireError("sheet 'Application Information' has no '# | Application Information | Answer' header")
    last_label = None
    for row in ws.iter_rows(min_row=header + 1, max_col=4):
        label = norm(str(row[1].value or ""))
        answer, option = row[2], row[3]
        if label:
            last_label = label
        # Nature of Application: option text in C, Yes/No in D (label cell is merged over three rows)
        if last_label == "nature of application":
            opt = _clean(answer.value) if answer.value is not None else None
            if opt:
                bq.nature[opt] = Answer(_clean(option.value), "%s!%s" % (ws.title, option.coordinate))
            continue
        if not label:
            continue
        if label.startswith(INTEGRITY_PREFIX):
            bq.fields["high_integrity"] = Answer(_clean(answer.value), "%s!%s" % (ws.title, answer.coordinate))
            bq.labels["high_integrity"] = re.sub(r"\s+", " ", str(row[1].value)).strip()
            continue
        key = APP_INFO_KEYS.get(label)
        if key:
            bq.fields[key] = Answer(_clean(answer.value), "%s!%s" % (ws.title, answer.coordinate))
            bq.labels[key] = re.sub(r"\s+", " ", str(row[1].value)).strip()
        elif label not in ("application information",):
            bq.issues.append("Unrecognised question on 'Application Information': %r (ignored)" % str(row[1].value).strip())
    # The 'used by' follow-up (multiple business groups) sits on the row below its dropdown
    for row in ws.iter_rows(min_row=header + 1, max_col=4):
        if norm(str(row[1].value or "")) == "application used by":
            follow = ws.cell(row=row[0].row + 1, column=3)
            bq.fields["used_by_detail"] = Answer(_clean(follow.value), "%s!%s" % (ws.title, follow.coordinate))
        if norm(str(row[1].value or "")) == "intended users of the application":
            follow = ws.cell(row=row[0].row + 1, column=3)
            bq.fields["intended_users_other"] = Answer(_clean(follow.value), "%s!%s" % (ws.title, follow.coordinate))


def _level(v) -> Optional[str]:
    c = _clean(v)
    if c is None:
        return None
    for lvl in CLASSIFICATION_ORDER:
        if norm(lvl) == norm(c):
            return lvl
    return c  # unknown wording: kept as typed so the analyst can see and fix it


def _yes_no(v) -> Optional[bool]:
    c = _clean(v)
    if c is None:
        return None
    n = norm(c)
    if n in ("yes", "y", "true"):
        return True
    if n in ("no", "n", "false"):
        return False
    return None


def _parse_data_elements(ws, bq):
    section = "standard"
    for row in ws.iter_rows(min_row=1, max_col=4):
        a, b, c, d = (r.value for r in row)
        text_a = norm(str(a or ""))
        if text_a.startswith("other data elements"):
            section = "custom"
            continue
        if text_a in ("#",):
            continue
        try:
            number = int(str(a).strip())
        except (TypeError, ValueError):
            continue
        name = _clean(b)
        if section == "standard":
            if name is None:
                continue
            bq.data_elements.append(DataElement(number, name, _yes_no(c), _level(d), "%s!C%d:D%d" % (ws.title, row[0].row, row[0].row)))
        else:
            if name is None:
                continue  # empty free-form row
            bq.custom_elements.append(DataElement(number, name, True, _level(c), "%s!B%d:C%d" % (ws.title, row[0].row, row[0].row)))


def _parse_interfaces(ws, bq):
    for row in ws.iter_rows(min_row=1, max_col=3):
        try:
            int(str(row[0].value).strip())
        except (TypeError, ValueError):
            continue
        name = _clean(row[1].value)
        if name:
            bq.interfaces.append((name, Answer(_clean(row[2].value), "%s!%s" % (ws.title, row[2].coordinate))))


def _cross_checks(bq):
    intro = bq.value("intro_application_name")
    info = bq.value("application_name")
    if intro and info and norm(intro) != norm(info):
        bq.issues.append("Application name differs between 'Introduction' (%r) and 'Application Information' (%r)." % (intro, info))
    non_fin = next((a for k, a in bq.nature.items() if "non-financial" in norm(k)), None)
    others = [a for k, a in bq.nature.items() if "non-financial" not in norm(k)]
    if non_fin and non_fin.value and norm(non_fin.value) == "yes" and any(a.value and norm(a.value) == "yes" for a in others):
        bq.issues.append("'Non-Financial and Non-Transactional' is Yes while Financial or Transactional is also Yes.")
    for el in bq.data_elements:
        if el.present and el.level is None:
            bq.issues.append("Data element %r is marked Yes but has no classification level." % el.name)
        if el.present is False and el.level is not None:
            bq.issues.append("Data element %r is marked No but has a classification level." % el.name)
