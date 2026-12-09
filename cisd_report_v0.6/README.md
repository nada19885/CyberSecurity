# CISD AI-Assisted Report Generation — v0.6

v0.6 makes the input side general: any Excel workbook or Word/PDF document is read faithfully
(every cell with its address; dropdown options, pre-set form text, checkboxes and comments as facts),
the model fills the template's fields from it with an exact quote for every answer, Python checks
every quote, a second request verifies each answer, and whatever is missing, unclear or contradictory
is shown to the analyst to fill or confirm. Large uploads are split into several requests and merged.


Python package for the ISRA report flow. Phase 1 covers steps 2–6 and 9 of the agreed flow.
The full design and the reasons behind it are in the Notion page
"CISD AI-Assisted Report Generation — Design & Build Log".

## Layout
```
cisd_report/
  config.py              model IDs, folders, parsing settings
  evidence.py            evidence items with source references (E1, E2, ...)
  validation.py          step 4: checks LLM Call 1 answers against the evidence
  parsers/excel.py       step 2: any workbook, read faithfully (cell addresses, dropdown options, pre-set text, checkboxes)
  parsers/text.py        step 2: plain text
  isra/fields.py         step 3: the 59 fields the ISRA template needs
  isra/prompts.py        step 3: LLM Call 1 prompt
  isra/valuation.py      step 5: Appendix 2 criticality
  isra/controls.py       step 6: control rules table (for CISD confirmation)
  isra/findings_catalog.py  template sample findings (standard wording)
  isra/derived.py        confidentiality / PCI worked out by Python; consistency checks
  isra/findings.py       steps 8-9: findings with proposed impact / likelihood and matrix severity
  isra/call2.py          LLM Call 2: drafts wording for findings without CISD standard text (analyst approves)
  llm.py                 the one place that calls the Dataiku LLM Mesh (temperature 0, JSON answers)
  isra/workflow.py       one saved assessment: files, extraction, analyst answers, ratings, wording, report, audit
  tool2/cr_brd.py        CR summary and BRD vs questionnaire gaps, every point quote-checked
  parsers/docx.py        Word documents (paragraphs and table rows)
  parsers/pdf.py         PDF text (PyMuPDF or pdfplumber if the code env has one)
  storage.py             Managed Folder / local folder
  webapp_api.py          the web app's backend routes
  usage.py               usage tracking per workspace (<PROJECT>_REPORTS / <PROJECT>_ANALYZER)
webapp/                  the Dataiku web app: body.html (HTML tab), style.css, app.js, backend.py (Python tab)
  isra/report.py         step 11: fills the ORIGINAL ISRA Word template + Open Items
  word/ooxml.py          edits a .docx in place with the standard library only
  common/severity.py     step 9: Appendix 3 matrix and timelines
tests/test_phase1.py     validation, valuation, controls, parsing
tests/test_call2.py      Call 2 checks with a fake model
tests/test_webapp.py     workflow, CR & BRD checks, routes
tests/test_report.py     template filling (needs the template; set CISD_ISRA_TEMPLATE)
tools/make_sample_questionnaire.py   fictional filled questionnaire for testing
tools/demo_pipeline.py               end-to-end run (LLM Call 1 simulated)
tools/run_webapp_locally.py          the web app outside Dataiku (stand-in model)
tools/demo_report.py                 fills the template for the sample: python tools/run_webapp_locally.py          the web app outside Dataiku (stand-in model)
tools/demo_report.py <template.docx>
samples/Sample_Questionnaire_Customer_Portal.xlsx
```

## Run
```
pip install openpyxl pytest
python -m pytest -q tests
python tools/demo_pipeline.py samples/Sample_Questionnaire_Customer_Portal.xlsx
```

## In Dataiku
Copy `cisd_report/` into the project library (`lib/python/`). Set `TEMPLATE_FOLDER_ID` and
`ASSESSMENT_FOLDER_ID` in `config.py`. LLM Call 1 is not wired yet: build the prompt with
`isra.prompts.build_call1(store)` and send it with the same `complete_json` helper as the
legal platform (temperature 0, `/no_think`).
