/* CISD Cybersecurity Portal: Dataiku standard web app, JS tab.
   Plain JavaScript, no outside libraries. All text from the server is set
   with textContent (never innerHTML), so document content cannot inject markup. */
(function () {
  "use strict";

  // ------------------------------------------------------------------ helpers
  const api = (p) => (typeof getWebAppBackendUrl === "function" ? getWebAppBackendUrl(p) : p);
  const $ = (s, root) => (root || document).querySelector(s);
  const $$ = (s, root) => Array.from((root || document).querySelectorAll(s));

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      el.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    }
    return el;
  }
  const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
  const show = (el, yes) => el.classList.toggle("hidden", !yes);
  const display = (v) => (v === null || v === undefined || v === "" ? "" : Array.isArray(v) ? v.join(", ") : String(v));
  const sevClass = (s) => "sev sev-" + (s ? s.replace(/ /g, "-") : "none");

  let toastTimer;
  function toast(msg, isError) {
    const t = $("#toast");
    t.textContent = msg;
    t.className = "toast" + (isError ? " error" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.add("hidden"), isError ? 9000 : 3500);
  }

  async function call(method, path, body, isForm) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      if (isForm) opts.body = body;
      else { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
    }
    const res = await fetch(api(path), opts);
    const type = res.headers.get("Content-Type") || "";
    const data = type.includes("json") ? await res.json() : null;
    if (!res.ok) throw new Error((data && data.error) || res.status + " " + res.statusText);
    return data;
  }

  async function guarded(button, fn) {
    if (button) button.disabled = true;
    try { return await fn(); }
    catch (e) { toast(e.message, true); }
    finally { if (button) button.disabled = false; }
  }

  // ------------------------------------------------------------------ shell
  const state = { list: [], a: null, step: "documents", poll: null };

  $$(".ws").forEach((b) => b.addEventListener("click", () => {
    $$(".ws").forEach((x) => x.classList.toggle("active", x === b));
    show($("#ws-isra"), b.dataset.ws === "isra");
    show($("#ws-crbrd"), b.dataset.ws === "crbrd");
  }));

  call("GET", "/api/whoami").then((d) => { $("#user").textContent = d.user; }).catch(() => {});
  const logo = $("#logo");
  logo.onerror = () => logo.classList.add("hidden");
  logo.src = api("/api/logo");

  // ------------------------------------------------------------------ assessments list
  async function loadList() {
    state.list = await call("GET", "/api/assessments");
    renderList();
  }

  function renderList() {
    const box = clear($("#assessment-list"));
    if (!state.list.length) box.appendChild(h("p", { class: "muted small" }, "No assessment yet."));
    for (const a of state.list) {
      box.appendChild(h("button", {
        class: "a-item" + (state.a && state.a.id === a.id ? " active" : ""),
        onclick: () => openAssessment(a.id),
      }, h("b", {}, a.title), h("small", {}, `${a.files} file(s) · ${(a.updated_at || "").replace("T", " ")}`)));
    }
  }

  $("#new-form").addEventListener("submit", (e) => {
    e.preventDefault();
    guarded(e.submitter, async () => {
      const a = await call("POST", "/api/assessments", { title: $("#new-title").value });
      $("#new-title").value = "";
      await loadList();
      setAssessment(a);
      goStep("documents");
    });
  });

  async function openAssessment(id) {
    await guarded(null, async () => { setAssessment(await call("GET", `/api/assessments/${id}`)); });
  }

  // ------------------------------------------------------------------ assessment
  function setAssessment(a) {
    state.a = a;
    show($("#empty-isra"), false);
    show($("#assessment"), true);
    renderList();
    renderAll();
    watchJob();
  }

  function renderAll() {
    const a = state.a;
    $("#a-title").textContent = a.title;
    $("#a-sub").textContent = `Created by ${a.created_by || "?"} · ${a.files.length} file(s) · ` +
      (a.extracted_at ? `answers extracted ${a.extracted_at.replace("T", " ")}` : "answers not extracted yet");
    const blocking = a.open_items.blocking.length;
    const flag = clear($("#a-status"));
    if (a.extracted_at) {
      flag.appendChild(h("span", { class: blocking ? "draft-flag" : "ready-flag" },
        blocking ? `DRAFT · ${blocking} open item(s)` : "Ready for approval"));
    }
    const attention = a.fields.filter(needsAttention).length;
    $("#c-answers").textContent = a.extracted_at && attention ? attention : "";
    $("#c-findings").textContent = a.findings.length || "";
    renderJob();
    renderDocuments();
    renderAnswers();
    renderControls();
    renderFindings();
    renderReport();
    if (state.step === "audit") renderAudit();
  }

  $$(".step[data-step]").forEach((b) => b.addEventListener("click", () => goStep(b.dataset.step)));
  function goStep(step) {
    state.step = step;
    $$(".step[data-step]").forEach((b) => b.classList.toggle("active", b.dataset.step === step));
    $$("#assessment .panel").forEach((p) => show(p, p.id === "step-" + step));
    if (step === "audit") renderAudit();
  }

  // ------------------------------------------------------------------ background jobs
  function renderJob() {
    const j = state.a.job || {};
    const box = $("#job");
    const label = { extract: "Extracting answers from the documents", draft: "Drafting finding wording" }[j.kind] || "Working";
    clear(box);
    if (j.status === "running") {
      box.className = "job";
      box.append(h("span", { class: "spin" }), `${label}… this can take a minute or two. You can keep reviewing.`);
    } else if (j.status === "error") {
      box.className = "job error";
      box.append(`${label} failed: ${j.message || "unknown error"}`);
    } else {
      box.className = "job hidden";
    }
    $("#btn-extract").disabled = j.status === "running";
    $("#btn-draft").disabled = j.status === "running";
  }

  function watchJob() {
    clearInterval(state.poll);
    if (!state.a || (state.a.job || {}).status !== "running") return;
    const id = state.a.id;
    state.poll = setInterval(async () => {
      try {
        const a = await call("GET", `/api/assessments/${id}`);
        if (!state.a || state.a.id !== id) return clearInterval(state.poll);
        const wasRunning = (state.a.job || {}).status === "running";
        state.a = a;
        if (a.job.status !== "running") {
          clearInterval(state.poll);
          renderAll();
          if (wasRunning && a.job.status === "done") {
            toast(a.job.kind === "extract" ? "Answers extracted. Review them in step 2." : "Wording drafted. Review it below.");
            if (a.job.kind === "extract") goStep("answers");
          }
        }
      } catch (e) { /* keep polling */ }
    }, 3000);
  }

  // ------------------------------------------------------------------ 1 documents
  function renderDocuments() {
    const a = state.a;
    const t = clear($("#files-table"));
    if (a.files.length) {
      t.appendChild(h("tr", {}, h("th", {}, "File"), h("th", {}, "Read"), h("th", {}, "Uploaded"), h("th", {}, "")));
      for (const f of a.files) {
        t.appendChild(h("tr", {},
          h("td", {}, f.name),
          h("td", {}, f.error ? h("span", { class: "chip st-conflicting" }, f.error) : `${f.evidence_items} items`),
          h("td", { class: "muted small" }, `${f.uploaded_by} · ${(f.uploaded_at || "").replace("T", " ")}`),
          h("td", {}, h("button", { class: "btn small ghost", onclick: (e) => removeFile(e.target, f.name) }, "Remove"))));
      }
    }
    const usable = a.files.filter((f) => !f.error).map((f) => f.name).sort().join("|");
    const extracted = (a.extracted_files || []).slice().sort().join("|");
    const note = $("#extract-note");
    if (!a.files.length) note.textContent = "Upload at least one document first.";
    else if (!a.extracted_at) note.textContent = "Not extracted yet.";
    else if (usable !== extracted) note.textContent = "Files changed since the last extraction: extract again to include them. Your answers are kept.";
    else note.textContent = `Last extraction: ${a.extracted_at.replace("T", " ")} · ${a.evidence_count} evidence items.`;
  }

  async function upload(files) {
    if (!files || !files.length) return;
    const count = files.length;          // the input is cleared right after, which empties the list
    const form = new FormData();
    for (const f of files) form.append("files", f);
    await guarded(null, async () => {
      setAssessment(await call("POST", `/api/assessments/${state.a.id}/files`, form, true));
      toast(`${count} file(s) added.`);
      loadList();
    });
  }
  $("#file-input").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
  const drop = $("#drop");
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => upload(e.dataTransfer.files));

  function removeFile(btn, name) {
    guarded(btn, async () => {
      setAssessment(await call("DELETE", `/api/assessments/${state.a.id}/files/${encodeURIComponent(name)}`));
    });
  }

  $("#btn-extract").addEventListener("click", (e) => guarded(e.target, async () => {
    setAssessment(await call("POST", `/api/assessments/${state.a.id}/extract`));
  }));

  // ------------------------------------------------------------------ 2 answers
  const STATUS_LABEL = { available: "Confirmed", needs_confirmation: "Please confirm", conflicting: "Documents disagree",
    invalid_value: "Not an allowed value", missing: "Missing" };

  function needsAttention(f) {
    // a control that does not apply to this application (NA) needs no answer
    const na = (state.a.controls || []).some((c) => c.field_id === f.id && c.status === "NA");
    if (na && f.status === "missing") return false;
    if (f.group === "control_fact") return f.status !== "available" && f.status !== "missing";
    return f.status === "needs_confirmation" || f.status === "conflicting" || f.status === "invalid_value" ||
      (f.status === "missing" && f.required);
  }

  ["#filter-status", "#filter-group"].forEach((s) => $(s).addEventListener("change", renderAnswers));

  function renderAnswers() {
    const a = state.a;
    const chips = clear($("#answer-chips"));
    const counts = {};
    a.fields.forEach((f) => { counts[f.status] = (counts[f.status] || 0) + 1; });
    for (const k of Object.keys(STATUS_LABEL)) {
      if (counts[k]) chips.appendChild(h("span", { class: "chip st-" + k }, `${STATUS_LABEL[k]}: ${counts[k]}`));
    }
    const fs = $("#filter-status").value, fg = $("#filter-group").value;
    const rows = a.fields.filter((f) => {
      const group = f.group === "control_fact" ? "control" : f.group === "valuation" ? "profile" : f.group;
      if (fg && group !== fg) return false;
      if (fs === "attention") return needsAttention(f);
      if (fs === "all") return true;
      return f.status === fs;
    });
    const box = clear($("#answers-list"));
    if (!a.extracted_at) { box.appendChild(h("p", { class: "muted" }, "Extract the answers first (step 1).")); return; }
    if (!rows.length) { box.appendChild(h("p", { class: "muted" }, "Nothing here: every answer in this view is settled.")); return; }
    rows.forEach((f) => box.appendChild(answerRow(f)));
  }

  function answerRow(f) {
    const left = h("div", { class: "q" }, h("b", {}, f.label),
      f.question && f.question.toLowerCase() !== f.label.toLowerCase() ? h("div", { class: "qt" }, f.question) : null);
    if (f.evidence) {
      left.appendChild(h("div", { class: "src" }, `Source: ${f.evidence.file} · ${f.evidence.location} (${f.evidence.id})`));
      left.appendChild(h("div", { class: "quote" }, f.quote || f.evidence.text));
    } else if (f.source === "analyst") {
      left.appendChild(h("div", { class: "src" }, "Source: your answer"));
    }
    if (f.candidates && f.candidates.length) {
      left.appendChild(h("div", { class: "src" }, "Candidates: " + f.candidates.map((c) => `${display(c.value)} (${c.source || c.evidence_id || ""})`).join("  /  ")));
    }
    if (f.checks && f.checks.length) left.appendChild(h("ul", { class: "checks" }, f.checks.map((c) => h("li", {}, c))));
    return h("div", { class: "answer" },
      h("div", { class: "sec" }, f.section),
      left,
      editor(f));
  }

  function editor(f) {
    const box = h("div", { class: "a-edit" });
    const status = h("span", { class: "chip st-" + f.status }, STATUS_LABEL[f.status] || f.status);
    box.appendChild(h("div", {}, status, f.source === "analyst" ? h("span", { class: "muted small" }, "  · your answer") :
      f.source === "python" ? h("span", { class: "muted small" }, "  · worked out from the data elements") : null));
    const current = f.status === "available" ? f.value : null;
    const proposal = f.status !== "available" ? f.proposed : null;
    if (current !== null && current !== undefined) box.appendChild(h("div", { class: "val" }, display(current)));
    if (proposal !== null && proposal !== undefined) box.appendChild(h("div", { class: "muted" }, "Proposed: " + display(proposal)));

    const input = valueInput(f, current !== null && current !== undefined ? current : proposal);
    box.appendChild(input.el);
    const act = h("div", { class: "act" });
    if (proposal !== null && proposal !== undefined && f.status !== "available") {
      act.appendChild(h("button", { class: "btn small primary", onclick: (e) => save(e.target, f.id, proposal) }, "Confirm proposed"));
    }
    act.appendChild(h("button", { class: "btn small", onclick: (e) => save(e.target, f.id, input.get()) }, "Save answer"));
    if (f.source === "analyst") {
      act.appendChild(h("button", { class: "btn small ghost", onclick: (e) => save(e.target, f.id, null) }, "Undo my answer"));
    }
    box.appendChild(act);
    return box;
  }

  function valueInput(f, value) {
    if (f.type === "yes_no" || f.type === "enum") {
      const sel = h("select", {}, h("option", { value: "" }, "—"), f.allowed.map((v) => h("option", { value: v }, v)));
      sel.value = value && f.allowed.includes(value) ? value : "";
      return { el: sel, get: () => sel.value || null };
    }
    if (f.type === "multi_enum") {
      const chosen = Array.isArray(value) ? value : [];
      const boxes = f.allowed.map((v) => h("input", { type: "checkbox", value: v, checked: chosen.includes(v) }));
      return {
        el: h("div", { class: "multi" }, f.allowed.map((v, i) => h("label", {}, boxes[i], " " + v))),
        get: () => { const s = boxes.filter((b) => b.checked).map((b) => b.value); return s.length ? s : null; },
      };
    }
    if (f.type === "number") {
      const inp = h("input", { type: "number", min: "0", value: value === null || value === undefined ? "" : value });
      return { el: inp, get: () => (inp.value === "" ? null : inp.value) };
    }
    const ta = h("textarea", { rows: "2" });
    ta.value = display(value);
    return { el: ta, get: () => ta.value.trim() || null };
  }

  function save(btn, fid, value) {
    guarded(btn, async () => {
      const answers = {}; answers[fid] = value;
      state.a = await call("POST", `/api/assessments/${state.a.id}/answers`, { answers });
      renderAll();
      toast(value === null ? "Answer removed." : "Answer saved.");
    });
  }

  // ------------------------------------------------------------------ 3 valuation & controls
  function renderControls() {
    const a = state.a, v = a.valuation;
    const vb = clear($("#valuation"));
    const t = h("table", { class: "grid" }, h("tr", {}, h("th", {}, "Parameter"), h("th", {}, "Value"), h("th", {}, "Rating")));
    v.parameters.forEach((p) => t.appendChild(h("tr", {}, h("td", {}, p.parameter), h("td", {}, display(p.value) || h("span", { class: "muted" }, "missing")),
      h("td", {}, p.rating === null || p.rating === undefined ? "—" : String(p.rating)))));
    vb.append(t, h("div", { class: "val-total" },
      h("span", {}, "Asset value: ", h("b", {}, v.asset_value === null || v.asset_value === undefined ? "Pending" : String(v.asset_value))),
      h("span", {}, "Criticality: ", h("b", {}, v.level || "Pending"))),
      h("div", { class: "muted small" }, (v.level_basis || []).join(" · ")));

    const cb = clear($("#controls"));
    const ct = h("table", { class: "grid" }, h("tr", {}, h("th", {}, "Section"), h("th", {}, "Control"), h("th", {}, "Answer"), h("th", {}, "Result"), h("th", {}, "Note")));
    const label = Object.fromEntries(a.fields.map((f) => [f.id, f.label]));
    a.controls.forEach((c) => ct.appendChild(h("tr", {},
      h("td", { class: "muted" }, c.section), h("td", {}, label[c.field_id] || c.field_id),
      h("td", {}, display(c.answer) || h("span", { class: "muted" }, "—")),
      h("td", {}, h("span", { class: "chip st-" + c.status }, c.status)),
      h("td", { class: "muted small" }, (c.note || "").replace(/\b[a-z]+(?:_[a-z0-9]+)+\b/g, (id) => label[id] || id)))));
    cb.appendChild(ct);
  }

  // ------------------------------------------------------------------ 4 findings
  const PARTS = [["title", "Title"], ["risk_description", "Risk description"], ["impact_statement", "Impact statement"], ["recommendation", "Recommendation"]];
  const SOURCE = { standard: "CISD standard wording", approved_draft: "AI draft, approved", analyst: "Written by analyst", placeholder: "Wording needed" };

  $("#btn-draft").addEventListener("click", (e) => guarded(e.target, async () => {
    setAssessment(await call("POST", `/api/assessments/${state.a.id}/draft`));
  }));

  function renderFindings() {
    const a = state.a;
    const box = clear($("#findings-list"));
    const needing = a.findings.filter((f) => f.wording === "placeholder").length;
    $("#btn-draft").classList.toggle("hidden", !needing);
    if (!a.findings.length) {
      const pending = a.controls.filter((c) => c.status === "Missing").length;
      box.appendChild(h("p", { class: "muted" }, "No findings: no applicable control has a confirmed non-compliant answer." +
        (pending ? ` ${pending} control(s) still need an answer (step 2).` : "")));
      return;
    }
    a.findings.forEach((f) => box.appendChild(findingCard(f)));
  }

  function findingCard(f) {
    const a = state.a;
    const draft = (a.drafts[f.field_id] || {});
    const head = h("div", { class: "f-head" },
      h("div", {}, h("div", { class: "muted small" }, `${f.number} · ${f.section} · ${f.risk_area || ""}`), h("h4", {}, f.title)),
      h("div", {}, h("span", { class: sevClass(f.severity) }, f.severity || "Not rated")));
    const sel = (kind, options, value) => {
      const s = h("select", { onchange: (e) => rate(e.target, f.field_id, kind, e.target.value) },
        options.map((o) => h("option", { value: o }, o)));
      s.value = value || "";
      return s;
    };
    const meta = h("div", { class: "f-meta" },
      h("span", {}, "Impact ", sel("impact", a.scales.impact, f.impact)),
      h("span", {}, "Likelihood ", sel("likelihood", a.scales.likelihood, f.likelihood)),
      h("span", {}, "Timeline: ", h("b", {}, f.timeline || "—")),
      f.ratings_assumed ? h("span", { class: "chip st-needs_confirmation" }, "Proposed ratings") : null,
      h("span", {}, "New/Existing ", sel("new_existing", ["New", "Existing"], String(f.new_existing).startsWith("Existing") ? "Existing" : "New")),
      h("span", { class: "src-tag src-" + f.wording }, SOURCE[f.wording] || f.wording));

    const card = h("div", { class: "finding" }, head, meta);
    if (f.wording === "standard") {
      card.appendChild(h("details", {}, h("summary", {}, "Show wording"),
        PARTS.slice(1).map(([k, label]) => h("div", {}, h("div", { class: "muted small" }, label), h("div", {}, f[k])))));
      return card;
    }
    // editable wording: approved text, else the AI draft, else empty
    const base = f.wording === "placeholder" ? (draft.draft || {}) : f;
    const areas = {};
    const parts = h("div", { class: "f-parts" });
    PARTS.forEach(([k, label]) => {
      const ta = h("textarea", { rows: k === "title" ? "1" : "3" });
      const v = base[k] || "";
      ta.value = v.startsWith("<To be completed") ? "" : v;
      areas[k] = ta;
      parts.append(h("label", {}, label), ta);
    });
    if (f.wording === "placeholder" && draft.status) {
      card.appendChild(h("div", { class: "small " + (draft.status === "draft" ? "muted" : "") },
        draft.status === "draft" ? "AI draft: passed the checks. Read it, edit if needed, then approve." :
          draft.status === "not_drafted" ? "The AI returned no text for this finding." : "AI draft: please review the points below."));
      if (draft.checks && draft.checks.length) card.appendChild(h("ul", { class: "checks" }, draft.checks.map((c) => h("li", {}, c))));
    }
    card.appendChild(parts);
    const act = h("div", { class: "row-gap" },
      h("button", { class: "btn small primary", onclick: (e) => approve(e.target, f.field_id, areas) },
        f.wording === "placeholder" ? "Approve wording" : "Save changes"));
    if (f.wording !== "placeholder") act.appendChild(h("button", { class: "btn small ghost", onclick: (e) => resetWording(e.target, f.field_id) }, "Reset"));
    card.appendChild(act);
    return card;
  }

  function rate(el, fid, kind, value) {
    const body = { field_id: fid }; body[kind] = value;
    guarded(el, async () => { state.a = await call("POST", `/api/assessments/${state.a.id}/rating`, body); renderAll(); });
  }
  function approve(btn, fid, areas) {
    const texts = {}; Object.entries(areas).forEach(([k, ta]) => { texts[k] = ta.value; });
    guarded(btn, async () => {
      state.a = await call("POST", `/api/assessments/${state.a.id}/wording/${fid}`, { texts });
      renderAll(); toast("Wording approved.");
    });
  }
  function resetWording(btn, fid) {
    guarded(btn, async () => { state.a = await call("DELETE", `/api/assessments/${state.a.id}/wording/${fid}`); renderAll(); });
  }

  // ------------------------------------------------------------------ 5 report
  const META = ["author", "reviewer", "cisd_member", "cisd_approver", "reference"];
  function renderReport() {
    const a = state.a;
    META.forEach((k) => { const el = $("#m-" + k); if (document.activeElement !== el) el.value = a.meta[k] || (k === "author" && !a.meta[k] ? $("#user").textContent : ""); });
    const dl = $("#btn-download");
    show(dl, !!a.report);
    dl.href = api(`/api/assessments/${a.id}/report`);
    $("#report-note").textContent = a.report ?
      `Last report: ${a.report.name} · ${a.report.by} · ${a.report.at.replace("T", " ")}` +
      (a.report.draft ? " · DRAFT (open items remain; they are listed on the report's Open Items page)" : "") :
      "No report generated yet.";
    const oi = clear($("#open-items"));
    const groups = [["blocking", "Must be completed before approval"], ["review", "To review"],
      ["left_for_analyst", "Sections the analyst completes in Word"], ["assumptions", "Assumptions used (pending CISD confirmation)"]];
    for (const [k, title] of groups) {
      const items = a.open_items[k] || [];
      if (!items.length) continue;
      oi.appendChild(h("div", { class: "oi-group" }, h("h4", {}, `${title} (${items.length})`), h("ul", {}, items.map((x) => h("li", {}, x)))));
    }
  }
  $("#btn-report").addEventListener("click", (e) => guarded(e.target, async () => {
    const meta = {}; META.forEach((k) => { meta[k] = $("#m-" + k).value.trim(); });
    state.a = await call("POST", `/api/assessments/${state.a.id}/report`, { meta });
    renderAll(); toast("Report generated. Use Download report.");
    loadList();
  }));

  // ------------------------------------------------------------------ audit
  async function renderAudit() {
    if (!state.a) return;
    const rows = await call("GET", `/api/assessments/${state.a.id}/audit`).catch(() => []);
    const t = clear($("#audit-table"));
    t.appendChild(h("tr", {}, h("th", {}, "When"), h("th", {}, "Who"), h("th", {}, "Action"), h("th", {}, "Detail")));
    rows.slice().reverse().forEach((r) => t.appendChild(h("tr", {},
      h("td", { class: "muted small" }, r.at.replace("T", " ")), h("td", {}, r.user), h("td", {}, r.action), h("td", { class: "small" }, r.detail))));
  }

  // ------------------------------------------------------------------ CR & BRD
  $$(".step[data-tool]").forEach((b) => b.addEventListener("click", () => {
    $$(".step[data-tool]").forEach((x) => x.classList.toggle("active", x === b));
    show($("#tool-cr"), b.dataset.tool === "cr");
    show($("#tool-gaps"), b.dataset.tool === "gaps");
  }));

  function working(box, text) {
    clear(box).appendChild(h("div", { class: "job" }, h("span", { class: "spin" }), text));
  }
  function evidenceLine(ev) { return ev ? `${ev.file} · ${ev.location} (${ev.id})` : ""; }

  $("#btn-cr").addEventListener("click", (e) => {
    const file = $("#cr-file").files[0];
    if (!file) return toast("Choose the Change Request document.", true);
    const form = new FormData(); form.append("files", file);
    const box = $("#cr-result");
    working(box, "Reading the CR and summarising… this can take a minute.");
    guarded(e.target, async () => {
      try { renderCr(await call("POST", "/api/cr/summary", form, true)); }
      catch (err) { clear(box); throw err; }
    });
  });

  function renderCr(r) {
    const box = clear($("#cr-result"));
    for (const s of r.sections) {
      const card = h("div", { class: "card" }, h("h3", {}, s.title));
      if (!s.points.length) card.appendChild(h("p", { class: "muted" }, "The CR says nothing about this."));
      s.points.forEach((p) => card.appendChild(h("div", { class: "answer", style: "grid-template-columns:1fr" },
        h("div", {}, h("div", {}, p.point), h("div", { class: "quote" }, p.quote),
          h("div", { class: "src" }, evidenceLine(p.evidence) + (p.note ? ` · ${p.note}` : ""))))));
      box.appendChild(card);
    }
    if (r.not_verified.length) {
      box.appendChild(h("div", { class: "card" }, h("h3", {}, `Not verified (${r.not_verified.length})`),
        h("p", { class: "hint" }, "The AI wrote these but their quotes are not in the CR, so they are not shown as facts."),
        h("ul", { class: "checks" }, r.not_verified.map((p) => h("li", {}, `${p.section}: ${p.point} (${p.reason})`)))));
    }
  }

  $("#btn-gaps").addEventListener("click", (e) => {
    const brd = $("#brd-file").files, q = $("#q-file").files;
    if (!brd.length || !q.length) return toast("Choose both the BRD and the questionnaire.", true);
    const form = new FormData();
    for (const f of brd) form.append("brd", f);
    for (const f of q) form.append("questionnaire", f);
    const box = $("#gaps-result");
    working(box, "Comparing the BRD with the questionnaire… this can take a minute or two.");
    guarded(e.target, async () => {
      try { renderGaps(await call("POST", "/api/brd/gaps", form, true)); }
      catch (err) { clear(box); throw err; }
    });
  });

  function renderGaps(r) {
    const box = clear($("#gaps-result"));
    const card = h("div", { class: "card" }, h("div", { class: "row-between" }, h("h3", {}, `Gaps found: ${r.gaps.length}`),
      h("div", { class: "chips" }, Object.entries(r.counts).map(([k, n]) => h("span", { class: sevClass(k === "Not rated" ? null : k) }, `${k}: ${n}`)))));
    card.appendChild(h("p", { class: "hint" }, "Severity is read from the Appendix 3 matrix using the impact and likelihood the AI proposed; treat both as proposals."));
    if (!r.gaps.length) card.appendChild(h("p", { class: "muted" }, "No verified gap."));
    else {
      const t = h("table", { class: "grid" }, h("tr", {}, h("th", {}, "Severity"), h("th", {}, "BRD says"), h("th", {}, "Questionnaire says"), h("th", {}, "Gap"), h("th", {}, "Impact / likelihood")));
      r.gaps.forEach((g) => t.appendChild(h("tr", {},
        h("td", {}, h("span", { class: sevClass(g.severity) }, g.severity || "Not rated")),
        h("td", {}, h("div", { class: "quote" }, g.brd_quote), h("div", { class: "src" }, evidenceLine(g.brd))),
        h("td", {}, g.questionnaire ? [h("div", { class: "quote" }, g.q_quote), h("div", { class: "src" }, evidenceLine(g.questionnaire))] :
          h("span", { class: "chip st-needs_confirmation" }, "Not declared in the questionnaire")),
        h("td", {}, g.gap),
        h("td", { class: "small" }, `${g.impact || "?"} / ${g.likelihood || "?"}`))));
      card.appendChild(t);
    }
    box.appendChild(card);
    if (r.rejected.length) {
      box.appendChild(h("div", { class: "card" }, h("h3", {}, `Not verified (${r.rejected.length})`),
        h("p", { class: "hint" }, "The AI listed these, but a quote could not be found in the documents."),
        h("ul", { class: "checks" }, r.rejected.map((x) => h("li", {}, `${x.gap} (${x.reason})`)))));
    }
  }

  // ------------------------------------------------------------------ start
  loadList().catch((e) => toast(e.message, true));
})();
