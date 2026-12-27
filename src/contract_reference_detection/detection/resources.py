"""Load frozen prompt profiles.

A profile is a directory under `prompts/` named after the prompt version. It
holds `prompt.md` (the words, with slots written as `{name}`) and
`profile.json` (which channel the filled text goes to, which renderer and
reader to use, and the renderer's options). It is read-only by convention:
any change is a new directory. Nothing here knows profile names; callers name
the one they froze.
"""

import json
from importlib.resources import files
from pathlib import Path

REQUIRED = ("prompt.md", "profile.json")


def profile_dir(name: str, *, root: Path | None = None) -> Path:
    r"""Return the directory of profile `name` under `root` (default: the packaged prompts).

    The name may not contain `/`, `\` or `:`, may not start or end with
    whitespace or end with a dot, and must resolve to a direct child of
    `root`, so a drive-relative or whitespace name cannot escape or alias.
    Raises ValueError otherwise, or when no such directory exists.
    """
    if (
        not name.strip()
        or any(mark in name for mark in ("/", "\\", ":"))
        or name != name.strip()
        or name.endswith(".")
    ):
        raise ValueError(f"Invalid prompt profile name: {name!r}")
    if root is None:
        root = Path(str(files("contract_reference_detection.detection").joinpath("prompts")))
    base = Path(root).resolve()
    directory = (base / name).resolve()
    if directory.parent != base:
        raise ValueError(f"Invalid prompt profile name: {name!r}")
    if not directory.is_dir():
        raise ValueError(f"Unknown prompt profile: {name}")
    return directory


def profile_files(name: str, *, root: Path | None = None) -> dict[str, bytes]:
    """Return the raw bytes of every required file of profile `name`.

    Raises ValueError when a required file is missing. Bytes are returned as
    stored: line endings are not normalised, so a digest of the text equals a
    digest of the file.
    """
    directory = profile_dir(name, root=root)
    files_ = {}
    for filename in REQUIRED:
        path = directory / filename
        if not path.is_file():
            raise ValueError(f"Profile {name} has no {filename}")
        files_[filename] = path.read_bytes()
    return files_


def profile_manifest(name: str, *, root: Path | None = None) -> dict:
    """Return the parsed `profile.json` of profile `name` (ValueError when it is not an object)."""
    raw = profile_files(name, root=root)["profile.json"]
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except ValueError as error:
        raise ValueError(f"Profile {name} has an invalid profile.json: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"Profile {name}: profile.json must hold an object")
    return manifest


def prompt_text(name: str, *, root: Path | None = None) -> str:
    """Return the UTF-8 text of `prompt.md` of profile `name`."""
    return profile_files(name, root=root)["prompt.md"].decode("utf-8")
