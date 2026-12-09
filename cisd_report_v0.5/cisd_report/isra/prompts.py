"""LLM Call 1 prompt: map all evidence to all template fields in one request.

General by design: nothing here depends on how a particular questionnaire or
document is laid out or worded. The model gets the template's fields (meaning
and allowed values) and every evidence item with its ID, from whatever files
were uploaded, and returns:

  fields         for every field, EVERY statement found about it (candidates),
                 each with its own evidence id and exact quote. Python decides
                 "documents disagree" by comparing the candidates; the model
                 does not have to notice the disagreement itself.
  data_elements  the data the application collects / stores / processes, with
                 the classification and whether it is payment-card data, found
                 in any format (a table, a list, a sentence). Python works out
                 confidentiality and card data from this list.

The answer is checked by validation.check_answers, then each answer is
independently verified (isra/verify.py) before it can count as confirmed.
"""

from __future__ import annotations

from ..evidence import EvidenceStore
from . import fields

CLASSIFICATIONS = ["Public", "Internal Use", "Confidential", "Strictly Confidential"]

CALL1_SYSTEM = """/no_think
You fill the fields of a BSF CISD risk assessment template from the evidence given.
The evidence comes from questionnaires and documents of any layout and wording.
Use ONLY the evidence. Never guess, never use outside knowledge.

FOR EACH FIELD
- status "found" if at least one evidence item states the answer, else "missing".
- candidates: EVERY statement that answers the field, one per evidence item, even if they agree,
  and ESPECIALLY if they disagree. Each candidate has:
    value        in the field's allowed values (copy a value outside them as written)
    evidence_id  the E-number of ONE item (e.g. E12), never a file name
    quote        copied exactly from that item, containing the question / label and its answer
- If an answer is built from several items (e.g. a description in two rows), give one candidate per
  item with the same value.
- Missing information is UNKNOWN: never write "No" because nothing was said.
- A related fact is not an answer. Answer only the exact question asked; when the evidence only
  implies the answer, still give the candidate and set "implied": true.
- Evidence marked "reference" explains the questionnaire; it is never the application's answer.
- "(not answered)" means the question exists without an answer: missing.
- For a question that starts with "If ..." where the condition is false, the field is missing.
- Do not propose findings, ratings or criticality.

DATA ELEMENTS
List every data element the evidence says the application collects, stores or processes (or says it
does not), from any table, list or sentence:
  element, collected (Yes / No), classification (one of: Public, Internal Use, Confidential,
  Strictly Confidential, or null if not stated), card_data (true if it is payment-card data such as
  card number / PAN), evidence_id, quote.

Return ONLY JSON:
{"fields": [{"id": "<field id>", "status": "found|missing", "note": "",
             "candidates": [{"value": "...", "evidence_id": "E1", "quote": "...", "implied": false}]}],
 "data_elements": [{"element": "...", "collected": "Yes", "classification": "Confidential",
                    "card_data": false, "evidence_id": "E2", "quote": "..."}]}
Return one entry for EVERY field id below, in the same order. Use a list for several values."""


def build_call1(store: EvidenceStore) -> dict:
    """{'system': ..., 'user': ...} ready for the Dataiku completion."""
    user = ("FIELDS (id | meaning | allowed values):\n" + fields.as_prompt_table()
            + "\n\nEVIDENCE:\n" + store.as_prompt_block())
    return {"system": CALL1_SYSTEM, "user": user}


def approx_tokens(text: str) -> int:
    """Rough count (about 4 characters per token) to decide whether to split."""
    return len(text) // 4
