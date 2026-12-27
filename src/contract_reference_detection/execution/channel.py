"""The channel contract and the loader for the registered adapter.

The repository never contains provider code or credentials. A channel adapter
is a module in the research workspace, registered there by path; it exposes a
class whose `generate` sends one request body and returns the delivery, the raw
evidence bytes and provider metadata.
"""

import runpy
import sys
from pathlib import Path
from typing import Protocol

from .delivery import Delivery


class Channel(Protocol):
    """What the runner needs from an adapter instance."""

    def generate(self, body: dict) -> tuple[Delivery, bytes, dict]:
        """Send one request body; return (delivery, evidence bytes, metadata)."""
        ...


def load_registered_adapter(channel_file: Path) -> dict:
    """Run the adapter module at `channel_file` and return its namespace (no connection is opened).

    The adapter's own directory is put on `sys.path` for the duration of the
    load so its sibling transport module imports normally; `sys.path` is then
    restored as a whole, whatever the adapter did to it.
    """
    saved = list(sys.path)
    sys.path.insert(0, str(channel_file.parent))
    try:
        return runpy.run_path(str(channel_file))
    finally:
        sys.path[:] = saved
