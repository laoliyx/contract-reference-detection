"""Decode provider responses and strip reasoning payloads from archived evidence.

Two wire shapes are understood: one JSON object, or a server-sent event stream
whose `data:` lines carry JSON events. Reasoning content is never written to a
report; only the fact that it was present is kept.
"""

import json

from ..hashing import canonical


class UnknownEvidence(ValueError):
    """Raised when evidence bytes are neither a JSON object nor an SSE `data:` stream."""


REASONING = {
    "thinking",
    "redacted_thinking",
    "thinking_delta",
    "signature_delta",
    "reasoning",
    "reasoning_text",
}
REMOVED_FIELDS = {"reasoning_content", "thinking", "signature", "reasoning_details"} | REASONING


def parse_response(raw: bytes) -> dict:
    """Return text, usage, model, stop reason and completeness from JSON or SSE bytes.

    An error event yields `error: "PROVIDER_ERROR"`. Anything that is neither
    shape yields empty text and `complete: False`.
    """
    text = raw.decode("utf-8-sig")
    try:
        obj = json.loads(text)
        if obj.get("type") == "error":
            return {"text": "", "error": "PROVIDER_ERROR", "usage": {}}
        return {
            "text": "".join(
                b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text"
            ),
            "usage": obj.get("usage", {}),
            "model": obj.get("model"),
            "stop_reason": obj.get("stop_reason"),
            "complete": bool(obj.get("stop_reason")),
        }
    except (ValueError, AttributeError):
        pass
    output: list[str] = []
    usage: dict = {}
    model = stop = None
    complete = False
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "error":
            return {"text": "".join(output), "error": "PROVIDER_ERROR", "usage": usage}
        if kind == "message_start":
            message = event.get("message", {})
            model = message.get("model")
            usage.update(message.get("usage", {}))
        elif kind == "content_block_delta" and event.get("delta", {}).get("type") == "text_delta":
            output.append(event["delta"].get("text", ""))
        elif kind == "message_delta":
            usage.update(event.get("usage", {}))
            stop = event.get("delta", {}).get("stop_reason", stop)
        elif kind == "message_stop":
            complete = True
    return {
        "text": "".join(output),
        "usage": usage,
        "model": model,
        "stop_reason": stop,
        "complete": complete,
    }


def redact(value):
    """Remove reasoning payloads recursively, keeping a marker where a block was."""
    if isinstance(value, list):
        return [redact(item) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("type") in REASONING:
        return {"type": value["type"], "redacted": True}
    return {name: redact(item) for name, item in value.items() if name not in REMOVED_FIELDS}


def found_thinking(value) -> bool:
    """Return True when a reasoning block or field is present anywhere in `value`."""
    if isinstance(value, list):
        return any(found_thinking(item) for item in value)
    return isinstance(value, dict) and (
        value.get("type") in REASONING
        or any(bool(value.get(field)) for field in REMOVED_FIELDS)
        or any(found_thinking(item) for item in value.values())
    )


def redacted_evidence(raw: bytes) -> tuple[bytes, str | None, bool]:
    """Return `(redacted evidence bytes, response id, thinking seen)` for JSON or SSE bytes.

    A leading UTF-8 BOM is removed first. Raises UnknownEvidence (a ValueError)
    when the bytes are neither shape, ValueError when a JSON body or an event
    is not an object or one stream carries two message identities. An SSE
    stream whose events were all reasoning yields empty bytes, not an error.
    """
    raw = raw.removeprefix(b"\xef\xbb\xbf")
    if not raw.lstrip().startswith(b"{") and not any(
        line.startswith(b"data:") for line in raw.splitlines()
    ):
        raise UnknownEvidence("Evidence is neither a JSON object nor an SSE stream")
    if raw.lstrip().startswith(b"{"):
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Provider response is not an object")
        return canonical(redact(value)), value.get("id"), found_thinking(value)
    events: list[bytes] = []
    response_id = None
    thinking = False
    for line in raw.splitlines():
        if not line.startswith(b"data:"):
            continue
        event_data = line[5:].strip()
        if event_data in (b"", b"[DONE]"):
            continue
        event = json.loads(event_data)
        if not isinstance(event, dict):
            raise ValueError("Provider event is not an object")
        if event.get("type") == "message_start":
            current = event.get("message", {}).get("id")
            if response_id and current != response_id:
                raise ValueError("Provider response contains multiple message identities")
            response_id = current
        thinking = thinking or found_thinking(event)
        if event.get("delta", {}).get("type") in {"thinking_delta", "signature_delta"}:
            continue
        events.append(b"data: " + canonical(redact(event)) + b"\n")
    return b"".join(events), response_id, thinking
