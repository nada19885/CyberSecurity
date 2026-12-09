"""Independent verification of each extracted answer (LLM Call 1b).

Why: Call 1 sometimes answers from a related fact (a load balancer given as
a WAF, "passwords are collected" given as "passwords are stored"). Earlier
versions caught this with word lists written for one questionnaire; that
does not work for other documents, other wording or Arabic. Instead, a
second, separate request looks at each answer on its own:

    question + proposed answer + the exact evidence text  ->  yes / partly / no

It sees only what it needs for that judgment (no other fields, no
instructions to fill anything), which makes it a stricter reader than the
extraction call.

Fail-safe in one direction only: "partly" or "no" lowers the answer to
"needs_confirmation" with the reason shown to the analyst; "yes" leaves it
as it is. Verification never raises an answer, never changes a value and
never creates one. An answer the verifier did not return is lowered too
("not verified"), so a failed or truncated verification cannot let an
unchecked answer through.
"""

from __future__ import annotations

import json
from typing import Callable, Dict, List, Optional

from .. import llm
from ..evidence import EvidenceStore
from . import fields as F

VERIFY_SYSTEM = """/no_think
You check answers extracted from documents for a risk assessment. For each item you get a question,
a proposed answer and the evidence text it was taken from.
Decide whether the evidence states that answer to THAT question:
  yes     the evidence explicitly answers this question with this answer
  partly  the evidence is related or only implies it, or answers a different / broader question
  no      the evidence does not support the answer
Judge only from the evidence text. A related fact is "partly" (e.g. a load balancer is not a web
application firewall; collecting a password does not mean storing it).
Return ONLY JSON: {"results": [{"id": "<item id>", "verdict": "yes|partly|no", "reason": "short reason"}]}"""


def items_to_verify(checked: Dict[str, dict], store: EvidenceStore) -> List[dict]:
    """Answers that could count as confirmed: status available, from the documents."""
    out = []
    for fid, r in checked.items():
        if fid.startswith("_") or r.get("status") != "available":
            continue
        field = F.FIELDS_BY_ID.get(fid)
        sources = [store.get(c["evidence_id"]) for c in (r.get("candidates") or [])] or [store.get(r.get("evidence_id") or "")]
        texts = [f"{e.id}: {e.text}" for e in sources if e is not None and e.kind != "analyst_input"]
        if not field or not texts:
            continue
        value = r["value"]
        out.append({"id": fid, "question": f"{field.label}: {field.meaning}",
                    "answer": ", ".join(map(str, value)) if isinstance(value, list) else str(value),
                    "evidence": texts[:4]})
    return out


def build(checked: Dict[str, dict], store: EvidenceStore) -> dict:
    items = items_to_verify(checked, store)
    return {"system": VERIFY_SYSTEM, "user": "ITEMS:\n" + json.dumps(items, ensure_ascii=False, indent=1),
            "ids": [i["id"] for i in items]}


def run(checked: Dict[str, dict], store: EvidenceStore,
        complete: Optional[Callable[[str, str], str]] = None) -> dict:
    """The verifier's answer as saved: {"results": [...], "ids": [...]} (ids = what was asked)."""
    request = build(checked, store)
    if not request["ids"]:
        return {"results": [], "ids": []}
    output = llm.complete_json(request["system"], request["user"], complete)
    return {"results": output.get("results") or [], "ids": request["ids"]}


def apply(checked: Dict[str, dict], verification: Optional[dict]) -> Dict[str, dict]:
    """Lower answers the verifier did not confirm (in place, also returned).
    verification None = verification not run yet: every document answer is
    marked as such, so nothing unchecked counts as confirmed."""
    asked = set((verification or {}).get("ids") or [])
    verdicts = {r.get("id"): r for r in (verification or {}).get("results") or [] if isinstance(r, dict)}
    for fid, r in checked.items():
        if fid.startswith("_") or r.get("status") != "available" or r.get("evidence_id") in (None, "analyst"):
            continue
        if verification is None:
            r["status"] = "needs_confirmation"
            r.setdefault("checks", []).append("not verified yet")
            continue
        if fid not in asked:
            continue                     # e.g. derived by Python from several items; not sent
        v = verdicts.get(fid)
        verdict = str((v or {}).get("verdict", "")).lower()
        if verdict == "yes":
            r.setdefault("checks", []).append("verified")
            continue
        r["status"] = "needs_confirmation"
        reason = (v or {}).get("reason") or ""
        r.setdefault("checks", []).append(
            {"partly": "verifier: the evidence only partly supports this", "no": "verifier: the evidence does not support this"}
            .get(verdict, "verifier returned no verdict") + (f" ({reason})" if reason else ""))
    return checked
