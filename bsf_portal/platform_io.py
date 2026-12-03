"""Everything that touches Dataiku, in one place, with graceful fallbacks.

Nothing else imports ``dataiku``; outside Dataiku (tests, local runs) every function
degrades to "not available" instead of failing, and the UI then asks the user to upload.
"""
from __future__ import annotations

import base64
import io
import os
import re
from typing import Optional

try:                                  # pragma: no cover - only present inside Dataiku
    import dataiku
except Exception:                     # pragma: no cover
    dataiku = None

LLM_ID = os.environ.get("BSF_LLM_ID", "openai:Nutamix_GPU:qwen3-32b")
LOGO_FOLDER_ID = os.environ.get("BSF_LOGO_FOLDER_ID", "Data")
LOGO_FILENAME = os.environ.get("BSF_LOGO_FILENAME", "logo.png")
TEMPLATE_FOLDER_ID = os.environ.get("BSF_TEMPLATE_FOLDER_ID", "")

# The official templates as delivered, plus the underscore spelling used by the first version of the app.
ISRA_TEMPLATE_NAMES = (
    "TEMPLATE_APPLICATION_Information Security Risk Assessment Report_V0.1.docx",
    "TEMPLATE_APPLICATION_Information_Security_Risk_Assessment_Report_V0_1.docx",
)
PENTEST_TEMPLATE_NAMES = (
    "TEMPLATE_APPLICATION_Penetration_Testing_Report_V1.0.docx",
    "TEMPLATE_APPLICATION_Penetration_Testing_Report_V1_0.docx",
)


class PlatformError(Exception):
    pass


def _variable(name: str) -> Optional[str]:
    if os.environ.get(name):
        return os.environ[name]
    if dataiku is not None:           # pragma: no cover
        try:
            return dataiku.get_custom_variables().get(name)
        except Exception:
            return None
    return None


def read_folder_file(folder_id: str, candidates, *, slash_variants: bool = True) -> Optional[bytes]:
    """First readable file among *candidates* in a Dataiku managed folder, else None."""
    if dataiku is None or not folder_id:
        return None
    for name in candidates:
        for path in ([name, "/" + name] if slash_variants else [name]):
            try:                      # pragma: no cover
                folder = dataiku.Folder(folder_id)
                with folder.get_download_stream(path) as stream:
                    data = stream.read()
                if data:
                    return data
            except Exception:
                continue
    return None


def load_template(kind: str) -> Optional[bytes]:
    """The official template for ``"isra"`` or ``"pentest"`` from the managed folder, or None."""
    names = ISRA_TEMPLATE_NAMES if kind == "isra" else PENTEST_TEMPLATE_NAMES
    return read_folder_file(_variable("BSF_TEMPLATE_FOLDER_ID") or TEMPLATE_FOLDER_ID, names)


def load_logo_bytes() -> Optional[bytes]:
    return read_folder_file(LOGO_FOLDER_ID, (LOGO_FILENAME,))


def logo_data_uri(data: Optional[bytes] = None) -> Optional[str]:
    """The logo as a base64 data URI, so no external network call is needed."""
    data = data if data is not None else load_logo_bytes()
    if not data:
        return None
    mime = "image/png"
    if data[:3] == b"\xff\xd8\xff":
        mime = "image/jpeg"
    elif data.lstrip()[:5] in (b"<?xml", b"<svg "):
        mime = "image/svg+xml"
    return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))


def tab_icon(data: Optional[bytes] = None):
    data = data if data is not None else load_logo_bytes()
    if data:
        try:
            from PIL import Image
            return Image.open(io.BytesIO(data))
        except Exception:
            pass
    return "\U0001f6e1️"


_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_reasoning(text: str) -> str:
    """Remove a reasoning model's <think> block (closed, or left open by truncation)."""
    text = _THINK.sub("", text or "")
    text = re.sub(r"<think>.*\Z", "", text, flags=re.S | re.I)
    return text.strip()


def query_llm(system_prompt: str, user_prompt: str, *, temperature: float = 0.1) -> str:
    """One chat completion through the Dataiku LLM Mesh. Raises PlatformError on any failure."""
    if dataiku is None:
        raise PlatformError("The Dataiku LLM Mesh is not available in this environment.")
    try:                              # pragma: no cover
        project = dataiku.api_client().get_default_project()
        completion = project.get_llm(_variable("BSF_LLM_ID") or LLM_ID).new_completion()
        try:
            completion.settings["temperature"] = temperature
        except Exception:
            pass
        completion.with_message(system_prompt, role="system")
        completion.with_message(user_prompt, role="user")
        response = completion.execute()
    except Exception as exc:          # pragma: no cover
        raise PlatformError("Dataiku LLM Mesh connection failed: %s" % exc) from exc
    if not response.success:          # pragma: no cover
        raise PlatformError("The LLM executed the query but returned a failed status.")
    return strip_reasoning(response.text)   # pragma: no cover
