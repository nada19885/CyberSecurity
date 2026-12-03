"""Information Security Risk Assessment report, filled into the official template in place.

What goes where
---------------
* **Static chapters** (references, standards, methodology, risk treatment, escalation,
  QA checklist, appendices 2-4) stay exactly as the approved template has them.
* **Facts** (application information, stakeholders, data classification, valuation,
  control answers and validations) are written from the questionnaires and the rules.
* **Findings** are the rule-derived findings (see ``controls``), reviewed by the analyst.
* **Narrative that no document provides** (business process review, technical review,
  architecture diagrams, VA / pentest summaries) comes from the analyst; when absent,
  the template's example text is removed and a highlighted marker is left. Nothing is
  invented and no example text from the template survives.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
from dataclasses import dataclass, field
from typing import Optional

import docx
from lxml import etree

from . import controls as C
from . import docx_ops as ops
from . import rules as R
from . import toc
from .business_questionnaire import BusinessQuestionnaire
from .docx_ops import norm, q
from .pentest import InvalidReportInput, TemplateLeakError, TemplateStructureError
from .profile import ProfileResult
from .technical import TechnicalAnswers, TechnicalSpec

NOT_PROVIDED = "Not provided"
CUSTOMER_ELEMENTS_UP_TO = 22   # Data Elements 1-22 are customer data, 23 onwards staff data (assumption, see build report)


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------
@dataclass
class HistoryRow:
    date: _dt.date
    version: str
    description: str
    author: str = ""
    reviewer: str = ""


@dataclass
class ReviewRow:
    date: _dt.date
    version: str
    reviewer: str = ""
    remarks: str = ""


@dataclass
class ServerRow:
    ip: str = ""
    host: str = ""
    os: str = ""
    schema: str = ""
    db_build: str = ""
    environment: str = ""


@dataclass
class ProcessSection:
    title: str
    description: list = field(default_factory=list)
    controls_implemented: list = field(default_factory=list)


@dataclass
class PTSummaryRow:
    name: str
    severity: str
    impact: str
    likelihood: str
    new_existing: str = ""


@dataclass
class IsraInput:
    app_name: str
    report_date: _dt.date
    profile: ProfileResult
    spec: TechnicalSpec
    answers: TechnicalAnswers
    results: list
    findings: list
    bq: Optional[BusinessQuestionnaire] = None
    document_id: str = ""
    history: list = field(default_factory=list)
    review_history: list = field(default_factory=list)
    servers: list = field(default_factory=list)
    business_owner_area: str = ""
    technical_owner_area: str = ""
    server_admin: str = ""
    database_admin: str = ""
    cisd_team_member: str = ""
    introduction: list = field(default_factory=list)       # overrides the business questionnaire text
    process_sections: list = field(default_factory=list)   # [ProcessSection]
    process_controls: list = field(default_factory=list)   # [(process, [bool] * 7)]
    technical_review: list = field(default_factory=list)
    architecture_diagram: Optional[bytes] = None
    network_diagram: Optional[bytes] = None
    va_counts: Optional[dict] = None                        # {"Critical": n, "High": n, "Medium": n}
    pentest_summary: list = field(default_factory=list)     # [PTSummaryRow]
    include_questionnaires_in_appendix: bool = True


@dataclass
class BuildReport:
    notes: list = field(default_factory=list)
    placeholders_left: list = field(default_factory=list)
    example_fragments: list = field(default_factory=list)   # example text removed from replaced regions (internal)


def _remember_example(report: "BuildReport", removed) -> None:
    """Record the example *narrative* of regions the builder replaces; none of it may survive.

    Only long sentences are recorded (>= 40 characters): headings, table headers and short
    labels such as process names are structure the builder reuses, and a short phrase could
    legitimately recur in an analyst's own text."""
    for el in removed:
        if el.tag == ops.W_P and ops.heading_level(el) is None:
            texts = [ops.para_text(el).strip()]
        elif el.tag == ops.W_TBL:
            texts = [t.strip() for tr in ops.tbl_rows(el)[1:] for t in ops.row_texts(tr)]
        else:
            continue
        report.example_fragments += [t for t in texts if len(t) >= 40 and not t.startswith("<")]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _highlight(p) -> None:
    for r in p.iter(ops.W_R):
        if r.find(ops.W_T) is None:
            continue
        rpr = r.find(q("w:rPr"))
        if rpr is None:
            rpr = etree.Element(q("w:rPr"))
            r.insert(0, rpr)
        for h in rpr.findall(q("w:highlight")):
            rpr.remove(h)
        etree.SubElement(rpr, q("w:highlight")).set(q("w:val"), "yellow")


def _table_after(doc, heading, level=2, *, nth=0):
    idx = ops.find_heading(doc, heading, level=level)
    if idx is None:
        raise TemplateStructureError("template has no heading %r" % heading)
    children = ops.body_children(doc)
    stop = ops.next_heading(doc, idx, max_level=level)
    tables = [e for e in children[idx + 1:stop] if e.tag == ops.W_TBL]
    if len(tables) <= nth:
        raise TemplateStructureError("no table %d under heading %r" % (nth, heading))
    return tables[nth]


def _region(doc, heading, level, until, until_level):
    """(start, stop) body indexes of the content between two headings."""
    a = ops.find_heading(doc, heading, level=level)
    if a is None:
        raise TemplateStructureError("template has no heading %r" % heading)
    b = ops.find_heading(doc, until, level=until_level, start=a + 1)
    if b is None:
        raise TemplateStructureError("template has no heading %r after %r" % (until, heading))
    return a + 1, b


