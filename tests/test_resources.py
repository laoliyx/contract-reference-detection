"""Unit tests for loading prompt profiles from a directory."""

import tempfile
import unittest
from pathlib import Path

from contract_reference_detection.detection.resources import (
    profile_dir,
    profile_files,
    profile_manifest,
    prompt_text,
)

MANIFEST = b'{"channel": "user", "layout": "numbered", "answer": "verdict"}'


class ProfileTests(unittest.TestCase):
    """A profile is a directory with prompt.md and profile.json; names are not known in advance."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "p1").mkdir()
        (self.root / "p1" / "prompt.md").write_bytes(b"You audit.\n")
        (self.root / "p1" / "profile.json").write_bytes(MANIFEST)
        (self.root / "broken").mkdir()
        (self.root / "broken" / "prompt.md").write_bytes(b"x")
        (self.root / "broken" / "profile.json").write_bytes(b"[]")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_files_and_manifest(self):
        self.assertEqual(prompt_text("p1", root=self.root), "You audit.\n")
        self.assertEqual(set(profile_files("p1", root=self.root)), {"prompt.md", "profile.json"})
        self.assertEqual(profile_manifest("p1", root=self.root)["layout"], "numbered")

    def test_refuses_incomplete_or_invalid_profiles_and_bad_names(self):
        with self.assertRaises(ValueError):
            profile_files("nope", root=self.root)
        with self.assertRaises(ValueError):
            profile_manifest("broken", root=self.root)
        for name in ("", "../p1", "a/b", "C:foo", "a\\b"):
            with self.assertRaises(ValueError):
                profile_dir(name, root=self.root)
        self.assertEqual(profile_dir("p1", root=self.root), self.root / "p1")


if __name__ == "__main__":
    unittest.main()


class NameShapeTests(unittest.TestCase):
    """Whitespace, trailing-dot and root-aliasing names are refused."""

    def test_refuses_whitespace_dot_and_aliased_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (" ", " .", "...", "p1.", "p1 ", " p1"):
                with self.assertRaises(ValueError):
                    profile_dir(name, root=root)
