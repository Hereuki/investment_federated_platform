"""The release fingerprint of the image, generated/release.json (generated-layout.md, 7.9), for
the audit event release.loaded that session-service writes at every start (section 6)."""

from __future__ import annotations

import os

from ifp_common import release as release_module

RELEASE_PATH = release_module.DEFAULT_PATH  # /app/generated/release.json


class ReleaseProblem(Exception):
    """The release fingerprint is missing or cannot be used. str() is a plain message."""


def load_release(path: str = RELEASE_PATH) -> dict:
    if not os.path.isfile(path):
        raise ReleaseProblem(
            f"the release fingerprint {path} is missing. The compiler writes generated/release.json and "
            "the image copies it at build time (docs/contracts/generated-layout.md, 7.1 and 7.9).")
    try:
        return release_module.load_release(path)
    except (OSError, ValueError, RecursionError):
        raise ReleaseProblem(f"the release fingerprint {path} cannot be used.") from None
