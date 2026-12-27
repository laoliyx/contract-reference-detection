"""Assemble one detector request from a frozen profile and the code items chosen for a case.

The profile decides everything about how to ask: the words, the channel, the
renderer and its options, the answer reader. The caller decides what to ask
about: which code items fill which slot. Assembly is single-pass and strict,
so code can never be mistaken for a placeholder and a mismatched slot is an
error, never a silently empty one.
"""

import inspect
import json
import re
from dataclasses import dataclass
from hashlib import sha256

from .answer import READERS
from .layout import RENDERERS, CodeItem, compose
from .resources import profile_files

PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
CHANNELS = ("system", "user")


@dataclass(frozen=True)
class Request:
    """One filled prompt plus the facts needed to archive it.

    `text` is the filled prompt; `channel` is where it goes; `files` maps each
    profile file name to the SHA-256 of the bytes that were read.
    """

    text: str
    channel: str
    profile: str
    layout: str
    answer: str
    files: dict[str, str]


def fill_template(template: str, slots: dict[str, str]) -> str:
    """Fill every `{name}` placeholder of `template` from `slots`, in one pass.

    Placeholders and slots must correspond exactly; a placeholder without a
    slot or a slot without a placeholder raises ValueError. Inserted text is
    never rescanned, so braces inside code stay untouched. Braces not followed
    by a lowercase name are left as they are.
    """
    wanted = set(PLACEHOLDER.findall(template))
    given = set(slots)
    if wanted != given:
        raise ValueError(
            f"Template slots {sorted(wanted)} do not match provided slots {sorted(given)}"
        )
    return PLACEHOLDER.sub(lambda match: slots[match.group(1)], template)


def build(profile: str, slots: dict[str, list[CodeItem]], *, root=None) -> Request:
    """Render every slot with the profile's renderer, fill the prompt, record file digests.

    The profile files are read once; the digests describe the same bytes the
    manifest and the prompt came from. Every slot must be a list of CodeItem;
    a slot that is not raises ValueError naming it. `options` must be an object
    whose keys the renderer accepts and whose values have the types the
    renderer declares; anything else raises ValueError. Raises ValueError when
    the profile names an unknown layout, channel or answer reader, or when the
    template and slots disagree.
    """
    files = profile_files(profile, root=root)
    manifest = _manifest_from(profile, files["profile.json"])
    layout = manifest.get("layout")
    channel = manifest.get("channel")
    answer = manifest.get("answer")
    options = manifest.get("options", {})
    if layout not in RENDERERS:
        raise ValueError(f"Profile {profile} names unknown layout {layout!r}")
    if channel not in CHANNELS:
        raise ValueError(f"Profile {profile} names unknown channel {channel!r}")
    if answer not in READERS:
        raise ValueError(f"Profile {profile} names unknown answer reader {answer!r}")
    if not isinstance(options, dict):
        raise ValueError(f"Profile {profile}: options must be an object")
    renderer = RENDERERS[layout]
    _check_options(profile, renderer, options)
    rendered = {}
    for name, items in slots.items():
        if not isinstance(items, list) or not all(isinstance(item, CodeItem) for item in items):
            raise ValueError(f"Slot {name!r} must be a list of CodeItem")
        rendered[name] = compose(renderer(item, **options) for item in items)
    text = fill_template(files["prompt.md"].decode("utf-8"), rendered)
    return Request(
        text=text,
        channel=channel,
        profile=profile,
        layout=layout,
        answer=answer,
        files={name: sha256(data).hexdigest() for name, data in files.items()},
    )


def _manifest_from(profile: str, raw: bytes) -> dict:
    """Parse the profile.json bytes; raise ValueError when they are not a JSON object."""
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except ValueError as error:
        raise ValueError(f"Profile {profile} has an invalid profile.json: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"Profile {profile}: profile.json must hold an object")
    return manifest


def _check_options(profile: str, renderer, options: dict) -> None:
    """Raise ValueError when an option is unknown or has the wrong type for `renderer`.

    A parameter without an annotation accepts any value; an annotated one
    accepts only values of that type (bool is checked exactly, since an int is
    not a bool).
    """
    accepted = inspect.signature(renderer).parameters
    for key, value in options.items():
        if key not in accepted or key in {"item"}:
            raise ValueError(
                f"Profile {profile}: renderer {renderer.__name__} takes no option {key!r}"
            )
        expected = accepted[key].annotation
        if expected is inspect.Parameter.empty:
            continue
        if not isinstance(value, expected) or (expected is bool and type(value) is not bool):
            wanted = getattr(expected, "__name__", expected)
            raise ValueError(f"Profile {profile}: option {key!r} must be {wanted}")
