"""Make the key files that are missing. Never replace one that exists.

How a file is written: the bytes go to a temporary name in the same folder, with the final
mode; then the temporary name is LINKED to the final name. Linking fails if the final name
exists, so two runs at the same time cannot replace each other's key, and a reader never sees
half a file.

What "exists" means for a pair:
- private and public both there: both are read and compared. A pair that does not match is
  refused (exit, plain message); nothing is repaired by guessing.
- private there, public missing: the public file is made again from the private key.
- private missing, public there: refused. A new private key would not match the public key
  that other services may already trust.

Order of the work: first every file that exists is read and checked (check_all), and nothing
is written. Only when all of them agree is the first missing file made. So a volume that is
refused is left exactly as it was found (docs/contracts/api/jobs.md, section 3).
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets as random_source
import stat
import string
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from app import plan

PRIVATE_MODE = 0o400
PUBLIC_MODE = 0o444
PRIVATE_FOLDER_MODE = 0o700
PUBLIC_FOLDER_MODE = 0o755

RESET_HINT = 'To start again with new keys, reset the volumes: "docker compose down -v".'

_SYSTEM_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_SECRET_CHARS = string.ascii_letters + string.digits + "-_"


class KeysError(Exception):
    """The volume is inconsistent (exit code 1): nothing is repaired by guessing. A plain
    message for the person who started the platform. Never holds key material."""


class VolumeError(KeysError):
    """The volume is not writable, or a folder volumes-init should have made is missing
    (exit code 2)."""


@dataclass
class Outcome:
    created: list[str] = field(default_factory=list)  # relative paths, no content
    kept: int = 0
    index_written: bool = False


# ------------------------------------------------------------------ files

def _require_folder(path: str) -> None:
    """The folders are made by volumes-init, which also gives them to this job's user. This
    job makes none: a missing folder means volumes-init did not run, or ran with another list."""
    if os.path.islink(path) or not os.path.isdir(path):
        raise VolumeError(
            f"The folder {path} is missing. The job volumes-init makes it; check that it ran "
            "first and finished with exit code 0."
        )


def _write_new(path: str, data: bytes, mode: int) -> bool:
    """Create `path` with `data`. Returns False (and writes nothing) if it already exists."""
    folder = os.path.dirname(path)
    temporary = os.path.join(folder, f".{os.path.basename(path)}.{random_source.token_hex(8)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        try:
            os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    finally:
        os.unlink(temporary)


def _read_regular(path: str) -> bytes | None:
    """The bytes of a plain file, None if it is missing. Links and folders are refused."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise KeysError(f"{path} exists and is not a plain file. {RESET_HINT}")
    with open(path, "rb") as handle:
        return handle.read()


# ------------------------------------------------------------------ Ed25519 pairs

def _private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def _public_pem(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def _raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _load_private(path: str, data: bytes) -> Ed25519PrivateKey:
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except Exception:
        key = None
    if not isinstance(key, Ed25519PrivateKey):
        raise KeysError(f"{path} is not an Ed25519 private key (PKCS#8 PEM). It is left as it is. {RESET_HINT}")
    return key


def _load_public(path: str, data: bytes) -> Ed25519PublicKey:
    try:
        key = serialization.load_pem_public_key(data)
    except Exception:
        key = None
    if not isinstance(key, Ed25519PublicKey):
        raise KeysError(f"{path} is not an Ed25519 public key (PEM). It is left as it is. {RESET_HINT}")
    return key


def check_pair(keys_dir: str, pair: plan.KeyPair) -> None:
    """Read-only: refuse a pair that this job would refuse later. Writes nothing."""
    private_path = os.path.join(keys_dir, pair.private_path)
    public_path = os.path.join(keys_dir, pair.public_path)
    private_data = _read_regular(private_path)
    public_data = _read_regular(public_path)
    if private_data is None and public_data is not None:
        raise KeysError(
            f"{public_path} exists but its private key {private_path} is missing. "
            f"A new private key would not match it. Nothing was changed. {RESET_HINT}"
        )
    if private_data is None:
        return
    key = _load_private(private_path, private_data)
    if public_data is not None and _raw(_load_public(public_path, public_data)) != _raw(key.public_key()):
        raise KeysError(f"{public_path} does not belong to {private_path}. Nothing was changed. {RESET_HINT}")


def ensure_pair(keys_dir: str, pair: plan.KeyPair, outcome: Outcome) -> None:
    private_path = os.path.join(keys_dir, pair.private_path)
    public_path = os.path.join(keys_dir, pair.public_path)
    private_data = _read_regular(private_path)
    public_data = _read_regular(public_path)

    if private_data is None and public_data is not None:
        raise KeysError(
            f"{public_path} exists but its private key {private_path} is missing. "
            f"A new private key would not match it. {RESET_HINT}"
        )

    if private_data is None:
        key = Ed25519PrivateKey.generate()
        if _write_new(private_path, _private_pem(key), PRIVATE_MODE):
            outcome.created.append(pair.private_path)
        else:  # another run made it in the meantime: use that one
            key = _load_private(private_path, _read_regular(private_path) or b"")
    else:
        key = _load_private(private_path, private_data)
        outcome.kept += 1

    if public_data is None:
        if _write_new(public_path, _public_pem(key.public_key()), PUBLIC_MODE):
            outcome.created.append(pair.public_path)
            return
        public_data = _read_regular(public_path) or b""
    else:
        outcome.kept += 1
    if _raw(_load_public(public_path, public_data)) != _raw(key.public_key()):
        raise KeysError(f"{public_path} does not belong to {private_path}. Nothing was changed. {RESET_HINT}")


# ------------------------------------------------------------------ symmetric secrets

def _new_secret(kind: str) -> bytes:
    if kind == "bytes32":
        # base64url is written without "=" padding (tokens.md, "Terms"): 43 characters.
        return base64.urlsafe_b64encode(random_source.token_bytes(32)).rstrip(b"=") + b"\n"
    if kind == "chars64":
        return "".join(random_source.choice(_SECRET_CHARS) for _ in range(64)).encode("ascii") + b"\n"
    raise ValueError(f"unknown secret kind {kind}")


def _check_secret(path: str, data: bytes, kind: str) -> None:
    text = data.decode("ascii", errors="replace").strip()
    if kind == "bytes32":
        try:
            ok = len(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))) == 32
        except Exception:
            ok = False
        if not ok or not re.fullmatch(r"[A-Za-z0-9_-]+=*", text):
            raise KeysError(f"{path} does not hold 32 bytes as base64url. It is left as it is. {RESET_HINT}")
    elif len(text) != 64:
        raise KeysError(f"{path} does not hold 64 characters. It is left as it is. {RESET_HINT}")


