"""Step 11: fill the ORIGINAL ISRA Word template with the assessment results.

The approved template file is opened and edited in place (word/ooxml.py), so
the result keeps the template's cover page, styles, colours, numbering,
headers / footers, dropdowns and checkboxes. Nothing is rebuilt from Markdown.

What is filled (only CONFIRMED values; anything unknown stays blank and is
listed in Open Items):
  cover date, document history, every <Application Name>
  2.1 Introduction       application description (verbatim from the questionnaire)
  2.2 Application info    answers, checkboxes for intended users / nature
  2.3 Stakeholders        names and areas
  2.5 Valuation           values, ratings, asset value, criticality
  2.7 Technical review    one sentence per confirmed fact (fixed wording)
  2.9-2.14 Controls       answer + CISD validation (Compliant / Non-Compliant / NA)
  3   Findings            counts, chart values, summary table, one detailed block per finding
  10  Sign-offs           owner names
  Appendix 1              names of the questionnaires used
What is cleared (template sample content about an SMS gateway):
  2.1 sample text, 2.6 sample processes, 2.7 sample bullets, sample stakeholder
  names, sample answers in 2.2 / 2.10, the five sample findings and the
  generic "....." finding block.
What is left for the analyst (listed in Open Items): 2.6 business processes,
  2.8 diagrams, servers table, 2.4 data classification table, 2.15 VA, 2.16 PT,
  residual risks, attachments.

Sections are found by their HEADING TEXT, not by position, so small edits to
the template do not break the filler.
"""

from __future__ import annotations

import copy
import datetime as _dt
import io
import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

from ..word import ooxml as X
from ..word.ooxml import w
from . import findings as F
from .controls import RULES
from .fields import ALL_FIELDS, FIELDS_BY_ID

SEVERITY_FILL = {"Very High": ("000000", "FFFFFF"), "High": ("FF0000", "FFFFFF"), "Medium": ("FFC000", "000000"),
                 "Low": ("FFFF00", "000000"), "Very Low": ("8DB3E2", "000000")}

# 2.2 table: row index -> field id (rows 0-1 are titles).
APP_INFO_ROWS = {2: "app_name", 3: "app_description", 4: "business_owner_group", 5: "prod_url", 6: "drc_url",
                 7: "uat_url", 8: "app_version", 9: "vendor_name", 10: "vendor_support", 11: "access_interfaces",
                 17: "card_data", 19: "building_approach", 20: "app_access", 21: "access_management",
                 25: "confidentiality", 26: "integrity", 27: "users_count", 28: "web_server",
                 29: "programming_language", 30: "middleware", 31: "bia_rating"}
APP_INFO_CLEAR = [12, 18]                       # continuation rows holding sample text
INTENDED_USER_ROWS = {13: "Public/Customer", 14: "Employee (Internal)", 15: "Employee (External)",
                      16: "Service Provider/Third Party"}
NATURE_ROWS = {22: "Financial", 23: "Transactional", 24: "Non-Financial and Non-Transactional"}

CONTROL_TABLES = {          # heading of the section -> field ids in row order (rows from index 2)
    "Access Control": ["ac_bsf_user_id", "ac_mfa", "ac_password_60d", "ac_new_user_14d", "ac_inactive_90d",
                       "ac_profiles_documented", "ac_rbac", "ac_role_count", "ac_maker_checker"],
    "Cryptography": ["cr_transit", "cr_rest", "cr_passwords", "cr_otp", "cr_card_data"],
    "Infrastructure Security": ["inf_3tier", "inf_insecure_protocols", "inf_waf", "inf_share_folder_sensitive",
                                "inf_pci_segment"],
    "Source Code Review": ["scr_certified"],
    "Logging and Monitoring": ["log_siem", "log_guardium"],
    "People Dimension": ["ppl_training", "ppl_tech_accounts", "ppl_backup_resource"],
}

