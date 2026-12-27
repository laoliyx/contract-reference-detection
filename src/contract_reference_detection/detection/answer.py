"""Read the model's answer. Readers are registered by name; a profile names one in `profile.json`.

The verdict reader follows the frozen v9 rule exactly as the archived batch
scripts applied it: the first `Reference relevant:` followed by optional
whitespace and `yes` or `no` (any case, no word boundary) sets relevance,
and the verdict is the last uppercase YES, NO or UNKNOWN token after that
match, or in the whole text when there is no match. Consequences that the
frozen rule accepts and this reader preserves: a word starting with `no`
reads as `no`; whitespace may run across a newline; a reply that says both
YES and NO yields the last one. A stricter reader would be a new registered
name, never an edit of this one.

The verdict_lines reader applies the later frozen line-and-JSON rules. Its
UNKNOWN reply is retained for tallying but is not a readable YES or NO for the
delivery gate. `Answer.valid` and `Answer.readable` are deliberately separate:
the old verdict reader treats every parsed verdict as readable, including
UNKNOWN, while validity always means YES or NO.
"""

import json
import re
from dataclasses import dataclass

RELEVANCE = re.compile(r"Reference relevant:\s*(yes|no)", re.I)
VERDICTS = re.compile(r"\b(YES|NO|UNKNOWN)\b")


@dataclass(frozen=True)
class Answer:
    """One parsed reply, in the shape every reader fills.

    `verdict` is "YES", "NO", "UNKNOWN" or None; `valid` is True only for YES
    or NO; `readable` is True when the producing reader accepts the reply as
    readable under its own rule; `reference_relevant` is True, False or None;
    `reason` is the text
    after the verdict; `raw` is the whole reply; `ambiguous` and `conflict`
    mark self-contradicting replies; `reason_extractable` and `reason_flags`
    say whether a YES carries a reason about the target (`clear`, `mixed`,
    `reference_only`, `missing`); `reader` names the reader that produced it.
    """

    verdict: str | None
    reference_relevant: bool | None
    reason: str
    raw: str
    valid: bool = False
    readable: bool = False
    ambiguous: bool = False
    conflict: bool = False
    reason_extractable: bool | None = None
    reason_flags: tuple[str, ...] = ()
    reader: str = "verdict"


def read_verdict(text: str) -> Answer:
    """Parse `text` by the frozen v9 rule and return its fields without I/O.

    Every non-None verdict is readable, including UNKNOWN. Only YES and NO are
    valid for tallying. The function reads no files and changes no external
    state; malformed replies produce an invalid Answer rather than a
    domain-specific exception.
    """
    if text is None:
        return Answer(None, None, "", "")
    match = RELEVANCE.search(text)
    relevant = match.group(1).lower() == "yes" if match else None
    tail = text[match.end() :] if match else text
    found = list(VERDICTS.finditer(tail))
    if not found:
        return Answer(None, relevant, "", text)
    last = found[-1]
    verdict = last.group(1)
    reason = tail[last.end() :].strip()
    return Answer(
        verdict,
        relevant,
        reason,
        text,
        valid=verdict in ("YES", "NO"),
        readable=True,
    )


# ---- Frozen line and JSON rules, ported verbatim from the previous repository's
# ---- pairs_run/parse_answer.py at commit c36b870. Only long lines were wrapped and
# ---- one regex was given a name; behaviour and dictionary shape are unchanged.


REL_RE = re.compile(r"Reference relevant:\s*(yes|no)", re.I)
VERDICT_LINE_RE = re.compile(r"^\s*[*_`\s]*(YES|NO|UNKNOWN)\b[:.\s]*", re.I | re.M)
VERDICT_END_RE = re.compile(r"\b(YES|NO|UNKNOWN)\b[*_`]*\s*[.!?]?\s*$", re.I | re.M)
VERDICT_TOKEN_RE = re.compile(r"\b(YES|NO|UNKNOWN)\b", re.I)


def _last_verdict_match(tail):
    """Return the last verdict-at-line-edge match in tail, or None when there is none."""
    matches = list(VERDICT_LINE_RE.finditer(tail)) + list(VERDICT_END_RE.finditer(tail))
    if not matches:
        return None
    matches.sort(key=lambda m: (m.start(), m.end()))
    return matches[-1]


def _line_at(text, position):
    """Return the full line containing position, without the trailing newline."""
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    return text[start : end if end >= 0 else len(text)]


