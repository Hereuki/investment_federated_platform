"""The portal's Keycloak client (docs/contracts/api/portal.md, 5 and 9; keycloak-realm.md, 7.4, 9.2).

Addresses are built from two settings and the discovery document is never read:

    the sign-in page (for the browser)   KEYCLOAK_ISSUER + /protocol/openid-connect/auth
    token, logout, public keys           KEYCLOAK_INTERNAL_URL + <realm path> + /protocol/openid-connect/...

Authlib makes the random values, the PKCE pair (S256) and the sign-in address. The calls to the
token address are plain HTTP here, because the portal reacts to Keycloak's exact answers
(portal.md, 5.4). The client secret goes as HTTP Basic and is never logged.

Every failure is a KeycloakError with a kind:

    invalid_grant    Keycloak refused the grant (code, refresh token or subject token)
    client_refused   invalid_client / unauthorized_client: the client or its secret is wrong
    refused          any other refusal (invalid_request, invalid_scope, ...)
    unavailable      not reachable, a time-out, a 5xx, or an answer that is not Keycloak's
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import httpx
import jwt
from authlib.common.security import generate_token
from authlib.oauth2.rfc6749.parameters import prepare_grant_uri
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from django.conf import settings

from ifp_common.logging import log_event

TIMEOUT_SECONDS = 10.0
CHECK_TIMEOUT_SECONDS = 2.0
JWKS_KEEP_SECONDS = 600
LEEWAY_SECONDS = 5
GRANT_TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
TOKEN_TYPE_ACCESS = "urn:ietf:params:oauth:token-type:access_token"

_transport: httpx.BaseTransport | None = None  # tests put a fake Keycloak here
_client: httpx.Client | None = None
_client_lock = threading.Lock()


class KeycloakError(Exception):
    def __init__(self, kind: str, error: str = ""):
        super().__init__(kind)
        self.kind = kind
        self.error = error  # Keycloak's own error code, for the log only


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    id_token: str | None
    expires_in: int


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Tests only: send every Keycloak call to this transport."""
    global _transport, _client
    with _client_lock:
        _transport = transport
        if _client is not None:
            _client.close()
        _client = None
        _JWKS.clear()


def _http() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(timeout=TIMEOUT_SECONDS, transport=_transport, trust_env=False,
                                   follow_redirects=False)
        return _client


def _ifp():
    return settings.IFP


def _endpoint(name: str) -> str:
    return _ifp().realm_url(internal=True) + "/protocol/openid-connect/" + name


def _basic() -> tuple[str, str]:
    ifp = _ifp()
    return ifp.oidc_client_id, ifp.oidc_client_secret.get_secret_value()


# ------------------------------------------------------------------ the browser's sign-in address


def new_random() -> str:
    """A random value for state and nonce (43 characters)."""
    return generate_token(43)


def new_pkce() -> tuple[str, str]:
    """A PKCE verifier (64 characters) and its S256 challenge."""
    verifier = generate_token(64)
    return verifier, create_s256_code_challenge(verifier)


UI_LOCALES = ("en", "fr")


def authorize_url(state: str, nonce: str, challenge: str, fresh: bool, lang: str | None = None) -> str:
    """Step 2 of portal.md, 5.2: the address of Keycloak's sign-in page, as a browser reaches it.

    `lang` (branch 56a, web.md 4.4): the interface language, sent as `ui_locales` so Keycloak's page
    is in the same language; anything but "en" or "fr" is dropped."""
    ifp = _ifp()
    extra = {"nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    if fresh:
        extra["prompt"] = "login"
    if lang in UI_LOCALES:
        extra["ui_locales"] = lang
    return prepare_grant_uri(
        ifp.realm_url(internal=False) + "/protocol/openid-connect/auth",
        client_id=ifp.oidc_client_id,
        response_type="code",
        redirect_uri=ifp.redirect_uri,
        scope="openid",
        state=state,
        **extra,
    )


# ------------------------------------------------------------------ the token address


def _token_call(form: dict) -> dict:
    try:
        response = _http().post(_endpoint("token"), data=form, auth=_basic(),
                                headers={"Accept": "application/json"})
    except httpx.HTTPError:
        raise KeycloakError("unavailable") from None
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.status_code == 200 and isinstance(body, dict) and isinstance(body.get("access_token"), str):
        return body
    if response.status_code >= 500 or not isinstance(body, dict) or not isinstance(body.get("error"), str):
        raise KeycloakError("unavailable")
    error = body["error"]
    if error == "invalid_grant":
        raise KeycloakError("invalid_grant", error)
    if error in ("invalid_client", "unauthorized_client"):
        raise KeycloakError("client_refused", error)
    raise KeycloakError("refused", error[:40])


def _token_set(body: dict) -> TokenSet:
    expires_in = body.get("expires_in")
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token") if isinstance(body.get("refresh_token"), str) else None,
        id_token=body.get("id_token") if isinstance(body.get("id_token"), str) else None,
        expires_in=expires_in if isinstance(expires_in, int) else 0,
    )


