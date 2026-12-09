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

import os
BLANK = Path(os.environ.get("CISD_BLANK_QUESTIONNAIRE", ROOT / "samples" / "blank_questionnaire.xlsx"))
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


# --- Step 2: Excel parser (real files; synthetic cases are in test_extraction.py) ----
@pytest.mark.skipif(not BLANK.exists(), reason="blank questionnaire not available (set CISD_BLANK_QUESTIONNAIRE)")
def test_blank_questionnaire_hidden_helpers_and_preset_text():
    items = parse_file(BLANK.read_bytes(), "Q.xlsx")
    app = [e for e in items if e.location.startswith("Application Information!")]
    assert not any("!E" in e.location or " E1:" in e.text for e in app)   # hidden option lists not shown as cells
    name = next(e for e in app if "B3: Application Name" in e.text)
    assert name.meta.get("preset_values")                                 # "To be filled" is the form's own text
    access = next(e for e in app if "Application Access" in e.text)
    assert any("dropdown with options" in n for n in access.meta["notes"])
    assert "Internal Application" not in access.text                      # options are a fact, not quotable text


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample questionnaire not built")
def test_parser_reads_answers_with_cell_addresses():
    text = "\n".join(e.text for e in parse_file(SAMPLE.read_bytes(), "Q.xlsx"))
    assert "B3: Application Name | C3: Customer Portal" in text
    assert "C17: Transactional (Application performs transactions) | D17: Yes" in text
    assert "B16: Nature of Application | C17:" in text                    # label merged down repeats on each row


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
    # cr_card_data answered from the same "PAN Data" row is now judged by the independent verifier
    assert out["log_siem"]["status"] == "needs_confirmation"        # generic quote appears in several rows


# --- General checks: verifier, data elements, conflicts, analyst input -------------
from cisd_report.isra import derived, verify
from cisd_report.validation import apply_analyst_input


def test_verifier_lowers_related_facts_whatever_the_wording():
    s = EvidenceStore()
    s.add(Evidence("Load-balancing appliance in front of the portal | In place: Yes", "notes.docx", "p1"))   # E1
    s.add(Evidence("SIEM forwarding enabled | Yes", "notes.docx", "p2"))                                    # E2
    checked = check_answers({"fields": [
        {"id": "inf_waf", "status": "found", "candidates": [{"value": "Yes", "evidence_id": "E1", "quote": "Load-balancing appliance"}]},
        {"id": "log_siem", "status": "found", "candidates": [{"value": "Yes", "evidence_id": "E2", "quote": "SIEM forwarding enabled | Yes"}]},
    ]}, s, ALL_FIELDS)
    asked = verify.build(checked, s)
    assert set(asked["ids"]) == {"inf_waf", "log_siem"}
    verify.apply(checked, {"ids": asked["ids"], "results": [
        {"id": "inf_waf", "verdict": "partly", "reason": "a load balancer is not a WAF"},
        {"id": "log_siem", "verdict": "yes"}]})
    assert checked["inf_waf"]["status"] == "needs_confirmation" and "not a WAF" in " ".join(checked["inf_waf"]["checks"])
    assert checked["log_siem"]["status"] == "available"


def test_unverified_answers_never_count_as_confirmed():
    s = EvidenceStore()
    s.add(Evidence("MFA | Yes", "q.xlsx", "A1"))
    raw = {"fields": [{"id": "ac_mfa", "status": "found", "candidates": [{"value": "Yes", "evidence_id": "E1", "quote": "MFA | Yes"}]}]}
    c1 = verify.apply(check_answers(raw, s, ALL_FIELDS), None)                       # verification not run
    assert c1["ac_mfa"]["status"] == "needs_confirmation"
    c2 = verify.apply(check_answers(raw, s, ALL_FIELDS), {"ids": ["ac_mfa"], "results": []})   # verifier skipped it
    assert c2["ac_mfa"]["status"] == "needs_confirmation"