def _clean_reason(text):
    """Strip leading Markdown emphasis, bullets and an optional Reason label from a reason."""
    cleaned = text.strip()
    cleaned = re.sub(r"^(?:[*_`#>]+\s*)+", "", cleaned)
    cleaned = re.sub(r"^(?:[:\-–—]+\s*)+", "", cleaned)
    label = r"^(?:Reason|Analysis|Explanation|Vulnerability|Issue)\s*[:\-—]?\s*"
    cleaned = re.sub(label, "", cleaned, flags=re.I)
    cleaned = re.sub(r"^(?:[*_`#>]+\s*)+", "", cleaned)
    cleaned = re.sub(r"^(?:[:\-–—]+\s*)+", "", cleaned)
    return cleaned.strip()


def _split_sentences(text):
    """Split reason text into sentences on ., !, ? or newlines; return non-empty stripped items."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


# A no-reference verdict line: optional Markdown or a label such as "Answer"/"Verdict"/
# "Conclusion", then YES, NO or UNKNOWN as a whole word, then the end of the line, a
# dash/colon, or the start of the reason. The word must not be part of prose.
SECOND_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(YES|NO|UNKNOWN)(?![A-Za-z0-9_])"
    r"[ \t]*(?:[*_`#]*[ \t]*(?:[:\-–—.!?]|[\r\n]|$))",
    re.I,
)
NOREF_STANDALONE_RE = re.compile(r"(?<![A-Za-z0-9_])(YES|NO|UNKNOWN)(?![A-Za-z0-9_])", re.I)
NOREF_LINE_RE = re.compile(
    r"^[ \t>]*(?:[*_#]+[ \t]*)*"
    r"(?:(?:final\s+)?(?:answer|verdict|conclusion|output|result)\s*[:\-–—]?[ \t]*)?"
    r"(?:[*_#]+[ \t])*"
    r"(YES|NO|UNKNOWN)(?![A-Za-z0-9_])(?=[ \t]*(?:[*_`#]*[ \t]*(?:[:\-–—.!?]|[\r\n]|$)))",
    re.I | re.M,
)
# A structured reply (a checklist audit) carries its verdict in an explicit JSON field.
# Only this key is read; YES/NO inside evidence or reason strings are never verdicts.
JSON_VERDICT_RE = re.compile(r'"verdict"\s*:\s*"(YES|NO|UNKNOWN)"', re.I)
JSON_REASON_RE = re.compile(r'"reason"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _json_verdict(text: str) -> tuple[set[str], str]:
    """Return a reply's distinct JSON verdict values and its decoded JSON reason ("" if absent)."""
    verdicts = {m.group(1).upper() for m in JSON_VERDICT_RE.finditer(text)}
    reason = ""
    m = JSON_REASON_RE.search(text)
    if m:
        try:
            reason = json.loads('"' + m.group(1) + '"')
        except json.JSONDecodeError:
            reason = m.group(1)
    return verdicts, reason


def _parse_no_reference(text: str) -> dict:
    """Parse a reply that has no "Reference relevant" line (a no-reference prompt).

    The verdict comes from verdict lines only; YES/NO words inside prose ("no access
    check") are never verdicts. The last verdict line wins. A verdict line that holds
    both YES and NO is ambiguous and invalid. No verdict line means invalid.
    A JSON reply is read from its explicit "verdict" field; when a verdict line and the
    JSON field disagree, the reply is ambiguous and invalid.
    """
    matches = list(NOREF_LINE_RE.finditer(text))
    verdict = None
    reason = ""
    ambiguous = False
    if matches:
        match = matches[-1]
        # a reply whose verdict lines disagree (a YES line and a NO line) is ambiguous
        tokens = {m.group(1).upper() for m in matches}
        if len(tokens) > 1:
            ambiguous = True
            matches = []
    if matches:
        match = matches[-1]
        line_end = text.find("\n", match.end())
        line_rest = text[match.end() : line_end if line_end >= 0 else len(text)]
        # "YES" then "NO" on the same line (e.g. "YES ... **NO**") is a self-contradicting
        # answer; a lone other token in the reason text is ignored.
        second = re.search(SECOND_TOKEN_RE, line_rest)
        if second and second.group(1).upper() != match.group(1).upper():
            ambiguous = True
        else:
            verdict = match.group(1).upper()
            after = text[match.end() :]
            if not line_rest.strip(" \t*_`#"):
                after = text[line_end + 1 :] if line_end >= 0 else ""
            else:
                # keep the same-line reason; the rest of the reply after the line is dropped
                after = line_rest
            reason = _clean_reason(after)
    json_verdicts, json_reason = _json_verdict(text)
    if len(json_verdicts) > 1:
        ambiguous = True
        verdict, reason = None, ""
    elif json_verdicts:
        json_only = next(iter(json_verdicts))
        if verdict is None and not ambiguous:
            verdict, reason = json_only, _clean_reason(json_reason)
        elif verdict is not None and verdict != json_only:
            ambiguous = True
            verdict, reason = None, ""
    valid = verdict in ("YES", "NO")
    flags = []
    extractable = None
    if valid and verdict == "YES":
        if not reason:
            extractable = False
            flags.append("missing")
        else:
            extractable = True
            flags.append("clear")
    return {
        "ref_relevant": None,
        "label": verdict,
        "valid": valid,
        "conflict": False,
        "ambiguous": ambiguous,
        "reason": reason,
        "reason_extractable": extractable,
        "reason_flags": flags,
    }


