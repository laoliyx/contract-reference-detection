"""Unit tests for numbered blocks, pinned loading and reading blocks back."""

import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from contract_reference_detection.detection.render import (
    load_pinned_text,
    numbered_source_lines,
    reference_blocks,
    render_numbered,
    render_reference,
)

TEXT = "pragma\ncontract A {\n    function f() {}\n}\n"


class RenderTests(unittest.TestCase):
    """Rendering keeps the file's line numbers and refuses bad intervals."""

    def test_render_keeps_original_line_numbers(self):
        self.assertEqual(
            render_numbered(TEXT, "T1", [(2, 3)]),
            "block_id=T1\n    2 | contract A {\n    3 |     function f() {}",
        )

    def test_render_rejects_bad_intervals(self):
        for ranges in ([(0, 1)], [(3, 2)], [(2, 3), (3, 4)], [(1, 99)], []):
            with self.assertRaises(ValueError):
                render_numbered(TEXT, "T1", ranges)

    def test_read_back_recovers_block_ids_and_lines_per_section(self):
        target = render_numbered(TEXT, "T1", [(2, 3)])
        reference = render_numbered(TEXT, "R1", [(1, 1)])
        self.assertEqual(numbered_source_lines(target, prefix="T"), {"T1": {2, 3}})
        self.assertEqual(numbered_source_lines(reference, prefix="R"), {"R1": {1}})

    def test_read_back_refuses_a_section_that_mixes_prefixes(self):
        with self.assertRaises(ValueError):
            numbered_source_lines(
                render_numbered(TEXT, "T1", [(2, 3)])
                + "\n\n"
                + render_numbered(TEXT, "R1", [(1, 1)])
            )

    def test_read_back_rejects_duplicates_descents_and_bad_rows(self):
        block = render_numbered(TEXT, "T1", [(2, 3)])
        for bad in (
            block + "\n\n" + block,
            "block_id=T1\n    3 | a\n    2 | b",
            "block_id=T1\nx",
            "block_id=X1\n    1 | a",
        ):
            with self.assertRaises(ValueError):
                numbered_source_lines(bad)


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

    def test_blocks_merge_overlaps_and_refuse_two_versions(self):
        sites = [
            {"source": self.pin, "start": 3, "end": 5},
            {"source": self.pin, "start": 4, "end": 8},
        ]
        self.assertEqual(reference_blocks(sites)[0]["ranges"], [(3, 8)])
        other = {**self.pin, "sha256": "1" * 64}
        with self.assertRaises(ValueError):
            reference_blocks(sites + [{"source": other, "start": 1, "end": 1}])

    def test_render_reference_numbers_blocks_in_order(self):
        sites = [{"source": self.pin, "start": 1, "end": 1}]
        out = render_reference(self.root, sites)
        self.assertTrue(out.startswith("block_id=R01\n"))
        self.assertTrue(out.endswith("\n"))
        with self.assertRaises(ValueError):
            render_reference(self.root, [])


if __name__ == "__main__":
    unittest.main()
