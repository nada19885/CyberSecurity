"""Edit an existing Word (.docx) file in place, with the Python standard library only.

Why not python-docx: it cannot be installed on the CISD Dataiku instance. A
.docx is a zip of XML files, so zipfile + xml.etree.ElementTree are enough.

Why "in place": the report must look exactly like the approved template. We
open the ORIGINAL template and change only the text that must change. Every
other byte of the file (styles, cover page, headers, footers, numbering,
charts, images, content controls) is copied unchanged.

Two details make ElementTree safe for Word files:
  1. Namespace prefixes. ElementTree renames prefixes it does not know to
     ns0, ns1... and drops declarations it thinks are unused. Word lists
     prefixes in mc:Ignorable (e.g. "w14 w15") and refuses the file if they
     are not declared. So we register every prefix found in the part, and on
     saving we put the part's ORIGINAL root tag back (adding any declaration
     ElementTree needed that the original root did not have).
  2. Text split across runs. Word often splits "<Application Name>" into
     several runs (spell-check, revision ids). replace_in_paragraph() works on
     the whole paragraph text and rewrites only the runs it touches, keeping
     the formatting of the first touched run.
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, Iterable, Iterator, List, Optional

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
XML_NS = "http://www.w3.org/XML/1998/namespace"


def w(tag: str) -> str:
    """'p' -> '{w-namespace}p'"""
    return f"{{{W}}}{tag}"


def w14(tag: str) -> str:
    return f"{{{W14}}}{tag}"


# ---------------------------------------------------------------------------
# Package and parts
# ---------------------------------------------------------------------------
class Part:
    """One XML file inside the .docx, parsed with ElementTree."""

    def __init__(self, name: str, data: bytes):
        self.name = name
        text = data.decode("utf-8-sig")
        self.namespaces: Dict[str, str] = {}
        for _, (prefix, uri) in ET.iterparse(io.BytesIO(text.encode("utf-8")), events=("start-ns",)):
            self.namespaces.setdefault(prefix, uri)
        start = text.find("<", text.find("?>") + 2 if text.lstrip().startswith("<?xml") else 0)
        self.root_tag = text[start: text.find(">", start) + 1]
        self.root = ET.fromstring(text.encode("utf-8"))
        self.dirty = False            # only edited parts are written back; others keep their original bytes

    def to_bytes(self) -> bytes:
        for prefix, uri in self.namespaces.items():
            if prefix and not re.match(r"ns\d+$", prefix):
                try:
                    ET.register_namespace(prefix, uri)
                except ValueError:
                    pass
        default = self.namespaces.get("")
        if default:                                   # e.g. .rels files: no prefix at all
            out = ET.tostring(self.root, encoding="unicode", default_namespace=default)
        else:
            out = ET.tostring(self.root, encoding="unicode")
        end = out.find(">") + 1
        new_root, original = out[:end], self.root_tag
        # Keep the original root tag; add any declaration ElementTree needed that it lacks.
        declared = set(re.findall(r'xmlns:([\w.-]+)=', original))
        missing = [d for d in re.findall(r'xmlns:[\w.-]+="[^"]*"', new_root)
                   if d.split("=")[0][len("xmlns:"):] not in declared]
        if missing:
            original = original[:-1].rstrip("/") + " " + " ".join(missing) + ">"
        out = original + out[end:]
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' + out).encode("utf-8")


class Package:
    """The .docx file: every zip entry is kept; parsed parts are re-serialised on save."""

    def __init__(self, data: bytes):
        self._zip = zipfile.ZipFile(io.BytesIO(data))
        self._raw: Dict[str, bytes] = {i.filename: self._zip.read(i) for i in self._zip.infolist()}
        self._order = [i.filename for i in self._zip.infolist()]
        self._parts: Dict[str, Part] = {}

    def names(self) -> List[str]:
        return list(self._order)

    def part(self, name: str) -> Part:
        if name not in self._parts:
            self._parts[name] = Part(name, self._raw[name])
        return self._parts[name]

    @property
    def document(self) -> Part:
        return self.part("word/document.xml")

    def text_parts(self) -> List[Part]:
        """document, headers and footers: everywhere visible text can be."""
        names = ["word/document.xml"] + sorted(n for n in self._order
                                               if re.match(r"word/(header|footer)\d*\.xml$", n))
        return [self.part(n) for n in names]

    def save(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name in self._order:
                part = self._parts.get(name)
                data = part.to_bytes() if part is not None and part.dirty else self._raw[name]
                z.writestr(name, data)
        return buf.getvalue()


# ---------------------------------------------------------------------------
# Reading text
# ---------------------------------------------------------------------------
def _own_texts(p: ET.Element) -> List[ET.Element]:
    """w:t elements of this paragraph, in order, NOT those of paragraphs nested
    inside it (text boxes inside a drawing have their own paragraphs)."""
    found: List[ET.Element] = []

    def walk(el):
        for child in el:
            if child.tag == w("p") or child.tag == w("txbxContent"):
                continue
            if child.tag == w("t"):
                found.append(child)
            else:
                walk(child)

    walk(p)
    return found


def text(el: ET.Element) -> str:
    """Visible text of a paragraph / cell / row / table (nested paragraphs included)."""
    if el.tag == w("p"):
        return "".join(t.text or "" for t in _own_texts(el))
    return "\n".join(text(p) for p in el.iter(w("p")) if not _inside_txbx(p, el))


def _inside_txbx(p, top) -> bool:
    return False  # text() on non-paragraph elements reads all nested paragraphs; good enough for lookups


def style(p: ET.Element) -> str:
    ps = p.find(f"{w('pPr')}/{w('pStyle')}")
    return ps.get(w("val")) if ps is not None else ""


def paragraphs(root: ET.Element) -> Iterator[ET.Element]:
    return root.iter(w("p"))


# ---------------------------------------------------------------------------
# Replacing text
# ---------------------------------------------------------------------------
def _set_t(t: ET.Element, value: str) -> None:
    t.text = value
    if value != value.strip() or "  " in value:
        t.set(f"{{{XML_NS}}}space", "preserve")


def replace_in_paragraph(p: ET.Element, old: str, new: str) -> int:
    """Replace every `old` in the paragraph text, even when split across runs.
    The new text takes the formatting of the run where `old` starts."""
    if not old or old == new:
        return 0
    count = 0
    start_at = 0
    while True:
        ts = _own_texts(p)
        full = "".join(t.text or "" for t in ts)
        i = full.find(old, start_at)
        if i < 0 or not ts:
            return count
        start_at = i + len(new)
        j = i + len(old)
        pos = 0
        first = True
        for t in ts:
            s = t.text or ""
            a, b = pos, pos + len(s)
            pos = b
            if b <= i or a >= j:
                continue
            keep_before = s[: max(0, i - a)]
            keep_after = s[max(0, j - a):] if b > j else ""
            _set_t(t, keep_before + (new if first else "") + keep_after)
            if first:
                for run in p.iter(w("r")):
                    if t in list(run):
                        strip_highlight(run.find(w("rPr")))
                        break
            first = False
        count += 1


def replace_everywhere(pkg: Package, old: str, new: str) -> int:
    n = 0
    for part in pkg.text_parts():
        k = 0
        for p in paragraphs(part.root):
            k += replace_in_paragraph(p, old, new)
        if k:
            part.dirty = True
        n += k
    return n


# ---------------------------------------------------------------------------
# Cells, rows, tables
# ---------------------------------------------------------------------------
def cells(tr: ET.Element) -> List[ET.Element]:
    """The cells of a row, in order. A cell wrapped in a content control
    (dropdown) is returned as the inner w:tc."""
    out = []
    for child in tr:
        if child.tag == w("tc"):
            out.append(child)
        elif child.tag == w("sdt"):
            out.extend(child.iter(w("tc")))
    return out


def rows(tbl: ET.Element) -> List[ET.Element]:
    out = []
    for child in tbl:
        if child.tag == w("tr"):
            out.append(child)
        elif child.tag == w("sdt"):
            out.extend(child.iter(w("tr")))
    return out


def tables(root: ET.Element) -> List[ET.Element]:
    return list(root.iter(w("tbl")))


def parent_map(root: ET.Element) -> Dict[ET.Element, ET.Element]:
    return {c: p for p in root.iter() for c in p}


def _first_rpr(container: ET.Element) -> Optional[ET.Element]:
    r = container.find(f".//{w('r')}/{w('rPr')}")
    if r is not None:
        return copy.deepcopy(r)
    mark = container.find(f".//{w('pPr')}/{w('rPr')}")
    if mark is not None:
        rpr = copy.deepcopy(mark)
        rpr.tag = w("rPr")
        return rpr
    return None


def strip_highlight(rpr: Optional[ET.Element]) -> Optional[ET.Element]:
    """Remove the yellow highlight the template uses to mark placeholders."""
    if rpr is not None:
        for tag in ("highlight", "shd"):
            el = rpr.find(w(tag))
            if el is not None and (tag == "highlight" or el.get(w("fill")) not in (None, "auto")):
                rpr.remove(el)
    return rpr


def rpr_of(container: ET.Element) -> Optional[ET.Element]:
    """Copy of the run properties of the first run with text in the container."""
    for r in container.iter(w("r")):
        if X_text(r).strip():
            pr = r.find(w("rPr"))
            return copy.deepcopy(pr) if pr is not None else ET.Element(w("rPr"))
    return None


def X_text(r: ET.Element) -> str:
    return "".join(t.text or "" for t in r.iter(w("t")))


def make_run(value: str, rpr: Optional[ET.Element] = None) -> ET.Element:
    r = ET.Element(w("r"))
    if rpr is not None:
        r.append(strip_highlight(copy.deepcopy(rpr)))
    lines = str(value).split("\t")
    for k, piece in enumerate(lines):
        if k:
            ET.SubElement(r, w("tab"))
        t = ET.SubElement(r, w("t"))
        _set_t(t, piece)
    return r


def clear_paragraph(p: ET.Element) -> None:
    for child in list(p):
        if child.tag != w("pPr"):
            p.remove(child)


def set_paragraph_text(p: ET.Element, value: str, rpr: Optional[ET.Element] = None) -> None:
    rpr = rpr if rpr is not None else _first_rpr(p)
    clear_paragraph(p)
    if value:
        p.append(make_run(value, rpr))


def set_cell_text(tc: ET.Element, value, keep_rpr: Optional[ET.Element] = None) -> None:
    """Put `value` in a cell. Keeps the cell properties (width, shading) and the
    first paragraph's formatting. Lines ('\\n') become separate paragraphs."""
    value = "" if value is None else str(value)
    ps = [c for c in tc if c.tag == w("p")]
    if not ps:
        ps = [ET.SubElement(tc, w("p"))]
    first = ps[0]
    rpr = keep_rpr if keep_rpr is not None else _first_rpr(tc)
    for extra in ps[1:]:
        tc.remove(extra)
    for child in list(tc):            # nested tables / content controls holding old text
        if child.tag in (w("tbl"), w("sdt")):
            tc.remove(child)
    lines = value.split("\n")
    set_paragraph_text(first, lines[0], rpr)
    index = list(tc).index(first)
    for k, line in enumerate(lines[1:], start=1):
        p = copy.deepcopy(first)
        set_paragraph_text(p, line, rpr)
        tc.insert(index + k, p)