def check_secret(keys_dir: str, secret: plan.Secret) -> dict[str, bytes]:
    """Read-only: the copies of one secret that exist, each checked, all holding the same
    value. Returns {relative path: bytes}. Writes nothing."""
    paths = [secret.path, *secret.same_as]
    present = {}
    for relative in paths:
        data = _read_regular(os.path.join(keys_dir, relative))
        if data is not None:
            _check_secret(os.path.join(keys_dir, relative), data, secret.kind)
            present[relative] = data
    if len({data.strip() for data in present.values()}) > 1:
        raise KeysError(
            "These files must hold the same value and do not: "
            + ", ".join(os.path.join(keys_dir, relative) for relative in paths)
            + f". Nothing was changed. {RESET_HINT}"
        )
    return present


def ensure_secret(keys_dir: str, secret: plan.Secret, outcome: Outcome) -> None:
    paths = [secret.path, *secret.same_as]
    present = check_secret(keys_dir, secret)
    value = next(iter(present.values())) if present else _new_secret(secret.kind)
    for relative in paths:
        if relative in present:
            outcome.kept += 1
        elif _write_new(os.path.join(keys_dir, relative), value, PRIVATE_MODE):
            outcome.created.append(relative)
        else:  # made by another run in the meantime: it must be the same value
            other = _read_regular(os.path.join(keys_dir, relative)) or b""
            if other.strip() != value.strip():
                raise KeysError(f"{os.path.join(keys_dir, relative)} was made at the same time with another value. {RESET_HINT}")


# ------------------------------------------------------------------ outside systems

def find_systems(systems_dir: str | None, listed: tuple[str, ...] = ()) -> tuple[tuple[str, ...], dict[str, bytes]]:
    """(systems this job makes a pair for, {system: its own public key PEM}).

    listed: the systems of the identity list. tokens.md, section 1.4: if
    systems/<system>/public_key.pem exists in the repository, the system brings its own key;
    this job copies it and makes no private key for it. The sample system has no such file,
    so its pair is made here.
    """
    make_pair = list(listed)
    own_key: dict[str, bytes] = {}
    if systems_dir and os.path.isdir(systems_dir):
        for name in sorted(os.listdir(systems_dir)):
            folder = os.path.join(systems_dir, name)
            if not os.path.isdir(folder) or name.startswith((".", "_")):
                continue
            if not _SYSTEM_NAME.match(name):
                raise KeysError(f"systems/{name}: a system name is lower-case letters, digits and dashes.")
            pem_path = os.path.join(folder, "public_key.pem")
            if os.path.isfile(pem_path):
                with open(pem_path, "rb") as handle:
                    data = handle.read()
                _load_public(f"systems/{name}/public_key.pem", data)  # refuses anything else
                own_key[name] = data
            elif name not in make_pair:
                make_pair.append(name)
    for name in own_key:
        if name in make_pair:
            make_pair.remove(name)
    return tuple(make_pair), own_key


def check_system_public_key(keys_dir: str, system: str, pem: bytes) -> None:
    """Read-only: refuse what ensure_system_public_key would refuse. Writes nothing."""
    identity = plan.system_identity(system)
    private_path = os.path.join(keys_dir, f"private/{identity}/assertion.key")
    public_path = os.path.join(keys_dir, f"public/assertion/{identity}.pub")
    if _read_regular(private_path) is not None:
        raise KeysError(
            f"systems/{system}/public_key.pem was added, but this volume already holds a private key "
            f"made for {identity}. Nothing was changed. {RESET_HINT}"
        )
    wanted = _load_public(f"systems/{system}/public_key.pem", pem)
    existing = _read_regular(public_path)
    if existing is not None and _raw(_load_public(public_path, existing)) != _raw(wanted):
        raise KeysError(
            f"{public_path} differs from systems/{system}/public_key.pem. A key is never replaced. "
            f"Nothing was changed. {RESET_HINT}"
        )


