"""Unit tests for the finish-line check, run against a temporary tree."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check", ROOT / "check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class CheckTests(unittest.TestCase):
    """Each check reads the tracked-file list from a fake `git ls-files`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.tracked = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, name):
        """Run one check with ROOT patched and ls-files answered from `self.tracked`."""
        original_root, original_git = check.ROOT, check.run_git

        def fake_git(*args):
            """Answer only `ls-files -z`; anything else is an error in the test."""
            if args == ("ls-files", "-z"):
                return "".join(name + "\0" for name in self.tracked)
            raise AssertionError(args)

        check.ROOT, check.run_git = self.root, fake_git
        try:
            return getattr(check, name)()
        finally:
            check.ROOT, check.run_git = original_root, original_git

    def test_large_files(self):
        (self.root / "big.bin").write_bytes(b"x" * (600 * 1024))
        (self.root / "small.txt").write_bytes(b"x")
        self.tracked = ["big.bin", "small.txt"]
        self.assertEqual(len(self.run_check("check_large_files")), 1)
        self.tracked = ["small.txt"]
        self.assertEqual(self.run_check("check_large_files"), [])

    def test_secrets_by_name_and_by_content(self):
        files = {
            "id_rsa": b"x",
            "notes.md": b"sk-" + b"a" * 24,
            "clean.py": b"x = 1\n",
            "docs/credentials.json": b"{}",
        }
        for name, data in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.tracked = list(files)
        findings = self.run_check("check_secrets")
        self.assertEqual(len(findings), 3)
        self.assertTrue(any("id_rsa" in line and "name" in line for line in findings))
        self.assertTrue(any("notes.md" in line and "key-like" in line for line in findings))

    def test_profiles_absent_then_incomplete_then_complete(self):
        prompts = self.root / "src" / "contract_reference_detection" / "detection" / "prompts"
        original = check.PROFILE_DIR
        check.PROFILE_DIR = prompts
        try:
            self.assertEqual(len(self.run_check("check_profiles_present")), 1)
            self.assertEqual(self.run_check("check_profiles"), [])
            prompts.mkdir(parents=True)
            self.assertEqual(self.run_check("check_profiles_present"), [])
            self.assertEqual(
                self.run_check("check_profiles"), ["prompts directory holds no profile"]
            )
            (prompts / "p1").mkdir()
            self.assertEqual(
                self.run_check("check_profiles"),
                ["profile 'p1' is missing: prompt.md, profile.json, README.md"],
            )
            for name in check.PROFILE_FILES:
                (prompts / "p1" / name).write_bytes(b"x")
            self.assertEqual(self.run_check("check_profiles"), [])
        finally:
            check.PROFILE_DIR = original


if __name__ == "__main__":
    unittest.main()


class SecretRuleShapeTests(unittest.TestCase):
    """The name rule targets real secret files, not any file mentioning secrets."""

    def test_ordinary_names_pass_and_key_files_fail(self):
        ordinary = ("tests/test_secrets.py", "docs/secret-handling.md", "lexer.py")
        for name in ordinary:
            self.assertIsNone(check.SECRET_NAME.search(name), name)
        key_files = (
            "id_ed25519",
            "prod.env",
            ".envrc",
            "server.pem",
            "creds.ppk",
            "store.jks",
            "secrets.yaml",
            "src/secrets.py",
        )
        for name in key_files:
            self.assertIsNotNone(check.SECRET_NAME.search(name), name)

    def test_modern_key_prefixes_are_caught(self):
        keys = (
            "sk-proj-" + "a" * 24,
            "sk-ant-" + "b" * 24,
            "AIza" + "c" * 32,
            "glpat-" + "d" * 22,
            "gho_" + "e" * 32,
            "eyJ"
            + "abcdeFGHIJ."
            + "eyJklmnoPQRST."
            + "sig-nature_x",  # built at run time: the source holds no key
        )
        for text in keys:
            self.assertIsNotNone(check.SECRET_TEXT.search(text), text)
        self.assertIsNone(check.SECRET_TEXT.search("the tokeniser tokenises tokens"))