def _has_numpr(tc) -> bool:
    return tc.find(".//" + q("w:numPr")) is not None


def _set_number(tc, n: int) -> None:
    """Row numbers are sometimes typed, sometimes produced by the cell's list formatting."""
    if _has_numpr(tc):
        ops.set_tc_text(tc, "")
    else:
        ops.set_tc_text(tc, str(n))


def _lines(value) -> list:
    if isinstance(value, str):
        return [l for l in value.replace("\r", "").split("\n") if l.strip()]
    return [l for l in (value or []) if str(l).strip()]


def _text_or_marker(value) -> str:
    v = (value or "").strip() if isinstance(value, str) else ""
    return v or NOT_PROVIDED


def _fmt_history_date(d: _dt.date) -> str:
    return "%d/%d/%d" % (d.day, d.month, d.year)


def _severity_palette(counts_tbl) -> dict:
    palette = {}
    for tc in ops.tr_cells(ops.tbl_rows(counts_tbl)[0])[1:]:
        label = ops.cell_text(tc).strip()
        shd = tc.find(q("w:tcPr") + "/" + q("w:shd"))
        fill = shd.get(q("w:fill")) if shd is not None else None
        text = "auto"
        for r in tc.iter(ops.W_R):
            c = r.find(q("w:rPr") + "/" + q("w:color")) if r.find(ops.W_T) is not None else None
            if c is not None:
                text = c.get(q("w:val"))
                break
        if fill and label:
            palette[label] = (fill, text)
    return palette


def _style_severity(tc, colours) -> None:
    """Shade a severity cell with the template's own palette; unknown levels keep the
    cell's fill but get readable dark text (the template's grey cell has white text)."""
    fill, text = colours if colours else (None, "000000")
    tcpr = tc.find(q("w:tcPr"))
    if fill:
        shd = tcpr.find(q("w:shd"))
        if shd is None:
            shd = etree.SubElement(tcpr, q("w:shd"))
        shd.set(q("w:val"), "clear")
        shd.set(q("w:color"), "auto")
        shd.set(q("w:fill"), fill)
    targets = list(tc.iter(ops.W_R))
    for sdt in ops.cell_sdts(tc):
        rpr = sdt.find(q("w:sdtPr") + "/" + q("w:rPr"))
        if rpr is not None:
            targets.append(rpr.getparent())
    for node in targets:
        rpr = node.find(q("w:rPr")) if node.tag == ops.W_R else node.find(q("w:rPr"))
        if rpr is None:
            if node.tag != ops.W_R:
                continue
            rpr = etree.Element(q("w:rPr"))
            node.insert(0, rpr)
        c = rpr.find(q("w:color"))
        if c is None:
            c = etree.SubElement(rpr, q("w:color"))
        for a in list(c.attrib):
            del c.attrib[a]
        c.set(q("w:val"), text)


# ---------------------------------------------------------------------------
# Values for the 23 application questions
# ---------------------------------------------------------------------------
def _access_text(value: Optional[str]) -> str:
    if not value:
        return NOT_PROVIDED
    return "Internet facing application" if norm(value) == "internet facing" else "Internal application"


def _option_flags(options, selected) -> list:
    """For each option of a select-all question, whether it is selected (exact match;
    'Financial' must not select 'Non-Financial ...')."""
    sel = {norm(s) for s in selected}
    return [norm(o) in sel for o in options]


def _pick(options, *needles, exact=False):
    """The spec option matching a keyword (first option starting with it)."""
    for o in options:
        n = norm(o)
        if any((n == k) if exact else n.startswith(k) for k in needles):
            return o
    return None


def application_answers(inp: IsraInput) -> dict:
    """number -> str (direct answers) or list[str] (selected options)."""
    p, bq, ta = inp.profile, inp.bq, inp.answers
    items = p.items
    out: dict = {}

    def tq(n):
        v = ta.get_app(n)
        return v.strip() if isinstance(v, str) and v.strip() else None

    out[1] = inp.app_name
    desc = [bq.value("introduction"), bq.value("business_objective")] if bq else []
    out[2] = [d for d in desc if d] or ([tq(2)] if tq(2) else [])
    out[3] = (bq.value("business_group_name") if bq else None) or tq(3)
    for n in (4, 5, 6, 7, 8, 9, 10, 13, 15, 20, 21, 22):
        out[n] = tq(n)
    # 11: intended users (select all that apply); values are the template's own option texts
    opts11 = inp.spec.app_question(11).options
    selected11 = None
    if isinstance(ta.get_app(11), list):
        selected11 = [o for o in opts11 if norm(o) in {norm(x) for x in ta.get_app(11)}]
    elif bq and bq.value("intended_users"):
        iu = norm(bq.value("intended_users"))
        wanted = {"public / customers": ["public"], "employees / internal": ["employee (internal)"],
                  "employees / internal / external": ["employee (internal)", "employee (external)"]}.get(iu)
        if wanted:
            selected11 = [o for o in (_pick(opts11, w) for w in wanted) if o]
    out[11] = selected11
    # 12: card data
    pci = items["pci"].value
    out[12] = {"PCI": "Yes", "Non-PCI": "No"}.get(pci) or tq(12)
    out[14] = _access_text(items["access"].value) if items["access"].value else tq(14)
    # 16: nature
    fin, trans = items["financial"].value, items["transactional"].value
    opts16 = inp.spec.app_question(16).options
    if fin is not None and trans is not None:
        sel = []
        if fin == "Financial":
            sel.append(_pick(opts16, "financial"))
        if trans == "Transactional":
            sel.append(_pick(opts16, "transactional"))
        out[16] = [o for o in sel if o] or [o for o in [_pick(opts16, "non-financial")] if o]
    else:
        out[16] = [o for o in opts16 if norm(o) in {norm(x) for x in ta.get_app(16)}] if isinstance(ta.get_app(16), list) else None
    out[17] = items["confidentiality"].value or tq(17)
    out[18] = items["integrity"].value or tq(18)
    out[19] = str(items["users_count"].value) if items["users_count"].value is not None else tq(19)
    out[23] = items["availability"].value or tq(23)
    return out


