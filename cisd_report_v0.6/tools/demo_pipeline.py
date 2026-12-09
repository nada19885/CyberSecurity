"""End-to-end demo of steps 2-6 and 9 on the fictional sample questionnaire.

LLM Call 1 is SIMULATED here (no Dataiku access): SIMULATED_CALL1 is what a
correct model answer looks like for this evidence, plus two deliberate errors
(a fabricated quote and an invalid value) to show that step 4 catches them.

    python tools/demo_pipeline.py samples/Sample_Questionnaire_Customer_Portal.xlsx
"""

import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings("ignore")

from cisd_report.common.severity import severity
from cisd_report.evidence import Evidence, EvidenceStore
from cisd_report.isra import controls, fields, prompts, valuation
from cisd_report.isra.findings_catalog import CATALOG
from cisd_report.parsers import parse_file
from cisd_report.validation import check_answers, confirmed_values


def find(store, needle):
    return next(e for e in store if needle in e.text)


def simulated_call1(store):
    """What LLM Call 1 should return for the sample (built from real evidence IDs)."""
    def a(fid, needle, value, quote, status="available"):
        e = find(store, needle)
        return {"id": fid, "status": status, "value": value, "evidence_id": e.id, "quote": quote}
    rows = [
        a("app_name", "B3: Application Name | C3: Customer Portal", "Customer Portal", "B3: Application Name | C3: Customer Portal"),
        a("app_description", "B4: Introduction to the Application", "Customer Portal is the internet banking web application used by retail customers to view accounts and make transfers.",
          "internet banking web application used by retail customers"),
        a("business_owner_group", "B10: Business Owner Group Name", "Retail Banking Group", "B10: Business Owner Group Name | C10: Retail Banking Group"),
        a("intended_users", "B13: Intended users of the application", ["Public/Customer"], "B13: Intended users of the application | C13: Public / Customers"),
        a("app_access", "B15: Application Access", "Internet Facing", "B15: Application Access | C15: Internet Facing Application"),
        a("app_nature", "C17: Transactional (Application performs", ["Financial", "Transactional"],
          "C17: Transactional (Application performs transactions) | D17: Yes"),
        a("users_count", "B12: No. of users", 1500, "B12: No. of users in the application (in Number) | C12: 1500"),
        a("integrity", "HIGH level of integrity", "High Integrity", "i.e Tadawul)? | C21: Yes"),
        a("card_data", "PAN Data", "No", "B24: PAN Data: Cardholder Name, Service Code, Issue Date, Expiration Date, Card Number etc. | C24: No"),
        a("confidentiality", "B3: Account Numbers | C3: Yes", "Strictly Confidential",
          "B3: Account Numbers | C3: Yes | D3: Strictly Confidential", status="needs_confirmation"),
        a("ad_integrated", "integrated with Active Directory", "No", "integrated with Active Directory for staff admin users",
          status="needs_confirmation"),
        a("business_owner", "B7: Business Owner | C7", "Sara Al-Qahtani", "B7: Business Owner | C7: Sara Al-Qahtani"),
        a("technical_owner", "B9: Technical Owner", "Omar Al-Harbi", "B9: Technical Owner | C9: Omar Al-Harbi"),
        # Deliberate error 1: a quote that is not in the evidence (the model "remembered" MFA).
        a("ac_mfa", "Technical Application Information", "Yes", "MFA via SMS OTP is enforced for all customers"),
        # Deliberate error 2: analyst typed a value that is not a BCM BIA rating.
    ]
    if any("BCM BIA" in e.text for e in store):
        rows.append({"id": "bia_rating", "status": "available", "value": "High",
                     "evidence_id": find(store, "BCM BIA").id, "quote": ""})
    return {"fields": rows}


def main(path):
    store = EvidenceStore()
    store.extend(parse_file(Path(path).read_bytes(), Path(path).name))                       # Step 2
    store.add(Evidence("The application's BCM BIA rating is High.", "Analyst", "analyst input",
                       kind="analyst_input", method="manual"))
    call1 = prompts.build_call1(store)                                                       # Step 3 prompt
    print(f"STEP 2  evidence items: {len(store)}")
    print(f"STEP 3  Call 1 prompt ~{prompts.approx_tokens(call1['system'] + call1['user'])} tokens "
          f"({len(fields.ALL_FIELDS)} fields)  [LLM simulated]")

    checked = check_answers(simulated_call1(store), store, fields.ALL_FIELDS)                 # Step 4
    counts = {}
    for fid, r in checked.items():
        if not fid.startswith("_"):
            counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(f"STEP 4  statuses: {counts}")
    for fid in ("ac_mfa", "bia_rating", "confidentiality", "ad_integrated"):
        r = checked[fid]
        print(f"        {fid:16} -> {r['status']:18} {r['note'] or '; '.join(r['checks'])}")

    # Step 7 (analyst): confirms the two needs_confirmation items and fixes the BIA value.
    answers = confirmed_values(checked)
    answers.update({"confidentiality": "Strictly Confidential", "ad_integrated": "No", "bia_rating": "Mission Critical"})

    val = valuation.calculate(answers)                                                        # Step 5
    print(f"STEP 5  asset value {val['asset_value']} -> {val['level']}  ({'; '.join(val['level_basis'])})")
    for p in val["parameters"]:
        print(f"        {p['parameter']:36} {str(p['value']):28} {p['rating']}")

    results = controls.evaluate(answers, val)                                                 # Step 6
    by = {}
    for r in results:
        by.setdefault(r["status"], []).append(r["field_id"])
    print("STEP 6  controls: " + ", ".join(f"{k} {len(v)}" for k, v in by.items()))
    print(f"        NA: {by.get('NA', [])}")
    print(f"        Missing (ask analyst): {len(by.get('Missing', []))} controls")

    # Suppose the analyst then answers a few controls:
    answers.update({"ac_mfa": "Yes", "ac_password_60d": "No", "scr_certified": "No", "log_siem": "Yes",
                    "access_management": "Business owner", "inf_insecure_protocols": "No"})
    results = controls.evaluate(answers, val)
    findings = controls.rule_based_findings(results)
    print("STEP 8  rule-based findings (must appear in the report):")
    for f in findings:
        title = CATALOG.get(f["finding_key"] or "", {}).get("title", f"{f['section']} non-compliant (no CISD standard wording)")
        sev = severity("High", "Likely")                                                      # Step 9 (ratings proposed later by Call 2 / analyst)
        print(f"        {f['section']:8} {title:70} e.g. High x Likely -> {sev['severity']} ({sev['timeline']})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples/Sample_Questionnaire_Customer_Portal.xlsx")