LEFT_FOR_ANALYST = [
    "2.4 Data Classification table (Customer / Staff information by classification).",
    "2.6 Application Business Process Review: business processes and controls implemented, and the 2.6.6 table.",
    "2.8 Application and network architecture diagrams.",
    "2.2 Application servers table (IP, host, OS, database per environment).",
    "2.15 VA & Configuration Scan Summary (from the SOC team).",
    "2.16 Penetration Testing summary (from the Pentest report).",
    "3.2 / 3.4 Residual risks.",
    "1.1 Kick-off MoM reference and the Appendix 1 attachments.",
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _display(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


class _Doc:
    def __init__(self, pkg: X.Package):
        self.pkg = pkg
        self.body = pkg.document.root.find(w("body"))

    def children(self) -> List[ET.Element]:
        return list(self.body)

    def index(self, el: ET.Element) -> int:
        return list(self.body).index(el)

    def heading(self, title: str, level: Optional[int] = None) -> ET.Element:
        for el in self.body:
            if el.tag == w("p") and X.style(el).startswith("Heading"):
                if level and X.style(el) != f"Heading{level}":
                    continue
                if _norm(X.text(el)) == _norm(title):
                    return el
        raise KeyError(f"Heading '{title}' not found in the template")

    def next_table(self, el: ET.Element) -> ET.Element:
        kids = self.children()
        for nxt in kids[kids.index(el) + 1:]:
            if nxt.tag == w("tbl"):
                return nxt
        raise KeyError("No table after element")

    def between(self, start: ET.Element, end: ET.Element) -> List[ET.Element]:
        kids = self.children()
        return kids[kids.index(start) + 1: kids.index(end)]

    def next_heading(self, el: ET.Element) -> ET.Element:
        kids = self.children()
        for nxt in kids[kids.index(el) + 1:]:
            if nxt.tag == w("p") and X.style(nxt).startswith("Heading"):
                return nxt
        raise KeyError("No heading after element")

    def remove(self, els: List[ET.Element]) -> None:
        for el in els:
            self.body.remove(el)

    def insert_before(self, anchor: ET.Element, el: ET.Element) -> ET.Element:
        self.body.insert(self.index(anchor), el)
        return el

    def insert_after(self, anchor: ET.Element, el: ET.Element) -> ET.Element:
        self.body.insert(self.index(anchor) + 1, el)
        return el


def _cell_set(tr: ET.Element, col: int, value, rpr: Optional[ET.Element] = None) -> None:
    """Write into column `col` of a row, whether the cell is plain or a dropdown.
    rpr: run formatting to use (default: the cell's own first run)."""
    k = -1
    for child in tr:
        if child.tag == w("tc"):
            k += 1
            if k == col:
                X.set_cell_text(child, _display(value), keep_rpr=rpr if rpr is not None else X.rpr_of(child))
                return
        elif child.tag == w("sdt"):
            for _tc in child.iter(w("tc")):
                k += 1
                if k == col:
                    X.set_dropdown_cell(child, _display(value))
                    return
    raise IndexError(f"Row has no column {col}")


def _fill(tc: ET.Element, fill: str, color: Optional[str]) -> None:
    pr = tc.find(w("tcPr"))
    shd = pr.find(w("shd")) if pr is not None else None
    if shd is not None:
        shd.set(w("fill"), fill)
        for a in (w("themeFill"), w("themeFillShade"), w("themeFillTint")):
            shd.attrib.pop(a, None)
    if color:
        for c in tc.iter(w("color")):
            c.set(w("val"), color)
            c.attrib.pop(w("themeColor"), None)


def _paragraph_like(template: ET.Element, value: str) -> ET.Element:
    p = copy.deepcopy(template)
    for br in list(p.iter(w("br"))):
        pass
    X.set_paragraph_text(p, value)
    # drop a page break copied from the template paragraph
    for r in list(p):
        if r.tag == w("r") and r.find(w("br")) is not None and not X.text(r):
            p.remove(r)
    ppr = p.find(w("pPr"))
    if ppr is not None and ppr.find(w("pageBreakBefore")) is not None:
        ppr.remove(ppr.find(w("pageBreakBefore")))
    return p


# ---------------------------------------------------------------------------
# Open items
# ---------------------------------------------------------------------------
def open_items(checked: Dict[str, dict], valuation: dict, control_results: List[dict],
               findings: List[dict]) -> Dict[str, List[str]]:
    """What still has to be done before the report can be approved.
    'blocking' items make the report a DRAFT. Each question appears once.
    An unconfirmed answer to a control that is NA for this application does
    not block (it cannot change the report); it is listed under 'review'."""
    blocking, review, assumptions = [], [], []
    na = {r["field_id"] for r in control_results if r["status"] == "NA"}
    listed = set()
    for field in ALL_FIELDS:
        r = checked.get(field.id) or {}
        status = r.get("status", "missing")
        if status == "available" or field.id in listed:
            continue
        label = f"{field.section} {field.label}"
        if status == "missing":
            if field.required and field.group != "control":
                blocking.append(f"{label}: not provided.")
                listed.add(field.id)
            continue
        proposed = r.get("value")
        pair = next((c for c in r.get("checks") or [] if c.startswith("differs from ")), None)
        if pair:                                      # two fields that must agree: one item for both
            other_id = pair.split()[2]
            other = checked.get(other_id) or {}
            text = (f"{label}: the documents give two values ('{_display(proposed)}' / "
                    f"'{_display(other.get('value'))}'). Choose the correct one.")
            listed.update({field.id, other_id})
        elif status == "conflicting":
            vals = " / ".join(_display(c.get("value")) for c in r.get("candidates") or [])
            text = f"{label}: the documents disagree ({vals}). Choose the correct value."
        elif status == "invalid_value":
            text = f"{label}: '{_display(proposed)}' is not an allowed value."
        else:
            why = "; ".join(r.get("checks") or []) or r.get("note") or ""
            text = f"{label}: proposed '{_display(proposed)}' needs confirmation" + (f" ({why})." if why else ".")
        if field.id in na:
            text += " (Control is NA for this application, so this does not change the report.)"
            review.append(text)
        else:
            (blocking if field.required or field.group == "control" else review).append(text)
        listed.add(field.id)
    if valuation.get("level") == "Pending":
        blocking.append("2.5 Valuation is pending: " + "; ".join(valuation.get("level_basis") or []))
    for r in control_results:
        if r["status"] == "Missing" and r["field_id"] not in listed:
            field = FIELDS_BY_ID.get(r["field_id"])
            blocking.append(f"{r['section']} {field.label if field else r['field_id']}: answer needed to assess the control.")
            listed.add(r["field_id"])
    for f in findings:
        if not f["standard_wording"]:
            review.append(f"Finding '{f['title']}': no CISD standard wording; complete the impact statement and recommendation.")
        if f["severity"] is None:
            blocking.append(f"Finding '{f['title']}': impact / likelihood not set, so severity cannot be calculated.")
        elif f["ratings_assumed"]:
            review.append(f"Finding '{f['title']}': impact {f['impact']} and likelihood {f['likelihood']} are proposed; confirm them.")
    if any(f["ratings_assumed"] for f in findings):
        assumptions += F.RATING_ASSUMPTIONS
    if any(f.get("timeline_assumed") for f in findings):
        assumptions.append("Very High findings use the Critical timeline (Immediate); Very Low use the Low timeline (6 months).")
    if any(f.get("severity") == "Very Low" for f in findings):
        assumptions.append("Very Low findings are counted under Low in the findings table and chart.")
    if valuation.get("level") not in (None, "Pending"):
        assumptions += valuation.get("assumptions") or []
    used = {r["field_id"] for r in control_results if r["status"] in ("Compliant", "Non-Compliant", "NA")}
    for rule in RULES:
        if rule.assumed and rule.field_id in used:
            assumptions.append(f"{rule.section}: {rule.assumption}")
    return {"blocking": blocking, "review": review, "left_for_analyst": list(LEFT_FOR_ANALYST),
            "assumptions": list(dict.fromkeys(assumptions))}


# ---------------------------------------------------------------------------
# The filler
# ---------------------------------------------------------------------------
def build(template: bytes, answers: Dict[str, object], checked: Dict[str, dict], valuation: dict,
          control_results: List[dict], findings: List[dict], meta: Optional[dict] = None) -> dict:
    """Fill the template. Returns {"docx": bytes, "draft": bool, "open_items": {...}}.

    answers   confirmed values only (validation.confirmed_values + analyst input)
    checked   full checked answers (for Open Items)
    meta      report_date (date), version, author, cisd_member, reference, source_files (list of names)
    """
    meta = dict(meta or {})
    date = meta.get("report_date") or _dt.date.today()
    items = open_items(checked, valuation, control_results, findings)
    draft = bool(items["blocking"])
    version = meta.get("version") or ("0.1 (DRAFT)" if draft else "1.0")

    pkg = X.Package(template)
    pkg.document.dirty = True
    doc = _Doc(pkg)
    app = _display(answers.get("app_name")) or "<Application Name>"

    # 1. Text that appears in several places.
    X.replace_everywhere(pkg, "<Application Name>", app)
    for old in ("01 Aug, 2025",):
        X.replace_everywhere(pkg, old, date.strftime("%d %b, %Y"))
    if meta.get("reference"):
        X.replace_everywhere(pkg, "BSF/ISMS/IRA/2025/00I", meta["reference"])

    _document_control(doc, date, version, meta, draft)
    _introduction(doc, answers)
    _application_information(doc, answers)
    _stakeholders(doc, answers, meta)
    _valuation(doc, valuation)
    _business_process(doc)
    _technical_review(doc, answers, app)
    _controls(doc, control_results)
    _findings(doc, pkg, findings, control_results, draft)
    _signoffs(doc, answers, meta)
    _appendix1(doc, meta)
    _open_items_section(doc, items, draft)
    _table_of_contents(doc, findings)
    X.set_update_fields_on_open(pkg)
    return {"docx": pkg.save(), "draft": draft, "open_items": items}


def _document_control(doc: _Doc, date, version, meta, draft):
    history = doc.next_table(_find_label(doc, "Document History"))
    row = X.rows(history)[1]
    for col, value in enumerate(["1", date.strftime("%d/%m/%Y"), version,
                                 "Draft generated for analyst review" if draft else "Initial Version",
                                 meta.get("author", ""), meta.get("reviewer", "")]):
        _cell_set(row, col, value)
    review = doc.next_table(_find_label(doc, "Review History"))
    row = X.rows(review)[1]
    for col, value in enumerate(["1", date.strftime("%d/%m/%Y"), version, meta.get("reviewer", ""), ""]):
        _cell_set(row, col, value)


def _find_label(doc: _Doc, label: str) -> ET.Element:
    for el in doc.body:
        if el.tag == w("p") and _norm(X.text(el)) == _norm(label):
            return el
    raise KeyError(label)


def _introduction(doc: _Doc, answers):
    h = doc.heading("Introduction to Application", 2)
    content = [el for el in doc.between(h, doc.next_heading(h))]
    first = next(el for el in content if el.tag == w("p") and X.text(el).strip())
    desc = _display(answers.get("app_description")) or "<Application Description: to be completed by the analyst>"
    X.set_paragraph_text(first, desc)
    doc.remove([el for el in content if el is not first and el.tag == w("p") and X.text(el).strip()])


def _application_information(doc: _Doc, answers):
    tbl = doc.next_table(doc.heading("Application Information", 2))
    rows = X.rows(tbl)
    ref_cell = X.cells(rows[4])[2]                 # sample answer "Retail Banking Group"
    ref = X.rpr_of(ref_cell)
    ref_ppr = ref_cell.find(f"{w('p')}/{w('pPr')}")
    for index, fid in APP_INFO_ROWS.items():
        cell = X.cells(rows[index])[2]
        p = cell.find(w("p"))
        if index != 3 and p is not None and ref_ppr is not None:   # same paragraph look for every answer
            old_ppr = p.find(w("pPr"))
            if old_ppr is not None:
                p.remove(old_ppr)
            p.insert(0, copy.deepcopy(ref_ppr))
        X.set_cell_text(cell, _display(answers.get(fid)), keep_rpr=X.rpr_of(cell) if index == 3 else ref)
    for index in APP_INFO_CLEAR:
        X.set_cell_text(X.cells(rows[index])[2], "")
    users = answers.get("intended_users") or []
    for index, value in INTENDED_USER_ROWS.items():
        for box in X.checkboxes(rows[index]):
            X.set_checkbox(box, value in users)
    nature = answers.get("app_nature") or []
    for index, value in NATURE_ROWS.items():
        for box in X.checkboxes(rows[index]):
            X.set_checkbox(box, value in nature)


def _stakeholders(doc: _Doc, answers, meta):
    tbl = doc.next_table(doc.heading("Stakeholders Information", 2))
    rows = X.rows(tbl)
    plan = {1: ("business_owner", "business_owner_area"), 2: ("technical_owner", "technical_owner_area"),
            3: ("server_admin", None), 4: ("db_admin", None)}
    name_ref, area_ref = X.rpr_of(X.cells(rows[3])[2]), X.rpr_of(X.cells(rows[3])[3])   # sample names
    for index, (name, area) in plan.items():
        _cell_set(rows[index], 2, answers.get(name), name_ref)
        _cell_set(rows[index], 3, answers.get(area) if area else "", area_ref)
    _cell_set(rows[5], 2, meta.get("cisd_member", ""), name_ref)
    _cell_set(rows[5], 3, "CISD" if meta.get("cisd_member") else "", area_ref)


def _valuation(doc: _Doc, valuation):
    tbl = doc.next_table(doc.heading("Application Security Valuation", 2))
    rows = X.rows(tbl)
    ref = X.rpr_of(X.cells(rows[1])[1])            # sample value "Internal"
    for k, param in enumerate(valuation["parameters"], start=1):
        _cell_set(rows[k], 1, param.get("value"), ref)
        rating = param.get("rating")
        _cell_set(rows[k], 2, "" if rating is None else int(rating), ref)
    asset = valuation.get("asset_value")
    bold = copy.deepcopy(ref) if ref is not None else ET.Element(w("rPr"))
    if bold.find(w("b")) is None:
        bold.insert(0, ET.Element(w("b")))
    _cell_set(rows[1], 3, "Pending" if asset is None else asset, bold)
    _cell_set(rows[1], 4, valuation.get("level") or "Pending", bold)


def _business_process(doc: _Doc):
    """Remove the SMS-gateway sample; leave a placeholder and an empty 2.6.6 table."""
    h = doc.heading("Application Business Process Review", 2)
    end = doc.next_heading(h)
    while X.style(end) != "Heading2":
        end = doc.next_heading(end)
    controls_heading = doc.heading("Security Controls for Critical Business Processes", 3)
    table = doc.next_table(controls_heading)
    content = doc.between(h, end)
    template_p = next(el for el in content if el.tag == w("p") and X.style(el) == "" and X.text(el).strip())
    keep = {controls_heading, table}
    doc.remove([el for el in content if el not in keep and not _is_page_break(el)])
    doc.insert_after(h, _paragraph_like(template_p, "<To be completed by the analyst: business processes of the "
                                                   "application and the controls implemented for each.>"))
    rows = X.rows(table)
    for tr in rows[2:]:
        table.remove(tr) if tr in list(table) else None
    if len(rows) > 1:
        for col in range(len(X.cells(rows[1]))):
            _cell_set(rows[1], col, "")


def _is_page_break(el: ET.Element) -> bool:
    return el.tag == w("p") and not X.text(el).strip() and any(
        b.get(w("type")) == "page" for b in el.iter(w("br")))


TECH_FACTS = [
    # (field id, value, sentence) - fixed wording, used only for CONFIRMED values
    ("vendor_name", None, "{app} is a vendor product provided by {value}."),
    ("web_server", None, "{app} is hosted on {value}."),
    ("programming_language", None, "{app} is developed using {value}."),
    ("ad_integrated", "Yes", "{app} is integrated with Active Directory for authentication."),
    ("ad_integrated", "No", "{app} is not integrated with Active Directory for authentication."),
    ("log_siem", "Yes", "{app} is integrated with ArcSight (SIEM) for logging and monitoring."),
    ("log_siem", "No", "{app} is not integrated with ArcSight (SIEM) for logging and monitoring."),
    ("log_guardium", "Yes", "The {app} database is integrated with Guardium for database monitoring."),
    ("log_guardium", "No", "The {app} database is not integrated with Guardium for database monitoring."),
    ("cr_transit", "Yes", "Strictly Confidential / Confidential data of {app} is encrypted in transit."),
    ("cr_transit", "No", "Strictly Confidential / Confidential data of {app} is not encrypted in transit."),
    ("cr_rest", "Yes", "Strictly Confidential / Confidential data of {app} is encrypted at rest."),
    ("cr_rest", "No", "Strictly Confidential / Confidential data of {app} is stored in cleartext."),
    ("inf_insecure_protocols", "Yes", "{app} uses insecure protocols between application components."),
    ("ac_maker_checker", "Yes", "Maker-Checker functionality is implemented in {app}."),
    ("ac_maker_checker", "No", "Maker-Checker functionality is not implemented in {app}."),
    ("middleware", None, "{app} is integrated with {value} middleware."),
]


def technical_points(answers, app) -> List[str]:
    out = []
    for fid, when, sentence in TECH_FACTS:
        value = answers.get(fid)
        if value in (None, ""):
            continue
        if when is None or str(value) == when:
            out.append(sentence.format(app=app, value=_display(value)))
    return out


def _technical_review(doc: _Doc, answers, app):
    h = doc.heading("Application Technical Review", 2)
    content = doc.between(h, doc.next_heading(h))
    bullets = [el for el in content if el.tag == w("p") and X.style(el) == "ListParagraph"]
    if not bullets:
        return
    template_p = bullets[0]
    anchor = doc.children()[doc.index(template_p) - 1]
    points = technical_points(answers, app) or ["<To be completed by the analyst: technical observations.>"]
    new = [_paragraph_like(template_p, s) for s in points]
    doc.remove(bullets)
    for p in reversed(new):
        doc.insert_after(anchor, p)


def _controls(doc: _Doc, control_results):
    by_id = {r["field_id"]: r for r in control_results}
    crypto = X.rows(doc.next_table(doc.heading("Cryptography", 2)))
    answer_ref = X.rpr_of(X.cells(crypto[5])[2])       # sample answer "Yes"
    verdict_ref = X.rpr_of(X.cells(crypto[4])[3])      # sample verdict "NA"
    for title, fids in CONTROL_TABLES.items():
        tbl = doc.next_table(doc.heading(title, 2))
        rows = X.rows(tbl)
        for k, fid in enumerate(fids):
            r = by_id.get(fid)
            tr = rows[2 + k]
            answer, verdict = "", ""
            if r:
                answer = _display(r["answer"])
                verdict = {"Compliant": "Compliant", "Non-Compliant": "Non-Compliant", "NA": "NA"}.get(r["status"], "")
            _cell_set(tr, 2, answer, answer_ref)
            _cell_set(tr, 3, verdict, verdict_ref)


def _findings(doc: _Doc, pkg: X.Package, findings: List[dict], control_results, draft):
    c = F.counts(findings)
    h1 = doc.heading("Application Risk Assessment Findings", 1)
    intro = doc.next_heading(h1)
    region = doc.between(h1, intro)
    # 3. sentence with the counts
    sentence = next(el for el in region if el.tag == w("p") and "identified" in X.text(el))
    if c["total"]:
        parts = [f"{c[s]} {s}" for s in ("Very High", "High", "Medium", "Low") if c[s]]
        text = "We have identified " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) \
               + " risk" + ("s" if c["total"] > 1 else "") + " during the risk assessment activity."
    else:
        text = "We have identified no risks during the risk assessment activity."
    pending = sum(1 for r in control_results if r["status"] == "Missing")
    if pending:
        text += f" {pending} control(s) could not be assessed yet; see Open Items."
    X.set_paragraph_text(sentence, text)
    # counts table
    counts_tbl = next(el for el in region if el.tag == w("tbl"))
    row = X.rows(counts_tbl)[1]
    for col, value in enumerate([c["total"], c["Very High"], c["High"], c["Medium"], c["Low"]]):
        _cell_set(row, col, value)
    _update_chart(pkg, [c["Very High"], c["High"], c["Medium"], c["Low"]])

    # 3.1 summary table
    summary = doc.next_table(doc.heading("Summary of Risk Assessment Findings", 2))
    rows = X.rows(summary)
    template_row = rows[1]
    for tr in rows[2:]:
        summary.remove(tr)
    if findings:
        for f in findings:
            tr = copy.deepcopy(template_row)
            values = ["", f["title"], f["severity"] or "", f["risk_area"], f["impact"] or "",
                      f["likelihood"] or "", f["new_existing"], "Open"]
            for col, value in enumerate(values):
                _cell_set(tr, col, value)
            if f["severity"] in SEVERITY_FILL:
                fill, color = SEVERITY_FILL[f["severity"]]
                _fill(X.cells(tr)[2], fill, color)
            summary.insert(list(summary).index(template_row), tr)
        summary.remove(template_row)
    else:
        for col, value in enumerate(["", "No risk findings identified.", "", "", "", "", "", ""]):
            _cell_set(template_row, col, value)

    # 3.3 detailed blocks
    h = doc.heading("Detailed Description of Risk Assessment Findings", 2)
    end = doc.heading("Detailed Description Residual Risks", 2)
    content = doc.between(h, end)
    sample_heading = next(el for el in content if el.tag == w("p") and X.style(el) == "Heading3")
    start = content.index(sample_heading)
    block = []
    for el in content[start + 1:]:
        if el.tag == w("p") and X.style(el) == "Heading3":
            break
        block.append(el)
    template = [copy.deepcopy(sample_heading)] + [copy.deepcopy(el) for el in block]
    doc.remove(content)
    anchor = h
    if not findings:
        note = _paragraph_like(_body_paragraph(doc), "No risk findings were identified." +
                               (" Some controls could not be assessed yet; see Open Items." if draft else ""))
        doc.insert_after(h, note)
        return
    for f in findings:
        new = [copy.deepcopy(el) for el in template]
        X.set_paragraph_text(new[0], f["title"])
        tbl = next(el for el in new if el.tag == w("tbl"))
        _finding_table(tbl, f)
        for el in new:
            anchor = doc.insert_after(anchor, el)


def _body_paragraph(doc: _Doc) -> ET.Element:
    for el in doc.body:
        if el.tag == w("p") and X.style(el) == "" and len(X.text(el)) > 40:
            return el
    raise KeyError("no body paragraph")


def _finding_table(tbl: ET.Element, f: dict):
    rows = X.rows(tbl)
    by_label = {_norm(X.text(X.cells(tr)[0])): tr for tr in rows}
    plan = {"riskdescription": f["risk_description"], "severity": f["severity"] or "",
            "riskarea": f["risk_area"], "impact": f["impact"] or "", "impactstatement": f["impact_statement"],
            "likelihood": f["likelihood"] or "", "recommendation": f["recommendation"]}
    for label, value in plan.items():
        tr = by_label.get(label)
        if tr is not None:
            _cell_set(tr, 1, value)
    tr = by_label.get("newexisting")
    if tr is not None:
        boxes = X.checkboxes(tr)
        if len(boxes) >= 2:
            existing = str(f["new_existing"]).lower().startswith("existing")
            X.set_checkbox(boxes[0], not existing)
            X.set_checkbox(boxes[1], existing)


def _update_chart(pkg: X.Package, values: List[int]) -> None:
    """Put the counts into the cached values of the findings chart, so Word and
    PDF show the right bars. (The chart's embedded workbook is updated too when
    openpyxl is available.)"""
    names = [n for n in pkg.names() if re.match(r"word/charts/chart\d+\.xml$", n)]
    if not names:
        return
    C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    part = pkg.part(names[0])
    part.dirty = True
    for ser in part.root.iter(f"{{{C}}}ser"):
        cache = ser.find(f"{{{C}}}val//{{{C}}}numCache")
        if cache is None:
            continue
        for pt in cache.findall(f"{{{C}}}pt"):
            idx = int(pt.get("idx"))
            if idx < len(values):
                pt.find(f"{{{C}}}v").text = str(values[idx])
    _update_chart_workbook(pkg, names[0], values)


def _update_chart_workbook(pkg: X.Package, chart_name: str, values: List[int]) -> None:
    try:
        import openpyxl
    except ImportError:
        return
    rels_name = chart_name.replace("charts/", "charts/_rels/") + ".rels"
    if rels_name not in pkg.names():
        return
    rels = pkg._raw[rels_name].decode("utf-8-sig")       # read only; never re-serialised
    found = re.findall(r'Target="([^"]+\.xlsx)"', rels)
    target = found[0] if found else None
    if not target:
        return
    name = "word/" + target.replace("../", "")
    if name not in pkg.names():
        return
    wb = openpyxl.load_workbook(io.BytesIO(pkg._raw[name]))
    ws = wb.worksheets[0]
    for k, v in enumerate(values):
        ws.cell(row=2 + k, column=2).value = v
    buf = io.BytesIO()
    wb.save(buf)
    pkg._raw[name] = buf.getvalue()


def _signoffs(doc: _Doc, answers, meta):
    tbl = doc.next_table(doc.heading("Stakeholders Signoffs", 1))
    rows = X.rows(tbl)
    if answers.get("business_owner"):
        _cell_set(rows[1], 1, answers["business_owner"])
    if answers.get("technical_owner"):
        _cell_set(rows[2], 1, answers["technical_owner"])
    if meta.get("cisd_approver"):
        _cell_set(rows[3], 1, meta["cisd_approver"])


def _appendix1(doc: _Doc, meta):
    files = meta.get("source_files") or []
    if not files:
        return
    h = doc.heading("Information Security Risk Assessment Business Questionnaire", 2)
    p = next(el for el in doc.between(h, doc.next_heading(h)) if el.tag == w("p") and X.text(el).strip())
    X.set_paragraph_text(p, "Documents used for this assessment: " + "; ".join(files))


def _open_items_section(doc: _Doc, items: Dict[str, List[str]], draft: bool):
    """A 'DRAFT - Open Items' page right after the table of contents."""
    exec_summary = doc.heading("Executive Summary", 1)
    kids = doc.children()
    anchor = kids[kids.index(exec_summary) - 1]          # the page-break paragraph before section 1
    if not _is_page_break(anchor):
        anchor = exec_summary
    label = _find_label(doc, "Document History")
    bullet = _bullet_paragraph(doc)
    title = "DRAFT – Open Items (remove this page before approval)" if draft else \
        "Open Items (remove this page before approval)"
    new: List[ET.Element] = []
    br = copy.deepcopy(anchor) if _is_page_break(anchor) else None
    if br is not None:
        new.append(br)
    new.append(_paragraph_like(label, title))
    groups = [("Must be completed before approval", items["blocking"]),
              ("To review", items["review"]),
              ("Sections the analyst completes", items["left_for_analyst"]),
              ("Assumptions used (pending CISD confirmation)", items["assumptions"])]
    for heading, lines in groups:
        if not lines:
            continue
        new.append(_paragraph_like(label, heading))
        new.extend(_paragraph_like(bullet, line) for line in lines)
    for el in new:
        doc.insert_before(anchor, el)


def _bullet_paragraph(doc: _Doc) -> ET.Element:
    """A list paragraph whose numbering is a bullet (not 1., 2., ...), so the
    Open Items do not continue the numbering of the template's lists."""
    numbering = doc.pkg.part("word/numbering.xml").root
    abstract_of = {n.get(w("numId")): n.find(w("abstractNumId")).get(w("val"))
                   for n in numbering.findall(w("num"))}
    bullet_abstract = set()
    for a in numbering.findall(w("abstractNum")):
        lvl = a.find(w("lvl"))
        fmt = lvl.find(w("numFmt")) if lvl is not None else None
        if fmt is not None and fmt.get(w("val")) == "bullet":
            bullet_abstract.add(a.get(w("abstractNumId")))
    for el in doc.body:
        if el.tag != w("p"):
            continue
        num = el.find(f"{w('pPr')}/{w('numPr')}/{w('numId')}")
        ilvl = el.find(f"{w('pPr')}/{w('numPr')}/{w('ilvl')}")
        if num is not None and abstract_of.get(num.get(w("val"))) in bullet_abstract \
                and (ilvl is None or ilvl.get(w("val")) == "0") and X.text(el).strip():
            return el
    raise KeyError("no bulleted paragraph in the template")


def _toc_title(p: ET.Element) -> str:
    """'3.3.1<tab>Source code is not certified.<tab>25' -> 'Source code is not certified.'"""
    parts = [x for x in re.split(r"\t", "".join(
        ("\t" if el.tag == w("tab") else (el.text or "")) for el in p.iter() if el.tag in (w("t"), w("tab"))))]
    parts = [x for x in parts if x.strip()]
    if len(parts) >= 3:
        return parts[1].strip()
    return re.sub(r"^[\d.]+\s*|\s*\d+$", "", X.text(p)).strip()


def _table_of_contents(doc: _Doc, findings: List[dict]):
    """Keep the table of contents in step with the headings: drop entries of
    removed sample headings and list the findings under 3.3. Page numbers are
    refreshed by Word when the report is opened (updateFields)."""
    headings = {_norm(X.text(el)) for el in doc.body if el.tag == w("p") and X.style(el).startswith("Heading")}
    toc = [el for el in doc.body if el.tag == w("p") and X.style(el).startswith("TOC")]
    if len(toc) < 3:
        return
    anchor = next((el for el in toc if _norm(_toc_title(el)) ==
                   _norm("Detailed Description of Risk Assessment Findings")), None)
    region, model = [], None
    if anchor is not None:
        for el in toc[toc.index(anchor) + 1:]:
            if X.style(el) in ("TOC1", "TOC2"):
                break
            region.append(el)
        model = copy.deepcopy(region[0]) if region else None
    # The first and last entries carry the begin / end of the TOC field: never remove them.
    for el in toc[1:-1]:
        if el in region or _norm(_toc_title(el)) not in headings:
            doc.body.remove(el)
    if model is None:
        return
    after = anchor
    for f in findings:
        e = copy.deepcopy(model)
        ts = X._own_texts(e)
        num = next((t for t in ts if re.fullmatch(r"\d+(\.\d+)+", (t.text or "").strip())), None)
        page = next((t for t in reversed(ts) if re.fullmatch(r"\d+", (t.text or "").strip())), None)
        title_set = False
        for t in ts:
            if t is num or t is page or not (t.text or "").strip():
                continue
            t.text = "" if title_set else f["title"]
            title_set = True
        if num is not None:
            num.text = f"3.3.{f['number']}"
        if page is not None:
            page.text = ""
        doc.body.insert(doc.index(after) + 1, e)
        after = e
