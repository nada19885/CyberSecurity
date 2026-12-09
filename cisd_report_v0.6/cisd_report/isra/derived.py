"""Answers Python works out itself, from the structured data elements of LLM Call 1.

General: Call 1 lists the data elements it finds in ANY format (a table, a
list, a sentence), each with collected Yes/No, classification, whether it is
payment-card data, and an exact quote. Python checks each quote, then applies
two template rules:

  Confidentiality (2.2 Q17) = the HIGHEST classification among the elements
                              the application collects.
  Card data (2.2 Q12)       = Yes if any collected element is card data;
                              No only if card data is explicitly listed as not
                              collected; otherwise left to the field answer.

The model's direct answer to the field is kept only if it agrees. If it
disagrees, the field becomes "conflicting" with both values for the analyst.

Plus one template relation: fields that must hold the same value
(SAME_VALUE); when they differ, both go to the analyst.
"""

from __future__ import annotations

from typing import Dict, List

from .. import validation
from ..evidence import EvidenceStore

CLASS_ORDER = ["Public", "Internal Use", "Confidential", "Strictly Confidential"]


def _classification(value) -> str:
    t = " ".join(str(value or "").split()).lower()
    for name in reversed(CLASS_ORDER):           # "strictly confidential" before "confidential"
        if t == name.lower():
            return name
    return ""


def data_elements(call1_output: dict, store: EvidenceStore) -> List[dict]:
    """The data elements of Call 1 whose quote is found in the evidence."""
    rows = []
    for d in (call1_output or {}).get("data_elements") or []:
        if not isinstance(d, dict) or not d.get("element"):
            continue
        eid, _ = validation.verify_quote(store, d.get("evidence_id"), d.get("quote"))
        if eid is None:
            continue
        collected = str(d.get("collected") or "").strip().lower()
        rows.append({"element": str(d["element"]).strip(), "evidence_id": eid,
                     "collected": "Yes" if collected in ("yes", "true", "y") else "No" if collected in ("no", "false", "n") else "",
                     "classification": _classification(d.get("classification")),
                     "card_data": bool(d.get("card_data"))})
    return rows


def derive(call1_output: dict, store: EvidenceStore) -> Dict[str, dict]:
    """{field_id: {"value", "evidence_ids", "note", "complete", "unclassified"}}"""
    rows = data_elements(call1_output, store)
    out: Dict[str, dict] = {}
    collected = [r for r in rows if r["collected"] == "Yes"]
    classified = [r for r in collected if r["classification"]]
    unclassified = [r["element"] for r in collected if not r["classification"]]
    if classified:
        top = max(classified, key=lambda r: CLASS_ORDER.index(r["classification"]))
        out["confidentiality"] = {
            "value": top["classification"],
            "evidence_ids": [r["evidence_id"] for r in classified if r["classification"] == top["classification"]],
            "note": f"Highest classification of {len(classified)} collected data elements",
            "complete": not unclassified, "unclassified": unclassified,
        }
    cards = [r for r in rows if r["card_data"]]
    if any(r["collected"] == "Yes" for r in cards):
        hit = [r for r in cards if r["collected"] == "Yes"]
        out["card_data"] = {"value": "Yes", "evidence_ids": [r["evidence_id"] for r in hit],
                            "note": "A collected data element is card data", "complete": True, "unclassified": []}
    elif cards and all(r["collected"] == "No" for r in cards):
        out["card_data"] = {"value": "No", "evidence_ids": [r["evidence_id"] for r in cards],
                            "note": "Card data listed as not collected", "complete": True, "unclassified": []}
    return out


def merge(checked: Dict[str, dict], derived: Dict[str, dict]) -> Dict[str, dict]:
    """Put Python's derived answers into the checked answers (in place, also returned)."""
    for fid, d in derived.items():
        llm = checked.get(fid) or {}
        base = {"field_id": fid, "value": d["value"], "evidence_id": d["evidence_ids"][0], "quote": None,
                "note": d["note"], "checks": [f"derived by Python from {', '.join(d['evidence_ids'][:6])}"]}
        if d.get("unclassified"):
            base["checks"].append("collected but not classified: " + ", ".join(d["unclassified"][:8]))
        status = "available" if d["complete"] else "needs_confirmation"
        if llm.get("status") in ("available", "needs_confirmation") and llm.get("value") not in (None, d["value"]):
            checked[fid] = {**base, "status": "conflicting",
                            "candidates": [{"value": d["value"], "evidence_id": d["evidence_ids"][0], "source": "data elements"},
                                           {"value": llm["value"], "evidence_id": llm.get("evidence_id"), "source": "direct answer"}]}
            continue
        if llm.get("value") == d["value"]:
            base["checks"].append("direct answer agrees")
        checked[fid] = {**base, "status": status}
    return checked


# Fields that must hold the same value (a template relation). If they differ, the analyst decides.
SAME_VALUE = [("business_owner_group", "business_owner_area")]


def consistency(checked: Dict[str, dict]) -> Dict[str, dict]:
    for a, b in SAME_VALUE:
        ra, rb = checked.get(a) or {}, checked.get(b) or {}
        va, vb = ra.get("value"), rb.get("value")
        if va and vb and va != vb:
            for r, other, other_value in ((ra, b, vb), (rb, a, va)):
                if r.get("status") == "available":
                    r["status"] = "needs_confirmation"
                r.setdefault("checks", []).append(f"differs from {other} ('{other_value}'): the documents give two different values")
    return checked
