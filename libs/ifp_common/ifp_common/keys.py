"""Key files (tokens.md, sections 1.4 and 8.4; api/jobs.md, section 3).

The job keys-init writes every key of a cell once into the volume <cell>-keys. A service
mounts two folders of it, read-only:

    <keys_dir>/own/       its own private folder:   assertion.key, session.key, envelope.key,
                                                    chain.key, question-hash.key, ...
    <keys_dir>/public/    the public folder:        keys.json, assertion/<identity>.pub,
                                                    session/session-service.pub,
                                                    envelope/<instance>.pub

<keys_dir> is /run/ifp/keys, or the value of IFP_KEYS_DIR.

xregion-broker (IFP_CELL=global) holds one such pair of folders per cell, at
<keys_dir>/eu/ and <keys_dir>/us/ (api/xregion-broker.md, 5.1): cell_keys_dir() and
load_keysets().

What is refused (a wrong file is never used):
- a file that is not a plain file (a link, a folder), or that is too large;
- a file whose owner is neither uid 10001 nor the user this process runs as;
- a private file with any permission but "its owner may read it" (keys-init writes 0400);
- a public file that anyone may write or execute (keys-init writes mode 0444);
- a key that is not Ed25519 in the stated PEM form;
- a secret that is not base64url without padding for exactly 32 bytes;
- an index (keys.json) of another cell, or an entry whose kid, use, identity and file name
  do not agree with each other.

No function here logs or returns key material in a message.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
import time
from dataclasses import dataclass

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ifp_common import _b64, hashes
from ifp_common.errors import INTERNAL_ERROR_MESSAGE, IfpError
from ifp_common.logging import log_event

DEFAULT_KEYS_DIR = "/run/ifp/keys"
USES = ("assertion", "session", "envelope")
CELLS = ("eu", "us")
REREAD_SECONDS = 5.0  # keys.json is read again at most this often when a kid is unknown
MAX_KEY_FILE_BYTES = 4096
MAX_INDEX_BYTES = 1024 * 1024
KEY_OWNER_UID = 10001  # tokens.md, 1.4: the owner of every key file

PRIVATE_KEY_NAMES = ("assertion", "session", "envelope")
SECRET_BYTES32_NAMES = ("chain", "content-hash", "payload-master", "question-hash", "token-enc")
SECRET_CHARS64_NAMES = ("django-secret",)

_IDENTITY = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_SECRET_B64 = re.compile(r"^[A-Za-z0-9_-]{43}$")
_SECRET_CHARS = re.compile(r"^[A-Za-z0-9_-]{64}$")
_PUBLIC_BEGIN = b"-----BEGIN PUBLIC KEY-----"
_PUBLIC_END = b"-----END PUBLIC KEY-----"
_PRIVATE_BEGIN = b"-----BEGIN PRIVATE KEY-----"
_PRIVATE_END = b"-----END PRIVATE KEY-----"

keyed_hash = hashes.keyed_hash  # tokens.md, 8.4, lists it in this module


def _monotonic() -> float:  # one place, so that tests can move this clock
    return time.monotonic()


class KeyFileError(IfpError):
    """A key file is missing or is not what it must be.

    At start a service lets this stop the process: str(error) is a plain message that names
    the file and never shows its content. If it is ever raised while a request is handled,
    the caller gets 500 internal_error and no detail.
    """

    def __init__(self, detail: str):
        super().__init__(500, "internal_error", INTERNAL_ERROR_MESSAGE)
        self.detail = detail

    def __str__(self) -> str:
        return self.detail


def keys_dir_from_env() -> str:
    """IFP_KEYS_DIR, or /run/ifp/keys when it is not set."""
    return (os.environ.get("IFP_KEYS_DIR") or "").strip() or DEFAULT_KEYS_DIR


def cell_keys_dir(cell: str, keys_dir: str | None = None) -> str:
    """The keys folder of one cell as xregion-broker mounts it: <keys_dir>/<cell>, which
    holds own/ and public/ (api/xregion-broker.md, 5.1)."""
    if cell not in CELLS:
        raise ValueError("a cell with keys is eu or us")
    return os.path.join(keys_dir or keys_dir_from_env(), cell)


def parse_kid(kid: object) -> tuple[str, str, str] | None:
    """A key id is "<cell>.<identity>.<use>". Returns the three parts, or None."""
    if not isinstance(kid, str):
        return None
    parts = kid.split(".")
    if len(parts) != 3:
        return None
    cell, identity, use = parts
    if cell not in CELLS or use not in USES or not _IDENTITY.fullmatch(identity):
        return None
    return cell, identity, use


def make_kid(cell: str, identity: str, use: str) -> str:
    kid = f"{cell}.{identity}.{use}"
    if parse_kid(kid) is None:
        raise ValueError("a key id is <cell>.<identity>.<use>")
    return kid


# ------------------------------------------------------------------ reading files


def _read_plain_file(path: str, *, private: bool, max_bytes: int) -> tuple[bytes, tuple]:
    """The bytes of a plain file and its signature (inode, size, change time).

    The file is opened without following a link, and the checks are made on the open file,
    so the file that is checked is the file that is read.
    """
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise KeyFileError(f"The key file {path} is missing.") from None
    except OSError:
        raise KeyFileError(f"The key file {path} cannot be opened (a link, or no permission).") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise KeyFileError(f"{path} is not a plain file.")
        mode = stat.S_IMODE(info.st_mode)
        if info.st_uid not in _trusted_owners():
            raise KeyFileError(
                f"The key file {path} belongs to user {info.st_uid}. It must belong to user "
                f"{KEY_OWNER_UID} (keys-init writes it so)."
            )
        if private and mode & 0o7377:
            raise KeyFileError(
                f"The private key file {path} has mode {mode:04o}. It must be mode 0400: its "
                "owner may read it, and nobody may do anything else with it."
            )
        if not private and mode & 0o7333:
            raise KeyFileError(
                f"The public key file {path} has mode {mode:04o}. It must be mode 0444: "
                "nobody may write or execute it."
            )
        if info.st_size > max_bytes:
            raise KeyFileError(f"{path} is too large to be a key file.")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(max_bytes + 1)
        if len(data) != info.st_size:
            raise KeyFileError(f"{path} changed while it was read.")
        return data, (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    finally:
        os.close(descriptor)


def _trusted_owners() -> tuple[int, ...]:
    """Who may own a key file: uid 10001 (tokens.md, 1.4) and the user of this process."""
    own = os.geteuid() if hasattr(os, "geteuid") else KEY_OWNER_UID
    return (KEY_OWNER_UID, own)


def _file_signature(path: str) -> tuple | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _whole_pem(data: bytes, begin: bytes, end: bytes) -> bool:
    text = data.strip()
    return text.startswith(begin) and text.endswith(end) and text.count(b"-----BEGIN") == 1


def _public_key_from(path: str) -> tuple[Ed25519PublicKey, tuple]:
    data, signature = _read_plain_file(path, private=False, max_bytes=MAX_KEY_FILE_BYTES)
    key = None
    if _whole_pem(data, _PUBLIC_BEGIN, _PUBLIC_END):
        try:
            key = serialization.load_pem_public_key(data)
        except Exception:
            key = None
    if not isinstance(key, Ed25519PublicKey):
        raise KeyFileError(f"{path} is not an Ed25519 public key (SubjectPublicKeyInfo PEM).")
    return key, signature


def load_private_key(name: str, keys_dir: str | None = None) -> Ed25519PrivateKey:
    """The service's own signing key: name "assertion", "session" or "envelope" ->
    <keys_dir>/own/<name>.key (Ed25519, PKCS#8 PEM, not encrypted, mode 0400)."""
    if name not in PRIVATE_KEY_NAMES:
        raise ValueError("a private key name is assertion, session or envelope")
    path = os.path.join(keys_dir or keys_dir_from_env(), "own", f"{name}.key")
    data, _ = _read_plain_file(path, private=True, max_bytes=MAX_KEY_FILE_BYTES)
    key = None
    if _whole_pem(data, _PRIVATE_BEGIN, _PRIVATE_END):
        try:
            key = serialization.load_pem_private_key(data, password=None)
        except Exception:
            key = None
    if not isinstance(key, Ed25519PrivateKey):
        raise KeyFileError(f"{path} is not an Ed25519 private key (PKCS#8 PEM).")
    return key


def load_secret(name: str, keys_dir: str | None = None) -> bytes:
    """The service's own symmetric secret: <keys_dir>/own/<name>.key.

    "chain", "content-hash", "payload-master", "question-hash", "token-enc": the file holds
    32 random bytes as base64url without padding on one line; the 32 bytes are returned.
    "django-secret": the file holds 64 characters; they are returned as 64 ASCII bytes.
    """
    if name not in SECRET_BYTES32_NAMES and name not in SECRET_CHARS64_NAMES:
        raise ValueError(
            "a secret name is chain, content-hash, payload-master, question-hash, token-enc or django-secret"
        )
    path = os.path.join(keys_dir or keys_dir_from_env(), "own", f"{name}.key")
    data, _ = _read_plain_file(path, private=True, max_bytes=MAX_KEY_FILE_BYTES)
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    if text.endswith("\n"):
        text = text[:-1]
    if name in SECRET_CHARS64_NAMES:
        if not _SECRET_CHARS.fullmatch(text):
            raise KeyFileError(f"{path} does not hold 64 characters on one line.")
        return text.encode("ascii")
    value = b""
    if _SECRET_B64.fullmatch(text):
        try:
            value = _b64.decode(text)
        except ValueError:
            value = b""
    if len(value) != 32:
        raise KeyFileError(f"{path} does not hold 32 bytes as base64url without padding on one line.")
    return value


# ------------------------------------------------------------------ own keys, cached

_own_lock = threading.Lock()
_own_keys: dict[tuple[str, str], tuple[tuple | None, Ed25519PrivateKey]] = {}


def own_private_key(name: str, keys_dir: str | None = None) -> Ed25519PrivateKey:
    """load_private_key() with a cache: the file is read once and again only if it changed."""
    folder = keys_dir or keys_dir_from_env()
    path = os.path.join(folder, "own", f"{name}.key")
    signature = _file_signature(path)
    with _own_lock:
        cached = _own_keys.get((folder, name))
        if cached is not None and signature is not None and cached[0] == signature:
            return cached[1]
    key = load_private_key(name, folder)
    with _own_lock:
        _own_keys[(folder, name)] = (signature, key)
    return key


# ------------------------------------------------------------------ the public key set


@dataclass(frozen=True)
class KeyEntry:
    """One line of public/keys.json."""

    kid: str
    use: str
    identity: str
    file: str  # relative to the public folder, always "<use>/<identity>.pub"


def _parse_index(data: bytes, path: str) -> tuple[str, dict[str, KeyEntry]]:
    try:
        document = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise KeyFileError(f"{path} is not valid JSON.") from None
    if not isinstance(document, dict) or set(document) != {"cell", "keys"}:
        raise KeyFileError(f'{path} must hold exactly "cell" and "keys".')
    cell, keys = document["cell"], document["keys"]
    if cell not in CELLS or not isinstance(keys, list):
        raise KeyFileError(f'{path}: "cell" must be eu or us and "keys" a list.')
    entries: dict[str, KeyEntry] = {}
    for item in keys:
        if not isinstance(item, dict) or set(item) != {"kid", "use", "identity", "file"}:
            raise KeyFileError(f'{path}: every key has exactly "kid", "use", "identity" and "file".')
        kid, use, identity, file = item["kid"], item["use"], item["identity"], item["file"]
        if parse_kid(kid) != (cell, identity, use):
            raise KeyFileError(f"{path}: a key id is not <cell>.<identity>.<use> of its own entry.")
        if file != f"{use}/{identity}.pub":
            raise KeyFileError(f"{path}: the file of a key is not <use>/<identity>.pub.")
        if kid in entries:
            raise KeyFileError(f"{path}: a key id is listed twice.")
        entries[kid] = KeyEntry(kid=kid, use=use, identity=identity, file=file)
    return cell, entries


class KeySet:
    """The public keys of one cell, read from <keys_dir>/public/keys.json.

    - Only files the index names are read, and only by the name the index gives. A file with
      another name (a writer's "<name>.tmp") is never looked at. Writers rename a finished
      file into place, so a half-written file is never read; a file that does not hold one
      whole key is refused anyway.
    - A key file that was replaced (by rename) is read again at its next use.
    - A key id the index does not name makes the index be read again, at most once every
      5 seconds.
    """

    def __init__(self, keys_dir: str, cell: str, entries: dict[str, KeyEntry]):
        self._public_dir = os.path.join(keys_dir, "public")
        self._index_path = os.path.join(self._public_dir, "keys.json")
        self._cell = cell
        self._entries = dict(entries)
        self._keys: dict[str, tuple[tuple, Ed25519PublicKey]] = {}
        self._lock = threading.Lock()
        self._last_index_read = _monotonic()

    @classmethod
    def load(cls, keys_dir: str | None = None, *, cell: str | None = None) -> "KeySet":
        """Read public/keys.json. Stops with KeyFileError if it is missing or wrong, or if it
        belongs to another cell than `cell` (default: IFP_CELL, when that is eu or us)."""
        if cell is not None and cell not in CELLS:
            raise ValueError("a cell with keys is eu or us")
        folder = keys_dir or keys_dir_from_env()
        index_path = os.path.join(folder, "public", "keys.json")
        data, _ = _read_plain_file(index_path, private=False, max_bytes=MAX_INDEX_BYTES)
        index_cell, entries = _parse_index(data, index_path)
        expected = cell or (os.environ.get("IFP_CELL") or "").strip()
        if expected in CELLS and expected != index_cell:
            raise KeyFileError(
                f"{index_path} holds the keys of cell {index_cell}, but the keys of cell {expected} "
                "are expected here."
            )
        return cls(folder, index_cell, entries)

    @property
    def cell(self) -> str:
        return self._cell

    def identities(self, use: str) -> list[str]:
        """The identities that have a public key of this use, sorted."""
        if use not in USES:
            raise ValueError("a key use is assertion, session or envelope")
        with self._lock:
            return sorted(entry.identity for entry in self._entries.values() if entry.use == use)

    def _reread_index(self) -> None:
        """Read keys.json again, at most once every 5 seconds. A bad index is not taken."""
        now = _monotonic()
        with self._lock:
            if now - self._last_index_read < REREAD_SECONDS:
                return
            self._last_index_read = now
        try:
            data, _ = _read_plain_file(self._index_path, private=False, max_bytes=MAX_INDEX_BYTES)
            cell, entries = _parse_index(data, self._index_path)
            if cell != self._cell:
                raise KeyFileError("the index now names another cell")
        except KeyFileError:
            log_event("key_index_unreadable", "error")
            return
        with self._lock:
            self._entries = entries
            for kid in [kid for kid in self._keys if kid not in entries]:
                del self._keys[kid]
        log_event("key_index_reread", count=len(entries))

    def find(self, kid: str) -> tuple[KeyEntry, Ed25519PublicKey] | None:
        """The entry and public key of a key id; None if the id is unknown or its file cannot
        be used. Never raises for a bad id: the caller refuses with its own error code."""
        if parse_kid(kid) is None:
            return None
        with self._lock:
            entry = self._entries.get(kid)
        if entry is None:
            self._reread_index()
            with self._lock:
                entry = self._entries.get(kid)
            if entry is None:
                return None
        path = os.path.join(self._public_dir, entry.use, f"{entry.identity}.pub")
        signature = _file_signature(path)
        with self._lock:
            cached = self._keys.get(kid)
        if cached is not None and signature is not None and cached[0] == signature:
            return entry, cached[1]
        try:
            key, read_signature = _public_key_from(path)
        except KeyFileError:
            with self._lock:
                self._keys.pop(kid, None)
            log_event("key_file_unreadable", "error", kid=kid)
            return None
        with self._lock:
            self._keys[kid] = (read_signature, key)
        return entry, key

    def public_key(self, kid: str) -> Ed25519PublicKey:
        """The public key of a key id. IfpError 401 key_unknown if there is none."""
        found = self.find(kid)
        if found is None:
            raise IfpError(401, "key_unknown", "The key that signed this is not known here.")
        return found[1]


def load_keysets(keys_dir: str | None = None) -> dict[str, KeySet]:
    """The public keys of both cells, for xregion-broker: {"eu": KeySet, "us": KeySet}, read
    from <keys_dir>/eu/public and <keys_dir>/us/public. Each index must name its own cell."""
    return {cell: KeySet.load(cell_keys_dir(cell, keys_dir), cell=cell) for cell in CELLS}
