"""Step 4: check LLM Call 1's answers before anything uses them.

For each field the LLM returned:
  - the cited evidence ID must exist (a file name given instead of an ID is
    resolved only when that file has exactly one evidence item), and the quote
    must appear in that evidence (whitespace / quote marks / case ignored).
    If not, the answer is dropped and the field becomes "missing";
  - a quote found in more than one evidence item does not show where the
    answer came from -> "needs_confirmation";
  - for text and number fields, the words of the value must appear in the
    cited evidence -> otherwise "needs_confirmation";
  - the value must be one of the field's allowed values -> else "invalid_value";
  - an answer resting on "reference" evidence or an image description
    -> "needs_confirmation";
  - one evidence item answering several different questions, at least one
    of them a control -> the control answers become "needs_confirmation"
    (typical stretch: "PAN Data: No" used as the answer to "is card data
    encrypted?", or "F5 load balancer" used as "WAF deployed");
  - fields the LLM did not return are "missing".
Missing always means UNKNOWN. It is never turned into "No".

These checks support the analyst's review. A quote that exists does not prove
the interpretation is right; the analyst still confirms.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from .evidence import EvidenceStore

STATUSES = ("available", "needs_confirmation", "invalid_value", "conflicting", "missing")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_QUOTES)).strip().lower()


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]{3,}", _norm(text))


def _normalise_value(field, value):
    """The value in its canonical form, or raise ValueError."""
    if value is None or value == "" or value == []:
        return None
    if field.type == "number":
        text = str(value).replace(",", "").strip()
        if not re.fullmatch(r"\d+(\.\d+)?", text):
            raise ValueError(f"'{value}' is not a number")
        number = float(text)
        return int(number) if number.is_integer() else number
    if field.type in ("enum", "yes_no"):
        for allowed in field.allowed:
            if _norm(allowed) == _norm(value):
                return allowed
        raise ValueError(f"'{value}' is not one of {field.allowed}")
    if field.type == "multi_enum":
        values = value if isinstance(value, list) else [v for v in re.split(r"[;,]", str(value)) if v.strip()]
        out = []
        for v in values:
            match = next((a for a in field.allowed if _norm(a) == _norm(v)), None)
            if match is None:
                raise ValueError(f"'{v}' is not one of {field.allowed}")
            out.append(match)
        return list(dict.fromkeys(out))
    if isinstance(value, list):
        return ", ".join(str(v).strip() for v in value)
    return str(value).strip()


def _empty(field_id: str, note: str = "") -> dict:
    return {"field_id": field_id, "status": "missing", "value": None, "evidence_id": None,
            "quote": None, "note": note, "checks": []}


def _resolve_id(store: EvidenceStore, evidence_id: Optional[str]) -> Optional[str]:
    """The evidence ID, or the single item of a source named instead of an ID."""
    if evidence_id and store.get(evidence_id):
        return evidence_id
    matches = [e for e in store if evidence_id and e.source_file == evidence_id]
    return matches[0].id if len(matches) == 1 else evidence_id


def _mentions(text: str, keywords: List[str]) -> bool:
    """True if the text mentions one keyword. Keywords match at a word start
    ("encrypt" matches "encrypted"); keywords of 3 characters or fewer must be
    whole words ("ad" does not match "address")."""
    t = _norm(text)
    for k in keywords:
        k = k.lower()
        pattern = r"(?<![a-z0-9])" + re.escape(k) + (r"(?![a-z0-9])" if len(k) <= 3 else "")
        if re.search(pattern, t):
            return True
    return False


def _find_unique(store: EvidenceStore, quote: Optional[str]) -> Optional[str]:
    """The ID of the ONE content item containing the quote, else None."""
    if not quote or not str(quote).strip():
        return None
    q = _norm(quote)
    hits = [e.id for e in store if e.kind == "content" and q in _norm(e.text)]
    return hits[0] if len(hits) == 1 else None


def check_answers(llm_output: dict, store: EvidenceStore, fields: List,
                  topic_keywords: Optional[Dict[str, List[str]]] = None) -> Dict[str, dict]:
    """llm_output = {"fields": [{"id", "status", "value", "evidence_id", "quote", "note",
    optional "candidates": [{"value", "evidence_id", "quote"}] for conflicts}]}.
    topic_keywords = {field_id: [words]} (isra.fields.TOPIC_KEYWORDS): the cited
    evidence must mention one of them, else the answer needs confirmation.
    Returns {field_id: checked answer} for EVERY field."""
    topic_keywords = topic_keywords or {}
    by_id = {f.id: f for f in fields}
    returned, unknown = {}, []
    for row in (llm_output or {}).get("fields", []) or []:
        fid = row.get("id")
        if fid in by_id:
            returned[fid] = row
        else:
            unknown.append(fid)

    out: Dict[str, dict] = {}
    for field in fields:
        row = returned.get(field.id)
        if not row:
            out[field.id] = _empty(field.id, "Not mentioned in any evidence.")
            continue
        row = {**row, "evidence_id": _resolve_id(store, row.get("evidence_id"))}
        status = row.get("status") if row.get("status") in STATUSES else "missing"
        result = {"field_id": field.id, "status": status, "value": None, "evidence_id": row.get("evidence_id"),
                  "quote": row.get("quote"), "note": row.get("note") or "", "checks": []}

        if status == "missing":
            out[field.id] = _empty(field.id, result["note"] or "Not mentioned in any evidence.")
            continue

        if status == "conflicting":
            candidates = []
            for cand in row.get("candidates") or []:
                cand = {**cand, "evidence_id": _resolve_id(store, cand.get("evidence_id"))}
                ok, why = _quote_ok(store, cand.get("evidence_id"), cand.get("quote"))
                if ok:
                    candidates.append(cand)
                else:
                    result["checks"].append(f"conflict candidate dropped: {why}")
            if len(candidates) >= 2:
                result["candidates"] = candidates
                out[field.id] = result
                continue
            if len(candidates) == 1:
                row = {**row, **candidates[0]}
                result.update(status="available", evidence_id=row.get("evidence_id"), quote=row.get("quote"))
                result["checks"].append("only one conflict candidate verified; treated as a single answer")
            else:
                out[field.id] = _empty(field.id, "Conflict claimed but no candidate could be verified.")
                continue

        # 1. The quote must exist in the cited evidence. If the model gave the
        #    wrong ID but the quote is in exactly one other item, use that item.
        ok, why = _quote_ok(store, row.get("evidence_id"), row.get("quote"))
        if not ok:
            found = _find_unique(store, row.get("quote"))
            if found:
                result["checks"].append(f"model cited {row.get('evidence_id')} but the quote is in {found}; using {found}")
                row = {**row, "evidence_id": found}
                result["evidence_id"] = found
                ok, why = True, ""
        evidence = store.get(row.get("evidence_id") or "")
        if not ok:
            if evidence is not None and evidence.kind == "image_description":
                result["checks"].append("image evidence: quote cannot be verified")
            else:
                out[field.id] = _empty(field.id, f"Answer dropped: {why}")
                continue

        # 2. The value must be allowed.
        try:
            result["value"] = _normalise_value(field, row.get("value"))
        except ValueError as error:
            result.update(status="invalid_value", value=row.get("value"))
            result["checks"].append(str(error))
            out[field.id] = result
            continue
        if result["value"] is None:
            out[field.id] = _empty(field.id, "Answer had no value.")
            continue

        doubts = []
        # 3. Evidence that cannot fully support an answer.
        if evidence is not None and evidence.kind in ("reference", "image_description"):
            doubts.append(f"based on {evidence.kind} evidence")
        # 4. A quote that matches several evidence items does not show where the answer came from.
        if evidence is not None and evidence.kind == "content" and row.get("quote"):
            hits = [e.id for e in store if _norm(row["quote"]) in _norm(e.text)]
            if len(hits) > 1:
                doubts.append(f"quote is not specific: it appears in {len(hits)} items ({', '.join(hits[:5])})")
        # 5. Text / number values must be found in the cited evidence.
        if evidence is not None and evidence.kind == "content" and field.type in ("text", "number"):
            source_words = set(_words(evidence.text))
            absent = [w for w in _words(str(result["value"])) if w not in source_words]
            if absent:
                doubts.append(f"value words not in {evidence.id}: {', '.join(absent[:8])}")
        # 7. The cited evidence must be about the question's topic.
        keywords = topic_keywords.get(field.id)
        if keywords and evidence is not None and evidence.kind in ("content", "reference") \
                and not _mentions(evidence.text, keywords):
            doubts.append(f"{evidence.id} does not mention the topic ({', '.join(keywords[:5])})")
        if doubts:
            result["status"] = "needs_confirmation"
            result["checks"] += doubts
        out[field.id] = result

    # 6. One evidence item answering several questions: control answers need confirmation.
    uses: Dict[str, List[str]] = {}
    for fid, r in out.items():
        if r.get("evidence_id") and r.get("status") in ("available", "needs_confirmation"):
            ev = store.get(r["evidence_id"])
            if ev is not None and ev.kind == "content":
                uses.setdefault(r["evidence_id"], []).append(fid)
    for eid, fids in uses.items():
        if len(fids) < 2:
            continue
        for fid in fids:
            if by_id[fid].group == "control" and out[fid]["status"] == "available":
                out[fid]["status"] = "needs_confirmation"
                others = ", ".join(x for x in fids if x != fid)
                out[fid]["checks"].append(f"{eid} is also used to answer {others}: check it answers this exact question")

    if unknown:
        out["_unknown_fields"] = {"field_id": "_unknown_fields", "ids": unknown}
    return out


def _quote_ok(store: EvidenceStore, evidence_id: Optional[str], quote: Optional[str]):
    evidence = store.get(evidence_id or "")
    if evidence is None:
        return False, f"evidence '{evidence_id}' does not exist"
    if evidence.kind == "analyst_input":
        return True, ""
    if not quote or not str(quote).strip():
        return False, "no quote given"
    text = _norm(evidence.text)
    if _norm(quote) in text:
        return True, ""
    # The model often shortens a long row with "..." or changes spacing around "|".
    # Accept only if every piece of the quote is in the cited evidence.
    parts = [p.strip(" .:") for p in re.split(r"\.\.\.|\u2026|\|", _norm(quote))]
    parts = [p for p in parts if len(p) >= 3]
    if parts and all(p in text for p in parts):
        return True, ""
    return False, f"quote not found in {evidence_id}"


def apply_analyst_input(checked: Dict[str, dict], inputs: Dict[str, object], fields: List) -> Dict[str, dict]:
    """Answers typed or confirmed by the analyst. They go straight into the
    answers (never through the LLM) and replace whatever was there. Values are
    still checked against the allowed list."""
    by_id = {f.id: f for f in fields}
    for fid, value in (inputs or {}).items():
        field = by_id.get(fid)
        if field is None:
            raise KeyError(f"Unknown field id '{fid}'")
        previous = checked.get(fid) or {}
        try:
            normalised = _normalise_value(field, value)
        except ValueError as error:
            checked[fid] = {"field_id": fid, "status": "invalid_value", "value": value, "evidence_id": "analyst",
                            "quote": None, "note": "Analyst input", "checks": [str(error)]}
            continue
        if normalised is None:
            checked[fid] = _empty(fid, "Left empty by the analyst.")
            continue
        checks = ["analyst input"]
        if previous.get("value") not in (None, normalised):
            checks.append(f"replaces extracted value '{previous.get('value')}' ({previous.get('status')})")
        checked[fid] = {"field_id": fid, "status": "available", "value": normalised, "evidence_id": "analyst",
                        "quote": None, "note": "Provided or confirmed by the analyst", "checks": checks}
    return checked


def confirmed_values(checked: Dict[str, dict]) -> Dict[str, object]:
    """Values the rules may use: 'available' answers only. Everything else is
    None (unknown) until the analyst confirms or supplies it."""
    return {fid: (r["value"] if r.get("status") == "available" else None)
            for fid, r in checked.items() if not fid.startswith("_")}


def verify_quote(store: EvidenceStore, evidence_id: Optional[str], quote: Optional[str]):
    """(evidence id the quote really comes from, note) or (None, reason).
    The cited item is tried first; if the quote is elsewhere in exactly one
    item, that item is used (the model gave the wrong number)."""
    evidence_id = _resolve_id(store, evidence_id)
    ok, why = _quote_ok(store, evidence_id, quote)
    if ok:
        return evidence_id, ""
    found = _find_unique(store, quote)
    if found:
        return found, f"cited {evidence_id}, quote is in {found}"
    return None, why
