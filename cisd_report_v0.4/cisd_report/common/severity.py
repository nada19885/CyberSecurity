"""Step 9: risk severity = Magnitude of Impact x Incident Likelihood.

Source: ISRA template, Appendix 3 (8.1 Risk Severity Determination).

The matrix is stored cell by cell, exactly as printed. It is NOT a set of
score thresholds: the template rates a score of 4 "Low" for Low x Rare but
"Very Low" for High x Very Rare and Very Low x Likely, so only a cell lookup
reproduces it faithfully.

Treatment timelines: ISRA template section 4.1 (Critical / High / Medium /
Low). The matrix uses "Very High" and "Very Low", which section 4.1 does not
name; their timelines are ASSUMED (see SEVERITY_TIMELINE_ASSUMPTIONS) until
CISD confirms.
"""

from __future__ import annotations

from typing import Optional

IMPACT_LEVELS = {"Very High": 5, "High": 4, "Moderate": 3, "Low": 2, "Very Low": 1}
LIKELIHOOD_LEVELS = {"Almost Certain": 5, "Likely": 4, "Moderate": 3, "Rare": 2, "Very Rare": 1}

# MATRIX[impact][likelihood] -> severity, as printed in Appendix 3.
MATRIX = {
    "Very High": {"Almost Certain": "Very High", "Likely": "High", "Moderate": "Medium", "Rare": "Medium", "Very Rare": "Low"},
    "High":      {"Almost Certain": "High", "Likely": "High", "Moderate": "Medium", "Rare": "Low", "Very Rare": "Very Low"},
    "Moderate":  {"Almost Certain": "Medium", "Likely": "Medium", "Moderate": "Medium", "Rare": "Low", "Very Rare": "Very Low"},
    "Low":       {"Almost Certain": "Medium", "Likely": "Low", "Moderate": "Low", "Rare": "Low", "Very Rare": "Very Low"},
    "Very Low":  {"Almost Certain": "Low", "Likely": "Very Low", "Moderate": "Very Low", "Rare": "Very Low", "Very Rare": "Very Low"},
}

# Section 4.1 timelines, plus the two matrix labels it does not name.
TIMELINES = {
    "Very High": "Immediate",   # ASSUMED = Critical (the Pentest template maps Very High -> Immediate)
    "Critical": "Immediate",
    "High": "1 month",
    "Medium": "3 months",
    "Low": "6 months",
    "Very Low": "6 months",     # ASSUMED, pending CISD
}
SEVERITY_TIMELINE_ASSUMPTIONS = {
    "Very High": "Treated as Critical (Immediate). Section 4.1 says Critical; the matrix says Very High.",
    "Very Low": "Given the Low timeline (6 months). Section 4.1 does not mention Very Low.",
}


def _normalise(value: Optional[str], allowed: dict) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(str(value).split()).lower()
    for name in allowed:
        if name.lower() == text:
            return name
    return None


def severity(impact: Optional[str], likelihood: Optional[str]) -> dict:
    """Severity of one finding. Unknown or invalid ratings stay unresolved:
    a severity is never guessed."""
    imp = _normalise(impact, IMPACT_LEVELS)
    lik = _normalise(likelihood, LIKELIHOOD_LEVELS)
    problems = []
    if impact and not imp:
        problems.append(f"Impact '{impact}' is not one of {list(IMPACT_LEVELS)}")
    if likelihood and not lik:
        problems.append(f"Likelihood '{likelihood}' is not one of {list(LIKELIHOOD_LEVELS)}")
    if not imp or not lik:
        return {"status": "unresolved", "impact": imp, "likelihood": lik, "score": None,
                "severity": None, "timeline": None, "problems": problems or ["Impact or Likelihood not set"]}
    label = MATRIX[imp][lik]
    return {"status": "resolved", "impact": imp, "likelihood": lik,
            "score": IMPACT_LEVELS[imp] * LIKELIHOOD_LEVELS[lik], "severity": label,
            "timeline": TIMELINES[label], "timeline_assumed": label in SEVERITY_TIMELINE_ASSUMPTIONS,
            "problems": []}
