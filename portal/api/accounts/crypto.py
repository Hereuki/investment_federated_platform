"""Encryption of what the portal keeps of a person's sign-in (docs/contracts/api/portal.md, 5.1, 5.3).

Key: token-enc.key (32 bytes, keys-init writes it). AES-256-GCM, a fresh 12-byte nonce per
value, stored as nonce + ciphertext + tag.

    token columns   associated data "<session_key>:<column name>": a value copied into another
                    row or column does not decrypt
    login cookie    associated data "<cookie name>": the sign-in in progress (state, nonce, PKCE
                    verifier, next, time), carried by the browser, readable only by the portal
"""

from __future__ import annotations

import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings

NONCE_BYTES = 12


def _aead() -> AESGCM:
    return AESGCM(settings.IFP_KEYS.token_enc)


def seal(plain: bytes, associated: str) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + _aead().encrypt(nonce, plain, associated.encode("ascii"))


def open_sealed(sealed: bytes, associated: str) -> bytes | None:
    """The plain bytes, or None if the value was changed, moved or made with another key."""
    sealed = bytes(sealed)
    if len(sealed) <= NONCE_BYTES + 16:
        return None
    try:
        return _aead().decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], associated.encode("ascii"))
    except InvalidTag:
        return None


def seal_token(token: str, session_key: str, column: str) -> bytes:
    return seal(token.encode("ascii"), f"{session_key}:{column}")


def open_token(sealed: bytes, session_key: str, column: str) -> str | None:
    plain = open_sealed(sealed, f"{session_key}:{column}")
    return plain.decode("ascii") if plain is not None else None


def seal_cookie(data: dict, cookie_name: str) -> str:
    raw = seal(json.dumps(data, separators=(",", ":")).encode("utf-8"), cookie_name)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def open_cookie(value: str, cookie_name: str) -> dict | None:
    if not value or len(value) > 4000:
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError):
        return None
    plain = open_sealed(raw, cookie_name)
    if plain is None:
        return None
    try:
        data = json.loads(plain)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
