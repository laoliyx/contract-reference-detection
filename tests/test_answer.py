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
        self.assertTrue(answer.valid and answer.readable)

    def test_relevance_ignores_case_and_verdict_is_the_last_one(self):
        answer = read_verdict(TRICKY)
        self.assertEqual((answer.reference_relevant, answer.verdict), (False, "NO"))

    def test_missing_pieces(self):
        self.assertEqual(read_verdict("YES\nfine").verdict, "YES")
        self.assertIsNone(read_verdict("Reference relevant: yes").verdict)
        self.assertIsNone(read_verdict("").verdict)
        unknown = read_verdict("Reference relevant: yes\nUNKNOWN")
        self.assertEqual(unknown.verdict, "UNKNOWN")
        self.assertEqual((unknown.valid, unknown.readable), (False, True))
        self.assertFalse(read_verdict("Reference relevant: yes").readable)


class FrozenEdgeCasesTests(unittest.TestCase):
    """The frozen v9 rule's accepted edge cases, pinned so a change is deliberate."""

    def test_a_word_starting_with_no_reads_as_no(self):
        answer = read_verdict("Reference relevant: nonsense\nNO")
        self.assertEqual((answer.reference_relevant, answer.verdict), (False, "NO"))

    def test_whitespace_may_cross_a_newline_and_swallow_the_verdict(self):
        answer = read_verdict("Reference relevant:\nYES")
        self.assertEqual((answer.reference_relevant, answer.verdict), (True, None))

    def test_the_last_verdict_token_wins(self):
        self.assertEqual(read_verdict("YES or NO").verdict, "NO")
