"""Render source lines with their original numbers, and load reference files pinned by SHA-256.

A rendered line keeps the file's own number (`   57 | code`), so a reader can
match it back to the file. Nothing else is added: no block ids, no headers.
References come from files pinned by SHA-256; a changed byte is refused,
never rendered.
"""

from hashlib import sha256
from pathlib import Path


def rows(lines: list[str], start: int) -> str:
    """Return `lines` as `   57 | code` rows, the first row numbered `start`."""
    return "\n".join(
        f"{number:>5} | {line}"
        for number, line in zip(range(start, start + len(lines)), lines, strict=True)
    )


def numbered_lines(text: str, start: int, end: int) -> str:
    """Return lines `start` to `end` of `text` (one-based, inclusive), each as `   57 | <line>`.

    The numbers are the file's own line numbers. Raises ValueError when the
    range is not a non-empty interval of integers inside the file.
    """
    lines = text.splitlines()
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        raise ValueError("Line range must be a non-empty interval inside the file")
    return rows(lines[start - 1 : end], start)


def load_pinned_text(root: Path, pin: dict) -> str:
    """Read one UTF-8 file under `root` and verify its bytes against `pin`.

    `pin` holds `relative_path` and `sha256`. Raises ValueError when a key is
    missing, the path escapes `root`, the file is missing, or the bytes no
    longer match the pin.
    Decodes with `utf-8-sig`, so a leading BOM never reaches a prompt.
    """
    if not isinstance(pin, dict) or "relative_path" not in pin or "sha256" not in pin:
        raise ValueError("A pin needs relative_path and sha256")
    root = Path(root).resolve()
    path = (root / pin["relative_path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Pinned source path lies outside the root or is missing")
    data = path.read_bytes()
    if sha256(data).hexdigest() != pin["sha256"]:
        raise ValueError("Pinned source bytes changed")
    return data.decode("utf-8-sig")
