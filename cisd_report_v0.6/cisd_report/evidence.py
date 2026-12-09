"""Evidence items: every piece of extracted information with its exact source.

An evidence item is the unit the LLM cites (by ID) and the unit Python checks
quotes against. IDs are assigned by the store in the order items are added,
so the same files parsed in the same order always get the same IDs.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Dict, Iterable, List, Optional


@dataclass
class Evidence:
    text: str                       # what the source says, as plain text
    source_file: str                # original file name
    location: str                   # "Sheet!A3:C3", "page 5", "whole image", "analyst input"
    kind: str = "content"           # content | reference | image_description | analyst_input
    method: str = ""                # how it was read: openpyxl, docx, pdf_text, vision, manual
    id: str = ""                    # assigned by EvidenceStore ("E1", "E2", ...)
    meta: Dict = field(default_factory=dict)

    def as_prompt_line(self) -> str:
        """The item as the model sees it. Facts about the cells (dropdown options,
        pre-set text, ...) follow the text in {{ }}: the model reads them, but they
        are not part of the text a quote is checked against."""
        tag = f"{self.id} | {self.source_file} | {self.location}"
        if self.kind != "content":
            tag += f" | {self.kind}"
        line = f"[{tag}] {self.text}"
        notes = (self.meta or {}).get("notes")
        if notes:
            line += "  {{" + "; ".join(notes) + "}}"
        return line


class EvidenceStore:
    """All evidence of one assessment."""

    def __init__(self, prefix: str = "E") -> None:
        self._items: List[Evidence] = []
        self.prefix = prefix          # "E" for an assessment; "B" / "Q" when two stores are compared

    def add(self, item: Evidence) -> Evidence:
        item.id = f"{self.prefix}{len(self._items) + 1}"
        self._items.append(item)
        return item

    def extend(self, items: Iterable[Evidence]) -> List[Evidence]:
        return [self.add(i) for i in items]

    def get(self, evidence_id: str) -> Optional[Evidence]:
        for item in self._items:
            if item.id == evidence_id:
                return item
        return None

    def __iter__(self):
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def as_prompt_block(self, items: Optional[Iterable[Evidence]] = None) -> str:
        return "\n".join(i.as_prompt_line() for i in (self._items if items is None else items))

    def to_json(self) -> List[dict]:
        return [asdict(i) for i in self._items]

    @classmethod
    def from_json(cls, rows: List[dict]) -> "EvidenceStore":
        store = cls()
        store._items = [Evidence(**r) for r in rows]
        return store
