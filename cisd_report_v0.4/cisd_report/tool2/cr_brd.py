"""Workspace 2: Change Request & BRD Analyzer, rebuilt on the same rules as ISRA.

Option A - CR summary
  The CR (Word, PDF or text) is read into evidence items. The model writes
  the three sections the old tool had (key scope details, core security
  implications, main summary points), but every point must cite the item it
  comes from with an exact quote. Python checks each quote: points whose
  quote is not in the document are moved to "not verified" instead of being
  shown as facts.

Option B - BRD vs questionnaire gaps
  The BRD and the completed questionnaire are read into two separate evidence
  sets (B1, B2... and Q1, Q2...). The model lists contradictions (both sides
  quoted) and security-relevant BRD features the questionnaire does not
  declare (BRD side quoted). Python checks every quote against the right
  document. The old tool let the model choose the severity; now the model
  proposes impact and likelihood and Python reads the severity from the
  Appendix 3 matrix, like the ISRA findings.

The old tool printed the model's Markdown as it came. Both options now
return structured results the page renders, and nothing unverified is
presented as a finding.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from .. import llm, validation
from ..common import severity as sev
from ..evidence import EvidenceStore
from ..parsers import parse_file

SECTIONS = {"scope": "Key Scope Details", "security": "Core Security Implications", "summary": "Main Summary Points"}

CR_SYSTEM = """/no_think
You are a cybersecurity advisor at Banque Saudi Fransi reviewing a Change Request (CR).
Summarise the CR in three sections:
  scope     functional changes, business goals, timeline
  security  security implications: impacted endpoints, network paths, API changes, AD / authentication
            changes, data changes
  summary   key operational takeaways
Every point must come from the CR. For each point give evidence_id (ONE item, e.g. E12) and a quote
copied exactly from that item. If the CR says nothing about a section, return an empty list for it.
Never guess, never add outside knowledge.
Return ONLY JSON:
{"scope": [{"point": "...", "evidence_id": "E1", "quote": "..."}], "security": [...], "summary": [...]}"""

GAP_SYSTEM = """/no_think
You are a cybersecurity auditor at Banque Saudi Fransi. Compare a Business Requirements Document (BRD,
items B1, B2...) with the answers of a completed Information Security Risk Assessment questionnaire
(items Q1, Q2...).
List:
  contradiction  the BRD says one thing and the questionnaire declares another (quote both sides)
  not_declared   the BRD describes something security-relevant that no questionnaire answer covers
                 (quote the BRD side; questionnaire side empty)
Only list real discrepancies supported by the quotes. Do not list things that agree.
For each give: type, brd_id, brd_quote, q_id, q_quote (copied exactly), gap (why it matters, 1-2 sentences),
impact (Very High / High / Moderate / Low / Very Low), likelihood (Almost Certain / Likely / Moderate /
Rare / Very Rare). Do not give a severity.
Return ONLY JSON:
{"gaps": [{"type": "contradiction", "brd_id": "B3", "brd_quote": "...", "q_id": "Q12", "q_quote": "...",
           "gap": "...", "impact": "High", "likelihood": "Likely"}]}"""


def read_documents(files: List[tuple], prefix: str = "E") -> EvidenceStore:
    """files = [(name, bytes)] -> one evidence store."""
    store = EvidenceStore(prefix)
    for name, data in files:
        store.extend(parse_file(data, name))
    if not len(store):
        raise ValueError("No readable text in the uploaded document(s).")
    return store


def _evidence(store: EvidenceStore, eid: str) -> dict:
    e = store.get(eid)
    return {"id": e.id, "file": e.source_file, "location": e.location, "text": e.text} if e else None


# ---------------------------------------------------------------------- Option A
def summarise_cr(files: List[tuple], complete: Optional[Callable[[str, str], str]] = None) -> dict:
    store = read_documents(files)
    output = llm.complete_json(CR_SYSTEM, "CHANGE REQUEST:\n" + store.as_prompt_block(), complete)
    return check_cr(output, store)


def check_cr(output: dict, store: EvidenceStore) -> dict:
    result = {"sections": [], "not_verified": [], "evidence_items": len(store)}
    for key, title in SECTIONS.items():
        points = []
        for row in (output or {}).get(key) or []:
            point = str(row.get("point") or "").strip()
            if not point:
                continue
            eid, note = validation.verify_quote(store, row.get("evidence_id"), row.get("quote"))
            if eid is None:
                result["not_verified"].append({"section": title, "point": point, "reason": note})
                continue
            points.append({"point": point, "quote": row.get("quote"), "evidence": _evidence(store, eid),
                           "note": note})
        result["sections"].append({"key": key, "title": title, "points": points})
    return result


# ---------------------------------------------------------------------- Option B
def detect_gaps(brd_files: List[tuple], questionnaire_files: List[tuple],
                complete: Optional[Callable[[str, str], str]] = None) -> dict:
    brd = read_documents(brd_files, "B")
    quest = read_documents(questionnaire_files, "Q")
    user = ("=== BUSINESS REQUIREMENTS DOCUMENT ===\n" + brd.as_prompt_block()
            + "\n\n=== COMPLETED ISRA QUESTIONNAIRE ===\n" + quest.as_prompt_block())
    output = llm.complete_json(GAP_SYSTEM, user, complete)
    return check_gaps(output, brd, quest)


def check_gaps(output: dict, brd: EvidenceStore, quest: EvidenceStore) -> dict:
    gaps, rejected = [], []
    for row in (output or {}).get("gaps") or []:
        kind = row.get("type") if row.get("type") in ("contradiction", "not_declared") else "contradiction"
        gap_text = str(row.get("gap") or "").strip()
        b_id, b_note = validation.verify_quote(brd, row.get("brd_id"), row.get("brd_quote"))
        if b_id is None:
            rejected.append({"gap": gap_text, "reason": f"BRD quote not found ({b_note})"})
            continue
        q_ev, q_note = None, ""
        if kind == "contradiction":
            q_id, q_note = validation.verify_quote(quest, row.get("q_id"), row.get("q_quote"))
            if q_id is None:
                rejected.append({"gap": gap_text, "reason": f"questionnaire quote not found ({q_note})"})
                continue
            q_ev = _evidence(quest, q_id)
        rating = sev.severity(row.get("impact"), row.get("likelihood"))
        gaps.append({"type": kind, "gap": gap_text, "brd_quote": row.get("brd_quote"),
                     "brd": _evidence(brd, b_id), "q_quote": row.get("q_quote") if q_ev else None,
                     "questionnaire": q_ev, "impact": rating.get("impact"),
                     "likelihood": rating.get("likelihood"), "severity": rating.get("severity"),
                     "rating_problems": rating.get("problems"),
                     "notes": [n for n in (b_note, q_note) if n]})
    order = ["Very High", "High", "Medium", "Low", "Very Low", None]
    gaps.sort(key=lambda g: order.index(g["severity"]) if g["severity"] in order else len(order))
    counts: Dict[str, int] = {}
    for g in gaps:
        counts[g["severity"] or "Not rated"] = counts.get(g["severity"] or "Not rated", 0) + 1
    return {"gaps": gaps, "rejected": rejected, "counts": counts,
            "brd_items": len(brd), "questionnaire_items": len(quest)}
