"""General extraction: faithful Excel / Word reading, splitting large evidence,
merging the parts. Synthetic files only (no questionnaire-specific layout)."""

import io
import json
import sys
import warnings
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.datavalidation import DataValidation

from cisd_report import config
from cisd_report.evidence import Evidence, EvidenceStore
from cisd_report.isra import extraction, prompts, verify
from cisd_report.isra.fields import ALL_FIELDS
from cisd_report.parsers import parse_file
from cisd_report.validation import check_answers


def _bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _form() -> bytes:
    """A form laid out unlike the BSF questionnaire: no "#" column, header row in
    another language, options on a hidden sheet, placeholder text not in any list."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Formulaire"
    lists = wb.create_sheet("Listes")
    for i, v in enumerate(["-- choisir --", "Internet", "Interne"], start=1):
        lists.cell(i, 1, v)
    lists.sheet_state = "hidden"
    ws["A1"], ws["B1"] = "Question", "Réponse"
    ws["A2"], ws["B2"] = "Nom de l'application", "Portail Client"
    ws["A3"], ws["B3"] = "Accès", "Interne"
    ws["A4"], ws["B4"] = "Propriétaire", '=IF(Listes!$A$9="",Listes!$A$8)'
    lists["A8"] = "À compléter"
    ws["A5"], ws["B5"] = "Accès (copie)", "-- choisir --"
    dv = DataValidation(type="list", formula1="Listes!$A$1:$A$3")
    ws.add_data_validation(dv)
    dv.add("B3")
    dv.add("B5")
    ws["A6"], ws["B6"] = "Nature", "Financière"
    ws.merge_cells("A6:A7")
    ws["B7"] = "Transactionnelle"
    ws["A8"] = "Titre fusionné"
    ws.merge_cells("A8:C8")
    ws["A9"], ws["B9"] = "Chiffrement", "Oui"
    ws["B9"].comment = Comment("AES-256 au repos", "BO")
    ws["A10"], ws["B10"] = "Ligne cachée", "secret"
    ws.row_dimensions[10].hidden = True
    ws["D2"] = "aide cachée"
    ws.column_dimensions["D"].hidden = True
    data = _bytes(wb)
    # the cached result Excel would have saved for the formula in B4
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    sheet = files["xl/worksheets/sheet1.xml"].decode()
    old = '<c r="B4"><f>IF(Listes!$A$9="",Listes!$A$8)</f><v /></c>'
    assert old in sheet
    sheet = sheet.replace(old, '<c r="B4" t="str"><f>IF(Listes!$A$9="",Listes!$A$8)</f><v>À compléter</v></c>')
    files["xl/worksheets/sheet1.xml"] = sheet.encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)
    return out.getvalue()


def _rows():
    return {e.location: e for e in parse_file(_form(), "form.xlsx")}


def test_cells_keep_their_addresses_and_hidden_parts_are_not_shown():
    rows = _rows()
    assert rows["Formulaire!A2:B2"].text == "A2: Nom de l'application | B2: Portail Client"
    text = "\n".join(e.text for e in rows.values())
    assert "secret" not in text and "aide cachée" not in text          # hidden row / column
    assert not any(loc.startswith("Listes!") for loc in rows)          # hidden sheet


def test_dropdown_options_are_a_fact_beside_the_row_not_quotable_text():
    e = _rows()["Formulaire!A3:B3"]
    assert e.text == "A3: Accès | B3: Interne"
    assert any('"Internet"' in n and '"-- choisir --"' in n for n in e.meta["notes"])
    assert "{{" in e.as_prompt_line() and "Internet" in e.as_prompt_line()
    s = EvidenceStore()
    s.add(e)
    out = check_answers({"fields": [{"id": "app_access", "status": "found", "candidates": [
        {"value": "Internet Facing", "evidence_id": "E1", "quote": "B3: Internet"}]}]}, s, ALL_FIELDS)
    assert out["app_access"]["status"] == "missing"                    # an option is not the cell's value


def test_preset_text_copied_from_hidden_cells_is_never_an_answer():
    e = _rows()["Formulaire!A4:B4"]
    assert e.meta.get("preset_values") == ["À compléter"]
    assert any("pre-set text" in n for n in e.meta["notes"])
    s = EvidenceStore()
    s.add(e)
    out = check_answers({"fields": [{"id": "business_owner", "status": "found", "candidates": [
        {"value": "À compléter", "evidence_id": "E1", "quote": "A4: Propriétaire | B4: À compléter"}]}]}, s, ALL_FIELDS)
    assert out["business_owner"]["status"] == "missing"
    assert "pre-set text" in out["business_owner"]["note"]


def test_merged_cells_label_down_repeats_and_across_shows_once():
    rows = _rows()
    assert rows["Formulaire!A7:B7"].text == "A6: Nature | B7: Transactionnelle"
    assert rows["Formulaire!A8"].text == "A8: Titre fusionné"


def test_comments_are_content():
    assert _rows()["Formulaire!A9:B9"].text == "A9: Chiffrement | B9: Oui (comment: AES-256 au repos)"


def _with_checkboxes(data: bytes) -> bytes:
    vml = ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">'
           '<v:shape id="cb1" type="#_x0000_t201"><v:textbox><div>MFA enforced<br></div></v:textbox>'
           '<x:ClientData ObjectType="Checkbox"><x:Anchor>1, 2, 11, 3, 2, 50, 11, 18</x:Anchor>'
           '<x:Checked>1</x:Checked></x:ClientData></v:shape>'
           '<v:shape id="cb2" type="#_x0000_t201"><v:textbox><div>SSO</div></v:textbox>'
           '<x:ClientData ObjectType="Checkbox"><x:Anchor>2, 2, 11, 3, 3, 50, 11, 18</x:Anchor>'
           '</x:ClientData></v:shape></xml>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdV1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/vmlDrawing" '
            'Target="../drawings/vmlDrawing1.vml"/></Relationships>')
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, src.read(n))
        z.writestr("xl/drawings/vmlDrawing1.vml", vml)
        if "xl/worksheets/_rels/sheet1.xml.rels" not in src.namelist():
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels)
    return out.getvalue()


def test_legacy_checkboxes_are_read_at_their_cell():
    wb = Workbook()
    ws = wb.active
    ws["A12"] = "Authentication"
    items = parse_file(_with_checkboxes(_bytes(wb)), "boxes.xlsx")
    row = next(e for e in items if e.meta.get("row") == 12)
    assert row.text == "A12: Authentication | B12: [x] MFA enforced | C12: [ ] SSO"


def test_word_form_fields_checkboxes_and_empty_controls():
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    w14 = "http://schemas.microsoft.com/office/word/2010/wordml"
    body = (
        '<w:p><w:r><w:t>MFA enforced </w:t></w:r><w:sdt><w:sdtPr><w14:checkbox><w14:checked w14:val="1"/>'
        '</w14:checkbox></w:sdtPr><w:sdtContent><w:r><w:t>☒</w:t></w:r></w:sdtContent></w:sdt></w:p>'
        '<w:p><w:r><w:t>Hosting: </w:t></w:r><w:sdt><w:sdtPr><w:showingPlcHdr/></w:sdtPr><w:sdtContent>'
        '<w:r><w:t>Click or tap here to enter text.</w:t></w:r></w:sdtContent></w:sdt></w:p>'
        '<w:p><w:r><w:t>WAF </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox>'
        '<w:default w:val="0"/></w:checkBox></w:ffData></w:fldChar></w:r></w:p>')
    doc = f'<w:document xmlns:w="{w}" xmlns:w14="{w14}"><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", doc)
    texts = [e.text for e in parse_file(buf.getvalue(), "form.docx")]
    assert texts == ["MFA enforced [x]", "Hosting: (empty form field)", "WAF [ ]"]


# --- splitting and merging -----------------------------------------------------------
def _big_store(rows_per_sheet=400):
    s = EvidenceStore()
    for sheet in ("Business", "Technical"):
        s.add(Evidence(f"A1: Question | B1: Answer", "q.xlsx", f"{sheet}!A1:B1", meta={"sheet": sheet, "row": 1}))
        for r in range(2, rows_per_sheet):
            s.add(Evidence(f"A{r}: Control number {r} of the {sheet.lower()} questionnaire | B{r}: Yes",
                           "q.xlsx", f"{sheet}!A{r}:B{r}", meta={"sheet": sheet, "row": r}))
    return s


def test_large_evidence_is_split_and_every_part_keeps_the_column_headers():
    s = _big_store()
    parts = prompts.split_evidence(s, budget=2000)
    assert len(parts) > 2
    seen = [e.id for part in parts for e in part]
    assert set(seen) == {e.id for e in s}                               # nothing lost
    for part in parts:
        assert prompts.approx_tokens(s.as_prompt_block(part)) <= 2000 + 100
        for sheet in {e.meta["sheet"] for e in part}:
            first = next(e for e in part if e.meta["sheet"] == sheet)
            assert first.meta["row"] == 1                               # the header row leads every piece


def test_small_evidence_is_one_request():
    s = EvidenceStore()
    s.add(Evidence("A1: MFA | B1: Yes", "q.xlsx", "S!A1:B1", meta={"sheet": "S"}))
    assert len(prompts.split_evidence(s)) == 1


def test_parts_that_disagree_become_conflicting_and_agreeing_parts_confirm():
    s = EvidenceStore()
    s.add(Evidence("A1: Number of users | B1: 1500", "business.xlsx", "S!A1:B1", meta={"sheet": "S"}))
    s.add(Evidence("Registered users: 1800", "brd.docx", "paragraph 4"))
    s.add(Evidence("A2: MFA enforced | B2: Yes", "technical.xlsx", "T!A2:B2", meta={"sheet": "T"}))
    s.add(Evidence("All users sign in with MFA: Yes", "brd.docx", "paragraph 9"))
    part1 = {"fields": [
        {"id": "users_count", "status": "found", "candidates": [{"value": "1500", "evidence_id": "E1", "quote": "A1: Number of users | B1: 1500"}]},
        {"id": "ac_mfa", "status": "found", "candidates": [{"value": "Yes", "evidence_id": "E3", "quote": "A2: MFA enforced | B2: Yes"}]},
        {"id": "inf_waf", "status": "missing", "candidates": []}]}
    part2 = {"fields": [
        {"id": "users_count", "status": "found", "candidates": [{"value": "1800", "evidence_id": "E2", "quote": "Registered users: 1800"}]},
        {"id": "ac_mfa", "status": "found", "candidates": [{"value": "Yes", "evidence_id": "E4", "quote": "All users sign in with MFA: Yes"}]},
        {"id": "inf_waf", "status": "missing", "candidates": []}]}
    merged = extraction.merge_call1([part1, part2])
    out = check_answers(merged, s, ALL_FIELDS)
    assert out["users_count"]["status"] == "conflicting"
    assert out["ac_mfa"]["status"] == "available" and len(out["ac_mfa"]["candidates"]) == 2
    assert out["inf_waf"]["status"] == "missing"


def test_run_sends_one_request_per_part_and_merges(monkeypatch):
    s = _big_store(300)
    monkeypatch.setattr(config, "EVIDENCE_TOKEN_BUDGET", 2500)
    calls = {"call1": 0, "verify": 0}

    def model(system, user):
        if "You check answers" in system:
            calls["verify"] += 1
            ids = [i["id"] for i in json.loads(user.split("ITEMS:\n", 1)[1])]
            return json.dumps({"results": [{"id": i, "verdict": "yes"} for i in ids]})
        calls["call1"] += 1
        hit = next((line for line in user.splitlines() if "Control number 7 of the technical" in line), None)
        if not hit:
            return json.dumps({"fields": []})
        eid = hit[1:].split(" |")[0]
        return json.dumps({"fields": [{"id": "ac_mfa", "status": "found", "candidates": [
            {"value": "Yes", "evidence_id": eid, "quote": "A7: Control number 7 of the technical questionnaire | B7: Yes"}]}]})

    outputs = extraction.run(s, model)
    assert outputs["parts"] == calls["call1"] > 1
    checked = extraction.assemble(s, outputs)
    assert checked["ac_mfa"]["status"] == "available"


def test_verification_is_sent_in_batches_and_keeps_every_answer():
    s = EvidenceStore()
    raw = {"fields": []}
    for n, fid in enumerate(["ac_mfa", "ac_rbac", "inf_waf", "log_siem", "cr_transit"], start=1):
        s.add(Evidence(f"A{n}: question {fid} " + "x" * 400 + f" | B{n}: Yes", "q.xlsx", f"S!A{n}:B{n}"))
        raw["fields"].append({"id": fid, "status": "found", "candidates": [
            {"value": "Yes", "evidence_id": f"E{n}", "quote": f"A{n}: question {fid}"}]})
    checked = check_answers(raw, s, ALL_FIELDS)
    batches = []

    def model(system, user):
        ids = [i["id"] for i in json.loads(user.split("ITEMS:\n", 1)[1])]
        batches.append(ids)
        return json.dumps({"results": [{"id": i, "verdict": "yes"} for i in ids]})

    result = verify.run(checked, s, model, budget=250)
    assert len(batches) > 1 and sorted(sum(batches, [])) == sorted(result["ids"])
    assert len(result["results"]) == 5


def test_header_row_named_by_the_model_reaches_the_verifier():
    s = EvidenceStore()
    s.add(Evidence("A2: Integration | B2: Present?", "q.xlsx", "S!A2:B2"))
    s.add(Evidence("A5: ArcSight | B5: Yes", "q.xlsx", "S!A5:B5"))
    checked = check_answers({"fields": [{"id": "log_siem", "status": "found", "candidates": [
        {"value": "Yes", "evidence_id": "E2", "quote": "A5: ArcSight | B5: Yes", "context_id": "E1"}]}]}, s, ALL_FIELDS)
    item = next(i for i in verify.items_to_verify(checked, s) if i["id"] == "log_siem")
    assert item["column_headers"] == ["E1: A2: Integration | B2: Present?"]
