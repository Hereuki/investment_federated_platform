"""Helpers of the database tests: calls in the name of a service, Keycloak tokens from the
stand-in realm, the audit stand-in, SQL on the session database."""

from __future__ import annotations

import os
import secrets
import time
import uuid

import httpx
import psycopg
from cryptography.hazmat.primitives import serialization
from psycopg.rows import dict_row

from ifp_common.assertion import AssertionSigner

SESSION = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
TWIN = os.environ.get("SESSION_TWIN_URL", "http://session-service-twin-eu:8000")
AUDIT = os.environ.get("AUDIT_URL", "http://audit-service-eu:8000")
KEYCLOAK = os.environ.get("KEYCLOAK_URL", "http://keycloak:8080")
DB_HOST = os.environ.get("PLATFORM_DB_HOST", "platform-db-eu")
KEYS = os.environ.get("TEST_KEYS_DIR", "/keys")
ISSUER = "http://localhost:8082/realms/ifp"

PERSONS = {
    "rob.risk": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"],
    "ria.one": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"],
    "gina.global": ["/roles/risk-analyst", "/regions/EU", "/regions/US", "/mandates/M-EU-001", "/mandates/M-US-001"],
}

_signers: dict[str, AssertionSigner] = {}


def signer(identity: str) -> AssertionSigner:
    if identity not in _signers:
        with open(os.path.join(KEYS, "private", identity, "assertion.key"), "rb") as handle:
            key = serialization.load_pem_private_key(handle.read(), password=None)
        _signers[identity] = AssertionSigner(identity, "eu", key)
    return _signers[identity]


def call(identity: str | None, method: str, path: str, *, base: str = SESSION, json=None, bearer: str | None = None,
         timeout: float = 15.0) -> httpx.Response:
    headers = {}
    if identity is not None:
        headers["X-IFP-Assertion"] = signer(identity).make("session-service", method, path)
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    return httpx.request(method, base + path, json=json, headers=headers, timeout=timeout)


def sub_of(person: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ifp-l2/" + person))


def token(person: str = "ria.one", *, groups: list[str] | None = None, **changes) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": "ifp-platform-eu", "azp": "ifp-portal-eu", "sub": sub_of(person),
              "preferred_username": person, "name": person.title(), "auth_time": now - 60, "iat": now - 2,
              "exp": now + 298, "typ": "Bearer", "ifp_groups": PERSONS[person] if groups is None else groups}
    claims.update(changes)
    answer = httpx.post(KEYCLOAK + "/_test/token", json={"claims": claims}, timeout=10)
    answer.raise_for_status()
    return answer.json()["token"]


def keycloak_up(up: bool) -> None:
    httpx.post(KEYCLOAK + "/_test/mode", json={"up": up}, timeout=10).raise_for_status()


def run_ids() -> dict:
    import base64

    return {"conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16),
            "question_hash": base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()}


def open_session(person: str = "ria.one", context: str = "eu-m001", agent: str = "risk", *, base: str = SESSION,
                 bearer: str | None = None) -> httpx.Response:
    body = {"context_id": context, "agent": agent, "time_pair": {"mode": "latest"}, **run_ids()}
    return call("ask-service", "POST", "/v1/sessions", base=base, json=body, bearer=bearer or token(person))


# ---------------------------------------------------------------- the audit stand-in


def audit_events(event_type: str | None = None) -> list[dict]:
    events = httpx.get(AUDIT + "/_test/events", timeout=10).json()
    return [e for e in events if event_type is None or e["event_type"] == event_type]


def audit_reset() -> None:
    httpx.post(AUDIT + "/_test/reset", timeout=10).raise_for_status()


def audit_mode(mode: str, event_types: list[str] | None = None) -> None:
    httpx.post(AUDIT + "/_test/mode", json={"mode": mode, "event_types": event_types}, timeout=10).raise_for_status()


# ---------------------------------------------------------------- SQL


def connect(user: str = "session_owner") -> psycopg.Connection:
    password = os.environ["IFP_PW_" + user.upper()]
    return psycopg.connect(host=DB_HOST, port=5432, dbname="session", user=user, password=password, autocommit=True,
                           row_factory=dict_row, connect_timeout=5)


def sql(query: str, params=(), *, user: str = "session_owner") -> list[dict]:
    with connect(user) as conn:
        cursor = conn.execute(query, params)
        return cursor.fetchall() if cursor.description else []


def row(sid: str) -> dict | None:
    rows = sql("SELECT * FROM ses.session WHERE sid = %s", (sid,))
    return rows[0] if rows else None


def wait_ready(base: str, seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            if httpx.get(base + "/readyz", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        assert time.monotonic() < deadline, f"{base} is not ready"
        time.sleep(0.5)
