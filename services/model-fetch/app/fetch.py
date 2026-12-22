"""Download one pinned file, check it, put it in place.

A file is written to "<target>.part" first. When its size and SHA-256 are right it is written
to the disk (fsync) and renamed to its final name. So a file with a final name is always
complete and checked.

A broken download continues where it stopped (HTTP Range). If the server does not support
that, the file is fetched again from the start.

Requests go to a short list of hosts only: the host of MODEL_FETCH_BASE_URL, and the hosts of
DOWNLOAD_HOSTS, to which the model site sends the request for a large file on. A redirect to
any other host is refused before a connection to it is opened.

Three kinds of failure, one exit code each (docs/contracts/api/jobs.md, section 4):
FetchError (1, could not download), ChecksumError (2, not the pinned file), VolumeError (3, the
volume cannot be written or is too small).
"""

from __future__ import annotations

import hashlib
import http.client
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from app.pins import Pinned, Wanted

CHUNK = 1024 * 1024
TIMEOUT_SECONDS = 60  # default of MODEL_FETCH_TIMEOUT_SECONDS: per connection and per read
RETRIES = 5  # default of MODEL_FETCH_RETRIES: tries per file
MAX_TRIES = 200  # the most requests for one file, however far each one got
DISK_MARGIN = 64 * 1024 * 1024
USER_AGENT = "ifp-model-fetch"  # no token and no cookie is ever sent
FILE_MODE = 0o644
FOLDER_MODE = 0o755
# Where a redirect may lead, besides the host of MODEL_FETCH_BASE_URL itself. An entry that
# starts with a dot stands for every name that ends with it. The model site answers the
# request for a large file with a redirect to one of its own file hosts; on 2026-12-22 that
# was us.aws.cdn.hf.co.
DOWNLOAD_HOSTS: tuple[str, ...] = (".huggingface.co", ".hf.co")


class FetchError(Exception):
    """A file could not be downloaded. The message is for the person who started the platform;
    `reason` (a code such as "HTTP 503" or "TimeoutError") goes to the log."""

    def __init__(self, message: str, reason: str = "") -> None:
        super().__init__(message)
        self.reason = reason


class ChecksumError(FetchError):
    """What the server offers is not the pinned file (other size or other SHA-256)."""


class VolumeError(FetchError):
    """The models volume cannot be written, or has too little free space."""


class HostRefused(FetchError):
    """A redirect names a host that is not on the list. Nothing was asked of that host."""


def host_is_listed(host: str | None, base_host: str | None, listed: tuple[str, ...] | None = None) -> bool:
    """True for the host of MODEL_FETCH_BASE_URL and for the names of DOWNLOAD_HOSTS."""
    host = (host or "").lower().rstrip(".")
    if not host:
        return False
    if host == (base_host or "").lower().rstrip("."):
        return True
    for entry in DOWNLOAD_HOSTS if listed is None else listed:
        entry = entry.lower()
        if host.endswith(entry) if entry.startswith(".") else host == entry:
            return True
    return False


def check_redirect(base_url: str, new_url: str, file_name: str) -> None:
    """Refuse a redirect that leaves the listed hosts, or that leaves https for http."""
    base, new = urllib.parse.urlsplit(base_url), urllib.parse.urlsplit(new_url)
    if new.scheme not in ("http", "https") or (base.scheme == "https" and new.scheme != "https"):
        raise HostRefused(
            f"could not download {file_name}: {base.hostname} sent the request on to an address that "
            "does not use https. It was not followed.",
            "redirect without https",
        )
    if not host_is_listed(new.hostname, base.hostname):
        raise HostRefused(
            f"could not download {file_name}: {base.hostname} sent the request on to {new.hostname}, "
            "which is not on the list of download hosts. It was not followed and nothing was asked "
            "of that host.",
            "redirect to a host that is not listed",
        )


