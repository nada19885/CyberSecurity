"""Step 5: application security valuation and criticality.

Source: ISRA template, Appendix 2 (7.2 Application Valuation Parameters and
Rating Criteria) and the criticality bands printed in its valuation table:
    Low = 1 to 11, Medium = 12 to 16, High = 17 to 22, Crown Jewel = 23 to 27
    Asset Value = sum of the eight parameter ratings
    Crown Jewel also if: Transactional, Internet Facing, or Critical Infrastructure

ASSUMPTIONS (pending CISD confirmation, listed in VALUATION_ASSUMPTIONS):
  - Users are counted on the External/Public scale when the intended users
    include Public/Customer; otherwise on the Internal scale.
  - Internal users above 5000 (not in the table) get the highest rating, 3.

Input: answers = {field_id: value}; a missing value is None (unknown).
Nothing is ever defaulted: a missing parameter leaves the asset value Pending.
"""

from __future__ import annotations

from typing import Dict, List, Optional

ACCESS = {"Internet Facing": 4, "Internal Application": 1}
FINANCIAL = {"Financial": 3, "Non-Financial": 1}
CONFIDENTIALITY = {"Public": 1, "Internal Use": 2, "Confidential": 3, "Strictly Confidential": 4}
INTEGRITY = {"High Integrity": 2, "Low Integrity": 1}
AVAILABILITY = {"Normal": 1, "Critical": 2, "Mission Critical": 4}
TRANSACTIONAL = {"Transactional": 4, "Non-Transactional": 1}
PCI = {"PCI": 3, "Non-PCI": 1}

BANDS = [(1, 11, "Low"), (12, 16, "Medium"), (17, 22, "High"), (23, 27, "Crown Jewel")]

VALUATION_ASSUMPTIONS = [
    "Users use the External/Public scale when intended users include Public/Customer, else the Internal scale.",
    "Internal users above 5000 are rated 3 (the template's Internal scale stops at 5000).",
]


def users_rating(count: Optional[float], external: bool) -> Optional[int]:
    if count is None:
        return None
    n = int(count)
    if n < 1:
        return None
    if external:
        return 1 if n <= 100 else 2 if n <= 1000 else 3
    return 1 if n <= 100 else 2 if n <= 500 else 3


def band(asset_value: int) -> str:
    for low, high, name in BANDS:
        if low <= asset_value <= high:
            return name
    return "Crown Jewel" if asset_value > 27 else "Low"


def _as_list(value) -> List[str]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple, set)) else [value]


def calculate(answers: Dict[str, object]) -> dict:
    """The valuation with its full breakdown.

    Returns: parameters (value shown in the report, rating, input field),
    asset_value (None while any parameter is missing), level, level_basis,
    complete, missing (field ids to ask for), notes, assumptions.
    """
    nature = _as_list(answers.get("app_nature"))
    users = _as_list(answers.get("intended_users"))
    access = answers.get("app_access")
    card = answers.get("card_data")

    financial = None
    transactional = None
    if nature:
        financial = "Financial" if "Financial" in nature else "Non-Financial"
        transactional = "Transactional" if "Transactional" in nature else "Non-Transactional"

    external = "Public/Customer" in users
    count = answers.get("users_count")
    count = float(count) if isinstance(count, (int, float)) or (isinstance(count, str) and count.replace(".", "", 1).isdigit()) else None

    pci = None if card is None else ("PCI" if card == "Yes" else "Non-PCI")

    params = [
        # (report label, value shown, rating, field ids it depends on)
        ("Application Access", access, ACCESS.get(access) if access else None, ["app_access"]),
        ("Financial or Non-Financial", financial, FINANCIAL.get(financial) if financial else None, ["app_nature"]),
        ("Number of Users/Customers",
         None if count is None else f"{int(count)}{' (External/Public)' if external else ' (Internal)'}",
         users_rating(count, external), ["users_count", "intended_users"]),
        ("Confidentiality", answers.get("confidentiality"), CONFIDENTIALITY.get(answers.get("confidentiality")), ["confidentiality"]),
        ("Integrity", answers.get("integrity"), INTEGRITY.get(answers.get("integrity")), ["integrity"]),
        ("Criticality Rating as per BCM BIA", answers.get("bia_rating"), AVAILABILITY.get(answers.get("bia_rating")), ["bia_rating"]),
        ("Transactional", transactional, TRANSACTIONAL.get(transactional) if transactional else None, ["app_nature"]),
        ("PCI", pci, PCI.get(pci) if pci else None, ["card_data"]),
    ]

    rows, missing = [], []
    for label, value, rating, deps in params:
        rows.append({"parameter": label, "value": value, "rating": rating, "fields": deps})
        if rating is None:
            missing += [d for d in deps if answers.get(d) in (None, [], "")] or deps[:1]
    missing = list(dict.fromkeys(missing))

    complete = not missing
    asset_value = sum(r["rating"] for r in rows) if complete else None

    # Crown Jewel overrides (Appendix 2). They can be certain even while the
    # score is incomplete.
    reasons = []
    if transactional == "Transactional":
        reasons.append("Application is Transactional")
    if access == "Internet Facing":
        reasons.append("Application is Internet Facing")
    if answers.get("critical_infrastructure") == "Yes":
        reasons.append("Application is Critical Infrastructure")
    if asset_value is not None and asset_value >= 23:
        reasons.insert(0, f"Asset value {asset_value} is within 23-27")

    notes = []
    if reasons:
        level, basis = "Crown Jewel", reasons
    elif asset_value is not None:
        level, basis = band(asset_value), [f"Asset value {asset_value} is within the {band(asset_value)} band"]
        if answers.get("critical_infrastructure") is None:
            notes.append("Critical Infrastructure not confirmed: if it is, the application is a Crown Jewel.")
    else:
        level, basis = "Pending", ["Valuation parameters missing: " + ", ".join(missing)]

    return {"parameters": rows, "asset_value": asset_value, "level": level, "level_basis": basis,
            "complete": complete, "missing": missing, "notes": notes,
            "assumptions": VALUATION_ASSUMPTIONS}
