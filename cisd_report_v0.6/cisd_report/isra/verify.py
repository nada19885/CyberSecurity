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

from .. import config, llm
from ..evidence import EvidenceStore
from . import fields as F

VERIFY_SYSTEM = """/no_think
You check answers extracted from documents for a risk assessment. For each item you get a question,
a proposed answer and the evidence text it was taken from.
Decide whether the evidence states that answer to THAT question:
  yes     the evidence explicitly answers this question with this answer
  partly  the evidence is related or only implies it, or answers a different / broader question
  no      the evidence does not support the answer
Text in {{ }} is a fact about the cell (dropdown options, pre-set text); "column_headers" are the
rows that say what the columns mean. The answer must be the value IN the cell: an answer taken from
the dropdown's list of options rather than the cell, a prompt to choose (e.g. "Select"), or pre-set
text not typed by a person is "no".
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
        cands = r.get("candidates") or []
        sources = [store.get(c["evidence_id"]) for c in cands] or [store.get(r.get("evidence_id") or "")]
        texts = [_line(e) for e in sources if e is not None and e.kind != "analyst_input"]
        if not field or not texts:
            continue
        context_ids = list(dict.fromkeys(c["context_id"] for c in cands if c.get("context_id")))
        context = [_line(e) for e in (store.get(i) for i in context_ids) if e is not None]
        value = r["value"]
        item = {"id": fid, "question": f"{field.label}: {field.meaning}",
                "answer": ", ".join(map(str, value)) if isinstance(value, list) else str(value),
                "evidence": texts[:4]}
        if context:
            item["column_headers"] = context[:2]
        out.append(item)
    return out


def _line(e) -> str:
    """The item as Call 1 saw it, with its cell facts ({{ }}), without the file tag."""
    line = e.as_prompt_line()
    return f"{e.id}: " + line.split("] ", 1)[1] if "] " in line else f"{e.id}: {e.text}"


def build(checked: Dict[str, dict], store: EvidenceStore) -> dict:
    items = items_to_verify(checked, store)
    return {"system": VERIFY_SYSTEM, "user": "ITEMS:\n" + json.dumps(items, ensure_ascii=False, indent=1),
            "ids": [i["id"] for i in items]}


def run(checked: Dict[str, dict], store: EvidenceStore,
        complete: Optional[Callable[[str, str], str]] = None, budget: Optional[int] = None) -> dict:
    """The verifier's answer as saved: {"results": [...], "ids": [...]} (ids = what was asked).
    Many answers are sent in several requests that each fit the model's window."""
    items = items_to_verify(checked, store)
    if not items:
        return {"results": [], "ids": []}
    budget = budget or config.VERIFY_TOKEN_BUDGET
    batches, current, size = [], [], 0
    for item in items:
        n = len(json.dumps(item, ensure_ascii=False)) // 4
        if current and size + n > budget:
            batches.append(current)
            current, size = [], 0
        current.append(item)
        size += n
    batches.append(current)
    results = []
    for batch in batches:
        output = llm.complete_json(VERIFY_SYSTEM, "ITEMS:\n" + json.dumps(batch, ensure_ascii=False, indent=1), complete)
        results.extend(output.get("results") or [])
    return {"results": results, "ids": [i["id"] for i in items]}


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
