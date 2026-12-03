import datetime
import io
import zipfile

import docx
import pytest

from bsf_portal import business_questionnaire as B
from bsf_portal import controls as C
from bsf_portal import docx_ops as ops
from bsf_portal import isra as I
from bsf_portal import profile as PR
from bsf_portal import rules as R
from bsf_portal import technical as T
from bsf_portal.docx_ops import q
from tests import synthetic as S
from tests.conftest import png_bytes


# ------------------------------------------------------------------ pure helpers (no templates)
def test_option_matching_is_exact_so_financial_does_not_select_non_financial():
    options = ["Financial (Application contains financial data)", "Transactional (Application performs transactions)",
               "Non-Financial and Non-Transactional"]
    assert I._option_flags(options, [options[0]]) == [True, False, False]
    assert I._option_flags(options, [options[2]]) == [False, False, True]
    assert I._option_flags(options, []) == [False, False, False]


def test_pick_finds_the_template_option_by_its_leading_word():
    options = ["Financial (x)", "Transactional (y)", "Non-Financial and Non-Transactional"]
    assert I._pick(options, "financial") == "Financial (x)"
    assert I._pick(options, "non-financial") == "Non-Financial and Non-Transactional"
    assert I._pick(options, "missing") is None


def test_access_text_uses_the_templates_phrasing():
    assert I._access_text("Internet Facing") == "Internet facing application"
    assert I._access_text("Internal Application") == "Internal application"
    assert I._access_text(None) == I.NOT_PROVIDED


# ------------------------------------------------------------------ real template
@pytest.fixture(scope="module")
def built(isra_template_bytes, real_rules):
    from tests.test_profile_controls import SPEC  # noqa: F401  (ensures synthetic rules module imports)
    doc = docx.Document(io.BytesIO(isra_template_bytes))
    spec = T.extract_spec(doc)
    library = C.extract_library(doc)
    bq = B.parse_business_questionnaire(S.build_synthetic_bq(
        overrides={"Application Access": "Internet Facing Application", "Intended users of the application": "Public / Customers"},
        elements={"Name": ("Yes", "Confidential")}))
    ta = T.TechnicalAnswers()
    for c in spec.controls:
        ta.set(c.id, "No" if "insecure" not in c.text else "Yes", "test")      # every control fails
    ta.set("app_info.15", "Business owner managed", "test")
    profile = PR.build_profile(real_rules, bq, ta, overrides={"availability": "Mission Critical", "pci": "Non-PCI",
                                                                "ad_integrated": False, "users_count": 700, "users_group": "External/Public"})
    results, findings, notes = C.generate_findings(spec, ta, profile, real_rules, library=library)
    inp = I.IsraInput(app_name="Demo Payments Portal", report_date=datetime.date(2026, 12, 3), profile=profile, spec=spec,
                      answers=ta, results=results, findings=findings, bq=bq, document_id="BSF/ISMS/IRA/2026/11",
                      server_admin="Admin One", database_admin="Admin Two", cisd_team_member="Member Three",
                      architecture_diagram=png_bytes("white", (800, 400)))
    out, report = I.build_isra_report(isra_template_bytes, inp, real_rules)
    return docx.Document(io.BytesIO(out)), out, report, inp, findings


def _finding_tables(d):
    return [t for t in d.element.body.iter(ops.W_TBL) if ops.find_row(t, "Risk Description") is not None]


def test_real_template_binds_all_rules_and_reads_the_questionnaire_structure(isra_template_bytes):
    d = docx.Document(io.BytesIO(isra_template_bytes))
    spec = T.extract_spec(d)
    assert len(spec.app_info) == 23 and len(spec.controls) == 25
    assert len(C.bind_rules(spec)) == 25
    assert len(C.extract_library(d)) >= 5


def test_one_detailed_block_per_derived_finding(built):
    d, _, _, _, findings = built
    tables = _finding_tables(d)
    assert len(tables) == len(findings) > 5
    headings = [ops.para_text(e) for e in ops.body_children(d) if e.tag == ops.W_P and ops.heading_level(e) == 3]
    for f in findings:
        assert f.title in headings


def test_counts_table_and_sentence_agree_with_the_findings(built):
    d, _, _, _, findings = built
    by_sev = {s: sum(1 for f in findings if f.severity == s) for s in ("Very High", "High", "Medium", "Low")}
    text = ops.all_text(d)
    assert "We have identified %d Very High, %d High, %d Medium and %d Low risks" % tuple(by_sev.values()) in text
    for tbl in d.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if rows and ops.row_texts(rows[0])[:2] == ["No of Risks", "Very High"]:
            assert ops.row_texts(rows[1]) == [str(len(findings))] + [str(by_sev[s]) for s in ("Very High", "High", "Medium", "Low")]
    assert ops.chart_categories(d) == ["Critical", "High", "Medium", "Low"]


def test_valuation_and_criticality_are_written_from_the_rules(built):
    d, _, _, inp, _ = built
    val = inp.profile.valuation
    for tbl in d.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if rows and ops.row_texts(rows[0])[0] == "Valuation Parameters":
            first = ops.row_texts(rows[1])
            assert first[3] == str(val.asset_value) and first[4] == val.criticality
            assert [ops.row_texts(r)[2] for r in rows[1:]] == [str(r) for _, _, r in val.rows]
            return
    pytest.fail("valuation table not found")


