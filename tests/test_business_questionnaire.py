import io

import openpyxl
import pytest

from bsf_portal import business_questionnaire as B
from tests import synthetic as S


def test_unfilled_workbook_has_no_answers():
    bq = B.parse_business_questionnaire(S.build_synthetic_bq(filled=False))
    assert not any(a.answered for a in bq.fields.values())
    assert all(a.value is None for a in bq.nature.values())
    assert bq.application_name is None


def test_placeholders_are_never_answers():
    for text in ("To be filled", "to be filled if \"Other\" was selected", "Select", "Choose an item."):
        assert B._clean(text) is None
    assert B._clean("N/A") == "N/A"          # a genuine answer
    assert B._clean(" 120  ") == "120"


def test_filled_workbook_is_keyed_by_label_not_by_row_number():
    bq = B.parse_business_questionnaire(S.build_synthetic_bq())
    assert bq.value("application_name") == "Demo App"
    assert bq.value("business_owner") == "Owner One"          # label had a trailing space
    assert bq.value("business_owner_contact") == "Contact Two"  # not confused with 'Business Owner'
    assert bq.value("users_count") == "120"
    assert bq.value("application_access") == "Internal Application"
    assert bq.value("high_integrity") == "No"
    assert bq.fields["application_name"].cell == "Application Information!C3"
    assert bq.value("intended_users_other") is None          # conditional follow-up left as placeholder


def test_nature_options_and_their_yes_no():
    bq = B.parse_business_questionnaire(S.build_synthetic_bq())
    by_label = {k.split(" (")[0]: v.value for k, v in bq.nature.items()}
    assert by_label == {"Financial": "No", "Transactional": "No", "Non-Financial and Non-Transactional": "Yes"}


def test_data_elements_levels_and_custom_rows():
    bq = B.parse_business_questionnaire(S.build_synthetic_bq(
        elements={"Account Numbers": ("Yes", "Strictly Confidential"), "Name": ("No", "Select"),
                  "Basic Salary": ("Yes", "confidential")},
        custom={"Loyalty tier": "Internal Use"}))
    yes = {e.name: e.level for e in bq.data_elements if e.present}
    assert yes == {"Account Numbers": "Strictly Confidential", "Basic Salary": "Confidential"}  # case normalised
    assert [e.present for e in bq.data_elements if e.name == "Name"] == [False]
    unanswered = [e for e in bq.data_elements if e.present is None]
    assert len(unanswered) == 3
    assert [(e.name, e.level) for e in bq.custom_elements] == [("Loyalty tier", "Internal Use")]


def test_inconsistent_answers_raise_issues():
    bq = B.parse_business_questionnaire(S.build_synthetic_bq(
        elements={"Name": ("Yes", "Select"), "User ID": ("No", "Public")},
    ))
    text = " ".join(bq.issues)
    assert "'Name' is marked Yes but has no classification" in text
    assert "'User ID' is marked No but has a classification" in text


def test_application_name_mismatch_between_sheets_is_reported():
    data = S.build_synthetic_bq()
    wb = openpyxl.load_workbook(io.BytesIO(data))
    wb["Introduction"]["B6"] = "Other Name"
    buf = io.BytesIO()
    wb.save(buf)
    bq = B.parse_business_questionnaire(buf.getvalue())
    assert any("differs between 'Introduction'" in i for i in bq.issues)


def test_wrong_workbook_is_rejected_with_a_clear_message():
    wb = openpyxl.Workbook()
    wb.active.title = "Sheet1"
    buf = io.BytesIO()
    wb.save(buf)
    assert B.looks_like_business_questionnaire(buf.getvalue()) is False
    with pytest.raises(B.QuestionnaireError) as e:
        B.parse_business_questionnaire(buf.getvalue())
    assert "missing sheet" in str(e.value)


def test_non_excel_bytes_are_rejected():
    with pytest.raises(B.QuestionnaireError):
        B.parse_business_questionnaire(b"definitely not a workbook")
