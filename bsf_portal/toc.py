"""Heading numbering and table-of-contents regeneration.

The template's table of contents is a Word field whose *cached* entries are the
headings of the template's example content. After the body is filled those entries
are wrong. We regenerate the cached entries from the real headings (numbers and
titles computed from the document's own numbering definitions) and ask Word to
refresh page numbers when the file opens, because page numbers need a layout
engine that is not available here.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Optional

from lxml import etree

from .docx_ops import (
    NS, W_P, W_R, W_T, body_children, heading_level, para_text, q, style_id, _set_t,
)


# ----------------------------------------------------------------------------
# Numbering evaluation
# ----------------------------------------------------------------------------
def _roman(n: int) -> str:
    vals = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
            (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


def _alpha(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(97 + r) + s
    return s


def format_number(n: int, fmt: str) -> str:
    if fmt == "decimal":
        return str(n)
    if fmt == "lowerLetter":
        return _alpha(n)
    if fmt == "upperLetter":
        return _alpha(n).upper()
    if fmt == "lowerRoman":
        return _roman(n)
    if fmt == "upperRoman":
        return _roman(n).upper()
    if fmt == "none":
        return ""
    return str(n)


class Numbering:
    """Evaluates Word list numbering for paragraphs of one document."""

    def __init__(self, doc):
        part = doc.part.numbering_part if _has_numbering(doc) else None
        self.root = part.element if part is not None else None
        self.styles_root = doc.styles.element
        self._abstract_of_num: dict[str, str] = {}
        self._abstracts: dict[str, etree._Element] = {}
        if self.root is not None:
            for an in self.root.findall(q("w:abstractNum")):
                self._abstracts[an.get(q("w:abstractNumId"))] = an
            for num in self.root.findall(q("w:num")):
                aid = num.find(q("w:abstractNumId"))
                if aid is not None:
                    self._abstract_of_num[num.get(q("w:numId"))] = aid.get(q("w:val"))
        self._counters: dict[str, list[int]] = {}
        self._seen_nums: set[str] = set()
        self._num_overrides: dict[str, dict[int, int]] = {}
        if self.root is not None:
            for num in self.root.findall(q("w:num")):
                ov = {}
                for lo in num.findall(q("w:lvlOverride")):
                    so = lo.find(q("w:startOverride"))
                    if so is not None:
                        ov[int(lo.get(q("w:ilvl")))] = int(so.get(q("w:val")))
                if ov:
                    self._num_overrides[num.get(q("w:numId"))] = ov

    # -- effective list properties of a paragraph (direct, else via its style chain)
    def _style_numpr(self, sid: Optional[str]) -> tuple[Optional[str], Optional[int]]:
        seen = set()
        while sid and sid not in seen:
            seen.add(sid)
            style = None
            for s in self.styles_root.findall(q("w:style")):
                if s.get(q("w:styleId")) == sid:
                    style = s
                    break
            if style is None:
                return None, None
            ppr = style.find(q("w:pPr"))
            if ppr is not None and ppr.find(q("w:numPr")) is not None:
                npr = ppr.find(q("w:numPr"))
                nid = npr.find(q("w:numId"))
                ilvl = npr.find(q("w:ilvl"))
                return (nid.get(q("w:val")) if nid is not None else None,
                        int(ilvl.get(q("w:val"))) if ilvl is not None else 0)
            based = style.find(q("w:basedOn"))
            sid = based.get(q("w:val")) if based is not None else None
        return None, None

    def effective_numpr(self, p: etree._Element) -> tuple[Optional[str], int]:
        ppr = p.find(q("w:pPr"))
        direct_id, direct_lvl = None, None
        if ppr is not None and ppr.find(q("w:numPr")) is not None:
            npr = ppr.find(q("w:numPr"))
            nid = npr.find(q("w:numId"))
            ilvl = npr.find(q("w:ilvl"))
            direct_id = nid.get(q("w:val")) if nid is not None else None
            direct_lvl = int(ilvl.get(q("w:val"))) if ilvl is not None else None
        style_id_, style_lvl = self._style_numpr(style_id(p))
        num_id = direct_id if direct_id is not None else style_id_
        lvl = direct_lvl if direct_lvl is not None else (style_lvl if style_lvl is not None else 0)
        if num_id == "0":
            return None, 0
        return num_id, lvl

    def label(self, p: etree._Element) -> str:
        """Advance the counters for *p* and return its number label ('' if unnumbered)."""
        num_id, lvl = self.effective_numpr(p)
        if num_id is None or num_id not in self._abstract_of_num:
            return ""
        abstract = self._abstracts.get(self._abstract_of_num[num_id])
        if abstract is None:
            return ""
        key = self._abstract_of_num[num_id]
        levels = {int(l.get(q("w:ilvl"))): l for l in abstract.findall(q("w:lvl"))}
        counters = self._counters.setdefault(key, [0] * 9)
        if num_id not in self._seen_nums:
            self._seen_nums.add(num_id)
            for ov_lvl, ov_start in self._num_overrides.get(num_id, {}).items():
                counters[ov_lvl] = ov_start - 1 if ov_start > 1 else 0
                for deeper in range(ov_lvl + 1, 9):
                    counters[deeper] = 0
        start = levels[lvl].find(q("w:start"))
        start_val = int(start.get(q("w:val"))) if start is not None else 1
        counters[lvl] = start_val if counters[lvl] == 0 else counters[lvl] + 1
        for deeper in range(lvl + 1, 9):
            counters[deeper] = 0
        text_el = levels[lvl].find(q("w:lvlText"))
        template = text_el.get(q("w:val")) if text_el is not None else "%1"

        def sub(m):
            idx = int(m.group(1)) - 1
            lv = levels.get(idx)
            fmt_el = lv.find(q("w:numFmt")) if lv is not None else None
            fmt = fmt_el.get(q("w:val")) if fmt_el is not None else "decimal"
            n = counters[idx] if counters[idx] else (int(lv.find(q("w:start")).get(q("w:val"))) if lv is not None and lv.find(q("w:start")) is not None else 1)
            return format_number(n, fmt)

        return re.sub(r"%(\d)", sub, template)


def _has_numbering(doc) -> bool:
    try:
        doc.part.numbering_part
        return True
    except Exception:
        return False


@dataclass
class HeadingInfo:
    element: etree._Element
    level: int
    label: str
    text: str


def numbered_headings(doc, max_level: int = 3) -> list[HeadingInfo]:
    """Headings (levels 1..max_level) in document order with their number labels.
    Every numbered paragraph advances the counters, as Word does."""
    numbering = Numbering(doc)
    out = []
    txbx = q("w:txbxContent")
    for el in doc.element.body.iter(W_P):
        # paragraphs inside text boxes are not part of the main numbering flow
        anc, in_box = el.getparent(), False
        while anc is not None:
            if anc.tag == txbx:
                in_box = True
                break
            anc = anc.getparent()
        if in_box:
            continue
        label = numbering.label(el)  # every numbered paragraph advances its list
        lvl = heading_level(el)
        if lvl is not None and lvl <= max_level and para_text(el).strip():
            out.append(HeadingInfo(el, lvl, label, para_text(el).strip()))
    return out


# ----------------------------------------------------------------------------
# TOC regeneration
# ----------------------------------------------------------------------------
def _instr_of(p: etree._Element) -> str:
    return "".join(i.text or "" for i in p.iter(q("w:instrText")))


def _toc_style(p: etree._Element) -> Optional[int]:
    sid = style_id(p) or ""
    m = re.fullmatch(r"TOC([1-9])", sid, flags=re.I)
    return int(m.group(1)) if m else None


def _ensure_bookmark(heading: etree._Element, name: str, bm_id: int) -> None:
    start = etree.Element(q("w:bookmarkStart"))
    start.set(q("w:id"), str(bm_id))
    start.set(q("w:name"), name)
    end = etree.Element(q("w:bookmarkEnd"))
    end.set(q("w:id"), str(bm_id))
    ppr = heading.find(q("w:pPr"))
    if ppr is not None:
        ppr.addnext(start)
    else:
        heading.insert(0, start)
    heading.append(end)


def rebuild_toc(doc, *, max_level: int = 3) -> bool:
    """Regenerate the cached entries of the document's TOC field.

    Returns False (and changes nothing) when the template has no TOC field."""
    body = body_children(doc)
    start_idx = None
    for i, el in enumerate(body):
        if el.tag == W_P and "TOC" in _instr_of(el) and re.search(r"\bTOC\b\s*\\", _instr_of(el)):
            start_idx = i
            break
    if start_idx is None:
        return False
    first = body[start_idx]
    # entries: contiguous TOC-styled paragraphs starting at `first`
    idx = start_idx
    entries = []
    while idx < len(body) and body[idx].tag == W_P and _toc_style(body[idx]):
        entries.append(body[idx])
        idx += 1
    end_par = body[idx] if idx < len(body) else None
    if end_par is None or not any(f.get(q("w:fldCharType")) == "end" for f in end_par.iter(q("w:fldChar"))):
        return False

    # prototypes per level (first entry of each level)
    protos: dict[int, etree._Element] = {}
    for e in entries:
        protos.setdefault(_toc_style(e), e)
    if not protos:
        return False

    # leading field runs (begin / instr / separate) live in the first entry paragraph
    lead_runs = []
    for child in first:
        if child.tag == q("w:hyperlink"):
            break
        if child.tag == W_R:
            lead_runs.append(copy.deepcopy(child))

    headings = numbered_headings(doc, max_level=max_level)
    existing_bm = {b.get(q("w:name")) for b in doc.element.body.iter(q("w:bookmarkStart"))}
    next_id = max([int(b.get(q("w:id"))) for b in doc.element.body.iter(q("w:bookmarkStart"))] + [1000]) + 1

    new_paras = []
    for n, h in enumerate(headings):
        proto = protos.get(h.level)
        if proto is None:
            proto = protos[min(protos)]
        para = copy.deepcopy(proto)
        # strip the field begin/instr/separate runs a prototype may carry
        for child in list(para):
            if child.tag == W_R:
                para.remove(child)
        link = para.find(q("w:hyperlink"))
        name = "_Toc%d" % (900000000 + n)
        while name in existing_bm:
            name += "x"
        existing_bm.add(name)
        _ensure_bookmark(h.element, name, next_id)
        next_id += 1
        link.set(q("w:anchor"), name)
        runs = link.findall(W_R)
        text_runs = [r for r in runs if r.find(W_T) is not None]
        # text_runs: [number, title, page]; tab runs sit between them
        if len(text_runs) >= 2:
            _set_t(text_runs[0].find(W_T), h.label)
            _set_t(text_runs[1].find(W_T), h.text)
            for extra in text_runs[3:]:
                _set_t(extra.find(W_T), "")
            if len(text_runs) >= 3:
                _set_t(text_runs[2].find(W_T), "")  # page number: refreshed by Word on open
        for it in link.iter(q("w:instrText")):
            it.text = " PAGEREF %s \\h " % name
        new_paras.append(para)

    if new_paras and lead_runs:
        for r in reversed(lead_runs):
            new_paras[0].insert(1 if new_paras[0].find(q("w:pPr")) is not None else 0, r)
    for e in entries:
        e.getparent().remove(e)
    for para in new_paras:
        end_par.addprevious(para)
    return True
