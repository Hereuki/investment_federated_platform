"""Service assertions (tokens.md, sections 1 and 8.5).

A service assertion proves which service is calling. It is a JWT signed with the caller's
own Ed25519 key, valid for 60 seconds and for one use, bound to the called service, the
cell, the HTTP method and the path. It travels in the header X-IFP-Assertion.

Caller side:   make_assertion(audience, method, path)
Callee side:   verify_assertion(token, method, path, keyset)   checks 1 to 7 of section 1.2
               check_allowed(caller, allowed)                   check 8
               require_caller("ask-service", "agent-*")         both, as a FastAPI dependency

Two cells are named in an assertion, and they differ in the calls to and from
xregion-broker (api/xregion-broker.md, 5.1):

    the key id (header "kid")   names the cell of the KEY that signed: the caller's cell
    the claim "cell"            names the cell of the CALLED service: eu, us or global

    a cell service to a service of its cell    kid eu.ask-service.assertion       cell "eu"
    a cell service to xregion-broker           kid eu.ask-service.assertion       cell "global"
    xregion-broker to a service of a cell      kid us.xregion-broker.assertion    cell "us"

This module does not load FastAPI; require_caller() loads it when it is called.
"""

from __future__ import annotations

import os
import re
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _jws, keys
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet

HEADER = "X-IFP-Assertion"
TYP = "ifp-sa+jwt"
LIFETIME_SECONDS = 60
LEEWAY_SECONDS = 5
REPLAY_KEEP_SECONDS = 70
MAX_ASSERTION_CHARS = 2048
GLOBAL_CELL = "global"  # IFP_CELL of the services that exist once (xregion-broker)
CLAIM_CELLS = keys.CELLS + (GLOBAL_CELL,)  # what the claim "cell" may say

_CLAIMS = frozenset({"iss", "aud", "cell", "iat", "exp", "jti", "mth", "pth"})
_JTI = re.compile(r"^[0-9a-f]{32}$")
_METHOD = re.compile(r"^[A-Z]{3,10}$")

MISSING_MESSAGE = "The calling service did not identify itself."
INVALID_MESSAGE = "The calling service could not be identified."
EXPIRED_MESSAGE = "The calling service's proof of identity is too old or not valid yet."
AUDIENCE_MESSAGE = "This call was addressed to another service."
CELL_MESSAGE = "This credential belongs to the other cell."
REPLAYED_MESSAGE = "This call was already made once."
NOT_ALLOWED_MESSAGE = "The calling service may not use this path."


@dataclass(frozen=True)
class Caller:
    """The service that made a call, as its checked assertion says."""

    identity: str  # iss
    jti: str
    cell: str | None = None  # the cell of the key that signed: the caller's cell


def _own(name: str) -> str:
    value = (os.environ.get(name) or "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set; every service has it (ifp_common.settings)")
    return value


def _check_request_line(method: str, path: str) -> tuple[str, str]:
    if not isinstance(method, str) or not _METHOD.fullmatch(method.upper()):
        raise ValueError("an HTTP method is letters only")
    if not isinstance(path, str) or not path.startswith("/") or "?" in path or "#" in path:
        raise ValueError('a path starts with "/" and has no query string')
    return method.upper(), path


# ------------------------------------------------------------------ caller side