def test_application_information_options_are_ticked_exactly(built):
    d, _, _, _, _ = built
    for tbl in d.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if rows and ops.norm(ops.row_texts(rows[0])[0]) == "application information" and len(rows) > 20:
            ticks = {}
            for tr in rows:
                cells = ops.tr_cells(tr)
                for tc in cells[-1:]:
                    for sdt in ops.cell_sdts(tc):
                        if ops.sdt_kind(sdt) == "checkbox":
                            ticks[ops.cell_text(cells[-2]).strip()] = ops.cell_text(tc).strip()
            assert ticks["Public/ Customer"] == "☒" and ticks["Employee (Internal)"] == "☐"
            # the synthetic questionnaire says: public users; Financial = No, Transactional = No, Non-Financial... = Yes
            assert ticks["Non-Financial and Non-Transactional"] == "\u2612"
            assert ticks["Financial (Application contains financial data)"] == "\u2610"
            assert ticks["Transactional (Application performs transactions)"] == "\u2610"
            return
    pytest.fail("application information table not found")


def test_no_example_content_or_staff_names_remain(built, isra_template_bytes):
    _, out, _, _, _ = built
    template = docx.Document(io.BytesIO(isra_template_bytes))
    names = I._collect_example_names(template)
    assert names
    blob = "".join(zipfile.ZipFile(io.BytesIO(out)).read(n).decode("utf8", "ignore").lower()
                   for n in zipfile.ZipFile(io.BytesIO(out)).namelist() if n.endswith((".xml", ".rels")))
    for n in names:
        assert n.lower() not in blob, "template example name leaked: %r" % n


def test_the_toc_matches_the_real_headings(built):
    d, _, _, _, _ = built
    entries = [[t.text or "" for t in e.iter(ops.W_T)] for e in ops.body_children(d)
               if e.tag == ops.W_P and (ops.style_id(e) or "").lower().startswith("toc")]
    headings = [(h.label, h.text) for h in __import__("bsf_portal.toc", fromlist=["x"]).numbered_headings(d)]
    assert [(e[0], e[1]) for e in entries] == headings


def test_severity_cells_use_the_templates_palette_with_readable_text(built):
    d, _, _, _, _ = built
    seen = 0
    for tbl in _finding_tables(d):
        cell = ops.tr_cells(ops.find_row(tbl, "Severity"))[1]
        fill = cell.find(q("w:tcPr") + "/" + q("w:shd")).get(q("w:fill"))
        colour = next(r.find(q("w:rPr") + "/" + q("w:color")).get(q("w:val")) for r in cell.iter(ops.W_R) if r.find(ops.W_T) is not None)
        assert fill != "CCD4D6" and colour in ("FFFFFF", "000000", "auto")
        seen += 1
    assert seen


def test_build_report_lists_what_the_analyst_still_has_to_do(built):
    _, _, report, _, _ = built
    joined = " ".join(report.notes)
    assert "business process review" in joined          # nothing in the documents supplies it
    assert "technical review" not in joined             # the questionnaire's technical information was used
    assert "Residual risks" in joined and "network architecture" in joined
    assert any("Attach" in p for p in report.placeholders_left)


def test_incomplete_valuation_blocks_the_report(isra_template_bytes, real_rules):
    doc = docx.Document(io.BytesIO(isra_template_bytes))
    spec = T.extract_spec(doc)
    bq = B.parse_business_questionnaire(S.build_synthetic_bq())
    profile = PR.build_profile(real_rules, bq, None)
    inp = I.IsraInput(app_name="X", report_date=datetime.date(2026, 1, 1), profile=profile, spec=spec,
                      answers=T.TechnicalAnswers(), results=[], findings=[], bq=bq)
    with pytest.raises(I.InvalidReportInput) as e:
        I.build_isra_report(isra_template_bytes, inp, real_rules)
    assert "valuation" in str(e.value).lower() or "Missing" in str(e.value)


def test_a_report_without_findings_is_valid_and_has_no_detail_blocks(isra_template_bytes, real_rules):
    doc = docx.Document(io.BytesIO(isra_template_bytes))
    spec = T.extract_spec(doc)
    bq = B.parse_business_questionnaire(S.build_synthetic_bq(elements={"Name": ("Yes", "Internal Use")}))
    profile = PR.build_profile(real_rules, bq, None, overrides={"availability": "Normal", "pci": "Non-PCI"})
    inp = I.IsraInput(app_name="Quiet App", report_date=datetime.date(2026, 1, 1), profile=profile, spec=spec,
                      answers=T.TechnicalAnswers(), results=[], findings=[], bq=bq)
    # results empty would break the control tables, so evaluate them as the app does
    results, findings, _ = C.generate_findings(spec, T.TechnicalAnswers(), profile, real_rules)
    inp.results, inp.findings = results, findings
    out, _ = I.build_isra_report(isra_template_bytes, inp, real_rules)
    d = docx.Document(io.BytesIO(out))
    assert _finding_tables(d) == []
    assert "We have identified 0 Very High, 0 High, 0 Medium and 0 Low risks" in ops.all_text(d)
