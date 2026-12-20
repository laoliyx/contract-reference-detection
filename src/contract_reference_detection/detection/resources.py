"""Load frozen prompt profiles.

A profile is a directory under `prompts/` named after the prompt version. It
holds `system.md`; it may also carry `user_template.md` or `input_contract.md`
when its layout needs them. It is read-only by convention: changed wording
means a new directory, never an edit. Nothing here knows profile names;
callers name the one they froze.
"""

from importlib.resources import files
from pathlib import Path

REQUIRED = ("system.md",)
OPTIONAL = ("user_template.md", "input_contract.md")


def profile_dir(name: str, *, root: Path | None = None) -> Path:
    """Return the directory of profile `name` under `root` (default: the packaged prompts).

    Raises ValueError when the name is empty or contains a path separator, or
    when no such directory exists.
    """
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"Invalid prompt profile name: {name!r}")
    if root is None:
        root = Path(str(files("contract_reference_detection.detection").joinpath("prompts")))
    directory = Path(root) / name
    if not directory.is_dir():
        raise ValueError(f"Unknown prompt profile: {name}")
    return directory


def prompt_text(name: str, filename: str, *, root: Path | None = None) -> str:
    """Read one text file of profile `name` as UTF-8. Raises ValueError when it is missing.

    Only `system.md`, `user_template.md` and `input_contract.md` may be read
    through this function. Bytes are returned as stored: line endings are not
    normalised, so a digest of the text equals a digest of the file.
    """
    if filename not in REQUIRED + OPTIONAL:
        raise ValueError(f"Not a prompt profile file: {filename}")
    path = profile_dir(name, root=root) / filename
    if not path.is_file():
        raise ValueError(f"Profile {name} has no {filename}")
    return path.read_bytes().decode("utf-8")
