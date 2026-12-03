"""Low-level helpers for filling an existing Word template *in place*.

The official BSF templates carry a cover page, a table of contents, native charts,
content-control dropdowns and approved wording. Rather than clearing the document
and redrawing it, the report builders keep the template and change only the parts
that vary. Everything here works on the raw WordprocessingML (lxml) so it can reach
elements python-docx does not expose (content controls wrapped around table cells,
text boxes on the cover page, charts).

Nothing in this module knows about BSF; it is generic and unit-tested on synthetic
documents.
"""
from __future__ import annotations

import copy
import io
import re
from typing import Iterable, Iterator, Optional, Sequence

from lxml import etree

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "xml": "http://www.w3.org/XML/1998/namespace",
}


def q(tag: str) -> str:
    """'w:p' -> '{ns}p' (Clark notation)."""
    prefix, local = tag.split(":")
    return "{%s}%s" % (NS[prefix], local)


W_P, W_T, W_R, W_TC, W_TR, W_TBL, W_SDT = (q(t) for t in ("w:p", "w:t", "w:r", "w:tc", "w:tr", "w:tbl", "w:sdt"))


# ----------------------------------------------------------------------------
# Paragraph text
# ----------------------------------------------------------------------------
def _nearest_p(el: etree._Element) -> Optional[etree._Element]:
    parent = el.getparent()
    while parent is not None and parent.tag != W_P:
        parent = parent.getparent()
    return parent


def own_ts(p: etree._Element) -> list:
    """The <w:t> elements that belong to paragraph *p* itself.

    Paragraphs can contain text boxes (the cover page does) whose paragraphs are
    nested inside; those are separate paragraphs and are excluded here.
    """
    return [t for t in p.iter(W_T) if _nearest_p(t) is p]


def para_text(p: etree._Element) -> str:
    """Visible text of *p* (not of nested text boxes). Line breaks become newlines
    and tabs become tab characters, like python-docx's ``Paragraph.text``."""
    out = []
    br, tab = q("w:br"), q("w:tab")
    for el in p.iter(W_T, br, tab):
        if _nearest_p(el) is not p:
            continue
        if el.tag == W_T:
            out.append(el.text or "")
        elif el.tag == br and el.get(q("w:type")) in (None, "textWrapping"):
            out.append("\n")
        elif el.tag == tab and el.getparent() is not None and el.getparent().tag == W_R:
            out.append("\t")
    return "".join(out)


def _set_t(t: etree._Element, text: str) -> None:
    t.text = text
    t.set(q("xml:space"), "preserve")


def _strip_highlight(run_parent_of_t: etree._Element) -> None:
    run = run_parent_of_t.getparent()
    if run is not None and run.tag == W_R:
        rpr = run.find(q("w:rPr"))
        if rpr is not None:
            for h in rpr.findall(q("w:highlight")):
                rpr.remove(h)


def replace_in_paragraph(p: etree._Element, old: str, new: str, *, strip_highlight: bool = True) -> int:
    """Replace every occurrence of *old* in paragraph *p*, even when Word has split
    the text over several runs. The replacement takes the formatting of the run
    where the match starts. Returns the number of replacements."""
    if not old:
        return 0
    count = 0
    while True:
        ts = own_ts(p)
        texts = [t.text or "" for t in ts]
        joined = "".join(texts)
        start = joined.find(old)
        if start < 0:
            return count
        end = start + len(old)
        pos = 0
        first_done = False
        for t, txt in zip(ts, texts):
            t_start, t_end = pos, pos + len(txt)
            pos = t_end
            if t_end <= start or t_start >= end:
                continue
            lo, hi = max(start, t_start) - t_start, min(end, t_end) - t_start
            if not first_done:
                _set_t(t, txt[:lo] + new + txt[hi:])
                if strip_highlight:
                    _strip_highlight(t)
                first_done = True
            else:
                _set_t(t, txt[:lo] + txt[hi:])
        count += 1


