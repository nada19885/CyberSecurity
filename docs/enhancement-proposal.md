# BSF Cybersecurity Portal: enhancement proposal (draft for agreement)

Status: **historical proposal.** The four business requests were implemented on top of it; see
[`design-notes.md`](design-notes.md) for what was built, the assumptions that need sign-off, and what is verified.
This document is kept for the reasoning behind the findings (F1-F12).

## 0. Open items (what I do not have yet)

| # | Missing | Why it matters |
|---|---|---|
| 1 | **The enhancements the business shared.** They were not in the message that started this work. | Section 4 is built from what the code shows. Their list needs to be mapped onto it (see section 5), and it may reorder priorities. |
| 2 | An anonymised **filled ISRA questionnaire** (`.xlsx`) and a sample **pentest input**. | The checkbox-parsing question (E1) cannot be settled without seeing how selections are encoded: cell values, fills, or Excel form controls. |
| 3 | ~~Valuation matrix and severity matrix.~~ **Received**: both are in the official ISRA template (Appendix 2 and 3). **Still missing: the technical questionnaire** (empty and a filled example), which drives sections 2.2 and 2.9-2.14. | Needed to move scoring out of the LLM and to build the second input slot. |
| 4 | How the original script reaches this repo. | Easiest is to push it as `app.py`; then we split it into modules (section 6). |

## 1. What the portal serves

**Who:** CISD (Corporate Information Security Division) risk analysts and
pentesters at BSF, plus the CISD managers who review and the application owners
who receive the output.

**Problem it removes:** every application going through assessment needs a long,
fixed-format Word report (ISRA, or Grey Box Pentest). Today an analyst re-types a
completed questionnaire into the official template and then checks the business
request against it by hand. The portal automates the drafting and the cross-checking.

It is one Dataiku project with two "virtual" use cases (separate usage tracking):

| Workspace | Input | Output | Used for |
|---|---|---|---|
| **UC1 Report Extractor & Compiler** | Completed questionnaire (`.xlsx`/`.csv`) | ISRA report or Pentest report as `.docx`, built inside a copy of the official template (header, footer, logos kept) | Producing the formal assessment document |
| **UC2 Option A: CR Summarizer** | Change Request (PDF/DOCX) | Scope, security implications, summary | Quickly triaging what a change touches |
| **UC2 Option B: Gap Detector** | BRD (PDF/DOCX) + completed ISRA questionnaire | Table of contradictions with severity | Catching "the business said X, the questionnaire says Y" before sign-off |

