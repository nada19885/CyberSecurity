"""Phase 2: filling the original ISRA Word template.

Needs the official template; skipped when it is not available.
Set CISD_ISRA_TEMPLATE to its path, or keep it at the default location.
"""

import datetime as dt
import io
import os
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from cisd_report.word import ooxml as X  # noqa: E402

TEMPLATE = Path(os.environ.get("CISD_ISRA_TEMPLATE",
                               "/home/claude/in/zip/TEMPLATE_APPLICATION_Information Security Risk Assessment Report_V0.1.docx"))
pytestmark = pytest.mark.skipif(not TEMPLATE.exists(), reason="ISRA template not available")


@pytest.fixture(scope="module")
def built():
    import demo_report
    from cisd_report import validation
    from cisd_report.evidence import EvidenceStore
    from cisd_report.isra import controls, derived, fields, findings, report, valuation
    from cisd_report.parsers import parse_file
    store = EvidenceStore()
    store.extend(parse_file(demo_report.SAMPLE.read_bytes(), demo_report.SAMPLE.name))
    checked = validation.check_answers(demo_report.simulated_call1(store), store, fields.ALL_FIELDS,
                                       fields.TOPIC_KEYWORDS)
    derived.merge(checked, derived.derive(store))
    validation.apply_analyst_input(checked, demo_report.ANALYST, fields.ALL_FIELDS)
    answers = validation.confirmed_values(checked)
    val = valuation.calculate(answers)
    results = controls.evaluate(answers, val)
    found = findings.build(results, val, answers)
    out = report.build(TEMPLATE.read_bytes(), answers, checked, val, results, found,
                       {"report_date": dt.date(2026, 12, 8), "author": "Analyst"})
    pkg = X.Package(out["docx"])
    return {"out": out, "found": found, "pkg": pkg, "text": X.text(pkg.document.root), "answers": answers}


def test_every_xml_part_is_well_formed(built):
    z = zipfile.ZipFile(io.BytesIO(built["out"]["docx"]))
    for name in z.namelist():
        if name.endswith((".xml", ".rels")):
            ET.fromstring(z.read(name))


def test_untouched_parts_keep_their_original_bytes(built):
    new = zipfile.ZipFile(io.BytesIO(built["out"]["docx"]))
    old = zipfile.ZipFile(TEMPLATE)
    changed = {n for n in new.namelist() if new.read(n) != old.read(n)}
    assert changed <= {"word/document.xml", "word/settings.xml", "word/charts/chart1.xml",
                       "word/embeddings/Microsoft_Excel_Worksheet.xlsx"} | {
        n for n in new.namelist() if n.startswith(("word/header", "word/footer"))}


def test_no_template_placeholder_or_sample_content_left(built):
    t = built["text"]
    assert "<Application Name>" not in t
    for sample in ("Innovative Solutions", "Mustafa Al Ahmad", "Azhar Ali Khan", "SMPP",
                   "Sending Messages through Database", "Retail Banking Group\nApplication Production"):
        assert sample not in t, sample
    assert "Customer Portal" in t


def test_one_detailed_block_per_finding_and_no_sample_findings(built):
    headings = [X.text(p) for p in built["pkg"].document.root.iter(X.w("p")) if X.style(p) == "Heading3"]
    titles = [f["title"] for f in built["found"]]
    for title in titles:
        assert headings.count(title) == 1
    assert "MFA is not implemented for customer facing access." not in headings   # MFA is compliant here


def test_checkboxes_follow_the_answers(built):
    body = built["pkg"].document.root.find(X.w("body"))
    tbl = next(t for t in X.tables(body) if X.text(t).startswith("Application Information"))
    rows = X.rows(tbl)

    def checked(row):
        box = X.checkboxes(rows[row])[0]
        return box.find(f"{X.w('sdtPr')}/{X.w14('checkbox')}/{X.w14('checked')}").get(X.w14("val")) == "1"
    assert checked(13) and not checked(14)          # Public/Customer only
    assert checked(22) and checked(23) and not checked(24)   # Financial + Transactional


def test_draft_and_open_items(built):
    out = built["out"]
    assert out["draft"] is True                      # two People controls left unanswered
    assert any("2.14 Q3" in line for line in out["open_items"]["blocking"])
    assert "DRAFT" in built["text"] and "Open Items" in built["text"]


def test_toc_refreshes_on_open(built):
    settings = built["pkg"].part("word/settings.xml").root
    assert settings.find(X.w("updateFields")).get(X.w("val")) == "true"


def test_replace_across_runs():
    p = ET.fromstring(f'<w:p xmlns:w="{X.W}"><w:r><w:t>Report of &lt;Appli</w:t></w:r>'
                      f'<w:r><w:t>cation Name&gt; app</w:t></w:r></w:p>')
    assert X.replace_in_paragraph(p, "<Application Name>", "OFSAA") == 1
    assert X.text(p) == "Report of OFSAA app"
    assert X.replace_in_paragraph(p, "OFSAA", "OFSAA") == 0      # no endless loop


def test_open_items_list_each_question_once_and_na_controls_do_not_block():
    from cisd_report.isra import report
    checked = {
        "inf_waf": {"status": "needs_confirmation", "value": "Yes", "checks": ["E53 does not mention the topic"]},
        "ac_bsf_user_id": {"status": "needs_confirmation", "value": "Yes", "checks": ["E50 is also used"]},
        "business_owner_group": {"status": "needs_confirmation", "value": "Finance",
                                 "checks": ["differs from business_owner_area ('Retail'): two values"]},
        "business_owner_area": {"status": "needs_confirmation", "value": "Retail",
                                "checks": ["differs from business_owner_group ('Finance'): two values"]},
    }
    results = [{"field_id": "inf_waf", "section": "2.11 Q3", "status": "NA", "answer": None},
               {"field_id": "ac_bsf_user_id", "section": "2.9 Q1", "status": "Missing", "answer": None}]
    items = report.open_items(checked, {"level": "High"}, results, [])
    allitems = items["blocking"] + items["review"]
    assert sum("2.9 Q1" in x for x in allitems) == 1
    assert any("WAF" in x for x in items["review"]) and not any("WAF" in x for x in items["blocking"])
    assert sum("two values" in x for x in allitems) == 1
