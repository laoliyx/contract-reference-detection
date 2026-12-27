"""Unit tests for numbered lines and pinned loading."""

import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from contract_reference_detection.detection.render import load_pinned_text, numbered_lines

TEXT = "pragma\ncontract A {\n    function f() {}\n}\n"


class NumberedLinesTests(unittest.TestCase):
    """Rows keep the file's own line numbers and nothing else is added."""

    def test_rows_carry_original_numbers(self):
        self.assertEqual(
            numbered_lines(TEXT, 2, 3), "    2 | contract A {\n    3 |     function f() {}"
        )

    def test_bad_ranges_are_refused(self):
        for start, end in ((0, 1), (3, 2), (1, 99), (1.0, 2)):
            with self.assertRaises(ValueError):
                numbered_lines(TEXT, start, end)


class PinnedTests(unittest.TestCase):
    """References come from files whose bytes are verified."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.file = self.root / "lib.sol"
        self.file.write_bytes("\ufeffcontract B {}\n".encode("utf-8"))
        self.pin = {
            "relative_path": "lib.sol",
            "sha256": sha256(self.file.read_bytes()).hexdigest(),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_verifies_hash_and_strips_bom(self):
        self.assertEqual(load_pinned_text(self.root, self.pin), "contract B {}\n")

    def test_load_refuses_changed_bytes_and_escaping_paths(self):
        with self.assertRaises(ValueError):
            load_pinned_text(self.root, {**self.pin, "sha256": "0" * 64})
        with self.assertRaises(ValueError):
            load_pinned_text(self.root, {**self.pin, "relative_path": "../lib.sol"})


class PinValidationTests(unittest.TestCase):
    """A pin without both keys is refused before any file is read (review minor)."""

    def test_incomplete_pin_is_a_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pin in ({}, {"relative_path": "x"}, {"sha256": "0" * 64}, "not a dict"):
                with self.assertRaises(ValueError):
                    load_pinned_text(Path(tmp), pin)


if __name__ == "__main__":
    unittest.main()
