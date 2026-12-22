"""Keyed hashes (tokens.md, sections 3.4 and 8.4; api/audit-service.md, section 4.1).

Every content hash of the platform is keyed: HMAC-SHA256 with a random 32-byte key that
keys-init made. A short text (a question, a person's id) cannot be guessed back from such a
hash without the key. There is no helper here that returns a plain, unkeyed hash of content,
and a key shorter than 32 bytes is refused.

    same(a, b)                            compare two hashes without leaking where they differ
    keyed_hash(key, data)                 base64url text, for content and references
    question_hash(key, question)          the claim "qh" of a session token
    person_ref(key, sub)                  a stable reference to a person, without the id
    chain_hash(key, prev_hash, event)     one link of the audit chain, 64 hex characters
"""

from __future__ import annotations

import hashlib
import hmac
import unicodedata

from ifp_common import _b64

MIN_KEY_BYTES = 32
HASH_BYTES = 32
ZERO_HASH = bytes(HASH_BYTES)  # prev_hash of the first event of a chain

# The keys of the object E that the chain hash covers (api/audit-service.md, 4.1).
CHAIN_EVENT_KEYS = frozenset({
    "seq", "event_id", "event_time", "event_type", "service", "actor", "session_id", "run_id",
    "turn_id", "conversation_id", "wall_scope", "build_id", "operation", "decision_id",
    "outcome", "reason_code", "pair_of", "fields", "payload_refs",
})


def _mac(key: bytes, data: bytes) -> bytes:
    if not isinstance(key, (bytes, bytearray)):
        raise TypeError("a hash key is bytes (ifp_common.keys.load_secret gives them)")
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("a hash key has at least 32 bytes")
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("the data to hash is bytes; encode text as UTF-8 first")
    return hmac.new(bytes(key), bytes(data), hashlib.sha256).digest()


def same(a: str | bytes, b: str | bytes) -> bool:
    """True if two hashes (or other secrets) are equal. The time it takes does not show
    where they differ: use it, never "==", to compare a keyed hash, a content hash or a
    chain hash that came from outside with the one computed here.

    Both are text or both are bytes; anything else, None included, is False.
    """
    if isinstance(a, str) and isinstance(b, str):
        try:
            return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
        except UnicodeEncodeError:
            return False
    if isinstance(a, (bytes, bytearray)) and isinstance(b, (bytes, bytearray)):
        return hmac.compare_digest(bytes(a), bytes(b))
    return False


def _utf8(text: str, what: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{what} is not valid Unicode text") from None


def keyed_hash(key: bytes, data: bytes) -> str:
    """base64url( HMAC-SHA256( key, data ) ), 43 characters."""
    return _b64.encode(_mac(key, data))


def question_hash(key: bytes, question: str) -> str:
    """The keyed hash of a question (tokens.md, 3.4): the text is put in Unicode NFC form and
    white space at both ends is removed, then its UTF-8 bytes are hashed with the
    question-hash key."""
    if not isinstance(question, str):
        raise TypeError("a question is text")
    text = unicodedata.normalize("NFC", question).strip()
    return keyed_hash(key, _utf8(text, "a question"))


def person_ref(key: bytes, sub: str) -> str:
    """A stable reference to a person that does not show the person's id: the keyed hash of
    the UTF-8 bytes of "person:<sub>". See README, section "choices"."""
    if not isinstance(sub, str) or not sub or sub != sub.strip():
        raise ValueError("a person's id is non-empty text without white space around it")
    if sub.startswith("person:"):
        raise ValueError('give the Keycloak sub alone, without "person:"')
    return keyed_hash(key, _utf8("person:" + sub, "a person's id"))


def _as_hash_bytes(value: bytes | str) -> bytes:
    if isinstance(value, str):
        try:
            value = bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("a chain hash is 32 bytes or 64 hex characters") from exc
    if not isinstance(value, (bytes, bytearray)) or len(value) != HASH_BYTES:
        raise ValueError("a chain hash is 32 bytes or 64 hex characters")
    return bytes(value)


def chain_hash(key: bytes, prev_hash: bytes | str, event: dict) -> str:
    """One link of the audit chain: HMAC-SHA256( chain key, prev_hash || canonical_json(E) ),
    as 64 lower-case hex characters.

    `event` is the object E with exactly the keys of CHAIN_EVENT_KEYS (missing values are
    None). `prev_hash` is the hash of the event before it (32 bytes or 64 hex characters);
    ZERO_HASH for the first event.
    """
    from ifp_common.envelope import canonical_json  # local import: envelope imports this module

    if not isinstance(event, dict) or set(event) != CHAIN_EVENT_KEYS:
        raise ValueError("a chain event has exactly the keys of CHAIN_EVENT_KEYS")
    return _mac(key, _as_hash_bytes(prev_hash) + canonical_json(event)).hex()
