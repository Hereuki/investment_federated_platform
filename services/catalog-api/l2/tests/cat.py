"""What the database tests of catalog-api share: signed calls, session tokens signed with the
cell's real session key, the database as the owner role, and the audit stand-in.

Everything a test does to the catalog goes through its HTTP API with a real assertion, signed
with the key that keys-init made for the calling identity. The database is touched directly
(as catalog_owner) only to empty it between tests and to look at the result.
"""

from __future__ import annotations

import os
import secrets
import time
import uuid

import httpx
import jwt
import psycopg
from cryptography.hazmat.primitives import serialization
from psycopg.rows import dict_row

import demo
from ifp_common.assertion import AssertionSigner

CELL = os.environ.get("IFP_CELL", "eu")
CATALOG = os.environ.get("CATALOG_URL", "http://catalog-api-eu:8000")
TWIN = os.environ.get("CATALOG_TWIN_URL", "http://catalog-api-twin-eu:8000")
AUDIT = os.environ.get("AUDIT_URL", "http://audit-service-eu:8000")
KEYS = os.environ.get("TEST_KEYS_DIR", "/keys")
DB_HOST = os.environ.get("PLATFORM_DB_HOST", "platform-db-eu")
SCRATCH_DB_HOST = os.environ.get("SCRATCH_DB_HOST", "platform-db-scratch-eu")

WALLS_OF_SCOPE = {"eu-public": [], "eu-m001": ["M-EU-001"], "eu-m002": ["M-EU-002"], "eu-rl01": ["RL-EU-01"],
                  "eu-all": []}
TABLES = ("cat.lineage_event", "cat.quality_score", "cat.freshness", "cat.data_product", "cat.glossary_term",
          "cat.owner")

_signers: dict[str, AssertionSigner] = {}
_clients: dict[str, httpx.Client] = {}


def _private_key(identity: str, name: str = "assertion.key"):
    with open(os.path.join(KEYS, "private", identity, name), "rb") as handle:
        return serialization.load_pem_private_key(handle.read(), password=None)


def assertion(identity: str, method: str, path: str) -> str:
    if identity not in _signers:
        _signers[identity] = AssertionSigner(identity, CELL, _private_key(identity))
    return _signers[identity].make("catalog-api", method, path)


