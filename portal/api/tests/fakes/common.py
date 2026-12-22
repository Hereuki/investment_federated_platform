"""What both fakes share: the settings and the check of a Keycloak token (tokens.md, 2.5)."""

import os
import time

import httpx
import jwt
from fastapi import Request

from ifp_common.errors import IfpError
from ifp_common.settings import BaseSettings

ISSUER = os.environ.get("KEYCLOAK_ISSUER", "http://localhost:8082/realms/ifp")


class Settings(BaseSettings):
    pass


def settings_from_env() -> Settings:
    from ifp_common import settings as ifp_settings

    return ifp_settings.load(Settings)


class KeycloakKeys:
    """Keycloak's JWKS, kept 10 minutes; `fetch` is an async callable returning the document."""

    def __init__(self, fetch):
        self._fetch, self._doc, self._at = fetch, None, 0.0

    async def key(self, kid: str):
        for force in (False, True):
            if force or self._doc is None or time.monotonic() - self._at > 600:
                try:
                    self._doc, self._at = await self._fetch(), time.monotonic()
                except (httpx.HTTPError, IfpError) as exc:
                    raise IfpError(503, "identity_unavailable", "Keycloak's keys cannot be fetched.") from exc
            for key in self._doc.get("keys", []):
                if key.get("kid") == kid:
                    return jwt.PyJWK(key).key
        raise IfpError(401, "keycloak_token_invalid", "The person's token is not valid.")


def bearer(request: Request) -> str:
    value = request.headers.get("Authorization", "")
    if not value.startswith("Bearer ") or len(value) < 20:
        raise IfpError(401, "unauthenticated", "No person's token was sent.")
    return value[7:]


async def check_person(request: Request, keys: KeycloakKeys, cell: str) -> dict:
    """Signature, iss, exp; aud contains ifp-platform-<cell>; azp is ifp-portal-<cell>."""
    token = bearer(request)
    try:
        kid = jwt.get_unverified_header(token).get("kid", "")
        claims = jwt.decode(
            token, await keys.key(kid), algorithms=["RS256"], issuer=ISSUER, leeway=5, options={"verify_aud": False}
        )
    except jwt.PyJWTError as exc:
        raise IfpError(401, "keycloak_token_invalid", "The person's token is not valid.") from exc
    audience = claims.get("aud")
    audience = audience if isinstance(audience, list) else [audience]
    if f"ifp-platform-{cell}" not in audience:
        raise IfpError(401, "keycloak_wrong_audience", "The person's token is not meant for this platform.")
    if claims.get("azp") != f"ifp-portal-{cell}":
        raise IfpError(403, "keycloak_client_not_allowed", "This client may not call the platform.")
    return claims


def entitlements(claims: dict) -> dict:
    groups = [g for g in claims.get("ifp_groups") or [] if isinstance(g, str)]

    def under(prefix: str) -> list[str]:
        return [g[len(prefix):] for g in groups if g.startswith(prefix)]

    walls = under("/mandates/") + under("/restricted-lists/")
    return {"roles": under("/roles/"), "regions": under("/regions/"), "walls": walls}
