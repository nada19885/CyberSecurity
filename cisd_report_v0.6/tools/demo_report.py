"""Fill the ISRA template for the fictional "Customer Portal" sample.

LLM Call 1 is simulated (tools/demo_pipeline.py); the analyst's answers are
typed below as they would come from the review screen.

    python tools/demo_report.py <template.docx> [output.docx]
"""

import datetime as dt
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
warnings.filterwarnings("ignore")

from demo_pipeline import simulated_call1  # noqa: E402

from cisd_report import validation  # noqa: E402
from cisd_report.evidence import EvidenceStore  # noqa: E402
from cisd_report.isra import controls, extraction, findings, report, valuation, verify  # noqa: E402
from cisd_report.parsers import parse_file  # noqa: E402

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "Sample_Questionnaire_Customer_Portal.xlsx"

# What the analyst typed / confirmed on the review screen.
ANALYST = {
    "app_name": "Customer Portal",
    "integrity": "High Integrity",
    "access_interfaces": "Web browser (HTTPS)",
    "building_approach": "In-house development",
    "bia_rating": "Mission Critical",
    "confidentiality": "Strictly Confidential",
    "ad_integrated": "No",
    "server_admin": "Faisal Al-Otaibi",
    "db_admin": "Nora Al-Shehri",
    "web_server": "Apache Tomcat 9.0",
    "middleware": "BizTalk",
    "access_management": "Business owner",
    "ac_bsf_user_id": "No", "ac_mfa": "Yes", "ac_password_60d": "No", "ac_new_user_14d": "Yes",
    "ac_inactive_90d": "Yes", "ac_profiles_documented": "No", "ac_rbac": "Yes", "ac_role_count": "6",
    "ac_maker_checker": "Yes",
    "cr_transit": "Yes", "cr_rest": "Yes", "stores_passwords": "Yes", "cr_passwords": "Yes",
    "stores_otp": "No",
    "inf_3tier": "Yes", "inf_insecure_protocols": "No", "inf_waf": "Yes", "inf_share_folders": "No",
    "scr_certified": "No",
    "log_siem": "Yes", "log_guardium": "Yes",
    "ppl_training": "Yes",
    # ppl_tech_accounts and ppl_backup_resource left unanswered on purpose -> DRAFT + Open Items
}


def outputs_for(store):
    """Simulated model outputs: Call 1 from demo_pipeline, verification "yes" for every answer."""
    call1 = simulated_call1(store)
    ids = verify.build(extraction._checked(store, call1), store)["ids"]
    return {"call1": call1, "verification": {"ids": ids, "results": [{"id": i, "verdict": "yes"} for i in ids]}}


def main(template, out):
    store = EvidenceStore()
    store.extend(parse_file(SAMPLE.read_bytes(), SAMPLE.name))
    checked = extraction.assemble(store, outputs_for(store), ANALYST)
    answers = validation.confirmed_values(checked)
    val = valuation.calculate(answers)
    results = controls.evaluate(answers, val)
    found = findings.build(results, val, answers)
    result = report.build(Path(template).read_bytes(), answers, checked, val, results, found, {
        "report_date": dt.date(2026, 12, 8), "author": "CISD Analyst", "cisd_member": "CISD Analyst",
        "source_files": [SAMPLE.name]})
    Path(out).write_bytes(result["docx"])
    print("valuation:", val["asset_value"], val["level"])
    print("findings:", [(f["number"], f["title"], f["severity"]) for f in found])
    print("draft:", result["draft"])
    for k, v in result["open_items"].items():
        print(f"{k}: {len(v)}")
        for line in v:
            print("   -", line)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "ISRA_Report_Customer_Portal.docx")