def replace_everywhere(root: etree._Element, mapping: dict[str, str], *, strip_highlight: bool = True) -> dict[str, int]:
    """Apply *mapping* to every paragraph under *root* (body, text boxes, tables)."""
    counts = {k: 0 for k in mapping}
    for p in list(root.iter(W_P)):
        text = para_text(p)
        if not text:
            continue
        for old, new in mapping.items():
            if old in text:
                counts[old] += replace_in_paragraph(p, old, new, strip_highlight=strip_highlight)
                text = para_text(p)
    return counts


def replace_regex_everywhere(root: etree._Element, pattern: str, repl, *, strip_highlight: bool = True) -> int:
    """Replace regex matches (found on each paragraph's joined text) with ``repl(match)``."""
    rx = re.compile(pattern)
    n = 0
    for p in list(root.iter(W_P)):
        text = para_text(p)
        for m in list(rx.finditer(text)):
            n += replace_in_paragraph(p, m.group(0), repl(m), strip_highlight=strip_highlight)
            text = para_text(p)
    return n


def set_paragraph_text(p: etree._Element, text: str, *, strip_highlight: bool = True) -> None:
    """Replace the visible text of *p*, keeping the formatting of its first run."""
    ts = own_ts(p)
    if not ts:
        r = etree.SubElement(p, W_R)
        t = etree.SubElement(r, W_T)
        _set_t(t, text)
        return
    _set_t(ts[0], text)
    if strip_highlight:
        _strip_highlight(ts[0])
    for t in ts[1:]:
        _set_t(t, "")


# ----------------------------------------------------------------------------
# Content controls (w:sdt)
# ----------------------------------------------------------------------------
def sdt_kind(sdt: etree._Element) -> str:
    pr = sdt.find(q("w:sdtPr"))
    if pr is None:
        return "plain"
    if pr.find(q("w:dropDownList")) is not None:
        return "dropdown"
    if pr.find(q("w:comboBox")) is not None:
        return "combo"
    if pr.find(q("w:date")) is not None:
        return "date"
    if pr.find(q("w14:checkbox")) is not None:
        return "checkbox"
    if pr.find(q("w:docPartObj")) is not None:
        return "docpart"
    if pr.find(q("w:text")) is not None:
        return "text"
    return "plain"


def dropdown_items(sdt: etree._Element) -> list[str]:
    dd = sdt.find(q("w:sdtPr") + "/" + q("w:dropDownList"))
    if dd is None:
        return []
    return [li.get(q("w:displayText")) or li.get(q("w:value")) or "" for li in dd.findall(q("w:listItem"))]


def _clear_placeholder_state(sdt: etree._Element) -> None:
    pr = sdt.find(q("w:sdtPr"))
    if pr is not None:
        for el in pr.findall(q("w:showingPlcHdr")):
            pr.remove(el)
    for rpr in sdt.iter(q("w:rPr")):
        for rs in rpr.findall(q("w:rStyle")):
            if (rs.get(q("w:val")) or "").lower().startswith("placeholdertext"):
                rpr.remove(rs)


def set_sdt_text(sdt: etree._Element, text: str) -> None:
    """Write *text* into the content of a content control, keeping run formatting."""
    content = sdt.find(q("w:sdtContent"))
    if content is None:
        raise ValueError("content control has no content")
    _clear_placeholder_state(sdt)
    ts = list(content.iter(W_T))
    if ts:
        _set_t(ts[0], text)
        for t in ts[1:]:
            _set_t(t, "")
        return
    p = content.find(".//" + W_P)
    if p is None:
        r = etree.SubElement(content, W_R)
        t = etree.SubElement(r, W_T)
    else:
        r = etree.SubElement(p, W_R)
        t = etree.SubElement(r, W_T)
    _set_t(t, text)


def set_dropdown(sdt: etree._Element, value: str, *, strict: bool = True) -> None:
    """Select *value* in a dropdown content control.

    With ``strict`` the value must be one of the control's own list items, so the
    report can never contain a value the approved template would not offer."""
    items = dropdown_items(sdt)
    if strict and value not in items:
        raise ValueError("%r is not an allowed value (allowed: %s)" % (value, ", ".join(items)))
    set_sdt_text(sdt, value)