class AssertionSigner:
    """Makes assertions in the name of one identity with one key. A service has one for its
    whole life; xregion-broker has one per cell.

    `cell` is the cell of the key: it goes into the key id. make() writes the same cell
    into the claim "cell" unless it is told the called service's cell.
    """

    def __init__(self, identity: str, cell: str, key: Ed25519PrivateKey):
        self.kid = keys.make_kid(cell, identity, "assertion")
        if not isinstance(key, Ed25519PrivateKey):
            raise TypeError("an assertion is signed with an Ed25519 private key")
        self.identity = identity
        self.cell = cell
        self._key = key

    @classmethod
    def from_env(cls, keys_dir: str | None = None, *, cell: str | None = None) -> "AssertionSigner":
        """The signer of this service: IFP_SERVICE, IFP_CELL and <keys_dir>/own/assertion.key.

        A service whose IFP_CELL is "global" (xregion-broker) has one key per cell and names
        the one it wants with `cell`: the key is <keys_dir>/<cell>/own/assertion.key.
        """
        own_cell = _own("IFP_CELL")
        if own_cell == GLOBAL_CELL:
            if cell not in keys.CELLS:
                raise ValueError("a service of the global cell names the cell whose key it signs with: eu or us")
            return cls(_own("IFP_SERVICE"), cell, keys.own_private_key("assertion", keys.cell_keys_dir(cell, keys_dir)))
        if cell is not None and cell != own_cell:
            raise ValueError("a service of a cell has one key: the key of its own cell")
        return cls(_own("IFP_SERVICE"), own_cell, keys.own_private_key("assertion", keys_dir))

    def make(self, audience: str, method: str, path: str, *, cell: str | None = None) -> str:
        """A new assertion for one request to `audience` (an identity, without cell suffix).

        `cell` is the cell of the called service (the claim "cell"): the cell of the key by
        default, "global" for a call to xregion-broker. Nothing else is possible: a service
        of one cell never calls the other cell.
        """
        method, path = _check_request_line(method, path)
        if not isinstance(audience, str) or not audience:
            raise ValueError("the audience is the identity of the called service")
        called_cell = self.cell if cell is None else cell
        if called_cell not in (self.cell, GLOBAL_CELL):
            raise ValueError('the called cell is the cell of the signing key, or "global"')
        now = _jws.now_seconds()
        claims = {
            "iss": self.identity,
            "aud": audience,
            "cell": called_cell,
            "iat": now,
            "exp": now + LIFETIME_SECONDS,
            "jti": secrets.token_hex(16),
            "mth": method,
            "pth": path,
        }
        token = _jws.encode(TYP, self.kid, claims, self._key)
        if len(token) > MAX_ASSERTION_CHARS:
            # Every verifier refuses a longer one, so it is not made.
            raise ValueError(f"the path is too long: an assertion has at most {MAX_ASSERTION_CHARS} characters")
        return token


def make_assertion(audience: str, method: str, path: str, *, cell: str | None = None,
                   keys_dir: str | None = None) -> str:
    """A new assertion signed with this service's assertion key; iss = IFP_SERVICE.

    `cell` is the cell of the called service and defaults to IFP_CELL.

    - A service of a cell signs with <keys_dir>/own/assertion.key. It passes cell="global"
      when it calls xregion-broker, and nothing otherwise.
    - xregion-broker (IFP_CELL=global) always passes the called cell: it has one key per
      cell and signs with <keys_dir>/<cell>/own/assertion.key.
    """
    own_cell = _own("IFP_CELL")
    if own_cell == GLOBAL_CELL:
        if cell not in keys.CELLS:
            raise ValueError("a service of the global cell names the cell it calls: eu or us")
        return AssertionSigner.from_env(keys_dir, cell=cell).make(audience, method, path)
    return AssertionSigner.from_env(keys_dir).make(audience, method, path, cell=cell)


# ------------------------------------------------------------------ callee side


class ReplayCache:
    """The one-time ids seen lately, in memory (check 7). Each is kept for 70 seconds: an
    assertion can be accepted for at most 60 seconds plus the leeway on both ends.

    One cache per process. A service that runs several worker processes has one cache per
    worker; the contracts run one worker per container.
    """

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()
        self._next_sweep = 0

    def first_use(self, jti: str, now: int, keep_until: int) -> bool:
        """True the first time an id is shown, False every later time."""
        with self._lock:
            if now >= self._next_sweep:
                for old in [key for key, until in self._seen.items() if until < now]:
                    del self._seen[old]
                self._next_sweep = now + 10
            until = self._seen.get(jti)
            if until is not None and until >= now:
                return False
            self._seen[jti] = keep_until
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)


_process_replay_cache = ReplayCache()


def _refuse(status: int, code: str, message: str) -> IfpError:
    return IfpError(status, code, message)


