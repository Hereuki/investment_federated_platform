"""The folder layout of the shared volumes.

Sources: docs/contracts/topology.yaml (the volumes, and "prepared_by: volumes-init") and
docs/contracts/tokens.md, sections 1.3 and 1.4 (who has a key folder).

Compose mounts sub-paths of these volumes into the services (for example keys/private/portal
or slots/slot-03). A sub-path must exist before a container that mounts it can start. That is
why this job makes every folder first.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

# Who has a signing key (tokens.md, section 1.3): one identity = one key pair = one private
# folder. The list is one generated file, deploy/compose/identities.json, written by
# tools/render_compose.py from topology.yaml and systems/. It is copied into this image and
# into ifp/keys-init, so the two jobs always agree (api/jobs.md, section 2).
IDENTITIES_FILE = "/app/identities.json"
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


PUBLIC_KEY_FOLDERS = ("assertion", "session", "envelope")

# Modes of api/jobs.md, section 2.
OPEN = 0o755  # everybody in the container may list and read; only the owner writes
GROUP = 0o750  # the owner writes, its group reads
CLOSED = 0o700  # only the owner

MAX_SLOTS = 99  # slot folders are slot-01 ... slot-99
STEWARD_COPIES = ("steward-ro-copy", "steward-allwalls-copy")
STEWARD_INSTANCES = ("a", "b")


@dataclass(frozen=True)
class Folder:
    path: str  # relative to the root the volumes are mounted under (/vol)
    mode: int


def mounts(scope: str) -> tuple[str, ...]:
    """The volume mount points of a scope, relative to /vol."""
    if scope == "global":
        return ("models", "global-ref")
    if scope == "cell":
        # steward-ro-copy and steward-allwalls-copy: the two steward copies (api/jobs.md 2; in
        # the default start from branch 53).
        return ("keys", "slots", "build-creds", "landing", "audit-anchor", "status",
                "steward-ro-copy", "steward-allwalls-copy")
    raise ValueError("scope must be global or cell")


def folders(scope: str, slots: int = 0, identities: tuple[str, ...] = (), graph_slots: int = 0) -> list[Folder]:
    """Every folder this job makes, parents before children. The mount points come first.
    graph_slots (from branch 44; topology.md 9.4): the folders neo4j-slot-<nn> of the Neo4j pool."""
    if scope == "global":
        return [
            Folder("models", OPEN),
            Folder("models/llm", OPEN),
            Folder("models/embedding", OPEN),
            Folder("global-ref", OPEN),
        ]
    if scope != "cell":
        raise ValueError("scope must be global or cell")
    if not 1 <= slots <= MAX_SLOTS:
        raise ValueError(f"slots must be a whole number from 1 to {MAX_SLOTS}")
    if not 0 <= graph_slots <= MAX_SLOTS:
        raise ValueError(f"graph slots must be a whole number from 0 to {MAX_SLOTS}")
    if not identities:
        raise ValueError("scope cell needs the identity list")

    result = [Folder("keys", OPEN), Folder("keys/private", CLOSED)]
    result += [Folder(f"keys/private/{identity}", CLOSED) for identity in identities]
    result += [Folder("keys/public", OPEN)]
    result += [Folder(f"keys/public/{name}", OPEN) for name in PUBLIC_KEY_FOLDERS]
    result += [Folder("slots", GROUP)]
    result += [Folder(f"slots/slot-{number:02d}", GROUP) for number in range(1, slots + 1)]
    result += [Folder(f"slots/neo4j-slot-{number:02d}", GROUP) for number in range(1, graph_slots + 1)]
    result += [
        Folder("build-creds", GROUP),  # holds database passwords of the live builds
        Folder("landing", OPEN),
        Folder("audit-anchor", CLOSED),
        Folder("status", OPEN),
    ]
    # The steward copies (api/jobs.md 2): the loader writes into the sub-path of the older copy,
    # each instance mounts its own (a/ or b/) read-only. A sub-path must exist before a container
    # mounts it, and the loader refuses to run without both (exit 2).
    for copy in STEWARD_COPIES:
        result += [Folder(copy, GROUP)] + [Folder(f"{copy}/{instance}", GROUP) for instance in STEWARD_INSTANCES]
    return result
