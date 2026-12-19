"""Unit tests for parsing detector answers."""

import unittest

from jsonschema import Draft202012Validator

from contract_reference_detection.detection.json_response import read_answer

SCHEMA = {
    "type": "object",
    "required": ["findings"],
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["finding_id", "line"],
                "properties": {"finding_id": {"type": "string"}, "line": {"type": "integer"}},
            },
        }
    },
}
VALIDATOR = Draft202012Validator(SCHEMA)
ANSWER = '{"findings": [{"finding_id": "F1", "line": 12}]}'


class ReadAnswerTests(unittest.TestCase):
    """Bare or fenced JSON only, schema-valid, no duplicate ids."""

    def test_bare_and_fenced_json(self):
        self.assertEqual(
            read_answer(ANSWER, VALIDATOR),
            ({"findings": [{"finding_id": "F1", "line": 12}]}, "bare_json"),
        )
        answer, wrapper = read_answer("```json\n" + ANSWER + "\n```", VALIDATOR)
        self.assertEqual((answer["findings"][0]["line"], wrapper), (12, "fenced_json"))

    def test_diagnoses(self):
        self.assertEqual(read_answer(None, VALIDATOR), (None, "empty_delivery"))
        self.assertEqual(read_answer("not json", VALIDATOR), (None, "unparseable_json"))
        self.assertEqual(
            read_answer('{"findings": [], "findings": []}', VALIDATOR), (None, "unparseable_json")
        )
        self.assertEqual(
            read_answer('{"findings": [{"finding_id": "F1", "line": NaN}]}', VALIDATOR),
            (None, "unparseable_json"),
        )
        self.assertEqual(
            read_answer('{"findings": [{"finding_id": "F1"}]}', VALIDATOR),
            (None, "bare_json_schema_invalid"),
        )
        self.assertEqual(
            read_answer(
                '{"findings": [{"finding_id": "F1", "line": 1}, {"finding_id": "F1", "line": 2}]}',
                VALIDATOR,
            ),
            (None, "duplicate_finding_ids"),
        )


if __name__ == "__main__":
    unittest.main()