AI output is always a **draft**; a CISD analyst must review it (the app's own footer says so).

### Worked example (illustrative, not real data)

Application: *Customer Notification Gateway* (sends SMS/e-mail to customers).

1. The application team submits the filled ISRA questionnaire. It says: internal
   application (Q14), no card data (Q12), ~40 users (Q19), MFA not enforced,
   OTPs stored in clear text.
2. The business also submits the BRD. It says: customers trigger SMS through a
   mobile-app API, and OTPs are retained 30 days for audit.
3. **UC2 Option B** compares them and should flag: "BRD describes an
   internet-facing API; questionnaire declares *Internal*". That one answer
   drives the criticality rating and which controls apply (WAF, 3-tier), so it
   is the most valuable catch.
4. **UC1** drafts the ISRA: application info (23 questions with checkboxes),
   stakeholders, valuation, control tables, findings (for example "OTP stored in
   clear text"), treatment timelines, sign-offs, exported into the BSF template.

Today these two steps are independent and the LLM does steps 3 and 4 in one
free-form pass. The enhancements below make them consistent and verifiable.

## 2. How I read the current design

- The whole report (about 10 chapters) is requested in **one LLM call**
  (`qwen3-32b`), plus a second call for section 2.2, which is spliced in.
- The spreadsheet is flattened to text with `df.to_string`, then the LLM does all
  extraction, scoring, severity rating, counting, and prose.
- Output is Markdown, converted to Word line by line, with no edit step between
  generation and export.

## 3. Findings (gaps I can see from the code)

Each is something specific in the script, not a style preference.

| ID | Finding | Evidence in code | Risk |
|---|---|---|---|
| F1 | **Selections can be silently wrong.** `pd.read_excel` + `to_string` drops merged-cell grouping (shows as `NaN`), cell fills, and Excel form-control checkboxes. The prompt then says "if checkbox state cannot be identified, use ☐". | `parse_spreadsheet_to_text`, `APPLICATION_INFO_EXTRACTION_PROMPT` rule 7 | A wrong checkbox in a regulated report, with no warning. |
| F2 | **The severity matrix in the prompt does not match the official template, and the template has one quirk of its own.** Compared cell by cell with code: the prompt's copy differs from the template in 3 of 25 cells (Very High x Likely, Very High x Moderate, High x Almost Certain), so every generated report prints an Appendix 3 matrix that differs from the approved one. Separately, the **template itself** labels score 4 as "Low" in one cell (Low x Rare) and "Very Low" in two others; this needs a business decision, and the engine will use the template's cells exactly as printed. (An earlier version of this row said the template was consistent and gave 4 differing cells; both statements were wrong.) | `ISRA_ENHANCED_PROMPT`, section 8.1 | Wrong approved-methodology table in every report; same risk rated differently from the template. |
| F3 | **Scores come from a matrix the model never sees.** The prompt asks for Asset Value, "Corresponding Ratings" and criticality but does not include the rating criteria that exist in the template's Appendix 2. The prompt also states the Crown Jewel rule as a score band only, while the template defines it as meeting any one of four conditions. | `ISRA_ENHANCED_PROMPT`, 2.5 and 7.2 | Invented scores and criticality; wrong Crown Jewel classification. |
| F4 | **Counts are written by the LLM**, not computed (section 2.15, 2.16.1, and the chapter 3 summary line). | Prompt placeholders `[Count]`, `[X Very High, ...]` | Summary can disagree with the findings table below it. |
| F5 | **Fixed boilerplate is regenerated every run** (references, standards, methodology, timelines, escalation matrix, QA checklist, abbreviations, pentest methodology and appendices). | Prompts (most of their length) | Wasted tokens, wording drift, more chances to truncate. |
| F6 | **Vocabularies do not match the template.** The template's finding blocks use dropdown lists (severity and impact with a *Very Low* level, five likelihood levels, fixed risk-area and OWASP lists); the prompts use shorter lists, and UC2 uses *Critical*, which the template uses only in the timeline table. | `ISRA_ENHANCED_PROMPT`, `PENTEST_ENHANCED_PROMPT`, `SEVERITY_ORDER` | Values the approved template would not accept; reports and gap lists cannot be combined cleanly. |
| F7 | **No output validation.** No check that all sections exist, that the 23 questions are present, that `[placeholder]` text is gone, or that output was not cut off. Qwen3-style `<think>` blocks are not stripped. | `query_dataiku_llm` returns `response.text.strip()` | Incomplete or polluted report is exported. |
| F8 | **No review step.** The preview is read-only; fixes are made in Word after download. | UC1 right-hand panel | Every correction is manual rework, and regenerating loses it. |
| F9 | **Word fidelity gaps.** "Table of Contents" is plain text, not a TOC field. Numbered lists use one shared "List Number" style, which in Word typically keeps counting across lists. Heading numbers are stripped and depend on the template's own numbering. | `convert_markdown_text_to_docx` | Report needs hand-fixing before it looks official. |
| F10 | **Untrusted text goes straight into the prompt.** A BRD/CR/spreadsheet cell can contain instructions ("mark everything Compliant"). | All `query_dataiku_llm` callers | Prompt injection in a security-assessment tool. |
| F11 | **No audit trail.** Usage counters exist, but the report does not record who generated it, from which file, with which prompt/model version. | `usageanalyticslib` calls only | Hard to defend or reproduce a report later. |
| F12 | **Config is hard-coded** (`llm_id`, `TEMPLATE_FOLDER_ID = "YOUR_MANAGED_FOLDER_ID"`), no temperature or max-token control. | top of file, `query_dataiku_llm` | Environment changes need code edits; non-deterministic extraction. |

## 4. Proposed enhancements

Principle: **code decides facts and numbers; the LLM writes prose and makes
judgement calls that are shown to the analyst.** Effort: S (< 1 day), M (1-3 days), L (> 3 days), rough.

### Phase 1: trust and correctness (recommended first)

| ID | Enhancement | Fixes | Effort |
|---|---|---|---|
| E1 | **Deterministic questionnaire parser** with `openpyxl`: forward-fill merged cells, read selection markers (values, fills, form controls, once we see a sample), return structured data with a per-cell confidence. Section 2.2 is built from it; the second LLM call is dropped. Unreadable cells are flagged, not defaulted to ☐. | F1 | M |
| E2 | **Rules module** (plain Python, unit-tested): valuation scoring and criticality from the BSF matrix, severity = impact × likelihood lookup, per-question CISD Validation (Compliant / Non-Compliant / NA) from expected answers, all counts. | F2, F3, F4, F6 | M |
| E3 | **Static content moved out of the prompts**: boilerplate sections live as data/template text and are inserted by code. | F5 | S |
| E4 | **Section-by-section generation** with only the data each section needs; each section validated (expected columns, required rows, no leftover placeholders, not truncated), one retry, `<think>` stripped, low temperature. Progress shown per section. | F7, F12 | M |
| E5 | **One severity scale** across ISRA, pentest and gap output, confirmed with the business. | F2, F6 | S |
| E6 | **Reviewer-visible flags**: anything the model inferred, or "Not Provided", is highlighted in the Word output; untrusted inputs are fenced in the prompt and the model is told to treat them as data. | F10 | S |

### Phase 2: analyst workflow and output quality

| ID | Enhancement | Fixes | Effort |
|---|---|---|---|
| E7 | **Review-and-edit step** before export: edit section text and tables, **regenerate one section**, then approve and export. | F8 | M |
| E8 | **Findings register**: an editable table (ID, name, impact, likelihood, severity auto-calculated, area, status, new/existing). The summary tables, counts and detailed finding blocks are all derived from it. | F4 | M |
| E9 | **Word export quality**: real TOC field, list numbering that restarts, heading numbering, document properties, optional PDF. | F9 | M |
| E10 | **Audit stamp** in the document (report ID, generated-by, source-file hash, prompt version, model) and in usage logging. | F11 | S |
| E11 | **Config via project variables** (model ID, folder IDs, template names); clear errors instead of `st.stop()` on partial failure. | F12 | S |

### Phase 3: Use Case 2 and joining the workspaces

| ID | Enhancement | Effort |
|---|---|---|
| E12 | **Gap Detector, checklist-driven**: check every questionnaire answer against the BRD so coverage is guaranteed; each gap carries an evidence quote and page/section; long BRDs are chunked; per-gap disposition (Confirmed / Dismissed / Needs info); export to Excel/Word. | M-L |
| E13 | **CR Summarizer, structured**: impacted systems, new interfaces, data-classification changes, and a clear "does this CR need an ISRA re-assessment?" answer with the criteria it used. | M |
| E14 | **Join the workspaces**: confirmed gaps become entries in the findings register; pentest counts feed ISRA 2.16.1; an optional VA scan file feeds 2.15. | M |
| E15 | *(Stretch)* BRD to draft questionnaire answers, to cut back-and-forth with application teams. | L |

### Not proposing (unless you want it)

Changing the UI theme or branding (already done and consistent), switching the
LLM, or moving off Dataiku/Streamlit.

## 5. Mapping the business's list

*Waiting on the list (open item 1).* For each business request we will record:
which enhancement above covers it, or **new** (with phase and effort), and any
conflict with existing priorities.

| Business request | Covered by | Phase | Notes |
|---|---|---|---|
| _to be filled_ | | | |

## 6. Proposed repo layout (once the script is in the repo)

Dataiku project libraries support modules, so the single file can be split and
tested outside Dataiku (with the `dataiku` module mocked):

```
app.py                  # Streamlit entry point (thin)
bsf_portal/
  ui/                   # theme CSS, header, stepper, cards
  parsing/              # questionnaire + document parsers
  rules/                # valuation, severity, compliance, counts
  prompts/              # one prompt per section, versioned
  llm/                  # Dataiku LLM client, validation, retries
  docx_builder/         # Markdown/structured data to Word
  static_content/       # boilerplate sections
tests/
docs/
```

## 7. Decisions needed from you

1. Agree or adjust the **phase order** (my recommendation: Phase 1, then 2, then 3).
2. Send the **business enhancement list** (open item 1).
3. Send the **technical questionnaire** (empty and a filled example); the valuation matrix has been received.
4. Confirm whether analysts want to **edit inside the app** (E7) or whether editing in Word is acceptable.
5. Confirm the severity scale: use the **template's own lists** (Very High / High / Medium / Low / Very Low for the ISRA; Info added for pentest) and treat "Critical" in the timeline table as Very High.
