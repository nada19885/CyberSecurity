"""LLM Call 2: finding wording. The model is replaced by a fake `complete`."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cisd_report.evidence import Evidence, EvidenceStore  # noqa: E402
from cisd_report.isra import call2, controls, findings, valuation  # noqa: E402

ANSWERS = {"app_name": "OFSAA", "app_access": "Internal Application", "app_nature": ["Financial"],
           "users_count": 64, "intended_users": ["Employee (Internal)"], "confidentiality": "Strictly Confidential",
           "integrity": "High Integrity", "bia_rating": "Mission Critical", "card_data": "No",
           "ad_integrated": "Yes",
           "ac_maker_checker": "No",                 # no standard wording -> sent to Call 2
           "scr_certified": "No"}                    # standard wording -> NOT sent


def setup():
    store = EvidenceStore()
    store.add(Evidence("Maker/Checker | Answer: No, single user approves", "q.xlsx", "Tech!A9"))
    val = valuation.calculate(ANSWERS)
    results = controls.evaluate(ANSWERS, val)
    found = findings.build(results, val, ANSWERS)
    checked = {"ac_maker_checker": {"status": "available", "value": "No", "evidence_id": "E1"},
               "scr_certified": {"status": "available", "value": "No", "evidence_id": "analyst"}}
    return store, val, found, checked


GOOD = {"id": "ac_maker_checker", "title": "Maker-Checker is not implemented",
        "risk_description": "A single user can create and approve transactions in the application.",
        "impact_statement": "Without a second approver, erroneous or fraudulent changes may go undetected.",
        "recommendation": "Implement Maker-Checker for critical business functions.\nRestrict approval rights to a separate role."}


def fake(rows):
    return lambda system, user: json.dumps({"findings": rows})


def test_only_findings_without_standard_wording_are_sent():
    store, val, found, checked = setup()
    prompt = call2.build_prompt(found, checked, store, ANSWERS, val)
    assert list(prompt["facts"]) == ["ac_maker_checker"]
    assert "single user approves" in prompt["facts"]["ac_maker_checker"]
    assert "Source code is not certified." in prompt["user"]            # standard text used as style example


def test_clean_draft_passes_and_title_gets_full_stop():
    store, val, found, checked = setup()
    out = call2.run(found, checked, store, ANSWERS, val, complete=fake([GOOD]))
    assert out["ac_maker_checker"]["status"] == "draft"
    assert out["ac_maker_checker"]["draft"]["title"].endswith(".")


def test_invented_finding_is_dropped_and_skipped_finding_keeps_placeholder():
    store, val, found, checked = setup()
    out = call2.run(found, checked, store, ANSWERS, val,
                    complete=fake([{**GOOD, "id": "inf_waf"}]))
    assert out["ac_maker_checker"]["status"] == "not_drafted"
    assert out["_dropped"]["ids"] == ["inf_waf"]


def test_policy_reference_invented_number_and_product_need_review():
    store, val, found, checked = setup()
    bad = {**GOOD, "impact_statement": "This violates the SAMA Cyber Security Framework.",
           "recommendation": "Review approvals every 90 days using CyberArk."}
    out = call2.run(found, checked, store, ANSWERS, val, complete=fake([bad]))
    r = out["ac_maker_checker"]
    assert r["status"] == "needs_review"
    text = " ".join(r["checks"])
    assert "SAMA" in text and "90" in text and "CyberArk" in text


def test_missing_part_needs_review():
    store, val, found, checked = setup()
    out = call2.run(found, checked, store, ANSWERS, val,
                    complete=fake([{**GOOD, "recommendation": ""}]))
    assert out["ac_maker_checker"]["status"] == "needs_review"


def test_nothing_reaches_the_report_without_approval():
    store, val, found, checked = setup()
    drafts = call2.run(found, checked, store, ANSWERS, val, complete=fake([GOOD]))
    results = controls.evaluate(ANSWERS, val)
    not_approved = findings.build(results, val, ANSWERS, call2.to_overrides(drafts, approved=[]))
    f = next(x for x in not_approved if x["field_id"] == "ac_maker_checker")
    assert f["wording"] == "placeholder" and f["impact_statement"].startswith("<To be completed")
    approved = findings.build(results, val, ANSWERS, call2.to_overrides(
        drafts, approved=["ac_maker_checker"], edits={"ac_maker_checker": {"title": "Maker-Checker is missing."}}))
    f = next(x for x in approved if x["field_id"] == "ac_maker_checker")
    assert f["wording"] == "approved_draft" and f["title"] == "Maker-Checker is missing."
    assert f["standard_wording"] is True


def test_no_request_when_every_finding_has_standard_wording():
    store, val, _, checked = setup()
    answers = {**ANSWERS, "ac_maker_checker": "Yes"}
    found = findings.build(controls.evaluate(answers, val), val, answers)

    def boom(system, user):
        raise AssertionError("model should not be called")
    assert call2.run(found, checked, store, answers, val, complete=boom) == {}


def test_call1_guidance_is_not_sent_as_a_fact():
    store, val, _, checked = setup()
    answers = {**ANSWERS, "cr_rest": "No"}
    found = findings.build(controls.evaluate(answers, val), val, answers)
    prompt = call2.build_prompt(found, {**checked, "cr_rest": {"status": "available", "value": "No",
                                                               "evidence_id": "analyst"}}, store, answers, val)
    assert "TLS or HTTPS" not in prompt["facts"]["cr_rest"]
    assert "encrypted at rest" in prompt["facts"]["cr_rest"]