def reset_dropdown(sdt: etree._Element) -> None:
    """Show the control's own 'Choose an item' entry (or nothing if it has none)."""
    placeholder = next((i for i in dropdown_items(sdt) if re.match(r"^(choose|select)\b", i, re.I)), "")
    set_sdt_text(sdt, placeholder)
    pr = sdt.find(q("w:sdtPr"))
    if placeholder and pr is not None and pr.find(q("w:showingPlcHdr")) is None:
        etree.SubElement(pr, q("w:showingPlcHdr"))


def set_checkbox(sdt: etree._Element, checked: bool) -> None:
    pr = sdt.find(q("w:sdtPr"))
    cb = pr.find(q("w14:checkbox"))
    chk = cb.find(q("w14:checked"))
    if chk is None:
        chk = etree.SubElement(cb, q("w14:checked"))
    chk.set(q("w14:val"), "1" if checked else "0")
    state = cb.find(q("w14:checkedState" if checked else "w14:uncheckedState"))
    glyph = chr(int(state.get(q("w14:val")), 16)) if state is not None else ("☒" if checked else "☐")
    content = sdt.find(q("w:sdtContent"))
    ts = list(content.iter(W_T))
    if ts:
        _set_t(ts[0], glyph)
        for t in ts[1:]:
            _set_t(t, "")


def iter_sdts(root: etree._Element) -> Iterator[etree._Element]:
    yield from root.iter(W_SDT)


# ----------------------------------------------------------------------------
# Tables
# ----------------------------------------------------------------------------
def tr_cells(tr: etree._Element) -> list:
    """All cells of a row, including cells wrapped in a row-level content control
    (``w:tr/w:sdt/w:sdtContent/w:tc``), which python-docx's cell API cannot see."""
    cells = []
    for child in tr:
        if child.tag == W_TC:
            cells.append(child)
        elif child.tag == W_SDT:
            content = child.find(q("w:sdtContent"))
            if content is not None:
                cells.extend(content.findall(W_TC))
    return cells


def tbl_rows(tbl: etree._Element) -> list:
    return tbl.findall(W_TR)


def cell_text(tc: etree._Element) -> str:
    return "\n".join(para_text(p) for p in tc.findall(".//" + W_P)).strip()


def row_texts(tr: etree._Element) -> list[str]:
    return [cell_text(tc) for tc in tr_cells(tr)]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip().lower()


def find_row(tbl: etree._Element, label: str, *, col: int = 0) -> Optional[etree._Element]:
    want = norm(label)
    for tr in tbl_rows(tbl):
        cells = tr_cells(tr)
        if len(cells) > col and norm(cell_text(cells[col])) == want:
            return tr
    return None


def cell_sdts(tc: etree._Element) -> list:
    """Content controls that sit inside a cell or wrap it."""
    found = list(tc.iter(W_SDT))
    parent = tc.getparent()
    if parent is not None and parent.tag == q("w:sdtContent"):
        wrapper = parent.getparent()
        if wrapper is not None and wrapper.tag == W_SDT:
            found.insert(0, wrapper)
    return found


def _first_text_run_rpr(p: etree._Element):
    for r in p.iter(W_R):
        if r.find(W_T) is not None:
            return r.find(q("w:rPr"))
    return None


_PARA_MARK_ONLY = ("ins", "del", "moveFrom", "moveTo", "rPrChange")


def _run_properties_for(proto: etree._Element):
    """Formatting for new text in the style of *proto*.

    Use the first text run's properties. An empty template cell has no run: Word then
    formats typed text from the paragraph mark, so derive the run properties from it,
    with a placeholder colour (anything but black / white) replaced by automatic."""
    rpr = _first_text_run_rpr(proto)
    if rpr is not None:
        out = copy.deepcopy(rpr)
    else:
        ppr = proto.find(q("w:pPr"))
        mark = ppr.find(q("w:rPr")) if ppr is not None else None
        if mark is None:
            return None
        out = etree.Element(q("w:rPr"))
        for child in mark:
            if etree.QName(child).localname not in _PARA_MARK_ONLY:
                out.append(copy.deepcopy(child))
        color = out.find(q("w:color"))
        if color is not None and (color.get(q("w:val")) or "").upper() not in ("AUTO", "000000", "FFFFFF"):
            for attr in list(color.attrib):
                del color.attrib[attr]
            color.set(q("w:val"), "auto")
    for h in out.findall(q("w:highlight")):
        out.remove(h)
    return out


