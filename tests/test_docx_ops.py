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


def test_word_date_format_conversion():
    import datetime
    d = datetime.date(2026, 3, 7)
    assert ops.format_date_like_word(d, "d MMMM yyyy") == "7 March 2026"
    assert ops.format_date_like_word(d, "dd-MMM-yyyy") == "07-Mar-2026"
    assert ops.format_date_like_word(d, "M/d/yy") == "3/7/26"


def test_set_cell_value_dispatches_on_control_type():
    row = etree.fromstring(DROPDOWN_ROW)
    tc = ops.tr_cells(row)[1]
    ops.set_cell_value(tc, "High")
    assert ops.cell_text(tc) == "High"
    with pytest.raises(ValueError):
        ops.set_cell_value(tc, "Nonsense")
    ops.set_cell_value(tc, "Anything", strict=False)
    assert ops.cell_text(tc) == "Anything"

    plain = etree.fromstring('<w:tc xmlns:w="%s"><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc>' % W_NS)
    ops.set_cell_value(plain, "plain text")
    assert ops.cell_text(plain) == "plain text"

    date_cell = etree.fromstring(
        '<w:tc xmlns:w="{w}"><w:p><w:sdt><w:sdtPr><w:date w:fullDate="2020-01-01T00:00:00Z"><w:dateFormat w:val="d MMMM yyyy"/>'
        '</w:date></w:sdtPr><w:sdtContent><w:r><w:t>old</w:t></w:r></w:sdtContent></w:sdt></w:p></w:tc>'.format(w=W_NS))
    import datetime
    ops.set_cell_value(date_cell, datetime.date(2026, 12, 3))
    assert ops.cell_text(date_cell) == "3 December 2026"
    assert date_cell.find(".//" + q("w:date")).get(q("w:fullDate")).startswith("2026-12-03")


def test_refresh_sdt_ids_makes_clones_unique():
    row = etree.fromstring(DROPDOWN_ROW)
    pr = row.find(".//" + q("w:sdtPr"))
    etree.SubElement(pr, q("w:id")).set(q("w:val"), "5")
    clone_row = ops.clone(row)
    ops.refresh_sdt_ids(clone_row)
    ops.refresh_sdt_ids(row)
    ids = {r.find(".//" + q("w:sdtPr") + "/" + q("w:id")).get(q("w:val")) for r in (row, clone_row)}
    assert len(ids) == 2 and "5" not in ids


def test_prune_unreferenced_relationships_removes_orphaned_media():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), "red").save(buf, "PNG")
    d = _doc()
    d.add_paragraph().add_run().add_picture(io.BytesIO(buf.getvalue()))
    keep = d.add_paragraph().add_run().add_picture(io.BytesIO(buf.getvalue()))
    assert len([r for r in d.part.rels.values() if r.reltype.endswith("/image")]) >= 1
    # remove the first drawing's paragraph so its relationship becomes an orphan
    first = d.paragraphs[0]._p
    # make the pictures distinct parts by loading a second, different image
    buf2 = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buf2, "PNG")
    d.add_paragraph().add_run().add_picture(io.BytesIO(buf2.getvalue()))
    first_blue = d.paragraphs[-1]._p
    first_blue.getparent().remove(first_blue)
    before = len([r for r in d.part.rels.values() if r.reltype.endswith("/image")])
    removed = ops.prune_unreferenced_relationships(d)
    after = len([r for r in d.part.rels.values() if r.reltype.endswith("/image")])
    assert removed and after < before
    out = io.BytesIO()
    d.save(out)  # still a valid package
    assert docx.Document(io.BytesIO(out.getvalue()))


def test_leak_check_finds_template_leftovers_in_body_and_metadata():
    d = _doc()
    d.add_paragraph("Report for ExampleCorp internal host.example.test")
    d.core_properties.last_modified_by = "Jane Template"
    found = ops.leak_check(d, ["examplecorp", "host.example.test", "jane template", "absent"])
    assert found == ["examplecorp", "host.example.test", "jane template"]
    ops.scrub_metadata(d, author="CISD", last_modified_by="Portal")
    assert "jane template" not in ops.leak_check(d, ["jane template"])