def _fill_application_information(tbl, spec: TechnicalSpec, values: dict) -> None:
    current = None
    for tr in ops.tbl_rows(tbl)[2:]:
        cells = ops.tr_cells(tr)
        num = ops.cell_text(cells[0]).strip()
        first_row = num.isdigit()
        if first_row:
            current = int(num)
        if current is None:
            continue
        question = spec.app_question(current)
        value = values.get(current)
        if question.options:
            if len(cells) < 4:
                continue
            option = ops.cell_text(cells[2]).strip()
            flags = dict(zip(question.options, _option_flags(question.options, value or [])))
            chk = [s for s in ops.cell_sdts(cells[3]) if ops.sdt_kind(s) == "checkbox"]
            if chk:
                ops.set_checkbox(chk[0], bool(flags.get(option)) if value is not None else False)
        else:
            answer_cell = cells[2]
            if first_row:
                lines = _lines(value) if not isinstance(value, str) else [value.strip()] if value.strip() else []
                ops.set_tc_lines(answer_cell, lines or [NOT_PROVIDED])
            else:
                ops.set_tc_lines(answer_cell, [""])   # continuation row of a direct answer


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------
def _collect_example_names(doc) -> list:
    names = []
    for tbl in doc.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if not rows:
            continue
        head = ops.norm(" ".join(ops.row_texts(rows[0])))
        if head.startswith("# stake holders") or head.startswith("stake holders name of person"):
            col = 2 if head.startswith("# stake") else 1
            for tr in rows[1:]:
                cells = ops.row_texts(tr)
                if len(cells) > col and cells[col].strip() and "<" not in cells[col]:
                    names.append(cells[col].strip())
        if head.startswith("# date version description"):
            for tr in rows[1:]:
                cells = ops.row_texts(tr)
                names += [c.strip() for c in cells[4:6] if c.strip()]
    return names