def set_dropdown_cell(sdt: ET.Element, value) -> None:
    """A cell wrapped in a dropdown content control: write the value into it."""
    pr = sdt.find(w("sdtPr"))
    if pr is not None:
        plc = pr.find(w("showingPlcHdr"))
        if plc is not None:
            pr.remove(plc)
    tc = sdt.find(f"{w('sdtContent')}/{w('tc')}")
    if tc is not None:
        set_cell_text(tc, value)


def checkboxes(el: ET.Element) -> List[ET.Element]:
    """Content-control checkboxes (w14:checkbox) inside an element."""
    return [sdt for sdt in el.iter(w("sdt"))
            if sdt.find(f"{w('sdtPr')}/{w14('checkbox')}") is not None]


def set_checkbox(sdt: ET.Element, checked: bool) -> None:
    box = sdt.find(f"{w('sdtPr')}/{w14('checkbox')}")
    state = box.find(w14("checked"))
    if state is None:
        state = ET.SubElement(box, w14("checked"))
    state.set(w14("val"), "1" if checked else "0")
    on = box.find(w14("checkedState"))
    off = box.find(w14("uncheckedState"))
    code = (on if checked else off)
    char = chr(int(code.get(w14("val")), 16)) if code is not None else ("☒" if checked else "☐")
    for t in sdt.iter(w("t")):
        _set_t(t, char)
        break


def remove(el: ET.Element, parents: Dict[ET.Element, ET.Element]) -> None:
    parent = parents.get(el)
    if parent is not None:
        parent.remove(el)


def clone_after(el: ET.Element, parent: ET.Element, template: Optional[ET.Element] = None) -> ET.Element:
    """Insert a deep copy of `template` (default: el) right after el; return it."""
    new = copy.deepcopy(template if template is not None else el)
    parent.insert(list(parent).index(el) + 1, new)
    return new


def iter_body(doc: Part) -> List[ET.Element]:
    return list(doc.root.find(w("body")))


def set_update_fields_on_open(pkg: Package) -> None:
    """Ask Word to refresh the table of contents and page numbers when the
    report is opened (the TOC still lists the template's sample headings)."""
    part = pkg.part("word/settings.xml")
    part.dirty = True
    settings = part.root
    el = settings.find(w("updateFields"))
    if el is None:
        el = ET.Element(w("updateFields"))
        # schema order: updateFields comes early; after zoom / removePersonalInformation is accepted by Word
        zoom = settings.find(w("zoom"))
        idx = list(settings).index(zoom) + 1 if zoom is not None else 0
        settings.insert(idx, el)
    el.set(w("val"), "true")
