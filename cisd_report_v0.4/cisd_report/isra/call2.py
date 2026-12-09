"""LLM Call 2: draft the wording of findings that have no CISD standard text.

When it runs
  After the rule-based findings are known (findings.build). Only findings
  WITHOUT standard wording are sent; the template's five sample findings keep
  their approved text unchanged.

What the model gets, per finding
  the control question, the confirmed (non-compliant) answer, the evidence
  item(s) behind that answer, and a few facts about the application
  (name, access, nature, data classification, criticality). The five standard
  findings are given as style examples.

What the model may do
  write title, risk description, impact statement and recommendation, in the
  examples' style, for the findings it is given. It may NOT add findings,
  change ratings, cite policies / standards / regulations, or use facts it
  was not given.

What Python checks afterwards (each problem makes the draft "needs_review")
  - a finding the model invented is dropped; a finding it skipped keeps the
    placeholder;
  - every part must be present and not too long;
  - no policy / standard / regulation reference (policy references are left
    blank by decision; the analyst adds them if needed);
  - every number in the text must appear in the facts given (no invented
    "90 days", "AES-256", ...);
  - every product or tool name in CamelCase / CAPITALS must appear in the facts.

The analyst approves each draft (as is, or edited) before it is used:
approved drafts become `overrides` for findings.build. Nothing the model
writes reaches the report without that approval.
"""

from __future__ import annotations

import json
import re
from typing import Callable, Dict, Iterable, List, Optional

from .. import llm
from ..evidence import EvidenceStore
from .fields import FIELDS_BY_ID
from .findings_catalog import CATALOG

PARTS = ("title", "risk_description", "impact_statement", "recommendation")
MAX_LEN = {"title": 120, "risk_description": 600, "impact_statement": 900, "recommendation": 900}

REFERENCE_WORDS = re.compile(
    r"\b(polic(y|ies)|standards?|regulat\w*|SAMA|ISO|NIST|PCI[- ]?DSS|OWASP|CIS\b|framework|"
    r"clause|article|section\s+\d|circular|guideline)", re.I)

CALL2_SYSTEM = """/no_think
You write findings for a BSF CISD Information Security Risk Assessment report.

For EACH finding given, write four parts, in the same style and length as the EXAMPLES:
  title             one short sentence stating the gap, ending with a full stop
  risk_description  1-2 sentences: what was observed
  impact_statement  1-3 sentences: what could happen because of it
  recommendation    1-3 actions, one per line (separate lines with \\n)

STRICT RULES
- Use ONLY the facts given for the finding and the application facts. No outside facts.
- Do not mention any policy, standard, regulation, framework, circular or clause.
- Do not write numbers, products, tools or names that are not in the facts.
- Do not add findings. Return exactly one entry per finding id given, with the same id.
- Do not rate impact, likelihood or severity.
- Plain professional English. No markdown, no bullets characters.

Return ONLY JSON:
{"findings": [{"id": "<finding id>", "title": "...", "risk_description": "...",
               "impact_statement": "...", "recommendation": "..."}]}"""


def needs_wording(findings: List[dict]) -> List[dict]:
    return [f for f in findings if not f.get("standard_wording")]


def _question(field) -> str:
    """The control question only. field.meaning also holds guidance written
    for LLM Call 1 (e.g. "TLS or HTTPS is NOT encryption at rest"); that
    guidance is not a fact about the application and must not end up in a finding."""
    q = field.meaning
    return q[: q.index("?") + 1] if "?" in q else field.label


def _facts_for(f: dict, checked: Dict[str, dict], store: EvidenceStore) -> List[str]:
    field = FIELDS_BY_ID.get(f["field_id"])
    facts = [f"Control ({f['section']}): {_question(field) if field else f['field_id']}",
             f"Confirmed answer: {f['answer']}"]
    r = checked.get(f["field_id"]) or {}
    ev = store.get(r.get("evidence_id") or "")
    if ev is not None:
        facts.append(f"Evidence {ev.id}: {ev.text}")
    elif r.get("evidence_id") == "analyst":
        facts.append("Source: answer provided by the analyst.")
    return facts


APP_FACT_FIELDS = ("app_name", "app_access", "app_nature", "intended_users", "confidentiality")


def build_prompt(findings: List[dict], checked: Dict[str, dict], store: EvidenceStore,
                 answers: Dict[str, object], valuation: dict) -> dict:
    """{"system", "user", "facts": {finding id: text the drafts are checked against}}"""
    todo = needs_wording(findings)
    app = []
    for fid in APP_FACT_FIELDS:
        v = answers.get(fid)
        if v not in (None, "", []):
            app.append(f"{FIELDS_BY_ID[fid].label}: {', '.join(v) if isinstance(v, list) else v}")
    if valuation.get("level") not in (None, "Pending"):
        app.append(f"Application criticality: {valuation['level']}")
    examples = [{k: e[k] for k in PARTS} for e in CATALOG.values()]
    items, facts = [], {}
    for f in todo:
        lines = _facts_for(f, checked, store)
        items.append({"id": f["field_id"], "risk_area": f.get("risk_area", ""), "facts": lines})
        facts[f["field_id"]] = "\n".join(lines + app)
    user = ("EXAMPLES (approved CISD wording, copy the style, not the content):\n"
            + json.dumps(examples, ensure_ascii=False, indent=1)
            + "\n\nAPPLICATION FACTS:\n" + "\n".join(app or ["(none confirmed)"])
            + "\n\nFINDINGS TO WRITE:\n" + json.dumps(items, ensure_ascii=False, indent=1))
    return {"system": CALL2_SYSTEM, "user": user, "facts": facts}


