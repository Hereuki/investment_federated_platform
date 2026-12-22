"""Which key files a cell has. Source: docs/contracts/tokens.md, sections 1.3 and 1.4.

Paths are relative to the keys volume (mounted at /keys in this job).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

# Who has a signing key (tokens.md, section 1.3): one identity = one key pair. The list is one
# generated file, deploy/compose/identities.json, written by tools/render_compose.py from
# topology.yaml and systems/. It is copied into this image and into ifp/volumes-init, so the
# job that makes the folders and the job that fills them always agree (api/jobs.md).
IDENTITIES_FILE = "/app/identities.json"
SYSTEM_PREFIX = "sys-"
_NAME = re.compile(r"^[a-z][a-z0-9-]*$")


def load_identities(path: str = IDENTITIES_FILE) -> tuple[str, ...]:
    """The identities of the generated file. Raises ValueError if the file is not usable."""
    try:
        with open(path, encoding="utf-8") as handle:
            names = json.load(handle)["identities"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"the identity list {path} cannot be read") from exc
    if not isinstance(names, list) or not names or len(set(names)) != len(names):
        raise ValueError(f"the identity list {path} is empty or names an identity twice")
    for name in names:
        if not isinstance(name, str) or not _NAME.match(name):
            raise ValueError(f"the identity list {path} holds a name that is not a plain name")
    return tuple(names)


def listed_systems(identities: tuple[str, ...]) -> tuple[str, ...]:
    """The registered systems among the identities: "sys-sample-dashboard" -> "sample-dashboard"."""
    return tuple(name[len(SYSTEM_PREFIX):] for name in identities if name.startswith(SYSTEM_PREFIX))


SESSION_SIGNER = "session-service"
ENVELOPE_SIGNERS = ("query-api", "steward-query", "systems-query", "xregion-query")

USES = ("assertion", "session", "envelope")


@dataclass(frozen=True)
class KeyPair:
    """One Ed25519 pair: a private file and the public file made from it."""

    identity: str
    use: str  # assertion, session or envelope

    @property
    def private_path(self) -> str:
        return f"private/{self.identity}/{self.use}.key"

    @property
    def public_file(self) -> str:  # as written in keys.json, relative to public/
        return f"{self.use}/{self.identity}.pub"

    @property
    def public_path(self) -> str:
        return f"public/{self.public_file}"


@dataclass(frozen=True)
class Secret:
    """One symmetric secret. `same_as` names files that must hold the same value."""

    path: str
    kind: str  # "bytes32" (32 random bytes as base64url) or "chars64" (64 random characters)
    same_as: tuple[str, ...] = ()


def system_identity(system: str) -> str:
    return f"{SYSTEM_PREFIX}{system}"


def assertion_identities(identities: tuple[str, ...], systems_without_own_key: tuple[str, ...]) -> tuple[str, ...]:
    """Every identity this job makes an assertion key pair for: the listed identities that are
    not systems, and the systems that do not bring their own key."""
    services = tuple(name for name in identities if not name.startswith(SYSTEM_PREFIX))
    return services + tuple(system_identity(name) for name in systems_without_own_key)


def key_pairs(identities: tuple[str, ...], systems_without_own_key: tuple[str, ...]) -> list[KeyPair]:
    pairs = [KeyPair(identity, "assertion") for identity in assertion_identities(identities, systems_without_own_key)]
    pairs.append(KeyPair(SESSION_SIGNER, "session"))
    pairs += [KeyPair(identity, "envelope") for identity in ENVELOPE_SIGNERS]
    return pairs


def secrets() -> list[Secret]:
    return [
        Secret("private/audit-service/chain.key", "bytes32"),
        Secret("private/audit-service/content-hash.key", "bytes32"),
        Secret("private/audit-service/payload-master.key", "bytes32"),
        # ask-service and llm-gateway hold the SAME question-hash key.
        Secret(
            "private/ask-service/question-hash.key",
            "bytes32",
            same_as=("private/llm-gateway/question-hash.key",),
        ),
        Secret("private/portal/django-secret.key", "chars64"),
        Secret("private/portal/token-enc.key", "bytes32"),
    ]
