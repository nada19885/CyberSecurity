import pytest

from bsf_portal import controls as C
from bsf_portal import rules as R
from bsf_portal import technical as T
from bsf_portal import workflow as W
from tests import synthetic as S
from tests.test_profile_controls import SPEC


@pytest.fixture(scope="module")
def rules():
    return R.extract_rules(S.save_bytes(S.build_synthetic_isra()))


def finding(rules, impact="High", likelihood="Likely", cid="access_control.2", title="T"):
    sev, score = R.severity_for(rules, impact, likelihood)
    return C.Finding(cid, title, "Access Control", ["d"], ["i"], ["r"], impact, likelihood, sev, score, "basis", False)


def test_editor_rows_exclude_profile_driven_questions_and_show_sources():
    base = T.TechnicalAnswers()
    base.set("app_info.4", "https://x.test", "Sheet!B4")
    rows = W.technical_editor_rows(SPEC, base)
    refs = [r["Ref"] for r in rows]
    assert "app_info.4" in refs and "app_info.19" not in refs and "app_info.11" not in refs
    assert len([r for r in refs if not r.startswith("app_info.")]) == len(SPEC.controls)
    assert next(r for r in rows if r["Ref"] == "app_info.4")["Source"] == "Sheet!B4"


def test_edits_become_analyst_answers_and_unchanged_rows_keep_their_source():
    base = T.TechnicalAnswers()
    base.set("access_control.1", "No", "Sheet!C3")
    base.set("access_control.2", "Yes", "Sheet!C4")
    rows = W.technical_editor_rows(SPEC, base)
    for r in rows:
        if r["Ref"] == "access_control.1":
            r["Answer"] = "Yes"            # changed
        if r["Ref"] == "access_control.3":
            r["Answer"] = "No"             # newly answered
        if r["Ref"] == "access_control.2":
            r["Answer"] = ""               # cleared
    out = W.answers_from_rows(rows, base)
    assert out.controls["access_control.1"] == "Yes" and out.source["access_control.1"] == "analyst"
    assert out.controls["access_control.3"] == "No" and out.source["access_control.3"] == "analyst"
    assert "access_control.2" not in out.controls
    assert base.controls["access_control.1"] == "No"          # base untouched


def test_unedited_rows_change_nothing():
    base = T.TechnicalAnswers()
    base.set("access_control.1", "No", "Sheet!C3")
    out = W.answers_from_rows(W.technical_editor_rows(SPEC, base), base)
    assert out.controls == base.controls and out.source == base.source


def test_finding_edits_recompute_severity_from_the_matrix(rules):
    f = finding(rules)
    (g,) = W.apply_finding_edits([f], {f.control_id: {"impact": "Low", "likelihood": "Rare", "new_existing": "Existing", "risk_id": "R01-002"}}, rules)
    assert (g.impact, g.likelihood) == ("Low", "Rare") and (g.severity, g.score) == R.severity_for(rules, "Low", "Rare")
    assert g.new_existing == "Existing" and g.risk_id == "R01-002" and "Analyst changed" in g.basis
    assert f.impact == "High"                                  # original untouched


def test_excluded_findings_are_dropped_and_order_follows_severity(rules):
    a = finding(rules, "Low", "Rare", "access_control.1", "low one")
    b = finding(rules, "Very High", "Almost Certain", "access_control.2", "top one")
    c = finding(rules, "Moderate", "Likely", "access_control.3", "dropped")
    out = W.apply_finding_edits([a, b, c], {"access_control.3": {"include": False}}, rules)
    assert [f.title for f in out] == ["top one", "low one"]


def test_manual_findings_are_rated_by_the_matrix_and_marked_as_analyst_work(rules):
    f = W.manual_finding(rules, title="Backup restore never tested", risk_area="Infrastructure Security", impact="High",
                         likelihood="Moderate", description=["x"], impact_statement=["y"], recommendation=["z"])
    assert f.origin == "analyst" and (f.severity, f.score) == R.severity_for(rules, "High", "Moderate")
    ids = [x.control_id for x in W.unique_control_ids([f, f])]
    assert ids == ["manual.1", "manual.2"]


def test_review_summary_counts(rules):
    from tests.test_profile_controls import profile, answers
    results, _, _ = C.generate_findings(SPEC, answers(), profile(rules), rules)
    counts = W.review_summary(results)
    assert sum(counts.values()) == len(SPEC.controls)


def test_validation_overrides_replace_the_verdict_and_can_raise_a_finding(rules):
    from tests.test_profile_controls import profile
    p = profile(rules)
    ta = T.TechnicalAnswers()
    cid = next(c.id for c in SPEC.controls if "defined and documented" in c.text)
    ta.set(cid, "Maybe", "test")                                # unclear answer -> Review
    results, findings, _ = C.generate_findings(SPEC, ta, p, rules)
    assert next(r for r in results if r.question.id == cid).validation == "Review" and findings == []
    results, findings, _ = C.generate_findings(SPEC, ta, p, rules, validation_overrides={cid: "Non-Compliant"})
    res = next(r for r in results if r.question.id == cid)
    assert res.validation == "Non-Compliant" and "analyst decision" in res.reason
    assert any(f.control_id == cid for f in findings)
    _, findings, _ = C.generate_findings(SPEC, ta, p, rules, validation_overrides={cid: "Compliant"})
    assert findings == []