def _new_paragraph_like(proto: etree._Element, text: str) -> etree._Element:
    """A paragraph with the paragraph and run properties of *proto* and new text."""
    p = etree.Element(W_P)
    ppr = proto.find(q("w:pPr"))
    if ppr is not None:
        p.append(copy.deepcopy(ppr))
    r = etree.SubElement(p, W_R)
    rpr = _run_properties_for(proto)
    if rpr is not None:
        r.append(rpr)
    t = etree.SubElement(r, W_T)
    _set_t(t, text)
    return p


def set_tc_lines(tc: etree._Element, lines: Sequence[str], *, bullet_proto: Optional[etree._Element] = None) -> None:
    """Replace the content of a cell with one paragraph per line.

    Paragraph and run formatting come from the cell's first paragraph (so bullets,
    numbering and fonts of the approved template carry over). A line that starts
    with ``"- "`` becomes a bullet using *bullet_proto* when one is supplied."""
    paras = tc.findall(W_P)
    if not paras:
        raise ValueError("cell has no paragraph to copy formatting from")
    proto = paras[0]
    new_paras = []
    for line in lines or [""]:
        if bullet_proto is not None and line.startswith("- "):
            new_paras.append(_new_paragraph_like(bullet_proto, line[2:].strip()))
        else:
            new_paras.append(_new_paragraph_like(proto, line))
    anchor = paras[0]
    for np_ in new_paras:
        anchor.addprevious(np_)
    for old in paras:
        tc.remove(old)


def set_tc_text(tc: etree._Element, text: str) -> None:
    set_tc_lines(tc, str(text).split("\n"))


def delete_row(tr: etree._Element) -> None:
    tr.getparent().remove(tr)


def clone(el: etree._Element) -> etree._Element:
    return copy.deepcopy(el)


def fit_rows(tbl: etree._Element, n_data_rows: int, *, header_rows: int = 1, proto_index: int = 0) -> list:
    """Make the table hold exactly *n_data_rows* data rows, cloning the prototype
    data row (``header_rows + proto_index``) or deleting surplus rows. Returns the
    data rows. The prototype's formatting is what every new row inherits."""
    rows = tbl_rows(tbl)
    data = rows[header_rows:]
    if not data:
        raise ValueError("table has no data row to use as a prototype")
    proto = clone(data[min(proto_index, len(data) - 1)])
    for tr in data:
        tbl.remove(tr)
    for _ in range(n_data_rows):
        tbl.append(clone(proto))
    return tbl_rows(tbl)[header_rows:]


def fill_rows(tbl: etree._Element, rows: Sequence[Sequence[str]], *, header_rows: int = 1,
              proto_index: int = 0, strict: bool = True) -> None:
    """Fill a table's data rows from *rows* (list of cell values).

    Cells that hold a content control (dropdown, date, checkbox) are set through the
    control, so only values the template offers are accepted when ``strict``."""
    target = fit_rows(tbl, len(rows), header_rows=header_rows, proto_index=proto_index)
    for tr in target:
        refresh_sdt_ids(tr)
    for tr, values in zip(target, rows):
        cells = tr_cells(tr)
        for tc, value in zip(cells, values):
            set_cell_value(tc, "" if value is None else value, strict=strict)


# ----------------------------------------------------------------------------
# Body structure
# ----------------------------------------------------------------------------
def body_children(doc) -> list:
    return list(doc.element.body.iterchildren())


def style_id(p: etree._Element) -> Optional[str]:
    ppr = p.find(q("w:pPr"))
    if ppr is None:
        return None
    ps = ppr.find(q("w:pStyle"))
    return ps.get(q("w:val")) if ps is not None else None


def heading_level(p: etree._Element) -> Optional[int]:
    sid = style_id(p) or ""
    m = re.fullmatch(r"Heading([1-9])", sid)
    return int(m.group(1)) if m else None


def find_heading(doc, text: str, *, level: Optional[int] = None, start: int = 0) -> Optional[int]:
    """Index in the body of the first heading whose text equals *text*."""
    want = norm(text)
    for i, el in enumerate(body_children(doc)):
        if i < start or el.tag != W_P:
            continue
        lvl = heading_level(el)
        if lvl is None or (level is not None and lvl != level):
            continue
        if norm(para_text(el)) == want:
            return i
    return None


