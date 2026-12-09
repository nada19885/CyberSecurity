"""Step 6: decide, for every control, NA / Compliant / Non-Compliant / Missing.

Source of the rules: the ISRA template itself. The applicability notes are
written inside the control questions (e.g. "(Applicable for Crown Jewels and
Internet Facing applications)"); they are copied into `template_note`.

Anything the template does not spell out is marked `assumed=True` with the
reason, so CISD can confirm the table once. Most often that is the compliant
answer (obvious for most questions, inverted for e.g. insecure protocols) and
loosely worded conditions such as "customer facing".

Decision for one control:
    1. condition false            -> NA (not asked, never a finding)
    2. no answer                  -> Missing (ask the analyst; never "No")
    3. answer == compliant answer -> Compliant
    4. otherwise                  -> Non-Compliant (a rule-based finding)
A condition that cannot be evaluated yet (its input is missing, e.g. the
criticality is Pending) counts as TRUE: the control stays on the list. At
worst the analyst sees one extra question; a real gap is never hidden.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

# ---------------------------------------------------------------------------
# Conditions. Each returns True / False, or None when its input is unknown.
# ---------------------------------------------------------------------------


def _users(a) -> List[str]:
    v = a.get("intended_users")
    return [] if v is None else (list(v) if isinstance(v, (list, tuple)) else [v])


def _eq(a, key, value) -> Optional[bool]:
    return None if a.get(key) is None else a.get(key) == value


def _crown_jewel(a, val) -> Optional[bool]:
    if val["level"] == "Crown Jewel":
        return True
    return None if val["level"] == "Pending" else False


def _internet(a, val) -> Optional[bool]:
    return _eq(a, "app_access", "Internet Facing")


def _either(*results) -> Optional[bool]:
    if any(r is True for r in results):
        return True
    if any(r is None for r in results):
        return None
    return False


def _customer_facing(a, val) -> Optional[bool]:
    users = _users(a)
    by_users = None if a.get("intended_users") is None else "Public/Customer" in users
    return _either(by_users, _internet(a, val))


def _holds_sensitive_data(a, val) -> Optional[bool]:
    c = a.get("confidentiality")
    return None if c is None else c in ("Confidential", "Strictly Confidential")


CONDITIONS: Dict[str, Callable] = {
    "always": lambda a, v: True,
    "internal": lambda a, v: _eq(a, "app_access", "Internal Application"),
    "not_ad_integrated": lambda a, v: _eq(a, "ad_integrated", "No"),
    "crown_jewel": _crown_jewel,
    "crown_jewel_or_internet": lambda a, v: _either(_crown_jewel(a, v), _internet(a, v)),
    "customer_facing": _customer_facing,
    "pci": lambda a, v: _eq(a, "card_data", "Yes"),
    "holds_sensitive_data": _holds_sensitive_data,
    "stores_passwords": lambda a, v: _eq(a, "stores_passwords", "Yes"),
    "stores_otp": lambda a, v: _eq(a, "stores_otp", "Yes"),
    "uses_share_folders": lambda a, v: _eq(a, "inf_share_folders", "Yes"),
}

# Which answer each condition needs, so the UI can ask for it when unknown.
CONDITION_INPUTS = {
    "internal": ["app_access"], "not_ad_integrated": ["ad_integrated"],
    "crown_jewel": ["(criticality level)"], "crown_jewel_or_internet": ["(criticality level)", "app_access"],
    "customer_facing": ["intended_users", "app_access"], "pci": ["card_data"],
    "holds_sensitive_data": ["confidentiality"], "stores_passwords": ["stores_passwords"],
    "stores_otp": ["stores_otp"], "uses_share_folders": ["inf_share_folders"],
}


# ---------------------------------------------------------------------------
# The rules table
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ControlRule:
    field_id: str
    section: str              # template section and question number
    applies_when: str         # key of CONDITIONS
    compliant_answer: Optional[str]   # None = informational (no compliance judgment)
    template_note: str = ""   # applicability text as printed in the template
    assumed: bool = False
    assumption: str = ""
    finding_key: Optional[str] = None  # standard wording in findings_catalog, if CISD has one
    risk_area: str = ""


RULES: List[ControlRule] = [
    # 2.9 Access Control
    ControlRule("ac_bsf_user_id", "2.9 Q1", "internal", "Yes", "Applicable to internal applications",
                risk_area="Access Control"),
    ControlRule("ac_mfa", "2.9 Q2", "customer_facing", "Yes",
                "for electronic banking systems, and customer facing systems", assumed=True,
                assumption="'Customer facing' read as: intended users include Public/Customer, or Internet Facing.",
                finding_key="mfa_not_implemented", risk_area="Access Control"),
    ControlRule("ac_password_60d", "2.9 Q3", "not_ad_integrated", "Yes", "Applicable to applications not integrated with AD",
                finding_key="password_not_changed_60d", risk_area="Access Control"),
    ControlRule("ac_new_user_14d", "2.9 Q4", "not_ad_integrated", "Yes", "Applicable to applications not integrated with AD",
                risk_area="Access Control"),
    ControlRule("ac_inactive_90d", "2.9 Q5", "not_ad_integrated", "Yes", "Applicable to applications not integrated with AD",
                risk_area="Access Control"),
    ControlRule("ac_profiles_documented", "2.9 Q6", "always", "Yes", finding_key="profiles_not_documented",
                risk_area="Access Control"),
    ControlRule("ac_rbac", "2.9 Q7", "always", "Yes", risk_area="Access Control"),
    ControlRule("ac_role_count", "2.9 Q8", "always", None, assumption="Informational question; no compliance judgment.",
                risk_area="Access Control"),
    ControlRule("ac_maker_checker", "2.9 Q9", "always", "Yes", risk_area="Access Control"),
    # 2.10 Cryptography
    ControlRule("cr_transit", "2.10 Q1", "holds_sensitive_data", "Yes",
                "Are all Strictly Confidential/Confidential data encrypted (in transit)", assumed=True,
                assumption="Not applicable when the application holds no Confidential/Strictly Confidential data.",
                risk_area="Cryptography"),
    ControlRule("cr_rest", "2.10 Q2", "holds_sensitive_data", "Yes",
                "Are all Strictly Confidential/Confidential data encrypted (at rest)", assumed=True,
                assumption="Not applicable when the application holds no Confidential/Strictly Confidential data.",
                risk_area="Cryptography"),
    ControlRule("cr_passwords", "2.10 Q3", "stores_passwords", "Yes", "If the application stores customer & BSF users' password",
                risk_area="Cryptography"),
    ControlRule("cr_otp", "2.10 Q4", "stores_otp", "Yes", "If the application stores OTP is database",
                risk_area="Cryptography"),
    ControlRule("cr_card_data", "2.10 Q5", "pci", "Yes", "If the application stores card data", assumed=True,
                assumption="'Stores card data' read from 2.2 Q12 (stores, processes or transmits card data).",
                risk_area="Cryptography"),
    # 2.11 Infrastructure Security
    ControlRule("inf_3tier", "2.11 Q1", "crown_jewel_or_internet", "Yes",
                "Applicable for Crown Jewels and Internet Facing applications", risk_area="Infrastructure Security"),
    ControlRule("inf_insecure_protocols", "2.11 Q2", "always", "No", assumed=True,
                assumption="Inverted question: 'No' (no insecure protocols) is the compliant answer.",
                risk_area="Infrastructure Security"),
    ControlRule("inf_waf", "2.11 Q3", "customer_facing", "Yes", "If the application is customer facing", assumed=True,
                assumption="'Customer facing' read as: intended users include Public/Customer, or Internet Facing.",
                risk_area="Infrastructure Security"),
    ControlRule("inf_share_folder_sensitive", "2.11 Q4", "uses_share_folders", "No",
                "Does the application use share folders... If yes, is the data Strictly Confidential/Confidential?",
                assumed=True, assumption="Non-compliant only when share folders are used AND hold SC/C data.",
                risk_area="Infrastructure Security"),
    ControlRule("inf_pci_segment", "2.11 Q5", "pci", "Yes", "If the application is PCI", risk_area="Infrastructure Security"),
    # 2.12 Source Code Review
    ControlRule("scr_certified", "2.12 Q1", "always", "Yes", finding_key="source_code_not_certified",
                risk_area="Application Security"),
    # 2.13 Logging and Monitoring
    ControlRule("log_siem", "2.13 Q1", "crown_jewel_or_internet", "Yes",
                "Applicable for Crown Jewels and Internet Facing applications", risk_area="Logging and Monitoring"),
    ControlRule("log_guardium", "2.13 Q2", "crown_jewel", "Yes", "Applicable for Crown Jewels applications",
                risk_area="Logging and Monitoring"),
    # 2.14 People Dimension
    ControlRule("ppl_training", "2.14 Q1", "always", "Yes", risk_area="People"),
    ControlRule("ppl_tech_accounts", "2.14 Q2", "always", None, assumption="Informational question; no compliance judgment.",
                risk_area="People"),
    ControlRule("ppl_backup_resource", "2.14 Q3", "always", "Yes", risk_area="People"),
]

# Rules on profile answers that produce a template sample finding.
PROFILE_RULES = [
    # Template sample finding "Application is not managed by CISD Access & Key Management Team".
    {"field_id": "access_management", "section": "2.2 Q15", "finding_key": "not_cisd_access_management",
     "check": lambda v: "cisd" in str(v).lower(), "risk_area": "Access Control", "assumed": True,
     "assumption": "Compliant when the answer names CISD (Access & Key Management)."},
]


def evaluate(answers: Dict[str, object], valuation: dict) -> List[dict]:
    """Status of every control, in template order."""
    out = []
    for rule in RULES:
        applies = CONDITIONS[rule.applies_when](answers, valuation)
        answer = answers.get(rule.field_id)
        note = ""
        if applies is False:
            status = "NA"
        else:
            if applies is None:
                note = ("Applicability not yet known (needs: "
                        + ", ".join(CONDITION_INPUTS.get(rule.applies_when, [])) + "); treated as applicable.")
            if answer in (None, ""):
                status = "Missing"
            elif rule.compliant_answer is None:
                status = "Informational"
            elif str(answer).strip().lower() == rule.compliant_answer.lower():
                status = "Compliant"
            else:
                status = "Non-Compliant"
        out.append({"field_id": rule.field_id, "section": rule.section, "answer": answer, "status": status,
                    "applies_when": rule.applies_when, "applicability_known": applies is not None,
                    "note": note, "assumed": rule.assumed, "assumption": rule.assumption,
                    "finding_key": rule.finding_key, "risk_area": rule.risk_area})
    for rule in PROFILE_RULES:
        value = answers.get(rule["field_id"])
        status = "Missing" if value in (None, "") else ("Compliant" if rule["check"](value) else "Non-Compliant")
        out.append({"field_id": rule["field_id"], "section": rule["section"], "answer": value, "status": status,
                    "applies_when": "always", "applicability_known": True, "note": "",
                    "assumed": rule["assumed"], "assumption": rule["assumption"],
                    "finding_key": rule["finding_key"], "risk_area": rule["risk_area"]})
    return out


def rule_based_findings(results: List[dict]) -> List[dict]:
    """Controls that apply and failed. These must appear in the report."""
    return [r for r in results if r["status"] == "Non-Compliant"]


def needs_input(results: List[dict]) -> List[dict]:
    """Controls that apply (or may apply) and have no answer."""
    return [r for r in results if r["status"] == "Missing"]
