"""Step 8-9: turn non-compliant controls into report findings.

Only RULE-BASED findings are produced here: a control that applies to this
application and whose CONFIRMED answer is not the compliant one. Missing
answers never produce a finding (missing = unknown).

Wording: the template's five sample findings (findings_catalog) are used when
the control has one. Otherwise the finding gets a plain title built from the
question, and its texts are left for the analyst (later: LLM Call 2 drafts
them from the evidence). Such findings are flagged "no CISD standard wording".

Impact and likelihood: CISD has not given selection rules yet, so the agreed
ASSUMPTIONS below propose them; the analyst can change them. Severity is never
proposed: it is always looked up in the Appendix 3 matrix from the two ratings.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ..common import severity as sev
from .findings_catalog import CATALOG
from .fields import FIELDS_BY_ID

# ASSUMED until CISD gives the rule (agreed 8 Dec 2026).
IMPACT_BY_LEVEL = {"Crown Jewel": "Very High", "High": "High", "Medium": "Moderate", "Low": "Low"}
LIKELIHOOD_BY_ACCESS = {"Internet Facing": "Likely", "Internal Application": "Moderate"}
RATING_ASSUMPTIONS = [
    "Impact follows the application criticality: Crown Jewel = Very High, High = High, Medium = Moderate, Low = Low.",
    "Likelihood follows exposure: Internet Facing = Likely, Internal Application = Moderate.",
]

SEVERITY_ORDER = ["Very High", "High", "Medium", "Low", "Very Low"]

# The template's Risk Area dropdown says "Logging & Monitoring".
RISK_AREA_LABELS = {"Logging and Monitoring": "Logging & Monitoring"}

PLACEHOLDER = "<To be completed by the analyst>"


def proposed_ratings(valuation: dict, answers: Dict[str, object]) -> Dict[str, Optional[str]]:
    return {"impact": IMPACT_BY_LEVEL.get(valuation.get("level")),
            "likelihood": LIKELIHOOD_BY_ACCESS.get(answers.get("app_access"))}


def build(control_results: List[dict], valuation: dict, answers: Dict[str, object],
          overrides: Optional[Dict[str, dict]] = None) -> List[dict]:
    """Findings, most severe first.

    overrides = {field_id: {"impact": ..., "likelihood": ..., "new_existing": "New"|"Existing (Rxx-xxx)",
                            "title"/"risk_description"/"impact_statement"/"recommendation": ...,
                            "wording": "approved_draft" | "analyst"}}
    are the analyst's changes (call2.to_overrides gives them for approved drafts);
    they win over the proposals. f["wording"] says where the text came from:
    standard (template sample), approved_draft (LLM Call 2, approved), analyst, placeholder.
    """
    overrides = overrides or {}
    base = proposed_ratings(valuation, answers)
    out = []
    for r in control_results:
        if r["status"] != "Non-Compliant":
            continue
        field = FIELDS_BY_ID.get(r["field_id"])
        cat = CATALOG.get(r.get("finding_key") or "")
        o = overrides.get(r["field_id"], {})
        f = {
            "field_id": r["field_id"],
            "section": r["section"],
            "answer": r["answer"],
            "standard_wording": cat is not None,
            "title": cat["title"] if cat else f"{field.label if field else r['field_id']}: requirement not met.",
            "risk_area": RISK_AREA_LABELS.get(r.get("risk_area") or "", r.get("risk_area") or ""),
            "risk_description": cat["risk_description"] if cat else
            f"{r['section']}: the answer to \"{field.meaning if field else r['field_id']}\" is \"{r['answer']}\".",
            "impact_statement": cat["impact_statement"] if cat else PLACEHOLDER,
            "recommendation": cat["recommendation"] if cat else PLACEHOLDER,
            "new_existing": "New",
            "impact": base["impact"],
            "likelihood": base["likelihood"],
            "ratings_assumed": True,
        }
        f["wording"] = "standard" if cat else "placeholder"
        for key in ("title", "risk_description", "impact_statement", "recommendation", "new_existing"):
            if o.get(key):
                f[key] = o[key]
        texts = ("title", "risk_description", "impact_statement", "recommendation")
        if not cat and all(o.get(k) for k in texts):
            # wording drafted by LLM Call 2 and approved by the analyst, or written by the analyst
            f["wording"] = o.get("wording", "analyst")
            f["standard_wording"] = True      # nothing left to write; Open Items no longer lists it
        if o.get("impact") or o.get("likelihood"):
            f["impact"] = o.get("impact", f["impact"])
            f["likelihood"] = o.get("likelihood", f["likelihood"])
            f["ratings_assumed"] = False
        s = sev.severity(f["impact"], f["likelihood"])
        f.update(severity=s["severity"], timeline=s["timeline"], score=s["score"],
                 severity_problems=s["problems"], timeline_assumed=s.get("timeline_assumed", False))
        out.append(f)
    out.sort(key=lambda f: SEVERITY_ORDER.index(f["severity"]) if f["severity"] in SEVERITY_ORDER else 99)
    for n, f in enumerate(out, start=1):
        f["number"] = n
    return out


def counts(findings: List[dict]) -> Dict[str, int]:
    """Counts for the template's table (Very High / High / Medium / Low).
    The template has no Very Low column: Very Low is counted under Low (ASSUMED)."""
    c = {"Very High": 0, "High": 0, "Medium": 0, "Low": 0, "unrated": 0}
    for f in findings:
        s = f.get("severity")
        if s == "Very Low":
            c["Low"] += 1
        elif s in c:
            c[s] += 1
        else:
            c["unrated"] += 1
    c["total"] = len(findings)
    return c
