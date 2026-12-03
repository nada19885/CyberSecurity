"""Logic behind the review screens: editing answers, analyst decisions on findings, and
recomputing ratings after edits. Pure functions (no Streamlit) so they can be tested."""
from __future__ import annotations

from typing import Optional

from . import controls as C
from . import rules as R
from .docx_ops import norm
from .technical import TechnicalAnswers, TechnicalSpec

# Application questions answered by the business questionnaire / profile are edited in the
# profile panel, not in the technical-answers editor.
PROFILE_DRIVEN = {1, 11, 12, 14, 16, 17, 18, 19, 23}


def technical_editor_rows(spec: TechnicalSpec, answers: TechnicalAnswers) -> list:
    rows = []
    for aq in spec.app_info:
        if aq.number in PROFILE_DRIVEN or aq.options:
            continue
        v = answers.get_app(aq.number)
        rows.append({"Ref": aq.key, "Section": "2.2 Application information", "Question": aq.label,
                     "Answer": v if isinstance(v, str) else "", "Source": answers.source.get(aq.key, "")})
    for c in spec.controls:
        rows.append({"Ref": c.id, "Section": c.section, "Question": c.short, "Answer": answers.controls.get(c.id, "") or "",
                     "Source": answers.source.get(c.id, "")})
    return rows


def answers_from_rows(rows: list, base: TechnicalAnswers) -> TechnicalAnswers:
    """Answers after the analyst's edits: unchanged rows keep their source, changed rows become 'analyst'."""
    out = TechnicalAnswers(dict(base.app_info), dict(base.controls), dict(base.source))
    for row in rows:
        key, value = row["Ref"], (row.get("Answer") or "").strip()
        current = (base.app_info.get(int(key.split(".")[1])) if key.startswith("app_info.") else base.controls.get(key)) or ""
        if isinstance(current, str):
            current = current.strip()
        if value == current:
            continue
        if value:
            out.set(key, value, "analyst")
        else:
            if key.startswith("app_info."):
                out.app_info.pop(int(key.split(".")[1]), None)
            else:
                out.controls.pop(key, None)
            out.source.pop(key, None)
    return out


def apply_finding_edits(findings: list, edits: dict, rules: R.Rules) -> list:
    """Apply the analyst's table edits and recompute each severity from impact x likelihood.

    ``edits`` maps control id -> dict with optional keys: include (bool), risk_area, impact,
    likelihood, new_existing, risk_id, impact_statement, recommendation, description."""
    out = []
    for f in findings:
        e = edits.get(f.control_id, {})
        if e.get("include") is False:
            continue
        g = C.Finding(**{**f.__dict__})
        for key in ("risk_area", "impact", "likelihood", "new_existing", "risk_id"):
            if e.get(key) not in (None, ""):
                setattr(g, key, e[key])
        if e.get("new_existing") == "":
            g.new_existing = ""
        for key in ("description", "impact_statement", "recommendation"):
            if e.get(key):
                setattr(g, key, [l for l in e[key] if l.strip()] if isinstance(e[key], list) else [l for l in str(e[key]).split("\n") if l.strip()])
        g.severity, g.score = R.severity_for(rules, g.impact, g.likelihood)
        g.basis = f.basis if (g.impact, g.likelihood) == (f.impact, f.likelihood) else \
            "Analyst changed impact/likelihood to %s / %s; severity from the template's matrix." % (g.impact, g.likelihood)
        out.append(g)
    out.sort(key=lambda x: -x.score)
    return out


def manual_finding(rules: R.Rules, *, title: str, risk_area: str, impact: str, likelihood: str,
                   description: list, impact_statement: list, recommendation: list,
                   new_existing: str = "", risk_id: str = "") -> C.Finding:
    """A finding the analyst adds by hand (business process, scan result, observation...)."""
    severity, score = R.severity_for(rules, impact, likelihood)
    n = 0
    return C.Finding(control_id="manual", title=title.strip(), risk_area=risk_area, description=[l for l in description if l.strip()],
                     impact_statement=[l for l in impact_statement if l.strip()], recommendation=[l for l in recommendation if l.strip()],
                     impact=impact, likelihood=likelihood, severity=severity, score=score,
                     basis="Added by the analyst; severity from the template's matrix.", from_library=False,
                     new_existing=new_existing, risk_id=risk_id, origin="analyst")


def unique_control_ids(findings: list) -> list:
    """Manual findings share the id 'manual'; give every finding a distinct id so edits map correctly."""
    seen, out = {}, []
    for f in findings:
        if f.control_id == "manual":
            seen["manual"] = seen.get("manual", 0) + 1
            f = C.Finding(**{**f.__dict__, "control_id": "manual.%d" % seen["manual"]})
        out.append(f)
    return out


def review_summary(results: list) -> dict:
    counts = {"Compliant": 0, "Non-Compliant": 0, "NA": 0, "Review": 0}
    for r in results:
        counts[r.validation] = counts.get(r.validation, 0) + 1
    return counts
