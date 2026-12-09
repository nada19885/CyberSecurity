"""Workflow service, CR & BRD checks and the web app routes (fake model, local folder)."""

import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from cisd_report.evidence import Evidence, EvidenceStore  # noqa: E402
from cisd_report.isra.workflow import Assessments  # noqa: E402
from cisd_report.storage import LocalStorage  # noqa: E402
from cisd_report.tool2 import cr_brd  # noqa: E402

SAMPLE = ROOT / "samples" / "Sample_Questionnaire_Customer_Portal.xlsx"


@pytest.fixture()
def wf(tmp_path):
    from run_webapp_locally import fake_model
    return Assessments(LocalStorage(str(tmp_path)), fake_model)


def test_assessment_keeps_analyst_answers_across_re_extraction(wf):
    a = wf.create("Customer Portal", "u1")
    wf.add_file(a["id"], SAMPLE.name, SAMPLE.read_bytes(), "u1")
    wf.extract(a["id"], "u1")
    wf.set_answers(a["id"], {"bia_rating": "Mission Critical", "ac_maker_checker": "No"}, "u1")
    wf.extract(a["id"], "u1")                                   # e.g. after adding a document
    v = wf.view(a["id"])
    bia = next(f for f in v["fields"] if f["id"] == "bia_rating")
    assert bia["status"] == "available" and bia["source"] == "analyst"
    assert any(f["field_id"] == "ac_maker_checker" for f in v["findings"])


def test_undo_answer_and_invalid_answer(wf):
    a = wf.create("x", "u1")
    wf.add_file(a["id"], SAMPLE.name, SAMPLE.read_bytes(), "u1")
    wf.extract(a["id"], "u1")
    wf.set_answers(a["id"], {"bia_rating": "High"}, "u1")       # not an allowed BIA value
    f = next(x for x in wf.view(a["id"])["fields"] if x["id"] == "bia_rating")
    assert f["status"] == "invalid_value"
    wf.set_answers(a["id"], {"bia_rating": None}, "u1")
    f = next(x for x in wf.view(a["id"])["fields"] if x["id"] == "bia_rating")
    assert f["source"] != "analyst"


def test_bad_file_is_reported_not_fatal(wf):
    a = wf.create("x", "u1")
    s = wf.add_file(a["id"], "broken.docx", b"not a zip", "u1")
    assert s["files"][0]["error"]
    with pytest.raises(ValueError):
        wf.add_file(a["id"], "virus.exe", b"x", "u1")


def test_wording_approval_and_audit_trail(wf):
    a = wf.create("x", "u1")
    wf.add_file(a["id"], SAMPLE.name, SAMPLE.read_bytes(), "u1")
    wf.extract(a["id"], "u1")
    wf.set_answers(a["id"], {"ac_maker_checker": "No"}, "u1")
    wf.draft_wording(a["id"], "u1")
    draft = wf.view(a["id"])["drafts"]["ac_maker_checker"]["draft"]
    wf.approve_wording(a["id"], "ac_maker_checker", draft, "u2")
    f = next(x for x in wf.view(a["id"])["findings"] if x["field_id"] == "ac_maker_checker")
    assert f["wording"] == "approved_draft"
    with pytest.raises(ValueError):
        wf.approve_wording(a["id"], "ac_maker_checker", {"title": "only a title"}, "u2")
    actions = [r["action"] for r in wf.audit(a["id"])]
    assert actions[:3] == ["created", "file added", "extracted (LLM Call 1 + verification)"] and "wording approved" in actions
    assert {r["user"] for r in wf.audit(a["id"])} == {"u1", "u2"}


def test_unknown_assessment_id_is_rejected(wf):
    with pytest.raises(KeyError):
        wf.view("../../etc")


def test_cr_points_without_a_real_quote_are_not_shown_as_facts():
    store = EvidenceStore()
    store.add(Evidence("A new API endpoint /api/v2/statements is added.", "cr.docx", "paragraph 1"))
    out = cr_brd.check_cr({"scope": [{"point": "New endpoint", "evidence_id": "E1", "quote": "new API endpoint"}],
                           "security": [{"point": "MFA removed", "evidence_id": "E1", "quote": "MFA is removed"}]},
                          store)
    assert len(out["sections"][0]["points"]) == 1
    assert out["not_verified"][0]["point"] == "MFA removed"


def test_gaps_need_both_quotes_and_get_matrix_severity():
    brd, q = EvidenceStore("B"), EvidenceStore("Q")
    brd.add(Evidence("Statements are stored on a shared folder.", "brd.docx", "paragraph 2"))
    q.add(Evidence("Share folders used? | Answer: No", "q.xlsx", "Tech!A5"))
    out = cr_brd.check_gaps({"gaps": [
        {"type": "contradiction", "brd_id": "B1", "brd_quote": "stored on a shared folder", "q_id": "Q1",
         "q_quote": "Answer: No", "gap": "x", "impact": "High", "likelihood": "Almost Certain"},
        {"type": "contradiction", "brd_id": "B1", "brd_quote": "stored on a shared folder", "q_id": "Q1",
         "q_quote": "invented", "gap": "y", "impact": "High", "likelihood": "Likely"},
        {"type": "not_declared", "brd_id": "B9", "brd_quote": "nothing", "gap": "z", "impact": "Low",
         "likelihood": "Rare"}]}, brd, q)
    assert len(out["gaps"]) == 1 and out["gaps"][0]["severity"] == "High"    # matrix: High x Almost Certain
    assert len(out["rejected"]) == 2


def test_routes_end_to_end(tmp_path):
    from run_webapp_locally import make_app
    client = make_app(str(tmp_path)).test_client()
    a = client.post("/api/assessments", json={"title": "Customer Portal"}).get_json()
    r = client.post(f"/api/assessments/{a['id']}/files",
                    data={"files": (io.BytesIO(SAMPLE.read_bytes()), SAMPLE.name)}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["files"][0]["evidence_items"] > 50
    assert client.post(f"/api/assessments/{a['id']}/answers", json={"answers": {"nope": 1}}).status_code == 404
    assert client.get("/api/assessments/ffffffffffff").status_code == 404
    assert client.post("/api/brd/gaps", data={}).status_code == 400


def test_extraction_runs_two_requests_and_survives_reopening(tmp_path):
    """Call 1 then verification; reopening recomputes the same result from the saved outputs."""
    calls = []

    def model(system, user):
        from run_webapp_locally import fake_model
        calls.append(system.split("\n")[1][:40])
        return fake_model(system, user)
    wf = Assessments(LocalStorage(str(tmp_path)), model)
    a = wf.create("x", "u1")
    wf.add_file(a["id"], SAMPLE.name, SAMPLE.read_bytes(), "u1")
    wf.extract(a["id"], "u1")
    assert len(calls) == 2
    v1 = wf.view(a["id"])
    v2 = Assessments(LocalStorage(str(tmp_path)), None).view(a["id"])       # no model needed to reopen
    assert [f["status"] for f in v1["fields"]] == [f["status"] for f in v2["fields"]]
    assert all(f["status"] != "available" for f in v1["fields"] if f["id"] == "inf_waf")