def ensure_system_public_key(keys_dir: str, system: str, pem: bytes, outcome: Outcome) -> None:
    identity = plan.system_identity(system)
    private_path = os.path.join(keys_dir, f"private/{identity}/assertion.key")
    public_relative = f"public/assertion/{identity}.pub"
    public_path = os.path.join(keys_dir, public_relative)
    if _read_regular(private_path) is not None:
        raise KeysError(
            f"systems/{system}/public_key.pem was added, but this volume already holds a private key "
            f"made for {identity}. {RESET_HINT}"
        )
    wanted = _load_public(f"systems/{system}/public_key.pem", pem)
    existing = _read_regular(public_path)
    if existing is None:
        if _write_new(public_path, _public_pem(wanted), PUBLIC_MODE):
            outcome.created.append(public_relative)
            return
        existing = _read_regular(public_path) or b""
    if _raw(_load_public(public_path, existing)) != _raw(wanted):
        raise KeysError(
            f"{public_path} differs from systems/{system}/public_key.pem. A key is never replaced. {RESET_HINT}"
        )
    outcome.kept += 1


# ------------------------------------------------------------------ the index

def build_index(cell: str, keys_dir: str) -> dict:
    """keys.json, made from the public files that are really there. Sorted by kid, so that
    the same files always give the same bytes."""
    entries = []
    for use in plan.USES:
        folder = os.path.join(keys_dir, "public", use)
        names = sorted(name for name in os.listdir(folder) if name.endswith(".pub")) if os.path.isdir(folder) else []
        for name in names:
            identity = name[: -len(".pub")]
            entries.append(
                {"kid": f"{cell}.{identity}.{use}", "use": use, "identity": identity, "file": f"{use}/{name}"}
            )
    return {"cell": cell, "keys": sorted(entries, key=lambda entry: entry["kid"])}


def write_index(cell: str, keys_dir: str, outcome: Outcome) -> None:
    """Written last. The index is a list, not a key: it is written again when its content
    changes (temporary name in the same folder, then rename)."""
    path = os.path.join(keys_dir, "public", "keys.json")
    data = (json.dumps(build_index(cell, keys_dir), indent=2) + "\n").encode("ascii")
    if _read_regular(path) == data:
        return
    temporary = f"{path}.{random_source.token_hex(8)}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PUBLIC_MODE)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, PUBLIC_MODE)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
    outcome.index_written = True


# ------------------------------------------------------------------ everything

def check_all(keys_dir: str, pairs, own_key: dict[str, bytes], secrets) -> None:
    """The read-only pass. Every file that exists is read and checked against the others.
    Raises KeysError for the first thing that does not fit. Writes nothing, so a refused
    volume is left as it was found."""
    for pair in pairs:
        check_pair(keys_dir, pair)
    for system, pem in sorted(own_key.items()):
        check_system_public_key(keys_dir, system, pem)
    for secret in secrets:
        check_secret(keys_dir, secret)


def ensure_all(cell: str, keys_dir: str, systems_dir: str | None = None,
               identities_file: str = plan.IDENTITIES_FILE) -> Outcome:
    outcome = Outcome()
    if not os.path.isdir(keys_dir):
        raise VolumeError(f"No volume is mounted at {keys_dir}. Check the volumes of this job in the Compose file.")
    try:
        identities = plan.load_identities(identities_file)
    except ValueError as exc:
        raise VolumeError(f"This image is not usable: {exc}.") from exc
    make_pair_for, own_key = find_systems(systems_dir, plan.listed_systems(identities))
    pairs = plan.key_pairs(identities, make_pair_for)
    secrets = plan.secrets()

    try:
        _require_folder(os.path.join(keys_dir, "private"))
        _require_folder(os.path.join(keys_dir, "public"))
        for use in plan.USES:
            _require_folder(os.path.join(keys_dir, "public", use))
        owners = {pair.identity for pair in pairs} | {secret.path.split("/")[1] for secret in secrets}
        owners |= {relative.split("/")[1] for secret in secrets for relative in secret.same_as}
        for identity in sorted(owners):
            _require_folder(os.path.join(keys_dir, "private", identity))

        check_all(keys_dir, pairs, own_key, secrets)    # nothing is written before this passes

        for pair in pairs:
            ensure_pair(keys_dir, pair, outcome)
        for system, pem in sorted(own_key.items()):
            ensure_system_public_key(keys_dir, system, pem, outcome)
        for secret in secrets:
            ensure_secret(keys_dir, secret, outcome)
        write_index(cell, keys_dir, outcome)
    except PermissionError as exc:
        raise VolumeError(
            f"Not allowed to write under {keys_dir}. The folders must belong to the user of this job "
            "(uid 10001). The job volumes-init makes them; check that it ran first."
        ) from exc
    return outcome
