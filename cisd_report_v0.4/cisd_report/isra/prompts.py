"""LLM Call 1 prompt: map all evidence to all ISRA fields in one request.

The prompt gives the model the field definitions and allowed values, the
status rules, and every evidence item with its ID. It forbids findings,
ratings and guesses. The answer is JSON checked by validation.check_answers.
"""

from __future__ import annotations

from ..evidence import EvidenceStore
from . import fields

CALL1_SYSTEM = """/no_think
You map evidence to report fields for a BSF CISD Information Security Risk Assessment.
Use ONLY the evidence given. Never guess, never use outside knowledge.
If no evidence mentions a field, its status is "missing".
Missing information is UNKNOWN: it is never "No" and never a finding.
Do not propose findings. Do not compute ratings or criticality.
Evidence marked "reference" explains the questionnaire (definitions, policy);
it is never the application's answer.
"(not answered)" in the evidence means the question exists but has no answer: status "missing".

STATUS RULES
available          - stated clearly in the evidence; value is in the allowed list
needs_confirmation - only implied, derived from several items, or from an image description
invalid_value      - the evidence gives a value outside the allowed list (copy it as given)
conflicting        - two pieces of evidence disagree: list each under "candidates"
missing            - nothing mentions it

For every answer give evidence_id and quote. evidence_id is the E-number of ONE item (e.g. E12),
never a file name. The quote is copied exactly from that item and must include the item's label
together with its answer (e.g. "ArcSight | Integration Present?: Yes"), not the answer alone.

ANSWER ONLY THE EXACT QUESTION
- A related fact is not an answer. A load balancer is not a WAF; hosting details do not prove a
  3-tier architecture; a data-element list saying passwords are collected does not prove the
  application stores them. Use needs_confirmation for a related fact, never available.
- For a question that starts with "If ..." (e.g. "If the application stores card data, is it
  encrypted?"), the condition being false is NOT an answer: status missing. Python decides NA.
Return ONLY JSON:
{"fields":[{"id":"","status":"","value":null,"evidence_id":null,"quote":null,"note":"",
            "candidates":[{"value":"","evidence_id":"","quote":""}]}]}
Return one entry for EVERY field id below, in the same order. Use [] for several values."""


def build_call1(store: EvidenceStore) -> dict:
    """{'system': ..., 'user': ...} ready for the Dataiku completion."""
    user = ("FIELDS (id | meaning | allowed values):\n" + fields.as_prompt_table()
            + "\n\nEVIDENCE:\n" + store.as_prompt_block())
    return {"system": CALL1_SYSTEM, "user": user}


def approx_tokens(text: str) -> int:
    """Rough count (about 4 characters per token) to decide whether to split."""
    return len(text) // 4
