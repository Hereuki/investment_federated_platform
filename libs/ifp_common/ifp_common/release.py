"""The release fingerprint an image was built with (generated-layout.md, 7.9).

Every service reads it at start and reports it with AuditClient.release_loaded().
"""

from __future__ import annotations

import json

DEFAULT_PATH = "/app/generated/release.json"
_REQUIRED = ("release", "ontology_version", "compiler_version", "parts", "contract_versions")


def load_release(path: str = DEFAULT_PATH) -> dict:
    """Read generated/release.json. Raises ValueError if it is not a release fingerprint."""
    with open(path, "rb") as handle:
        document = json.loads(handle.read().decode("utf-8"))
    if not isinstance(document, dict) or any(name not in document for name in _REQUIRED):
        raise ValueError(f"{path} is not a release fingerprint: it needs " + ", ".join(_REQUIRED))
    if not isinstance(document["release"], str) or not document["release"].startswith("sha256:"):
        raise ValueError(f'{path}: "release" is "sha256:" + 64 hex characters')
    return document
