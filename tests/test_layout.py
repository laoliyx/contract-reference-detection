"""Unit tests for code item rendering and composition."""

import unittest

from contract_reference_detection.detection.layout import CodeItem, compose, numbered

ITEM = CodeItem("function", "withdraw", "Vault.sol", 12, 13, "    function withdraw() {\n    }")
LABEL = "[function withdraw | file Vault.sol | lines 12-13]\n   12 |"


class LayoutTests(unittest.TestCase):
    """Rows carry the file's line numbers; labels are optional; counts must agree."""

    def test_rows_without_labels(self):
        self.assertEqual(numbered(ITEM), "   12 |     function withdraw() {\n   13 |     }")

    def test_optional_label_line(self):
        self.assertTrue(numbered(ITEM, labels=True).startswith(LABEL))

    def test_line_count_must_match_the_declared_span(self):
        with self.assertRaises(ValueError):
            numbered(CodeItem("function", "x", "Vault.sol", 12, 14, "a\nb"))

    def test_compose_separates_blocks_with_a_blank_line(self):
        self.assertEqual(compose(["a", "b"]), "a\n\nb")
        self.assertEqual(compose([]), "")
