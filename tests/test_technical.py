import io

import openpyxl
import pytest

from bsf_portal import technical as T
from tests.test_profile_controls import SPEC


def workbook(build):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Technical"
    build(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def q_of(fragment):
    return next(c for c in SPEC.controls if fragment in c.text)


def test_control_answers_are_found_by_question_text_regardless_of_position():
    def build(ws):
        ws["B10"] = q_of("bsf user id").text
        ws["C10"] = "Yes"
        ws["D10"] = "Compliant"
        ws["F40"] = q_of("guardium").text + "  (extra instruction text)"     # longer text, different column
        ws["G40"] = "No"
    answers, report = T.read_technical_workbook(workbook(build), SPEC)
    assert answers.controls[q_of("bsf user id").id] == "Yes"
    assert answers.controls[q_of("guardium").id] == "No"
    assert report.matched[q_of("bsf user id").id] == "Technical!C10"      # remembers where it came from
    assert q_of("maker/checker").id in report.unmatched                   # not in the file: reported, not guessed


def test_placeholders_next_to_a_question_are_not_answers():
    def build(ws):
        ws["A1"] = q_of("role-based access").text
        ws["B1"] = "Select"
    answers, report = T.read_technical_workbook(workbook(build), SPEC)
    assert q_of("role-based access").id not in answers.controls
    assert any("no answer next to it" in u for u in report.uncertain)


def test_application_questions_direct_answers():
    def build(ws):
        ws["A3"] = "Application Name"
        ws["B3"] = "Demo App"
        ws["A4"] = "App question 4 (Refer to the definitions)"          # parentheses ignored when matching
        ws["C4"] = "https://demo.example.test"
    spec = T.TechnicalSpec(tuple(T.AppInfoQuestion(n, "Application Name" if n == 1 else "App question %d" % n, ()) for n in range(1, 24)),
                           SPEC.controls)
    answers, report = T.read_technical_workbook(workbook(build), spec)
    assert answers.app_info[1] == "Demo App" and answers.app_info[4] == "https://demo.example.test"
    assert "app_info.2" in report.unmatched


def test_select_all_options_are_read_from_tick_boxes():
    options = ("Public/ Customer", "Employee (Internal)", "Employee (External)")
    spec = T.TechnicalSpec(tuple([T.AppInfoQuestion(11, "Who are the intended users", options)] +
                                 [T.AppInfoQuestion(n, "App question %d" % n, ()) for n in range(1, 24) if n != 11]), SPEC.controls)

    def build(ws):
        ws["A5"] = "Who are the intended users (Select all that apply)"
        ws["B5"] = "Public/ Customer"
        ws["C5"] = "☐"
        ws["B6"] = "Employee (Internal)"
        ws["C6"] = "☑"
        ws["B7"] = "Employee (External)"          # no tick-box value at all
    answers, report = T.read_technical_workbook(workbook(build), spec)
    assert answers.app_info[11] == ["Employee (Internal)"]
    assert any("Employee (External)" in u and "no tick-box value" in u for u in report.uncertain)


def test_answers_merge_with_analyst_edits_and_keep_provenance():
    base = T.TechnicalAnswers()
    base.set("access_control.1", "No", "Technical!C10")
    base.set("app_info.4", "old", "Technical!C4")
    edits = T.TechnicalAnswers()
    edits.set("access_control.1", "Yes", "analyst")
    merged = base.merge(edits)
    assert merged.controls["access_control.1"] == "Yes" and merged.source["access_control.1"] == "analyst"
    assert merged.app_info[4] == "old" and merged.source["app_info.4"] == "Technical!C4"
    assert base.controls["access_control.1"] == "No"            # originals untouched


def test_garbage_input_is_an_error_not_silence():
    with pytest.raises(Exception):
        T.read_technical_workbook(b"not a workbook", SPEC)
