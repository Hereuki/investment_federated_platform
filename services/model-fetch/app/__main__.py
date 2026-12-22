"""model-fetch: download the two models once. Run with: python -m app

Contract: docs/contracts/api/jobs.md, section 4.

Order of work:
  0. One log line per pinned model: repository, revision (commit), licence, size.
  1. /models/.complete is there and names the SHA-256 of this image's pins.json: nothing to
     do, no network use.
  2. Otherwise .complete is removed first. Then every file is checked (size and SHA-256) and
     only the missing or wrong ones are downloaded, each to "<target>.part" first.
  3. checksums.json is written, then .complete, last.

Exit codes:
  0  all files are present and verified
  1  a file could not be downloaded (also: a setting is missing or wrong, or names a model
     that is not pinned)
  2  a file did not match its pinned checksum
  3  the volume is not writable or has too little free space (checked before the download)
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.parse
from typing import Callable

from ifp_common import clock
from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings
from pydantic import Field, field_validator

from app import fetch
from app.pins import Pinned, PinsError, Wanted, load_pins, pins_sha256, wanted_files

IFP_SERVICE = "model-fetch"
MODELS_DIR = "/models"  # where Compose mounts the volume "models" for this job
PINS_FILE = "/app/pins.json"
EXIT_NOT_DOWNLOADED = 1
EXIT_CHECKSUM = 2
EXIT_VOLUME = 3
PROGRESS_EVERY_SECONDS = 10
GB = 1000 ** 3


class Settings(BaseSettings):
    # MODEL_LLM_REPO / MODEL_LLM_FILE: the language model repository and the one file wanted.
    model_llm_repo: str = "Qwen/Qwen3-4B-GGUF"
    model_llm_file: str = "Qwen3-4B-Q4_K_M.gguf"
    # MODEL_LLM_TARGET: the full path the language model file gets.
    model_llm_target: str = "/models/llm/Qwen3-4B-Q4_K_M.gguf"
    # MODEL_EMBED_REPO: the embedding model repository (every pinned file of it is fetched).
    model_embed_repo: str = "BAAI/bge-small-en-v1.5"
    # MODEL_EMBED_TARGET: the folder the embedding model files get.
    model_embed_target: str = "/models/embedding/bge-small-en-v1.5"
    # MODEL_FETCH_BASE_URL: where the model repositories are served.
    model_fetch_base_url: str = "https://huggingface.co"
    # MODEL_FETCH_RETRIES: tries per file.
    model_fetch_retries: int = Field(default=fetch.RETRIES, ge=1, le=100)
    # MODEL_FETCH_TIMEOUT_SECONDS: per connection and per read, not per file.
    model_fetch_timeout_seconds: int = Field(default=fetch.TIMEOUT_SECONDS, ge=1, le=3600)
    # HTTPS_PROXY and NO_PROXY are not settings of this class: the download code of the
    # standard library reads them from the environment when they are set.

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator(
        "model_llm_repo", "model_llm_file", "model_llm_target", "model_embed_repo", "model_embed_target"
    )
    @classmethod
    def _is_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("model_fetch_base_url")
    @classmethod
    def _is_a_plain_address(cls, value: str) -> str:
        parts = urllib.parse.urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be an http or https address")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("must be an address without a user name, password or query")
        return value


def _write_json(path: str, data: dict) -> None:
    """Temporary name in the same folder, written to the disk, then rename: a reader never
    sees half a file. The rename is written to the disk too."""
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, fetch.FILE_MODE)
    os.replace(temporary, path)
    fetch._sync(os.path.dirname(path))


def _already_complete(models_dir: str, pins_digest: str) -> bool:
    """Step 1 of the contract: the marker names exactly this pins.json."""
    try:
        with open(os.path.join(models_dir, ".complete"), encoding="utf-8") as handle:
            marker = json.load(handle)
    except (OSError, ValueError):
        return False
    return isinstance(marker, dict) and marker.get("complete") is True and marker.get("pins_sha256") == pins_digest


def _check_volume(models_dir: str, wanted: list[Wanted], free_bytes: Callable[[str], int]) -> None:
    """Before any download: the volume is there, can be written, and is large enough."""
    if not os.path.isdir(models_dir):
        raise fetch.VolumeError(
            f"no volume is mounted at {models_dir}. Check the volumes of this job in the Compose file."
        )
    probe = os.path.join(models_dir, ".write-test")
    try:
        with open(probe, "w", encoding="utf-8"):
            pass
        os.unlink(probe)
    except OSError as exc:
        raise fetch.VolumeError(
            f"not allowed to write under {models_dir}. The folder must belong to the user of this job "
            "(uid 10001). The job volumes-init prepares it; check that it ran first.",
            type(exc).__name__,
        ) from exc
    needed = sum(fetch.missing_bytes(item) for item in wanted)
    if needed == 0:
        return
    needed += fetch.DISK_MARGIN
    free = free_bytes(models_dir)
    if free < needed:
        raise fetch.VolumeError(
            f"not enough free disk space for the models: {needed / GB:.1f} GB are needed and Docker has "
            f"{free / GB:.1f} GB free. Free some space or give Docker a larger disk, then run "
            "`docker compose up` again; finished files are kept."
        )


def _log_pinned_models(lock: dict[str, list[Pinned]]) -> None:
    """Say what this image may download: every model with its source revision and licence."""
    for repo, files in lock.items():
        log_event(
            "model_pinned",
            repo=repo,
            revision=files[0].revision,
            licence=files[0].licence,
            files=len(files),
            megabytes=sum(pinned.size for pinned in files) // 1_000_000,
        )


def run(
    settings: Settings,
    models_dir: str = MODELS_DIR,
    pins_file: str = PINS_FILE,
    *,
    free_bytes: Callable[[str], int] = lambda folder: shutil.disk_usage(folder).free,
    **fetch_options,
) -> int:
    try:
        pins_digest = pins_sha256(pins_file)
        lock = load_pins(pins_file)
        _log_pinned_models(lock)
        if _already_complete(models_dir, pins_digest):
            log_event("already_complete")
            return 0

        wanted = wanted_files(
            lock,
            models_dir,
            settings.model_llm_repo,
            settings.model_llm_file,
            settings.model_llm_target,
            settings.model_embed_repo,
            settings.model_embed_target,
        )
        total = sum(item.pinned.size for item in wanted)
        _check_volume(models_dir, wanted, free_bytes)

        fetch._remove(os.path.join(models_dir, ".complete"))  # not complete while we work
        log_event("download_started", files=len(wanted), megabytes=total // 1_000_000)
        counts = {"kept": 0, "downloaded": 0}
        for item in wanted:
            last = [time.monotonic()]

            def progress(done: int, item: Wanted = item, last: list = last) -> None:
                now = time.monotonic()
                if now - last[0] >= PROGRESS_EVERY_SECONDS:
                    last[0] = now
                    log_event(
                        "download_progress",
                        file=item.pinned.name,
                        percent=int(done * 100 / item.pinned.size) if item.pinned.size else 100,
                    )

            def continued(have: int, item: Wanted = item) -> None:
                log_event(
                    "download_continued",
                    file=item.pinned.name,
                    percent=int(have * 100 / item.pinned.size) if item.pinned.size else 100,
                )

            options = {
                "progress": progress,
                "continued": continued,
                "retries": settings.model_fetch_retries,
                "timeout": settings.model_fetch_timeout_seconds,
            }
            options.update(fetch_options)
            outcome = fetch.fetch_file(settings.model_fetch_base_url, item, **options)
            counts[outcome] += 1
            log_event(f"file_{outcome}", file=item.pinned.name, megabytes=item.pinned.size // 1_000_000)

        _write_json(
            os.path.join(models_dir, "checksums.json"),
            {
                "verified_at": clock.ts(clock.now()),
                "files": [
                    {
                        "path": item.relative.replace(os.sep, "/"),
                        "repo": item.pinned.repo,
                        "revision": item.pinned.revision,
                        "bytes": item.pinned.size,
                        "sha256": item.pinned.sha256,
                    }
                    for item in sorted(wanted, key=lambda item: item.relative)
                ],
            },
        )
        _write_json(os.path.join(models_dir, ".complete"), {"complete": True, "pins_sha256": pins_digest})
    except fetch.VolumeError as exc:
        return _failed("volume_not_usable", exc, EXIT_VOLUME)
    except fetch.ChecksumError as exc:
        return _failed("checksum_mismatch", exc, EXIT_CHECKSUM)
    except fetch.FetchError as exc:
        return _failed("download_failed", exc, EXIT_NOT_DOWNLOADED)
    except PinsError as exc:
        return _failed("not_pinned", exc, EXIT_NOT_DOWNLOADED)
    except PermissionError as exc:
        return _failed(
            "volume_not_usable",
            fetch.VolumeError(
                f"not allowed to write under {models_dir}. The folder must belong to the user of this job "
                "(uid 10001). The job volumes-init prepares it; check that it ran first.",
                type(exc).__name__,
            ),
            EXIT_VOLUME,
        )
    except OSError as exc:
        # What is left is the file system of the volume: no space while a list or the marker
        # is written, a folder that cannot be made. Network errors never arrive here: the
        # download code turns them into FetchError.
        return _failed(
            "volume_not_usable",
            fetch.VolumeError(
                f"could not write under {models_dir} ({exc.strerror or type(exc).__name__}). Check the free "
                "disk space of Docker, then run `docker compose up` again; finished files are kept.",
                type(exc).__name__,
            ),
            EXIT_VOLUME,
        )
    log_event("download_done", files=len(wanted), megabytes=total // 1_000_000, **counts)
    return 0


def _failed(event: str, exc: Exception, code: int) -> int:
    reason = getattr(exc, "reason", "")
    log_event(event, "error", exit_code=code, **({"reason": reason} if reason else {}))
    print(f"model-fetch: {exc}", file=sys.stderr, flush=True)
    return code


def main() -> int:
    settings = ifp_settings.load(Settings)
    setup_logging()
    return run(settings)


if __name__ == "__main__":
    sys.exit(main())
