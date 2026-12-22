"""The person's exchanged Keycloak token (tokens.md, 2.5), checked with Keycloak's public keys
fetched from session-service (api/ask-service.md, section 4). Like session-service's
app/keycloak.py; both move to ifp_common.keycloak when the library has it."""

from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from fastapi import Request

from ifp_common.deps import bearer_token
from ifp_common.errors import IfpError

LEEWAY_SECONDS = 5


@dataclass(frozen=True)
class Person:
    sub: str
    token: str


def _invalid() -> IfpError:
    return IfpError(401, "keycloak_token_invalid", "The identity token is not valid.")


class KeycloakKeys:
    def __init__(self, session_client, issuer: str, audience: str, azp: str, cache_seconds: int):
        self.session_client, self.issuer, self.audience, self.azp = session_client, issuer, audience, azp
        self.cache_seconds = cache_seconds
        self._doc: dict | None = None
        self._at = 0.0

    async def jwks(self, *, force: bool = False) -> dict:
        if force or self._doc is None or time.monotonic() - self._at > self.cache_seconds:
            try:
                response = await self.session_client.request("GET", "/v1/keycloak/jwks")
                document = response.json() if response.status_code == 200 else None
                if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
                    raise ValueError("shape")
                self._doc, self._at = document, time.monotonic()
            except (IfpError, ValueError):
                if self._doc is None:
                    raise IfpError(503, "identity_unavailable", "The identity keys cannot be fetched.") from None
        return self._doc

    async def _key(self, kid: str):
        for force in (False, True):
            if force and time.monotonic() - self._at < 5:
                break
            for key in (await self.jwks(force=force))["keys"]:
                if key.get("kid") == kid and key.get("use", "sig") == "sig":
                    return jwt.PyJWK(key, algorithm="RS256").key
        raise _invalid()

    async def person(self, request: Request) -> Person:
        token, well_formed = bearer_token(request)
        if not well_formed:
            raise _invalid()
        if not token:
            raise IfpError(401, "unauthenticated", "Sign-in is required.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise _invalid() from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise _invalid()
        key = await self._key(header["kid"])
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, leeway=LEEWAY_SECONDS,
                                options={"verify_aud": False, "require": ["exp", "iat", "iss", "sub"]})
        except jwt.PyJWTError:
            raise _invalid() from None
        aud = claims.get("aud")
        aud = [aud] if isinstance(aud, str) else (aud if isinstance(aud, list) else [])
        if self.audience not in aud:
            raise IfpError(401, "keycloak_wrong_audience", "The identity token is not meant for this platform.")
        if claims.get("azp") != self.azp:
            raise IfpError(403, "keycloak_client_not_allowed", "The identity token was obtained by a client that is not allowed.")
        return Person(sub=str(claims["sub"]), token=token)
