"""The only module of the portal that calls out (docs/contracts/api/portal.md, sections 4.1 and 9).

Two callees:
- Keycloak, at KEYCLOAK_INTERNAL_URL: code swap, refresh, token exchange, logout, public keys.
- ask-service, at ASK_URL: every call carries a fresh service assertion (iss portal, aud
  ask-service), the person's exchanged token and the request id.

Nothing here logs a token, a body or a question.
"""

import base64
import threading
import time
import urllib.parse

import httpx
import jwt
from django.conf import settings

from ifp_common import request_id
from ifp_common.assertion import make_assertion
from ifp_common.errors import IfpError

JWKS_SECONDS = 600
TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"


def _ifp():
    return settings.IFP


def realm_path() -> str:
    """The path of the realm, taken from KEYCLOAK_ISSUER (e.g. /realms/ifp)."""
    return urllib.parse.urlsplit(_ifp().keycloak_issuer).path.rstrip("/")


def internal(endpoint: str) -> str:
    """http://keycloak:8080/realms/ifp/protocol/openid-connect/<endpoint>"""
    return _ifp().keycloak_internal_url.rstrip("/") + realm_path() + "/protocol/openid-connect/" + endpoint


def browser_auth_url(params: dict) -> str:
    """The sign-in page as a browser reaches it: KEYCLOAK_ISSUER + /protocol/openid-connect/auth."""
    return _ifp().keycloak_issuer.rstrip("/") + "/protocol/openid-connect/auth?" + urllib.parse.urlencode(params)


def _basic() -> str:
    pair = f"{_ifp().oidc_client_id}:{_ifp().oidc_client_secret.get_secret_value()}"
    return "Basic " + base64.b64encode(pair.encode()).decode()


class KeycloakUnreachable(Exception):
    """Keycloak did not answer, or answered 5xx."""


def token_request(form: dict) -> tuple[int, dict]:
    """POST to the token address with the client's Basic credentials. (status, JSON body)."""
    try:
        response = httpx.post(
            internal("token"),
            data=form,
            headers={"Authorization": _basic(), "Accept": "application/json"},
            timeout=_ifp().ask_timeout_seconds,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise KeycloakUnreachable() from exc
    if response.status_code >= 500:
        raise KeycloakUnreachable()
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body if isinstance(body, dict) else {}


def logout(refresh_token: str) -> bool:
    try:
        response = httpx.post(
            internal("logout"),
            data={"refresh_token": refresh_token},
            headers={"Authorization": _basic()},
            timeout=_ifp().ask_timeout_seconds,
        )
        return response.status_code < 300
    except httpx.HTTPError:
        return False


_jwks_lock = threading.Lock()
_jwks: dict = {"at": 0.0, "keys": None}


def _jwks_document(force: bool = False) -> dict:
    with _jwks_lock:
        if not force and _jwks["keys"] is not None and time.monotonic() - _jwks["at"] < JWKS_SECONDS:
            return _jwks["keys"]
    try:
        response = httpx.get(internal("certs"), timeout=_ifp().ask_timeout_seconds)
    except httpx.HTTPError as exc:
        raise KeycloakUnreachable() from exc
    if response.status_code != 200:
        raise KeycloakUnreachable()
    document = response.json()
    with _jwks_lock:
        _jwks["keys"], _jwks["at"] = document, time.monotonic()
    return document


def verify_id_token(id_token: str, nonce: str) -> dict:
    """Signature (JWKS), iss, aud = OIDC_CLIENT_ID, exp, nonce. Raises jwt.PyJWTError or ValueError."""
    kid = jwt.get_unverified_header(id_token).get("kid")
    document = _jwks_document()
    if not any(key.get("kid") == kid for key in document.get("keys", [])):
        document = _jwks_document(force=True)  # once again on an unknown key id
    key = next((k for k in document.get("keys", []) if k.get("kid") == kid), None)
    if key is None:
        raise ValueError("unknown key id")
    claims = jwt.decode(
        id_token,
        jwt.PyJWK(key).key,
        algorithms=["RS256"],
        audience=_ifp().oidc_client_id,
        issuer=_ifp().keycloak_issuer,
        leeway=5,
    )
    if claims.get("nonce") != nonce:
        raise ValueError("nonce")
    return claims


def unverified_claims(token: str) -> dict:
    """The claims of a token the portal received straight from Keycloak's token address."""
    return jwt.decode(token, options={"verify_signature": False})


# ------------------------------------------------------------------ ask-service


def _ask_headers(method: str, path: str, bearer: str) -> dict:
    headers = {
        "X-IFP-Assertion": make_assertion("ask-service", method, path),
        "Authorization": f"Bearer {bearer}",
        "Accept": "application/json",
    }
    rid = request_id.current_request_id()
    if rid:
        headers["X-IFP-Request-Id"] = rid
    return headers


def ask(method: str, path: str, bearer: str, json: dict | None = None) -> httpx.Response:
    """One call to ask-service. 503 ask_service_unavailable when it cannot be reached."""
    try:
        return httpx.request(
            method,
            _ifp().ask_url.rstrip("/") + path,
            json=json,
            headers=_ask_headers(method, path, bearer),
            timeout=_ifp().ask_timeout_seconds,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise IfpError(503, "ask_service_unavailable", "The question service cannot be reached. Try again in a moment.") from exc


def ask_stream_request(path: str, bearer: str, after: int | None) -> tuple[httpx.AsyncClient, httpx.Request]:
    """An event stream request to ask-service. The caller sends it with stream=True."""
    headers = _ask_headers("GET", path, bearer)
    headers["Accept"] = "text/event-stream"
    params = {"after": str(after)} if after is not None else None
    timeout = httpx.Timeout(_ifp().ask_timeout_seconds, read=None)
    client = httpx.AsyncClient(timeout=timeout, follow_redirects=False)
    return client, client.build_request("GET", _ifp().ask_url.rstrip("/") + path, headers=headers, params=params)
