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
"""

import re
from dataclasses import dataclass

RELEVANCE = re.compile(r"Reference relevant:\s*(yes|no)", re.I)
VERDICTS = re.compile(r"\b(YES|NO|UNKNOWN)\b")


@dataclass(frozen=True)
class Answer:
    """One parsed reply.

    `verdict` is "YES", "NO", "UNKNOWN" or None when none was given;
    `reference_relevant` is True, False or None; `reason` is the text after
    the verdict token, stripped; `raw` is the whole reply.
    """

    verdict: str | None
    reference_relevant: bool | None
    reason: str
    raw: str


def read_verdict(text: str) -> Answer:
    """Parse one reply by the frozen v9 rule described in the module docstring."""
    if text is None:
        return Answer(None, None, "", "")
    match = RELEVANCE.search(text)
    relevant = match.group(1).lower() == "yes" if match else None
    tail = text[match.end() :] if match else text
    found = list(VERDICTS.finditer(tail))
    if not found:
        return Answer(None, relevant, "", text)
    last = found[-1]
    return Answer(last.group(1), relevant, tail[last.end() :].strip(), text)


READERS = {"verdict": read_verdict}
