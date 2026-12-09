"""CISD AI-assisted report generation.

Layout of the package:
  config.py              model IDs, folder IDs, limits (one place to edit)
  evidence.py            Evidence items with source references; the evidence store
  validation.py          Step 4: checks the LLM's answers against the evidence
  parsers/               Step 2: one parser per input type
  common/severity.py     Step 9: risk severity matrix (Appendix 3)
  isra/fields.py         Step 3: every question the ISRA template needs
  isra/valuation.py      Step 5: application criticality (Appendix 2)
  isra/controls.py       Step 6: control applicability and compliance (2.9-2.14)
  isra/findings_catalog.py  standard finding texts (template samples)

The LLM reads and writes; Python decides and calculates. Missing information
is unknown: never "No", never Compliant, never a finding.
"""

__version__ = "0.4.0"
