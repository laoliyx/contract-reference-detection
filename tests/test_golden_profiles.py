"""Every packaged profile renders its pinned golden case to the pinned digest.

A profile opts in by holding `golden.json`: a synthetic case (`slots` as lists
of code items) and the SHA-256 of the text that `build` must produce. Changing
a prompt, a renderer or the assembly changes that digest, and this test fails
until the change is made a new profile or a new registered renderer name.
"""

import json
import tempfile
import unittest
from hashlib import sha256
from importlib.resources import files
from pathlib import Path

from contract_reference_detection.detection.layout import CodeItem
from contract_reference_detection.detection.request import build

PACKAGE_PROMPTS = files("contract_reference_detection.detection").joinpath("prompts")


def packaged_profiles() -> list[Path]:
    """Return every profile directory shipped in the package (none until frozen ones move in)."""
    base = Path(str(PACKAGE_PROMPTS))
    return sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


def items(rows: list[dict]) -> list[CodeItem]:
    """Turn the JSON rows of a golden case into CodeItems."""
    return [
        CodeItem(r["kind"], r["name"], r["file"], r["start"], r["end"], r["code"]) for r in rows
    ]


def slots_of(case: dict) -> dict:
    """Turn a golden case into the slot mapping build() expects."""
    return {name: items(rows) for name, rows in case["slots"].items()}


def digest(text: str) -> str:
    """Return the SHA-256 of a rendered text, the digest golden.json pins."""
    return sha256(text.encode("utf-8")).hexdigest()


class GoldenProfileTests(unittest.TestCase):
    """Pinned digests for packaged profiles, and a self-check of the mechanism."""

    def test_packaged_profiles_match_their_golden_digest(self):
        if not packaged_profiles():
            self.skipTest("no packaged prompt profiles yet; frozen profiles arrive with step 11")
        for directory in packaged_profiles():
            golden_path = directory / "golden.json"
            if not golden_path.is_file():
                continue
            golden = json.loads(golden_path.read_text(encoding="utf-8"))
            request = build(directory.name, slots_of(golden))
            self.assertEqual(digest(request.text), golden["sha256"], directory.name)

    def test_mechanism_catches_a_changed_prompt(self):
        row = {
            "kind": "function",
            "name": "f",
            "file": "A.sol",
            "start": 1,
            "end": 1,
            "code": "function f() {}",
        }
        case = {"slots": {"target": [row]}}
        manifest = b'{"channel": "user", "layout": "numbered", "answer": "verdict"}'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / "p"
            profile.mkdir()
            (profile / "prompt.md").write_bytes(b"Audit {target}.")
            (profile / "profile.json").write_bytes(manifest)
            pinned = digest(build("p", slots_of(case), root=root).text)
            (profile / "prompt.md").write_bytes(b"Audit {target} carefully.")
            changed = digest(build("p", slots_of(case), root=root).text)
            self.assertNotEqual(changed, pinned)


if __name__ == "__main__":
    unittest.main()
