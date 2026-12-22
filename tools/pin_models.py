#!/usr/bin/env python3
"""Write the model pins again: services/model-fetch/pins.json.

A developer tool. It is run when a model is first pinned and when a pin is changed on purpose,
never at start. A person reviews the result and commits it.

For every repository in the pins file it reads the current commit id from the download host,
then the size and the SHA-256 of every listed file at that commit, and writes the file again
with the same repositories and the same file lists (docs/contracts/api/jobs.md, section 4).

The licence of a model is written by a person, not by this tool: "licence" in the pins file,
after reading the model page (THIRD-PARTY-MODELS.md says how). The tool keeps it, reads the
licence the download host states for the repository at the commit, and stops when the two
differ: a licence that changed needs a person to look.

With nothing on the host but Docker (the file is printed, so no folder is mounted):

    docker compose -f tools/compose.tools.yaml build pin-models
    docker compose -f tools/compose.tools.yaml run --rm -T pin-models > pins.new.json

Look at pins.new.json, then move it over services/model-fetch/pins.json.

With Python on the host:  python tools/pin_models.py

Only the standard library is used. No token is sent. Exit codes: 0 written, 1 a request failed
or an answer was not as expected, 2 the pins file cannot be read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_PINS = os.path.join("services", "model-fetch", "pins.json")
DEFAULT_BASE_URL = "https://huggingface.co"
USER_AGENT = "ifp-model-fetch"
TIMEOUT_SECONDS = 60
CHUNK = 1024 * 1024
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LICENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$")


class PinError(Exception):
    """A plain message for the person running the tool."""


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PinError(f"request failed: {url} ({exc})") from exc


def _json(url: str):
    with _open(url) as response:
        try:
            return json.load(response)
        except ValueError as exc:
            raise PinError(f"not JSON: {url}") from exc


def current_revision(base_url: str, repo: str) -> str:
    """The commit id the repository's default branch points to now."""
    info = _json(f"{base_url}/api/models/{urllib.parse.quote(repo)}")
    revision = info.get("sha") if isinstance(info, dict) else None
    if not isinstance(revision, str) or not _REVISION.match(revision):
        raise PinError(f"{repo}: the download host did not name a commit id.")
    return revision


def stated_licence(base_url: str, repo: str, revision: str) -> str | None:
    """The licence the download host states for the repository at this commit (the header
    block of its model card), or None if it states none."""
    info = _json(f"{base_url}/api/models/{urllib.parse.quote(repo)}/revision/{revision}")
    card = info.get("cardData") if isinstance(info, dict) else None
    licence = card.get("license") if isinstance(card, dict) else None
    return licence if isinstance(licence, str) and licence else None


def checked_licence(base_url: str, repo: str, revision: str, written: object) -> str:
    """The licence written in the pins file, if the download host states the same one."""
    stated = stated_licence(base_url, repo, revision)
    if not isinstance(written, str) or not _LICENCE.match(written):
        raise PinError(
            f"{repo}: the pins file names no licence. The download host states: {stated or 'none'}. Read "
            'the model page, then write "licence" for this model into the pins file and run again.'
        )
    if stated is None or stated.lower() != written.lower():
        raise PinError(
            f"{repo}: the pins file says licence {written}, the download host states {stated or 'none'} "
            f"at {revision}. Read the model page and correct the pins file and THIRD-PARTY-MODELS.md."
        )
    return written


def listed_files(base_url: str, repo: str, revision: str) -> dict[str, dict]:
    """path -> entry of the repository's file list at this commit."""
    url = f"{base_url}/api/models/{urllib.parse.quote(repo)}/tree/{revision}?recursive=true"
    entries = _json(url)
    if not isinstance(entries, list):
        raise PinError(f"{repo}: the download host did not send a file list.")
    return {entry["path"]: entry for entry in entries if isinstance(entry, dict) and entry.get("type") == "file"}


def size_and_sha256(base_url: str, repo: str, revision: str, path: str, entry: dict) -> tuple[int, str]:
    """A large file states its SHA-256 in the file list. A small file is downloaded and hashed."""
    large = entry.get("lfs")
    if isinstance(large, dict) and isinstance(large.get("size"), int) and _SHA256.match(str(large.get("oid", ""))):
        return large["size"], large["oid"]
    quote = urllib.parse.quote
    digest = hashlib.sha256()
    size = 0
    with _open(f"{base_url}/{quote(repo)}/resolve/{revision}/{quote(path)}") as response:
        while chunk := response.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    if isinstance(entry.get("size"), int) and entry["size"] != size:
        raise PinError(f"{repo}/{path}: got {size} bytes, the file list says {entry['size']}.")
    return size, digest.hexdigest()


def pin(pins: dict, base_url: str, keep_revisions: bool) -> dict:
    models = []
    for model in pins["models"]:
        repo = model["repo"]
        revision = model["revision"] if keep_revisions else current_revision(base_url, repo)
        licence = checked_licence(base_url, repo, revision, model.get("licence"))
        print(f"{repo} at {revision}, licence {licence}", file=sys.stderr)
        listing = listed_files(base_url, repo, revision)
        files = []
        for wanted in model["files"]:
            path = wanted["path"]
            if path not in listing:
                raise PinError(f"{repo}: {path} is not in the repository at {revision}.")
            size, sha256 = size_and_sha256(base_url, repo, revision, path, listing[path])
            print(f"  {path}: {size} bytes", file=sys.stderr)
            files.append({"path": path, "bytes": size, "sha256": sha256})
        models.append({"repo": repo, "revision": revision, "licence": licence, "files": files})
    return {"pins_version": 1, "models": models}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write services/model-fetch/pins.json again.")
    parser.add_argument("--pins", default=DEFAULT_PINS, help="the pins file to read (repositories and file lists)")
    parser.add_argument("--output", default=None, help='where to write; "-" prints it; default: the file read')
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="the download host")
    parser.add_argument(
        "--keep-revisions", action="store_true",
        help="keep the pinned commit ids and read sizes and checksums again (a check of the file)",
    )
    args = parser.parse_args(argv)
    try:
        with open(args.pins, encoding="utf-8") as handle:
            pins = json.load(handle)
        if pins.get("pins_version") != 1 or not isinstance(pins.get("models"), list):
            raise ValueError("not a pins file")
    except (OSError, ValueError, AttributeError) as exc:
        print(f"pin_models: {args.pins} cannot be read as a pins file ({exc}).", file=sys.stderr)
        return 2
    try:
        result = pin(pins, args.base_url.rstrip("/"), args.keep_revisions)
    except (PinError, KeyError, TypeError) as exc:
        print(f"pin_models: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(result, indent=2) + "\n"
    output = args.output or args.pins
    if output == "-":
        sys.stdout.write(text)
    else:
        with open(output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        print(f"pin_models: wrote {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
