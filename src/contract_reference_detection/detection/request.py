"""Assemble one detector request from a frozen profile and the code items chosen for a case.

The profile decides everything about how to ask: the words, the channel, the
renderer and its options, the answer reader. The caller decides what to ask
about: which code items fill which slot. Assembly is single-pass and strict,
so code can never be mistaken for a placeholder and a mismatched slot is an
error, never a silently empty one.
"""

import re
from dataclasses import dataclass
from hashlib import sha256

from .answer import READERS
from .layout import RENDERERS, CodeItem, compose
from .resources import profile_files, profile_manifest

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

    Raises ValueError when the profile names an unknown layout, renderer
    option or answer reader, or when the template and slots disagree.
    """
    manifest = profile_manifest(profile, root=root)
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
    rendered = {
        name: compose(renderer(item, **options) for item in items) for name, items in slots.items()
    }
    files = profile_files(profile, root=root)
    text = fill_template(files["prompt.md"].decode("utf-8"), rendered)
    return Request(
        text=text,
        channel=channel,
        profile=profile,
        layout=layout,
        answer=answer,
        files={name: sha256(data).hexdigest() for name, data in files.items()},
    )
