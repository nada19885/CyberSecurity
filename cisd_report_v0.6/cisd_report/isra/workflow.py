"""The ISRA assessment as the web app sees it: one saved state per assessment.

Everything the analyst does goes through this module, so the web app (and
the notebook) never repeat the pipeline logic:

  create -> add files -> extract (parse + LLM Call 1)
         -> review answers (confirm / correct / leave empty)
         -> findings: ratings, wording (LLM Call 2 drafts, analyst approves)
         -> report (the original Word template, filled)

What is saved (Managed Folder, /assessments/<id>/):
  state.json   files list, evidence, Call 1 output, the analyst's answers,
               rating changes, Call 2 drafts, approved wording, report info
  files/       the uploaded documents, unchanged
  report/      generated reports
  audit.json   who did what, when (every action, oldest first)

What is NOT saved: anything computed (checked answers, valuation, controls,
findings, open items). These are recomputed from the saved inputs every time
the state is shown, so a rule change in the code applies to every assessment
and nothing can drift out of step.
"""

from __future__ import annotations

import datetime as _dt
import re
import threading
import traceback
import uuid
from typing import Callable, Dict, List, Optional

from .. import llm, validation
from ..common import severity as sev
from ..evidence import EvidenceStore
from ..parsers import parse_file
from ..storage import Storage
from . import call2, controls, extraction, fields, findings, report, valuation

