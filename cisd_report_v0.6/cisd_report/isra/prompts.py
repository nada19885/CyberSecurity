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

from typing import List, Optional, Tuple

from .. import config
from ..evidence import Evidence, EvidenceStore
from . import fields

CLASSIFICATIONS = ["Public", "Internal Use", "Confidential", "Strictly Confidential"]

CALL1_SYSTEM = """/no_think
You fill the fields of a BSF CISD risk assessment template from the evidence given.
The evidence comes from questionnaires and documents of any layout, wording and language.
Use ONLY the evidence. Never guess, never use outside knowledge.

HOW THE EVIDENCE IS WRITTEN
- Each item is one row of a spreadsheet, one paragraph or one table row of a document.
- Spreadsheet rows give every cell with its address, as shown in Excel: "B15: Application Access | C15: ...".
  Read the rows like a person reading the sheet: the rows above (titles, column headers) tell you
  what each column means.
- Facts about the cells follow the row in {{ }}. They are not text of the document:
    "is a dropdown with options: ..."  the answer is the value IN the cell, never one of the options.
                                       A value that is only a prompt to choose (e.g. "Select",
                                       "Choose...", "-- please select --") means not answered.
    "shows pre-set text ... (not typed by a person)"  the form's default text: not answered.
- Rows that only explain the form (instructions, definitions, policy or classification tables,
  document control / version history, the questionnaire's author or reviewer) are never the
  application's answer.

FOR EACH FIELD
- status "found" if at least one evidence item states the answer, else "missing".
- candidates: EVERY statement that answers the field, one per evidence item, even if they agree,
  and ESPECIALLY if they disagree. Each candidate has:
    value        in the field's allowed values (copy a value outside them as written)
    evidence_id  the E-number of ONE item (e.g. E12), never a file name
    quote        copied exactly from that item's text (never from the {{ }} part), containing the
                 question / label and its answer, with the cell addresses (e.g. "B15: Application
                 Access | C15: Internal Application")
    context_id   optional: the E-number of the header row that says what the columns mean, when
                 the item alone does not show it (e.g. a table row "B7: Account Numbers | C7: Yes")
- If an answer is built from several items (e.g. a description in two rows), give one candidate per
  item with the same value.
- Missing information is UNKNOWN: never write "No" because nothing was said.
- A related fact is not an answer. Answer only the exact question asked; when the evidence only
  implies the answer, still give the candidate and set "implied": true.
- Evidence marked "reference" explains the questionnaire; it is never the application's answer.
- For a question that starts with "If ..." where the condition is false, the field is missing.
- Do not propose findings, ratings or criticality.

DATA ELEMENTS
List every data element the evidence says the application collects, stores or processes (or says it
does not), from any table, list or sentence:
  element, collected (Yes / No), classification (one of: Public, Internal Use, Confidential,
  Strictly Confidential, or null if not stated), card_data (true if it is payment-card data such as
  card number / PAN), evidence_id, quote. A data element whose answer is not given (empty, a prompt
  such as "Select", or pre-set text) is not listed.

Return ONLY JSON:
{"fields": [{"id": "<field id>", "status": "found|missing", "note": "",
             "candidates": [{"value": "...", "evidence_id": "E1", "quote": "...", "implied": false,
                             "context_id": null}]}],
 "data_elements": [{"element": "...", "collected": "Yes", "classification": "Confidential",
                    "card_data": false, "evidence_id": "E2", "quote": "..."}]}
Return one entry for EVERY field id below, in the same order. Use a list for several values."""

PART_NOTE = ("\n\nThis is part {n} of {total} of the evidence. Answer only from the evidence below; "
             "the other parts are read separately and merged by Python.")


def build_call1(store: EvidenceStore, items: Optional[List[Evidence]] = None,
                part: Optional[Tuple[int, int]] = None) -> dict:
    """{'system': ..., 'user': ...} ready for the Dataiku completion.
    items = a part of the evidence (see split_evidence); default all of it."""
    user = ("FIELDS (id | meaning | allowed values):\n" + fields.as_prompt_table()
            + "\n\nEVIDENCE:\n" + store.as_prompt_block(items))
    system = CALL1_SYSTEM + (PART_NOTE.format(n=part[0], total=part[1]) if part and part[1] > 1 else "")
    return {"system": system, "user": user}


def split_evidence(store: EvidenceStore, budget: Optional[int] = None, context_rows: int = 3) -> List[List[Evidence]]:
    """The evidence in parts that each fit the model's window.

    Parts follow the files and sheets: a sheet (or document) is never split
    while it fits a part. A sheet larger than a part is cut by rows, and every
    later piece repeats the sheet's first rows (its titles and column headers)
    so the model still knows what the columns mean. Order is kept."""
    budget = budget or config.EVIDENCE_TOKEN_BUDGET
    groups: List[List[Evidence]] = []
    for item in store:
        key = (item.source_file, (item.meta or {}).get("sheet"))
        if groups and (groups[-1][0].source_file, (groups[-1][0].meta or {}).get("sheet")) == key:
            groups[-1].append(item)
        else:
            groups.append([item])

    def size(items: List[Evidence]) -> int:
        return sum(approx_tokens(i.as_prompt_line()) + 1 for i in items)

    pieces: List[List[Evidence]] = []
    for group in groups:
        if size(group) <= budget:
            pieces.append(group)
            continue
        head = group[:context_rows]
        current: List[Evidence] = []
        for item in group:
            if current and size(current) + size([item]) > budget:
                pieces.append(current)
                current = list(head) if size(head) < budget // 2 else []
            if item not in current:
                current.append(item)
        if current:
            pieces.append(current)

    parts: List[List[Evidence]] = []
    for piece in pieces:
        if parts and size(parts[-1]) + size(piece) <= budget:
            parts[-1].extend(piece)
        else:
            parts.append(list(piece))
    return parts or [[]]


def approx_tokens(text: str) -> int:
    """Rough count (about 4 characters per token) to decide whether to split."""
    return len(text) // 4