def verify_assertion(
    token: str | None,
    method: str,
    path: str,
    keyset: KeySet | Mapping[str, KeySet],
    *,
    audience: str | None = None,
    cell: str | None = None,
    replay: ReplayCache | None = None,
) -> Caller:
    """Checks 1 to 7 of tokens.md, section 1.2, in that order. Returns the caller.

    `audience` is the verifier's own identity (default IFP_SERVICE), `cell` its cell (default
    IFP_CELL). `replay` is the cache of one-time ids (default: the cache of this process).
    Raises IfpError with the code of the first check that fails.

    `keyset` is the key set of the verifier's cell. A service of a cell accepts only keys of
    its own cell. xregion-broker (cell "global") gives the key sets of both cells,
    {"eu": KeySet, "us": KeySet} (ifp_common.keys.load_keysets): the key id says which one
    is used, and Caller.cell says which cell the caller belongs to.
    """
    own_identity = audience or _own("IFP_SERVICE")
    own_cell = cell or _own("IFP_CELL")
    if own_cell not in CLAIM_CELLS:
        raise ValueError("a cell is eu, us or global")
    method, path = _check_request_line(method, path)

    # 1: present
    if token is None or token == "":
        raise _refuse(401, "assertion_missing", MISSING_MESSAGE)

    # 2: well-formed, EdDSA, the right type, a known key of the issuer, a valid signature
    try:
        parts = _jws.split(token, MAX_ASSERTION_CHARS)
    except _jws.TokenFormatError:
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE) from None
    header = parts[0]
    if header["typ"] != TYP:
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    kid = keys.parse_kid(header["kid"])
    if kid is None or kid[2] != "assertion":
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    if isinstance(keyset, Mapping):
        keyset = keyset.get(kid[0])
        if not isinstance(keyset, KeySet) or keyset.cell != kid[0]:
            raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)  # no keys of that cell are held
    elif kid[0] != keyset.cell:
        # A key of the other cell. Its public key is not held here, so the signature cannot
        # be checked; the credential is refused as what it says it is (README, "choices").
        raise _refuse(403, "wrong_cell", CELL_MESSAGE)
    found = keyset.find(header["kid"])
    if found is None or found[0].use != "assertion":
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    try:
        claims = _jws.verify(parts, found[1])
    except _jws.TokenFormatError:
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE) from None
    if set(claims) != _CLAIMS:
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    for name in ("iss", "aud", "cell", "jti", "mth", "pth"):
        if not isinstance(claims[name], str):
            raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    if not _jws.is_int(claims["iat"]) or not _jws.is_int(claims["exp"]) or not _JTI.fullmatch(claims["jti"]):
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)
    if claims["iss"] != found[0].identity:
        # Signed with the key of one identity in the name of another.
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)

    # 3: at most 60 seconds long, not from the future, not passed (leeway 5 seconds)
    now = _jws.now_seconds()
    lifetime = claims["exp"] - claims["iat"]
    if lifetime <= 0 or lifetime > LIFETIME_SECONDS:
        raise _refuse(401, "assertion_expired", EXPIRED_MESSAGE)
    if claims["iat"] > now + LEEWAY_SECONDS or now > claims["exp"] + LEEWAY_SECONDS:
        raise _refuse(401, "assertion_expired", EXPIRED_MESSAGE)

    # 4: addressed to this service
    if claims["aud"] != own_identity:
        raise _refuse(401, "assertion_wrong_audience", AUDIENCE_MESSAGE)

    # 5: made out for this cell. A service of a cell also takes only keys of its own cell;
    # the global cell has no keys of its own and takes the keys of either cell.
    if claims["cell"] != own_cell or (own_cell != GLOBAL_CELL and keyset.cell != own_cell):
        raise _refuse(403, "wrong_cell", CELL_MESSAGE)

    # 6: this method and path
    if claims["mth"] != method or claims["pth"] != path:
        raise _refuse(401, "assertion_invalid", INVALID_MESSAGE)

    # 7: not seen before
    cache = replay if replay is not None else _process_replay_cache
    keep_until = max(now + REPLAY_KEEP_SECONDS, claims["exp"] + LEEWAY_SECONDS + 1)
    if not cache.first_use(claims["jti"], now, keep_until):
        raise _refuse(401, "assertion_replayed", REPLAYED_MESSAGE)

    return Caller(identity=claims["iss"], jti=claims["jti"], cell=keyset.cell)


def is_allowed(identity: str, allowed: tuple[str, ...] | list[str]) -> bool:
    """True if `identity` is on an allow-list. A name ending in "*" matches a prefix."""
    for name in allowed:
        if name.endswith("*"):
            if len(name) > 1 and identity.startswith(name[:-1]):
                return True
        elif identity == name:
            return True
    return False


def check_allowed(caller: Caller, allowed: tuple[str, ...] | list[str]) -> None:
    """Check 8 of tokens.md, section 1.2: the caller is on the route's allow-list."""
    if not is_allowed(caller.identity, allowed):
        raise _refuse(403, "caller_not_allowed", NOT_ALLOWED_MESSAGE)


def require_caller(*allowed: str):
    """A FastAPI dependency that runs verify_assertion on the request and then check 8
    against `allowed`, and returns the Caller.

        @app.post("/v1/sessions")
        async def open_session(caller: Caller = Depends(require_caller("ask-service"))): ...
    """
    from ifp_common import deps  # loads FastAPI

    return deps.require_caller(*allowed)
