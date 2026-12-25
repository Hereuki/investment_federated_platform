"""CPS-31 (branch 39, the owner's decision on docs/design/left-out.md 6, item 19): every third-party
image is used by its digest.

- Every third-party image of topology.yaml (`images.third_party`) has `pin: digest`, so the
  Compose files name it `<name>@<digest>` (the renderer and test_image_of_every_service do the rest).
- Every `FROM` and `COPY --from` line of every Dockerfile of the repository that names a
  third-party image names it `<tag>@<digest>`, with the digest that `images.base_images` (or
  `images.third_party`) gives for that tag: the tag is kept for the reader, Docker uses the digest.
- Every `image:` of a Compose file of the repository (the test projects included) that names a
  third-party image does the same.

What counts as third-party: not a stage of the same Dockerfile, not `scratch`, not an image built
here (`ifp/...`, `${...}`, a test project's own prefix).

The repository's Dockerfiles and Compose files reach the test image through a bind mount of the
build context (tools/render.Dockerfile, stage test, folder repo-files/); run from a checkout,
IFP_REPO_ROOT is the checkout.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from conftest import ROOT

FILES = Path(os.environ.get("IFP_REPO_FILES", ROOT))
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
FROM = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", re.IGNORECASE)
COPY_FROM = re.compile(r"^COPY\s+(?:--\S+\s+)*?--from=(\S+)", re.IGNORECASE)
IMAGE = re.compile(r"^\s*image:\s*\"?([^\"\s#]+)\"?")
SKIP_DIRS = {".git", ".claude", "node_modules", "__pycache__"}


def _pins(expected) -> dict[str, str]:
    images = expected.topo["images"]
    pins = {entry["name"]: entry["digest"] for entry in images.get("base_images") or []}
    pins.update({entry["name"]: entry["digest"] for entry in images["third_party"] if entry.get("pin") == "digest"})
    return pins


def _walk(match) -> list[Path]:
    out = []
    for base, dirs, files in os.walk(FILES):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        out += [Path(base) / name for name in files if match(name)]
    return sorted(out)


def _dockerfiles() -> list[Path]:
    return _walk(lambda name: (name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile"))
                 and not name.endswith(".dockerignore"))


def _compose_files() -> list[Path]:
    return _walk(lambda name: re.fullmatch(r"compose[^/]*\.ya?ml", name) is not None)


def _third_party(reference: str, stages: set[str]) -> bool:
    if reference in stages or reference == "scratch" or "$" in reference:
        return False
    name = reference.split("@", 1)[0]
    return not name.startswith("ifp/") and ("/" in name or ":" in name)


def _judge(reference: str, pins: dict[str, str]) -> str | None:
    """None when the reference is <tag>@<the pinned digest>, else what is wrong."""
    if "@" not in reference:
        return "no digest"
    tag, digest = reference.split("@", 1)
    if tag not in pins:
        return f"{tag} is not listed under images.base_images or images.third_party"
    if digest != pins[tag]:
        return f"digest {digest[:19]}... is not the contract's {pins[tag][:19]}..."
    return None


def test_cps_31_every_third_party_image_of_the_contract_is_pinned_by_digest(expected):
    images = expected.topo["images"]
    for entry in [*images["third_party"], *(images.get("base_images") or [])]:
        assert entry.get("pin", "digest") == "digest", entry["name"]
        assert DIGEST.fullmatch(str(entry["digest"])), entry["name"]
        assert re.fullmatch(r"20\d\d-\d\d-\d\d", str(entry["digest_resolved"])), entry["name"]
        assert ":" in entry["name"] and "@" not in entry["name"], f"{entry['name']}: the tag stays in the name"
    built_from = {entry["from"].split(" ", 1)[0] for entry in images["built"] if not entry["from"].startswith("ifp/")}
    assert built_from <= set(_pins(expected)), sorted(built_from - set(_pins(expected)))


def test_cps_31_every_dockerfile_names_its_third_party_images_by_digest(expected):
    pins = _pins(expected)
    files = _dockerfiles()
    assert len(files) >= 50, f"{len(files)} Dockerfiles under {FILES}"
    wrong, seen = [], 0
    for path in files:
        stages: set[str] = set()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            found = FROM.match(line)
            reference = None
            if found:
                reference = found.group(1)
                if found.group(2):
                    stages.add(found.group(2))
            else:
                copied = COPY_FROM.match(line)
                reference = copied.group(1) if copied else None
            if reference is None or not _third_party(reference, stages):
                continue
            seen += 1
            problem = _judge(reference, pins)
            if problem:
                wrong.append(f"{path.relative_to(FILES).as_posix()}:{number}: {reference}: {problem}")
    assert not wrong, "\n".join(wrong)
    assert seen >= 25, seen


def test_cps_31_every_compose_file_names_its_third_party_images_by_digest(expected):
    """A pulled image has a tag or a digest; a test project's own image (`<project>/<image>`,
    `${L2_PROJECT:-...}/...`, built and never pulled) has neither and is not judged."""
    pins = _pins(expected)
    wrong, seen = [], 0
    for path in _compose_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found = IMAGE.match(line)
            if not found or not _third_party(found.group(1), set()):
                continue
            reference = found.group(1)
            if ":" not in reference.split("@", 1)[0] and "@" not in reference:
                continue
            seen += 1
            problem = _judge(reference, pins)
            if problem:
                wrong.append(f"{path.relative_to(FILES).as_posix()}:{number}: {reference}: {problem}")
    assert not wrong, "\n".join(wrong)
    assert seen >= 8, seen


@pytest.mark.parametrize("name", ["python:3.13-slim", "node:26-alpine", "caddy:2.11", "pgvector/pgvector:1.0.0-pg18",
                                  "openpolicyagent/opa:1.23.3", "quay.io/keycloak/keycloak:26.8.4"])
def test_cps_31_the_base_images_of_the_owners_list_are_pinned(expected, name):
    """The images left-out.md 6, item 19 names (Ontop and llama.cpp were pinned before)."""
    assert name in _pins(expected)


def test_cps_31_kafka_and_the_embedding_server_are_pinned_in_the_rendered_files(expected, rendered):
    pins = _pins(expected)
    for service, image in (("kafka-eu", "apache/kafka:4.4.0"),
                           ("embedding-eu", "ghcr.io/huggingface/text-embeddings-inference:cpu-1.10")):
        assert rendered.services[service]["image"] == f"{image}@{pins[image]}"