def _numbers(text: str) -> List[str]:
    return re.findall(r"\d+(?:\.\d+)?", text)


def _names(text: str) -> List[str]:
    """Product / tool-like words: CamelCase (ArcSight) or ALL CAPS of 2+ letters (WAF, SIEM)."""
    return re.findall(r"\b(?:[A-Z][a-z]+[A-Z]\w*|[A-Z]{2,}[A-Z0-9]*)\b", text)


def _allowed_names() -> set:
    common = {"BSF", "CISD", "MFA", "OTP", "IT", "ISRA", "SMS", "COTS", "ID", "URL", "IP", "API", "UAT", "DRC"}
    return common


def check(output: dict, prompt: dict) -> Dict[str, dict]:
    """Python checks of the drafts. Returns {finding id: {"status", "draft", "checks"}}
    for every finding that was sent; status is draft / needs_review / not_drafted."""
    expected = prompt["facts"]
    returned = {}
    dropped = []
    for row in (output or {}).get("findings", []) or []:
        fid = row.get("id")
        if fid in expected:
            returned[fid] = row
        else:
            dropped.append(fid)
    result: Dict[str, dict] = {}
    allowed_names = _allowed_names()
    for fid, facts in expected.items():
        row = returned.get(fid)
        if not row:
            result[fid] = {"status": "not_drafted", "draft": {}, "checks": ["the model returned no text for this finding"]}
            continue
        draft, checks = {}, []
        fact_numbers = set(_numbers(facts))
        fact_words = facts.lower()
        for part in PARTS:
            text = re.sub(r"[ \t]+", " ", str(row.get(part) or "")).strip()
            text = re.sub(r"^\s*[-*•]\s*", "", text, flags=re.M)        # stray bullet characters
            if not text:
                checks.append(f"{part}: missing")
                continue
            if len(text) > MAX_LEN[part]:
                checks.append(f"{part}: too long ({len(text)} characters)")
            ref = REFERENCE_WORDS.search(text)
            if ref:
                checks.append(f"{part}: mentions '{ref.group(0)}' (references are not added by the tool)")
            extra_numbers = [n for n in _numbers(text) if n not in fact_numbers]
            if extra_numbers:
                checks.append(f"{part}: numbers not in the facts: {', '.join(extra_numbers)}")
            extra_names = [n for n in _names(text) if n not in allowed_names and n.lower() not in fact_words]
            if extra_names:
                checks.append(f"{part}: names not in the facts: {', '.join(dict.fromkeys(extra_names))}")
            draft[part] = text
        if draft.get("title") and not draft["title"].endswith("."):
            draft["title"] += "."
        status = "draft" if not checks else "needs_review"
        if len(draft) < len(PARTS):
            status = "needs_review"
        result[fid] = {"status": status, "draft": draft, "checks": checks}
    if dropped:
        result["_dropped"] = {"status": "dropped", "ids": dropped,
                              "checks": ["the model returned findings that were not asked for; they were dropped"]}
    return result


def run(findings: List[dict], checked: Dict[str, dict], store: EvidenceStore, answers: Dict[str, object],
        valuation: dict, complete: Optional[Callable[[str, str], str]] = None) -> Dict[str, dict]:
    """Build the prompt, call the model (Dataiku LLM Mesh unless `complete` is
    given), check the drafts. No request is sent when nothing needs wording."""
    prompt = build_prompt(findings, checked, store, answers, valuation)
    if not prompt["facts"]:
        return {}
    output = llm.complete_json(prompt["system"], prompt["user"], complete)
    return check(output, prompt)


def to_overrides(drafts: Dict[str, dict], approved: Iterable[str],
                 edits: Optional[Dict[str, dict]] = None) -> Dict[str, dict]:
    """The analyst's decision -> overrides for findings.build.

    approved: finding ids whose draft the analyst accepts.
    edits:    {finding id: {part: text}} the analyst changed (applied on top of the draft).
    Only complete texts (all four parts) are used; anything else keeps the placeholder."""
    edits = edits or {}
    out = {}
    for fid in approved:
        d = dict((drafts.get(fid) or {}).get("draft") or {})
        d.update({k: v for k, v in (edits.get(fid) or {}).items() if v})
        if all(d.get(p) for p in PARTS):
            out[fid] = {**{p: d[p] for p in PARTS}, "wording": "approved_draft"}
    return out