def build_isra_report(template, inp: IsraInput, rules: R.Rules):
    """Fill the official ISRA template. Returns ``(docx bytes, BuildReport)``."""
    if isinstance(template, (bytes, bytearray)):
        template = io.BytesIO(template)
    doc = docx.Document(template)
    report = BuildReport()
    p = inp.profile
    problems = []
    if not inp.app_name.strip():
        problems.append("Application name is required.")
    if p.valuation is None:
        problems.append(p.valuation_problem or "The application valuation is incomplete.")
    areas = isra_risk_areas(doc)
    for f in inp.findings:
        if areas and f.risk_area not in areas:
            problems.append("Finding %r: risk area %r is not one of the template's list (%s)." % (f.title, f.risk_area, ", ".join(areas)))
        if f.impact not in rules.impact_labels() or f.likelihood not in rules.likelihood_labels():
            problems.append("Finding %r: impact %r / likelihood %r are not in the risk matrix." % (f.title, f.impact, f.likelihood))
    if problems:
        raise InvalidReportInput(problems)

    app = inp.app_name.strip()
    body = doc.element.body
    hf_roots = ops.header_footer_roots(doc)
    example_names = _collect_example_names(doc)
    two_col_proto = ops.clone(next(t for t in ops.body_children(doc) if t.tag == ops.W_TBL))   # Document Information

    # ---- identity ---------------------------------------------------------------------
    for root in [body] + hf_roots:
        ops.replace_everywhere(root, {"<Application Name>": app, "<APPLICATION NAME>": app.upper()})
    d = inp.report_date
    ops.replace_regex_everywhere(body, r"Date:\s*\d{1,2}\s+[A-Za-z]{3},?\s+\d{4}",
                                 lambda m: "Date: %02d %s, %d" % (d.day, ops._MONTHS[d.month - 1][:3], d.year))
    for root in hf_roots:
        text = "".join(t.text or "" for t in root.iter(ops.W_T))
        for old in set(re.findall(r"BSF/ISMS/IRA/\d{4}/\d+", text)):
            ops.replace_everywhere(root, {old: inp.document_id.strip() or "BSF/ISMS/IRA/%d/00" % d.year})

    # ---- document / review history ---------------------------------------------------------
    hist = _table_after_first(doc, "# date version description")
    rows = [["", _fmt_history_date(h.date), h.version, h.description, h.author, h.reviewer] for h in
            (inp.history or [HistoryRow(d, "1.0", "Initial Version")])]
    ops.fill_rows(hist, rows, strict=False)
    for i, tr in enumerate(ops.tbl_rows(hist)[1:], start=1):
        _set_number(ops.tr_cells(tr)[0], i)
    rev = _table_after_first(doc, "# date version reviewer remarks")
    rrows = [["", _fmt_history_date(r.date), r.version, r.reviewer, r.remarks] for r in
             (inp.review_history or [ReviewRow(d, "1.0")])]
    ops.fill_rows(rev, rrows, strict=False)
    for i, tr in enumerate(ops.tbl_rows(rev)[1:], start=1):
        _set_number(ops.tr_cells(tr)[0], i)

    # ---- 2.1 introduction ------------------------------------------------------------------
    a, b = _region(doc, "Introduction to Application", 2, "Application Information", 2)
    removed = ops.remove_range(doc, a, b)
    _remember_example(report, removed)
    proto = next(e for e in removed if e.tag == ops.W_P and ops.para_text(e).strip() and e.find(".//" + q("w:numPr")) is None)
    intro = _lines(inp.introduction) or [l for l in ([inp.bq.value("introduction"), inp.bq.value("business_objective")] if inp.bq else []) if l]
    head = ops.body_children(doc)[a - 1]
    cursor = head
    if intro:
        for line in intro:
            para = ops._new_paragraph_like(proto, line)
            cursor.addnext(para)
            cursor = para
    else:
        para = ops._new_paragraph_like(proto, "[To be completed by the analyst: introduction to the application]")
        _highlight(para)
        cursor.addnext(para)
        cursor = para
        report.notes.append("Section 2.1 (Introduction to Application) needs the analyst's text.")
    cursor.addnext(ops.make_page_break_paragraph())

    # ---- 2.2 application information ---------------------------------------------------------------
    app_tbl = _table_after(doc, "Application Information", 2, nth=0)
    _fill_application_information(app_tbl, inp.spec, application_answers(inp))
    srv_tbl = _table_after(doc, "Application Information", 2, nth=1)
    if inp.servers:
        rows = [["", s.ip, s.host, s.os, s.schema, s.db_build, s.environment] for s in inp.servers]
        ops.fill_rows(srv_tbl, rows, header_rows=2, strict=False)
        for i, tr in enumerate(ops.tbl_rows(srv_tbl)[2:], start=1):
            _set_number(ops.tr_cells(tr)[0], i)
    else:
        report.notes.append("No server inventory was supplied; the server table is left blank for the analyst.")

    # ---- 2.3 stakeholders -----------------------------------------------------------------------------
    stake = _table_after(doc, "Stakeholders Information", 2)
    bq = inp.bq
    stake_values = {
        "business owner": (bq.value("business_owner") if bq else "", inp.business_owner_area or (bq.value("business_group_name") if bq else "") or ""),
        "technical owner": ((bq.value("technical_owner") if bq else "") or "", inp.technical_owner_area),
        "server administrator": (inp.server_admin, None),
        "database administrator": (inp.database_admin, None),
        "cisd team": (inp.cisd_team_member, None),
    }
    for tr in ops.tbl_rows(stake)[1:]:
        cells = ops.tr_cells(tr)
        role = ops.norm(ops.cell_text(cells[1]))
        if role in stake_values:
            name, area = stake_values[role]
            ops.set_tc_text(cells[2], name or "")
            if area is not None:
                ops.set_tc_text(cells[3], area or "")

    # ---- 2.4 data classification ---------------------------------------------------------------------
    cls_tbl = _table_after(doc, "Data Classification", 2)
    _fill_data_classification(cls_tbl, inp, report)

    # ---- 2.5 valuation ----------------------------------------------------------------------------------
    _fill_valuation(_table_after(doc, "Application Security Valuation", 2), p.valuation)

    # ---- 2.6 business process review --------------------------------------------------------------------
    _fill_process_review(doc, inp, report)

    # ---- 2.7 technical review ------------------------------------------------------------------------------
    _fill_technical_review(doc, inp, report)

    # ---- 2.8 architecture ------------------------------------------------------------------------------------
    for title, image, label in (("Application Architecture Diagram", inp.architecture_diagram, "application architecture"),
                                ("Network Architecture Diagram", inp.network_diagram, "network architecture")):
        _place_attachment(doc, title, 3, image, report, "The %s diagram was not supplied." % label)

    # ---- 2.9 - 2.14 control tables ------------------------------------------------------------------------------
    _fill_controls(doc, inp, report)

    # ---- 2.15 / 2.16 --------------------------------------------------------------------------------------------
    va_tbl = _table_after(doc, "VA & Configuration Scan Summary", 2)
    for tr in ops.tbl_rows(va_tbl)[1:]:
        cells = ops.tr_cells(tr)
        level = ops.cell_text(cells[0]).strip()
        count = (inp.va_counts or {}).get(level)
        ops.set_tc_text(cells[1], str(count) if count is not None else NOT_PROVIDED)
    if not inp.va_counts:
        report.notes.append("VA scan counts were not supplied (section 2.15 says 'Not provided').")
    pt_tbl = _table_after(doc, "Penetration Testing", 2)
    if inp.pentest_summary:
        rows = [["", r.name, r.severity, r.impact, r.likelihood, r.new_existing] for r in inp.pentest_summary]
        ops.fill_rows(pt_tbl, rows, strict=False)
        for i, tr in enumerate(ops.tbl_rows(pt_tbl)[1:], start=1):
            _set_number(ops.tr_cells(tr)[0], i)
    else:
        ops.fill_rows(pt_tbl, [["", NOT_PROVIDED, "", "", "", ""]], strict=False)
        for tr in ops.tbl_rows(pt_tbl)[1:]:
            for tc in ops.tr_cells(tr)[2:5]:
                for sdt in ops.cell_sdts(tc):
                    ops.reset_dropdown(sdt)
        report.notes.append("No penetration-test summary was supplied (section 2.16 says 'Not provided').")

    # ---- 3 findings --------------------------------------------------------------------------------------------
    _fill_findings(doc, inp, rules, report)

    # ---- Appendix 1 --------------------------------------------------------------------------------------------
    if inp.include_questionnaires_in_appendix:
        _fill_appendix(doc, inp, two_col_proto, report)

    # ---- sign-offs ---------------------------------------------------------------------------------------------
    sign = _table_after_first(doc, "stake holders name of person signoff comments")
    for tr in ops.tbl_rows(sign)[1:]:
        cells = ops.tr_cells(tr)
        role = ops.norm(ops.cell_text(cells[0]))
        name = {"application business owner": (bq.value("business_owner") if bq else ""),
                "application technical owner": (bq.value("technical_owner") if bq else ""),
                "cisd team": inp.cisd_team_member}.get(role)
        if name is not None:
            ops.set_tc_text(cells[1], name or "")

    # ---- remaining analyst markers, hygiene, leak check ------------------------------------------------------
    for el in body.iter(ops.W_P):
        t = ops.para_text(el).strip()
        if re.fullmatch(r"<[^<>]{3,80}>", t) and "Application Name" not in t:
            _highlight(el)
            report.placeholders_left.append(t)
    toc.rebuild_toc(doc)
    ops.mark_fields_for_update(doc)
    ops.prune_unreferenced_relationships(doc)
    ops.drop_comments_if_unused(doc)
    ops.scrub_metadata(doc, author="Corporate Information Security Division", last_modified_by="CISD Cybersecurity Portal",
                       title="Information Security Risk Assessment of %s" % app)

    text = ops.all_text(doc)
    leaks = [n for n in example_names if n.lower() in text.lower()]
    leaks += [f for f in report.example_fragments if f in text]
    if leaks:
        raise TemplateLeakError("example content from the template is still present: %s" % "; ".join(sorted(set(l[:60] for l in leaks))))
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), report


