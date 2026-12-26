"""Stand-ins for every callee of oversight-service, behind one httpx transport (level L1).

Each checks what the real service checks where it matters here: the assertion (audience, cell,
method and path, one use, caller oversight-service), the session token (signature, audience,
kind steward) and the approval token (tokens.md 5.3, once). The session service keeps approval
records with the rules of tokens.md 5.1 (roles from the person's own token, two people, the
kinds), so that a two-person action runs through end to end; the finer rules (sign-in age,
expiry) are its own unit tests'. Everything that reaches a stand-in is recorded.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid

import httpx
import jwt

from ifp_common import _b64, _jws
from ifp_common.assertion import ReplayCache, verify_assertion
from ifp_common.envelope import canonical_json
from ifp_common.errors import IfpError
from ifp_common.session import verify_approval_token, verify_session_token

ISSUER = "http://localhost:8082/realms/ifp"
PERSONS = {
    "stella.steward": ["/roles/data-steward", "/regions/EU", "/regions/US"],
    "carl.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "cora.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "rob.risk": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"],
}
SUBS = {name: str(uuid.uuid5(uuid.NAMESPACE_URL, "ifp-test/" + name)) for name in PERSONS}
WALLED_PRODUCT = "internal.holdings"
PUBLIC_EVENT = "evt_" + "1" * 32
WALLED_EVENT = "evt_" + "2" * 32
RESTRICTION_EVENT = "evt_" + "3" * 32


def ok(body, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def error(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": "x", "audit_ref": None}})


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


def now_ts() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Realm:
    """The realm's signing key: mints the persons' exchanged tokens; its JWKS."""

    def __init__(self, key):
        self.key = key
        self.kid = "test-realm-key"

    def jwks(self) -> dict:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        public.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return {"keys": [public]}

    def token(self, person: str, **changes) -> str:
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "ifp-platform-eu", "azp": "ifp-portal-eu", "sub": SUBS[person],
                  "preferred_username": person, "name": person.title(), "auth_time": now - 60, "iat": now - 2,
                  "exp": now + 298, "typ": "Bearer", "ifp_groups": list(PERSONS[person])}
        claims.update(changes)
        return jwt.encode({k: v for k, v in claims.items() if v is not ...}, self.key, algorithm="RS256",
                          headers={"kid": self.kid})


class Platform:
    """The five callees of oversight-service (and Keycloak's keys through session-service)."""

    def __init__(self, keys, realm: Realm):
        self.keys = keys
        self.realm = realm
        self.replay = ReplayCache()
        self.down: set[str] = set()           # host names that cannot be reached
        self.unavailable: set[str] = set()    # host names that answer 503
        self.calls: list[tuple[str, str, str]] = []
        # session-service
        self.sessions: dict[str, dict] = {}   # sid -> {"claims", "closed"}
        self.steward_refusal: str | None = None
        self.approvals: dict[str, dict] = {}
        self.approval_bodies: list[dict] = []
        # registry-api
        self.restrictions: dict[str, dict] = {}
        self.used_approvals: set[str] = set()
        self.build_queries: list[dict] = []
        self.registry_answer: tuple[int, str] | None = None
        # audit-service
        self.events: list[dict] = []
        self.erased: list[str] = []
        self.audit_queries: list[dict] = []
        # steward-query
        self.envelope_mode = "good"            # good, broken, query-api
        self.sparql_bodies: list[dict] = []
        self.steward_paths: list[str] = []
        self.steward_refusal_code: tuple[int, str] | None = None

    # ---------------------------------------------------------------- the transport

    def handler(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.calls.append((host, request.method, path))
        if host in self.down:
            raise httpx.ConnectError(f"{host} is stopped")
        if host in self.unavailable and path not in ("/healthz",):
            return error(503, host.rsplit("-", 1)[0].replace("-", "_") + "_unavailable")
        if path == "/healthz":
            return ok({"status": "ok"})
        audience = host.rsplit("-", 1)[0]  # session-service-eu -> session-service
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, path,
                                  self.keys.keyset(), audience=audience, cell="eu", replay=self.replay)
        assert caller.identity == "oversight-service", caller.identity
        handler = getattr(self, "_" + audience.replace("-", "_"))
        try:
            return handler(request, path, caller)
        except IfpError as refused:
            return error(refused.status, refused.code)

    def bearer(self, request: httpx.Request) -> str | None:
        value = request.headers.get("Authorization", "")
        return value[7:] if value.startswith("Bearer ") else None

    def steward_claims(self, request: httpx.Request, audience: str, caller):
        return verify_session_token(self.bearer(request), audience, self.keys.keyset(), caller, cell="eu")

    # ---------------------------------------------------------------- session-service

    def _person(self, request: httpx.Request) -> dict:
        token = self.bearer(request)
        assert token, "a person's call carries the person's Keycloak token"
        return jwt.decode(token, options={"verify_signature": False})

    def _session_service(self, request: httpx.Request, path: str, caller) -> httpx.Response:
        if path == "/v1/keycloak/jwks":
            return ok(self.realm.jwks())
        if path.startswith("/v1/sessions/") and path.endswith("/close"):
            sid = path.split("/")[3]
            assert json.loads(request.content) == {"reason": "work_done"}
            self.sessions[sid]["closed"] = True
            return ok({"sid": sid, "open": False, "close_reason": "work_done"})
        person = self._person(request)
        roles = {group.split("/")[2] for group in person["ifp_groups"] if group.startswith("/roles/")}
        if path == "/v1/steward-sessions":
            return self._open_steward(json.loads(request.content), person, roles)
        if path.startswith("/v1/approvals"):
            return self._approval(request, path, person, roles)
        return error(404, "not_found")

    def _open_steward(self, body: dict, person: dict, roles: set[str]) -> httpx.Response:
        assert set(body) == {"all_walls", "approval_id"}
        if self.steward_refusal:
            return error(403, self.steward_refusal)
        if not roles & {"data-steward", "compliance-officer"}:
            return error(403, "not_entitled")
        officer = "compliance-officer" in roles
        all_walls = body["all_walls"]
        basis, exp_walls = None, None
        if all_walls:
            if officer and body["approval_id"] is None:
                basis = "compliance_role"
            else:
                record = self.approvals.get(body["approval_id"] or "")
                if not record or record["status"] != "approved" or record["requested_by"] != person["sub"] \
                        or record["kind"] != "all_walls_session":
                    return error(403, "all_walls_not_approved")
                basis = "approval"
            exp_walls = int(time.time()) + 1800
        now = int(time.time())
        sid = new_id("ses")
        claims = {
            "iss": "session-service", "cell": "eu", "region": "EU", "sid": sid, "jti": sid, "kind": "steward",
            "aud": ["steward-query", "ontop-steward", "catalog-api", "audit-service"]
            + (["ontop-steward-allwalls"] if all_walls else []),
            "sub": "person:" + person["sub"], "sub_type": "person", "roles": sorted(roles), "agent": None,
            "projection": None, "contract": "steward", "holder": None,
            "wall_scope": "eu-all" if all_walls else "eu-public", "walls": [], "all_walls": all_walls,
            "purpose": "compliance_oversight" if officer else "stewardship", "run": None, "cnv": None, "trn": None,
            "qh": None, "tp": {"mode": "latest"},
            "flags": {"steward": True, "oversight": officer, "aggregate_only": False, "all_walls_basis": basis,
                      "approval_id": body["approval_id"] if basis == "approval" else None, "all_walls_exp": exp_walls},
            "pdi": str(uuid.uuid4()), "iat": now, "nbf": now, "exp": now + 600,
        }
        token = _jws.encode("ifp-session+jwt", "eu.session-service.session", claims, self.keys.session_key)
        self.sessions[sid] = {"claims": claims, "closed": False}
        return ok({"session_token": token, "session": {"sid": sid, "kind": "steward"},
                   "audit_ref": new_id("evt")}, 201)

    def _approval(self, request: httpx.Request, path: str, person: dict, roles: set[str]) -> httpx.Response:
        parts = path.split("/")
        sub = person["sub"]
        officer = "compliance-officer" in roles
        if path == "/v1/approvals" and request.method == "POST":
            body = json.loads(request.content)
            self.approval_bodies.append(body)
            if set(body) != {"kind", "target", "reason_code"}:
                return error(422, "validation_failed")
            wanted = "data-steward" if body["kind"] == "all_walls_session" else "compliance-officer"
            if wanted not in roles:
                return error(403, "not_entitled")
            record = {"approval_id": new_id("apr"), "kind": body["kind"], "cell": "eu", "status": "pending",
                      "requested_by": sub, "requested_at": now_ts(), "request_auth_time": now_ts(),
                      "target": body["target"], "reason_code": body["reason_code"], "decided_by": None,
                      "decided_at": None, "decision_auth_time": None, "valid_until": None, "used_at": None}
            self.approvals[record["approval_id"]] = record
            return ok(record, 201)
        if path == "/v1/approvals" and request.method == "GET":
            if not (officer or "data-steward" in roles):
                return error(403, "not_entitled")
            items = [r for r in self.approvals.values() if officer or r["requested_by"] == sub]
            return ok({"items": items[::-1], "next_cursor": None})
        record = self.approvals.get(parts[3])
        if record is None or not (officer or record["requested_by"] == sub):
            return error(404, "not_found")
        if len(parts) == 4:
            return ok(record)
        action = parts[4]
        if action == "decision":
            decision = json.loads(request.content).get("decision")
            if not officer:
                return error(403, "not_entitled")
            if record["requested_by"] == sub:
                return error(403, "same_person")
            if record["status"] != "pending":
                return error(409, "approval_not_pending")
            record.update(status="approved" if decision == "approve" else "rejected", decided_by=sub,
                          decided_at=now_ts(), decision_auth_time=now_ts())
            return ok(record)
        if action == "cancel":
            if record["requested_by"] != sub:
                return error(404, "not_found")
            record["status"] = "cancelled"
            return ok(record)
        if action == "token":
            if record["kind"] == "all_walls_session":
                return error(409, "approval_has_no_token")
            if sub not in (record["requested_by"], record["decided_by"]):
                return error(404, "not_found")
            if record["status"] == "used":
                return error(409, "approval_already_used")
            record.update(status="used", used_at=now_ts())
            now = int(time.time())
            claims = {"iss": "session-service", "cell": "eu", "jti": record["approval_id"],
                      "aud": "audit-service" if record["kind"] == "erasure" else "registry-api",
                      "apr": record["approval_id"], "kind": record["kind"], "requested_by": record["requested_by"],
                      "approved_by": record["decided_by"], "target": record["target"],
                      "reason_code": record["reason_code"], "iat": now, "exp": now + 120}
            token = _jws.encode("ifp-approval+jwt", "eu.session-service.session", claims, self.keys.session_key)
            return ok({"approval_token": token, "expires_at": now_ts(), "approval": record}, 201)
        return error(404, "not_found")

    # ---------------------------------------------------------------- registry-api

    def approval_of(self, request: httpx.Request, audience: str, kind: str) -> dict:
        claims = verify_approval_token(request.headers.get("X-IFP-Approval"), audience, self.keys.keyset(),
                                       cell="eu")
        if claims["kind"] != kind:
            raise IfpError(403, "approval_invalid", "x")
        if claims["apr"] in self.used_approvals:
            raise IfpError(409, "approval_already_used", "x")
        return claims

    def _registry_api(self, request: httpx.Request, path: str, caller) -> httpx.Response:
        if self.registry_answer is not None:
            return error(*self.registry_answer)
        if path == "/v1/builds":
            query = {name: request.url.params.get_list(name) for name in request.url.params}
            self.build_queries.append(query)
            walled = query["wall_scope"] == ["eu-all"]
            items = [{"build_id": "b_" + "1" * 32, "wall_scope": "eu-public"}]
            if walled:
                items.append({"build_id": "b_" + "2" * 32, "wall_scope": "eu-m001"})
            return ok({"items": items, "next_cursor": None})
        if path == "/v1/restrictions" and request.method == "POST":
            body = json.loads(request.content)
            claims = self.approval_of(request, "registry-api", "restriction_add")
            if claims["target"] != {"entities": body["entities"]} or claims["reason_code"] != body["reason_code"]:
                raise IfpError(403, "approval_invalid", "x")
            self.used_approvals.add(claims["apr"])
            restriction_id = new_id("rst")
            self.restrictions[restriction_id] = {"restriction_id": restriction_id, "entities": body["entities"],
                                                 "removed_at": None}
            return ok({**self.restrictions[restriction_id], "audit_ref": new_id("evt")}, 201)
        if path.startswith("/v1/restrictions/") and request.method == "DELETE":
            restriction_id = path.split("/")[3]
            claims = self.approval_of(request, "registry-api", "restriction_remove")
            if claims["target"] != {"restriction_id": restriction_id} or restriction_id not in self.restrictions:
                raise IfpError(403, "approval_invalid", "x")
            self.used_approvals.add(claims["apr"])
            self.restrictions[restriction_id]["removed_at"] = now_ts()
            return ok({**self.restrictions[restriction_id], "audit_ref": new_id("evt")})
        return error(404, "not_found")

    # ---------------------------------------------------------------- catalog-api

    def _catalog_api(self, request: httpx.Request, path: str, caller) -> httpx.Response:
        session = self.steward_claims(request, "catalog-api", caller)
        assert session.kind == "steward"
        if path == "/v1/glossary":
            return ok({"items": [{"term": "ifp:Issuer", "kind": "class", "label": "Issuer"}], "next_cursor": None,
                       "query": dict(request.url.params)})
        if path.startswith("/v1/glossary/"):
            term = path.split("/", 3)[3]
            return ok({"term": term, "kind": "class"}) if term == "ifp:Issuer" else error(404, "not_found")
        if path == "/v1/products":
            items = [{"product_id": "reference.fund_holdings"}]
            if session.all_walls:
                items.append({"product_id": WALLED_PRODUCT})
            return ok({"items": items, "next_cursor": None})
        if path.startswith("/v1/products/"):
            product = path.split("/")[3]
            if product == WALLED_PRODUCT and not session.all_walls:
                return error(404, "not_found")
            if path.endswith("/lineage"):
                return ok({"product": product, "upstream": [], "depth": request.url.params.get("depth")})
            return ok({"product_id": product})
        return error(404, "not_found")

    # ---------------------------------------------------------------- audit-service

    def _audit_service(self, request: httpx.Request, path: str, caller) -> httpx.Response:
        if path == "/v1/events" and request.method == "POST":
            event = json.loads(request.content)
            self.events.append(event)
            return ok({"event_id": new_id("evt"), "seq": len(self.events), "event_time": now_ts(),
                       "payload_refs": []}, 201)
        session = self.steward_claims(request, "audit-service", caller)
        if session.kind != "steward":
            raise IfpError(403, "steward_session_required", "x")
        if path == "/v1/events":
            self.audit_queries.append(dict(request.url.params))
            return ok({"items": [{
                "event_id": PUBLIC_EVENT, "event_time": "2026-12-21T09:20:05Z", "event_type": "feedback.recorded",
                "turn_id": "trn_" + "f" * 32, "wall_scope": "eu-public", "actor": "person:someone",
                "fields": {"answer_ref": "evt_" + "5" * 32, "rating": "down", "category": "stale", "incident": False},
            }], "next_cursor": None})
        if path.startswith("/v1/events/"):
            event_id = path.split("/")[3]
            if event_id == PUBLIC_EVENT:
                return ok({"event_id": event_id, "event_type": "query.opened", "wall_scope": "eu-public"})
            if event_id == WALLED_EVENT:
                if not session.all_walls:
                    return error(404, "not_found")
                return ok({"event_id": event_id, "event_type": "query.opened", "wall_scope": "eu-m001"})
            if event_id == RESTRICTION_EVENT:
                if session.flags.get("oversight") is not True:
                    return error(403, "oversight_session_required")
                return ok({"event_id": event_id, "event_type": "restriction.added",
                           "fields": {"entity_count": 2}})
            return error(404, "not_found")
        if path == "/v1/erasures":
            body = json.loads(request.content)
            claims = self.approval_of(request, "audit-service", "erasure")
            if claims["target"] != {"subject_id": body["subject_id"]} or session.all_walls:
                raise IfpError(403, "approval_invalid", "x")
            self.used_approvals.add(claims["apr"])
            self.erased.append(body["subject_id"])
            return ok({"subject_id": body["subject_id"], "destroyed_at": now_ts(), "payloads_affected": 3,
                       "audit_ref": new_id("evt")})
        return error(404, "not_found")

    # ---------------------------------------------------------------- steward-query

    def _steward_query(self, request: httpx.Request, path: str, caller) -> httpx.Response:
        session = self.steward_claims(request, "steward-query", caller)
        if path == "/v1/steward/restrictions":
            if session.flags.get("oversight") is not True:
                return error(403, "oversight_session_required")
            state = request.url.params.get("state", "active")
            items = [r for r in self.restrictions.values() if state == "all" or r["removed_at"] is None]
            return ok({"items": items, "next_cursor": None, "last_restriction_change_at": None,
                       "audit_ref": new_id("evt")})
        if path in ("/v1/steward/sparql", "/v1/steward/cypher"):
            body = json.loads(request.content)
            self.sparql_bodies.append(body)
            self.steward_paths.append(path)
            if self.steward_refusal_code:
                return error(*self.steward_refusal_code)
            if body["all_walls"] and not session.all_walls:
                return error(403, "all_walls_not_approved")
            return ok(self.envelope(session, body))
        return error(404, "not_found")

    def envelope(self, session, body: dict) -> dict:
        envelope_id = new_id("env")
        rows = [{"f": "https://ifp.example/id/fund/FND-GL-0001", "n": "Aurora Global Equity Fund"}]
        if body["all_walls"]:
            rows.append({"f": "https://ifp.example/id/portfolio/PRT-EU-M002", "n": "WALLMARK-MEU002-portfolio"})
        signer = "query-api" if self.envelope_mode == "query-api" else "steward-query"
        content = {
            "envelope_id": envelope_id, "kind": "graph", "cell": "eu", "region": "EU", "signer": signer,
            "issued_at": now_ts(), "session_id": session.sid, "run_id": None, "audit_ref": new_id("evt"),
            "operation": {"contract": "steward", "name": "sparql", "template_version": "free-form", "surface": "rest"},
            "build": None, "time_pair": {"mode": "latest", "as_of": now_ts()[:10], "known_at": now_ts()},
            "versions": {"contract": "free-form"},
            "facts": [{"fact_id": f"{envelope_id}:{n}", "statement": f"Row {n} of a steward query.",
                       "subject": {"class": None, "id": None, "label": None}, "values": row,
                       "provenance": {"data_product": None}, "live": False} for n, row in enumerate(rows, start=1)],
            "withheld": {"items_outside_view": 0, "standing_restriction_notice": False}, "truncated": False,
            "origin": None,
        }
        key = self.keys.envelope_keys[signer]
        signature = _b64.encode(key.sign(canonical_json(content)))
        if self.envelope_mode == "broken":
            signature = signature[:-4] + ("AAAA" if not signature.endswith("AAAA") else "BBBB")
        return {"body": content, "sig": {"alg": "EdDSA", "kid": f"eu.{signer}.envelope", "value": signature}}
