"""Step 4: check LLM Call 1's answers before anything uses them.

General checks only: nothing depends on how a particular questionnaire or
document is laid out or worded.

For each field the model returns every statement it found (candidates).
Each candidate is checked:
  - the cited evidence item must exist and contain the quote (whitespace,
    quote marks, case and "..." shortening ignored). If the quote is in
    exactly one OTHER item, that item is used (wrong number). Otherwise the
    candidate is dropped;
  - the value must be one of the field's allowed values;
  - a value equal to the cell's pre-set form text (a formula that only copies
    hidden cells, see parsers/excel.py) is not an answer: dropped.
Then, per field:
  - no verified candidate          -> "missing"   (missing = UNKNOWN, never "No")
  - verified candidates disagree   -> "conflicting" (the documents disagree), for ANY field
  - only values outside the list   -> "invalid_value"
  - otherwise the value stands, but becomes "needs_confirmation" when:
      the documents only imply it; it rests on a "reference" item or an image
      description; the quote appears in several items; for text / number
      fields, words of the value are not in the cited items.
Afterwards each remaining answer is verified independently (isra/verify.py),
which can only lower an answer to "needs_confirmation", never raise it.
The analyst confirms or corrects; their answer always wins.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from .evidence import EvidenceStore

STATUSES = ("available", "needs_confirmation", "invalid_value", "conflicting", "missing")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_QUOTES)).strip().lower()


def _words(text: str) -> List[str]:
    # "1,800" and "1800" are the same number
    return re.findall(r"[a-z0-9]{3,}", re.sub(r"(?<=\d),(?=\d{3}\b)", "", _norm(text)))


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


def _find_unique(store: EvidenceStore, quote: Optional[str]) -> Optional[str]:
    """The ID of the ONE content item containing the quote, else None."""
    if not quote or not str(quote).strip():
        return None
    q = _norm(quote)
    hits = [e.id for e in store if e.kind == "content" and q in _norm(e.text)]
    return hits[0] if len(hits) == 1 else None


def _candidates(row: dict) -> List[dict]:
    """The statements given for a field, in the new format (candidates) or the
    older one (value / evidence_id / quote)."""
    cands = [c for c in (row.get("candidates") or []) if isinstance(c, dict)]
    if not cands and row.get("evidence_id") is not None:
        cands = [{"value": row.get("value"), "evidence_id": row.get("evidence_id"), "quote": row.get("quote")}]
    if row.get("status") == "needs_confirmation":          # older format: the model was unsure
        cands = [{**c, "implied": True} for c in cands]
    return cands


def _key(value) -> str:
    return json.dumps(sorted(value) if isinstance(value, list) else value, default=str)


# used when merging the answers of several Call 1 parts (isra/extraction.py)
candidates_of = _candidates
value_key = _key


def check_answers(llm_output: dict, store: EvidenceStore, fields: List) -> Dict[str, dict]:
    """llm_output = {"fields": [{"id", "status", "note", "candidates": [{"value", "evidence_id", "quote",
    "implied"}]}], "data_elements": [...]}. Returns {field_id: checked answer} for EVERY field."""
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
        row = returned.get(field.id) or {}
        cands = _candidates(row)
        if not cands:
            out[field.id] = _empty(field.id, row.get("note") or "Not mentioned in any evidence.")
            continue
        checks: List[str] = []
        verified = []
        for c in cands:
            eid, note = verify_quote(store, c.get("evidence_id"), c.get("quote"))
            ev = store.get(_resolve_id(store, c.get("evidence_id")) or "")
            if eid is None and ev is not None and ev.kind == "image_description":
                eid, note = ev.id, "image evidence: quote cannot be checked word for word"
            if eid is None:
                checks.append(f"statement dropped: {note}")
                continue
            if note:
                checks.append(note)
            try:
                value, invalid = _normalise_value(field, c.get("value")), None
            except ValueError as error:
                value, invalid = c.get("value"), str(error)
            if value is None:
                continue
            ev = store.get(eid)
            presets = {_norm(p) for p in ((ev.meta or {}).get("preset_values") or [])} if ev else set()
            if presets and _norm(_show(value)) in presets:
                # the cell shows text the form fills in by itself (a formula copying hidden
                # cells), not something a person typed: the question is unanswered
                checks.append(f"statement dropped: '{_show(value)}' in {eid} is pre-set text of the form, "
                              "not an answer")
                continue
            context = _resolve_id(store, c.get("context_id"))
            verified.append({"value": value, "evidence_id": eid, "quote": c.get("quote"),
                             "implied": bool(c.get("implied")), "invalid": invalid,
                             "context_id": context if context and store.get(context) else None})
        if not verified:
            out[field.id] = _empty(field.id, "Answer dropped: " + ("; ".join(checks) or "no value"))
            continue

        valid = [v for v in verified if not v["invalid"]]
        result = {"field_id": field.id, "note": row.get("note") or "", "checks": checks,
                  "candidates": [{k: v[k] for k in ("value", "evidence_id", "quote", "context_id")
                                  if v.get(k) is not None or k != "context_id"} for v in verified]}
        distinct = list(dict.fromkeys(_key(v["value"]) for v in valid))
        if len(distinct) > 1:
            result.update(status="conflicting", value=None, evidence_id=valid[0]["evidence_id"], quote=None)
            result["checks"].append("the documents give different answers: "
                                    + " / ".join(f"{_show(v['value'])} ({v['evidence_id']})" for v in valid))
            out[field.id] = result
            continue
        if not valid:
            first = verified[0]
            result.update(status="invalid_value", value=first["value"], evidence_id=first["evidence_id"],
                          quote=first["quote"])
            result["checks"].append(first["invalid"])
            out[field.id] = result
            continue

        agreeing = valid
        chosen = agreeing[0]
        result.update(status="available", value=chosen["value"], evidence_id=chosen["evidence_id"],
                      quote=chosen["quote"])
        doubts = []
        if any(v["invalid"] for v in verified):
            doubts.append("another statement gives a value outside the allowed list")
        if all(v["implied"] for v in agreeing):
            doubts.append("the documents only imply this answer")
        kinds = {store.get(v["evidence_id"]).kind for v in agreeing if store.get(v["evidence_id"])}
        if kinds and kinds <= {"reference", "image_description"}:
            doubts.append("based on " + " / ".join(sorted(kinds)) + " evidence")
        if len(agreeing) == 1 and chosen["quote"]:
            hits = [e.id for e in store if _norm(chosen["quote"]) in _norm(e.text)]
            if len(hits) > 1:
                doubts.append(f"quote is not specific: it appears in {len(hits)} items ({', '.join(hits[:5])})")
        if field.type in ("text", "number"):
            source = set()
            for v in agreeing:
                ev = store.get(v["evidence_id"])
                if ev is not None and ev.kind != "analyst_input":
                    source |= set(_words(ev.text))
            absent = [w for w in _words(_show(chosen["value"])) if w not in source] if source else []
            if absent:
                doubts.append(f"words not in the cited items: {', '.join(absent[:8])}")
        if doubts:
            result["status"] = "needs_confirmation"
            result["checks"] += doubts
        out[field.id] = result

    if unknown:
        out["_unknown_fields"] = {"field_id": "_unknown_fields", "ids": unknown}
    return out


def _show(value) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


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
