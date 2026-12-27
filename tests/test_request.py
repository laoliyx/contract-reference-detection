"""Unit tests for request assembly on a synthetic profile."""

import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from contract_reference_detection.detection.layout import CodeItem
from contract_reference_detection.detection.request import build, fill_template

PROMPT = (
    "Audit <target>.\n<target>\n{target}\n</target>\n\n<reference>\n{reference}\n</reference>\n"
)
ITEM = CodeItem("function", "withdraw", "Vault.sol", 12, 12, "    function withdraw() {}")
PLAIN = {"channel": "user", "layout": "numbered", "options": {"labels": False}, "answer": "verdict"}
BAD_CHANNEL = {"channel": "sms", "layout": "numbered", "answer": "verdict"}


class FillTests(unittest.TestCase):
    """One pass, exact slot match, code braces untouched."""

    def test_fills_once_and_never_rescans_code(self):
        inserted = "{y} { z}"
        self.assertEqual(fill_template("A {x} B", {"x": inserted}), "A {y} { z} B")
        self.assertEqual(fill_template("A {x}", {"x": "curly } here"}), "A curly } here")

    def test_slot_mismatch_is_an_error_both_ways(self):
        with self.assertRaises(ValueError):
            fill_template("{a} {b}", {"a": "1"})
        with self.assertRaises(ValueError):
            fill_template("{a}", {"a": "1", "b": "2"})

    def test_braces_that_are_not_placeholders_are_left_alone(self):
        self.assertEqual(fill_template('{"findings": []} {a}', {"a": "x"}), '{"findings": []} x')


class BuildTests(unittest.TestCase):
    """The profile decides everything about how to ask."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.make_profile("p_plain", PLAIN)
        self.make_profile("p_bad", BAD_CHANNEL)

    def tearDown(self):
        self.tmp.cleanup()

    def make_profile(self, name, manifest):
        directory = self.root / name
        directory.mkdir()
        (directory / "prompt.md").write_bytes(PROMPT.encode("utf-8"))
        (directory / "profile.json").write_bytes(json.dumps(manifest).encode("utf-8"))

    def test_build_renders_slots_and_records_digests(self):
        request = build("p_plain", {"target": [ITEM], "reference": []}, root=self.root)
        self.assertIn("   12 |     function withdraw() {}", request.text)
        self.assertIn("<reference>\n\n</reference>", request.text)
        self.assertEqual(
            (request.channel, request.layout, request.answer), ("user", "numbered", "verdict")
        )
        self.assertEqual(request.files["prompt.md"], sha256(PROMPT.encode("utf-8")).hexdigest())

    def test_slot_mismatch_and_unknown_names_are_refused(self):
        with self.assertRaises(ValueError):
            build("p_plain", {"target": [ITEM]}, root=self.root)
        with self.assertRaises(ValueError):
            build("p_bad", {"target": [ITEM], "reference": []}, root=self.root)


class OptionAndSlotValidationTests(unittest.TestCase):
    """Renderer options and slots are validated; nothing is coerced (review minor)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "p").mkdir()
        (self.root / "p" / "prompt.md").write_bytes(b"Audit {target}.")
        self.manifest = self.root / "p" / "profile.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write_manifest(self, manifest):
        """Write profile.json for the synthetic profile."""
        self.manifest.write_bytes(json.dumps(manifest).encode("utf-8"))

    def test_unknown_or_mistyped_options_are_refused(self):
        for options in ({"labels": "false"}, {"labels": 1}, {"label": True}, {"labels": "NaN"}):
            self.write_manifest(
                {"channel": "user", "layout": "numbered", "options": options, "answer": "verdict"}
            )
            with self.assertRaises(ValueError):
                build("p", {"target": [ITEM]}, root=self.root)
        self.write_manifest(
            {
                "channel": "user",
                "layout": "numbered",
                "options": {"labels": True},
                "answer": "verdict",
            }
        )
        self.assertIn("[function withdraw", build("p", {"target": [ITEM]}, root=self.root).text)

    def test_a_slot_that_is_not_a_list_of_items_names_the_slot(self):
        self.write_manifest({"channel": "user", "layout": "numbered", "answer": "verdict"})
        with self.assertRaisesRegex(ValueError, "target"):
            build("p", {"target": "not a list"}, root=self.root)
        with self.assertRaisesRegex(ValueError, "target"):
            build("p", {"target": ["not an item"]}, root=self.root)


if __name__ == "__main__":
    unittest.main()
