"""Fakes for the unit tests: Keycloak, ask-service and a browser.

FakeKeycloak   the realm's token address (code + PKCE, refresh, token exchange, logout) and its
               public keys, as keycloak-realm.md describes them; signs RS256 tokens with a test
               key. authorize() plays Keycloak's sign-in page for the browser.
FakeAsk        ask-service as strict as the real one: every call must carry the portal's service
               assertion (checked with the portal's public key: iss, aud, cell, mth, pth) and an
               exchanged token (aud ifp-platform-eu, azp ifp-portal-eu); POST /v1/turns refuses
               unknown fields; a turn is readable only by its owner (404 for anybody else). It
               records every request it receives.
Browser        drives the portal through Django's test client like a browser: follows the sign-in,
               keeps cookies (drops deleted ones), sends the CSRF header on changing requests,
               keeps every response for the token search of PRT-03.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.parse
import uuid
from typing import Literal

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import BaseModel, ConfigDict, Field

ISSUER = "http://localhost:8082/realms/ifp"
REALM_INSIDE = "http://keycloak:8080/realms/ifp/protocol/openid-connect"
CLIENTS = {"ifp-portal-eu": "demo-portal-eu-secret", "ifp-portal-us": "demo-portal-us-secret"}
REDIRECTS = {"ifp-portal-eu": "http://localhost:8080/api/v1/auth/callback",
             "ifp-portal-us": "http://localhost:8081/api/v1/auth/callback"}
USERS = {
    "rob.risk": ("Rob Risk", ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"]),
    "clara.client": ("Clara Client", ["/roles/client-manager", "/regions/EU", "/mandates/M-EU-001"]),
    "carl.compliance": ("Carl Compliance", ["/roles/compliance-officer", "/regions/EU", "/regions/US"]),
    "cora.compliance": ("Cora Compliance", ["/roles/compliance-officer", "/regions/EU", "/regions/US"]),
    "stella.steward": ("Stella Steward", ["/roles/data-steward", "/regions/EU", "/regions/US"]),
}
JWT_SHAPE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")

QUESTION_MARKER = "QMARK-5150-the-question-a-person-typed"
ANSWER_MARKER = "AMARK-7731-answer-of-record"
FACT_VALUE = "0.4242"


def sub_of(username: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, username))


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def error(status: int, code: str, message: str = "Refused.", audit_ref: str | None = None) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "audit_ref": audit_ref}})


# ------------------------------------------------------------------ Keycloak


class FakeKeycloak:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-" + secrets.token_hex(4)
        self.hmac = secrets.token_bytes(32)
        self.codes: dict[str, dict] = {}
        self.sessions: dict[str, str] = {}  # sid -> username, while the sign-in session lives
        self.requests: list[tuple[str, dict]] = []
        self.fail: dict[str, object] = {}  # grant -> "down" | (status, error)
        self.issued: list[str] = []
        self.access_lifetime = 300
        self.logged_out: list[str] = []
        self.certs_down = False

    # ---- tokens
    def public_jwk(self) -> dict:
        numbers = self.key.public_key().public_numbers()
        return {"kid": self.kid, "kty": "RSA", "alg": "RS256", "use": "sig",
                "n": b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
                "e": b64url(numbers.e.to_bytes(3, "big"))}

    def sign(self, claims: dict) -> str:
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})
        self.issued.append(token)
        return token

    def access_token(self, username: str, sid: str, *, aud: str, azp: str, lifetime: int | None = None,
                     auth_time: int | None = None) -> str:
        name, groups = USERS[username]
        now = int(time.time())
        return self.sign({
            "iss": ISSUER, "aud": aud, "azp": azp, "sub": sub_of(username), "typ": "Bearer", "sid": sid,
            "preferred_username": username, "name": name, "auth_time": auth_time or now, "iat": now,
            "exp": now + (self.access_lifetime if lifetime is None else lifetime), "ifp_groups": groups,
            "jti": secrets.token_hex(8),
        })

    def refresh_token(self, username: str, sid: str, client: str) -> str:
        now = int(time.time())
        token = jwt.encode({"iss": ISSUER, "typ": "Refresh", "sid": sid, "azp": client, "sub": sub_of(username),
                            "iat": now, "exp": now + 1800, "jti": secrets.token_hex(8)}, self.hmac, algorithm="HS256")
        self.issued.append(token)
        return token

    def verify(self, token: str, audience: str | None = None) -> dict:
        return jwt.decode(token, self.key.public_key(), algorithms=["RS256"], issuer=ISSUER, audience=audience,
                          options={"verify_aud": audience is not None})

    # ---- the browser at the sign-in page
    def authorize(self, url: str, username: str = "rob.risk", *, prompt_ok: bool = True) -> str:
        """Plays the sign-in page: checks the request as Keycloak does, returns the callback address."""
        parts = urllib.parse.urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == ISSUER + "/protocol/openid-connect/auth", url
        query = dict(urllib.parse.parse_qsl(parts.query))
        client = query["client_id"]
        assert client in CLIENTS and query["response_type"] == "code" and query["scope"] == "openid"
        assert query["redirect_uri"] == REDIRECTS[client], "Keycloak refuses another redirect address"
        assert query["code_challenge_method"] == "S256" and query["code_challenge"], "PKCE is required"
        sid = secrets.token_hex(8)
        self.sessions[sid] = username
        code = secrets.token_urlsafe(24) + "." + sid
        self.codes[code] = {"username": username, "client": client, "challenge": query["code_challenge"],
                            "redirect_uri": query["redirect_uri"], "nonce": query.get("nonce"), "sid": sid,
                            "prompt": query.get("prompt")}
        back = {"state": query["state"], "session_state": sid, "iss": ISSUER, "code": code}
        return query["redirect_uri"] + "?" + urllib.parse.urlencode(back)

    # ---- the token address
    def _client(self, request: httpx.Request) -> str | None:
        header = request.headers.get("authorization", "")
        if not header.startswith("Basic "):
            return None
        client, _, secret = base64.b64decode(header[6:]).decode().partition(":")
        return client if CLIENTS.get(client) == secret else None

    def _failure(self, grant: str) -> httpx.Response | None:
        failure = self.fail.get(grant)
        if failure == "down":
            raise httpx.ConnectError("keycloak is down")
        if isinstance(failure, tuple):
            return httpx.Response(failure[0], json={"error": failure[1], "error_description": "x"})
        return None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        form = dict(urllib.parse.parse_qsl(request.content.decode())) if request.content else {}
        self.requests.append((path, form))
        if request.url.host != "keycloak" or not path.startswith("/realms/ifp/protocol/openid-connect/"):
            return httpx.Response(404)
        name = path.rsplit("/", 1)[1]
        if name == "certs":
            if self.certs_down or self.fail.get("certs") == "down":
                raise httpx.ConnectError("down")
            return httpx.Response(200, json={"keys": [self.public_jwk()]})
        if request.method != "POST":
            return httpx.Response(405)
        client = self._client(request)
        if name == "logout":
            if client is None:
                return httpx.Response(401, json={"error": "unauthorized_client"})
            try:
                claims = jwt.decode(form.get("refresh_token", ""), self.hmac, algorithms=["HS256"])
            except jwt.PyJWTError:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.sessions.pop(claims["sid"], None)
            self.logged_out.append(form["refresh_token"])
            return httpx.Response(204)
        if name != "token":
            return httpx.Response(404)
        grant = form.get("grant_type")
        short = {"authorization_code": "code", "refresh_token": "refresh",
                 "urn:ietf:params:oauth:grant-type:token-exchange": "exchange"}.get(grant, "other")
        failed = self._failure(short)
        if failed is not None:
            return failed
        if client is None:
            return httpx.Response(401, json={"error": "unauthorized_client"})
        if short == "code":
            return self._code(client, form)
        if short == "refresh":
            return self._refresh(client, form)
        if short == "exchange":
            return self._exchange(client, form)
        return httpx.Response(400, json={"error": "unsupported_grant_type"})

    def _code(self, client: str, form: dict) -> httpx.Response:
        found = self.codes.pop(form.get("code", ""), None)
        if found is None or found["client"] != client or found["redirect_uri"] != form.get("redirect_uri"):
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        if b64url(hashlib.sha256(verifier.encode()).digest()) != found["challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "PKCE verification failed"})
        username, sid = found["username"], found["sid"]
        now = int(time.time())
        name, _ = USERS[username]
        id_token = self.sign({"iss": ISSUER, "aud": client, "azp": client, "sub": sub_of(username), "typ": "ID",
                              "nonce": found["nonce"], "iat": now, "exp": now + 300, "auth_time": now,
                              "preferred_username": username, "name": name, "sid": sid})
        return httpx.Response(200, json={
            "access_token": self.access_token(username, sid, aud=client, azp=client), "expires_in": self.access_lifetime,
            "refresh_token": self.refresh_token(username, sid, client), "refresh_expires_in": 1800,
            "id_token": id_token, "token_type": "Bearer", "scope": "openid profile ifp-entitlements"})

    def _refresh(self, client: str, form: dict) -> httpx.Response:
        try:
            claims = jwt.decode(form.get("refresh_token", ""), self.hmac, algorithms=["HS256"])
        except jwt.PyJWTError:
            return httpx.Response(400, json={"error": "invalid_grant"})
        username = self.sessions.get(claims["sid"])
        if username is None or claims["azp"] != client:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Session not active"})
        return httpx.Response(200, json={
            "access_token": self.access_token(username, claims["sid"], aud=client, azp=client),
            "expires_in": self.access_lifetime, "refresh_token": self.refresh_token(username, claims["sid"], client),
            "token_type": "Bearer"})

    def _exchange(self, client: str, form: dict) -> httpx.Response:
        try:
            claims = self.verify(form.get("subject_token", ""), audience=client)
        except jwt.PyJWTError:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "invalid subject token"})
        if self.sessions.get(claims["sid"]) is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        audience, scope = form.get("audience", ""), form.get("scope", "")
        if form.get("subject_token_type") != "urn:ietf:params:oauth:token-type:access_token" \
                or form.get("requested_token_type") != "urn:ietf:params:oauth:token-type:access_token":
            return httpx.Response(400, json={"error": "invalid_request"})
        if audience not in ("ifp-platform-eu", "ifp-platform-us") or scope != "ifp-aud-" + audience.removeprefix("ifp-"):
            return httpx.Response(400, json={"error": "invalid_request", "error_description": "audience not available"})
        token = self.access_token(claims["preferred_username"], claims["sid"], aud=audience, azp=client,
                                  auth_time=claims["auth_time"])
        return httpx.Response(200, json={"access_token": token, "expires_in": 300, "token_type": "Bearer",
                                         "issued_token_type": "urn:ietf:params:oauth:token-type:access_token"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


# ------------------------------------------------------------------ ask-service


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Latest(_Strict):
    mode: Literal["latest"]


class _Fixed(_Strict):
    mode: Literal["fixed"]
    as_of: str
    known_at: str


class _Cross(_Strict):
    cell: Literal["eu", "us"]
    context_id: str


class _TurnBody(_Strict):
    question: str
    context_id: str
    conversation_id: str | None
    agent: str
    time: _Latest | _Fixed = Field(discriminator="mode")
    shown_model_routes: list[Literal["local", "hosted"]]
    build_if_missing: bool
    cross_region: _Cross | None


LABELS = {"eu-m001": "Mandate M-EU-001 (EU)", "eu-m002": "Mandate M-EU-002 (EU)", "eu-public": "Public (EU)"}
MODEL_ROUTE = {"route": "local", "engine": "stub", "rule": "walled-or-resident", "hosted_configured": False}


def context_item(context_id: str) -> dict:
    return {"context_id": context_id, "label": LABELS.get(context_id, context_id), "region": "EU",
            "barrier": "mandate" if "-m" in context_id else "none", "walls": [],
            "agents": [{"agent": "risk", "display_name": "Risk agent", "description": "Factor exposures.",
                        "default": True, "view": {"state": "live", "built_at": "2026-12-21T08:40:58Z",
                                                  "max_age_hours": 168}, "model_route": MODEL_ROUTE}],
            "automatic_model_routes": ["local"], "cross_region": []}


class FakeAsk:
    def __init__(self, keycloak: FakeKeycloak, cell: str = "eu"):
        self.kc = keycloak
        self.cell = cell
        self.requests: list[dict] = []
        self.turns: dict[str, dict] = {}
        self.conversations: dict[str, dict] = {}
        self.answers: dict[tuple[str, str], tuple[int, dict]] = {}  # (method, path) -> answer, set by a test
        self.down = False
        self.slow_seconds = 0.0
        self.token_invalid_once = False
        self.event_count = 9  # status... then the filed answer and done
        self.stream_mode: dict = {}  # "hang_after": n | "break_after": n | "close_after": n
        self.streams_closed = 0
        self.contexts = ["eu-m001", "eu-m002"]
        self.feedback: list[dict] = []  # what the platform recorded (feedback.recorded)
        from ifp_common import keys

        folder = os.environ["IFP_KEYS_DIR"]
        self.portal_key = keys.load_private_key("assertion", folder).public_key()

    # ---- the checks of the real service
    def _check(self, request: httpx.Request) -> tuple[dict | None, httpx.Response | None]:
        assertion = request.headers.get("x-ifp-assertion")
        if not assertion:
            return None, error(401, "assertion_missing")
        try:
            claims = jwt.decode(assertion, self.portal_key, algorithms=["EdDSA"], audience="ask-service")
        except jwt.PyJWTError:
            return None, error(401, "assertion_invalid")
        if claims.get("iss") != "portal" or claims.get("cell") != self.cell or claims.get("mth") != request.method \
                or claims.get("pth") != request.url.path:
            return None, error(401, "assertion_invalid")
        header = request.headers.get("authorization", "")
        if not header.startswith("Bearer "):
            return None, error(401, "unauthenticated")
        try:
            person = self.kc.verify(header[7:])
        except jwt.PyJWTError:
            return None, error(401, "keycloak_token_invalid")
        aud = person.get("aud")
        if aud != f"ifp-platform-{self.cell}" and not (isinstance(aud, list) and f"ifp-platform-{self.cell}" in aud):
            return None, error(401, "keycloak_wrong_audience")
        if person.get("azp") != f"ifp-portal-{self.cell}":
            return None, error(403, "keycloak_client_not_allowed")
        if self.token_invalid_once:
            self.token_invalid_once = False
            return None, error(401, "keycloak_token_invalid")
        return person, None

    def _record(self, request: httpx.Request, person: dict | None) -> None:
        self.requests.append({"method": request.method, "path": request.url.path,
                              "query": dict(urllib.parse.parse_qsl(request.url.query.decode())),
                              "raw_query": request.url.query,
                              "headers": dict(request.headers), "body": request.content,
                              "person": person})

    def calls(self, path_prefix: str = "/v1/") -> list[dict]:
        return [r for r in self.requests if r["path"].startswith(path_prefix)]

    # ---- turns
    def _turn(self, body: dict, person: dict) -> dict:
        turn_id = "trn_" + secrets.token_hex(16)
        conversation_id = body["conversation_id"] or "cnv_" + secrets.token_hex(16)
        conversation = self.conversations.setdefault(conversation_id, {"owner": person["sub"], "turns": []})
        conversation["turns"].append(turn_id)
        route = {"agent": "risk", "display_name": "Risk agent", "routed": "automatic", "reason_code": "role_default",
                 "alternatives": [], "model_route": MODEL_ROUTE}
        context = {"context_id": body["context_id"], "label": LABELS.get(body["context_id"], body["context_id"]),
                   "region": "EU"}
        turn = {"turn_id": turn_id, "conversation_id": conversation_id, "seq": len(conversation["turns"]),
                "status": "running", "context": context, "route": route, "time": body["time"],
                "owner": person["sub"], "question": body["question"]}
        self.turns[turn_id] = turn
        return turn

    def events_of(self, turn: dict) -> list[str]:
        turn_id = turn["turn_id"]
        at = "2026-12-21T09:15:31Z"
        receipt_ref = "evt_" + hashlib.sha256(turn_id.encode()).hexdigest()[:32]
        kinds: list[tuple[str, dict]] = [("status", {"code": "checking_access", "detail": None}),
                                         ("route", dict(turn["route"]))]
        for n in range(max(0, self.event_count - 9)):
            kinds.append(("status", {"code": "calling_operation",
                                     "detail": {"operation": "portfolio_factor_exposures", "summary": f"step {n}"}}))
        kinds += [
            ("status", {"code": "filing_answer", "detail": None}),
            ("evidence", {"verified": True, "envelope": {"envelope_id": "env_" + "1" * 32, "facts": [
                {"fact_id": "env_" + "1" * 32 + ":1", "statement": f"Value exposure is {FACT_VALUE}.",
                 "values": {"exposure": FACT_VALUE}}]}}),
            ("text", {"text": f"The largest exposure is Value at {FACT_VALUE} [1]. {ANSWER_MARKER}"}),
            ("citation", {"marker": 1, "fact_id": "env_" + "1" * 32 + ":1", "verified": True}),
            ("withheld", {"items_outside_view": 117, "standing_restriction_notice": False, "sources_left_out": []}),
            ("receipt", {"audit_ref": receipt_ref, "evidence_state": "verified", "dropped_items": 0}),
            ("done", {"status": "answered", "receipt_ref": receipt_ref, "evidence_state": "verified"}),
        ]
        out = []
        for seq, (kind, data) in enumerate(kinds, start=1):
            payload = {"turn_id": turn_id, "seq": seq, "at": at, **data}
            out.append(f"id: {seq}\nevent: {kind}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n")
        turn["receipt_ref"] = receipt_ref
        return out

    def stored_turn(self, turn: dict) -> dict:
        receipt_ref = turn.get("receipt_ref") or "evt_" + hashlib.sha256(turn["turn_id"].encode()).hexdigest()[:32]
        return {"turn_id": turn["turn_id"], "conversation_id": turn["conversation_id"], "seq": turn["seq"],
                "status": turn.get("final", "answered"), "content_state": "shown", "context": turn["context"],
                "route": turn["route"], "time": turn["time"], "question": turn["question"],
                "answer": {"text": f"Value at {FACT_VALUE} [1]. {ANSWER_MARKER}", "citations": []},
                "evidence": [], "withheld": None, "receipt": {"audit_ref": receipt_ref},
                "refusal": None, "created_at": "2026-12-21T09:14:40Z", "finished_at": "2026-12-21T09:15:31Z"}

    # ---- feedback (api/ask-service.md 5.7): the owner, the pair, an answered turn; no free text
    FEEDBACK_PAIRS = {(1, "helpful"), (-1, "wrong"), (-1, "stale"), (-1, "missing_source"), (-1, "should_not_see")}

    def _feedback(self, turn_id: str, request: httpx.Request, person: dict) -> httpx.Response:
        turn = self.turns.get(turn_id)
        if turn is None or turn["owner"] != person["sub"]:
            return error(404, "not_found", audit_ref="evt_" + "9" * 32)
        try:
            body = json.loads(request.content)
        except ValueError:
            return error(422, "validation_failed")
        if not isinstance(body, dict) or set(body) != {"rating", "category"} \
                or (body.get("rating"), body.get("category")) not in self.FEEDBACK_PAIRS \
                or isinstance(body.get("rating"), bool):
            return error(422, "validation_failed")
        if turn.get("final", "answered") != "answered":
            return error(409, "turn_not_answered")
        self.feedback.append({"turn_id": turn_id, "owner": person["sub"], "rating": body["rating"],
                              "category": body["category"], "incident": body["category"] == "should_not_see"})
        return httpx.Response(200, json={"turn_id": turn_id, "rating": body["rating"], "category": body["category"],
                                         "created_at": "2026-12-21T09:20:05Z"})

    # ---- the transports
    def _route(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("ask-service is down")
        if self.slow_seconds:
            raise httpx.ReadTimeout("too slow")
        path = request.url.path
        if path == "/readyz":
            self._record(request, None)
            return httpx.Response(200, json={"status": "ready", "checks": {"local_model": True}})
        person, refused = self._check(request)
        self._record(request, person)
        if refused is not None:
            return refused
        answer = self.answers.get((request.method, path))
        if answer is not None:
            return httpx.Response(answer[0], json=answer[1])
        if request.method == "GET" and path == "/v1/contexts":
            if request.url.query:
                return error(422, "validation_failed")
            return httpx.Response(200, json={"items": [context_item(c) for c in self.contexts], "next_cursor": None})
        match = re.fullmatch(r"/v1/contexts/([^/]+)/suggestions", path)
        if request.method == "GET" and match:
            return httpx.Response(200, json={"items": [{"id": "risk-q1", "agent": "risk", "question": "What?"}],
                                             "next_cursor": None})
        if request.method == "POST" and path == "/v1/turns":
            try:
                body = _TurnBody.model_validate_json(request.content).model_dump()
            except Exception:
                return error(422, "validation_failed")
            if body["conversation_id"] is not None:
                conversation = self.conversations.get(body["conversation_id"])
                if conversation is None or conversation["owner"] != person["sub"]:
                    return error(404, "not_found", audit_ref="evt_" + "9" * 32)
            turn = self._turn(body, person)
            return httpx.Response(201, json={k: v for k, v in turn.items() if k not in ("owner", "question")})
        match = re.fullmatch(r"/v1/turns/(trn_[0-9a-f]{32})/feedback", path)
        if match and request.method == "POST":
            return self._feedback(match.group(1), request, person)
        match = re.fullmatch(r"/v1/turns/(trn_[0-9a-f]{32})(/cancel)?", path)
        if match:
            turn = self.turns.get(match.group(1))
            if turn is None or turn["owner"] != person["sub"]:
                return error(404, "not_found", audit_ref="evt_" + "9" * 32)
            if match.group(2) and request.method == "POST":
                if turn.get("final"):
                    return error(409, "turn_finished")
                turn["final"] = "cancelled"
                return httpx.Response(200, json={"turn_id": turn["turn_id"], "status": "cancelled"})
            if request.method == "GET" and not match.group(2):
                return httpx.Response(200, json=self.stored_turn(turn))
        return error(404, "not_found")

    def sync_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._route)

    async def _async_route(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("ask-service is down")
        if self.slow_seconds:
            raise httpx.ReadTimeout("no answer in time")
        match = re.fullmatch(r"/v1/turns/(trn_[0-9a-f]{32})/events", request.url.path)
        if not match:
            return self._route(request)
        person, refused = self._check(request)
        self._record(request, person)
        if refused is not None:
            return refused
        turn = self.turns.get(match.group(1))
        if turn is None or turn["owner"] != person["sub"]:
            return error(404, "not_found", audit_ref="evt_" + "9" * 32)
        header = request.headers.get("last-event-id")
        raw = header if header else dict(urllib.parse.parse_qsl(request.url.query.decode())).get("after")
        after = int(raw) if raw else 0
        events = self.events_of(turn)
        mode = dict(self.stream_mode)
        fake = self

        async def body():
            try:
                yield b"retry: 2000\n\n"
                for index, text in enumerate(events, start=1):
                    if index <= after:
                        continue
                    if mode.get("hang_after") is not None and index > mode["hang_after"]:
                        await asyncio.sleep(3600)
                    if mode.get("break_after") is not None and index > mode["break_after"]:
                        raise httpx.ReadError("the connection broke")
                    if mode.get("close_after") is not None and index > mode["close_after"]:
                        return
                    if index == 3:
                        yield b": keep-alive\n\n"
                    yield text.encode("utf-8")
                    await asyncio.sleep(0)
            finally:
                fake.streams_closed += 1

        return httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8",
                                            "cache-control": "no-store", "x-accel-buffering": "no"}, content=body())

    def async_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._async_route)


# ------------------------------------------------------------------ the browser


class Browser:
    def __init__(self, client, keycloak: FakeKeycloak):
        self.client = client
        self.kc = keycloak
        self.responses: list = []
        self.csrf: str | None = None

    def _keep(self, response):
        self.responses.append(response)
        for name, morsel in list(self.client.cookies.items()):
            if morsel["max-age"] in (0, "0") or (morsel.value == "" and morsel["expires"]):
                del self.client.cookies[name]
        csrf = self.client.cookies.get("ifp_eu_csrf")
        if csrf is not None:
            self.csrf = csrf.value
        return response

    def get(self, path: str, **headers):
        return self._keep(self.client.get(path, headers=headers or None))

    def send(self, method: str, path: str, body=None, *, csrf: bool = True, raw: bytes | None = None, **headers):
        if csrf and self.csrf:
            headers.setdefault("X-CSRFToken", self.csrf)
        data = raw if raw is not None else (json.dumps(body) if body is not None else "")
        return self._keep(getattr(self.client, method.lower())(path, data=data, content_type="application/json",
                                                               headers=headers or None))

    def sign_in(self, username: str = "rob.risk", next_path: str = "/ask"):
        self.get("/api/v1/me")
        start = self.get("/api/v1/auth/login?next=" + urllib.parse.quote(next_path, safe="/"))
        assert start.status_code == 302, start.status_code
        back = urllib.parse.urlsplit(self.kc.authorize(start["Location"], username))
        done = self.get(back.path + "?" + back.query)
        assert done.status_code == 302 and done["Location"] == next_path, (done.status_code, done.get("Location"))
        return done

    def turn_body(self, **changes) -> dict:
        body = {"question": QUESTION_MARKER + " What are the largest factor exposures of mandate M-EU-001?",
                "context_id": "eu-m001", "conversation_id": None, "agent": "automatic", "time": {"mode": "latest"},
                "shown_model_routes": ["local"], "build_if_missing": False, "cross_region": None}
        body.update(changes)
        return body
