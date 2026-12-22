"""The pinned files (pins.json) and what this run wants of them.

Nothing is downloaded that is not in pins.json with a revision, a size and a SHA-256.
Shape of the file: docs/contracts/api/jobs.md, section 4. One field is added here: every
model also names its licence ("licence": an SPDX name such as "MIT"), so that the licence
is recorded beside the checksums (docs/test-plans/job-model-fetch.md, "What it must do", 2).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass

_REVISION = re.compile(r"^[0-9a-f]{40}$")  # a commit, never a branch name such as "main"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_NAME_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
_LICENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$")  # an SPDX name: "Apache-2.0", "MIT"


class PinsError(Exception):
    """A plain message. pins.json or the settings ask for something that is not pinned."""


@dataclass(frozen=True)
class Pinned:
    repo: str
    revision: str
    name: str  # path inside the model repository, with forward slashes
    size: int
    sha256: str
    licence: str = ""  # the licence of the model this file belongs to, as pins.json names it


@dataclass(frozen=True)
class Wanted:
    pinned: Pinned
    target: str  # absolute path of the finished file
    relative: str  # the same, relative to the models folder (as written in checksums.json)


def _check_name(name: object) -> str:
    if not isinstance(name, str) or not name or name.startswith("/"):
        raise PinsError(f"pins.json: {name!r} is not a file name inside a model repository.")
    for part in name.split("/"):
        if part in ("", ".", "..") or not _NAME_PART.match(part):
            raise PinsError(f"pins.json: {name!r} is not a file name inside a model repository.")
    return name


def load_pins(path: str) -> dict[str, list[Pinned]]:
    """repo -> its pinned files. Refuses a pins file that is not exactly as expected."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise PinsError(f"pins.json cannot be read ({type(exc).__name__}).") from exc
    if not isinstance(data, dict) or data.get("pins_version") != 1 or not isinstance(data.get("models"), list):
        raise PinsError('pins.json: expected {"pins_version": 1, "models": [...]}.')

    result: dict[str, list[Pinned]] = {}
    for model in data["models"]:
        if not isinstance(model, dict):
            raise PinsError("pins.json: every model is an object.")
        repo, revision, files = model.get("repo"), model.get("revision"), model.get("files")
        if not isinstance(repo, str) or not _REPO.match(repo):
            raise PinsError(f"pins.json: {repo!r} is not a repository name (owner/name).")
        if repo in result:
            raise PinsError(f"pins.json: {repo} is listed twice.")
        if not isinstance(revision, str) or not _REVISION.match(revision):
            raise PinsError(
                f"pins.json: the revision of {repo} must be a full commit id (40 hex characters), "
                "not a branch or tag."
            )
        licence = model.get("licence")
        if not isinstance(licence, str) or not _LICENCE.match(licence):
            raise PinsError(
                f"pins.json: {repo} needs licence: the name of its licence, for example \"MIT\". "
                "A model without a recorded licence is not downloaded."
            )
        if not isinstance(files, list) or not files:
            raise PinsError(f"pins.json: {repo} lists no file.")
        pinned: list[Pinned] = []
        for entry in files:
            if not isinstance(entry, dict):
                raise PinsError(f"pins.json: every file of {repo} is an object.")
            name = _check_name(entry.get("path"))
            size, digest = entry.get("bytes"), entry.get("sha256")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise PinsError(f"pins.json: {repo}/{name} needs bytes: its size as a whole number.")
            if not isinstance(digest, str) or not _SHA256.match(digest):
                raise PinsError(f"pins.json: {repo}/{name} needs a SHA-256 (64 lower-case hex characters).")
            if any(other.name == name for other in pinned):
                raise PinsError(f"pins.json: {repo}/{name} is listed twice.")
            pinned.append(Pinned(repo, revision, name, size, digest, licence))
        result[repo] = pinned
    return result


def _inside(models_dir: str, target: str, setting: str) -> str:
    """`target` as a path relative to the models folder. Refuses anything outside it."""
    if not os.path.isabs(target):
        raise PinsError(f"{setting} must be a full path inside {models_dir}.")
    normal = os.path.normpath(target)
    base = os.path.normpath(models_dir)
    if normal == base or not normal.startswith(base.rstrip("/") + "/"):
        raise PinsError(f"{setting} must be a path inside {models_dir}.")
    return os.path.relpath(normal, base)


def wanted_files(
    lock: dict[str, list[Pinned]],
    models_dir: str,
    llm_repo: str,
    llm_file: str,
    llm_target: str,
    embed_repo: str,
    embed_target: str,
) -> list[Wanted]:
    """What the settings ask for: one language model file, and every pinned file of the
    embedding model. Small files first, so that a wrong setting shows early."""
    if llm_repo not in lock:
        raise PinsError(
            f"MODEL_LLM_REPO names {llm_repo}, which is not pinned in pins.json. "
            "This job downloads pinned files only."
        )
    llm = [pinned for pinned in lock[llm_repo] if pinned.name == llm_file]
    if not llm:
        raise PinsError(
            f"MODEL_LLM_FILE names {llm_file}, which is not pinned for {llm_repo} in pins.json. "
            "This job downloads pinned files only."
        )
    if embed_repo not in lock:
        raise PinsError(
            f"MODEL_EMBED_REPO names {embed_repo}, which is not pinned in pins.json. "
            "This job downloads pinned files only."
        )

    wanted: list[Wanted] = []
    embed_relative = _inside(models_dir, embed_target, "MODEL_EMBED_TARGET")
    for pinned in lock[embed_repo]:
        relative = os.path.join(embed_relative, *pinned.name.split("/"))
        wanted.append(Wanted(pinned, os.path.join(models_dir, relative), relative))
    llm_relative = _inside(models_dir, llm_target, "MODEL_LLM_TARGET")
    wanted.append(Wanted(llm[0], os.path.join(models_dir, llm_relative), llm_relative))

    wanted.sort(key=lambda item: item.pinned.size)
    targets = [item.target for item in wanted]
    if len(set(targets)) != len(targets):
        raise PinsError("MODEL_LLM_TARGET and MODEL_EMBED_TARGET name the same file.")
    return wanted


def pins_sha256(path: str) -> str:
    """The SHA-256 of pins.json as it is in the image. Stored in .complete as "pins_sha256"."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError as exc:
        raise PinsError(f"pins.json cannot be read ({type(exc).__name__}).") from exc
