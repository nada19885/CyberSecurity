# BSF Cybersecurity Portal

A Streamlit app (runs as a Dataiku webapp) that helps CISD analysts produce two official reports and
review change requests.

| Workspace | What it does |
|---|---|
| **Report Extractor & Compiler** | Builds the **Information Security Risk Assessment** (from the business and technical questionnaires) or the **Grey Box Penetration Testing** report (from the tester's findings) **inside a copy of the official Word template**. |
| **CR & BRD Analyzer** | Summarises a change request; compares a BRD against the questionnaires to expose contradictions. |

The guiding rule: **facts come from the questionnaires, the approved rules or the tester; the language model never
originates a finding, a score or a count.** See [`docs/design-notes.md`](docs/design-notes.md).

## Layout

```
app.py                      Streamlit UI (thin)
bsf_portal/
  docx_ops.py, toc.py       fill an existing Word template in place (controls, charts, TOC, hygiene)
  rules.py                  valuation / criticality / severity, read from the official template at run time
  business_questionnaire.py deterministic parser for the dropdown-based business questionnaire
  technical.py              question list from the template; best-effort workbook reader
  profile.py                resolves the application's facts; flags conflicts, never guesses
  controls.py               applicability + compliance + rule-derived findings
  isra.py                   the risk assessment report builder
  pentest.py, pentest_input.py   the pentest report builder; tester findings sheet + evidence
  drafting.py               optional LLM wording for findings that have no approved wording
  workflow.py               logic behind the review screens (pure, tested)
  platform_io.py, usage.py  Dataiku access and usage tracking (no-ops outside Dataiku)
  ui_theme.py, doc_text.py  look and feel; text extraction for the analyser
tests/                      synthetic-data tests (+ template tests that skip without the samples)
docs/                       proposal and design notes
```

## Configuration

Set as environment variables or Dataiku project variables:

| Variable | Meaning | Default |
|---|---|---|
| `BSF_TEMPLATE_FOLDER_ID` | Managed folder holding the two official `.docx` templates | none (the app then asks for an upload) |
| `BSF_LLM_ID` | LLM Mesh id (used by the analyser and the optional wording draft) | `openai:Nutamix_GPU:qwen3-32b` |
| `BSF_LOGO_FOLDER_ID`, `BSF_LOGO_FILENAME` | Logo location | `Data`, `logo.png` |

Template file names are matched as delivered, with the earlier underscore spelling as a fallback.

## Deploying to Dataiku

1. Copy `bsf_portal/` into the project library (`lib/python`) and use `app.py` as the Streamlit webapp's code.
2. Use a code environment with the packages in `requirements.txt`.
3. Put the official templates in a managed folder and set `BSF_TEMPLATE_FOLDER_ID`.

Reports contain **table-of-contents fields**: Word asks to update fields when the file is opened; answer **Yes** to
fill in the page numbers.

## Tests

```bash
pip install -r requirements.txt
python -m pytest -q
```

Most tests use only invented data. Tests that need the real templates read them from `./samples/`
(**git-ignored; never commit them**: they contain real names, hosts and findings) and skip when absent.
`.gitignore` also blocks `*.docx`, `*.xlsx`, `*.pdf` and `out/`.