def next_heading(doc, index: int, *, max_level: int = 9) -> int:
    """Index of the next heading at or above *max_level* after *index* (or len)."""
    children = body_children(doc)
    for i in range(index + 1, len(children)):
        el = children[i]
        if el.tag == W_P:
            lvl = heading_level(el)
            if lvl is not None and lvl <= max_level:
                return i
    return len(children)


def remove_range(doc, start: int, stop: int) -> list:
    """Remove body children [start, stop) and return them (detached)."""
    children = body_children(doc)
    removed = children[start:stop]
    for el in removed:
        el.getparent().remove(el)
    return removed


def has_page_break(p: etree._Element) -> bool:
    return any(br.get(q("w:type")) == "page" for br in p.iter(q("w:br")))


def make_page_break_paragraph() -> etree._Element:
    p = etree.Element(W_P)
    r = etree.SubElement(p, W_R)
    br = etree.SubElement(r, q("w:br"))
    br.set(q("w:type"), "page")
    return p


# ----------------------------------------------------------------------------
# Pictures
# ----------------------------------------------------------------------------
def picture_paragraph(doc, image: bytes, *, max_width_emu: int, caption: Optional[str] = None,
                      caption_proto: Optional[etree._Element] = None) -> list:
    """Build [caption paragraph?, picture paragraph] for *image*, scaled to fit
    *max_width_emu*. The elements are returned detached so the caller can place
    them. Raises ValueError for data python-docx cannot read as an image."""
    from docx.shared import Emu

    para = doc.add_paragraph()
    run = para.add_run()
    try:
        shape = run.add_picture(io.BytesIO(image))
    except Exception as exc:  # unrecognised image format
        para._p.getparent().remove(para._p)
        raise ValueError("unsupported or corrupt image: %s" % exc) from exc
    if shape.width > max_width_emu:
        ratio = max_width_emu / shape.width
        shape.width = Emu(int(shape.width * ratio))
        shape.height = Emu(int(shape.height * ratio))
    pic_p = para._p
    pic_p.getparent().remove(pic_p)
    out = []
    if caption:
        if caption_proto is not None:
            out.append(_new_paragraph_like(caption_proto, caption))
        else:
            cp = etree.Element(W_P)
            cr = etree.SubElement(cp, W_R)
            ct = etree.SubElement(cr, W_T)
            _set_t(ct, caption)
            out.append(cp)
    out.append(pic_p)
    return out


def content_width_emu(doc) -> int:
    sec = doc.sections[0]
    return int(sec.page_width - sec.left_margin - sec.right_margin)


# ----------------------------------------------------------------------------
# Document-wide
# ----------------------------------------------------------------------------
def header_footer_roots(doc) -> list:
    """XML roots of every header and footer part in the package."""
    roots = []
    for rel in doc.part.rels.values():
        if rel.reltype.endswith("/header") or rel.reltype.endswith("/footer"):
            part = rel.target_part
            roots.append(part.element if hasattr(part, "element") else part._element)
    return roots


def mark_fields_for_update(doc) -> None:
    """Ask Word to refresh fields (table of contents, page numbers) when the file
    is opened. Without a layout engine we cannot compute page numbers ourselves."""
    settings = doc.settings.element
    if settings.find(q("w:updateFields")) is None:
        uf = etree.SubElement(settings, q("w:updateFields"))
        uf.set(q("w:val"), "true")


def set_core_properties(doc, *, title: Optional[str] = None, subject: Optional[str] = None,
                        author: Optional[str] = None) -> None:
    cp = doc.core_properties
    if title is not None:
        cp.title = title
    if subject is not None:
        cp.subject = subject
    if author is not None:
        cp.author = author


# ----------------------------------------------------------------------------
# Charts
# ----------------------------------------------------------------------------
def _chart_parts(doc) -> list:
    return [rel.target_part for rel in doc.part.rels.values() if rel.reltype.endswith("/chart")]


def _embedded_workbook_part(chart_part):
    for rel in chart_part.rels.values():
        if rel.reltype.endswith("/package"):
            return rel.target_part
    return None


