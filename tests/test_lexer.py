"""Unit tests for the Solidity tokenizer."""

import unittest

from contract_reference_detection.lexer import (
    brackets,
    lexemes,
    line_starts,
    normalized_tokens,
)


class LexerTests(unittest.TestCase):
    """Tokens, comments, strings and offsets."""

    def test_comments_are_dropped_and_offsets_kept(self):
        tokens = lexemes("  ab // line\n/* block */ cd")
        self.assertEqual([t.group() for t in tokens], ["ab", "cd"])
        self.assertEqual(tokens[0].start(), 2)

    def test_string_literal_is_one_token(self):
        self.assertEqual(
            [t.group() for t in lexemes('x = "function fake() {";')][1:3],
            ["=", '"function fake() {"'],
        )

    def test_normalized_tokens_is_hashable(self):
        self.assertEqual(normalized_tokens("a // c\nb"), ("a", "b"))

    def test_line_starts_are_one_based_offsets(self):
        self.assertEqual(line_starts("a\nbb\n"), [0, 2, 5])

    def test_brackets_finds_closing_and_rejects_unbalanced(self):
        self.assertEqual(brackets(["(", "a", ")"], "(", ")", 0), 2)
        with self.assertRaises(ValueError):
            brackets(["(", "a"], "(", ")", 0)


class BracketPreconditionTests(unittest.TestCase):
    """`brackets` must be given the opening bracket (review minor)."""

    def test_a_wrong_start_is_refused(self):
        for first in (1, 9, -1):
            with self.assertRaises(ValueError):
                brackets(["(", ")"], "(", ")", first)


if __name__ == "__main__":
    unittest.main()
