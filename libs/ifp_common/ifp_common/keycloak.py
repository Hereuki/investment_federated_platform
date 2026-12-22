"""Keycloak tokens (tokens.md, sections 2 and 8.7).

Keycloak says who a person (or a registered system) is and what they are entitled to. Its
tokens stop at four services: ask-service, session-service, oversight-service and
xregion-broker. Every one of them checks a token with KeycloakVerifier and reads the
entitlements with entitlements_from_claims, and with nothing else.

    verifier = KeycloakVerifier(
        issuer="http://localhost:8082/realms/ifp",          # KEYCLOAK_ISSUER, never fetched
        jwks_source="http://keycloak:8080",                  # KEYCLOAK_INTERNAL_URL, or a callable
        audience="ifp-platform-eu",                          # PLATFORM_AUDIENCE
        allowed_azp=["ifp-portal-eu", "sys-sample-dashboard"],
    )
    claims = await verifier.verify(token)                   # the checks of section 2.5
    entitlements = entitlements_from_claims(claims)          # section 2.4

The checks, in the order of section 2.5:

    token present                                    401 unauthenticated
    RS256 signature against the JWKS; iss; exp       401 keycloak_token_invalid
    aud contains this cell's platform audience       401 keycloak_wrong_audience
    azp is an allowed client                         403 keycloak_client_not_allowed
    the JWKS cannot be fetched and none is held      503 identity_unavailable

The JWKS is kept `cache_seconds` (600 by default) and read again once when a token names a
key id that is not in it (at most once every FORCED_REREAD_SECONDS, so that tokens with made-up
key ids cannot make this service hammer Keycloak). A JWKS older than `cache_seconds` is not
used: when Keycloak cannot be reached after that, tokens are refused with 503.

Times are read from the shared clock (ifp_common.clock), with a leeway of 5 seconds.

This module does not load FastAPI; require_person() loads it when it is called.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx
import jwt

from ifp_common import _jws
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

ALGORITHM = "RS256"
LEEWAY_SECONDS = 5
DEFAULT_CACHE_SECONDS = 600
FORCED_REREAD_SECONDS = 10.0
FETCH_TIMEOUT_SECONDS = 5.0
MAX_TOKEN_CHARS = 16 * 1024  # a person in about 200 groups has a token of about 7 KB
MAX_JWKS_BYTES = 256 * 1024
CERTS_PATH = "/realms/ifp/protocol/openid-connect/certs"
DEFAULT_MAX_AUTH_AGE_SECONDS = 900

GROUP_PREFIXES = {
    "/roles/": "roles",
    "/regions/": "regions",
    "/mandates/": "mandates",
    "/restricted-lists/": "restricted_lists",
}

UNAUTHENTICATED_MESSAGE = "Sign-in is required."
INVALID_MESSAGE = "The sign-in token is not valid. Sign in again."
WRONG_AUDIENCE_MESSAGE = "The sign-in token was not issued for this part of the platform."
CLIENT_NOT_ALLOWED_MESSAGE = "The sign-in token was obtained by an application that is not allowed here."
IDENTITY_UNAVAILABLE_MESSAGE = "The identity service cannot be reached at the moment."
FRESH_SIGN_IN_MESSAGE = "This action needs a recent sign-in. Sign in again."

JwksSource = "str | Callable[[], Awaitable[dict]]"


def _monotonic() -> float:  # one place, so that tests can move this clock
    return time.monotonic()


@dataclass(frozen=True)
class KeycloakClaims:
    """The checked claims of a Keycloak token (tokens.md, 2.3)."""

    sub: str
    azp: str
    preferred_username: str | None
    name: str | None
    auth_time: int | None
    exp: int
    groups: list[str]
    system: str | None  # the claim ifp_system: only on a registered system's token
    raw: dict = field(repr=False)


@dataclass(frozen=True)
class Entitlements:
    """What a person may do, read from their group paths (tokens.md, 2.4)."""

    roles: list[str]
    regions: list[str]
    mandates: list[str]
    restricted_lists: list[str]
    walls: list[str]

    def as_dict(self) -> dict:
        """Exactly the object of tokens.md, 2.4 (and the field `entitlements` of the policy
        input, api/opa-policy.md, 5.1)."""
        return {"roles": list(self.roles), "regions": list(self.regions), "mandates": list(self.mandates),
                "restricted_lists": list(self.restricted_lists), "walls": list(self.walls)}


def entitlements_from_claims(claims: KeycloakClaims) -> Entitlements:
    """Section 2.4: /roles/<role>, /regions/<REGION>, /mandates/<id>, /restricted-lists/<id>.
    Paths with any other prefix, and deeper paths, are ignored. No ifp_groups claim means no
    entitlement at all. Each list is sorted and has no repeats; `walls` is the mandates and
    the restricted lists together. Whether a wall counts in a cell (policy/walls.yaml) is for
    the caller to decide."""
    found: dict[str, set[str]] = {key: set() for key in GROUP_PREFIXES.values()}
    for path in claims.groups:
        if not isinstance(path, str):
            continue
        for prefix, key in GROUP_PREFIXES.items():
            if path.startswith(prefix):
                rest = path[len(prefix):]
                if rest and "/" not in rest:
                    found[key].add(rest)
                break
    return Entitlements(
        roles=sorted(found["roles"]),
        regions=sorted(found["regions"]),
        mandates=sorted(found["mandates"]),
        restricted_lists=sorted(found["restricted_lists"]),
        walls=sorted(found["mandates"] | found["restricted_lists"]),
    )


def require_fresh_sign_in(claims: KeycloakClaims, max_age_seconds: int = DEFAULT_MAX_AUTH_AGE_SECONDS) -> None:
    """Section 2.5: where a recent sign-in is required, now - auth_time is at most
    `max_age_seconds` (900). No auth_time, or one in the future: refused as well."""
    now = _jws.now_seconds()
    auth_time = claims.auth_time
    if auth_time is None or auth_time > now + LEEWAY_SECONDS or now - auth_time > max_age_seconds:
        raise IfpError(403, "fresh_sign_in_required", FRESH_SIGN_IN_MESSAGE)


def _unauthenticated() -> IfpError:
    return IfpError(401, "unauthenticated", UNAUTHENTICATED_MESSAGE)


def _invalid(why: str) -> IfpError:
    # Signature, issuer and expiry share one code (section 2.5); the log line says which.
    log_event("keycloak_token_check_failed", "warning", why=why)
    return IfpError(401, "keycloak_token_invalid", INVALID_MESSAGE)


def _unavailable() -> IfpError:
    return IfpError(503, "identity_unavailable", IDENTITY_UNAVAILABLE_MESSAGE)


def _audiences(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _check_jwks(document: object) -> dict:
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("a JWKS is an object with a list keys")
    return document


class KeycloakVerifier:
    """Checks Keycloak tokens for one cell. Make one at start and keep it: it holds the JWKS."""

    def __init__(self, issuer: str, jwks_source, audience: str, allowed_azp: list[str],
                 cache_seconds: int = DEFAULT_CACHE_SECONDS, *, transport: httpx.AsyncBaseTransport | None = None):
        if not isinstance(issuer, str) or not issuer:
            raise ValueError("the issuer is KEYCLOAK_ISSUER")
        if not isinstance(audience, str) or not audience:
            raise ValueError("the audience is PLATFORM_AUDIENCE")
        if cache_seconds < 1:
            raise ValueError("the JWKS is kept at least one second")
        self.issuer = issuer
        self.audience = audience
        self.allowed_azp = list(allowed_azp)
        self.cache_seconds = cache_seconds
        if isinstance(jwks_source, str):
            self._url = jwks_source.rstrip("/") + CERTS_PATH
            self._source = None
        elif callable(jwks_source):
            self._url = None
            self._source = jwks_source
        else:
            raise ValueError("jwks_source is a Keycloak address or an async callable returning the JWKS")
        self._transport = transport
        self._jwks: dict | None = None
        self._fetched_at = 0.0
        self._last_forced = -FORCED_REREAD_SECONDS
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- the JWKS

    async def _fetch_document(self) -> dict:
        if self._source is not None:
            return _check_jwks(await self._source())
        async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False,
                                     transport=self._transport) as client:
            response = await client.get(self._url)
        if response.status_code != 200 or len(response.content) > MAX_JWKS_BYTES:
            raise ValueError("Keycloak did not hand out its keys")
        return _check_jwks(response.json())

    def _fresh(self) -> bool:
        return self._jwks is not None and _monotonic() - self._fetched_at <= self.cache_seconds

    async def _refresh(self) -> dict:
        """Fetch the JWKS now. Raises 503 identity_unavailable if that fails and no JWKS of
        the last `cache_seconds` is held (then that one is kept and returned)."""
        try:
            document = await self._fetch_document()
        except Exception as exc:  # unreachable, a wrong answer, a failing callable
            log_event("keycloak_jwks_unavailable", "warning", exception=type(exc).__name__,
                      cached=self._fresh())
            if self._fresh():
                return self._jwks
            raise _unavailable() from None
        self._jwks, self._fetched_at = document, _monotonic()
        return document

    async def jwks(self, *, force: bool = False) -> dict:
        """The JWKS document as Keycloak hands it out: kept `cache_seconds`, fetched again
        when older or when `force` is given. 503 identity_unavailable when none can be had."""
        async with self._lock:
            if force or not self._fresh():
                return await self._refresh()
            return self._jwks

    async def ready(self) -> bool:
        """For /readyz: a JWKS is held or can be fetched."""
        try:
            await self.jwks()
            return True
        except IfpError:
            return False

    async def _public_key(self, kid: str):
        document = await self.jwks()
        found = _find_key(document, kid)
        if found is None:
            # A key id we do not know: perhaps Keycloak has a new key. Read once more, unless
            # that was done a moment ago.
            async with self._lock:
                if _monotonic() - self._last_forced >= FORCED_REREAD_SECONDS:
                    self._last_forced = _monotonic()
                    document = await self._refresh()
                else:
                    document = self._jwks or document
            found = _find_key(document, kid)
        if found is None:
            raise _invalid("unknown_key")
        return found

    # ---------------------------------------------------------------- the token

    async def verify(self, token: str | None, allowed_azp: list[str] | None = None) -> KeycloakClaims:
        """The checks of tokens.md, 2.5, in that order. `allowed_azp` replaces the list of
        allowed clients for this one call (POST /v1/xregion-sessions)."""
        if token is None or token == "":
            raise _unauthenticated()
        if not isinstance(token, str) or len(token) > MAX_TOKEN_CHARS:
            raise _invalid("malformed")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise _invalid("malformed") from None
        if header.get("alg") != ALGORITHM or not isinstance(header.get("kid"), str):
            raise _invalid("algorithm")
        key = await self._public_key(header["kid"])
        try:
            raw = jwt.decode(
                token, key, algorithms=[ALGORITHM],
                # Times, issuer and audience are checked below, against the shared clock and
                # in the order of section 2.5.
                options={"verify_signature": True, "verify_exp": False, "verify_nbf": False,
                         "verify_iat": False, "verify_aud": False, "verify_iss": False, "require": []},
            )
        except jwt.PyJWTError:
            raise _invalid("signature") from None
        if raw.get("iss") != self.issuer:
            raise _invalid("issuer")
        now = _jws.now_seconds()
        exp, iat, nbf = raw.get("exp"), raw.get("iat"), raw.get("nbf")
        if not _jws.is_int(exp) or now > exp + LEEWAY_SECONDS:
            raise _invalid("expired")
        if (iat is not None and (not _jws.is_int(iat) or iat > now + LEEWAY_SECONDS)) or \
                (nbf is not None and (not _jws.is_int(nbf) or nbf > now + LEEWAY_SECONDS)):
            raise _invalid("not_yet_valid")
        sub = raw.get("sub")
        if not isinstance(sub, str) or not sub:
            raise _invalid("no_subject")
        if self.audience not in _audiences(raw.get("aud")):
            raise IfpError(401, "keycloak_wrong_audience", WRONG_AUDIENCE_MESSAGE)
        azp = raw.get("azp")
        allowed = self.allowed_azp if allowed_azp is None else list(allowed_azp)
        if not isinstance(azp, str) or azp not in allowed:
            raise IfpError(403, "keycloak_client_not_allowed", CLIENT_NOT_ALLOWED_MESSAGE)
        groups = raw.get("ifp_groups")
        auth_time = raw.get("auth_time")
        system = raw.get("ifp_system")
        name, username = raw.get("name"), raw.get("preferred_username")
        return KeycloakClaims(
            sub=sub,
            azp=azp,
            preferred_username=username if isinstance(username, str) else None,
            name=name if isinstance(name, str) else None,
            auth_time=auth_time if _jws.is_int(auth_time) else None,
            exp=exp,
            groups=[item for item in groups if isinstance(item, str)] if isinstance(groups, list) else [],
            system=system if isinstance(system, str) and system else None,
            raw=raw,
        )


def _find_key(document: dict | None, kid: str):
    """The RSA public key of `kid` in a JWKS, or None."""
    for entry in (document or {}).get("keys", []):
        if not isinstance(entry, dict) or entry.get("kid") != kid:
            continue
        if entry.get("kty") != "RSA" or entry.get("use", "sig") != "sig" or entry.get("alg", ALGORITHM) != ALGORITHM:
            continue
        try:
            return jwt.PyJWK(entry, algorithm=ALGORITHM).key
        except jwt.PyJWTError:
            return None
    return None


def session_service_jwks(url: str, signer=None, *, transport: httpx.AsyncBaseTransport | None = None
                         ) -> Callable[[], Awaitable[dict]]:
    """For ask-service and oversight-service, which have no network to Keycloak: a JWKS
    source that asks session-service (GET <url>/v1/keycloak/jwks, api/session-service.md, 5.1)
    with a fresh service assertion. `signer`: an AssertionSigner (default: this service's)."""
    from ifp_common.http import ServiceClient

    client = ServiceClient("session-service", url, timeout=FETCH_TIMEOUT_SECONDS, signer=signer, transport=transport)

    async def fetch() -> dict:
        response = await client.request("GET", "/v1/keycloak/jwks")
        if response.status_code != 200:
            raise ValueError("session-service did not hand out Keycloak's keys")
        return _check_jwks(response.json())

    return fetch


def require_person(*, allowed_azp: list[str] | None = None):
    """A FastAPI dependency: the Keycloak token of the request (Authorization: Bearer),
    checked with app.state.keycloak (a KeycloakVerifier). Returns KeycloakClaims.

    The service assertion of the request is checked first (ifp_common.deps.caller_of), so a
    Keycloak token is never looked at for a caller that did not identify itself. A refused
    token is logged and, where the service has app.state.audit, audited as call.refused.
    Put require_caller(...) on the same route: it holds the route's allow-list.
    """
    from fastapi import Request

    from ifp_common import deps

    async def dependency(request: Request) -> KeycloakClaims:
        caller = await deps.caller_of(request)
        token, well_formed = deps.bearer_token(request)
        verifier = getattr(request.app.state, "keycloak", None)
        try:
            if verifier is None:
                raise _unavailable()
            if not well_formed:
                raise _invalid("malformed")
            claims = await verifier.verify(token, allowed_azp)
        except IfpError as error:
            await deps._refused(request, "keycloak", error, caller=caller)
            raise
        return claims

    # FastAPI reads the annotations to know what to pass. Request is imported here, not at the
    # top of this module (which does not load FastAPI), so it is given as the class itself.
    dependency.__annotations__ = {"request": Request, "return": KeycloakClaims}
    return dependency
