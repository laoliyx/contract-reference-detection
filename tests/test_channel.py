"""Unit tests for loading a registered channel adapter from a file."""

import sys
import tempfile
import unittest
from pathlib import Path

from contract_reference_detection.execution.channel import load_registered_adapter

ADAPTER_LINES = [
    "from transport_helper import LABEL",
    "from contract_reference_detection.execution.delivery import Delivery",
    "",
    "",
    "class Adapter:",
    "    def generate(self, body):",
    '        return Delivery("m", "r1", "end_turn", True, True, LABEL + "YES", {}), b"", {}',
    "",
]
HELPER = 'LABEL = "Reference relevant: yes\\n"\n'


class ChannelTests(unittest.TestCase):
    """The adapter is loaded by path, with its sibling modules importable; no connection is made."""

    def test_loads_adapter_and_its_sibling_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "adapter.py").write_text("\n".join(ADAPTER_LINES), encoding="utf-8")
            (root / "transport_helper.py").write_text(HELPER, encoding="utf-8")
            before = list(sys.path)
            namespace = load_registered_adapter(root / "adapter.py")
            self.assertEqual(sys.path, before)
            delivery, _, _ = namespace["Adapter"]().generate({})
        self.assertEqual(delivery.text, "Reference relevant: yes\nYES")


if __name__ == "__main__":
    unittest.main()
