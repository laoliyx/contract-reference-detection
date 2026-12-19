"""Lexical slicing of Solidity source into declarations with original offsets.

Everything here is deterministic and depends only on the source text: no
files, no network, no model calls. Callers use these units to build detector
inputs (a function alone, or with its same-file context), to map a reported
line back to one function identity, and to find the same-contract helpers a
function names directly. Comments and string literals are recognised by the
lexer and are never treated as code.
"""

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass

TOKEN = re.compile(
    r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[a-zA-Z_$][\w$]*|\d+|[^\s]',
    re.S,
)
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*\Z")
CALLABLE_KEYWORDS = {"function", "constructor", "modifier", "fallback", "receive"}
CONTRACT_KEYWORDS = {"contract", "library", "interface"}
NAMED_DECLARATION_KEYWORDS = {"struct", "enum", "event", "error"}
UNNAMED_CALLABLES = {"constructor", "fallback", "receive"}


@dataclass(frozen=True)
class Unit:
    """One callable declaration: its label and its half-open character span.

    `symbol` is the function or modifier name; `constructor`, `fallback` and
    `receive` keep the keyword as their label. `start` and `end` are offsets
    into the original source, so `source[start:end]` is the exact declaration
    text with its comments intact.
    """

    symbol: str
    start: int
    end: int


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

    Raises ValueError when the bracket never closes.
    """
    depth = 0
    for index in range(first, len(parts)):
        value = parts[index]
        depth += (value == opening) - (value == closing)
        if depth == 0:
            return index
    raise ValueError("Unbalanced Solidity delimiter")


def declaration_units(source: str) -> list[Unit]:
    """Locate every callable declaration that has a body, in source order.

    Recognised forms are `function name(...)`, `modifier name(...)` and the
    unnamed `constructor(...)`, `fallback(...)`, `receive(...)`. Declarations
    without a body (interface stubs ending in `;`) and members with an
    initializer (ending in `=`) are skipped.

    Raises ValueError when a body's braces never close.
    """
    tokens = lexemes(source)
    groups = [item.group() for item in tokens]
    units: list[Unit] = []
    index = 0
    while index < len(tokens) - 1:
        keyword = groups[index]
        next_token = groups[index + 1]
        if keyword not in CALLABLE_KEYWORDS or (
            next_token != "(" and not IDENTIFIER.fullmatch(next_token)
        ):
            index += 1
            continue
        start = index
        paren = square = 0
        body = None
        for cursor in range(index + 1, len(tokens)):
            current = groups[cursor]
            if paren == square == 0:
                if current in (";", "=", "}"):
                    break
                if current == "{":
                    body = cursor
                    break
            paren += (current == "(") - (current == ")")
            square += (current == "[") - (current == "]")
        if body is None:
            index += 1
            continue
        depth = 0
        for cursor in range(body, len(tokens)):
            token = groups[cursor]
            depth += (token == "{") - (token == "}")
            if depth == 0:
                named = keyword in {"function", "modifier"} and next_token != "("
                units.append(
                    Unit(
                        next_token if named else keyword,
                        tokens[start].start(),
                        tokens[cursor].end(),
                    )
                )
                index = cursor + 1
                break
        else:
            raise ValueError("Unbalanced braces in a Solidity declaration body")
    return units


def contract_ranges(source: str) -> list[tuple[str, int, int]]:
    """Return (name, body_start, body_end) for each top-level contract body.

    The offsets delimit the inside of the braces, excluding the braces themselves.
    """
    tokens = lexemes(source)
    parts = [item.group() for item in tokens]
    result = []
    depth = 0
    for i, name in enumerate(parts):
        if depth == 0 and name in CONTRACT_KEYWORDS and i + 1 < len(parts):
            left = next((j for j in range(i + 2, len(parts)) if parts[j] in ("{", ";")), None)
            if left is not None and parts[left] == "{":
                right = brackets(parts, "{", "}", left)
                result.append((parts[i + 1], tokens[left].end(), tokens[right].start()))
        depth += (name == "{") - (name == "}")
    return result


def normalized_parameters(parts: list[str]) -> list[str]:
    """Reduce parameter tokens to canonical type names, dropping local names and locations.

    `uint` and `int` become `uint256` and `int256`; `memory`, `calldata`,
    `storage` and `payable` are dropped; a trailing identifier that is a
    parameter name is dropped when it follows a type.
    """
    groups: list[list[str]] = []
    part: list[str] = []
    depth = 0
    for token in parts:
        if token == "," and depth == 0:
            groups.append(part)
            part = []
            continue
        depth += (token in ("(", "[")) - (token in (")", "]"))
        part.append(token)
    if part:
        groups.append(part)
    result = []
    for group in groups:
        cleaned = [t for t in group if t not in ("memory", "calldata", "storage", "payable")]
        if len(cleaned) > 1 and IDENTIFIER.fullmatch(cleaned[-1]) and cleaned[-2] != ".":
            cleaned.pop()
        result.append("".join({"uint": "uint256", "int": "int256"}.get(t, t) for t in cleaned))
    return result


def signature(text: str, default_name: str | None = None) -> tuple[str, list[str]]:
    """Return the canonical callable name and its ordered parameter types.

    `text` is one declaration as sliced by `declaration_units`. An unnamed
    `function(...)` is labelled `fallback`. `default_name` supplies the label
    for the unnamed built-ins. Raises ValueError when `text` has no parameter
    list and no default applies.
    """
    parts = [item.group() for item in lexemes(text)]
    if "{" in parts:
        parts = parts[: parts.index("{")]
    if "(" not in parts:
        if default_name == "modifier" or (parts and parts[0] == "modifier"):
            return parts[1], []
        raise ValueError("Expected a Solidity callable signature")
    left = parts.index("(")
    right = brackets(parts, "(", ")", left)
    name = default_name or parts[left - 1]
    if name == "function":
        name = "fallback"
    return name, normalized_parameters(parts[left + 1 : right])


def functions(source: str, source_sha256: str) -> list[dict]:
    """List every callable with a stable identity and its one-based line span.

    Each row holds `identity` (source SHA-256, contract name, callable name,
    parameter types), `start` and `end` line numbers, and the character
    offsets `start_offset` and `end_offset`.
    """
    starts = line_starts(source)
    contracts = contract_ranges(source)
    rows = []
    for unit in declaration_units(source):
        code = source[unit.start : unit.end]
        default = "fallback" if unit.symbol == "function" else unit.symbol
        name, params = signature(code, default)
        contract = next((label for label, lo, hi in contracts if lo <= unit.start < hi), "")
        rows.append(
            {
                "identity": [source_sha256, contract, name, params],
                "start": bisect_right(starts, unit.start),
                "end": bisect_right(starts, unit.end - 1),
                "start_offset": unit.start,
                "end_offset": unit.end,
            }
        )
    return rows


def enclosing(rows: list[dict], line: int) -> dict | None:
    """Return the single function row whose span contains `line`, or None when ambiguous."""
    matches = [row for row in rows if row["start"] <= line <= row["end"]]
    return matches[0] if len(matches) == 1 else None


def top_members(source: str, bounds: tuple[str, int, int]) -> list[dict]:
    """Split the direct members of one contract body without descending into nested bodies.

    `bounds` is a `(name, body_start, body_end)` tuple from `contract_ranges`.
    Each row holds `name`, `contract`, and the one-based `start` and `end`
    lines of the member. Members whose leading token is `using` or `import`
    are skipped.
    """
    name, start, stop = bounds
    tokens = [item for item in lexemes(source) if start <= item.start() < stop]
    parts = [item.group() for item in tokens]
    line_offsets = line_starts(source)
    output = []
    first = 0
    while first < len(parts):
        depth = 0
        for cursor in range(first, len(parts)):
            value = parts[cursor]
            depth += (value in ("(", "[")) - (value in (")", "]"))
            if depth == 0 and value in (";", "{"):
                break
        else:
            break
        tail = brackets(parts, "{", "}", cursor) if parts[cursor] == "{" else cursor
        header = parts[first:cursor]
        leading = parts[first]
        symbol = None
        if leading in UNNAMED_CALLABLES:
            symbol = leading
        elif leading in CALLABLE_KEYWORDS | NAMED_DECLARATION_KEYWORDS and len(header) > 1:
            symbol = header[1]
        elif leading not in {"using", "import"} and header:
            before_value = header[: header.index("=")] if "=" in header else header
            symbol = before_value[-1]
        if symbol and IDENTIFIER.fullmatch(symbol):
            output.append(
                {
                    "name": symbol,
                    "contract": name,
                    "start": bisect_right(line_offsets, tokens[first].start()),
                    "end": bisect_right(line_offsets, tokens[tail].end() - 1),
                }
            )
        first = tail + 1
    return output


def direct_dependencies(
    source: str, focal_start: int, focal_end: int, source_sha256: str
) -> list[dict]:
    """Return the same-contract members that the focal function names, uniquely resolved.

    `focal_start` and `focal_end` are one-based lines identifying the focal
    function (its first line, else its last). A member counts when its name
    appears anywhere in the focal body, it is the only member with that name in
    the same contract, and it lies outside the focal span. Rows come sorted by
    start line.
    """
    indexed = functions(source, source_sha256)
    focal = enclosing(indexed, focal_start)
    if focal is None:
        focal = enclosing(indexed, focal_end)
    if focal is None:
        return []
    contract = next(
        (item for item in contract_ranges(source) if item[1] <= focal["start_offset"] < item[2]),
        None,
    )
    if contract is None:
        return []
    focal_code = source[focal["start_offset"] : focal["end_offset"]]
    symbols = {item.group() for item in lexemes(focal_code) if IDENTIFIER.fullmatch(item.group())}
    by_name: dict[str, list[dict]] = defaultdict(list)
    for member in top_members(source, contract):
        by_name[member["name"]].append(member)
    return sorted(
        (
            rows[0]
            for name, rows in by_name.items()
            if len(rows) == 1
            and name in symbols
            and (rows[0]["end"] < focal_start or rows[0]["start"] > focal_end)
        ),
        key=lambda row: (row["start"], row["end"], row["name"]),
    )


def representations(
    source: str,
    *,
    selected: Collection[Unit] | None = None,
    share_declarations: bool = False,
) -> dict[str, list[str]]:
    """Return each callable as plain text and as text with its same-file context.

    `selected` limits the output to those units. `share_declarations` emits the
    non-callable declarations (state, events, structs) only before the first
    unit instead of before every one. The `with_context` text for a unit is
    the declarations, then the unit, then every same-file callable it calls by
    name. Output is in source order.
    """
    units = declaration_units(source)
    if not units:
        return {"function": [], "with_context": []}
    bodies = [source[unit.start : unit.end] for unit in units]
    by_symbol: dict[str, list[str]] = defaultdict(list)
    for unit, code in zip(units, bodies):
        by_symbol[unit.symbol].append(code)
    gaps, previous = [], 0
    for unit in units:
        gaps.append(source[previous : unit.start])
        previous = unit.end
    gaps.append(source[previous:])
    declarations = "\n".join(part.strip() for part in gaps if part.strip())

    function_texts: list[str] = []
    contexts: list[str] = []
    for unit, code in zip(units, bodies):
        if selected is not None and unit not in selected:
            continue
        tokens = [item.group() for item in lexemes(code)]
        called = {a for a, b in zip(tokens, tokens[1:]) if b == "("}
        direct = [
            helper
            for name, helpers in by_symbol.items()
            if name in called
            for helper in helpers
            if helper != code
        ]
        prefix = () if share_declarations and function_texts else (declarations,)
        function_texts.append(code)
        contexts.append("\n\n".join((*prefix, code, *direct)))
    return {"function": function_texts, "with_context": contexts}