def set_chart_values(doc, values_by_category: dict[str, int], *, chart_index: int = 0) -> None:
    """Set the data of a native Word chart.

    ``values_by_category`` maps the chart's own category labels to counts. Every
    category the chart has must be given and no unknown one is accepted, so a
    mismatch between our severity names and the template's raises instead of
    producing a silently wrong chart. Both the cached values (what Word draws) and
    the embedded workbook (what 'Edit Data' shows) are updated."""
    parts = _chart_parts(doc)
    if not parts:
        raise ValueError("document has no chart")
    part = parts[chart_index]
    root = etree.fromstring(part.blob)
    cat_pts = root.findall(".//c:cat//c:pt", NS)
    categories = [pt.find("c:v", NS).text for pt in cat_pts]
    unknown = set(values_by_category) - set(categories)
    missing = set(categories) - set(values_by_category)
    if unknown or missing:
        raise ValueError("chart categories %s do not match the values given (unknown: %s, missing: %s)"
                         % (categories, sorted(unknown), sorted(missing)))
    val_pts = root.findall(".//c:val//c:pt", NS)
    for idx, pt in enumerate(val_pts):
        pt.find("c:v", NS).text = str(int(values_by_category[categories[int(pt.get("idx"))]]))
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    wb_part = _embedded_workbook_part(part)
    if wb_part is not None:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(wb_part.blob))
        ws = wb.worksheets[0]
        by_label = {str(ws.cell(row=r, column=1).value).strip(): r for r in range(2, 2 + len(categories))}
        for label, count in values_by_category.items():
            row = by_label.get(label)
            if row is None:
                raise ValueError("embedded workbook has no row for %r" % label)
            ws.cell(row=row, column=2).value = int(count)
        out = io.BytesIO()
        wb.save(out)
        wb_part._blob = out.getvalue()


def chart_categories(doc, *, chart_index: int = 0) -> list[str]:
    parts = _chart_parts(doc)
    if not parts:
        return []
    root = etree.fromstring(parts[chart_index].blob)
    return [pt.find("c:v", NS).text for pt in root.findall(".//c:cat//c:pt", NS)]


# ----------------------------------------------------------------------------
# Smart cell filling, dates, ids
# ----------------------------------------------------------------------------
import datetime as _dt
import random as _random

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"]


def format_date_like_word(d: _dt.date, fmt: str) -> str:
    """Format *d* using a Word date format string such as 'd MMMM yyyy'."""
    tokens = {"yyyy": "%04d" % d.year, "yy": "%02d" % (d.year % 100), "MMMM": _MONTHS[d.month - 1],
              "MMM": _MONTHS[d.month - 1][:3], "MM": "%02d" % d.month, "M": str(d.month),
              "dd": "%02d" % d.day, "d": str(d.day)}
    out, i = [], 0
    while i < len(fmt):
        for tok in ("yyyy", "MMMM", "MMM", "yy", "MM", "dd", "M", "d"):
            if fmt.startswith(tok, i):
                out.append(tokens[tok])
                i += len(tok)
                break
        else:
            out.append(fmt[i])
            i += 1
    return "".join(out)


def set_date_sdt(sdt: etree._Element, value) -> None:
    """Set a date content control from a ``date`` (or ISO ``YYYY-MM-DD`` string)."""
    if isinstance(value, str):
        value = _dt.date.fromisoformat(value[:10])
    if isinstance(value, _dt.datetime):
        value = value.date()
    date_el = sdt.find(q("w:sdtPr") + "/" + q("w:date"))
    fmt_el = date_el.find(q("w:dateFormat")) if date_el is not None else None
    fmt = fmt_el.get(q("w:val")) if fmt_el is not None else "d MMMM yyyy"
    set_sdt_text(sdt, format_date_like_word(value, fmt))
    if date_el is not None:
        date_el.set(q("w:fullDate"), "%04d-%02d-%02dT00:00:00Z" % (value.year, value.month, value.day))