def _parse(text: str) -> dict:
    """Parse `text` and return the frozen line-and-JSON result dictionary.

    With a "Reference relevant:" line the frozen v9.1 rules apply unchanged. Without it the
    reply answers a no-reference prompt and _parse_no_reference reads the verdict from
    verdict lines only, or from the explicit "verdict" field of a JSON reply. The parser
    does not judge semantic correctness or perform I/O. The result holds `ref_relevant`,
    `label`, `valid`, `conflict`, `ambiguous`, `reason`, `reason_extractable`, and
    `reason_flags`; malformed replies use these fields rather than parser exceptions.
    """
    if "Reference relevant:" not in (text or ""):
        return _parse_no_reference(text or "")
    rel_match = REL_RE.search(text or "")
    rel = rel_match.group(1).lower() if rel_match else None
    tail = text[rel_match.end() :] if rel_match else (text or "")

    match = _last_verdict_match(tail)
    verdict = None
    reason = ""
    conflict = False
    ambiguous = False
    if match:
        line = _line_at(tail, match.start())
        tokens = [t.upper() for t in VERDICT_TOKEN_RE.findall(line)]
        verdict = match.group(1).upper()
        if "YES" in tokens and "NO" in tokens:
            ambiguous = True
            verdict = None
        else:
            reason = _clean_reason(tail[match.end() :])
    if not match:
        tokens_all = VERDICT_TOKEN_RE.findall(tail)
        verdict = tokens_all[-1].upper() if tokens_all else None
        if verdict:
            last = list(VERDICT_TOKEN_RE.finditer(tail))[-1]
            reason = _clean_reason(tail[last.end() :])

    all_tokens = [t.upper() for t in VERDICT_TOKEN_RE.findall(tail)]
    if "YES" in all_tokens and "NO" in all_tokens:
        conflict = True
    valid = verdict in ("YES", "NO")

    flags = []
    extractable = None
    if valid and verdict == "YES":
        if not reason:
            extractable = False
            flags.append("missing")
        else:
            sentences = _split_sentences(reason)
            non_reference = [s for s in sentences if "reference" not in s.lower()]
            if non_reference:
                extractable = True
                flags.append("mixed" if len(non_reference) < len(sentences) else "clear")
            else:
                extractable = False
                flags.append("reference_only")

    return {
        "ref_relevant": rel,
        "label": verdict,
        "valid": valid,
        "conflict": conflict,
        "ambiguous": ambiguous,
        "reason": reason,
        "reason_extractable": extractable,
        "reason_flags": flags,
    }


def parse_answer_lines(text: str) -> dict:
    """Parse `text` with the frozen line-and-JSON rules and return a dictionary.

    `text` is the complete model reply. The returned fields are `ref_relevant`,
    `label`, `valid`, `conflict`, `ambiguous`, `reason`, `reason_extractable`, and
    `reason_flags`. The function performs no I/O and raises no domain-specific
    parsing error; invalid or ambiguous replies are represented in those fields.
    """
    return _parse(text)


def read_verdict_lines(text: str) -> Answer:
    """Parse `text` with the frozen line-and-JSON rules and return an Answer.

    UNKNOWN is retained with `valid=False` and `readable=False`; only YES and NO
    are readable and valid. The function performs no I/O and raises no
    domain-specific parsing error.
    """
    parsed = parse_answer_lines(text or "")
    relevant = {"yes": True, "no": False}.get(parsed["ref_relevant"])
    return Answer(
        verdict=parsed["label"],
        reference_relevant=relevant,
        reason=parsed["reason"],
        raw=text or "",
        valid=parsed["valid"],
        readable=parsed["valid"],
        ambiguous=parsed["ambiguous"],
        conflict=parsed["conflict"],
        reason_extractable=parsed["reason_extractable"],
        reason_flags=tuple(parsed["reason_flags"]),
        reader="verdict_lines",
    )


READERS = {"verdict": read_verdict, "verdict_lines": read_verdict_lines}
