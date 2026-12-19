"""Smoke tests: the package imports and exposes a version. No research data needed."""

import unittest

import contract_reference_detection


class PackageTests(unittest.TestCase):
    """Checks that need nothing but an installed package."""

    def test_version_has_three_parts(self):
        parts = contract_reference_detection.__version__.split(".")
        self.assertEqual(len(parts), 3)

    def test_module_docstring_present(self):
        self.assertTrue(contract_reference_detection.__doc__)


if __name__ == "__main__":
    unittest.main()