def isra_risk_areas(doc) -> list:
    """The risk areas the template offers (the dropdown in the summary table of section 3.1)."""
    try:
        tbl = _table_after(doc, "Summary of Risk Assessment Findings", 2)
        cells = ops.tr_cells(ops.tbl_rows(tbl)[1])
        for sdt in ops.cell_sdts(cells[3]):
            if ops.sdt_kind(sdt) == "dropdown":
                return [i for i in ops.dropdown_items(sdt) if not re.match(r"^(choose|select)\b", i, re.I)]
    except (TemplateStructureError, IndexError):
        pass
    return []


def _table_after_first(doc, header_text):
    """The first table whose normalised header-row text starts with *header_text*."""
    for tbl in doc.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if rows and ops.norm(" ".join(ops.row_texts(rows[0]))).startswith(header_text):
            return tbl
    raise TemplateStructureError("template has no table starting with %r" % header_text)


def _fill_data_classification(tbl, inp: IsraInput, report: BuildReport) -> None:
    bq = inp.bq
    columns = {ops.norm(ops.cell_text(c)): i for i, c in enumerate(ops.tr_cells(ops.tbl_rows(tbl)[0]))}

    def column_for(level):
        wanted = {"strictly confidential": "strictly confidential", "confidential": "confidential",
                  "internal use": "internal", "public": "public"}[ops.norm(level)]
        return columns[wanted]

    groups = {"customer information": [], "staff information": []}
    if bq:
        for e in bq.data_elements:
            if e.present and e.level:
                groups["customer information" if e.number <= CUSTOMER_ELEMENTS_UP_TO else "staff information"].append(e.level)
        if any(e.present and e.level for e in bq.custom_elements):
            report.notes.append("Custom data elements in the business questionnaire count towards confidentiality but are not "
                                "assigned to Customer or Staff information; assign them in section 2.4 if needed.")
    from .business_questionnaire import CLASSIFICATION_ORDER
    for tr in ops.tbl_rows(tbl)[1:]:
        cells = ops.tr_cells(tr)
        name = ops.norm(ops.cell_text(cells[0]))
        levels = groups.get(name)
        for tc in cells[1:]:
            ops.set_tc_text(tc, "")
        if levels:
            top = max(levels, key=CLASSIFICATION_ORDER.index)
            ops.set_tc_text(cells[column_for(top)], "✔")
        elif name in groups:
            report.notes.append("2.4: no %s data elements are marked Yes in the business questionnaire; the row is left blank." % name.split()[0])
    report.notes.append("2.4 assumes Data Elements 1-%d are customer data and the rest staff data." % CUSTOMER_ELEMENTS_UP_TO)


def _fill_valuation(tbl, val: R.Valuation) -> None:
    rows = ops.tbl_rows(tbl)[1:]
    for tr, (param, value, rating) in zip(rows, val.rows):
        cells = ops.tr_cells(tr)
        shown = re.match(r"^(\d+)\s*\(", value)
        ops.set_tc_text(cells[1], shown.group(1) if shown else value)
        ops.set_tc_text(cells[2], str(rating))
    first = ops.tr_cells(rows[0])
    ops.set_tc_text(first[3], str(val.asset_value))
    ops.set_tc_text(first[4], val.criticality)
    for tc in first[3:5]:       # the template's empty cells carry white text on a light fill
        for r in tc.iter(ops.W_R):
            rpr = r.find(q("w:rPr"))
            if rpr is None:
                rpr = etree.Element(q("w:rPr"))
                r.insert(0, rpr)
            c = rpr.find(q("w:color"))
            if c is None:
                c = etree.SubElement(rpr, q("w:color"))
            for a in list(c.attrib):
                del c.attrib[a]
            c.set(q("w:val"), "auto")
            if rpr.find(q("w:b")) is None:
                etree.SubElement(rpr, q("w:b"))


