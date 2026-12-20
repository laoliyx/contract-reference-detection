"""Unit tests for loading prompt profiles from a directory."""

import tempfile
import unittest
from pathlib import Path

from contract_reference_detection.detection.resources import profile_dir, prompt_text


class ProfileTests(unittest.TestCase):
    """Profiles are directories holding system.md; optional files are read only when present."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "p1").mkdir()
        (self.root / "p1" / "system.md").write_bytes("You audit.\n".encode("utf-8"))
        (self.root / "p2").mkdir()
        (self.root / "p2" / "system.md").write_bytes(b"x")
        (self.root / "p2" / "user_template.md").write_bytes(b"Target:\n$target_source\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_system_and_optional_files_only_when_present(self):
        self.assertEqual(prompt_text("p1", "system.md", root=self.root), "You audit.\n")
        self.assertEqual(
            prompt_text("p2", "user_template.md", root=self.root), "Target:\n$target_source\n"
        )
        with self.assertRaises(ValueError):
            prompt_text("p1", "user_template.md", root=self.root)

    def test_refuses_files_outside_the_contract_and_bad_names(self):
        for name in ("p1",):
            with self.assertRaises(ValueError):
                prompt_text(name, "README.md", root=self.root)
            with self.assertRaises(ValueError):
                prompt_text(name, "notes.txt", root=self.root)
        for name in ("", "../p1", "a/b", "nope"):
            with self.assertRaises(ValueError):
                profile_dir(name, root=self.root)
        self.assertEqual(profile_dir("p1", root=self.root), self.root / "p1")


if __name__ == "__main__":
    unittest.main()