def session(scope: str = "eu-m001", *, kind: str = "agent", holder: str = "agent-risk-m001",
            aud: list[str] | None = None) -> str:
    """A session token as session-service signs it (tokens.md, 3.1), with the cell's session key."""
    at = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    all_walls = scope == f"{CELL}-all"
    flags = {"steward": kind == "steward", "oversight": all_walls, "aggregate_only": False,
             "all_walls_basis": "approval" if all_walls else None,
             "approval_id": "apr_" + secrets.token_hex(16) if all_walls else None,
             "all_walls_exp": at + 1200 if all_walls else None}
    steward = kind == "steward"
    claims = {
        "iss": "session-service", "cell": CELL, "region": CELL.upper(), "sid": sid, "jti": sid, "kind": kind,
        "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
        "roles": ["data-steward"] if steward else ["risk-analyst"],
        "agent": None if steward else "risk", "projection": None if steward else "risk",
        "contract": "steward" if steward else "risk", "holder": None if steward else holder,
        "wall_scope": scope, "walls": WALLS_OF_SCOPE[scope], "all_walls": all_walls,
        "purpose": "stewardship" if steward else "risk_oversight", "run": None, "cnv": None, "trn": None,
        "qh": None, "tp": {"mode": "latest"}, "flags": flags, "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d",
        "iat": at, "nbf": at, "exp": at + 600,
        "aud": aud or (["steward-query", "neo4j-steward", "catalog-api", "audit-service"] if steward
                       else ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"]),
    }
    return jwt.encode(claims, _private_key("session-service", "session.key"), algorithm="EdDSA",
                      headers={"typ": "ifp-session+jwt", "kid": f"{CELL}.session-service.session"})


def http(base: str) -> httpx.Client:
    if base not in _clients:
        _clients[base] = httpx.Client(base_url=base, timeout=30.0)
    return _clients[base]


def call(identity: str | None, method: str, path: str, *, params=None, json=None, token: str | None = None,
         base: str = CATALOG) -> httpx.Response:
    headers = {}
    if identity is not None:
        headers["X-IFP-Assertion"] = assertion(identity, method, path)
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    return http(base).request(method, path, params=params, json=json, headers=headers)


def ingest(method: str, path: str, json=None, **kw) -> httpx.Response:
    return call("ingest-batch", method, path, json=json, **kw)


def read(path: str, scope: str = "eu-m001", *, identity: str = "query-api", params=None, **kw) -> httpx.Response:
    kind = "steward" if identity == "oversight-service" else "agent"
    return call(identity, "GET", path, params=params, token=session(scope, kind=kind), **kw)


def steward(path: str, params=None) -> httpx.Response:
    return read(path, "eu-all", identity="oversight-service", params=params)


def code(response: httpx.Response) -> str | None:
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def register_demo(base: str = CATALOG) -> list[str]:
    assert call("ingest-batch", "PUT", "/v1/owners", json=demo.owners_body(), base=base).status_code == 200
    assert call("ingest-batch", "PUT", "/v1/glossary", json=demo.glossary_body(), base=base).status_code == 200
    names = []
    for pid, body in demo.in_lineage_order():
        answer = call("ingest-batch", "PUT", f"/v1/products/{pid}", json=body, base=base)
        assert answer.status_code in (200, 201), (pid, answer.text)
        names.append(pid)
    return names


def ingest_event(product: str, *, run_id: str | None = None, event_type: str = "COMPLETE",
                 event_time: str = "2026-12-21T08:12:44Z") -> dict:
    return {
        "eventType": event_type, "eventTime": event_time, "run": {"runId": run_id or str(uuid.uuid4()), "facets": {}},
        "job": {"namespace": f"ifp.{CELL}", "name": f"ingest.{product}"},
        "inputs": [{"namespace": f"ifp.{CELL}", "name": f"landing:{product}/rows.jsonl"}],
        "outputs": [{"namespace": f"ifp.{CELL}", "name": f"product:{product}"}],
        "producer": "https://ifp.example/services/ingest-batch",
        "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
    }


def build_event(projection: str, scope: str, sources: list[str], walls: list[str]) -> dict:
    event = ingest_event("x")
    event["job"]["name"] = f"build.{projection}.{scope}"
    event["inputs"] = [{"namespace": f"ifp.{CELL}", "name": f"product:{name}"} for name in sources]
    event["outputs"] = [{"namespace": f"ifp.{CELL}", "name": f"build:{projection}/{scope}"}]
    event["run"]["facets"] = {"ifp_walls": {"walls": walls}}
    return event


# ------------------------------------------------------------------ the database


def connect(user: str = "catalog_owner", *, host: str = DB_HOST, dbname: str = "catalog",
            password: str | None = None, **more) -> psycopg.Connection:
    if password is None:
        password = os.environ["IFP_PW_" + user.upper()]
    return psycopg.connect(host=host, port=5432, dbname=dbname, user=user, password=password, autocommit=True,
                           row_factory=dict_row, connect_timeout=5, options="-c timezone=UTC", **more)


def sql(query: str, params=(), *, user: str = "catalog_owner", host: str = DB_HOST, dbname: str = "catalog"):
    with connect(user, host=host, dbname=dbname) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else []


def reset() -> None:
    """An empty catalog."""
    sql("TRUNCATE " + ", ".join(TABLES))


# ------------------------------------------------------------------ the audit stand-in


def audit_events(event_type: str | None = None) -> list[dict]:
    items = httpx.get(AUDIT + "/_test/events", timeout=10).json()["items"]
    return [item for item in items if event_type is None or item["event_type"] == event_type]


def audit_mode(mode: str) -> None:
    assert httpx.post(AUDIT + "/_test/mode", json={"mode": mode}, timeout=10).status_code == 200


def audit_reset() -> None:
    assert httpx.post(AUDIT + "/_test/reset", timeout=10).status_code == 200