def code_swap(code: str, verifier: str) -> TokenSet:
    """Step 4 of portal.md, 5.2."""
    tokens = _token_set(_token_call({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _ifp().redirect_uri,
        "code_verifier": verifier,
    }))
    if not tokens.refresh_token or not tokens.id_token:
        raise KeycloakError("refused", "incomplete_answer")
    return tokens


def refresh(refresh_token: str) -> TokenSet:
    """portal.md, 5.4, step 1."""
    return _token_set(_token_call({"grant_type": "refresh_token", "refresh_token": refresh_token}))


def exchange(subject_token: str, audience: str, scope: str) -> str:
    """keycloak-realm.md, 7.4: the person's access token for a token of one platform audience.
    Used for one call and then dropped; never cached, never stored."""
    body = _token_call({
        "grant_type": GRANT_TOKEN_EXCHANGE,
        "subject_token": subject_token,
        "subject_token_type": TOKEN_TYPE_ACCESS,
        "requested_token_type": TOKEN_TYPE_ACCESS,
        "audience": audience,
        "scope": scope,
    })
    return body["access_token"]


def logout(refresh_token: str) -> bool:
    """portal.md, 5.5: ends the person's Keycloak sign-in session. A failure is logged and does
    not fail the sign-out."""
    try:
        response = _http().post(_endpoint("logout"), data={"refresh_token": refresh_token}, auth=_basic())
        ok = response.status_code in (200, 204)
    except httpx.HTTPError:
        ok = False
    if not ok:
        log_event("keycloak_logout_failed", "warning")
    return ok


# ------------------------------------------------------------------ the public keys and the checks


class _JwksCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._document: dict | None = None
        self._at = 0.0

    def clear(self) -> None:
        with self._lock:
            self._document, self._at = None, 0.0

    def _fetch(self) -> dict:
        try:
            response = _http().get(_endpoint("certs"), headers={"Accept": "application/json"})
            document = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            document = None
        if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
            raise KeycloakError("unavailable")
        with self._lock:
            self._document, self._at = document, time.monotonic()
        return document

    def key(self, kid: str):
        """The signing key with this key id. Keys are kept 10 minutes and read again once when
        a token names a key id that is not known (keycloak-realm.md, 9.1)."""
        with self._lock:
            document = self._document if time.monotonic() - self._at < JWKS_KEEP_SECONDS else None
        for attempt in range(2):
            if document is None or attempt == 1:
                document = self._fetch()
            for entry in document["keys"]:
                if isinstance(entry, dict) and entry.get("kid") == kid and entry.get("use", "sig") == "sig":
                    try:
                        return jwt.PyJWK.from_dict(entry).key
                    except jwt.PyJWTError:
                        break
        raise KeycloakError("refused", "unknown_key")


_JWKS = _JwksCache()


def _verified(token: str, *, audience: str | None) -> dict:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise KeycloakError("refused", "malformed_token") from None
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
        raise KeycloakError("refused", "wrong_algorithm")
    key = _JWKS.key(header["kid"])
    options = {"require": ["exp", "iat", "iss", "sub"], "verify_aud": audience is not None}
    try:
        return jwt.decode(token, key, algorithms=["RS256"], issuer=_ifp().keycloak_issuer, audience=audience,
                          options=options, leeway=LEEWAY_SECONDS)
    except jwt.PyJWTError:
        raise KeycloakError("refused", "token_check_failed") from None


def verify_id_token(id_token: str, nonce: str) -> dict:
    """Step 5 of portal.md, 5.2: signature, iss = KEYCLOAK_ISSUER, aud = OIDC_CLIENT_ID, nonce,
    exp. The ID token is not kept."""
    claims = _verified(id_token, audience=_ifp().oidc_client_id)
    if claims.get("nonce") != nonce:
        raise KeycloakError("refused", "wrong_nonce")
    return claims


def access_token_claims(access_token: str) -> dict:
    """The claims of an access token Keycloak just gave the portal, signature and issuer checked.
    They give the display copy of the web session (portal.md, 5.3); they decide nothing."""
    return _verified(access_token, audience=None)


def jwks_ready() -> bool:
    """The readiness check "keycloak": the public-key address answers 200 (portal.md, 7.1)."""
    try:
        response = _http().get(_endpoint("certs"), timeout=CHECK_TIMEOUT_SECONDS)
        ok = response.status_code == 200
    except httpx.HTTPError:
        ok = False
    if not ok:
        log_event("ready_check_failed", "warning", check="keycloak")
    return ok
