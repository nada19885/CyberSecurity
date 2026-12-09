"""Phase 1 tests. Run: python -m pytest -q tests"""

import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

from cisd_report.common.severity import severity
from cisd_report.evidence import Evidence, EvidenceStore
from cisd_report.isra import controls, valuation
from cisd_report.isra.fields import ALL_FIELDS
from cisd_report.parsers import parse_file
from cisd_report.validation import check_answers, confirmed_values

BLANK = Path("/home/claude/in/zip/CISDCRME_High_Level_Risk_Assessment_Questionnaire_ApplicationsName_V1_0.xlsx")
SAMPLE = ROOT / "samples" / "Sample_Questionnaire_Customer_Portal.xlsx"

CROWN = {"app_access": "Internet Facing", "app_nature": ["Financial", "Transactional"], "users_count": 1018,
         "intended_users": ["Public/Customer"], "confidentiality": "Strictly Confidential",
         "integrity": "High Integrity", "bia_rating": "Mission Critical", "card_data": "Yes"}
LOW_INTERNAL = {"app_access": "Internal Application", "app_nature": ["Non-Financial and Non-Transactional"],
                "users_count": 50, "intended_users": ["Employee (Internal)"], "confidentiality": "Internal Use",
                "integrity": "Low Integrity", "bia_rating": "Normal", "card_data": "No",
                "critical_infrastructure": "No"}


# --- Step 9: severity matrix (Appendix 3) -------------------------------------
@pytest.mark.parametrize("impact,likelihood,expected", [
    ("Very High", "Almost Certain", "Very High"),
    ("High", "Likely", "High"),            # 16
    ("High", "Almost Certain", "High"),    # 20: High in the template (the old prompt said Very High)
    ("Moderate", "Moderate", "Medium"),
    ("Low", "Rare", "Low"),                # score 4 -> Low ...
    ("High", "Very Rare", "Very Low"),     # ... but score 4 -> Very Low here: cell lookup, not thresholds
    ("Very Low", "Very Rare", "Very Low"),
])
def test_matrix_cells(impact, likelihood, expected):
    assert severity(impact, likelihood)["severity"] == expected


def test_severity_never_guessed():
    assert severity("High", None)["status"] == "unresolved"
    assert severity("Severe", "Likely")["status"] == "unresolved"
    assert severity("high", " likely ")["severity"] == "High"
    assert severity("High", "Likely")["timeline"] == "1 month"


# --- Step 5: valuation (Appendix 2) -------------------------------------------
def test_template_worked_example_is_27_crown_jewel():
    v = valuation.calculate(CROWN)
    assert v["asset_value"] == 27 and v["level"] == "Crown Jewel" and v["complete"]
    assert [p["rating"] for p in v["parameters"]] == [4, 3, 3, 4, 2, 4, 4, 3]


def test_low_internal_app():
    v = valuation.calculate(LOW_INTERNAL)
    assert v["asset_value"] == 9 and v["level"] == "Low"


def test_missing_parameter_is_pending_not_defaulted():
    v = valuation.calculate({**LOW_INTERNAL, "bia_rating": None})
    assert v["asset_value"] is None and v["level"] == "Pending" and v["missing"] == ["bia_rating"]


def test_crown_jewel_known_even_while_score_incomplete():
    v = valuation.calculate({**CROWN, "bia_rating": None})
    assert v["asset_value"] is None and v["level"] == "Crown Jewel"


def test_users_scale():
    assert valuation.users_rating(1500, external=True) == 3
    assert valuation.users_rating(300, external=False) == 2
    assert valuation.users_rating(300, external=True) == 2
    assert valuation.users_rating(None, external=True) is None


# --- Step 6: control applicability -------------------------------------------
def _status(answers, field_id):
    v = valuation.calculate(answers)
    return next(r for r in controls.evaluate(answers, v) if r["field_id"] == field_id)


