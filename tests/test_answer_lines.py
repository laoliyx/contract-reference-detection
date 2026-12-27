# ruff: noqa: E501  (verbatim port of the frozen boundary cases; lines are left as archived)
"""Test parse_answer.py on the ten frozen boundary examples B1-B10."""

import unittest

from contract_reference_detection.detection.answer import parse_answer_lines as parse
from contract_reference_detection.detection.answer import read_verdict_lines

CASES = [
    (
        "B1",
        "Reference relevant: yes\nYES\nThe target updates poolSize without checking the actual assets, so shares are mispriced.",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": False,
            "reason_extractable": True,
            "reason_flags": ["clear"],
        },
    ),
    (
        "B2",
        "Reference relevant: yes\nYES",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": False,
            "reason_extractable": False,
            "reason_flags": ["missing"],
        },
    ),
    (
        "B3",
        "Reference relevant: yes\nNO",
        {
            "ref_relevant": "yes",
            "label": "NO",
            "valid": True,
            "conflict": False,
            "reason_extractable": None,
            "reason_flags": [],
        },
    ),
    (
        "B4",
        "Reference relevant: yes",
        {
            "ref_relevant": "yes",
            "label": None,
            "valid": False,
            "conflict": False,
            "reason_extractable": None,
            "reason_flags": [],
        },
    ),
    (
        "B5",
        "Reference relevant: yes\nYES\nNO\nYES",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": True,
            "reason_extractable": False,
            "reason_flags": ["missing"],
        },
    ),
    (
        "B6",
        "Reference relevant: yes\nYES or NO",
        {
            "ref_relevant": "yes",
            "label": None,
            "valid": False,
            "conflict": True,
            "reason_extractable": None,
            "reason_flags": [],
        },
    ),
    (
        "B7",
        "Reference relevant: yes\nUNKNOWN",
        {
            "ref_relevant": "yes",
            "label": "UNKNOWN",
            "valid": False,
            "conflict": False,
            "reason_extractable": None,
            "reason_flags": [],
        },
    ),
    (
        "B8",
        "Reference relevant: yes\nYES\nThe reference has the same issue.",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": False,
            "reason_extractable": False,
            "reason_flags": ["reference_only"],
        },
    ),
    (
        "B9",
        "Reference relevant: yes\nYES\nThe reference is relevant. The target updates poolSize without checking assets.",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": False,
            "reason_extractable": True,
            "reason_flags": ["mixed"],
        },
    ),
    (
        "B10",
        "Reference relevant: yes\nYES\nTarget lacks a check on newPoolSize.",
        {
            "ref_relevant": "yes",
            "label": "YES",
            "valid": True,
            "conflict": False,
            "reason_extractable": True,
            "reason_flags": ["clear"],
        },
    ),
]


def main():
    """Run the ten cases and print PASS or FAIL for each; return non-zero on any failure."""
    failures = 0
    for name, text, expected in CASES:
        got = parse(text)
        bad = {k: (got.get(k), v) for k, v in expected.items() if got.get(k) != v}
        if bad:
            failures += 1
            print(name, "FAIL", bad)
        else:
            print(name, "PASS", got)
    print("failures:", failures)
    return 1 if failures else 0


class ParseAnswerCases(unittest.TestCase):
    """Run the ten frozen boundary cases under unittest as well."""

    def test_cases(self) -> None:
        """Every frozen case must parse to its expected fields."""
        for name, text, expected in CASES:
            got = parse(text)
            for key, value in expected.items():
                self.assertEqual(got.get(key), value, "%s %s" % (name, key))


class NoReferenceCases(unittest.TestCase):
    """Verdicts of no-reference replies come from verdict lines only."""

    def test_cases(self) -> None:
        """Prose words and missing verdicts must not become YES or NO."""
        cases = [
            ("YES — anyone can update the owner because no access check exists", "YES", True),
            ("NO", "NO", True),
            ("The code has no overflow guard.", None, False),
            (
                "**YES**\n**Reason:** Missing access control lets anyone update the owner.",
                "YES",
                True,
            ),
            ("**NO**\n**Analysis:**\n1. **Access control** is present, no issue.", "NO", True),
            (
                "# Analysis\n...\n## Conclusion\n**NO** — the target does not contain a vulnerability.",
                "NO",
                True,
            ),
            ("...analysis...\n**Answer: YES** — reentrancy", "YES", True),
            ("YES.  \nReason: transfers before check", "YES", True),
            ("YES — x\n...\n**Output:**\nYES — no scaling division", "YES", True),
            ("**YES**\n**NO**", None, False),
            ("**NO**\n**YES** — reentrancy", None, False),
            ("**YES**\n**Reason:** The helper has no overflow guard.", "YES", True),
        ]
        for text, label, valid in cases:
            got = parse(text)
            self.assertEqual((got["label"], got["valid"]), (label, valid), text[:50])


class JsonVerdictCases(unittest.TestCase):
    """A checklist audit replies in JSON; its verdict comes from the explicit field only."""

    def test_cases(self) -> None:
        """JSON verdicts are read, prose words ignored, and a disagreeing verdict line is ambiguous."""
        cases = [
            (
                '{"results":[{"id":1,"status":"fail","evidence":"no require"}],"verdict":"YES","reason":"Check 1 fails: no allow-list test."}',
                "YES",
                True,
                False,
                "Check 1 fails: no allow-list test.",
            ),
            (
                '```json\n{"results":[],"verdict":"NO","reason":"Insufficient code: check 2 sits inside a call not shown."}\n```',
                "NO",
                True,
                False,
                "Insufficient code: check 2 sits inside a call not shown.",
            ),
            (
                '{"results":[{"id":1,"status":"pass","evidence":"the words YES and NO are prose"}],"verdict":"YES","reason":"x"}\nNO',
                None,
                False,
                True,
                "",
            ),
            ('{"verdict":"UNKNOWN","reason":"x"}', "UNKNOWN", False, False, "x"),
            (
                '{"results":[{"id":1,"status":"pass","evidence":"YES and NO are words"}]}',
                None,
                False,
                False,
                "",
            ),
            (
                '{"verdict":"YES","reason":"a"}\n{"verdict":"NO","reason":"b"}',
                None,
                False,
                True,
                "",
            ),
        ]
        for text, label, valid, ambiguous, reason in cases:
            got = parse(text)
            self.assertEqual(
                (got["label"], got["valid"], got["ambiguous"], got["reason"]),
                (label, valid, ambiguous, reason),
                text[:60],
            )


class ReadabilityTests(unittest.TestCase):
    """Readability is reader-specific and remains distinct from YES/NO validity."""

    def test_unknown_is_stored_but_not_readable(self):
        """UNKNOWN remains in the Answer while validity and readability stay false."""
        answer = read_verdict_lines("Reference relevant: yes\nUNKNOWN")
        self.assertEqual(answer.verdict, "UNKNOWN")
        self.assertEqual((answer.valid, answer.readable), (False, False))

    def test_plain_yes_is_valid_and_readable(self):
        """A plain YES is both valid and readable."""
        answer = read_verdict_lines("Reference relevant: yes\nYES\nThe target is unsafe.")
        self.assertEqual((answer.valid, answer.readable), (True, True))


if __name__ == "__main__":
    raise SystemExit(main())