def _fill_process_review(doc, inp: IsraInput, report: BuildReport) -> None:
    a, b = _region(doc, "Application Business Process Review", 2, "Application Technical Review", 2)
    removed = ops.remove_range(doc, a, b)
    _remember_example(report, removed)
    h3 = next(e for e in removed if e.tag == ops.W_P and ops.heading_level(e) == 3)
    plain = next(e for e in removed if e.tag == ops.W_P and ops.style_id(e) is None and ops.para_text(e).strip()
                 and "Controls Implemented" not in ops.para_text(e))
    label = next(e for e in removed if e.tag == ops.W_P and ops.para_text(e).strip().startswith("Controls Implemented"))
    nb = toc.Numbering(doc)
    bullet = None
    for e in removed:
        if e.tag == ops.W_P and e.find(".//" + q("w:numPr")) is not None:
            nid, lvl = nb.effective_numpr(e)
            abstract = nb._abstracts.get(nb._abstract_of_num.get(nid))
            fmt = next((l.find(q("w:numFmt")).get(q("w:val")) for l in abstract.findall(q("w:lvl")) if int(l.get(q("w:ilvl"))) == lvl), None)
            if fmt == "bullet":
                bullet = e
                break
    controls_h3 = next(e for e in removed if e.tag == ops.W_P and ops.heading_level(e) == 3 and
                       "security controls for critical business processes" in ops.norm(ops.para_text(e)))
    controls_tbl = next(e for e in removed if e.tag == ops.W_TBL)
    cursor = ops.body_children(doc)[a - 1]

    def add(el):
        nonlocal cursor
        cursor.addnext(el)
        cursor = el

    if inp.process_sections:
        for sec in inp.process_sections:
            head = ops.clone(h3)
            ops.strip_bookmarks(head)
            ops.set_paragraph_text(head, sec.title)
            add(head)
            for line in _lines(sec.description):
                add(ops._new_paragraph_like(plain, line))
            if sec.controls_implemented:
                add(ops._new_paragraph_like(label, "Controls Implemented:"))
                for line in _lines(sec.controls_implemented):
                    add(ops._new_paragraph_like(bullet or plain, line))
    else:
        para = ops._new_paragraph_like(plain, "[To be completed by the analyst: business process review from the kick-off discussions]")
        _highlight(para)
        add(para)
        report.notes.append("Section 2.6 (business process review) needs the analyst's text.")
    head = ops.clone(controls_h3)
    ops.strip_bookmarks(head)
    add(head)
    tbl = ops.clone(controls_tbl)
    ops.refresh_sdt_ids(tbl)
    ncols = len(ops.tr_cells(ops.tbl_rows(tbl)[0]))
    if inp.process_controls:
        rows = [["", name] + ["✔" if flag else "" for flag in flags] for name, flags in inp.process_controls]
        rows = [(r + [""] * ncols)[:ncols] for r in rows]
    else:
        rows = [[""] * ncols]
        report.notes.append("Section 2.6.6 (security controls per process) needs the analyst's input; one blank row is left.")
    ops.fill_rows(tbl, rows, strict=False)
    add(tbl)
    add(ops.make_page_break_paragraph())


def _fill_technical_review(doc, inp: IsraInput, report: BuildReport) -> None:
    a, b = _region(doc, "Application Technical Review", 2, "Application Architecture", 2)
    removed = ops.remove_range(doc, a, b)
    # the section's own introduction sentence is static and kept; only the example bullets are example text
    _remember_example(report, [e for e in removed if e.find(".//" + q("w:numPr")) is not None or e.tag == ops.W_TBL])
    intro = next(e for e in removed if e.tag == ops.W_P and ops.para_text(e).strip() and e.find(".//" + q("w:numPr")) is None)
    bullet = next(e for e in removed if e.tag == ops.W_P and e.find(".//" + q("w:numPr")) is not None)
    cursor = ops.body_children(doc)[a - 1]
    for el in (intro,):
        cursor.addnext(el)
        cursor = el
    lines = _lines(inp.technical_review) or (_lines(inp.bq.value("technical_information")) if inp.bq else [])
    if lines:
        for line in lines:
            para = ops._new_paragraph_like(bullet, line)
            cursor.addnext(para)
            cursor = para
    else:
        para = ops._new_paragraph_like(bullet, "[To be completed by the analyst: technical observations from the kick-off discussions]")
        _highlight(para)
        cursor.addnext(para)
        cursor = para
        report.notes.append("Section 2.7 (technical review) needs the analyst's text.")
    cursor.addnext(ops.make_page_break_paragraph())


def _place_attachment(doc, heading, level, image, report: BuildReport, missing_note: str) -> None:
    idx = ops.find_heading(doc, heading, level=level)
    if idx is None:
        raise TemplateStructureError("template has no heading %r" % heading)
    children = ops.body_children(doc)
    marker = next((e for e in children[idx + 1: ops.next_heading(doc, idx, max_level=level)]
                   if e.tag == ops.W_P and re.fullmatch(r"<[^<>]+>", ops.para_text(e).strip())), None)
    if marker is None:
        return
    if image:
        els = ops.picture_paragraph(doc, image, max_width_emu=min(ops.content_width_emu(doc), int(6.0 * 914400)))
        cursor = marker
        for el in els:
            cursor.addnext(el)
            cursor = el
        marker.getparent().remove(marker)
    else:
        report.notes.append(missing_note)