def test_arcsight_example_from_the_discussion():
    assert _status({**LOW_INTERNAL, "log_siem": "No"}, "log_siem")["status"] == "NA"
    assert _status({**CROWN, "log_siem": "No"}, "log_siem")["status"] == "Non-Compliant"
    assert _status({**CROWN}, "log_siem")["status"] == "Missing"


def test_pending_criticality_keeps_control_applicable():
    r = _status({**LOW_INTERNAL, "bia_rating": None, "log_guardium": "No"}, "log_guardium")
    assert r["status"] == "Non-Compliant" and not r["applicability_known"]
    # once the analyst supplies the BIA rating the control becomes NA
    assert _status({**LOW_INTERNAL, "log_guardium": "No"}, "log_guardium")["status"] == "NA"


def test_inverted_question_insecure_protocols():
    assert _status({**LOW_INTERNAL, "inf_insecure_protocols": "No"}, "inf_insecure_protocols")["status"] == "Compliant"
    assert _status({**LOW_INTERNAL, "inf_insecure_protocols": "Yes"}, "inf_insecure_protocols")["status"] == "Non-Compliant"


def test_ad_integrated_password_rules_na():
    assert _status({**LOW_INTERNAL, "ad_integrated": "Yes", "ac_password_60d": "No"}, "ac_password_60d")["status"] == "NA"
    assert _status({**LOW_INTERNAL, "ad_integrated": "No", "ac_password_60d": "No"}, "ac_password_60d")["status"] == "Non-Compliant"


def test_missing_answer_is_never_a_finding():
    v = valuation.calculate(CROWN)
    results = controls.evaluate(CROWN, v)
    assert controls.rule_based_findings(results) == []
    assert any(r["field_id"] == "ac_mfa" for r in controls.needs_input(results))


# --- Step 2: Excel parser ------------------------------------------------------
@pytest.mark.skipif(not BLANK.exists(), reason="blank questionnaire not available")
def test_parser_skips_hidden_helper_columns_and_marks_placeholders():
    items = parse_file(BLANK.read_bytes(), "Q.xlsx")
    app = [e for e in items if e.location.startswith("Application Information!")]
    assert not any("!E" in e.location for e in app)                      # hidden option lists not sent
    assert not any("Mission Critical" in e.text for e in app)            # dropdown values not mistaken for answers
    assert any("Application Name | Answer: (not answered)" in e.text for e in app)
    assert all(e.kind == "reference" for e in items if e.location.startswith("Definitions!"))


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample questionnaire not built")
def test_parser_reads_answers_and_options():
    text = "\n".join(e.text for e in parse_file(SAMPLE.read_bytes(), "Q.xlsx"))
    assert "Application Name | Answer: Customer Portal" in text
    assert "Transactional (Application performs transactions) | Column D: Yes" in text


# --- Step 4: checking the LLM's answers -----------------------------------------
def _store():
    s = EvidenceStore()
    s.add(Evidence("#: 1 | Application Information: Application Name | Answer: Customer Portal", "Q.xlsx", "Application Information!A3:C3"))
    s.add(Evidence("The application uses TLS 1.3.", "Architecture.pdf", "page 5"))
    s.add(Evidence("The screenshot shows an OTP verification screen.", "Login.png", "whole image", kind="image_description"))
    s.add(Evidence("The application's BCM BIA rating is High.", "Analyst", "analyst input", kind="analyst_input"))
    s.add(Evidence("Strictly Confidential | Examples include customer personal information", "Q.xlsx", "Data Classification!A6", kind="reference"))
    return s