def set_cell_value(tc: etree._Element, value, *, strict: bool = True) -> None:
    """Put *value* in a cell, using the cell's content control when it has one
    (dropdown, date, checkbox, text) and plain paragraphs otherwise."""
    sdts = cell_sdts(tc)
    if sdts:
        sdt = sdts[0]
        kind = sdt_kind(sdt)
        if kind == "dropdown":
            set_dropdown(sdt, str(value), strict=strict)
            return
        if kind == "date":
            set_date_sdt(sdt, value)
            return
        if kind == "checkbox":
            set_checkbox(sdt, bool(value))
            return
        if kind in ("text", "plain", "combo"):
            set_sdt_text(sdt, str(value))
            return
    set_tc_text(tc, "" if value is None else str(value))


_USED_SDT_IDS: set = set()


def refresh_sdt_ids(root: etree._Element) -> None:
    """Give every content control under *root* a fresh unique id (needed after cloning)."""
    for sdt in root.iter(W_SDT):
        pr = sdt.find(q("w:sdtPr"))
        if pr is None:
            continue
        id_el = pr.find(q("w:id"))
        if id_el is None:
            id_el = etree.SubElement(pr, q("w:id"))
        while True:
            new = _random.randint(1, 2**31 - 1)
            if new not in _USED_SDT_IDS:
                _USED_SDT_IDS.add(new)
                break
        id_el.set(q("w:val"), str(new))


def strip_bookmarks(root: etree._Element) -> None:
    for tag in ("w:bookmarkStart", "w:bookmarkEnd"):
        for el in list(root.iter(q(tag))):
            el.getparent().remove(el)


# ----------------------------------------------------------------------------
# Package hygiene
# ----------------------------------------------------------------------------
_PRUNABLE = ("/image", "/hyperlink", "/chart", "/diagramData", "/diagramLayout", "/diagramQuickStyle",
             "/diagramColors", "/diagramDrawing", "/oleObject")
_COMMENT_RELS = ("/comments", "/commentsExtended", "/commentsIds", "/commentsExtensible", "/people")


def _referenced_rids(root: etree._Element) -> set:
    rns = "{%s}" % NS["r"]
    return {v for el in root.iter() for k, v in el.attrib.items() if k.startswith(rns)}


def prune_unreferenced_relationships(doc) -> list:
    """Drop images, charts, diagrams and links that the document body no longer uses.

    Removing content from a filled-in template leaves its media inside the package;
    for a real report that would carry the template example's screenshots along
    invisibly. Returns the target names that were removed."""
    used = _referenced_rids(doc.element)
    removed = []
    for rid, rel in list(doc.part.rels.items()):
        if rid in used or not rel.reltype.endswith(_PRUNABLE):
            continue
        removed.append(rel.target_ref)
        del doc.part.rels[rid]
    return removed


def drop_comments_if_unused(doc) -> bool:
    body = doc.element
    if any(True for _ in body.iter(q("w:commentRangeStart"), q("w:commentReference"))):
        return False
    dropped = False
    for rid, rel in list(doc.part.rels.items()):
        if rel.reltype.endswith(_COMMENT_RELS):
            del doc.part.rels[rid]
            dropped = True
    return dropped


def scrub_metadata(doc, *, author: str, last_modified_by: str, title: Optional[str] = None) -> None:
    """Replace personal names left in the document properties by the template author."""
    cp = doc.core_properties
    cp.author = author
    cp.last_modified_by = last_modified_by
    cp.comments = ""
    cp.keywords = ""
    if title is not None:
        cp.title = title


def all_text(doc) -> str:
    """Every piece of visible text in the body, headers and footers (incl. text boxes)."""
    roots = [doc.element.body] + header_footer_roots(doc)
    return "\n".join("".join(t.text or "" for t in r.iter(W_T)) for r in roots)


def leak_check(doc, tokens: Iterable[str]) -> list:
    """Tokens (e.g. the template example's application name, host, person names) that
    still appear in the document. A real report must come back empty."""
    haystack = all_text(doc).lower() + "\n" + " ".join(
        str(x or "") for x in (doc.core_properties.author, doc.core_properties.last_modified_by,
                               doc.core_properties.title, doc.core_properties.subject)).lower()
    return [t for t in tokens if t and t.lower() in haystack]


def cell_paragraphs(tc: etree._Element) -> list:
    """Direct paragraphs of a cell (not those of nested tables)."""
    return tc.findall(W_P)