class _ListedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to a listed host. The check runs before any connection."""

    def __init__(self, base_url: str, file_name: str) -> None:
        self._base_url = base_url
        self._file_name = file_name

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_redirect(self._base_url, newurl, self._file_name)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def could_not_download(pinned: Pinned, url: str, reason: str) -> FetchError:
    return FetchError(
        f"could not download {pinned.name} from {_host(url)}. Check the internet connection or the "
        "proxy settings, then run `docker compose up` again; finished files are kept.",
        reason,
    )


def not_pinned(pinned: Pinned, reason: str) -> ChecksumError:
    return ChecksumError(f"{pinned.name} does not match its pinned checksum. Nothing was installed.", reason)


def url_of(base_url: str, pinned: Pinned) -> str:
    """<base>/<repo>/resolve/<revision>/<file> - always the pinned commit, never a branch."""
    quote = urllib.parse.quote
    return (
        f"{base_url.rstrip('/')}/{quote(pinned.repo)}/resolve/{quote(pinned.revision)}/{quote(pinned.name)}"
    )


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def is_right(path: str, pinned: Pinned) -> bool:
    """True if `path` is a plain file with the pinned size and checksum."""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) != pinned.size:
            return False
    except OSError:
        return False
    return sha256_of(path) == pinned.sha256


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _sync(path: str) -> None:
    """Have the file system write `path` (a file or a folder) to the disk now."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc or url


def _total_size(response) -> int | None:
    """The size of the whole file as the server states it, or None if it does not say."""
    content_range = response.headers.get("Content-Range", "")
    if response.status == 206 and "/" in content_range:
        total = content_range.rsplit("/", 1)[1].strip()
        return int(total) if total.isdigit() else None
    length = response.headers.get("Content-Length", "")
    return int(length) if response.status == 200 and length.isdigit() else None


def download(
    url: str,
    part: str,
    pinned: Pinned,
    *,
    retries: int = RETRIES,
    timeout: float = TIMEOUT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[int], None] = lambda done: None,
    continued: Callable[[int], None] = lambda have: None,
    opener: urllib.request.OpenerDirector | None = None,
) -> None:
    """Fill `part` until it has the pinned size. Retries; continues a partial file.

    `continued(have)` is called each time the server agrees to send the rest of a partial
    file of `have` bytes (HTTP 206).

    `failures` counts tries in a row that made no progress; `retries` of them end the
    download. Progress is a partial file that is longer than it ever was in this call
    (`best`). A try that got that far and then broke sets `failures` back to 0, so a long
    download over a poor line can go on. Bytes alone are no progress: a server that ignores
    Range and breaks every answer at the same place sends the same start again and again.
    `tries` caps the whole thing.

    The default opener follows redirects to listed hosts only (check_redirect), honours
    HTTPS_PROXY and NO_PROXY, and keeps no cookies. The only header added is the user agent
    (and Range, to continue a file).
    """
    opener = opener or urllib.request.build_opener(_ListedRedirects(url, pinned.name))
    failures = 0
    tries = 0
    best = 0  # the longest the partial file ever was
    restarts = 0  # times the server refused to continue our partial file
    last_problem = "no answer"
    other_size = f"the server offers another size than the pinned {pinned.size} bytes"
    while True:
        have = _size(part)
        if have > pinned.size:
            _remove(part)
            have = 0
        if have == pinned.size and os.path.exists(part):
            return
        best = max(best, have)
        if failures >= retries or tries >= MAX_TRIES:
            raise could_not_download(pinned, url, f"{last_problem}; tried {tries} times")
        if failures:
            sleep(min(2 ** (failures - 1), 30))
        tries += 1

        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        if have:
            request.add_header("Range", f"bytes={have}-")
        written = 0
        try:
            with opener.open(request, timeout=timeout) as response:
                status = response.status
                if status == 206 and have:
                    if not response.headers.get("Content-Range", "").startswith(f"bytes {have}-"):
                        _remove(part)  # the server answered another range: start again
                        failures += 1
                        last_problem = "the server sent another part of the file than asked for"
                        continue
                    mode = "ab"
                    continued(have)
                elif status == 200:
                    mode, have = "wb", 0  # no Range support (or none asked): from the start
                else:
                    failures += 1
                    last_problem = f"unexpected HTTP status {status}"
                    continue
                total = _total_size(response)
                if total is not None and total != pinned.size:
                    _remove(part)
                    raise not_pinned(pinned, other_size)
                try:
                    out = open(part, mode)
                except OSError as exc:
                    raise VolumeError(
                        f"could not write {part} ({exc.strerror or type(exc).__name__}).", type(exc).__name__
                    ) from exc
                with out:
                    while chunk := response.read(CHUNK):
                        if have + written + len(chunk) > pinned.size:
                            out.close()
                            _remove(part)
                            raise not_pinned(pinned, other_size)
                        try:
                            out.write(chunk)
                        except OSError as exc:
                            raise VolumeError(
                                f"could not write {part} ({exc.strerror or type(exc).__name__}). "
                                "Check the free disk space Docker has.",
                                type(exc).__name__,
                            ) from exc
                        written += len(chunk)
                        progress(have + written)
            if have + written < pinned.size:
                # The answer ended without an error and without all bytes: a broken line.
                # (A file of another size was refused above, where the server states its size.)
                last_problem = "the answer ended early"
                failures = 0 if have + written > best else failures + 1
        except urllib.error.HTTPError as exc:
            if exc.code == 416:  # our partial file is not a prefix the server accepts
                _remove(part)
                restarts += 1
                if restarts >= 2:
                    raise not_pinned(pinned, other_size) from exc
                failures += 1
                last_problem = "the partial file could not be continued"
            elif exc.code in (400, 401, 403, 404, 410):
                # The server has no such file at this revision: trying again changes nothing.
                raise could_not_download(pinned, url, f"HTTP {exc.code}") from exc
            else:
                failures += 1
                last_problem = f"HTTP {exc.code}"
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, OSError) as exc:
            reason = getattr(exc, "reason", None)
            last_problem = type(reason if isinstance(reason, BaseException) else exc).__name__
            failures = 0 if have + written > best else failures + 1