def test_validation_rules():
    out = check_answers({"fields": [
        {"id": "app_name", "status": "available", "value": "Customer Portal", "evidence_id": "E1", "quote": "Answer: Customer Portal"},
        {"id": "cr_transit", "status": "available", "value": "yes", "evidence_id": "E2", "quote": "uses TLS 1.3"},
        {"id": "cr_rest", "status": "available", "value": "Yes", "evidence_id": "E2", "quote": "data is encrypted with AES-256"},
        {"id": "ac_mfa", "status": "needs_confirmation", "value": "Yes", "evidence_id": "E3", "quote": None},
        {"id": "bia_rating", "status": "available", "value": "High", "evidence_id": "E4", "quote": ""},
        {"id": "confidentiality", "status": "available", "value": "Strictly Confidential", "evidence_id": "E5", "quote": "Strictly Confidential"},
        {"id": "made_up_field", "status": "available", "value": "x", "evidence_id": "E1", "quote": "Customer"},
    ]}, _store(), ALL_FIELDS)
    assert out["app_name"]["status"] == "available"
    assert out["cr_transit"]["value"] == "Yes"                     # normalised to the allowed spelling
    assert out["cr_rest"]["status"] == "missing"                   # fabricated quote -> dropped, unknown
    assert out["ac_mfa"]["status"] == "needs_confirmation"         # image evidence
    assert out["bia_rating"]["status"] == "invalid_value"          # "High" is not a BCM BIA value
    assert out["confidentiality"]["status"] == "needs_confirmation"  # a definition is not an answer
    assert out["ac_maker_checker"]["status"] == "missing"          # not returned -> unknown
    assert out["_unknown_fields"]["ids"] == ["made_up_field"]
    values = confirmed_values(out)
    assert values["app_name"] == "Customer Portal" and values["ac_mfa"] is None and values["cr_rest"] is None


# --- Cases seen in the first real run (OFSAA questionnaire, Qwen3-32B) -----------
def _ofsaa_store():
    s = EvidenceStore()
    s.add(Evidence("BizTalk Middleware Integration | Integration Present?: Yes", "Q.xlsx", "Integrations!A2:B2"))        # E1
    s.add(Evidence("F5 Load Balancer (Prod/DRC) | Integration Present?: Yes", "Q.xlsx", "Integrations!A3:B3"))          # E2
    s.add(Evidence("PAN Data: Cardholder Name, Card Number etc. | Answer (Collected?): No", "Q.xlsx", "Data Elements!A24:C24"))  # E3
    s.add(Evidence("The application's BCM BIA rating is Mission Critical.", "Analyst", "analyst input", kind="analyst_input"))   # E4
    s.add(Evidence("ArcSight SIEM Integration | Integration Present?: Yes", "Q.xlsx", "Integrations!A4:B4"))            # E5
    return s


def test_real_run_cases():
    out = check_answers({"fields": [
        {"id": "bia_rating", "status": "available", "value": "Mission Critical", "evidence_id": "Analyst", "quote": ""},
        {"id": "middleware", "status": "available", "value": ["BizTalk", "ETL"], "evidence_id": "E1",
         "quote": "BizTalk Middleware Integration | Integration Present?: Yes"},
        {"id": "card_data", "status": "available", "value": "No", "evidence_id": "E3", "quote": "PAN Data"},
        {"id": "cr_card_data", "status": "available", "value": "No", "evidence_id": "E3", "quote": "PAN Data"},
        {"id": "log_siem", "status": "available", "value": "Yes", "evidence_id": "E5", "quote": "Integration Present?: Yes"},
    ]}, _ofsaa_store(), ALL_FIELDS)
    assert out["bia_rating"]["status"] == "available" and out["bia_rating"]["evidence_id"] == "E4"  # file name resolved
    assert out["middleware"]["status"] == "needs_confirmation"      # "ETL" is not in the cited row
    assert out["card_data"]["status"] == "available"                # profile answer stays
    assert out["cr_card_data"]["status"] == "needs_confirmation"    # same row reused for a control question
    assert out["log_siem"]["status"] == "needs_confirmation"        # generic quote appears in several rows


# --- Run 3 cases: topic check, derived answers, analyst input --------------------
from cisd_report.isra import derived
from cisd_report.isra.fields import TOPIC_KEYWORDS
from cisd_report.validation import apply_analyst_input


