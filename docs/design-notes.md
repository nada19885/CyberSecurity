# Design notes

## What changed and why

The four requests from the business, and how each is addressed.

1. **Format must match the approved one.** The report is no longer redrawn. The official template is opened and
   only the variable parts are filled: cover, table of contents (regenerated), native chart, dropdown content
   controls (with the template's own lists), approved static chapters, header/footer. The old code deleted the whole
   template body (cover, TOC, charts, SmartArt, dropdowns) and rebuilt a simpler document.
2. **Pentest findings must come from the tester.** Findings and evidence are supplied by the tester (a findings
   sheet with the template's dropdown lists, or a form). Nothing, including the model, writes a finding. Severity is
   calculated from impact and likelihood with the template's own matrix (the template's six sample findings all
   agree with it). A report with no findings requires an explicit confirmation.
3. **Risk-assessment findings must follow the application's criticality.** Criticality is computed from the valuation
   rules in the template's appendix. Each control is checked for applicability (the template states it in the
   question, e.g. "Applicable for Crown Jewels and Internet Facing applications"), then against the expected answer.
   A non-compliant, applicable control becomes a finding whose impact follows the criticality and whose severity is
   read from the template's matrix. The template's approved wording is reused where it exists.
4. **Several input files.** One slot per document type (business questionnaire, technical questionnaire, evidence
   images, diagrams, findings sheet), each with its own parser and validation.

## Where each part of the risk assessment comes from

| Part | Source |
|---|---|
| Static chapters (references, standards, methodology, risk treatment, escalation, QA checklist, appendices 2-4) | the template, untouched |
| 2.2 application information, 2.3 stakeholders, 2.4 data classification | questionnaires (+ analyst for what neither contains) |
| 2.5 valuation | computed from the template's rating tables |
| 2.9-2.14 answers and *CISD Validation* | technical answers + rules; `Review` where an answer is missing or unclear |
| 3 findings, counts, chart | rules (criticality, applicability, matrix); analyst edits and additions |
| 2.1, 2.6, 2.7, 2.8, 2.15, 2.16, 3.2, 3.4 | analyst; when absent the template's example text is removed and a highlighted marker is left |
| Appendix 1 | the uploaded questionnaires, rendered as tables |

No example text, name, host or screenshot from the template survives into a report: unused media is removed from the
package, and the build fails (`TemplateLeakError`) if example content is found.

## Assumptions that need management sign-off

These are **not** in the documents we were given. Each is visible to the analyst in the app.

1. **Impact and likelihood policy.** `controls.DEFAULT_POLICY`: impact by application criticality
   (Crown Jewel -> Very High, High -> High, Medium -> Moderate, Low -> Low) and likelihood Likely for every derived
   finding. It reproduces the one severity set in the template's sample findings. Analysts can change both per
   finding; the policy should be confirmed or replaced.
2. **Applicability of controls with no stated condition** (for example Maker/Checker): treated as applicable to all.
   Each rule carries a `basis` text.
3. **Data elements 1-22 are customer data, the rest staff data** (section 2.4), inferred from the element names in
   the business questionnaire. Confidentiality for the valuation is the highest level marked Yes across all elements.
4. **Risk area for "People Dimension" findings:** the template's list has no such entry; Application Security is used.
5. **Severity cells are shaded with the template's own palette** (read from its counts table) with readable text;
   the template's sample cells have white text on light grey.
6. **Very Low findings** appear in the detailed findings only: the template's summary table and chart have no such
   category. The pentest dropdown has no *Very Low* or *Info*; a calculated *Very Low* must be set by the tester.
7. **Application access wording** in 2.2 follows the template's example ("Internal application").
8. **Table of contents:** entries are regenerated from the real headings; page numbers are filled by Word when the
   file is opened (a layout engine is needed and is not available in Dataiku).

## Observations about the templates (for the template owners)

* The severity matrix in the old prompt differed from the template's in three cells, and the template's own matrix
  labels one score (4) both *Low* and *Very Low*. The engine uses the template's cells exactly as printed and shows a
  note in the profile tab.
* The template's valuation bands overlap at one user count, and the internal bands stop at an upper bound; larger
  counts raise "the template defines no rating" for the analyst to decide.
* The pentest template numbers its chapters after the findings with the same list counter as the finding numbers
  (so the methodology chapter reads *findings + 1*; the template's own sample reads 7).
* The template's sample findings use two different dropdown vocabularies (one offers *Critical*, the stub offers
  *Major / Strong / Significant / Weak*). The builder chooses the sample whose lists match the approved matrix.
* The pentest template's Severity dropdown lacks *Info*, which its summary table and chart include.

## Verified, and not

* Verified with the real templates (rendered with LibreOffice and inspected as XML): cover, document tables, TOC
  regeneration, valuation, application information, controls, findings, counts and chart, severity colours, evidence
  images, package contents (no leftover media, comments or names).
* **Not verified:** how Word itself displays the result (LibreOffice misrenders row-level dropdown controls in both
  the template and our output), and the **technical questionnaire workbook reader**, because no real technical
  workbook was available. The question list comes from the template; the reader anchors on question text and the app
  lists everything it could not read. Please try it with a real file and report what it misses.
* The optional model-written wording for findings has been tested with a stand-in model only.

## Changing the rules

* Valuation ratings, bands, Crown Jewel conditions, severity matrix and dropdown lists: edit the **template**; the
  app reads them at run time. Unrecognised structure raises an error instead of guessing.
* Control applicability, expected answers and finding titles: `bsf_portal/controls.py` (`RULES`). A rule that no
  longer matches exactly one template question fails loudly (`RuleBindingError`).
* Impact / likelihood policy: `controls.DEFAULT_POLICY`.
