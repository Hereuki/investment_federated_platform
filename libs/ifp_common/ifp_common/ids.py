"""Platform identifiers (tokens.md, section 8.3; README.md, sections 4.1 and 4.2).

A platform id is "<prefix>_" followed by 32 lower-case hex characters (128 random bits).
A request id is 32 lower-case hex characters with no prefix.
"""

from __future__ import annotations

import re
import secrets

_PREFIX = re.compile(r"^[a-z][a-z0-9]*$")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")


def new_id(prefix: str) -> str:
    """A new random id, for example new_id("ses") -> "ses_9a1b...e8f9"."""
    if not _PREFIX.fullmatch(prefix):
        raise ValueError("an id prefix is lower-case letters and digits, starting with a letter")
    return f"{prefix}_{secrets.token_hex(16)}"


def is_id(value: str, prefix: str) -> bool:
    """True if value is a well-formed id with exactly this prefix."""
    if not isinstance(value, str):
        return False
    head, sep, tail = value.rpartition("_")
    return sep == "_" and head == prefix and _HEX32.fullmatch(tail) is not None


def new_request_id() -> str:
    """A new value for the header X-IFP-Request-Id."""
    return secrets.token_hex(16)


def is_request_id(value: object) -> bool:
    """True if value is a well-formed request id."""
    return isinstance(value, str) and _HEX32.fullmatch(value) is not None