def missing_bytes(wanted: Wanted) -> int:
    """How many bytes are still to download for this file, judged by sizes only."""
    if os.path.isfile(wanted.target) and _size(wanted.target) == wanted.pinned.size:
        return 0
    return wanted.pinned.size - min(_size(wanted.target + ".part"), wanted.pinned.size)


def fetch_file(
    base_url: str,
    wanted: Wanted,
    *,
    retries: int = RETRIES,
    timeout: float = TIMEOUT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[int], None] = lambda done: None,
    continued: Callable[[int], None] = lambda have: None,
) -> str:
    """Make sure `wanted.target` is the pinned file. Returns "kept" or "downloaded".

    A download whose size or SHA-256 is not the pinned one is deleted and counts as one failed
    try; after `retries` of them the file is refused (ChecksumError).
    """
    pinned, target = wanted.pinned, wanted.target
    part = target + ".part"
    folder = os.path.dirname(target)

    if os.path.islink(target) or (os.path.exists(target) and not os.path.isfile(target)):
        raise VolumeError(f"{target} exists and is not a plain file. Remove it, then start again.")
    if os.path.exists(target):
        if is_right(target, pinned):
            _remove(part)
            return "kept"
        _remove(target)  # not the pinned file: a model file is fetched again, never trusted

    os.makedirs(folder, mode=FOLDER_MODE, exist_ok=True)
    if os.path.islink(part) or (os.path.exists(part) and not os.path.isfile(part)):
        raise VolumeError(f"{part} exists and is not a plain file. Remove it, then start again.")

    url = url_of(base_url, pinned)
    refused: ChecksumError | None = None
    for _ in range(max(1, retries)):
        try:
            download(
                url, part, pinned,
                retries=retries, timeout=timeout, sleep=sleep, progress=progress, continued=continued,
            )
        except ChecksumError as exc:
            _remove(part)
            refused = exc
            continue
        got = sha256_of(part)
        if got == pinned.sha256:
            os.chmod(part, FILE_MODE)
            # To the disk before the rename, and the rename to the disk before anything later
            # (".complete" is written to the disk too): after a crash of the machine a final
            # name must not stand for bytes that never left the memory.
            _sync(part)
            os.replace(part, target)
            _sync(folder)
            return "downloaded"
        _remove(part)
        refused = not_pinned(pinned, f"expected SHA-256 {pinned.sha256}, got {got}")
    assert refused is not None
    raise refused
