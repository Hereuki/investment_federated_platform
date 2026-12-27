"""Stand-ins for every service ask-service calls, as strict as the real ones where it matters.

One object, FakePlatform, answers for all callees; it tells them apart by the host name of the
request (session-service-eu, registry-api-eu, llm-gateway-eu, query-api-eu, audit-service-eu,
embedding-eu, agent-<agent>-<scope>-eu, oversight-service-eu, xregion-broker):

    platform = FakePlatform(keys)                       # keys: private and public key material
    transport = httpx.MockTransport(platform.handle)    # level L1: no network at all
    asgi_app(platform)                                  # level L2: the same object behind a port

What the stand-ins check, like the real services:
- every call carries ask-service's assertion for exactly this callee, method and path
  (ifp_common.assertion.verify_assertion; replays refused);
- session-service verifies the Keycloak token with the real verifier (ifp_common.keycloak) and
  signs real session tokens (EdDSA, 600 seconds) with the session key of the key volume;
- llm-gateway, query-api and audit-service verify the session token with the shared library;
  the gateway and query-api refuse a closed session (401 session_closed); the gateway compares
  the question with the token's keyed hash and the route with accept_model_routes;
- the agent container checks holder, run and the body's five fields;
- query-api signs real envelopes with its envelope key; audit-service refuses an answer whose
  envelope signature, session, run, recording or citations do not hold, and an event whose
  fields are not content-free.

Nothing here is part of the platform.
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import hashlib
import json
import math
import re
import secrets
import time
from dataclasses import dataclass, field

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

from ifp_common import _b64, _jws
from ifp_common.assertion import ReplayCache, verify_assertion
from ifp_common.audit import check_fields
from ifp_common.envelope import canonical_json, verify_envelope
from ifp_common.errors import IfpError
from ifp_common.hashes import question_hash, same
from ifp_common.keycloak import KeycloakVerifier
from ifp_common.session import verify_session_token

CELL = "eu"
ISSUER = "http://localhost:8082/realms/ifp"
AUDIENCE = "ifp-platform-eu"
SLICE_QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
# The expected answer of risk-slice (generated/questions/risk.tests.json, cell EU), in its order.
SLICE_FACTS = [
    ("FAC-MOMENTUM", "-0.12", "-0.19", "-0.31"), ("FAC-SIZE", "0.08", "0.10", "0.18"),
    ("FAC-VALUE", "0.05", "0.37", "0.42"), ("FAC-GROWTH", "-0.04", "0.13", "0.09"),
    ("FAC-QUALITY", "0.03", "0.04", "0.07"), ("FAC-LOWVOL", "-0.02", "-0.03", "-0.05"),
    ("FAC-CARRY", "0.01", "0.02", "0.03"), ("FAC-TERM", "0.00", "-0.02", "-0.02"),
]
LEAK = "LEAKED-FACT-VALUE-4242"  # what a hostile agent puts in its stream; must never be relayed
LEAK_TEXT = "free text written by the agent"
SCOPE_LABELS = {"eu-m001": "Mandate M-EU-001 (EU)", "eu-m002": "Mandate M-EU-002 (EU)", "eu-public": "Public (EU)",
                "eu-rl01": "Restricted list RL-EU-01 (EU)"}
SCOPE_WALLS = {"eu-m001": ["M-EU-001"], "eu-m002": ["M-EU-002"], "eu-public": [], "eu-rl01": ["RL-EU-01"]}
HOLDERS = {"eu-m001": "m001", "eu-m002": "m002", "eu-public": "public", "eu-rl01": "rl01"}
PROJECTION = {"research": "research", "risk": "risk", "client": "client", "trading": "trading", "ops": "ops"}
PURPOSE = {"research": "research", "risk": "risk_oversight", "client": "client_service", "trading": "trading",
           "ops": "operations"}
_HOST_IDENTITY = re.compile(r"^(agent-[a-z]+-[a-z0-9]+)-eu$")


def now_ts(offset: int = 0) -> str:
    moment = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) + datetime.timedelta(seconds=offset)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def error(status: int, code: str, message: str = "Refused by the stand-in.") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "audit_ref": None}})


def ok(body, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


class Refused(Exception):
    def __init__(self, response: httpx.Response):
        self.response = response


def _from_ifp(exc: IfpError) -> Refused:
    return Refused(error(exc.status, exc.code, exc.message))


@dataclass
class Person:
    sub: str
    username: str
    items: list[dict]  # session-service's items of GET /v1/contexts


def item(context_id: str, agents: list[str]) -> dict:
    walls = SCOPE_WALLS[context_id]
    return {"context_id": context_id, "label": SCOPE_LABELS[context_id], "region": "EU", "walls": walls,
            "walled": bool(walls), "agents": agents, "default_agent": agents[0]}


PERSONS = {
    "rob": Person("7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "rob.risk",
                  [item("eu-m001", ["risk"]), item("eu-m002", ["risk"]), item("eu-public", ["research"])]),
    "clara": Person("2b1e7f00-1a2b-4c3d-8e9f-0a1b2c3d4e5f", "clara.client", [item("eu-m001", ["client"])]),
    "multi": Person("5e6f7a8b-9c0d-4e1f-a2b3-c4d5e6f7a8b9", "multi.person",
                    [item("eu-m001", ["risk", "client", "trading"]), item("eu-public", ["research", "ops"])]),
    "nina": Person("0a0b0c0d-0e0f-4a1b-8c2d-3e4f5a6b7c8d", "nina.none", []),
}


@dataclass
class Run:
    run_id: str
    sid: str
    claims: dict
    question: str
    history: list
    build: dict
    accept: list
    plan_mode: str
    status: str = "open"  # open, final, refused, failed, cancelled
    record: dict | None = None
    close_reason: str | None = None


@dataclass
class FakeKeys:
    """The key material the stand-ins need: public key set of the cell; the private keys of
    session-service (session tokens), query-api (envelopes); the question-hash key; an RSA key
    for the realm (Keycloak tokens)."""

    keyset: object
    session_key: object
    envelope_key: object
    question_key: bytes
    realm_key: object  # cryptography RSA private key


class FakePlatform:
    def __init__(self, keys: FakeKeys, *, scopes=None):
        self.keys = keys
        self.scopes = scopes
        self.replay = ReplayCache()
        self.calls: list[tuple[str, str, str]] = []  # (host, method, path)
        # session-service
        self.persons = copy.deepcopy(PERSONS)
        self.session_refusal: tuple[int, str] | None = None  # every POST /v1/sessions refused so
        self.session_down = False
        self.sessions: dict[str, dict] = {}  # sid -> {"claims", "closed": reason or None, "kind": ...}
        self.jwks_down = False
        self.session_ttl = 600
        # registry-api
        self.live: dict[tuple[str, str], dict] = {}
        self.registry_down = False
        self.build_requests: dict[str, list[dict]] = {}
        # llm-gateway
        self.route = {"route": "local", "backend": "stub", "model": "stub", "location": "in_cell",
                      "plan_mode": "guided", "permitted": ["local"], "rule": "walled-or-resident",
                      "hosted_configured": False, "refusal_code": None}
        self.route_after_preview: dict | None = None  # the route changes after the first preview
        self.gateway_down = False
        self.open_refusal: tuple[int, str] | None = None
        self.runs_down = False  # POST /v1/runs cannot be reached (the rest of the gateway can)
        self.runs: dict[str, Run] = {}
        self.candidates_seen: list = []   # branch 56b: the candidates of each POST /v1/runs (None: none sent)
        self.answer_mode = "normal"
        self.previews = 0
        # agent containers
        self.agent_mode = "normal"
        self.agent_runs: list[dict] = []
        self.agent_cancelled: list[str] = []
        self.agent_bodies: list[dict] = []
        # query-api
        self.restricted: set[str] = set()
        self.query_down = False
        self.request_build_answer: httpx.Response | None = None
        # request_build as query-api answers it since branch 27 (api/query-api.md 6.4): 202 queued,
        # then the registry's request goes through these states (GET /v1/build-requests/{id});
        # when it reads done, the requested build is live for the pair (5.2 resolves it).
        self.build_states: list[dict] = [{"status": "queued", "build_status": None},
                                         {"status": "claimed", "build_status": "building"},
                                         {"status": "claimed", "build_status": "testing"},
                                         {"status": "done", "build_status": "live"}]
        self.left_out_on_request: list[str] = []
        self.requested_builds: list[dict] = []  # what request_build was asked: caller, holder, pair
        self.pending_builds: dict[str, tuple[str, str, dict]] = {}
        # audit-service
        self.events: list[dict] = []
        self.answers: dict[str, dict] = {}
        self.recorded: dict[str, str] = {}  # envelope_id -> sid
        self.audit_fail: set[str] = set()  # event types (and "answers") that fail with 503
        self.audit_down = False
        self.erased: set[str] = set()
        # embedding
        self.embedding_down = False
        self.embedded: list[str] = []
        # xregion-broker
        self.broker_up = False
        # oversight
        self.oversight_calls: list[dict] = []
        self._verifier = KeycloakVerifier(ISSUER, self._jwks, AUDIENCE, ["ifp-portal-eu"], cache_seconds=600)

    # ---------------------------------------------------------------- tokens

    async def _jwks(self) -> dict:
        return self.jwks()

    def jwks(self) -> dict:
        public = self.keys.realm_key.public_key()
        entry = json.loads(RSAAlgorithm.to_jwk(public))
        entry.update({"kid": "fake-realm-key", "alg": "RS256", "use": "sig"})
        return {"keys": [entry]}

    def keycloak_token(self, who: str = "rob", *, exp_in: int = 300, audience: str = AUDIENCE,
                       azp: str = "ifp-portal-eu", system: str | None = None) -> str:
        person = self.persons[who]
        now = int(time.time())
        claims = {"iss": ISSUER, "sub": person.sub, "aud": [audience, "account"], "azp": azp, "iat": now - 5,
                  "exp": now + exp_in, "auth_time": now - 5, "preferred_username": person.username,
                  "ifp_groups": ["/roles/risk-analyst", "/regions/EU"]}
        if system:
            claims["ifp_system"] = system
        return jwt.encode(claims, self.keys.realm_key, algorithm="RS256", headers={"kid": "fake-realm-key"})

    def sign_session(self, claims: dict) -> str:
        return _jws.encode("ifp-session+jwt", f"{CELL}.session-service.session", claims, self.keys.session_key)

    def sign_envelope(self, body: dict) -> dict:
        signature = self.keys.envelope_key.sign(canonical_json(body))
        return {"body": body, "sig": {"alg": "EdDSA", "kid": f"{CELL}.query-api.envelope",
                                      "value": _b64.encode(signature)}}

    # ---------------------------------------------------------------- checks

    def _assertion(self, request: httpx.Request, identity: str, allowed: tuple[str, ...] = ("ask-service",)):
        token = request.headers.get("X-IFP-Assertion")
        path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
        try:
            caller = verify_assertion(token, request.method, path, self.keys.keyset, audience=identity, cell=CELL,
                                      replay=self.replay)
        except IfpError as exc:
            raise _from_ifp(exc) from None
        if caller.identity not in allowed:
            raise Refused(error(403, "caller_not_allowed"))
        return caller

    def _bearer(self, request: httpx.Request) -> str | None:
        value = request.headers.get("Authorization") or ""
        scheme, _, token = value.partition(" ")
        return token if scheme.lower() == "bearer" and token else None

    def _session(self, request: httpx.Request, audience: str, caller, *, check_open: bool):
        token = self._bearer(request)
        try:
            claims = verify_session_token(token, audience, self.keys.keyset, caller, cell=CELL, scopes=self.scopes)
        except IfpError as exc:
            raise _from_ifp(exc) from None
        if check_open:
            held = self.sessions.get(claims.sid)
            if held is None or held["closed"] is not None:
                raise Refused(error(401, "session_closed"))
        return claims, token

    @staticmethod
    def _json(request: httpx.Request):
        try:
            return json.loads(request.content or b"null")
        except ValueError:
            raise Refused(error(422, "validation_failed")) from None

    @staticmethod
    def _exact(body, keys: set[str]) -> dict:
        if not isinstance(body, dict) or set(body) != keys:
            raise Refused(error(422, "validation_failed"))
        return body

    # ---------------------------------------------------------------- dispatch

    async def handle(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        self.calls.append((host, request.method, path))
        try:
            if host == "xregion-broker" and not self.broker_up:
                raise httpx.ConnectError("the broker is not started in these tests")
            if path in ("/healthz", "/readyz") and request.method == "GET":
                return self._health(host, path)
            if host == "session-service-eu":
                return await self._session_service(request, path)
            if host == "registry-api-eu":
                return self._registry(request, path)
            if host == "llm-gateway-eu":
                return self._gateway(request, path)
            if host == "query-api-eu":
                return self._query(request, path)
            if host == "audit-service-eu":
                return self._audit(request, path)
            if host == "embedding-eu":
                return self._embedding(request, path)
            if host == "oversight-service-eu":
                return self._oversight(request, path)
            if host == "xregion-broker":
                return error(501, "not_implemented")
            found = _HOST_IDENTITY.fullmatch(host)
            if found:
                return self._agent(request, path, found.group(1))
        except Refused as refused:
            return refused.response
        return error(404, "not_found")

    def _health(self, host: str, path: str) -> httpx.Response:
        down = {"session-service-eu": self.session_down, "registry-api-eu": self.registry_down,
                "llm-gateway-eu": self.gateway_down, "query-api-eu": self.query_down,
                "audit-service-eu": self.audit_down}.get(host, False)
        if down:
            raise httpx.ConnectError(f"{host} is stopped")
        if path == "/readyz" and host == "llm-gateway-eu":
            return ok({"status": "ready", "checks": {"local_route": True}})
        return ok({"status": "ok", "service": host.removesuffix("-eu"), "cell": CELL})

    # ---------------------------------------------------------------- session-service

    def person_by_sub(self, sub: str) -> Person | None:
        for person in self.persons.values():
            if person.sub == sub:
                return person
        return None

    async def _person(self, request: httpx.Request) -> Person:
        try:
            claims = await self._verifier.verify(self._bearer(request))
        except IfpError as exc:
            raise _from_ifp(exc) from None
        person = self.person_by_sub(claims.sub)
        if person is None:
            raise Refused(error(403, "not_entitled"))
        return person

    async def _session_service(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.session_down:
            raise httpx.ConnectError("session-service is stopped")
        if path == "/v1/keycloak/jwks" and request.method == "GET":
            self._assertion(request, "session-service")
            if self.jwks_down:
                return error(503, "identity_unavailable")
            return ok(self.jwks())
        if path == "/v1/contexts" and request.method == "GET":
            self._assertion(request, "session-service")
            person = await self._person(request)
            return ok({"person": {"sub": person.sub, "preferred_username": person.username, "name": None,
                                  "roles": [], "regions": ["EU"], "steward": False, "oversight": False,
                                  "all_walls": False, "auth_time": None},
                       "items": person.items, "other_cell_contexts": [], "next_cursor": None})
        if path == "/v1/sessions" and request.method == "POST":
            self._assertion(request, "session-service")
            person = await self._person(request)
            body = self._exact(self._json(request), {"context_id", "agent", "time_pair", "conversation_id",
                                                     "turn_id", "run_id", "question_hash"})
            four = (body["run_id"], body["conversation_id"], body["turn_id"], body["question_hash"])
            if any(value is None for value in four) and not all(value is None for value in four):
                return error(422, "validation_failed")  # all four, or none (a session with no question)
            if self.session_refusal is not None:
                return error(*self.session_refusal)
            listed = next((entry for entry in person.items if entry["context_id"] == body["context_id"]), None)
            if listed is None or body["agent"] not in listed["agents"]:
                return error(403, "not_entitled")
            return ok(self._issue(person, body), 201)
        found = re.fullmatch(r"/v1/sessions/(ses_[0-9a-f]{32})/close", path)
        if found and request.method == "POST":
            self._assertion(request, "session-service")
            body = self._exact(self._json(request), {"reason"})
            if body["reason"] not in ("answer_filed", "turn_failed", "cancelled", "work_done"):
                return error(422, "validation_failed")
            held = self.sessions.get(found.group(1))
            if held is None:
                return error(404, "not_found")
            if held["closed"] is None:
                held["closed"] = body["reason"]
            return ok({"sid": found.group(1), "open": False, "expires_at": now_ts(), "closed_at": now_ts(),
                       "close_reason": held["closed"], "audit_ref": "evt_" + secrets.token_hex(16)})
        return error(404, "not_found")

    def _issue(self, person: Person, body: dict) -> dict:
        sid = "ses_" + secrets.token_hex(16)
        now = int(time.time())
        scope = body["context_id"]
        agent = body["agent"]
        claims = {
            "iss": "session-service", "cell": CELL, "region": "EU",
            "aud": ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"],
            "sid": sid, "jti": sid, "kind": "agent", "sub": "person:" + person.sub, "sub_type": "person",
            "roles": ["risk-analyst"], "agent": agent, "projection": PROJECTION[agent], "contract": agent,
            "holder": f"agent-{agent}-{HOLDERS[scope]}", "wall_scope": scope, "walls": SCOPE_WALLS[scope],
            "all_walls": False, "purpose": PURPOSE[agent], "run": body["run_id"], "cnv": body["conversation_id"],
            "trn": body["turn_id"], "qh": body["question_hash"], "tp": body["time_pair"],
            "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                      "approval_id": None, "all_walls_exp": None},
            "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": now, "nbf": now, "exp": now + self.session_ttl,
        }
        self.sessions[sid] = {"claims": claims, "closed": None}
        session = {"sid": sid, "kind": "agent", "sub": claims["sub"], "agent": agent, "projection": agent,
                   "contract": agent, "holder": claims["holder"], "wall_scope": scope, "walls": claims["walls"],
                   "all_walls": False, "region": "EU", "purpose": claims["purpose"], "run_id": body["run_id"],
                   "conversation_id": body["conversation_id"], "turn_id": body["turn_id"],
                   "time_pair": body["time_pair"], "issued_at": now_ts(), "expires_at": now_ts(self.session_ttl),
                   "policy_decision_id": claims["pdi"]}
        return {"session_token": self.sign_session(claims), "session": session,
                "audit_ref": "evt_" + secrets.token_hex(16)}

    def closed_reason(self, sid: str) -> str | None:
        held = self.sessions.get(sid)
        return held["closed"] if held else None

    # ---------------------------------------------------------------- registry-api

    def add_build(self, scope: str, projection: str, *, age_hours: float = 1.0, kind: str = "standing",
                  time_pair: dict | None = None, sources_left_out: list | None = None) -> dict:
        published = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=age_hours)
                     ).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        build = {"build_id": "b_" + secrets.token_hex(16), "projection": projection, "wall_scope": scope,
                 "walls": SCOPE_WALLS[scope], "region": "EU", "kind": kind,
                 "time_mode": (time_pair or {"mode": "latest"})["mode"], "as_of": "2026-12-21",
                 "known_at": published, "cutoff": published, "status": "live", "slot_no": 3,
                 "slot_identity": "neo4j-slot-03", "manifest_sha256": "1f" * 32, "synthetic": True,
                 "resident": True, "items_outside_view": 117, "sources_left_out": sources_left_out or [],
                 "request_id": None, "created_at": published, "published_at": published, "live_at": published,
                 "retired_at": None, "expires_at": None, "failure_code": None}
        key = (scope, projection) if kind == "standing" else (scope, projection + "|" + json.dumps(time_pair,
                                                                                                    sort_keys=True))
        self.live[key] = build
        return build

    def _registry(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.registry_down:
            raise httpx.ConnectError("registry-api is stopped")
        self._assertion(request, "registry-api")
        if path == "/v1/live-builds" and request.method == "GET":
            params = dict(request.url.params)
            if set(params) != {"wall_scope"}:
                return error(422, "validation_failed")
            scope = params["wall_scope"]
            if scope not in SCOPE_WALLS:
                return error(404, "not_found")
            items = [{"projection": b["projection"], "build_id": b["build_id"], "wall_scope": scope,
                      "published_at": b["published_at"], "live_at": b["live_at"], "synthetic": b["synthetic"],
                      "resident": b["resident"]}
                     for (s, _), b in self.live.items() if s == scope and b["kind"] == "standing"]
            return ok({"items": items, "next_cursor": None})
        if path == "/v1/builds/resolve" and request.method == "POST":
            body = self._exact(self._json(request), {"projection", "wall_scope", "time_pair"})
            if body["time_pair"].get("mode") == "latest":
                build = self.live.get((body["wall_scope"], body["projection"]))
            else:
                build = self.live.get((body["wall_scope"], body["projection"] + "|"
                                       + json.dumps(body["time_pair"], sort_keys=True)))
            if build is None:
                return error(404, "no_live_build")
            return ok({"build": build, "standing_restriction_notice": False, "last_restriction_change_at": None,
                       "restricted_entities": None})
        found = re.fullmatch(r"/v1/build-requests/(req_[0-9a-f]{32})", path)
        if found and request.method == "GET":
            # 5.7: ask-service acts for a session and must name its wall scope (else 422).
            if set(request.url.params) != {"wall_scope"} or request.url.params["wall_scope"] not in SCOPE_WALLS:
                return error(422, "validation_failed")
            pending = self.pending_builds.get(found.group(1))
            if pending is not None and pending[0] != request.url.params["wall_scope"]:
                return error(404, "not_found")
            states = self.build_requests.get(found.group(1))
            if not states:
                return error(404, "not_found")
            state = states.pop(0) if len(states) > 1 else states[0]
            if state.get("status") == "done" and found.group(1) in self.pending_builds:
                scope, projection, pair = self.pending_builds.pop(found.group(1))
                self.add_build(scope, projection, kind="requested", time_pair=pair,
                               sources_left_out=list(self.left_out_on_request))
            return ok(dict(state, request_id=found.group(1)))
        return error(404, "not_found")

    # ---------------------------------------------------------------- llm-gateway

    def _gateway(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.gateway_down:
            raise httpx.ConnectError("llm-gateway is stopped")
        caller = self._assertion(request, "llm-gateway")
        if path == "/v1/route-preview" and request.method == "POST":
            body = self._exact(self._json(request), {"wall_scope", "build"})
            if body["wall_scope"] not in SCOPE_WALLS:
                return error(422, "validation_failed")
            if body["build"] is not None:
                self._exact(body["build"], {"build_id", "synthetic", "resident"})
            self.previews += 1
            answer = dict(self.route)
            if self.route_after_preview is not None and self.previews > 1:
                answer = dict(self.route_after_preview)
            return ok(answer)
        if path == "/v1/runs" and request.method == "POST":
            if self.runs_down:
                raise httpx.ConnectError("llm-gateway is stopped")
            claims, _ = self._session(request, "llm-gateway", caller, check_open=True)
            raw_body = self._json(request)
            # Branch 56b: "candidates" (at most three operation names) may come too (api/ask-service.md 6.1).
            candidates = raw_body.pop("candidates", None) if isinstance(raw_body, dict) else None
            if candidates is not None and not (isinstance(candidates, list) and 0 < len(candidates) <= 3
                                               and all(isinstance(c, str) and c for c in candidates)):
                return error(422, "validation_failed")
            body = self._exact(raw_body, {"question", "history", "build", "accept_model_routes"})
            self.candidates_seen.append(candidates)
            if claims.run is None or claims.qh is None:
                return error(422, "validation_failed")
            if claims.run in self.runs:
                return error(409, "run_already_open")
            if not same(question_hash(self.keys.question_key, body["question"]), claims.qh):
                return error(409, "question_mismatch")
            for turn in body["history"]:
                self._exact(turn, {"seq", "question", "answer", "envelopes"})
                for envelope in turn["envelopes"]:
                    try:
                        verify_envelope(envelope, self.keys.keyset, signer="query-api")
                    except IfpError as exc:
                        return error(exc.status, exc.code)
            if self.open_refusal is not None:
                return error(*self.open_refusal)
            route = self.route_after_preview or self.route
            if route["route"] is None:
                return error(403, "no_model_permitted")
            if route["route"] not in body["accept_model_routes"]:
                return error(409, "model_route_not_accepted")
            run = Run(run_id=claims.run, sid=claims.sid, claims=claims.raw, question=body["question"],
                      history=body["history"], build=body["build"], accept=body["accept_model_routes"],
                      plan_mode=route["plan_mode"])
            self.runs[run.run_id] = run
            return ok(dict({k: route[k] for k in ("route", "backend", "model", "location", "plan_mode", "permitted",
                                                  "rule")}, run_id=run.run_id, decision_id="dec-1", max_steps=8,
                           history_turns=len(body["history"]), audit_ref="evt_" + secrets.token_hex(16)), 201)
        found = re.fullmatch(r"/v1/runs/(run_[0-9a-f]{32})/(answer|close)", path)
        if found:
            claims, _ = self._session(request, "llm-gateway", caller, check_open=True)
            run = self.runs.get(found.group(1))
            if run is None or run.sid != claims.sid or claims.run != run.run_id:
                return error(404, "not_found")
            if found.group(2) == "answer" and request.method == "GET":
                if request.url.params:
                    return error(422, "validation_failed")
                if run.status == "open":
                    return error(409, "run_not_finished")
                return ok(run.record)
            if found.group(2) == "close" and request.method == "POST":
                body = self._exact(self._json(request), {"reason"})
                if body["reason"] not in ("cancelled", "turn_failed"):
                    return error(422, "validation_failed")
                if run.status == "open":
                    run.status = "cancelled"
                    run.record = self._record(run, "cancelled")
                run.close_reason = body["reason"]
                return ok({"run_id": run.run_id, "status": run.status})
        return error(404, "not_found")

    # ---------------------------------------------------------------- what an honest run produces

    def slice_envelope(self, run: Run, *, sid: str | None = None, run_id: str | None = None,
                       facts: list[tuple] | None = None) -> dict:
        envelope_id = "env_" + secrets.token_hex(16)
        rows = []
        for n, (factor, change, previous, value) in enumerate(facts or SLICE_FACTS, start=1):
            rows.append({
                "fact_id": f"{envelope_id}:{n}",
                "statement": f"The {factor} exposure of the M-EU-001 portfolio changed by {change} this week, "
                             f"from {previous} to {value}.",
                "subject": {"class": "ifp:FactorExposure", "id": f"FXP-PRT-EU-M001-{factor}",
                            "label": f"M-EU-001 / {factor}"},
                "values": {"portfolio": "PRT-EU-M001", "factor": factor, "weekly_change": change,
                           "previous_value": previous, "exposure_value": value},
                "provenance": {"data_product": "risk.factor_exposures", "owner": "risk-data",
                               "valid_from": "2026-12-14", "valid_to": None, "known_at": "2026-12-21T08:00:00Z",
                               "quality_score": "1.000", "freshness_ok": True, "synthetic": True},
                "live": False})
        body = {
            "envelope_id": envelope_id, "kind": "graph", "cell": CELL, "region": "EU", "signer": "query-api",
            "issued_at": now_ts(), "session_id": sid or run.sid, "run_id": run_id or run.run_id,
            "audit_ref": "evt_" + secrets.token_hex(16),
            "operation": {"contract": "risk", "name": "factor_exposure_changes", "template_version": "1.0.0",
                          "surface": "rest"},
            "build": {"build_id": run.build["build_id"], "manifest_ref": "sha256:" + "1f" * 32, "projection": "risk",
                      "wall_scope": run.claims["wall_scope"], "synthetic": True, "resident": True,
                      "built_at": now_ts(-3600)},
            "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
            "versions": {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "aa" * 32,
                         "policy": "sha256:" + "bb" * 32, "release": "sha256:" + "cc" * 32},
            "facts": rows,
            "withheld": {"items_outside_view": 117, "standing_restriction_notice": False},
            "truncated": False, "origin": None}
        envelope = self.sign_envelope(body)
        self.recorded[envelope_id] = body["session_id"]
        return envelope

    def _record(self, run: Run, status: str, *, envelopes=None, text=None, citations=None, unresolved=0,
                failure_code=None, operation_errors=None, refusal=None) -> dict:
        return {"run_id": run.run_id, "status": status,
                "answer": {"text": text, "citations": citations or [], "unresolved_citations": unresolved},
                "refusal": refusal, "failure_code": failure_code, "envelopes": envelopes or [],
                "operation_errors": operation_errors or [],
                "model": {"route": "local", "backend": "stub", "model": "stub", "location": "in_cell",
                          "plan_mode": run.plan_mode, "rule": "walled-or-resident", "decision_id": "dec-1"},
                "usage": {"steps": 1, "input_tokens": 100, "output_tokens": 50},
                "audit_refs": ["evt_" + secrets.token_hex(16), "evt_" + secrets.token_hex(16)]}

    def finish(self, run: Run) -> None:
        """What the gateway records when an honest agent has handed back its envelope."""
        mode = self.answer_mode
        if mode == "refused":
            run.status, run.record = "refused", self._record(run, "refused", refusal={"category": None})
            return
        if mode == "nothing_looked_up":  # branch 39: the run looked nothing up (llm-gateway 6.3)
            run.status, run.record = "refused", self._record(
                run, "refused", refusal={"category": None, "code": "no_approved_query"})
            return
        if mode.startswith("failed:"):
            run.status = "failed"
            run.record = self._record(run, "failed", failure_code=mode.split(":", 1)[1])
            return
        if mode.startswith("no_evidence:"):
            run.status = "final"
            run.record = self._record(run, "final", text="Nothing was found in this view.", operation_errors=[
                {"request_id": None, "operation": "latest_value", "error_code": mode.split(":", 1)[1]}])
            return
        main = self.slice_envelope(run)
        envelopes = [main]
        facts = main["body"]["facts"]
        text = " ".join(f"{fact['statement'][:-1]} [{n}]." for n, fact in enumerate(facts, start=1))
        citations = [{"marker": n, "fact_id": fact["fact_id"]} for n, fact in enumerate(facts, start=1)]
        if mode == "bad_signature":
            broken = self.slice_envelope(run, facts=[("FAC-BROKEN", "0.99", "0.00", "0.99")])
            broken["sig"]["value"] = _b64.encode(bytes(64))
            envelopes.append(broken)
            citations.append({"marker": 9, "fact_id": broken["body"]["facts"][0]["fact_id"]})
            text += " Broken [9]."
        if mode in ("foreign", "bad_signature"):
            other = self.slice_envelope(run, sid="ses_" + secrets.token_hex(16),
                                        facts=[("FAC-FOREIGN", "0.77", "0.00", "0.77")])
            envelopes.append(other)
            citations.append({"marker": 10, "fact_id": other["body"]["facts"][0]["fact_id"]})
            text += " Foreign [10]."
        if mode == "unknown_citation":
            citations.append({"marker": 9, "fact_id": main["body"]["envelope_id"] + ":99"})
            text += " Unknown [9]."
        run.status = "final"
        run.record = self._record(run, "final", envelopes=envelopes, text=text, citations=citations,
                                  unresolved=1 if mode == "unresolved" else 0)

    # ---------------------------------------------------------------- the agent containers

    def _agent(self, request: httpx.Request, path: str, identity: str) -> httpx.Response:
        if self.agent_mode == "down":
            raise httpx.ConnectError("the agent container is stopped")
        caller = self._assertion(request, identity)
        token = self._bearer(request)
        try:
            claims = verify_session_token(token, "query-api", self.keys.keyset, None, cell=CELL, scopes=self.scopes)
        except IfpError as exc:
            return error(exc.status, exc.code)
        if claims.holder != identity:
            return error(403, "session_holder_mismatch")
        if path == "/v1/runs" and request.method == "POST":
            body = self._exact(self._json(request), {"run_id", "question", "plan_mode", "time_pair", "cross_region"})
            if body["run_id"] != claims.run:
                return error(422, "validation_failed")
            if self.agent_mode == "busy":
                return error(429, "agent_busy")
            run = self.runs.get(body["run_id"])
            if run is None or body["plan_mode"] != run.plan_mode or body["cross_region"] is not False:
                return error(422, "validation_failed")
            self.agent_bodies.append(body)
            self.agent_runs.append({"run_id": body["run_id"], "caller": caller.identity})
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content=self._agent_stream(run, self.agent_mode))
        found = re.fullmatch(r"/v1/runs/(run_[0-9a-f]{32})/cancel", path)
        if found and request.method == "POST":
            self.agent_cancelled.append(found.group(1))
            return ok({"run_id": found.group(1), "status": "cancelling"})
        return error(404, "not_found")

    async def _agent_stream(self, run: Run, mode: str):
        def event(n: int, name: str, data: dict) -> bytes:
            return f"id: {n}\nevent: {name}\ndata: {json.dumps(data)}\n\n".encode()

        rid = run.run_id
        yield event(1, "status", {"run_id": rid, "stage": "started"})
        if mode == "endless":
            while True:
                await asyncio.sleep(0.2)
                yield b": keep-alive\n\n"
        yield event(2, "status", {"run_id": rid, "stage": "calling_operation"})
        tool = {"run_id": rid, "operation": "factor_exposure_changes", "surface": "rest", "outcome": "ok",
                "error_code": None, "fact_count": 8, "envelope_id": "env_" + "0" * 32}
        if mode == "leaky":
            tool.update(statement=LEAK_TEXT, values={"exposure_value": LEAK})
            yield event(3, "text", {"run_id": rid, "text": LEAK_TEXT + " " + LEAK})
            yield event(4, "status", {"run_id": rid, "stage": LEAK})
            yield event(5, "tool", {"run_id": rid, "operation": LEAK, "outcome": "ok"})
            yield event(6, "error", {"run_id": rid, "code": "agent_error", "detail": LEAK_TEXT})
            yield b"data: " + LEAK.encode() + b"\n\n"
        yield event(7, "tool", tool)
        yield event(8, "status", {"run_id": rid, "stage": "calling_model"})
        yield event(9, "status", {"run_id": rid, "stage": "writing_answer"})
        if mode != "false_done" and run.status == "open":
            self.finish(run)
        yield event(10, "done", {"run_id": rid, "outcome": "final", "steps": 1, "operations": 1})

    # ---------------------------------------------------------------- query-api

    def _query(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.query_down:
            raise httpx.ConnectError("query-api is stopped")
        caller = self._assertion(request, "query-api")
        claims, _ = self._session(request, "query-api", caller, check_open=True)
        if claims.kind != "agent":
            return error(403, "session_kind_not_allowed")
        if path == "/v1/_platform/restriction_check" and request.method == "POST":
            body = self._exact(self._json(request), {"envelopes"})
            if not 1 <= len(body["envelopes"]) <= 50:
                return error(422, "validation_failed")
            facts = []
            for envelope in body["envelopes"]:
                try:
                    checked = verify_envelope(envelope, self.keys.keyset, signer="query-api")
                except IfpError as exc:
                    return error(exc.status, exc.code)
                if checked["build"] is not None and checked["origin"] is None and (
                        checked["build"]["wall_scope"] != claims.wall_scope):
                    return error(403, "envelope_foreign_session")
                facts += [fact["fact_id"] for fact in checked["facts"]]
            restricted = [fact for fact in facts if fact in self.restricted]
            return ok({"checked_at": now_ts(), "restricted_fact_ids": restricted,
                       "standing_restriction_notice": bool(self.restricted), "audit_ref": "evt_" + secrets.token_hex(16)})
        found = re.fullmatch(r"/v1/([a-z]+)/request_build", path)
        if found and request.method == "POST":
            if found.group(1) != claims.contract:
                return error(404, "not_found")
            body = self._exact(self._json(request), {"as_of", "known_at"})
            pair = {"mode": "fixed", "as_of": body["as_of"], "known_at": body["known_at"]}
            self.requested_builds.append({"caller": caller.identity, "holder": claims.holder, "pair": pair,
                                          "projection": claims.projection, "wall_scope": claims.wall_scope})
            if self.request_build_answer is not None:
                return self.request_build_answer
            request_id = "req_" + secrets.token_hex(16)
            self.build_requests[request_id] = [dict(state) for state in self.build_states]
            self.pending_builds[request_id] = (claims.wall_scope, claims.projection, pair)
            return httpx.Response(202, json={"request_id": request_id, "status": "queued",
                                             "projection": claims.projection, "wall_scope": claims.wall_scope,
                                             "time_pair": pair, "build_id": None, "refusal_code": None,
                                             "audit_ref": "evt_" + secrets.token_hex(16)})
        return error(404, "not_found")

    # ---------------------------------------------------------------- audit-service

    ASK_TYPES = {"release.loaded": "A", "call.refused": "A", "question.received": "A+S", "answer.reopened": "A+S",
                 "feedback.recorded": "A"}

    def _store_event(self, event_type: str, ids: dict, fields: dict, *, outcome="ok", reason_code=None,
                     payloads=None, with_session=False) -> dict:
        event_id = "evt_" + secrets.token_hex(16)
        event = {"event_id": event_id, "seq": len(self.events) + 1, "event_time": now_ts(), "event_type": event_type,
                 "outcome": outcome, "reason_code": reason_code, "ids": ids, "fields": fields,
                 "payloads": payloads or [], "with_session": with_session}
        self.events.append(event)
        return event

    def _audit(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.audit_down:
            raise httpx.ConnectError("audit-service is stopped")
        caller = self._assertion(request, "audit-service")
        if path == "/v1/events" and request.method == "POST":
            body = self._exact(self._json(request), {"event_type", "outcome", "reason_code", "pair_of", "ids",
                                                     "fields", "payloads", "idempotency_key"})
            event_type = body["event_type"]
            credential = self.ASK_TYPES.get(event_type)
            if credential is None:
                return error(403, "event_type_not_allowed")
            if event_type in self.audit_fail:
                return error(503, "audit_unavailable")
            token = self._bearer(request)
            ids = dict(body["ids"])
            if credential == "A+S":
                claims, _ = self._session(request, "audit-service", caller, check_open=False)
                from_token = {"actor": claims.sub, "session_id": claims.sid, "run_id": claims.run,
                              "turn_id": claims.trn, "conversation_id": claims.cnv, "wall_scope": claims.wall_scope}
                for key, value in ids.items():
                    if key in from_token and from_token[key] != value:
                        return error(422, "ids_conflict")
                ids.update({k: v for k, v in from_token.items() if v is not None})
            elif token is not None:
                return error(422, "validation_failed")
            else:
                ids.setdefault("actor", "service:" + caller.identity)
                if ids["actor"].startswith("service:") and ids["actor"] != "service:" + caller.identity:
                    return error(422, "ids_conflict")
            try:
                check_fields(body["fields"])
            except ValueError:
                return error(422, "fields_not_content_free")
            if body["payloads"] and not ids.get("actor", "").startswith(("person:", "system:")):
                return error(422, "payload_needs_subject")
            event = self._store_event(event_type, ids, body["fields"], outcome=body["outcome"],
                                      reason_code=body["reason_code"], payloads=body["payloads"],
                                      with_session=credential == "A+S")
            return ok({"event_id": event["event_id"], "seq": event["seq"], "event_time": event["event_time"],
                       "payload_refs": [{"payload_id": "pay_" + secrets.token_hex(16), "kind": p["kind"],
                                         "content_hmac": "x" * 43} for p in body["payloads"]]}, 201)
        if path == "/v1/answers" and request.method == "POST":
            claims, _ = self._session(request, "audit-service", caller, check_open=False)
            body = self._exact(self._json(request), {"question_ref", "outcome", "reason_code", "answer",
                                                     "envelopes", "fields"})
            if "answers" in self.audit_fail:
                return error(503, "audit_unavailable")
            question = next((e for e in self.events if e["event_id"] == body["question_ref"]
                             and e["event_type"] == "question.received"), None)
            if question is None or question["ids"].get("turn_id") != claims.trn:
                return error(422, "question_ref_invalid")
            if any(a["turn_id"] == claims.trn for a in self.answers.values()):
                return error(409, "answer_already_filed")
            facts = set()
            for envelope in body["envelopes"]:
                try:
                    checked = verify_envelope(envelope, self.keys.keyset, session_id=claims.sid, run_id=claims.run)
                except IfpError:
                    return error(422, "envelope_invalid")
                if self.recorded.get(checked["envelope_id"]) != claims.sid:
                    return error(422, "envelope_unknown")
                facts |= {fact["fact_id"] for fact in checked["facts"]}
            if any(c["fact_id"] not in facts for c in body["answer"]["citations"]):
                return error(422, "citation_unknown")
            try:
                check_fields(body["fields"])
            except ValueError:
                return error(422, "fields_not_content_free")
            ids = {"actor": claims.sub, "session_id": claims.sid, "run_id": claims.run, "turn_id": claims.trn,
                   "conversation_id": claims.cnv, "wall_scope": claims.wall_scope}
            fields = dict(body["fields"], envelope_ids=[e["body"]["envelope_id"] for e in body["envelopes"]],
                          question_ref=body["question_ref"])
            event = self._store_event("answer.filed", ids, fields, outcome=body["outcome"],
                                      reason_code=body["reason_code"])
            receipt = {"answer_ref": event["event_id"], "question_ref": body["question_ref"], "seq": event["seq"],
                       "event_time": event["event_time"], "chain_hash": "3b" * 32, "answer_hmac": "y" * 43,
                       "envelope_ids": fields["envelope_ids"], "anchored": False, "anchor_seq": None}
            question_text = (question["payloads"] or [{}])[0].get("text")
            self.answers[event["event_id"]] = {
                "receipt": receipt, "turn_id": claims.trn, "conversation_id": claims.cnv,
                "wall_scope": claims.wall_scope, "actor": claims.sub, "filed_at": event["event_time"],
                "question": {"text": question_text}, "answer": body["answer"], "envelopes": body["envelopes"],
                "outcome": body["outcome"], "fields": body["fields"]}
            return ok(receipt, 201)
        found = re.fullmatch(r"/v1/answers/(evt_[0-9a-f]{32})", path)
        if found and request.method == "GET":
            claims, _ = self._session(request, "audit-service", caller, check_open=False)
            purpose = dict(request.url.params).get("purpose", "reopen")
            stored = self.answers.get(found.group(1))
            if stored is None or stored["actor"] != claims.sub or stored["wall_scope"] != claims.wall_scope:
                return error(404, "not_found")
            if found.group(1) in self.erased:
                return error(410, "payload_erased")
            if "answer.reopened" in self.audit_fail:
                return error(503, "audit_unavailable")
            event = self._store_event("answer.reopened", {"actor": claims.sub, "session_id": claims.sid,
                                                          "wall_scope": claims.wall_scope},
                                      {"answer_ref": found.group(1), "purpose": purpose, "stage": "released"},
                                      with_session=True)
            return ok(dict({k: v for k, v in stored.items() if k != "actor"}, audit_ref=event["event_id"]))
        return error(404, "not_found")

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]

    # ---------------------------------------------------------------- embedding

    @staticmethod
    def vector(text: str) -> list[float]:
        out = [0.0] * 384
        for word in re.findall(r"[a-z0-9-]+", text.lower()):
            digest = hashlib.sha256(word.encode()).digest()
            out[int.from_bytes(digest[:2], "big") % 384] += 1.0
        norm = math.sqrt(sum(x * x for x in out)) or 1.0
        return [x / norm for x in out]

    def _embedding(self, request: httpx.Request, path: str) -> httpx.Response:
        if self.embedding_down:
            raise httpx.ConnectError("embedding is stopped")
        if request.headers.get("X-IFP-Assertion"):
            return httpx.Response(400, text="a third-party server receives no assertion")
        body = self._json(request)
        if path != "/embed" or not isinstance(body, dict) or set(body) != {"inputs", "normalize", "truncate"}:
            return httpx.Response(422, text="wrong shape")
        inputs = body["inputs"]
        if not isinstance(inputs, list) or not inputs or len(inputs) > 32 or any(not x for x in inputs):
            return httpx.Response(400, json={"error": "inputs cannot be empty", "error_type": "Empty"})
        self.embedded += inputs
        return ok([self.vector(text) for text in inputs])

    # ---------------------------------------------------------------- oversight-service

    def _oversight(self, request: httpx.Request, path: str) -> httpx.Response:
        self._assertion(request, "oversight-service")
        self.oversight_calls.append({"method": request.method, "path": path, "query": str(request.url.query),
                                     "body": request.content, "authorization": request.headers.get("Authorization")})
        return ok({"echo": path})


# ------------------------------------------------------------------ level L2: the same object behind a port


def asgi_app(platform: FakePlatform, control=None):
    """An ASGI application that answers every request with platform.handle(). `control`
    (optional) answers paths under /_test/ for the test runner."""

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]]
        host = next((v for k, v in headers if k.lower() == "host"), "localhost").split(":")[0]
        raw_path = scope.get("raw_path") or scope["path"].encode()
        query = scope.get("query_string") or b""
        url = f"http://{host}{raw_path.decode('latin-1')}" + (f"?{query.decode('latin-1')}" if query else "")
        request = httpx.Request(scope["method"], url, headers=headers, content=body)
        try:
            if control is not None and scope["path"].startswith("/_test/"):
                response = await control(request)
            else:
                response = await platform.handle(request)
        except httpx.ConnectError:
            response = httpx.Response(503, json={"error": {"code": "stopped", "message": "stopped",
                                                           "audit_ref": None}})
        await send({"type": "http.response.start", "status": response.status_code,
                    "headers": [(k.encode(), v.encode()) for k, v in response.headers.items()
                                if k.lower() not in ("content-length", "transfer-encoding")]})
        try:
            whole = response.content  # an answer made in memory
        except httpx.ResponseNotRead:
            whole = None  # an event stream: sent as it is made
        if whole is not None:
            await send({"type": "http.response.body", "body": whole, "more_body": False})
            return
        async for chunk in response.aiter_raw():
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    return app
