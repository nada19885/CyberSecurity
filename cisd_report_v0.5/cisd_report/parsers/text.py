"""Plain text: one evidence item per non-empty paragraph, located by line numbers."""

from __future__ import annotations

from typing import List

from ..evidence import Evidence


def parse_text(data: bytes, file_name: str) -> List[Evidence]:
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    items, block, start = [], [], 1
    for number, line in enumerate(text.split("\n") + [""], 1):
        if line.strip():
            if not block:
                start = number
            block.append(line.strip())
        elif block:
            end = number - 1
            loc = f"line {start}" if start == end else f"lines {start}-{end}"
            items.append(Evidence(" ".join(block), file_name, loc, method="text"))
            block = []
    return items