def _fill_controls(doc, inp: IsraInput, report: BuildReport) -> None:
    by_section: dict = {}
    for res in inp.results:
        by_section.setdefault(res.question.section, []).append(res)
    review = 0
    for section, results in by_section.items():
        tbl = _table_after(doc, section, 2)
        rows = ops.tbl_rows(tbl)[2:]
        if len(rows) != len(results):
            raise TemplateStructureError("%s: template has %d rows but %d questions are defined" % (section, len(rows), len(results)))
        for tr, res in zip(rows, results):
            cells = ops.tr_cells(tr)
            ops.set_tc_lines(cells[2], [res.answer.strip()] if res.answer and res.answer.strip() else [NOT_PROVIDED])
            validation = res.validation
            ops.set_tc_text(cells[3], "Review" if validation == "Review" else validation)
            if validation == "Review":
                review += 1
                _highlight(cells[3])
    if review:
        report.notes.append("%d control(s) are marked 'Review' (highlighted in sections 2.9-2.14): the answer is missing or unclear, "
                            "or applicability is unknown. Resolve them before issuing the report." % review)
    # the template asks for the source code review report to be attached
    for title in ("Source Code Review",):
        idx = ops.find_heading(doc, title, level=2)
        for e in ops.body_children(doc)[idx + 1: ops.next_heading(doc, idx, max_level=2)]:
            if e.tag == ops.W_P and re.fullmatch(r"<[^<>]+>", ops.para_text(e).strip()):
                report.placeholders_left.append(ops.para_text(e).strip())


def _fill_findings(doc, inp: IsraInput, rules: R.Rules, report: BuildReport) -> None:
    findings = inp.findings
    labels = ["Very High", "High", "Medium", "Low"]
    counts = {l: sum(1 for f in findings if f.severity == l) for l in labels}
    very_low = sum(1 for f in findings if f.severity == "Very Low")
    if very_low:
        report.notes.append("%d finding(s) are rated Very Low; the template's summary table and chart have no Very Low category, "
                            "so they appear only in the detailed findings." % very_low)

    # sentence, counts table and chart
    sentence = ("We have identified %d Very High, %d High, %d Medium and %d Low risks during the risk assessment activity."
                % tuple(counts[l] for l in labels))
    for el in doc.element.body.iter(ops.W_P):
        if ops.para_text(el).strip().startswith("We have identified"):
            ops.set_paragraph_text(el, sentence)
            break
    counts_tbl = _table_after(doc, "Application Risk Assessment Findings", 1)
    palette = _severity_palette(counts_tbl)
    ops.fill_rows(counts_tbl, [[len(findings)] + [counts[l] for l in labels]], header_rows=1)
    chart_map = {"Very High": "Critical"}
    values = {}
    for cat in ops.chart_categories(doc):
        source = next((k for k, v in chart_map.items() if v == cat), cat)
        values[cat] = counts.get(source, counts.get(cat, 0))
    ops.set_chart_values(doc, values)

    # 3.1 summary
    summary = _table_after(doc, "Summary of Risk Assessment Findings", 2)
    if findings:
        rows = [["", f.title, f.severity, f.risk_area, f.impact, f.likelihood, f.new_existing, "Open"] for f in findings]
        ops.fill_rows(summary, rows, strict=False)
        for i, (tr, f) in enumerate(zip(ops.tbl_rows(summary)[1:], findings), start=1):
            cells = ops.tr_cells(tr)
            _set_number(cells[0], i)
            _style_severity(cells[2], palette.get(f.severity))
    else:
        rows = [[""] * 8]
        ops.fill_rows(summary, rows, strict=False)
        for tr in ops.tbl_rows(summary)[1:]:
            for tc in ops.tr_cells(tr):
                for sdt in ops.cell_sdts(tc):
                    ops.reset_dropdown(sdt)
    if any(f.ai_drafted for f in findings):
        report.notes.append("Wording drafted by the language model is highlighted in section 3.3; review and edit it before issuing the report.")
    # 3.2 residual risks: not derived from the questionnaires; left for the analyst
    resid = _table_after(doc, "Summary of Residual Risks", 2)
    ops.fill_rows(resid, [[""] * 8], strict=False)
    for tr in ops.tbl_rows(resid)[1:]:
        for tc in ops.tr_cells(tr):
            for sdt in ops.cell_sdts(tc):
                ops.reset_dropdown(sdt)
    report.notes.append("Residual risks (3.2 and 3.4) are not derived from the questionnaires and are left for the analyst.")

    # 3.3 detailed findings
    a, b = _region(doc, "Detailed Description of Risk Assessment Findings", 2, "Detailed Description Residual Risks", 2)
    removed = ops.remove_range(doc, a, b)
    h3 = next(e for e in removed if e.tag == ops.W_P and ops.heading_level(e) == 3)
    proto = _finding_prototype(removed, rules)
    cursor = ops.body_children(doc)[a - 1]
    for f in findings:
        head = ops.clone(h3)
        ops.strip_bookmarks(head)
        ops.set_paragraph_text(head, f.title)
        cursor.addnext(head)
        cursor = head
        tbl = ops.clone(proto)
        ops.refresh_sdt_ids(tbl)
        _fill_finding_table(tbl, f, palette)
        cursor.addnext(tbl)
        cursor = tbl
        brk = ops.make_page_break_paragraph()
        cursor.addnext(brk)
        cursor = brk
    # 3.4: remove the example residual-risk block, keep the section's own introduction
    a, b = _region(doc, "Detailed Description Residual Risks", 2, "Risk Treatment", 1)
    removed = ops.remove_range(doc, a, b)
    keep_intro = next((e for e in removed if e.tag == ops.W_P and ops.para_text(e).strip().startswith("List of residual risk")), None)
    cursor = ops.body_children(doc)[a - 1]
    if keep_intro is not None:
        cursor.addnext(keep_intro)
        cursor = keep_intro
    cursor.addnext(ops.make_page_break_paragraph())


