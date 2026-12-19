"""Load frozen prompt profiles: system text, answer schema and user template.

A profile is a directory under `prompts/` named after the prompt version. It is
read-only by convention: changed wording means a new directory, never an edit.
Nothing here knows profile names; callers name the one they froze.
"""

import json
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

REQUIRED = ("system.md", "output_schema.json")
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

    Only `system.md`, `output_schema.json`, `user_template.md` and
    `input_contract.md` may be read through this function. Bytes are returned
    as stored: line endings are not normalised, so a digest of the text equals
    a digest of the file.
    """
    if filename not in REQUIRED + OPTIONAL:
        raise ValueError(f"Not a prompt profile file: {filename}")
    path = profile_dir(name, root=root) / filename
    if not path.is_file():
        raise ValueError(f"Profile {name} has no {filename}")
    return path.read_bytes().decode("utf-8")


def schema_validator(name: str, *, root: Path | None = None):
    """Build the Draft 2020-12 validator for the answer schema of profile `name`.

    Raises ValueError when the schema file is not a valid schema.
    """
    schema = json.loads(prompt_text(name, "output_schema.json", root=root))
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise ValueError(f"Profile {name} has an invalid output schema: {error.message}") from error
    return Draft202012Validator(schema)
