"""Turn code items into the text that fills a prompt slot. Renderers are registered by name.

A profile names one renderer in its `profile.json`; a new marking or layout
is a new function plus one registry line, never an edit to an existing one.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from .render import rows


@dataclass(frozen=True)
class CodeItem:
    """One definition as it will be shown: its kind, name, file, one-based line span and exact text.

    `code` must contain exactly `end - start + 1` lines, so every rendered row
    carries the number of the line it came from.
    """

    kind: str
    name: str
    file: str
    start: int
    end: int
    code: str


def numbered(item: CodeItem, *, labels: bool = False) -> str:
    """Render `item` as `   57 | code` rows, optionally preceded by one bracketed label line.

    The label reads `[kind name | file file | lines start-end]`. Raises
    ValueError when `code` does not have exactly the declared number of lines.
    """
    lines = item.code.splitlines()
    if len(lines) != item.end - item.start + 1:
        raise ValueError(
            f"Code for {item.name} has {len(lines)} lines, declared {item.end - item.start + 1}"
        )
    body = rows(lines, item.start)
    if not labels:
        return body
    return f"[{item.kind} {item.name} | file {item.file} | lines {item.start}-{item.end}]\n{body}"


RENDERERS = {"numbered": numbered}


def compose(blocks: Iterable[str]) -> str:
    """Join rendered blocks with one blank line between them (the current layout)."""
    return "\n\n".join(blocks)
