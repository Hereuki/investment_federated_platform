"""Signed tokens of the platform: compact JWTs with one fixed algorithm, EdDSA (Ed25519).

Internal module. Services use ifp_common.assertion, ifp_common.session and
ifp_common.envelope, which build on this.

The format is the standard one (RFC 7515 compact form, RFC 8037 for EdDSA): three base64url
parts without padding, header.claims.signature. A token made here verifies with PyJWT and
the other way round; the unit tests show both directions.

Only one algorithm exists in this code. A token that names another one ("none", HS256,
RS256, ...) is refused when its header is read, before any key is looked at. There is no
code path that could check it.

Everything is strict on purpose:
- base64url without "=" padding and in its one canonical spelling;
- a header with exactly the fields alg, typ and kid;
- JSON objects without repeated keys;
- a size limit before anything is parsed.
"""

from __future__ import annotations

import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ifp_common import _b64

ALG = "EdDSA"
MAX_TOKEN_CHARS = 8192
_HEADER_FIELDS = frozenset({"alg", "typ", "kid"})


class TokenFormatError(Exception):
    """The token is not a well-formed token of this platform. The message is for logs and
    tests; it never holds token content."""


def b64url_encode(data: bytes) -> str:
    """base64url without padding (tokens.md, "Terms")."""
    return _b64.encode(data)


def b64url_decode(text: str) -> bytes:
    """Strict base64url: no padding, no other characters, canonical spelling only."""
    try:
        return _b64.decode(text)
    except ValueError as exc:
        raise TokenFormatError(str(exc)) from exc


def _no_repeated_keys(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise TokenFormatError("a JSON object repeats a key")
        out[key] = value
    return out


def _refuse_constant(name: str) -> object:
    raise TokenFormatError("a JSON number is not finite")


def json_object(data: bytes) -> dict:
    """Strict JSON: one object, no repeated key, no NaN or Infinity."""
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_no_repeated_keys,
                           parse_constant=_refuse_constant)
    except TokenFormatError:
        raise
    except (ValueError, RecursionError) as exc:
        raise TokenFormatError("not JSON") from exc
    if not isinstance(value, dict):
        raise TokenFormatError("not a JSON object")
    return value


def _json_bytes(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def encode(typ: str, kid: str, claims: dict, key: Ed25519PrivateKey) -> str:
    """Sign `claims`. The header is {"alg": "EdDSA", "typ": typ, "kid": kid}."""
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("a token is signed with an Ed25519 private key")
    header = {"alg": ALG, "typ": typ, "kid": kid}
    signing_input = b64url_encode(_json_bytes(header)) + "." + b64url_encode(_json_bytes(claims))
    signature = key.sign(signing_input.encode("ascii"))
    return signing_input + "." + b64url_encode(signature)


def split(token: object, max_chars: int = MAX_TOKEN_CHARS) -> tuple[dict, str, str, str]:
    """The header of a token and its three parts, with nothing verified yet.

    Refuses a token that is too long, has not three parts, or whose header is not exactly
    {"alg": "EdDSA", "typ": <text>, "kid": <text>}.
    """
    if not isinstance(token, str) or not token:
        raise TokenFormatError("no token")
    if len(token) > max_chars:
        raise TokenFormatError("the token is too long")
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenFormatError("not three parts")
    header = json_object(b64url_decode(parts[0]))
    if set(header) != _HEADER_FIELDS:
        raise TokenFormatError("the header has other fields than alg, typ and kid")
    if header["alg"] != ALG:
        raise TokenFormatError("the algorithm is not EdDSA")
    if not isinstance(header["typ"], str) or not isinstance(header["kid"], str):
        raise TokenFormatError("typ and kid are text")
    return header, parts[0], parts[1], parts[2]


def verify(parts: tuple[dict, str, str, str], key: Ed25519PublicKey) -> dict:
    """Check the signature of a token taken apart by split(). Returns the claims."""
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError("a token is checked with an Ed25519 public key")
    _, header_part, claims_part, signature_part = parts
    signature = b64url_decode(signature_part)
    if len(signature) != 64:
        raise TokenFormatError("the signature has the wrong length")
    try:
        key.verify(signature, (header_part + "." + claims_part).encode("ascii"))
    except InvalidSignature as exc:
        raise TokenFormatError("the signature does not verify") from exc
    return json_object(b64url_decode(claims_part))


def peek_claims(token: object) -> dict:
    """The claims of a token WITHOUT any check. Only for a log line about a refused token:
    nothing read this way may be trusted or acted on."""
    try:
        _, _, claims_part, _ = split(token)
        return json_object(b64url_decode(claims_part))
    except Exception:
        return {}


def is_int(value: object) -> bool:
    """A JSON whole number (true and false are not numbers here)."""
    return isinstance(value, int) and not isinstance(value, bool)


def now_seconds() -> int:
    """The current time in whole seconds since 1970, from the shared clock."""
    from ifp_common import clock

    return int(clock.now().timestamp())
