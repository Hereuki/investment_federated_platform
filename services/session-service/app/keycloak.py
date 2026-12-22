"""Keycloak token check (tokens.md, 2.5) and entitlements (2.4).

Shaped like ifp_common.keycloak (tokens.md, 8.7), which the shared library does not have
yet; kept here until it moves there.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

import httpx
import jwt

from ifp_common.errors import IfpError

LEEWAY_SECONDS = 5


@dataclass(frozen=True)
class KeycloakClaims:
    sub: str
    azp: str
    preferred_username: str | None
    name: str | None
    auth_time: int | None
    exp: int
    groups: list
    system: str | None
    raw: dict


@dataclass(frozen=True)
class Entitlements:
    roles: list
    regions: list
    mandates: list
    restricted_lists: list
    walls: list

    def as_dict(self) -> dict:
        return {"roles": self.roles, "regions": self.regions, "mandates": self.mandates,
                "restricted_lists": self.restricted_lists, "walls": self.walls}


def entitlements_from_claims(claims: KeycloakClaims, registered_walls: set | None = None) -> Entitlements:
    """Group paths -> entitlements. Other prefixes are ignored. With `registered_walls`, a
    wall counts only if the policy data registers it for this cell."""
    found = {"roles": set(), "regions": set(), "mandates": set(), "restricted_lists": set()}
    prefixes = {"/roles/": "roles", "/regions/": "regions", "/mandates/": "mandates",
                "/restricted-lists/": "restricted_lists"}
    for path in claims.groups:
        if not isinstance(path, str):
            continue
        for prefix, key in prefixes.items():
            rest = path[len(prefix):]
            if path.startswith(prefix) and rest and "/" not in rest:
                found[key].add(rest)
    walls = found["mandates"] | found["restricted_lists"]
    if registered_walls is not None:
        walls &= registered_walls
    return Entitlements(
        roles=sorted(found["roles"]), regions=sorted(found["regions"]), mandates=sorted(found["mandates"]),
        restricted_lists=sorted(found["restricted_lists"]), walls=sorted(walls),
    )


def _invalid() -> IfpError:
    return IfpError(401, "keycloak_token_invalid", "The identity token is not valid.")


class KeycloakVerifier:
    def __init__(self, issuer: str, base_url: str, audience: str, allowed_azp: list, cache_seconds: int = 600):
        self.issuer = issuer
        self.certs_url = base_url.rstrip("/") + "/realms/ifp/protocol/openid-connect/certs"
        self.audience = audience
        self.allowed_azp = list(allowed_azp)
        self.cache_seconds = cache_seconds
        self._jwks: dict | None = None
        self._fetched = 0.0

    async def _fetch(self) -> dict:
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=False, trust_env=False) as client:
                response = await client.get(self.certs_url)
            if response.status_code != 200:
                raise ValueError("status")
            document = response.json()
            if not isinstance(document.get("keys"), list):
                raise ValueError("shape")
        except (httpx.HTTPError, ValueError, json.JSONDecodeError):
            if self._jwks is not None:
                return self._jwks
            raise IfpError(503, "identity_unavailable", "The identity service cannot be reached.") from None
        self._jwks, self._fetched = document, time.monotonic()
        return document

    async def jwks(self, *, force: bool = False) -> dict:
        if force or self._jwks is None or time.monotonic() - self._fetched > self.cache_seconds:
            return await self._fetch()
        return self._jwks

    async def _key_for(self, kid: str):
        for force in (False, True):
            document = await self.jwks(force=force)
            for key in document["keys"]:
                if key.get("kid") == kid and key.get("use", "sig") == "sig":
                    return jwt.PyJWK(key, algorithm="RS256").key
            if force:
                break
            # An unknown key id: read the JWKS again once, unless it was just read.
            if time.monotonic() - self._fetched < 5:
                break
        raise _invalid()

    async def verify(self, token: str | None) -> KeycloakClaims:
        if not token:
            raise IfpError(401, "unauthenticated", "Sign-in is required.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise _invalid() from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise _invalid()
        key = await self._key_for(header["kid"])
        try:
            raw = jwt.decode(
                token, key, algorithms=["RS256"], issuer=self.issuer, leeway=LEEWAY_SECONDS,
                options={"verify_aud": False, "require": ["exp", "iat", "iss", "sub"]},
            )
        except jwt.PyJWTError:
            raise _invalid() from None
        aud = raw.get("aud")
        aud = [aud] if isinstance(aud, str) else (aud if isinstance(aud, list) else [])
        if self.audience not in aud:
            raise IfpError(401, "keycloak_wrong_audience", "The identity token is not meant for this platform.")
        azp = raw.get("azp")
        if azp not in self.allowed_azp:
            raise IfpError(403, "keycloak_client_not_allowed", "The identity token was obtained by a client that is not allowed.")
        groups = raw.get("ifp_groups")
        auth_time = raw.get("auth_time")
        return KeycloakClaims(
            sub=str(raw["sub"]), azp=azp,
            preferred_username=raw.get("preferred_username"), name=raw.get("name"),
            auth_time=auth_time if isinstance(auth_time, int) else None, exp=int(raw["exp"]),
            groups=list(groups) if isinstance(groups, list) else [], system=raw.get("ifp_system"), raw=raw,
        )
