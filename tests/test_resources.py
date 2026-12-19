"""Unit tests for loading prompt profiles from a directory."""

import tempfile
import unittest
from pathlib import Path

from contract_reference_detection.detection.resources import (
    profile_dir,
    prompt_text,
    schema_validator,
)

SCHEMA = (
    '{"type": "object", "required": ["findings"], "properties": {"findings": {"type": "array"}}}'
)


class ProfileTests(unittest.TestCase):
    """Profiles are directories; only known files are read; nothing is hard-coded."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "p1").mkdir()
        (self.root / "p1" / "system.md").write_bytes("You audit.\n".encode("utf-8"))
        (self.root / "p1" / "output_schema.json").write_bytes(SCHEMA.encode("utf-8"))
        (self.root / "broken").mkdir()
        (self.root / "broken" / "system.md").write_bytes(b"x")
        (self.root / "broken" / "output_schema.json").write_bytes(b'{"type": 42}')

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_known_files_and_refuses_unknown_ones(self):
        self.assertEqual(prompt_text("p1", "system.md", root=self.root), "You audit.\n")
        with self.assertRaises(ValueError):
            prompt_text("p1", "README.md", root=self.root)
        with self.assertRaises(ValueError):
            prompt_text("p1", "user_template.md", root=self.root)

    def test_refuses_bad_names_and_missing_profiles(self):
        for name in ("", "../p1", "a/b", "nope"):
            with self.assertRaises(ValueError):
                profile_dir(name, root=self.root)
        self.assertEqual(profile_dir("p1", root=self.root), self.root / "p1")

    def test_validator_accepts_valid_answers_and_rejects_invalid_schemas(self):
        validator = schema_validator("p1", root=self.root)
        self.assertTrue(validator.is_valid({"findings": []}))
        self.assertFalse(validator.is_valid({"findings": "x"}))
        with self.assertRaises(ValueError):
            schema_validator("broken", root=self.root)


if __name__ == "__main__":
    unittest.main()
