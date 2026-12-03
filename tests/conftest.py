"""Shared fixtures. Tests that need the real BSF templates read them from ./samples
(git-ignored, confidential) and are skipped automatically when absent, so the suite
runs anywhere without the confidential files."""
import io
import pathlib

import pytest
from PIL import Image

SAMPLES = pathlib.Path(__file__).resolve().parent.parent / "samples"


def _need(name):
    path = SAMPLES / name
    if not path.exists():
        pytest.skip("confidential sample %s not available" % name)
    return path.read_bytes()


@pytest.fixture(scope="session")
def isra_template_bytes():
    return _need("isra_template.docx")


@pytest.fixture(scope="session")
def pentest_template_bytes():
    return _need("pentest_template.docx")


@pytest.fixture(scope="session")
def real_bq_bytes():
    return _need("business_questionnaire_empty.xlsx")


@pytest.fixture(scope="session")
def real_rules(isra_template_bytes):
    from bsf_portal import rules
    return rules.extract_rules(isra_template_bytes)


def png_bytes(color="white", size=(300, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()
