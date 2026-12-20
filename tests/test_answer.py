"""Unit tests for the verdict reader."""

import unittest

from contract_reference_detection.detection.answer import read_verdict

PLAIN = "Reference relevant: yes\nYES\nThe balance is updated after the transfer."
TRICKY = "Reference relevant: No\nThe code may look like YES but the answer is NO"


class VerdictTests(unittest.TestCase):
    """First relevance line, last uppercase verdict after it."""

    def test_plain_answer(self):
        answer = read_verdict(PLAIN)
        self.assertEqual(answer.reference_relevant, True)
        self.assertEqual(answer.verdict, "YES")
        self.assertEqual(answer.reason, "The balance is updated after the transfer.")

    def test_relevance_ignores_case_and_verdict_is_the_last_one(self):
        answer = read_verdict(TRICKY)
        self.assertEqual((answer.reference_relevant, answer.verdict), (False, "NO"))

    def test_missing_pieces(self):
        self.assertEqual(read_verdict("YES\nfine").verdict, "YES")
        self.assertIsNone(read_verdict("Reference relevant: yes").verdict)
        self.assertIsNone(read_verdict("").verdict)
        self.assertEqual(read_verdict("Reference relevant: yes\nUNKNOWN").verdict, "UNKNOWN")
