"""Application profile: the facts that decide valuation, criticality and which controls apply.

Facts come from three places, in this order of authority: an explicit analyst decision,
agreement between the business and technical questionnaires, or a single source. When
two sources disagree, or none speaks, the item is flagged ``conflict`` or
``needs_input`` and nothing is assumed: the analyst decides.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import rules as R
from .business_questionnaire import BusinessQuestionnaire, CLASSIFICATION_ORDER
from .docx_ops import norm
from .technical import TechnicalAnswers


@dataclass
class ProfileItem:
    key: str
    label: str
    value: Optional[object]
    source: str
    status: str                      # ok | needs_input | conflict | assumed
    candidates: list = field(default_factory=list)   # [(source, value)]
    note: str = ""


@dataclass
class ProfileResult:
    items: dict
    valuation: Optional[R.Valuation]
    valuation_problem: Optional[str]
    internal: Optional[bool]
    internet_facing: Optional[bool]
    crown_jewel: Optional[bool]
    customer_facing: Optional[bool]
    ad_integrated: Optional[bool]
    pci: Optional[bool]
    stores_passwords: Optional[bool]
    confidential_data: Optional[bool]
    issues: list

    def blocking(self) -> list:
        return [i for i in self.items.values() if i.status in ("needs_input", "conflict") and i.key in VALUATION_KEYS]


VALUATION_KEYS = ("access", "financial", "transactional", "users_count", "users_group", "confidentiality",
                  "integrity", "availability", "pci")

BQ, TQ, AN = "Business questionnaire", "Technical answers", "Analyst"


def match_label(labels, text: Optional[str]) -> Optional[str]:
    """The template label contained in *text* (longest wins), e.g. 'Mission Critical'."""
    if not text:
        return None
    t = norm(text)
    best = None
    for label in labels:
        if norm(label) and norm(label) in t and (best is None or len(norm(label)) > len(norm(best))):
            best = label
    return best


def _int_from(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"\d[\d,]*", str(text))
    return int(m.group(0).replace(",", "")) if m else None


def _yes_no(text) -> Optional[bool]:
    if text is None:
        return None
    n = norm(str(text))
    if re.match(r"^(yes|y|true)\b", n):
        return True
    if re.match(r"^(no|n|false)\b", n):
        return False
    return None


def _selected(ta: TechnicalAnswers, number: int) -> Optional[list]:
    v = ta.get_app(number)
    return list(v) if isinstance(v, (list, tuple)) else None


def _resolve(key, label, candidates, override=None, *, note="") -> ProfileItem:
    cands = [(s, v) for s, v in candidates if v is not None]
    if override is not None:
        return ProfileItem(key, label, override, AN, "ok", cands, note)
    values = {str(v) for _, v in cands}
    if not cands:
        return ProfileItem(key, label, None, "not provided", "needs_input", [], note)
    if len(values) > 1:
        return ProfileItem(key, label, None, "sources disagree", "conflict", cands,
                           "The questionnaires give different answers; choose the correct one.")
    srcs = " + ".join(s for s, _ in cands)
    return ProfileItem(key, label, cands[0][1], srcs, "ok", cands, note)


def build_profile(rules: R.Rules, bq: Optional[BusinessQuestionnaire], ta: Optional[TechnicalAnswers],
                  overrides: Optional[dict] = None) -> ProfileResult:
    overrides = overrides or {}
    ta = ta or TechnicalAnswers()
    issues = []
    cand: dict = {k: [] for k in ("access", "financial", "transactional", "users_count", "users_group", "confidentiality",
                                  "integrity", "availability", "pci", "customer_facing", "stores_passwords", "confidential_data")}
    notes: dict = {}
    r = rules

    # ---- access ----------------------------------------------------------------------
    if bq:
        cand["access"].append((BQ, match_label(r.ratings["access"], bq.value("application_access"))))
    cand["access"].append((TQ, match_label(r.ratings["access"], ta.get_app(14) if isinstance(ta.get_app(14), str) else None)))

    # ---- financial / transactional -----------------------------------------------------
    if bq and bq.nature:
        for opt, ans in bq.nature.items():
            yn = _yes_no(ans.value)
            if yn is None:
                continue
            if "non-financial" in norm(opt):
                if yn:
                    cand["financial"].append((BQ, "Non-Financial"))
                    cand["transactional"].append((BQ, "Non-Transactional"))
            elif "financial" in norm(opt):
                cand["financial"].append((BQ, "Financial" if yn else "Non-Financial"))
            elif "transactional" in norm(opt):
                cand["transactional"].append((BQ, "Transactional" if yn else "Non-Transactional"))
    sel = _selected(ta, 16)
    if sel:
        has = lambda word: any(word in norm(s) for s in sel)
        non_both = any("non-financial" in norm(s) for s in sel)
        cand["financial"].append((TQ, "Financial" if has("financial (") else "Non-Financial"))
        cand["transactional"].append((TQ, "Transactional" if has("transactional (") else "Non-Transactional"))
        if non_both and (has("financial (") or has("transactional (")):
            issues.append("Technical answer 16 selects 'Non-Financial and Non-Transactional' together with another option.")

    # ---- users ---------------------------------------------------------------------------
    if bq:
        cand["users_count"].append((BQ, _int_from(bq.value("users_count"))))
        iu = norm(bq.value("intended_users") or "")
        if iu == "public / customers":
            cand["users_group"].append((BQ, "External/Public"))
            cand["customer_facing"].append((BQ, True))
        elif iu == "employees / internal":
            cand["users_group"].append((BQ, "Internal"))
            cand["customer_facing"].append((BQ, False))
        elif iu:
            notes["users_group"] = ("The business questionnaire says %r, which does not identify one user group; "
                                    "choose Internal or External/Public." % bq.value("intended_users"))
    cand["users_count"].append((TQ, _int_from(ta.get_app(19) if isinstance(ta.get_app(19), str) else None)))
    sel11 = _selected(ta, 11)
    if sel11:
        if any("public" in norm(s) or "customer" in norm(s) for s in sel11):
            cand["users_group"].append((TQ, "External/Public"))
            cand["customer_facing"].append((TQ, True))
        elif len(sel11) == 1 and "employee (internal)" in norm(sel11[0]):
            cand["users_group"].append((TQ, "Internal"))
            cand["customer_facing"].append((TQ, False))

    # ---- confidentiality / data ----------------------------------------------------------
    if bq:
        present = [e for e in list(bq.data_elements) + list(bq.custom_elements) if e.present]
        levels = [e.level for e in present if e.level in CLASSIFICATION_ORDER]
        if levels:
            top = max(levels, key=CLASSIFICATION_ORDER.index)
            cand["confidentiality"].append((BQ, match_label(r.ratings["confidentiality"], top)))
            cand["confidential_data"].append((BQ, any(l in ("Confidential", "Strictly Confidential") for l in levels)))
        elif any(e.present is False for e in bq.data_elements) and all(e.present is not None for e in bq.data_elements):
            cand["confidential_data"].append((BQ, False))
        for e in present:
            if "password" in norm(e.name):
                cand["stores_passwords"].append((BQ, True))
        for e in bq.data_elements:
            if "password" in norm(e.name) and e.present is False:
                cand["stores_passwords"].append((BQ, False))
        pan = [e for e in bq.data_elements if "pan data" in norm(e.name) or "card number" in norm(e.name)]
        for e in pan:
            if e.present is not None:
                cand["pci"].append((BQ, "PCI" if e.present else "Non-PCI"))
    cand["confidentiality"].append((TQ, match_label(r.ratings["confidentiality"], ta.get_app(17) if isinstance(ta.get_app(17), str) else None)))

    # ---- integrity / availability / pci ----------------------------------------------------
    if bq:
        yn = _yes_no(bq.value("high_integrity"))
        if yn is not None:
            cand["integrity"].append((BQ, "High Integrity" if yn else "Low Integrity"))
    cand["integrity"].append((TQ, match_label(r.ratings["integrity"], ta.get_app(18) if isinstance(ta.get_app(18), str) else None)))
    cand["availability"].append((TQ, match_label(r.ratings["availability"], ta.get_app(23) if isinstance(ta.get_app(23), str) else None)))
    yn12 = _yes_no(ta.get_app(12) if isinstance(ta.get_app(12), str) else None)
    if yn12 is not None:
        cand["pci"].append((TQ, "PCI" if yn12 else "Non-PCI"))

    labels = {
        "access": r.value_labels["access"], "financial": r.value_labels["financial"],
        "transactional": r.value_labels["transactional"], "users_count": "Number of users",
        "users_group": "Users group", "confidentiality": r.value_labels["confidentiality"],
        "integrity": r.value_labels["integrity"], "availability": r.value_labels["availability"] + " (BCM BIA)",
        "pci": r.value_labels["pci"],
    }
    items: dict = {}
    for key in VALUATION_KEYS:
        item = _resolve(key, labels[key], cand[key], overrides.get(key), note=notes.get(key, ""))
        items[key] = item
    items["critical_infrastructure"] = ProfileItem(
        "critical_infrastructure", "Critical infrastructure", bool(overrides.get("critical_infrastructure", False)),
        AN if "critical_infrastructure" in overrides else "default",
        "ok" if "critical_infrastructure" in overrides else "assumed", [],
        "Neither questionnaire asks this. It is a Crown Jewel condition, so set it if it applies.")
    ad = overrides.get("ad_integrated")
    items["ad_integrated"] = ProfileItem("ad_integrated", "Integrated with Active Directory", ad,
                                         AN if ad is not None else "not provided",
                                         "ok" if ad is not None else "needs_input", [],
                                         "Decides whether the password and inactivity controls apply.")
    for key, label in (("customer_facing", "Customer facing"), ("stores_passwords", "Stores user passwords"),
                       ("confidential_data", "Handles Confidential / Strictly Confidential data")):
        it = _resolve(key, label, cand[key], overrides.get(key))
        if it.status == "needs_input":
            it.status = "needs_input"
        items[key] = it

    # ---- valuation ----------------------------------------------------------------------------
    valuation, problem = None, None
    missing = [items[k].label for k in VALUATION_KEYS if items[k].value is None]
    if missing:
        problem = "Cannot compute the application valuation yet. Missing or conflicting: %s." % ", ".join(missing)
    else:
        try:
            valuation = R.compute_valuation(rules, R.ValuationInput(
                access=items["access"].value, financial=items["financial"].value, users_count=int(items["users_count"].value),
                users_group=items["users_group"].value, confidentiality=items["confidentiality"].value,
                integrity=items["integrity"].value, availability=items["availability"].value,
                transactional=items["transactional"].value, pci=items["pci"].value,
                critical_infrastructure=bool(items["critical_infrastructure"].value)))
        except R.RuleGap as exc:
            problem = str(exc)

    access = items["access"].value
    internet = None if access is None else norm(access) == "internet facing"
    internal = None if access is None else not internet
    crown = valuation.crown_jewel if valuation else (True if internet or items["transactional"].value == "Transactional" else None)
    pci = None if items["pci"].value is None else items["pci"].value == "PCI"
    return ProfileResult(
        items=items, valuation=valuation, valuation_problem=problem, internal=internal, internet_facing=internet,
        crown_jewel=crown, customer_facing=items["customer_facing"].value, ad_integrated=items["ad_integrated"].value,
        pci=pci, stores_passwords=items["stores_passwords"].value, confidential_data=items["confidential_data"].value,
        issues=issues)
