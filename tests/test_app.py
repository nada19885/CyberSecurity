"""Smoke and flow tests for the Streamlit app, using Streamlit's own test harness.

The first group needs nothing confidential. The flow tests need the confidential
templates in ./samples and are skipped without them."""
import datetime
import io

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import docx  # noqa: E402
import openpyxl  # noqa: E402

from bsf_portal import docx_ops as ops  # noqa: E402
from bsf_portal import pentest as PT  # noqa: E402
from bsf_portal import pentest_input as PTI  # noqa: E402
from bsf_portal import technical as T  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.conftest import png_bytes  # noqa: E402

import pathlib

APP = str(pathlib.Path(__file__).resolve().parent.parent / "app.py")


def fresh(timeout=240):
    at = AppTest.from_file(APP, default_timeout=timeout)
    at.run()
    return at


def test_every_page_loads_without_errors():
    at = fresh()
    assert not at.exception
    at.radio(key="report_type").set_value("Grey Box Penetration Testing Report").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Use Case 2: Interactive CR & BRD Analyzer").run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Option A: CR Summarizer", "Option B: Inconsistency & Gap Detector"]


def test_the_risk_assessment_page_has_one_slot_per_document_type():
    at = fresh()
    keys = {u.key for u in at.get("file_uploader")}
    assert {"isra_bq_file", "isra_tq_file"} <= keys             # business and technical questionnaires are separate slots


def _bq_bytes():
    return S.build_synthetic_bq(overrides={"Application Access": "Internet Facing Application",
                                           "Intended users of the application": "Public / Customers"},
                                elements={"Name": ("Yes", "Confidential")})


def _technical_workbook(isra_template_bytes):
    spec = T.extract_spec(docx.Document(io.BytesIO(isra_template_bytes)))
    wb = openpyxl.Workbook()
    ws = wb.active
    for i, c in enumerate(spec.controls, start=1):
        ws.cell(row=i, column=1, value=c.text)
        failing = "certified" in c.text or "Multi Factor" in c.text
        ws.cell(row=i, column=2, value="No" if failing or "insecure" in c.text else "Yes")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_isra_flow_from_uploads_to_download(isra_template_bytes):
    at = fresh()
    at.file_uploader(key="isra_tpl_upload").upload("isra.docx", isra_template_bytes)
    at.file_uploader(key="isra_bq_file").upload("bq.xlsx", _bq_bytes())
    at.file_uploader(key="isra_tq_file").upload("tq.xlsx", _technical_workbook(isra_template_bytes))
    at.run()
    assert not at.exception
    # availability and PCI are asked of neither questionnaire, so the app says so instead of guessing
    assert any("Availability" in e.value for e in at.error)
    # ...and the analyst supplies them
    at.selectbox(key="ov_availability").set_value("Mission Critical")
    at.selectbox(key="ov_pci").set_value("Non-PCI")
    at.radio(key="ov_ad").set_value("No")
    at.run()
    assert not at.exception and not at.error
    button = next(b for b in at.button if b.label.startswith("Generate risk assessment"))
    assert not button.disabled
    button.click()
    at.run()
    assert not at.exception and not at.error
    out = at.session_state["isra_output"]
    d = docx.Document(io.BytesIO(out["data"]))
    titles = [ops.para_text(e) for e in ops.body_children(d) if e.tag == ops.W_P and ops.heading_level(e) == 3]
    assert "Source code is not certified." in titles                # failing control -> finding with approved wording
    assert "MFA is not implemented for customer facing access." in titles


def test_report_cannot_be_generated_before_the_valuation_is_complete(isra_template_bytes):
    at = fresh()
    at.file_uploader(key="isra_tpl_upload").upload("isra.docx", isra_template_bytes)
    at.file_uploader(key="isra_bq_file").upload("bq.xlsx", _bq_bytes())
    at.run()
    button = next(b for b in at.button if b.label.startswith("Generate risk assessment"))
    assert button.disabled                                          # availability / PCI still missing


def test_pentest_flow_builds_only_what_the_tester_supplied(pentest_template_bytes, isra_template_bytes):
    vocab = PT.extract_vocab(docx.Document(io.BytesIO(pentest_template_bytes)))
    wb = openpyxl.load_workbook(io.BytesIO(PTI.findings_sheet_template(vocab)))
    wb["Findings"].append(["Weak password policy", "Four character passwords are accepted.", "Accounts can be guessed.",
                           vocab.owasp[0], "High", "Likely", "Enforce a strong policy.", None, None, "New", "pw.png | Accepted"])
    sheet = io.BytesIO()
    wb.save(sheet)

    at = fresh()
    at.radio(key="report_type").set_value("Grey Box Penetration Testing Report").run()
    at.file_uploader(key="pt_tpl_upload").upload("pt.docx", pentest_template_bytes)
    at.file_uploader(key="pt_isra_tpl_upload").upload("isra.docx", isra_template_bytes)
    at.run()
    at.file_uploader(key="pt_sheet").upload("findings.xlsx", sheet.getvalue())
    at.file_uploader(key="pt_images").upload("pw.png", png_bytes())
    at.run()
    at.text_input(key="pt_app").set_value("Demo Payments Portal")
    at.run()
    assert not at.exception and not at.error
    button = next(b for b in at.button if b.label.startswith("Generate penetration testing"))
    assert not button.disabled
    button.click()
    at.run()
    d = docx.Document(io.BytesIO(at.session_state["pt_output"]["data"]))
    tables = [t for t in d.element.body.iter(ops.W_TBL)
              if ops.tbl_rows(t) and ops.norm(ops.row_texts(ops.tbl_rows(t)[0])[0]) == "vulnerability name"]
    assert len(tables) == 1                                          # exactly the tester's one finding


def test_pentest_generation_is_blocked_without_findings_or_confirmation(pentest_template_bytes, isra_template_bytes):
    at = fresh()
    at.radio(key="report_type").set_value("Grey Box Penetration Testing Report").run()
    at.file_uploader(key="pt_tpl_upload").upload("pt.docx", pentest_template_bytes)
    at.file_uploader(key="pt_isra_tpl_upload").upload("isra.docx", isra_template_bytes)
    at.run()
    at.text_input(key="pt_app").set_value("Demo")
    at.run()
    button = next(b for b in at.button if b.label.startswith("Generate penetration testing"))
    assert button.disabled
    assert any("never invents findings" in e.value for e in at.error)
    at.checkbox(key="pt_none").set_value(True).run()
    button = next(b for b in at.button if b.label.startswith("Generate penetration testing"))
    assert not button.disabled
