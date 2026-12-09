"""Usage tracking for the monitoring dashboard, one virtual project key per workspace.

The old Streamlit app split usage into <PROJECT>_REPORTS (ISRA reports) and
<PROJECT>_ANALYZER (CR & BRD), through the usage-analytics plugin library.
This keeps the same split. The plugin's Flask calls are the ones the legal
case web app uses; set them in _send() below (the only place to change).
Tracking never breaks the app: any error is printed and ignored.
"""

from __future__ import annotations

import os
import sys
from typing import Optional

PLUGIN_PATH = "/dataiku/design/plugins/dev/usage-analytics-lib/python-lib"
BASE_KEY = os.environ.get("DKU_CURRENT_PROJECT_KEY", "unknown_project")
WORKSPACE_KEYS = {"reports": f"{BASE_KEY}_REPORTS", "analyzer": f"{BASE_KEY}_ANALYZER"}
FIELDS = ("message_count", "llm_request_count", "attachment_count", "error_count")


def _lib():
    if PLUGIN_PATH not in sys.path:
        sys.path.insert(0, PLUGIN_PATH)
    import usageanalyticslib  # noqa: F401  (plugin library, Dataiku only)
    return usageanalyticslib


def _send(project_key: str, session_id: str, field: str, amount: int) -> None:
    """Record `amount` on `field` for this virtual project / session.
    >>> Align these calls with the legal case web app's backend <<<"""
    lib = _lib()
    record = lib.init_usage_record(project_key=project_key, session_id=session_id)
    lib.increment_usage(field, amount, record=record)
    lib.save_usage_record(record)


def track(workspace: str, user: Optional[str], field: str, amount: int = 1) -> None:
    if field not in FIELDS:
        return
    project_key = WORKSPACE_KEYS.get(workspace, BASE_KEY)
    session_id = f"{user or 'unknown'}_{workspace}"
    try:
        _send(project_key, session_id, field, amount)
    except Exception as e:  # noqa: BLE001 - tracking must never break the app
        print(f"[usage] not recorded ({project_key} {field} +{amount}): {e}")
