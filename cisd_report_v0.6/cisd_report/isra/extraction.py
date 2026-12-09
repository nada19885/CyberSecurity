"""The extraction pipeline in one place (web app, notebook and tests use it).

    outputs = run(store)                         # LLM Call 1 + verification (2 requests)
    checked = assemble(store, outputs, analyst)  # pure Python, repeatable

run() talks to the model; assemble() only re-applies the checks to the saved
model outputs, so the same saved outputs always give the same result, and a
change in the checks applies to old assessments when they are reopened.

Order inside assemble():
  1. check every statement against the evidence (validation.check_answers)
  2. data elements -> confidentiality / card data (derived), template relations
  3. independent verification lowers what it could not confirm (verify.apply)
  4. the analyst's answers replace anything above (validation.apply_analyst_input)
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from .. import llm, validation
from ..evidence import EvidenceStore
from . import derived, fields, prompts, verify


def run(store: EvidenceStore, complete: Optional[Callable[[str, str], str]] = None) -> dict:
    """Call 1 on every part of the evidence (one request per part, see
    prompts.split_evidence), merged, then the independent verification."""
    parts = prompts.split_evidence(store)
    outputs = []
    for n, items in enumerate(parts, start=1):
        call1 = prompts.build_call1(store, items, part=(n, len(parts)))
        outputs.append(llm.complete_json(call1["system"], call1["user"], complete))
    output = merge_call1(outputs)
    checked = _checked(store, output)
    verification = verify.run(checked, store, complete)
    return {"call1": output, "verification": verification, "parts": len(parts)}


def merge_call1(outputs: List[dict]) -> dict:
    """One Call 1 answer from the answers of several parts.

    Every statement (candidate) of every part is kept, so validation compares
    them as usual: parts that agree confirm each other, parts that disagree
    make the field "conflicting" for the analyst. A field is "found" if any
    part found it. Repeated statements (same value from the same item, e.g. a
    header row shown in two parts) are kept once."""
    if len(outputs) == 1:
        return outputs[0]
    fields_out: Dict[str, dict] = {}
    order: List[str] = []
    elements, seen_elements = [], set()
    for out in outputs:
        for row in (out or {}).get("fields") or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            fid = row["id"]
            if fid not in fields_out:
                fields_out[fid] = {"id": fid, "status": "missing", "note": "", "candidates": []}
                order.append(fid)
            merged = fields_out[fid]
            cands = validation.candidates_of(row)
            if cands or row.get("status") == "found":
                merged["status"] = "found"
            have = {(validation.value_key(c.get("value")), c.get("evidence_id")) for c in merged["candidates"]}
            for c in cands:
                k = (validation.value_key(c.get("value")), c.get("evidence_id"))
                if k not in have:
                    merged["candidates"].append(c)
                    have.add(k)
            note = (row.get("note") or "").strip()
            if note and note not in merged["note"]:
                merged["note"] = (merged["note"] + " " + note).strip()
        for d in (out or {}).get("data_elements") or []:
            if not isinstance(d, dict):
                continue
            k = (str(d.get("element", "")).strip().lower(), d.get("evidence_id"))
            if k not in seen_elements:
                seen_elements.add(k)
                elements.append(d)
    return {"fields": [fields_out[f] for f in order], "data_elements": elements}


def _checked(store: EvidenceStore, call1_output: dict) -> Dict[str, dict]:
    checked = validation.check_answers(call1_output, store, fields.ALL_FIELDS)
    derived.merge(checked, derived.derive(call1_output, store))
    derived.consistency(checked)
    return checked


def assemble(store: EvidenceStore, outputs: dict, analyst: Optional[Dict[str, object]] = None,
             with_proposed: bool = False):
    """Checked answers for every field. with_proposed=True also returns the
    answers before the analyst's input (to show what the documents said)."""
    checked = _checked(store, (outputs or {}).get("call1") or {"fields": []})
    verify.apply(checked, (outputs or {}).get("verification"))
    proposed = {k: dict(v) for k, v in checked.items()}
    validation.apply_analyst_input(checked, analyst or {}, fields.ALL_FIELDS)
    return (checked, proposed) if with_proposed else checked
