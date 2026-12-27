"""Canonical JSON bytes and their SHA-256: the one hashing rule for every frozen artifact.

Requests, prompts, answers and receipts are hashed through `digest`, so two
programs on two machines agree on the hash as long as they agree on the value.
The encoding is fixed: keys sorted, no whitespace, UTF-8, non-finite numbers refused.
"""

import hashlib
import json


def canonical(value) -> bytes:
    """Return the canonical JSON encoding of `value` as UTF-8 bytes.

    Keys are sorted and no whitespace is emitted; non-ASCII characters stay as
    they are. Raises ValueError for NaN or infinity, which have no stable JSON
    form and must never reach a hash, and TypeError for a value JSON cannot
    encode or whose keys do not sort together.
    """
    text = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return text.encode("utf-8")


def digest(value) -> str:
    """Return the SHA-256 hex digest of `canonical(value)`."""
    return hashlib.sha256(canonical(value)).hexdigest()
