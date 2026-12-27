"""Unit tests for decoding and redacting provider responses."""

import json
import unittest

from contract_reference_detection.execution.transport import (
    found_thinking,
    parse_response,
    redact,
    redacted_evidence,
)

JSON_BODY = {
    "id": "resp_1",
    "model": "m",
    "stop_reason": "end_turn",
    "content": [{"type": "thinking", "thinking": "secret"}, {"type": "text", "text": "YES"}],
    "usage": {"output_tokens": 3},
}
SSE = (
    b'data: {"type":"message_start","message":{"id":"resp_2","model":"m",'
    b'"usage":{"input_tokens":5}}}\n'
    b'data: {"type":"content_block_delta","delta":{"type":"thinking_delta",'
    b'"thinking":"secret"}}\n'
    b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"NO"}}\n'
    b'data: {"type":"message_delta","delta":{"stop_reason":"stop"},'
    b'"usage":{"output_tokens":1}}\n'
    b'data: {"type":"message_stop"}\n'
)


class TransportTests(unittest.TestCase):
    """Both wire shapes decode; reasoning never reaches the evidence."""

    def test_json_body(self):
        parsed = parse_response(json.dumps(JSON_BODY).encode())
        self.assertEqual(
            (parsed["text"], parsed["model"], parsed["stop_reason"], parsed["complete"]),
            ("YES", "m", "end_turn", True),
        )
        self.assertEqual(parse_response(b'{"type":"error"}')["error"], "PROVIDER_ERROR")
        self.assertFalse(parse_response(b"garbage")["complete"])

    def test_sse_stream(self):
        parsed = parse_response(SSE)
        self.assertEqual(
            (parsed["text"], parsed["model"], parsed["stop_reason"], parsed["complete"]),
            ("NO", "m", "stop", True),
        )
        self.assertEqual(parsed["usage"], {"input_tokens": 5, "output_tokens": 1})

    def test_redaction_keeps_marker_drops_payload(self):
        self.assertEqual(
            redact({"type": "thinking", "thinking": "secret"}),
            {"type": "thinking", "redacted": True},
        )
        self.assertEqual(redact({"a": 1, "reasoning_content": "x", "signature": "y"}), {"a": 1})
        self.assertTrue(found_thinking(JSON_BODY))
        self.assertFalse(found_thinking({"content": [{"type": "text", "text": "x"}]}))

    def test_redacted_evidence_json_and_sse(self):
        evidence, response_id, thinking = redacted_evidence(json.dumps(JSON_BODY).encode())
        self.assertEqual((response_id, thinking), ("resp_1", True))
        self.assertNotIn(b"secret", evidence)
        evidence, response_id, thinking = redacted_evidence(SSE)
        self.assertEqual((response_id, thinking), ("resp_2", True))
        self.assertNotIn(b"secret", evidence)

    def test_two_message_identities_are_refused(self):
        with self.assertRaises(ValueError):
            redacted_evidence(SSE + b'data: {"type":"message_start","message":{"id":"resp_9"}}\n')


if __name__ == "__main__":
    unittest.main()
