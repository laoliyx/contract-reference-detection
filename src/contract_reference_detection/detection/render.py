"""Render numbered source blocks and pinned reference appendices, and read them back.

A numbered block keeps the file's own line numbers, so an answer that cites
"T12:57" can be checked against the exact line that was shown. References come
from files pinned by SHA-256; a changed byte is refused, never rendered.
"""

import re
from hashlib import sha256
from pathlib import Path

BLOCK = re.compile(r"^block_id=([TR][0-9]+)$")
SOURCE_LINE = re.compile(r"^ *([1-9][0-9]*) \| .*$")


def render_numbered(text: str, block_id: str, ranges) -> str:
    """Render one block of one-based line intervals, keeping the file's line numbers.

    `ranges` are inclusive `(start, end)` pairs that must be integers, ordered,
    disjoint and inside the file. Returns `block_id=<id>` followed by one
    `   57 | <line>` row per line. Raises ValueError otherwise, or when no
    interval is given.
    """
    lines = text.splitlines()
    rendered = [f"block_id={block_id}"]
    previous = 0
    for start, end in ranges:
        if (
            type(start) is not int
            or type(end) is not int
            or not previous < start <= end <= len(lines)
        ):
            raise ValueError("Source intervals must be ordered, disjoint, and within the file")
        rendered.extend(f"{number:>5} | {lines[number - 1]}" for number in range(start, end + 1))
        previous = end
    if previous == 0:
        raise ValueError("A source block requires at least one visible interval")
    return "\n".join(rendered)


def reference_blocks(focal_sites) -> list[dict]:
    """Group reference intervals by pinned file and merge overlapping spans.

    `focal_sites` is a list of `{"source": {"relative_path", "sha256"}, "start",
    "end"}` records. Returns one `{"source": pin, "ranges": [(start, end), ...]}`
    per file in first-seen order. Raises ValueError when one file appears with
    two different pins.
    """
    groups: dict[str, dict] = {}
    for focal in focal_sites:
        pin = focal["source"]
        record = groups.setdefault(pin["relative_path"], {"source": pin, "ranges": []})
        if record["source"] != pin:
            raise ValueError("A source block cannot combine different source versions")
        record["ranges"].append((focal["start"], focal["end"]))
    for record in groups.values():
        merged = []
        for start, end in sorted(record["ranges"]):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        record["ranges"] = merged
    return list(groups.values())


def load_pinned_text(root: Path, pin: dict) -> str:
    """Read one UTF-8 file under `root` and verify its bytes against `pin`.

    `pin` holds `relative_path` and `sha256`. Raises ValueError when the path
    escapes `root`, the file is missing, or the bytes no longer match the pin.
    Decodes with `utf-8-sig`, so a leading BOM never reaches a prompt.
    """
    root = Path(root).resolve()
    path = (root / pin["relative_path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Pinned source path lies outside the root or is missing")
    data = path.read_bytes()
    if sha256(data).hexdigest() != pin["sha256"]:
        raise ValueError("Pinned source bytes changed")
    return data.decode("utf-8-sig")


def render_reference(root: Path, focal_sites) -> str:
    """Render the reference appendix: one numbered R block per pinned file, in file order.

    Block ids are R01, R02, ... Raises ValueError when there is no focal span
    or a pin fails verification.
    """
    blocks = reference_blocks(focal_sites)
    if not blocks:
        raise ValueError("The reference appendix requires at least one focal span")
    return (
        "\n\n".join(
            render_numbered(load_pinned_text(root, row["source"]), f"R{index:02}", row["ranges"])
            for index, row in enumerate(blocks, start=1)
        )
        + "\n"
    )


def numbered_source_lines(source: str, *, prefix: str = "T") -> dict[str, set[int]]:
    """Read back the line numbers of every numbered block whose id starts with `prefix`.

    Blocks are separated by blank lines. Every block in `source` must carry the
    prefix, so a target section holds only T blocks and a reference section only
    R blocks. Raises ValueError on a missing, wrong, duplicated or foreign block
    id, a malformed row, or numbers that are not unique and ascending.
    """
    result: dict[str, set[int]] = {}
    for text in source.strip("\n").split("\n\n"):
        header, *rows = text.splitlines()
        match = BLOCK.fullmatch(header) if header else None
        if match is None or not match[1].startswith(prefix) or match[1] in result:
            raise ValueError("Source block identifier is missing, wrong, or ambiguous")
        parsed = [SOURCE_LINE.fullmatch(row) for row in rows]
        if not parsed or any(row is None for row in parsed):
            raise ValueError("Invalid numbered source row")
        numbers = [int(row[1]) for row in parsed]
        if sorted(set(numbers)) != numbers:
            raise ValueError("Source lines must be unique and ascending")
        result[match[1]] = set(numbers)
    return result