ACCEPTED = (".xlsx", ".xlsm", ".docx", ".pdf", ".txt", ".csv", ".md")
_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _lock(aid: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(aid, threading.Lock())


def _safe_name(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1]
    return re.sub(r"[^\w .()\-]", "_", name).strip() or "file"


class Assessments:
    """complete(system, user) -> text: the LLM; default the Dataiku LLM Mesh."""

    def __init__(self, storage: Storage, complete: Optional[Callable[[str, str], str]] = None,
                 template: Optional[Callable[[], bytes]] = None):
        self.storage = storage
        self.complete = complete
        self.template = template

    # ------------------------------------------------------------------ storage
    def _dir(self, aid: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{12}", aid or ""):
            raise KeyError("Unknown assessment")
        return f"/assessments/{aid}"

    def load(self, aid: str) -> dict:
        state = self.storage.read_json(f"{self._dir(aid)}/state.json")
        if state is None:
            raise KeyError("Unknown assessment")
        return state

    def _save(self, state: dict) -> None:
        state["updated_at"] = _now()
        self.storage.write_json(f"{self._dir(state['id'])}/state.json", state)

    def _audit(self, aid: str, user: str, action: str, detail: str = "") -> None:
        path = f"{self._dir(aid)}/audit.json"
        log = self.storage.read_json(path, [])
        log.append({"at": _now(), "user": user or "unknown", "action": action, "detail": detail})
        self.storage.write_json(path, log)

    def _update(self, aid: str, user: str, action: str, change: Callable[[dict], Optional[str]]) -> dict:
        """Load, change, save under a lock; record the action in the audit trail."""
        with _lock(aid):
            state = self.load(aid)
            detail = change(state) or ""
            self._save(state)
        self._audit(aid, user, action, detail)
        return state

    # ------------------------------------------------------------------ assessments
    def list(self) -> List[dict]:
        out = []
        for path in self.storage.list("/assessments/"):
            if path.endswith("/state.json"):
                s = self.storage.read_json(path, {})
                out.append({k: s.get(k) for k in ("id", "title", "created_by", "created_at", "updated_at")}
                           | {"files": len(s.get("files", [])), "report": bool(s.get("report"))})
        return sorted(out, key=lambda s: s.get("updated_at") or "", reverse=True)

    def create(self, title: str, user: str) -> dict:
        aid = uuid.uuid4().hex[:12]
        state = {"id": aid, "title": (title or "").strip() or "New assessment", "created_by": user,
                 "created_at": _now(), "files": [], "evidence": [], "llm_output": None,
                 "analyst": {}, "ratings": {}, "drafts": {}, "approved_wording": {}, "meta": {},
                 "report": None, "job": {"status": "idle"}}
        self._save(state)
        self._audit(aid, user, "created", state["title"])
        return state

    # ------------------------------------------------------------------ files
    def add_file(self, aid: str, name: str, data: bytes, user: str) -> dict:
        name = _safe_name(name)
        if not name.lower().endswith(ACCEPTED):
            raise ValueError(f"'{name}': accepted types are {', '.join(ACCEPTED)}")
        try:                                   # read it now, so a bad file is reported at once
            count, error = len(parse_file(data, name)), None
        except Exception as e:                 # noqa: BLE001 - any reader error is shown to the analyst
            count, error = 0, str(e)
        self.storage.write(f"{self._dir(aid)}/files/{name}", data)

        def change(s):
            s["files"] = [f for f in s["files"] if f["name"] != name]
            s["files"].append({"name": name, "size": len(data), "uploaded_by": user, "uploaded_at": _now(),
                               "evidence_items": count, "error": error})
            return f"{name} ({count} items{', error: ' + error if error else ''})"
        return self._update(aid, user, "file added", change)

    def remove_file(self, aid: str, name: str, user: str) -> dict:
        self.storage.delete(f"{self._dir(aid)}/files/{name}")

        def change(s):
            s["files"] = [f for f in s["files"] if f["name"] != name]
            return name
        return self._update(aid, user, "file removed", change)

    # ------------------------------------------------------------------ extraction (LLM Call 1)
    def extract(self, aid: str, user: str) -> dict:
        """Read every file and run LLM Call 1 over all of them. The analyst's
        answers, ratings and approved wording are kept."""
        state = self.load(aid)
        store = EvidenceStore()
        for f in state["files"]:
            if f.get("error"):
                continue
            data = self.storage.read(f"{self._dir(aid)}/files/{f['name']}")
            store.extend(parse_file(data, f["name"]))
        if not len(store):
            raise ValueError("No readable document: upload at least one questionnaire or document.")
        outputs = extraction.run(store, self.complete)

        def change(s):
            s["evidence"] = store.to_json()
            s["llm_output"] = outputs["call1"]
            s["verification"] = outputs["verification"]
            s["extracted_at"] = _now()
            s["extracted_files"] = [f["name"] for f in s["files"] if not f.get("error")]
            v = outputs["verification"]
            ok = sum(1 for r in v.get("results", []) if str(r.get("verdict")).lower() == "yes")
            return (f"{len(store)} evidence items, {len(outputs['call1'].get('fields', []))} fields returned, "
                    f"{ok}/{len(v.get('ids', []))} answers verified")
        return self._update(aid, user, "extracted (LLM Call 1 + verification)", change)

    def start(self, aid: str, user: str, kind: str) -> dict:
        """Run a long step (extract / draft wording) in the background; the
        page polls the state and sees job.status change to done or error."""
        work = {"extract": self.extract, "draft": self.draft_wording}[kind]

        def set_job(status, message=""):
            def change(s):
                s["job"] = {"kind": kind, "status": status, "message": message,
                            "at": _now(), "by": user}
            with _lock(aid):
                s = self.load(aid)
                change(s)
                self._save(s)

        set_job("running")

        def run():
            try:
                work(aid, user)
                set_job("done")
            except Exception as e:             # noqa: BLE001 - shown to the analyst
                traceback.print_exc()
                set_job("error", str(e))
                self._audit(aid, user, f"{kind} failed", str(e))
        threading.Thread(target=run, daemon=True).start()
        return self.load(aid)

    # ------------------------------------------------------------------ the analyst's answers
    def set_answers(self, aid: str, answers: Dict[str, object], user: str) -> dict:
        """{field id: value} sets the analyst's answer; value None removes it
        (back to what the documents say). Values are checked when shown."""
        for fid in answers:
            if fid not in fields.FIELDS_BY_ID:
                raise KeyError(f"Unknown field '{fid}'")

        def change(s):
            done = []
            for fid, value in answers.items():
                if value in (None, "", []):
                    s["analyst"].pop(fid, None)
                    done.append(f"{fid}: cleared")
                else:
                    s["analyst"][fid] = value
                    done.append(f"{fid} = {value}")
            return "; ".join(done)
        return self._update(aid, user, "answers", change)

    def set_rating(self, aid: str, fid: str, user: str, impact: Optional[str] = None,
                   likelihood: Optional[str] = None, new_existing: Optional[str] = None) -> dict:
        if impact and impact not in sev.IMPACT_LEVELS:
            raise ValueError(f"Impact must be one of {list(sev.IMPACT_LEVELS)}")
        if likelihood and likelihood not in sev.LIKELIHOOD_LEVELS:
            raise ValueError(f"Likelihood must be one of {list(sev.LIKELIHOOD_LEVELS)}")

        def change(s):
            r = s["ratings"].setdefault(fid, {})
            for k, v in (("impact", impact), ("likelihood", likelihood), ("new_existing", new_existing)):
                if v:
                    r[k] = v
            return f"{fid}: {r}"
        return self._update(aid, user, "rating", change)

    # ------------------------------------------------------------------ wording (LLM Call 2)
    def draft_wording(self, aid: str, user: str) -> dict:
        state = self.load(aid)
        ctx = self._compute(state)
        drafts = call2.run(ctx["findings"], ctx["checked"], ctx["store"], ctx["answers"], ctx["valuation"],
                           self.complete)

        def change(s):
            s["drafts"].update({k: v for k, v in drafts.items() if not k.startswith("_")})
            return f"{len([k for k in drafts if not k.startswith('_')])} drafts"
        return self._update(aid, user, "drafted wording (LLM Call 2)", change)

    def approve_wording(self, aid: str, fid: str, texts: Dict[str, str], user: str) -> dict:
        parts = {p: (texts.get(p) or "").strip() for p in call2.PARTS}
        missing = [p for p, v in parts.items() if not v]
        if missing:
            raise ValueError(f"Complete every part before approving: {', '.join(missing)}")
        draft = (self.load(aid)["drafts"].get(fid) or {}).get("draft") or {}
        source = "approved_draft" if draft and all(draft.get(p) == parts[p] for p in call2.PARTS) else "analyst"

        def change(s):
            s["approved_wording"][fid] = {**parts, "wording": source}
            return f"{fid} ({source})"
        return self._update(aid, user, "wording approved", change)

    def reset_wording(self, aid: str, fid: str, user: str) -> dict:
        def change(s):
            s["approved_wording"].pop(fid, None)
            return fid
        return self._update(aid, user, "wording reset", change)

    # ------------------------------------------------------------------ report
    def build_report(self, aid: str, meta: Dict[str, str], user: str) -> dict:
        if self.template is None:
            raise RuntimeError("No ISRA template configured")
        state = self.load(aid)
        ctx = self._compute(state)
        meta = {**state.get("meta", {}), **{k: v for k, v in (meta or {}).items() if v is not None}}
        out = report.build(self.template(), ctx["answers"], ctx["checked"], ctx["valuation"], ctx["controls"],
                           ctx["findings"], {**meta, "report_date": _dt.date.today(),
                                             "source_files": [f["name"] for f in state["files"]
                                                              if not f.get("error")]})
        app = re.sub(r"[^\w\-]+", "_", str(ctx["answers"].get("app_name") or state["title"]))[:60]
        name = f"ISRA_Report_{app}_{_dt.date.today():%Y%m%d}{'_DRAFT' if out['draft'] else ''}.docx"
        self.storage.write(f"{self._dir(aid)}/report/{name}", out["docx"])

        def change(s):
            s["meta"] = meta
            s["report"] = {"name": name, "at": _now(), "by": user, "draft": out["draft"],
                           "open_items": out["open_items"]}
            return name
        return self._update(aid, user, "report generated", change)

    def report_file(self, aid: str) -> Optional[tuple]:
        rep = self.load(aid).get("report")
        if not rep:
            return None
        return rep["name"], self.storage.read(f"{self._dir(aid)}/report/{rep['name']}")

    def audit(self, aid: str) -> List[dict]:
        return self.storage.read_json(f"{self._dir(aid)}/audit.json", [])

    # ------------------------------------------------------------------ computing the view
    def _compute(self, state: dict) -> dict:
        store = EvidenceStore.from_json(state.get("evidence") or [])
        outputs = {"call1": state.get("llm_output") or {"fields": []},
                   "verification": state.get("verification") if state.get("llm_output") else {"results": [], "ids": []}}
        checked, proposed = extraction.assemble(store, outputs, state.get("analyst") or {}, with_proposed=True)
        answers = validation.confirmed_values(checked)
        val = valuation.calculate(answers)
        results = controls.evaluate(answers, val)
        overrides: Dict[str, dict] = {}
        for fid, r in (state.get("ratings") or {}).items():
            overrides.setdefault(fid, {}).update(r)
        for fid, w in (state.get("approved_wording") or {}).items():
            overrides.setdefault(fid, {}).update(w)
        found = findings.build(results, val, answers, overrides)
        return {"store": store, "proposed": proposed, "checked": checked, "answers": answers,
                "valuation": val, "controls": results, "findings": found,
                "open_items": report.open_items(checked, val, results, found)}

    def view(self, aid: str) -> dict:
        """Everything the page shows, ready to render."""
        state = self.load(aid)
        ctx = self._compute(state)
        store = ctx["store"]
        rows = []
        for f in fields.ALL_FIELDS:
            r = ctx["checked"].get(f.id) or {}
            p = ctx["proposed"].get(f.id) or {}
            ev = store.get(r.get("evidence_id") or p.get("evidence_id") or "")
            rows.append({
                "id": f.id, "section": f.section, "label": f.label, "question": call2._question(f),
                "group": f.group, "type": f.type, "allowed": f.allowed, "required": f.required,
                "status": r.get("status", "missing"), "value": r.get("value"),
                "source": "analyst" if f.id in (state.get("analyst") or {}) else
                          ("python" if any(str(c).startswith("derived by Python") for c in p.get("checks") or [])
                           else ("documents" if p.get("value") is not None or p.get("candidates") else "")),
                "proposed": p.get("value"), "proposed_status": p.get("status"),
                "candidates": p.get("candidates") if p.get("status") == "conflicting" else None,
                "evidence": {"id": ev.id, "file": ev.source_file, "location": ev.location, "text": ev.text}
                if ev else None,
                "quote": p.get("quote"), "checks": (p.get("checks") or []) + (
                    r.get("checks") if f.id in (state.get("analyst") or {}) else []),
                "note": p.get("note") or "",
            })
        return {
            "id": state["id"], "title": state["title"], "created_by": state.get("created_by"),
            "created_at": state.get("created_at"), "updated_at": state.get("updated_at"),
            "files": state["files"], "job": state.get("job", {"status": "idle"}),
            "extracted_at": state.get("extracted_at"), "extracted_files": state.get("extracted_files", []),
            "evidence_count": len(store), "fields": rows, "valuation": ctx["valuation"],
            "controls": ctx["controls"], "findings": ctx["findings"],
            "drafts": state.get("drafts", {}), "approved_wording": state.get("approved_wording", {}),
            "open_items": ctx["open_items"], "meta": state.get("meta", {}), "report": state.get("report"),
            "scales": {"impact": list(sev.IMPACT_LEVELS), "likelihood": list(sev.LIKELIHOOD_LEVELS)},
        }
