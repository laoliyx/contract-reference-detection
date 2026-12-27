"""Tokenizer for Solidity source: comments dropped, strings kept whole, offsets kept.

Everything downstream (declaration slicing, lexical similarity, line mapping)
starts from these tokens, so the tokenizer lives on its own with no dependency
on any of them.
"""

import re

TOKEN = re.compile(
    r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[a-zA-Z_$][\w$]*|\d+|[^\s]',
    re.S,
)
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*\Z")


def lexemes(source: str) -> list[re.Match[str]]:
    """Return token matches outside comments, keeping each token's source offsets.

    Line and block comments are dropped. String literals stay as single tokens
    so their contents are never mistaken for code.
    """
    return [m for m in TOKEN.finditer(source) if not m.group().startswith(("//", "/*"))]


def normalized_tokens(text: str) -> tuple[str, ...]:
    """Return the token texts of `text` with comments removed, as a hashable tuple."""
    return tuple(value for value in TOKEN.findall(text) if not value.startswith(("//", "/*")))


def line_starts(source: str) -> list[int]:
    """Return the character offset at which each one-based line begins."""
    return [0, *(item.end() for item in re.finditer("\n", source))]


def brackets(parts: list[str], opening: str, closing: str, first: int) -> int:
    """Return the index in `parts` that closes the bracket opened at `first`.

    `parts[first]` must be the opening bracket. Raises ValueError when it is
    not, or when the bracket never closes.
    """
    if not 0 <= first < len(parts) or parts[first] != opening:
        raise ValueError("first must index the opening bracket")
    depth = 0
    for index in range(first, len(parts)):
        value = parts[index]
        depth += (value == opening) - (value == closing)
        if depth == 0:
            return index
    raise ValueError("Unbalanced Solidity delimiter")
