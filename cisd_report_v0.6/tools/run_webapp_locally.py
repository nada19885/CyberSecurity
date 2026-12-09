"""Run the web app outside Dataiku, for development and screenshots.

    python tools/run_webapp_locally.py [port]

Same page (webapp/body.html + style.css + app.js) and the same routes
(cisd_report.webapp_api) as in Dataiku, with a local folder instead of a
Managed Folder and a stand-in model that answers from the sample data.
"""

import json
import re
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
warnings.filterwarnings("ignore")

from flask import Flask  # noqa: E402

from cisd_report.evidence import EvidenceStore  # noqa: E402
from cisd_report.isra.workflow import Assessments  # noqa: E402
from cisd_report.parsers import parse_file  # noqa: E402
from cisd_report.storage import LocalStorage  # noqa: E402
from cisd_report.webapp_api import register  # noqa: E402

TEMPLATE = Path("/home/claude/in/zip/TEMPLATE_APPLICATION_Information Security Risk Assessment Report_V0.1.docx")


def fake_model(system: str, user: str) -> str:
    """Stand-in for the LLM Mesh, keyed on the prompt."""
    if "fill the fields of a BSF CISD risk assessment template" in system:
        from demo_pipeline import simulated_call1
        sample = ROOT / "samples" / "Sample_Questionnaire_Customer_Portal.xlsx"
        store = EvidenceStore()
        store.extend(parse_file(sample.read_bytes(), sample.name))
        return json.dumps(simulated_call1(store))
    if "You check answers extracted" in system:
        ids = re.findall(r'"id": "([a-z_0-9]+)"', user)
        # stand-in: a load balancer is not a WAF, everything else confirmed
        return json.dumps({"results": [{"id": i, "verdict": "partly" if i == "inf_waf" else "yes",
                                        "reason": "stand-in verifier"} for i in ids]})
    if "write findings" in system:
        ids = re.findall(r'"id": "([a-z_0-9]+)"', user.split("FINDINGS TO WRITE:")[-1])
        return json.dumps({"findings": [{
            "id": i, "title": f"{i.replace('_', ' ').capitalize()} is not in place",
            "risk_description": "The confirmed answer shows the control is not implemented for the application.",
            "impact_statement": "Without the control, unauthorised or erroneous changes may go undetected.",
            "recommendation": "Implement the control for the application.\nKeep evidence of its operation."}
            for i in ids]})
    if "Change Request" in system:
        first = re.search(r"\[(E\d+) \|[^\]]*\] (.{20,80}?)(?:\n|$)", user)
        eid, text = (first.group(1), first.group(2)) if first else ("E1", "")
        return json.dumps({"scope": [{"point": "Scope as stated in the CR.", "evidence_id": eid, "quote": text}],
                           "security": [{"point": "An invented point.", "evidence_id": eid, "quote": "not in the doc"}],
                           "summary": []})
    if "Business Requirements Document" in system:
        b = re.search(r"\[(B\d+) \|[^\]]*\] (.{20,70}?)(?:\n|$)", user)
        q = re.search(r"\[(Q\d+) \|[^\]]*\] (.{20,70}?)(?:\n|$)", user)
        return json.dumps({"gaps": [
            {"type": "contradiction", "brd_id": b.group(1), "brd_quote": b.group(2), "q_id": q.group(1),
             "q_quote": q.group(2), "gap": "The BRD and the questionnaire describe this differently.",
             "impact": "High", "likelihood": "Likely"},
            {"type": "not_declared", "brd_id": b.group(1), "brd_quote": b.group(2), "gap": "Not declared.",
             "impact": "Moderate", "likelihood": "Moderate"},
            {"type": "contradiction", "brd_id": "B1", "brd_quote": "made up", "q_id": "Q1", "q_quote": "x",
             "gap": "An invented gap.", "impact": "High", "likelihood": "Likely"}]})
    return json.dumps({})


def page() -> str:
    w = ROOT / "webapp"
    return ("<!doctype html><html><head><meta charset='utf-8'><title>BSF Cybersecurity Portal</title><style>"
            + (w / "style.css").read_text() + "</style></head><body>" + (w / "body.html").read_text()
            + "<script>" + (w / "app.js").read_text() + "</script></body></html>")


def make_app(data_dir: str = "/tmp/cisd_webapp", complete=fake_model) -> Flask:
    app = Flask(__name__)
    app.add_url_rule("/", "index", page)
    wf = Assessments(LocalStorage(data_dir), complete, lambda: TEMPLATE.read_bytes())
    register(app, wf, lambda: "analyst.local", complete=complete, logo=lambda: None,
             track=lambda *a, **k: None)
    return app


if __name__ == "__main__":
    make_app().run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765, threaded=True)
