"""Helpers of the container tests: calls in the name of a service, session tokens and
envelopes signed with the keys keys-init made, the two stand-ins."""

from __future__ import annotations

import base64
import os
import secrets
import time
import uuid

import httpx
from cryptography.hazmat.primitives import serialization

from ifp_common import _b64, _jws
from ifp_common.assertion import AssertionSigner
from ifp_common.envelope import canonical_json
from ifp_common.hashes import question_hash

GATEWAY = os.environ.get("GATEWAY_URL", "http://llm-gateway-eu:8000")
SESSION = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
AUDIT = os.environ.get("AUDIT_URL", "http://audit-service-eu:8000")
KEYS = os.environ.get("TEST_KEYS_DIR", "/keys")
SLICE_QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
WALLS = {"eu-m001": ["M-EU-001"], "eu-m002": ["M-EU-002"], "eu-public": []}
HOLDERS = {"eu-m001": "agent-risk-m001", "eu-m002": "agent-risk-m002", "eu-public": "agent-research-public"}
AGENTS = {"eu-m001": "risk", "eu-m002": "risk", "eu-public": "research"}
PURPOSES = {"risk": "risk_oversight", "research": "investment_research"}

_keys: dict[str, object] = {}


def private(identity: str, name: str):
    path = os.path.join(KEYS, "private", identity, f"{name}.key")
    if path not in _keys:
        with open(path, "rb") as handle:
            data = handle.read()
        if name == "question-hash":
            text = data.decode().strip()
            _keys[path] = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        else:
            _keys[path] = serialization.load_pem_private_key(data, password=None)
    return _keys[path]


def call(identity: str | None, method: str, path: str, *, json=None, bearer: str | None = None,
         timeout: float = 15.0) -> httpx.Response:
    headers = {}
    if identity is not None:
        headers["X-IFP-Assertion"] = AssertionSigner(identity, "eu", private(identity, "assertion")).make(
            "llm-gateway", method, path)
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    return httpx.request(method, GATEWAY + path, json=json, headers=headers, timeout=timeout)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


def session(scope: str = "eu-m001", question: str = SLICE_QUESTION, **changes) -> tuple[str, dict]:
    """A session token of kind agent, as session-service signs it."""
    agent = AGENTS[scope]
    now = int(time.time())
    sid = new_id("ses")
    claims = {
        "iss": "session-service", "cell": "eu", "region": "EU",
        "aud": ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"],
        "sid": sid, "jti": sid, "kind": "agent", "sub": "person:" + str(uuid.uuid4()), "sub_type": "person",
        "roles": ["risk-analyst"], "agent": agent, "projection": agent, "contract": agent, "holder": HOLDERS[scope],
        "wall_scope": scope, "walls": WALLS[scope], "all_walls": False, "purpose": PURPOSES[agent],
        "run": new_id("run"), "cnv": new_id("cnv"), "trn": new_id("trn"),
        "qh": question_hash(private("ask-service", "question-hash"), question), "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                  "approval_id": None, "all_walls_exp": None},
        "pdi": str(uuid.uuid4()), "iat": now, "nbf": now, "exp": now + 600,
    }
    claims.update(changes)
    token = _jws.encode("ifp-session+jwt", "eu.session-service.session", claims,
                        private("session-service", "session"))
    return token, claims


def envelope(claims: dict, statements: list[str], *, operation: str = "factor_exposure_changes",
             session_id: str | None = None, resident: bool = True, synthetic: bool = True) -> dict:
    """A signed envelope of query-api, as section 4 of tokens.md describes it."""
    envelope_id = new_id("env")
    facts = [{
        "fact_id": f"{envelope_id}:{n}", "statement": statement,
        "subject": {"class": "ifp:FactorExposure", "id": f"FXP-{n}", "label": "exposure"},
        "values": {"portfolio": "PRT-EU-M001"},
        "provenance": {"data_product": "derived.factor_exposures", "owner": "risk-data", "valid_from": "2026-12-14",
                       "valid_to": None, "known_at": "2026-12-18T18:00:00Z", "quality_score": "1.000",
                       "freshness_ok": True, "synthetic": True},
        "live": False} for n, statement in enumerate(statements, start=1)]
    body = {
        "envelope_id": envelope_id, "kind": "graph", "cell": "eu", "region": "EU", "signer": "query-api",
        "issued_at": "2026-12-22T09:15:02Z", "session_id": session_id or claims["sid"], "run_id": claims["run"],
        "audit_ref": new_id("evt"),
        "operation": {"contract": claims["contract"], "name": operation, "template_version": "1.0.0",
                      "surface": "rest"},
        "build": {"build_id": new_id("b"), "manifest_ref": "sha256:" + "a" * 64, "projection": claims["projection"],
                  "wall_scope": claims["wall_scope"], "synthetic": synthetic, "resident": resident,
                  "built_at": "2026-12-21T08:40:11Z"},
        "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
        "versions": {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "b" * 64,
                     "policy": "sha256:" + "c" * 64, "release": "sha256:" + "d" * 64},
        "facts": facts, "withheld": {"items_outside_view": 3, "standing_restriction_notice": False},
        "truncated": False, "origin": None,
    }
    signature = private("query-api", "envelope").sign(canonical_json(body))
    return {"body": body, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope", "value": _b64.encode(signature)}}


def open_run(token: str, claims: dict, question: str = SLICE_QUESTION, *, resident: bool = True,
             accept=("local", "hosted")) -> httpx.Response:
    return call("ask-service", "POST", "/v1/runs", bearer=token, json={
        "question": question, "history": [],
        "build": {"build_id": "b_" + "1" * 32, "synthetic": True, "resident": resident},
        "accept_model_routes": list(accept)})


def hand_back(token: str, claims: dict, envelopes: list[dict]) -> httpx.Response:
    return call(claims["holder"], "POST", f"/v1/runs/{claims['run']}/tool-results", bearer=token,
                json={"results": [{"request_id": None, "envelope": e, "error_code": None} for e in envelopes]})


def step(token: str, claims: dict) -> httpx.Response:
    return call(claims["holder"], "POST", f"/v1/runs/{claims['run']}/steps", bearer=token, json={})


def answer(token: str, claims: dict) -> httpx.Response:
    return call("ask-service", "GET", f"/v1/runs/{claims['run']}/answer", bearer=token)


def audit_events(event_type: str | None = None) -> list[dict]:
    events = httpx.get(AUDIT + "/_test/events", timeout=10).json()
    return [e for e in events if event_type is None or e["event_type"] == event_type]


def audit_reset() -> None:
    httpx.post(AUDIT + "/_test/reset", timeout=10).raise_for_status()


def close_session(sid: str) -> None:
    httpx.post(SESSION + "/_test/close", json={"sid": sid}, timeout=10).raise_for_status()


def code(response: httpx.Response) -> str | None:
    return response.json()["error"]["code"] if response.status_code >= 400 else None


def wait_ready(base: str = GATEWAY, seconds: float = 90) -> dict:
    deadline = time.monotonic() + seconds
    body = {}
    while time.monotonic() < deadline:
        try:
            response = httpx.get(base + "/readyz", timeout=5)
            body = response.json()
            if response.status_code == 200:
                return body
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise AssertionError(f"not ready: {body}")
