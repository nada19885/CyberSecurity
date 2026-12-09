# CISD AI-Assisted Risk Assessment: project notes for Claude Code

BSF (Banque Saudi Fransi), Corporate Information Security Division (CISD). Dataiku DSS project `CISD_3`.
This package replaces an old Streamlit "BSF Cybersecurity Portal" that rebuilt reports from Markdown,
invented Pentest findings, ignored application criticality and accepted only one Excel file.

## What it does
1. **ISRA report** (Information Security Risk Assessment): questionnaires and documents in → LLM Call 1
   extracts answers with quotes → Python checks every answer → Python valuation (Appendix 2), control rules,
   findings, severity (Appendix 3 matrix) → LLM Call 2 drafts wording for findings without CISD standard text
   (analyst approves) → Python fills the ORIGINAL Word template in place.
2. **CR & BRD Analyzer**: CR summary and BRD-vs-questionnaire gaps, every point quote-checked.
3. **Web app** (Dataiku standard web app) for both, with an audit trail. The notebook flow still works.

## Hard rules (agreed with the user, do not relax)
- **General, not tailored.** Must work for any questionnaire or document, any layout or wording.
  No rules keyed to one questionnaire's labels or phrasing (no keyword lists, no row regexes).
  Uncertainty goes to the human reviewer instead.
- **Faithful extraction.** Parsers record what the file shows plus FACTS about it (cell address,
  dropdown options, pre-set text copied from hidden cells, checkboxes, comments, empty Word form
  fields). They never interpret: the model reads the rows; Python checks the model's answers.
  No placeholder word lists, no sheet-name lists, no header rules.
- **No hallucination.** Every answer needs an evidence id + exact quote; Python verifies it. Anything
  doubtful becomes `needs_confirmation`; nothing unverified is printed in the report as fact.
- **Missing = unknown.** Never turned into "No", never a finding. Analyst has the final word.
- Rules come from the templates (valuation bands, matrix cell by cell, control applicability notes).
- Python, not the LLM, does valuation, applicability, severity, timelines, template filling.
- Findings: rule-based only. The LLM never adds findings or rates severity. LLM wording reaches the report
  only after analyst approval.
- Policy references are left blank (decision). Pentest is **out of scope for now**. Only the two provided
  templates (ISRA, Pentest); no High-Level RA template yet.
- Report must look exactly like the approved template: edit the original .docx, never rebuild it.

## Assumptions in force until CISD decides (listed in every report's Open Items)
Impact follows criticality (Crown Jewel=Very High, High=High, Medium=Moderate, Low=Low); likelihood
follows exposure (Internet Facing=Likely, Internal=Moderate); Very High uses the Immediate timeline,
Very Low the 6-month one and is counted under Low; finding wording follows the 5 template samples.

## Environment constraints
- Dataiku: **no package installs**. Only the standard library + openpyxl (+ Flask in web app backends).
  No python-docx, no lxml in library code. `word/ooxml.py` edits .docx with zipfile + ElementTree.
  PDF: PyMuPDF or pdfplumber only if present (`parsers/pdf.py` tries both).
- LLM Mesh (Qwen): text `openai:Nutamix_GPU:qwen3-32b`, vision `openai:qwen3-6-35b-a3b-fp8:qwen36-35b-a3b-fp8-1`.
  Temperature 0, `/no_think`, strip `<think>`. All calls go through `cisd_report/llm.py`.
- Storage: Managed Folder "Data" (template, logo.png, `/assessments/<id>/`).
- The user tests from a Jupyter notebook in Dataiku and pastes output back; they copy files by hand into
  the project library `lib/python/cisd_report`. Give them whole files or exact, small replacements.
- Frontend: plain JS, no CDN (bank network). Set text with textContent only.

## Layout
- `cisd_report/` library: `evidence.py` (cell facts in `meta["notes"]`, shown to the model in {{ }} but
  not quotable), `validation.py` (general Call 1 checks: quote exists, allowed value, value words,
  pre-set form text is not an answer, documents disagree for any field, wrong-id relocation),
  `isra/extraction.py` (Call 1 per evidence part from `prompts.split_evidence`, merged by
  `merge_call1`, then independent verification `isra/verify.py` in batches, then `assemble`),
  `parsers/` (excel: faithful cell reader incl. legacy checkboxes; docx incl. form fields; pdf, text),
  `isra/` (fields, prompts, derived, valuation, controls, findings_catalog, findings, call2, report,
  workflow), `tool2/cr_brd.py`, `word/ooxml.py`, `common/severity.py`, `storage.py`, `webapp_api.py`,
  `usage.py`, `config.py`.
- `webapp/` paste into Dataiku tabs: body.html, style.css, app.js, backend.py.
- `tests/` (pytest, 67 tests; `test_extraction.py` = synthetic faithful-reading / splitting cases; template tests need `CISD_ISRA_TEMPLATE`), `tools/` (demo scripts,
  `run_webapp_locally.py` with a stand-in model), `samples/` (fictional Customer Portal questionnaire).

## Run
```
python -m pytest -q tests
python tools/run_webapp_locally.py 8765      # needs flask locally; stand-in model
```

## Real-data status (OFSAA Business questionnaire)
Valuation 17 → High; Call 1 stretches (WAF from "F5 Load Balancer", "stores passwords" from "collected")
are caught; ~16-18 blocking open items, mostly technical controls the Business questionnaire does not ask.

## v0.6 changes (from v0.5)
- Excel read faithfully (cell addresses, facts beside the row); `EXCEL_PLACEHOLDERS` /
  `EXCEL_REFERENCE_SHEETS` removed. Word checkboxes / empty content controls / legacy dropdowns.
- Large evidence split into several Call 1 requests (`EVIDENCE_TOKEN_BUDGET`), sheets kept together,
  header rows repeated in each piece; parts merged so disagreement between parts is "conflicting".
- Verification in batches (`VERIFY_TOKEN_BUDGET`); a candidate may name its header row (`context_id`).
- Real empty BSF Business questionnaire: 133 rows, 1 request (~10k tokens); every answer cell is a
  dropdown prompt or pre-set text: pre-set text is dropped by Python, a prompt such as "Select" is not
  an allowed value, so neither can become a confirmed answer.

## Open / next
- Align `usage.py::_send` with the legal web app's usage-analytics calls (currently a guess).
- First run of the web app inside Dataiku.
- Vision reader for scanned PDFs / images (reuse the legal platform page pipeline).
- Optional: split Call 2 flags into "not in evidence" (title/description) vs "please confirm" (impact/
  recommendation); show only valuation assumptions that applied; visible "<To be confirmed>" markers.
- CISD to confirm: impact/likelihood rules, more standard finding wording, severity labels.
- Documentation of every step, what and why, is kept on the user's Notion page
  "CISD AI-Assisted Risk Assessment" (build log at the end).
