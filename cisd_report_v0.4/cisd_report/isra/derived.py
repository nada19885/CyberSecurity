"""Answers Python works out itself from the questionnaire, instead of trusting the LLM.

Confidentiality (2.2 Q17) = the HIGHEST classification among the data elements
the application collects (answered Yes in the Data Elements sheet).
PCI / card data (2.2 Q12) = the answer on the "PAN Data" data element.

Both are exact rules on explicit questionnaire rows, so Python applies them.
The LLM's answer is kept only if it agrees; if it disagrees, the field becomes
"conflicting" with both values shown to the analyst.

Works on evidence rows written by parsers/excel.py, e.g.
  "Data Element: Account Numbers | Answer (Collected?): Yes | Classification Level: Strictly Confidential"
  "#: 1 | Data Element: Account Numbers | Answer: Yes | Classification Level: Confidential"
"""

from __future__ import annotations

import re
from typing import Dict, List

from ..evidence import EvidenceStore

CLASS_ORDER = ["Public", "Internal Use", "Confidential", "Strictly Confidential"]

_ELEMENT = re.compile(r"Data Element:\s*([^|]+)", re.I)
_ANSWER = re.compile(r"Answer[^:|]*:\s*(Yes|No)\b", re.I)
_CLASS = re.compile(r"Classification Level:\s*([^|]+)", re.I)


def _classification(text: str):
    t = " ".join(text.split()).lower()
    for name in reversed(CLASS_ORDER):           # longest names first ("strictly confidential" before "confidential")
        if t == name.lower():
            return name
    return None


def data_element_rows(store: EvidenceStore) -> List[dict]:
    rows = []
    for e in store:
        if e.kind != "content":
            continue
        el, ans = _ELEMENT.search(e.text), _ANSWER.search(e.text)
        if not el or not ans:
            continue
        cls = _CLASS.search(e.text)
        rows.append({"evidence_id": e.id, "element": el.group(1).strip(), "answer": ans.group(1).title(),
                     "classification": _classification(cls.group(1)) if cls else None})
    return rows


def derive(store: EvidenceStore) -> Dict[str, dict]:
    """{field_id: {"value", "evidence_ids", "note", "complete"}} for what can be derived."""
    rows = data_element_rows(store)
    out: Dict[str, dict] = {}
    if not rows:
        return out

    collected = [r for r in rows if r["answer"] == "Yes"]
    classified = [r for r in collected if r["classification"]]
    unclassified = [r["element"] for r in collected if not r["classification"]]
    if classified:
        top = max(classified, key=lambda r: CLASS_ORDER.index(r["classification"]))
        out["confidentiality"] = {
            "value": top["classification"],
            "evidence_ids": [r["evidence_id"] for r in classified if r["classification"] == top["classification"]],
            "note": f"Highest classification of {len(classified)} collected data elements",
            "complete": not unclassified,
            "unclassified": unclassified,
        }

    pan = [r for r in rows if re.search(r"\bPAN\b", r["element"])]
    if len(pan) == 1:
        out["card_data"] = {"value": pan[0]["answer"], "evidence_ids": [pan[0]["evidence_id"]],
                            "note": "PAN Data element answer", "complete": True, "unclassified": []}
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
                            "candidates": [{"value": d["value"], "evidence_id": d["evidence_ids"][0], "source": "Python rule"},
                                           {"value": llm["value"], "evidence_id": llm.get("evidence_id"), "source": "LLM"}]}
            continue
        if llm.get("value") == d["value"]:
            base["checks"].append("LLM answer agrees")
        checked[fid] = {**base, "status": status}
    return checked


# Fields that must hold the same value. If they differ, the analyst decides.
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
