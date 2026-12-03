"""Usage analytics, with the same per-workspace "virtual project" split as before.

The Dataiku usage library is optional: outside Dataiku every call is a harmless no-op, so the
app (and its tests) run anywhere.
"""
from __future__ import annotations

import os
import sys

import streamlit as st

try:                                    # pragma: no cover - only inside Dataiku
    sys.path.insert(0, "/dataiku/design/plugins/dev/usage-analytics-lib/python-lib")
    from usageanalyticslib import init_usage_record, increment_usage as _increment, save_usage_record, reset_conversation
except Exception:                       # pragma: no cover
    def init_usage_record():
        st.session_state.setdefault("usage_record", {"project_key": "local", "session_id": "local"})

    def _increment(field, amount=1):
        rec = st.session_state.setdefault("usage_record", {})
        rec[field] = rec.get(field, 0) + amount

    def save_usage_record(*a, **k):
        return None

    def reset_conversation(*a, **k):
        return None


def increment_usage(field: str, amount: int = 1) -> None:
    try:
        _increment(field, amount)
    except Exception:                   # usage tracking must never break the app
        pass


_BASE_PROJECT_KEY = os.environ.get("DKU_CURRENT_PROJECT_KEY", "unknown_project")
UC1 = "Use Case 1: Report Extractor & Compiler"
UC2 = "Use Case 2: Interactive CR & BRD Analyzer"
WORKSPACE_PROJECT_KEYS = {UC1: "%s_REPORTS" % _BASE_PROJECT_KEY, UC2: "%s_ANALYZER" % _BASE_PROJECT_KEY}


def activate_workspace_usage_record(workspace_name: str) -> None:
    """Point ``st.session_state.usage_record`` at a per-workspace record so each workspace's
    usage shows up under its own virtual project key, with its own session id (so the two
    never overwrite each other's file)."""
    virtual_key = WORKSPACE_PROJECT_KEYS[workspace_name]
    storage_key = "usage_record__%s" % virtual_key
    if storage_key not in st.session_state:
        base = dict(st.session_state.get("usage_record", {}))
        base["project_key"] = virtual_key
        suffix = "reports" if virtual_key.endswith("_REPORTS") else "analyzer"
        base["session_id"] = "%s_%s" % (base.get("session_id", ""), suffix)
        for f in ("message_count", "llm_request_count", "attachment_count", "error_count"):
            base[f] = 0
        st.session_state[storage_key] = base
    st.session_state.usage_record = st.session_state[storage_key]
