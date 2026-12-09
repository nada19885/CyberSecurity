"""One place that talks to the Dataiku LLM Mesh.

Every LLM call of the package goes through complete_json(): same model
settings (temperature 0, no thinking), same clean-up of the answer (Qwen's
<think> block and ``` fences removed), same JSON parsing. The notebook and
the web app call it; tests pass their own `complete` function instead.
"""

from __future__ import annotations

import json
import re
from typing import Callable, Optional

from . import config


def parse_json(text: str) -> dict:
    """The JSON object inside a model answer."""
    raw = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError("The model did not return a JSON object")
    return json.loads(raw[start: end + 1])


def dataiku_complete(system: str, user: str, llm_id: Optional[str] = None) -> str:
    """Send one request to the Dataiku LLM Mesh; return the answer text."""
    import dataiku  # only available inside Dataiku
    llm = dataiku.api_client().get_default_project().get_llm(llm_id or config.TEXT_LLM_ID)
    completion = llm.new_completion()
    try:
        completion.settings["temperature"] = config.LLM_TEMPERATURE
    except Exception:
        pass
    completion.with_message(system, role="system")
    completion.with_message(user, role="user")
    response = completion.execute()
    if not response.success:
        raise RuntimeError(getattr(response, "error_message", "LLM call failed"))
    return response.text


def complete_json(system: str, user: str, complete: Optional[Callable[[str, str], str]] = None) -> dict:
    """complete(system, user) -> text; defaults to the Dataiku LLM Mesh."""
    return parse_json((complete or dataiku_complete)(system, user))
