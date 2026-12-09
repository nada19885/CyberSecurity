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

from typing import Callable, Dict, Optional

from .. import llm, validation
from ..evidence import EvidenceStore
from . import derived, fields, prompts, verify


def run(store: EvidenceStore, complete: Optional[Callable[[str, str], str]] = None) -> dict:
    call1 = prompts.build_call1(store)
    output = llm.complete_json(call1["system"], call1["user"], complete)
    checked = _checked(store, output)
    verification = verify.run(checked, store, complete)
    return {"call1": output, "verification": verification}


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
