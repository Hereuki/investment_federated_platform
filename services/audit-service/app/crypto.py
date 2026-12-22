"""Per-person encryption of payloads (docs/contracts/api/audit-service.md, section 4.3).

    subject key   32 random bytes per subject, stored wrapped with AES-256-GCM under the payload
                  master key; associated data = the UTF-8 bytes of the subject id
    share         32 random bytes per subject of a payload, stored wrapped with AES-256-GCM
                  under that subject's key; associated data = the UTF-8 bytes of the payload id
    data key      the XOR of all shares of the payload
    ciphertext    AES-256-GCM over the payload bytes with the data key; associated data = the
                  UTF-8 bytes of the payload id
    content hash  base64url( HMAC-SHA256( content-hash key, payload bytes ) )

Reading a payload needs the key of every subject. When one subject key is gone, its share
cannot be opened, the data key cannot be rebuilt, and nobody can read the payload.

Nothing here touches a database or a file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ifp_common import hashes

KEY_BYTES = 32
NONCE_BYTES = 12


class Unreadable(Exception):
    """The payload cannot be read: a subject key is gone, or what is stored does not open."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # "erased" or "damaged"


@dataclass(frozen=True)
class Wrapped:
    data: bytes
    nonce: bytes


def _xor(parts: list[bytes]) -> bytes:
    out = bytearray(KEY_BYTES)
    for part in parts:
        if len(part) != KEY_BYTES:
            raise ValueError("a share has 32 bytes")
        for index, value in enumerate(part):
            out[index] ^= value
    return bytes(out)


def _seal(key: bytes, data: bytes, associated: str) -> Wrapped:
    nonce = os.urandom(NONCE_BYTES)
    return Wrapped(AESGCM(key).encrypt(nonce, data, associated.encode("utf-8")), nonce)


def _open(key: bytes, wrapped: Wrapped, associated: str) -> bytes:
    if len(wrapped.nonce) != NONCE_BYTES:
        raise Unreadable("damaged")
    try:
        return AESGCM(key).decrypt(wrapped.nonce, wrapped.data, associated.encode("utf-8"))
    except InvalidTag:
        raise Unreadable("damaged") from None


def content_hmac(content_key: bytes, data: bytes) -> str:
    return hashes.keyed_hash(content_key, data)


# ------------------------------------------------------------------ subject keys


def new_subject_key(master: bytes, subject_id: str) -> tuple[bytes, Wrapped]:
    """A new key for one subject: (the key, the key wrapped with the payload master key)."""
    key = os.urandom(KEY_BYTES)
    return key, _seal(master, key, subject_id)


def open_subject_key(master: bytes, subject_id: str, wrapped: Wrapped) -> bytes:
    key = _open(master, wrapped, subject_id)
    if len(key) != KEY_BYTES:
        raise Unreadable("damaged")
    return key


# ------------------------------------------------------------------ payloads


@dataclass(frozen=True)
class SealedPayload:
    ciphertext: bytes
    nonce: bytes
    shares: dict[str, Wrapped]  # subject id -> wrapped share; an empty one for an erased subject


def seal_payload(payload_id: str, data: bytes, subject_keys: dict[str, bytes | None]) -> SealedPayload:
    """Encrypt `data` for the subjects of `subject_keys` (subject id -> key, or None for a
    subject that was erased earlier). At least one subject is needed.

    A share is made for every subject, also for an erased one; that share is thrown away and
    an empty one is stored in its place, so the payload is unreadable from the start.
    """
    if not subject_keys:
        raise ValueError("a payload concerns at least one subject")
    shares = {subject: os.urandom(KEY_BYTES) for subject in subject_keys}
    data_key = _xor(list(shares.values()))
    sealed = _seal(data_key, data, payload_id)
    wrapped: dict[str, Wrapped] = {}
    for subject, key in subject_keys.items():
        wrapped[subject] = Wrapped(b"", b"") if key is None else _seal(key, shares[subject], payload_id)
    return SealedPayload(sealed.data, sealed.nonce, wrapped)


def open_payload(payload_id: str, ciphertext: bytes, nonce: bytes, shares: dict[str, Wrapped],
                 subject_keys: dict[str, bytes | None]) -> bytes:
    """The clear bytes. Raises Unreadable("erased") when a subject key is gone or a share was
    stored empty, Unreadable("damaged") when what is stored does not open."""
    if not shares:
        raise Unreadable("damaged")
    parts: list[bytes] = []
    for subject, wrapped in shares.items():
        key = subject_keys.get(subject)
        if key is None or len(wrapped.data) == 0:
            raise Unreadable("erased")
        part = _open(key, wrapped, payload_id)
        if len(part) != KEY_BYTES:
            raise Unreadable("damaged")
        parts.append(part)
    return _open(_xor(parts), Wrapped(ciphertext, nonce), payload_id)
