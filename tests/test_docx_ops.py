"""Tests for bsf_portal.docx_ops on synthetic documents (no BSF content)."""
import io

import docx
import pytest
from lxml import etree

from bsf_portal import docx_ops as ops
from bsf_portal.docx_ops import q

W_NS = ops.NS["w"]


def _doc():
    return docx.Document()


def test_replace_across_split_runs_keeps_first_run_format():
    d = _doc()
    p = d.add_paragraph()
    r1 = p.add_run("Report of <Appli")
    r1.bold = True
    p.add_run("cation Name> ready")
    n = ops.replace_in_paragraph(p._p, "<Application Name>", "Demo App")
    assert n == 1
    assert p.text == "Report of Demo App ready"
    assert p.runs[0].bold is True


def test_replace_everywhere_reaches_tables_and_counts():
    d = _doc()
    d.add_paragraph("Hello <X>")
    t = d.add_table(rows=1, cols=1)
    t.cell(0, 0).text = "cell <X> and <X>"
    counts = ops.replace_everywhere(d.element.body, {"<X>": "Y"})
    assert counts["<X>"] == 3
    assert d.paragraphs[0].text == "Hello Y"
    assert t.cell(0, 0).text == "cell Y and Y"


def test_replace_strips_highlight():
    d = _doc()
    p = d.add_paragraph()
    r = p.add_run("Date: 01-Jan")
    r.font.highlight_color = 7  # yellow
    ops.replace_in_paragraph(p._p, "01-Jan", "02-Feb")
    assert p.runs[0]._r.rPr is None or p.runs[0]._r.rPr.find(q("w:highlight")) is None


def test_own_ts_ignores_nested_textbox_paragraphs():
    xml = (
        '<w:p xmlns:w="%s"><w:r><w:t>outer</w:t></w:r>'
        '<w:r><w:txbxContent><w:p><w:r><w:t>inner</w:t></w:r></w:p></w:txbxContent></w:r></w:p>' % W_NS
    )
    p = etree.fromstring(xml)
    assert ops.para_text(p) == "outer"
    inner = p.find(".//" + ops.W_P)
    assert ops.para_text(inner) == "inner"


DROPDOWN_ROW = (
    '<w:tr xmlns:w="{w}"><w:tc><w:p><w:r><w:t>Severity</w:t></w:r></w:p></w:tc>'
    '<w:sdt><w:sdtPr><w:showingPlcHdr/><w:dropDownList>'
    '<w:listItem w:displayText="High" w:value="High"/><w:listItem w:displayText="Low" w:value="Low"/>'
    '</w:dropDownList></w:sdtPr><w:sdtContent><w:tc><w:p><w:r><w:rPr><w:rStyle w:val="PlaceholderText"/>'
    '<w:b/></w:rPr><w:t>Choose One</w:t></w:r></w:p></w:tc></w:sdtContent></w:sdt></w:tr>'
).format(w=W_NS)


def test_row_level_content_control_is_reachable_and_settable():
    tr = etree.fromstring(DROPDOWN_ROW)
    cells = ops.tr_cells(tr)
    assert len(cells) == 2  # label cell + the cell wrapped by the control
    sdt = ops.cell_sdts(cells[1])[0]
    assert ops.sdt_kind(sdt) == "dropdown"
    assert ops.dropdown_items(sdt) == ["High", "Low"]
    ops.set_dropdown(sdt, "Low")
    assert ops.cell_text(cells[1]) == "Low"
    assert sdt.find(q("w:sdtPr")).find(q("w:showingPlcHdr")) is None
    rpr = sdt.find(".//" + q("w:rPr"))
    assert rpr.find(q("w:rStyle")) is None  # placeholder style removed
    assert rpr.find(q("w:b")) is not None   # other formatting kept


def test_dropdown_rejects_values_the_template_does_not_offer():
    tr = etree.fromstring(DROPDOWN_ROW)
    sdt = ops.cell_sdts(ops.tr_cells(tr)[1])[0]
    with pytest.raises(ValueError):
        ops.set_dropdown(sdt, "Critical")


def test_checkbox_toggle():
    xml = (
        '<w:sdt xmlns:w="{w}" xmlns:w14="{w14}"><w:sdtPr><w14:checkbox><w14:checked w14:val="0"/>'
        '<w14:checkedState w14:val="2612" w14:font="MS Gothic"/><w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/>'
        '</w14:checkbox></w:sdtPr><w:sdtContent><w:r><w:t>☐</w:t></w:r></w:sdtContent></w:sdt>'
    ).format(w=W_NS, w14=ops.NS["w14"])
    sdt = etree.fromstring(xml)
    ops.set_checkbox(sdt, True)
    assert "".join(t.text for t in sdt.iter(ops.W_T)) == "☒"
    ops.set_checkbox(sdt, False)
    assert "".join(t.text for t in sdt.iter(ops.W_T)) == "☐"


def test_fill_rows_clones_prototype_and_trims():
    d = _doc()
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "#", "Name"
    t.cell(1, 0).text = "x"
    ops.fill_rows(t._tbl, [["1", "a"], ["2", "b"], ["3", "c"], ["4", "d"]])
    assert [[c.text for c in r.cells] for r in t.rows] == [["#", "Name"], ["1", "a"], ["2", "b"], ["3", "c"], ["4", "d"]]
    ops.fill_rows(t._tbl, [["9", "z"]])
    assert len(t.rows) == 2 and t.cell(1, 1).text == "z"


def test_set_tc_lines_keeps_paragraph_formatting_and_bullets():
    d = _doc()
    t = d.add_table(rows=1, cols=1)
    cell = t.cell(0, 0)
    cell.paragraphs[0].text = "old"
    cell.paragraphs[0].style = d.styles["List Bullet"]
    ops.set_tc_lines(cell._tc, ["one", "two", "three"])
    assert [p.text for p in cell.paragraphs] == ["one", "two", "three"]
    assert all(p.style.name == "List Bullet" for p in cell.paragraphs)


def test_find_row_and_heading_navigation():
    d = _doc()
    d.add_heading("Alpha", 1)
    d.add_paragraph("a")
    d.add_heading("Beta", 2)
    d.add_paragraph("b")
    d.add_heading("Gamma", 1)
    i = ops.find_heading(d, "alpha", level=1)
    assert i == 0
    assert ops.find_heading(d, "Beta") == 2
    assert ops.next_heading(d, 0, max_level=1) == 4
    removed = ops.remove_range(d, 1, 4)
    assert len(removed) == 3
    assert [p.text for p in d.paragraphs] == ["Alpha", "Gamma"]


def test_picture_paragraph_scales_to_width():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4000, 1000), "white").save(buf, "PNG")
    d = _doc()
    out = ops.picture_paragraph(d, buf.getvalue(), max_width_emu=3_000_000, caption="Figure")
    assert len(out) == 2
    for el in out:
        d.element.body.insert(0, el)
    shape = d.inline_shapes[0]
    assert shape.width <= 3_000_000


def test_picture_paragraph_rejects_non_images():
    d = _doc()
    with pytest.raises(ValueError):
        ops.picture_paragraph(d, b"not an image", max_width_emu=1_000_000)


def test_mark_fields_for_update_is_idempotent():
    d = _doc()
    ops.mark_fields_for_update(d)
    ops.mark_fields_for_update(d)
    assert len(d.settings.element.findall(q("w:updateFields"))) == 1