def test_topic_check_catches_related_facts():
    s = EvidenceStore()
    s.add(Evidence("Application Name: F5 Load Balancer (Prod/DRC) | Integration Present?: Yes", "Q.xlsx", "Integrations!A3:B3"))  # E1
    s.add(Evidence("Data Element: Password, Password Hash, PIN | Answer (Collected?): Yes | Classification Level: Strictly Confidential",
                   "Q.xlsx", "Data Elements!A5:C5"))                                                                                # E2
    s.add(Evidence("Application Name: ArcSight SIEM Integration | Integration Present?: Yes", "Q.xlsx", "Integrations!A4:B4"))      # E3
    s.add(Evidence("Home address of the admin team", "Notes.txt", "line 1"))                                                       # E4
    out = check_answers({"fields": [
        {"id": "inf_waf", "status": "available", "value": "Yes", "evidence_id": "E1", "quote": "F5 Load Balancer (Prod/DRC) | Integration Present?: Yes"},
        {"id": "stores_passwords", "status": "available", "value": "Yes", "evidence_id": "E2", "quote": "Password, Password Hash, PIN | Answer (Collected?): Yes"},
        {"id": "log_siem", "status": "available", "value": "Yes", "evidence_id": "E3", "quote": "ArcSight SIEM Integration | Integration Present?: Yes"},
        {"id": "ad_integrated", "status": "available", "value": "Yes", "evidence_id": "E4", "quote": "Home address of the admin team"},
    ]}, s, ALL_FIELDS, TOPIC_KEYWORDS)
    assert out["inf_waf"]["status"] == "needs_confirmation"          # load balancer is not a WAF
    assert out["stores_passwords"]["status"] == "needs_confirmation" # collected is not stored
    assert out["log_siem"]["status"] == "available"                  # on topic: stays
    assert out["ad_integrated"]["status"] == "needs_confirmation"    # "ad" must not match "address"/"admin"


def test_derived_confidentiality_and_pci():
    s = EvidenceStore()
    s.add(Evidence("Data Element: Account Numbers | Answer (Collected?): Yes | Classification Level: Strictly Confidential", "Q", "DE!A3"))
    s.add(Evidence("#: 2 | Data Element: User ID | Answer: Yes | Classification Level: Confidential", "Q", "DE!A4"))
    s.add(Evidence("Data Element: Salary | Answer (Collected?): No | Classification Level: (not answered)", "Q", "DE!A5"))
    s.add(Evidence("Data Element: PAN Data: Cardholder Name, Card Number etc. | Answer (Collected?): No", "Q", "DE!A24"))
    d = derived.derive(s)
    assert d["confidentiality"]["value"] == "Strictly Confidential" and d["confidentiality"]["complete"]
    assert d["card_data"]["value"] == "No"
    checked = {"confidentiality": {"status": "available", "value": "Confidential", "evidence_id": "E2"},
               "card_data": {"status": "missing", "value": None}}
    derived.merge(checked, d)
    assert checked["confidentiality"]["status"] == "conflicting"     # LLM said Confidential, rule says Strictly Confidential
    assert checked["card_data"]["status"] == "available" and checked["card_data"]["value"] == "No"


def test_analyst_input_bypasses_llm():
    checked = {"bia_rating": {"status": "missing", "value": None}, "integrity": {"status": "available", "value": "Low Integrity"}}
    apply_analyst_input(checked, {"bia_rating": "mission critical", "integrity": "High Integrity"}, ALL_FIELDS)
    assert checked["bia_rating"]["status"] == "available" and checked["bia_rating"]["value"] == "Mission Critical"
    assert "replaces extracted value" in " ".join(checked["integrity"]["checks"])
    apply_analyst_input(checked, {"bia_rating": "High"}, ALL_FIELDS)
    assert checked["bia_rating"]["status"] == "invalid_value"
