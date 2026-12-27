"""Unit tests for canonical JSON and digests."""

import unittest

from contract_reference_detection.hashing import canonical, digest


class HashingTests(unittest.TestCase):
    """Hashes depend on the value, not on key order, spacing or machine."""

    def test_canonical_is_sorted_compact_utf8_bytes(self):
        self.assertEqual(canonical({"b": 1, "a": [1, 2]}), b'{"a":[1,2],"b":1}')
        self.assertEqual(canonical({"x": "é"}), '{"x":"é"}'.encode("utf-8"))

    def test_digest_is_order_independent(self):
        self.assertEqual(digest({"a": 1, "b": "é"}), digest({"b": "é", "a": 1}))
        self.assertEqual(len(digest({})), 64)

    def test_digest_changes_when_the_value_changes(self):
        self.assertNotEqual(digest({"a": 1}), digest({"a": 2}))

    def test_non_finite_numbers_are_refused(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                digest({"x": bad})


class TypeErrorTests(unittest.TestCase):
    """Values JSON cannot encode are refused by type (review minor)."""

    def test_unencodable_value_raises_type_error(self):
        with self.assertRaises(TypeError):
            canonical({"a": object()})
