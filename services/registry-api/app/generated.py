"""The generated files of the image that are not there yet (generated-layout.md, 7.1).

The image ifp/registry-api holds generated/policy/data.json, generated/contracts/ and
generated/release.json. Today only the policy data exists in the repository; the compiler
branch makes the others. The Dockerfile copies each of them when it exists.

registry-api reads one of them: release.json, for the audit event release.loaded that must be
written before the first request is served (api/registry-api.md, section 6). It is read here,
in one function, which fails with a message that names the file.
"""

from __future__ import annotations

import os

from ifp_common import release as release_module

RELEASE_PATH = release_module.DEFAULT_PATH  # /app/generated/release.json


class GeneratedFileProblem(Exception):
    """A generated file of the image is missing or cannot be used. str() is a plain message."""

    def __init__(self, message: str, *, missing: bool):
        super().__init__(message)
        self.missing = missing


def load_release(path: str = RELEASE_PATH) -> dict:
    """The release fingerprint of the image (generated-layout.md, 7.9)."""
    if not os.path.isfile(path):
        raise GeneratedFileProblem(
            f"The release fingerprint {path} is missing. The compiler writes generated/release.json "
            "and the image copies it at build time (docs/contracts/generated-layout.md, 7.1 and 7.9). "
            "Without it the audit event release.loaded cannot be written, and registry-api serves "
            "no /v1/ route.",
            missing=True,
        )
    try:
        return release_module.load_release(path)
    except (OSError, ValueError, RecursionError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeDecodeError) else ""
        raise GeneratedFileProblem(
            f"The release fingerprint {path} cannot be used"
            + (f": {reason}" if reason.startswith(path) else ": it is not a release fingerprint.")
            + " registry-api serves no /v1/ route.",
            missing=False,
        ) from None
