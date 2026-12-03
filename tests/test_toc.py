"""Tests for numbering evaluation and TOC regeneration on synthetic documents."""
import docx
from lxml import etree

from bsf_portal import toc
from bsf_portal import docx_ops as ops
from bsf_portal.docx_ops import q

W = ops.NS["w"]


def _add_multilevel_numbering(doc):
    numbering = doc.part.numbering_part.element
    abstract = etree.fromstring(
        '<w:abstractNum xmlns:w="%s" w:abstractNumId="90"><w:multiLevelType w:val="multilevel"/>'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%%1"/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%%1.%%2"/></w:lvl>'
        '<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="lowerRoman"/><w:lvlText w:val="%%3."/></w:lvl>'
        "</w:abstractNum>" % W)
    num = etree.fromstring('<w:num xmlns:w="%s" w:numId="90"><w:abstractNumId w:val="90"/></w:num>' % W)
    # abstractNum elements must precede num elements
    first_num = numbering.find(q("w:num"))
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    numbering.append(num)


def _numbered_heading(doc, text, level):
    p = doc.add_heading(text, level)
    ppr = p._p.get_or_add_pPr()
    npr = etree.SubElement(ppr, q("w:numPr"))
    il = etree.SubElement(npr, q("w:ilvl"))
    il.set(q("w:val"), str(level - 1))
    ni = etree.SubElement(npr, q("w:numId"))
    ni.set(q("w:val"), "90")
    return p


def test_labels_follow_word_multilevel_rules():
    d = docx.Document()
    _add_multilevel_numbering(d)
    _numbered_heading(d, "One", 1)
    _numbered_heading(d, "One A", 2)
    _numbered_heading(d, "One A i", 3)
    _numbered_heading(d, "One A ii", 3)
    _numbered_heading(d, "One B", 2)
    _numbered_heading(d, "Two", 1)
    _numbered_heading(d, "Two A", 2)
    got = [(h.label, h.text) for h in toc.numbered_headings(d)]
    assert got == [("1", "One"), ("1.1", "One A"), ("i.", "One A i"), ("ii.", "One A ii"),
                   ("1.2", "One B"), ("2", "Two"), ("2.1", "Two A")]


def test_roman_and_alpha_formats():
    assert toc.format_number(4, "lowerRoman") == "iv"
    assert toc.format_number(9, "upperRoman") == "IX"
    assert toc.format_number(27, "lowerLetter") == "aa"


def _toc_paragraph(style, label, title, anchor, *, first=False):
    begin = (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' if first else "")
    return (
        '<w:p xmlns:w="%s"><w:pPr><w:pStyle w:val="%s"/></w:pPr>%s<w:hyperlink w:anchor="%s">'
        '<w:r><w:t>%s</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>%s</w:t></w:r><w:r><w:tab/></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGEREF %s \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>9</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:hyperlink></w:p>" % (W, style, begin, anchor, label, title, anchor))


def test_rebuild_toc_replaces_stale_entries_and_adds_bookmarks():
    d = docx.Document()
    _add_multilevel_numbering(d)
    body = d.element.body
    sect = body.find(q("w:sectPr"))
    for xml in (_toc_paragraph("TOC1", "1", "Stale one", "_Toc1", first=True),
                _toc_paragraph("TOC2", "1.1", "Stale two", "_Toc2"),
                '<w:p xmlns:w="%s"><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>' % W):
        sect.addprevious(etree.fromstring(xml))
    _numbered_heading(d, "Real One", 1)
    _numbered_heading(d, "Real Two", 2)
    _numbered_heading(d, "Real Three", 1)

    assert toc.rebuild_toc(d) is True
    entries = [el for el in ops.body_children(d) if el.tag == ops.W_P and (ops.style_id(el) or "").startswith("TOC")]
    texts = [[t.text or "" for t in e.iter(ops.W_T)] for e in entries]
    assert [(t[0], t[1]) for t in texts] == [("1", "Real One"), ("1.1", "Real Two"), ("2", "Real Three")]
    assert all("Stale" not in "".join(t) for t in texts)
    # field structure intact: begin/separate in first entry, end paragraph still there
    assert any(f.get(q("w:fldCharType")) == "begin" for f in entries[0].iter(q("w:fldChar")))
    # each entry links to a bookmark that now exists on its heading
    anchors = [e.find(q("w:hyperlink")).get(q("w:anchor")) for e in entries]
    names = {b.get(q("w:name")) for b in d.element.body.iter(q("w:bookmarkStart"))}
    assert set(anchors) <= names and len(set(anchors)) == 3


def test_rebuild_toc_without_field_is_a_noop():
    d = docx.Document()
    d.add_heading("Only", 1)
    assert toc.rebuild_toc(d) is False
