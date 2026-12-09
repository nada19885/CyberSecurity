"""Central configuration. Edit here, nowhere else.

Model IDs are the ones already registered in the team's Dataiku LLM Mesh
(same as the legal platform).
"""

# --- Models --------------------------------------------------------------------
TEXT_LLM_ID = "openai:Nutamix_GPU:qwen3-32b"                          # Call 1, Call 2, writing
VISION_LLM_ID = "openai:qwen3-6-35b-a3b-fp8:qwen36-35b-a3b-fp8-1"      # images, scanned pages
LLM_TEMPERATURE = 0.0          # same input -> same output
TEXT_LLM_CONTEXT_TOKENS = 32_000   # raise if the Dataiku connection is configured for more
EVIDENCE_TOKEN_BUDGET = 14_000     # evidence per Call 1 request; more is split into several requests
                                   # (the window also holds the field list ~3k and the answer ~8k)
VERIFY_TOKEN_BUDGET = 12_000       # answers per verification request

# --- Storage (Dataiku Managed Folders) ----------------------------------------
TEMPLATE_FOLDER_ID = "Data"       # folder holding the ISRA template and logo.png
ASSESSMENT_FOLDER_ID = "Data"     # assessments are saved under /assessments/<id>/ in this folder
LOGO_FILENAME = "logo.png"
ISRA_TEMPLATE_FILENAME = "TEMPLATE_APPLICATION_Information Security Risk Assessment Report_V0.1.docx"
PENTEST_TEMPLATE_FILENAME = "TEMPLATE_APPLICATION_Penetration_Testing_Report_V1.0.docx"

# --- Excel parsing ---------------------------------------------------------------
# Nothing to configure: parsers/excel.py records facts about the cells (dropdown
# options, pre-set text copied from hidden cells) and the model reads the rows.
# There is no list of placeholder words or sheet names to maintain.
