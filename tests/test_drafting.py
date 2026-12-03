import json

import pytest

from bsf_portal import controls as C
from bsf_portal import drafting as D
from bsf_portal import platform_io as P


def finding():
    return C.Finding("c.1", "Data is not encrypted at rest.", "Cryptography", ["x"], [C.PLACEHOLDER_TEXT], [C.PLACEHOLDER_TEXT],
                     "High", "Likely", "High", 16, "basis", False, answer="No")


GOOD = json.dumps({"description": ["Data is stored unencrypted."], "impact_statement": ["Disclosure if the disk is lost."],
                   "recommendation": ["Enable database encryption.", "Manage keys centrally."]})


def test_draft_fills_wording_only_and_flags_it():
    f = finding()
    seen = {}

    def llm(system, user):
        seen["system"], seen["user"] = system, user
        return GOOD

    out = D.draft_wording(llm, f, application="Demo", question="Is data encrypted?", criticality="Crown Jewel")
    assert out.ai_drafted and out.recommendation == ["Enable database encryption.", "Manage keys centrally."]
    assert (out.severity, out.impact, out.likelihood, out.title) == ("High", "High", "Likely", "Data is not encrypted at rest.")
    assert "never rate its severity" in seen["system"] and "<data>" in seen["user"] and "Demo" in seen["user"]


@pytest.mark.parametrize("reply", ["no json here", "{\"description\": []}", "{bad json}",
                                   json.dumps({"description": ["a"], "impact_statement": [], "recommendation": ["r"]})])
def test_bad_model_output_is_rejected_and_the_finding_is_left_untouched(reply):
    f = finding()
    with pytest.raises(D.DraftError):
        D.draft_wording(lambda s, u: reply, f, application="A", question="Q", criticality="Low")
    assert not f.ai_drafted and f.recommendation == [C.PLACEHOLDER_TEXT]


def test_long_or_numerous_items_are_trimmed():
    reply = json.dumps({"description": ["a"] * 5, "impact_statement": ["b" * 900], "recommendation": ["c"] * 9})
    out = D.draft_wording(lambda s, u: reply, finding(), application="A", question="Q", criticality="Low")
    assert len(out.description) == 2 and len(out.recommendation) == 4 and len(out.impact_statement[0]) == 400


def test_reasoning_blocks_are_stripped():
    assert P.strip_reasoning("<think>plan</think> answer") == "answer"
    assert P.strip_reasoning("answer <think>cut off") == "answer"


def test_llm_unavailable_outside_dataiku():
    with pytest.raises(P.PlatformError):
        P.query_llm("s", "u")