def _row_dropdown_items(tbl, label) -> list:
    tr = ops.find_row(tbl, label)
    if tr is None:
        return []
    for tc in ops.tr_cells(tr)[1:]:
        for sdt in ops.cell_sdts(tc):
            if ops.sdt_kind(sdt) == "dropdown":
                return ops.dropdown_items(sdt)
    return []


def _finding_prototype(removed, rules: R.Rules):
    """The sample finding table whose dropdowns offer the approved matrix vocabulary.

    The template's own examples are not uniform (some offer 'Critical', the stub offers
    'Major / Strong / Significant / Weak'), so the table is chosen by its lists, not by
    position; every finding then uses one consistent vocabulary."""
    want = {"Severity": set(rules.severity_labels()), "Impact": set(rules.impact_labels()), "Likelihood": set(rules.likelihood_labels())}
    for e in removed:
        if e.tag == ops.W_TBL and ops.find_row(e, "Risk Description") is not None:
            if all(want[k] <= set(_row_dropdown_items(e, k)) for k in want):
                return e
    raise TemplateStructureError("no sample finding table offers the severity / impact / likelihood lists of the risk matrix")


def _fill_finding_table(tbl, f: C.Finding, palette: dict) -> None:
    def cell(label):
        tr = ops.find_row(tbl, label)
        if tr is None:
            raise TemplateStructureError("finding table has no %r row" % label)
        return ops.tr_cells(tr)[1]

    bullet_proto = ops.cell_paragraphs(cell("Recommendation"))[0]
    for label, lines in (("Risk Description", f.description), ("Impact Statement", f.impact_statement), ("Recommendation", f.recommendation)):
        ops.set_tc_lines(cell(label), [l for l in lines if l.strip()] or [NOT_PROVIDED], bullet_proto=bullet_proto)
        needs_review = any(C.PLACEHOLDER_TEXT in l for l in lines) or (f.ai_drafted and label != "Risk Description")
        if needs_review:
            for para in cell(label).iter(ops.W_P):
                _highlight(para)
    ops.set_cell_value(cell("Severity"), f.severity)
    _style_severity(cell("Severity"), palette.get(f.severity))
    ops.set_cell_value(cell("Risk Area"), f.risk_area)
    ops.set_cell_value(cell("Impact"), f.impact)
    ops.set_cell_value(cell("Likelihood"), f.likelihood)
    # New / Existing check boxes
    ne = cell("New/Existing")
    boxes = [s for s in ops.cell_sdts(ne) if ops.sdt_kind(s) == "checkbox"]
    if len(boxes) == 2:
        ops.set_checkbox(boxes[0], f.new_existing == "New")
        ops.set_checkbox(boxes[1], f.new_existing == "Existing")
        if f.new_existing == "Existing" and f.risk_id:
            for p in ne.findall(ops.W_P):
                ops.replace_in_paragraph(p, "Rxx-xxx", f.risk_id)
                ops.replace_in_paragraph(p, "Rxx", f.risk_id.split("-")[0])
                ops.replace_in_paragraph(p, "-xxx", "-" + f.risk_id.split("-", 1)[-1] if "-" in f.risk_id else "")


def _fill_appendix(doc, inp: IsraInput, two_col_proto, report: BuildReport) -> None:
    bq, ta = inp.bq, inp.answers

    def table(rows):
        tbl = ops.clone(two_col_proto)
        ops.refresh_sdt_ids(tbl)
        ops.fill_rows(tbl, rows, header_rows=0, strict=False)
        return tbl

    # technical questionnaire
    rows = []
    values = application_answers(inp)
    for aq in inp.spec.app_info:
        v = values.get(aq.number)
        if isinstance(v, list) and v:
            shown = ", ".join(v) if aq.options else "\n".join(v)
        else:
            shown = v if isinstance(v, str) and v else NOT_PROVIDED
        rows.append([aq.label, shown])
    for res in inp.results:
        rows.append([res.question.text, res.answer.strip() if res.answer and res.answer.strip() else NOT_PROVIDED])
    _replace_marker(doc, "Information Security Risk Assessment Technical Questionnaire", table(rows))
    # business questionnaire
    if bq:
        rows = []
        for key, ans in bq.fields.items():
            if key.startswith("intro_") or key in ("intended_users_other", "used_by_detail"):
                continue
            rows.append([bq.labels.get(key, key), ans.value or NOT_PROVIDED])
        for opt, ans in bq.nature.items():
            rows.append([opt, ans.value or NOT_PROVIDED])
        for e in list(bq.data_elements) + list(bq.custom_elements):
            if e.present:
                rows.append(["Data element: " + e.name, e.level or "Classification not given"])
        _replace_marker(doc, "Information Security Risk Assessment Business Questionnaire", table(rows))
    else:
        report.notes.append("No business questionnaire was uploaded; Appendix 1.2 keeps its marker.")


def _replace_marker(doc, heading, new_table) -> None:
    idx = ops.find_heading(doc, heading, level=2)
    if idx is None:
        raise TemplateStructureError("template has no heading %r" % heading)
    for e in ops.body_children(doc)[idx + 1: ops.next_heading(doc, idx, max_level=2)]:
        if e.tag == ops.W_P and re.fullmatch(r"<[^<>]+>", ops.para_text(e).strip()):
            e.addprevious(new_table)
            e.getparent().remove(e)
            return
