"""Parse a detector answer from model text while keeping every scoring-relevant field.

Only two shapes are accepted: bare JSON, or JSON inside one fenced block. The
answer must satisfy the profile's schema and must not repeat a finding id.
"""

import json
import re

FENCE = re.compile(r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\Z", re.S)


def unique_members(pairs):
    """Build a dict from JSON members, raising ValueError on a duplicate key at any level."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    """Reject NaN and infinity, which JSON does not allow."""
    raise ValueError(f"Invalid JSON constant: {value}")


def read_answer(text, validator):
    """Return `(answer, wrapper)` or `(None, diagnosis)` for one model reply.

    `wrapper` is `fenced_json` or `bare_json`. A diagnosis is one of
    `empty_delivery`, `unparseable_json`, `<wrapper>_schema_invalid`, or
    `duplicate_finding_ids`.
    """
    if text is None:
        return None, "empty_delivery"
    document = text.strip()
    fenced = FENCE.fullmatch(document)
    wrapper = "fenced_json" if fenced else "bare_json"
    try:
        answer = json.loads(
            fenced[1] if fenced else document,
            object_pairs_hook=unique_members,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        return None, "unparseable_json"
    if not validator.is_valid(answer):
        return None, f"{wrapper}_schema_invalid"
    identifiers = [row["finding_id"] for row in answer["findings"]]
    if len(set(identifiers)) != len(identifiers):
        return None, "duplicate_finding_ids"
    return answer, wrapper