def test_documents_that_disagree_are_flagged_for_any_field():
    s = EvidenceStore()
    s.add(Evidence("Users of the portal: 1500", "a.xlsx", "A1"))
    s.add(Evidence("Registered customers | 1,800", "b.docx", "t1"))
    s.add(Evidence("Web server: Apache Tomcat 9", "b.docx", "t2"))
    out = check_answers({"fields": [
        {"id": "users_count", "status": "found", "candidates": [
            {"value": "1500", "evidence_id": "E1", "quote": "Users of the portal: 1500"},
            {"value": "1800", "evidence_id": "E2", "quote": "Registered customers | 1,800"}]},
        {"id": "web_server", "status": "found", "candidates": [
            {"value": "Apache Tomcat 9", "evidence_id": "E3", "quote": "Apache Tomcat 9"},
            {"value": "Apache Tomcat 9", "evidence_id": "E3", "quote": "Web server: Apache Tomcat 9"}]},
    ]}, s, ALL_FIELDS)
    assert out["users_count"]["status"] == "conflicting"
    assert {c["value"] for c in out["users_count"]["candidates"]} == {1500, 1800}
    assert out["web_server"]["status"] == "available"                 # agreeing statements are not a conflict


def test_answer_built_from_two_items_is_checked_against_both():
    s = EvidenceStore()
    s.add(Evidence("Introduction | The portal lets customers view accounts.", "q.xlsx", "A4"))
    s.add(Evidence("Business objective | Self-service transfers.", "q.xlsx", "A5"))
    value = "The portal lets customers view accounts. Self-service transfers."
    out = check_answers({"fields": [{"id": "app_description", "status": "found", "candidates": [
        {"value": value, "evidence_id": "E1", "quote": "The portal lets customers view accounts."},
        {"value": value, "evidence_id": "E2", "quote": "Self-service transfers."}]}]}, s, ALL_FIELDS)
    assert out["app_description"]["status"] == "available"


def test_data_elements_in_any_layout_give_confidentiality_and_card_data():
    s = EvidenceStore()
    s.add(Evidence("We keep the account number (strictly confidential) and the customer email (confidential).", "brd.docx", "p3"))
    s.add(Evidence("Card numbers are not processed by the application.", "brd.docx", "p4"))
    call1 = {"data_elements": [
        {"element": "Account number", "collected": "Yes", "classification": "Strictly Confidential", "card_data": False,
         "evidence_id": "E1", "quote": "account number (strictly confidential)"},
        {"element": "Email", "collected": "Yes", "classification": "Confidential", "card_data": False,
         "evidence_id": "E1", "quote": "customer email (confidential)"},
        {"element": "Card number", "collected": "No", "classification": None, "card_data": True,
         "evidence_id": "E2", "quote": "Card numbers are not processed"},
        {"element": "Salary", "collected": "Yes", "classification": "Confidential", "card_data": False,
         "evidence_id": "E2", "quote": "invented quote"}]}                    # quote not found: ignored
    d = derived.derive(call1, s)
    assert d["confidentiality"]["value"] == "Strictly Confidential" and d["confidentiality"]["complete"]
    assert d["card_data"]["value"] == "No"
    checked = {"confidentiality": {"status": "available", "value": "Confidential", "evidence_id": "E1"},
               "card_data": {"status": "missing", "value": None}}
    derived.merge(checked, d)
    assert checked["confidentiality"]["status"] == "conflicting"
    assert checked["card_data"]["status"] == "available" and checked["card_data"]["value"] == "No"


def test_analyst_input_bypasses_llm():
    checked = {"bia_rating": {"status": "missing", "value": None}, "integrity": {"status": "available", "value": "Low Integrity"}}
    apply_analyst_input(checked, {"bia_rating": "mission critical", "integrity": "High Integrity"}, ALL_FIELDS)
    assert checked["bia_rating"]["status"] == "available" and checked["bia_rating"]["value"] == "Mission Critical"
    assert "replaces extracted value" in " ".join(checked["integrity"]["checks"])
    apply_analyst_input(checked, {"bia_rating": "High"}, ALL_FIELDS)
    assert checked["bia_rating"]["status"] == "invalid_value"
