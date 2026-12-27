"""Stand-ins for the two services a run calls, served over HTTP on the loopback.

The run process is a real process (python -m app.worker), so the stand-ins are real HTTP
servers. Each is at least as strict as the real service on what the agent sends:

FakeGateway (services/llm-gateway, sections 6.3 and 6.4 of api/llm-gateway.md):
  - the assertion (checks 1 to 8 of tokens.md 1.2; the caller must be an agent-*) and the
    session token (checks 1 to 6, audience llm-gateway, holder = the caller; session open;
    kind agent; the path's run id is the token's run: 404);
  - a step's body is `{}` exactly (422 otherwise); a step with requests outstanding is 409
    tool_results_incomplete; after final/refused every call is 409 run_closed; the 9th step is
    409 step_limit_reached;
  - a hand-back: 1 to 16 items, exactly `request_id`, `envelope`, `error_code`, exactly one of
    the last two; every envelope verified (signature, signer query-api, cell, session, run);
    a duplicate is 409; `model` mode: the request id names an outstanding request and the
    envelope's operation is the requested one (an __other_region tool is answered by
    <operation>/other-region); `guided` mode: request_id null and no step taken yet;
    `fit` limits the facts a transcript holds (413 transcript_too_large).
FakeQueryApi (services/query-api, sections 4 and 5 of api/query-api.md):
  - the same credential checks with audience query-api; another contract or an unknown
    operation is 404; the body is checked against the tool's input schema
    (additionalProperties false, required, pattern): 422; naming the wall scope is 422;
  - REST `POST /v1/<contract>/<operation>` (and `/other-region` for a total) and MCP
    `POST /mcp/<contract>` (stateless JSON-RPC: Mcp-Method must equal the body's method);
  - the answer is an envelope signed with the cell's query-api envelope key.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import os
import re
import secrets
import socket
import threading
import time

import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ifp_common import _b64, _jws
from ifp_common.assertion import AssertionSigner, verify_assertion
from ifp_common.envelope import canonical_json, verify_envelope
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet
from ifp_common.session import verify_session_token
from ifp_common.walls import NOT_HELD

IDENTITIES = ("ask-service", "query-api", "llm-gateway", "session-service", "wall-tests",
              "agent-risk-m001", "agent-risk-m002", "agent-client-m001", "agent-research-public")
CONTRACT_OPS = {
    "risk": {"factor_exposure_changes": False, "fund_holding_weight": False, "holding_totals": True,
             "portfolio_factor_exposures": False, "portfolio_overview": False,
             "catalog_lookup": False, "request_build": False, "semantic_search": False, "series_at": False,
             "query_plan": False},
}

# The expected answer of risk-slice (generated/questions/risk.tests.json, cell EU).
SLICE_FACTS = [
    ("FAC-MOMENTUM", "-0.31", "-0.19", "-0.12"), ("FAC-SIZE", "0.18", "0.10", "0.08"),
    ("FAC-VALUE", "0.42", "0.37", "0.05"), ("FAC-GROWTH", "0.09", "0.13", "-0.04"),
    ("FAC-QUALITY", "0.07", "0.04", "0.03"), ("FAC-LOWVOL", "-0.05", "-0.03", "-0.02"),
    ("FAC-CARRY", "0.03", "0.02", "0.01"), ("FAC-TERM", "-0.02", "-0.02", "0.00"),
]


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _pem_private(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _pem_public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class Keys:
    """A key folder as keys-init writes it, with the own folder of one agent container."""

    def __init__(self, folder: str, own: str = "agent-risk-m001", cell: str = "eu"):
        self.folder, self.cell, self.own = folder, cell, own
        self.assertion = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        self.envelope_key = Ed25519PrivateKey.generate()
        self.foreign_session_key = Ed25519PrivateKey.generate()  # a key the cell does not trust
        index = []
        for identity, key in self.assertion.items():
            _write(f"{folder}/public/assertion/{identity}.pub", _pem_public(key), 0o444)
            index.append({"kid": f"{cell}.{identity}.assertion", "use": "assertion", "identity": identity,
                          "file": f"assertion/{identity}.pub"})
        _write(f"{folder}/public/session/session-service.pub", _pem_public(self.session_key), 0o444)
        index.append({"kid": f"{cell}.session-service.session", "use": "session", "identity": "session-service",
                      "file": "session/session-service.pub"})
        _write(f"{folder}/public/envelope/query-api.pub", _pem_public(self.envelope_key), 0o444)
        index.append({"kid": f"{cell}.query-api.envelope", "use": "envelope", "identity": "query-api",
                      "file": "envelope/query-api.pub"})
        _write(f"{folder}/public/keys.json", json.dumps({"cell": cell, "keys": index}).encode(), 0o444)
        _write(f"{folder}/own/assertion.key", _pem_private(self.assertion[own]), 0o400)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell=self.cell)

    def signer(self, identity: str) -> AssertionSigner:
        return AssertionSigner(identity, self.cell, self.assertion[identity])

    def session(self, *, agent: str = "risk", scope: str = "eu-m001", holder: str | None = None,
                run: str | None = None, kind: str = "agent", lifetime: int = 600, iat: int | None = None,
                foreign: bool = False, contract: str | None = None, walls: list | None = None,
                tp: dict | None = None) -> tuple[str, dict]:
        """A session token as session-service signs it (tokens.md, 3.1)."""
        now = int(time.time()) if iat is None else iat
        sid = "ses_" + secrets.token_hex(16)
        slug = scope.split("-", 1)[1]
        claims = {
            "iss": "session-service", "cell": self.cell, "region": self.cell.upper(),
            "aud": ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"],
            "sid": sid, "jti": sid, "kind": kind, "sub": "person:" + secrets.token_hex(8), "sub_type": "person",
            "roles": ["risk-analyst"], "agent": agent, "projection": agent, "contract": contract or agent,
            "holder": holder if holder is not None else f"agent-{agent}-{slug}",
            "wall_scope": scope, "walls": walls if walls is not None else ([f"M-{self.cell.upper()}-{slug[1:]}"]
                                                                          if slug.startswith("m") else []),
            "all_walls": False, "purpose": "risk_oversight",
            "run": run or "run_" + secrets.token_hex(16), "cnv": "cnv_" + secrets.token_hex(16),
            "trn": "trn_" + secrets.token_hex(16), "qh": _b64.encode(secrets.token_bytes(32)),
            "tp": tp if tp is not None else {"mode": "latest"},
            "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                      "approval_id": None, "all_walls_exp": None},
            "pdi": "pdi-test", "iat": now, "nbf": now, "exp": now + lifetime,
        }
        key = self.foreign_session_key if foreign else self.session_key
        token = _jws.encode("ifp-session+jwt", f"{self.cell}.session-service.session", claims, key)
        return token, claims

    def envelope(self, claims: dict, operation: str, facts: list[dict], *, surface: str = "rest") -> dict:
        envelope_id = "env_" + secrets.token_hex(16)
        body = {
            "envelope_id": envelope_id, "kind": "graph", "cell": self.cell, "region": self.cell.upper(),
            "signer": "query-api", "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "session_id": claims["sid"], "run_id": claims["run"], "audit_ref": "evt_" + secrets.token_hex(16),
            "operation": {"contract": claims["contract"], "name": operation, "template_version": "1.0.0",
                          "surface": surface},
            "build": {"build_id": "b_" + "1" * 32, "manifest_ref": "sha256:" + "a" * 64, "projection": claims["agent"],
                      "wall_scope": claims["wall_scope"], "synthetic": True, "resident": False,
                      "built_at": "2026-12-21T08:40:11Z"},
            "time_pair": {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z"},
            "versions": {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "b" * 64,
                         "policy": "sha256:" + "c" * 64, "release": "sha256:" + "d" * 64},
            "facts": [dict(fact, fact_id=f"{envelope_id}:{n}") for n, fact in enumerate(facts, start=1)],
            "withheld": {"items_outside_view": 3, "standing_restriction_notice": False},
            "truncated": False, "origin": None,
        }
        signature = self.envelope_key.sign(canonical_json(body))
        return {"body": body, "sig": {"alg": "EdDSA", "kid": f"{self.cell}.query-api.envelope",
                                      "value": _b64.encode(signature)}}


def slice_facts() -> list[dict]:
    out = []
    for factor, value, previous, change in SLICE_FACTS:
        out.append({
            "statement": f"Factor {factor} exposure of PRT-EU-M001 moved {change} (from {previous} to {value}).",
            "subject": {"class": "ifp:FactorExposure", "id": f"FXP-PRT-EU-M001-{factor}", "label": factor},
            "values": {"portfolio": "PRT-EU-M001", "factor": factor, "exposure_value": value,
                       "previous_value": previous, "weekly_change": change},
            "provenance": {"data_product": "derived.factor_exposures", "owner": "risk-analytics",
                           "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T18:00:00Z",
                           "quality_score": "1.000", "freshness_ok": True, "synthetic": True},
            "live": False,
        })
    return out


def generic_facts(operation: str, parameters: dict) -> list[dict]:
    return [{
        "statement": f"A fact of {operation}.",
        "subject": {"class": "ifp:Portfolio", "id": str(parameters.get("portfolio") or "X-1"), "label": "x"},
        "values": {key: str(value) for key, value in parameters.items()},
        "provenance": {"data_product": "internal.holdings", "owner": "x", "valid_from": "2026-12-18",
                       "valid_to": None, "known_at": "2026-12-18T18:00:00Z", "quality_score": "1.000",
                       "freshness_ok": True, "synthetic": True},
        "live": False,
    }]


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": "refused", "audit_ref": None}})


class _Server:
    """A FastAPI application on 127.0.0.1, in its own thread."""

    def __init__(self, app: FastAPI):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error", access_log=False,
                                lifespan="off")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


class _Checks:
    """Credentials as the real services check them (tokens.md 1.2 and 3.3)."""

    def __init__(self, keys: Keys, audience: str):
        self.keys = keys
        self.audience = audience
        self.keyset = keys.keyset()
        self.closed: set[str] = set()
        self.callers: list[str] = []

    def check(self, request: Request):
        token = request.headers.get("X-IFP-Assertion")
        caller = verify_assertion(token, request.method, request.url.path, self.keyset,
                                  audience=self.audience, cell=self.keys.cell)
        if not caller.identity.startswith("agent-"):
            raise IfpError(403, "caller_not_allowed", "no")
        self.callers.append(caller.identity)
        authorization = request.headers.get("Authorization", "")
        bearer = authorization[7:] if authorization.startswith("Bearer ") else None
        claims = verify_session_token(bearer, self.audience, self.keyset, caller, cell=self.keys.cell, scopes=NOT_HELD)
        if claims.sid in self.closed:
            raise IfpError(401, "session_closed", "closed")
        if claims.kind != "agent":
            raise IfpError(403, "session_kind_not_allowed", "no")
        return caller, claims


class FakeGateway:
    def __init__(self, keys: Keys):
        self.keys = keys
        self.checks = _Checks(keys, "llm-gateway")
        self.runs: dict[str, dict] = {}
        self.received: list[tuple[str, bytes]] = []  # every body the agent sent, as sent
        self.app = FastAPI()
        self._routes()
        self.server = _Server(self.app)
        self.url = self.server.url

    def open(self, claims: dict, *, mode: str = "guided", script: list[dict] | None = None,
             fit: int | None = None, step_error: tuple[int, str] | None = None,
             hand_back_error: tuple[int, str] | None = None, step_delay: float = 0.0) -> dict:
        """Open a run as ask-service would (6.2). `script`: the model's steps (model mode)."""
        run = {"mode": mode, "steps": 0, "outstanding": {}, "accepted": [], "errors": [], "envelope_ids": set(),
               "script": list(script or []), "fit": fit, "status": "open", "step_error": step_error,
               "hand_back_error": hand_back_error, "step_delay": step_delay, "facts": 0, "claims": claims,
               "hand_backs": []}
        self.runs[claims["run"]] = run
        return run

    def _routes(self) -> None:
        app = self.app

        @app.exception_handler(IfpError)
        async def _ifp(request, exc: IfpError):
            return _error(exc.status, exc.code)

        @app.get("/healthz")
        async def healthz():
            return {"status": "ok", "service": "llm-gateway", "cell": self.keys.cell}

        @app.post("/v1/runs/{run_id}/steps")
        async def steps(run_id: str, request: Request):
            caller, claims = self.checks.check(request)
            raw = await request.body()
            self.received.append((request.url.path, raw))
            run = self.runs.get(run_id)
            if run is None or claims.run != run_id:
                return _error(404, "not_found")
            try:
                body = json.loads(raw)
            except ValueError:
                return _error(422, "validation_failed")
            if body != {} or not isinstance(body, dict):
                return _error(422, "validation_failed")
            if run["status"] != "open":
                return _error(409, "run_closed")
            if run["outstanding"]:
                return _error(409, "tool_results_incomplete")
            if run["steps"] >= 8:
                run["status"] = "failed"
                return _error(409, "step_limit_reached")
            if run["step_delay"]:
                await asyncio.sleep(run["step_delay"])
            if run["step_error"]:
                status, code = run["step_error"]
                run["status"] = "refused" if status == 403 else "failed"
                return _error(status, code)
            run["steps"] += 1
            answer = {"run_id": run_id, "step_no": run["steps"], "kind": "final", "tool_requests": [],
                      "citation_count": run["facts"], "refusal": None, "audit_ref": "evt_" + secrets.token_hex(16)}
            if run["mode"] == "guided" and run["script"] and not run["accepted"] and not run["errors"]:
                run["mode"] = "model"   # the fallback of a guided run that looked nothing up (branch 56b)
            if run["mode"] == "model" and run["script"]:
                step = run["script"].pop(0)
                answer["kind"] = step["kind"]
                if step["kind"] == "tool_requests":
                    answer["citation_count"] = None
                    answer["tool_requests"] = step["tool_requests"]
                    for item in step["tool_requests"]:
                        run["outstanding"][item["request_id"]] = item["operation"]
                    return answer
                if step["kind"] == "refused":
                    answer["citation_count"] = None
                    answer["refusal"] = {"category": None}
            run["status"] = "final" if answer["kind"] == "final" else "refused"
            return answer

        @app.post("/v1/runs/{run_id}/tool-results")
        async def tool_results(run_id: str, request: Request):
            caller, claims = self.checks.check(request)
            raw = await request.body()
            self.received.append((request.url.path, raw))
            run = self.runs.get(run_id)
            if run is None or claims.run != run_id:
                return _error(404, "not_found")
            try:
                body = json.loads(raw)
            except ValueError:
                return _error(422, "validation_failed")
            if not isinstance(body, dict) or set(body) != {"results"} or not isinstance(body["results"], list) \
                    or not 1 <= len(body["results"]) <= 16:
                return _error(422, "validation_failed")
            for item in body["results"]:
                if not isinstance(item, dict) or set(item) - {"error_reason"} != {"request_id", "envelope", "error_code"}:
                    return _error(422, "validation_failed")
                if "error_reason" in item and item["error_code"] != "plan_invalid":
                    return _error(422, "validation_failed")
                if (item["envelope"] is None) == (item["error_code"] is None):
                    return _error(422, "validation_failed")
                if item["request_id"] is not None and not (isinstance(item["request_id"], str)
                                                           and 1 <= len(item["request_id"]) <= 128):
                    return _error(422, "validation_failed")
                if item["error_code"] is not None and not (isinstance(item["error_code"], str)
                                                           and 1 <= len(item["error_code"]) <= 2000):
                    return _error(422, "validation_failed")
            if run["status"] != "open":
                return _error(409, "run_closed")
            if run["hand_back_error"]:
                status, code = run["hand_back_error"]
                return _error(status, code)
            seen, new_facts, accepted = set(), 0, []
            for item in body["results"]:
                if item["envelope"] is not None:
                    try:
                        envelope_body = verify_envelope(item["envelope"], self.checks.keyset, signer="query-api",
                                                        session_id=claims.sid, run_id=claims.run)
                    except IfpError as error:
                        return _error(error.status, error.code)
                    if envelope_body["envelope_id"] in run["envelope_ids"] | seen:
                        return _error(409, "envelope_duplicate")
                    seen.add(envelope_body["envelope_id"])
                    new_facts += len(envelope_body["facts"])
                if run["mode"] == "model":
                    asked = run["outstanding"].get(item["request_id"]) if item["request_id"] else None
                    if asked is None:
                        return _error(409, "tool_request_unknown")
                    if item["envelope"] is not None:
                        named = item["envelope"]["body"]["operation"]
                        wanted = asked[:-len("__other_region")] + "/other-region" if asked.endswith(
                            "__other_region") else asked
                        if named["contract"] != claims.contract or named["name"] != wanted:
                            return _error(409, "tool_request_unknown")
                elif item["request_id"] is not None or run["steps"] > 0:
                    return _error(409, "tool_request_unknown")
                accepted.append(item)
            if run["fit"] is not None and run["facts"] + new_facts > run["fit"]:
                if run["mode"] == "guided" and len(body["results"]) == 1 and not run["accepted"]:
                    run["status"] = "failed"
                return _error(413, "transcript_too_large")
            run["facts"] += new_facts
            run["hand_backs"].append(len(accepted))
            for item in accepted:
                if item["envelope"] is not None:
                    run["accepted"].append(item["envelope"])
                    run["envelope_ids"].add(item["envelope"]["body"]["envelope_id"])
                else:
                    run["errors"].append(item["error_code"])
                if run["mode"] == "model":
                    run["outstanding"].pop(item["request_id"], None)
            return {"run_id": run_id, "accepted": len(accepted), "outstanding": len(run["outstanding"]),
                    "envelopes_in_run": len(run["accepted"])}

    def bodies(self) -> list[dict]:
        return [json.loads(raw) for _, raw in self.received]

    def stop(self) -> None:
        self.server.stop()


def _check_schema(schema: dict, parameters: object) -> bool:
    if not isinstance(parameters, dict):
        return False
    properties = schema.get("properties") or {}
    if schema.get("additionalProperties") is False and set(parameters) - set(properties):
        return False
    if set(schema.get("required") or []) - set(parameters):
        return False
    for name, value in parameters.items():
        prop = properties.get(name) or {}
        types = prop.get("type") if isinstance(prop.get("type"), list) else [prop.get("type")]
        if value is None:
            if "null" not in types:
                return False
            continue
        if "string" in types and isinstance(value, str):
            if prop.get("pattern") and not re.search(prop["pattern"], value):
                return False
            if "enum" in prop and value not in prop["enum"]:
                return False
        elif "integer" in types and isinstance(value, int) and not isinstance(value, bool):
            pass
        elif "object" in types and isinstance(value, dict):
            pass   # a query plan's parts (branch 56b): the query API checks them
        elif "array" in types and isinstance(value, list):
            pass
        elif "boolean" in types and isinstance(value, bool):
            pass
        else:
            return False
    return True


class FakeQueryApi:
    def __init__(self, keys: Keys, tools: dict[str, dict]):
        self.keys = keys
        self.tools = tools  # tool name -> input schema (generated/mcp/<contract>.tools.json)
        self.checks = _Checks(keys, "query-api")
        self.calls: list[dict] = []  # surface, operation, parameters
        self.returned: list[dict] = []  # every envelope it answered with, as sent
        self.refuse: dict[str, tuple[int, str]] = {}
        self.facts: dict[str, list[dict]] = {"factor_exposure_changes": slice_facts()}
        self.app = FastAPI()
        self._routes()
        self.server = _Server(self.app)
        self.url = self.server.url

    def _answer(self, claims, contract: str, operation: str, parameters, surface: str):
        """(status, envelope or error body)."""
        if contract != claims.contract or contract not in CONTRACT_OPS:
            return 404, {"error": {"code": "not_found", "message": "no", "audit_ref": None}}
        base = operation[:-len("/other-region")] if operation.endswith("/other-region") else operation
        if base not in CONTRACT_OPS[contract] or (base != operation and not CONTRACT_OPS[contract][base]):
            return 404, {"error": {"code": "not_found", "message": "no", "audit_ref": None}}
        tool = base + ("__other_region" if base != operation else "")
        self.calls.append({"surface": surface, "operation": tool, "parameters": copy.deepcopy(parameters)})
        if not _check_schema(self.tools.get(tool, {}), parameters):
            return 422, {"error": {"code": "validation_failed", "message": "no", "audit_ref": None}}
        if tool in self.refuse:
            status, code = self.refuse[tool]
            error = {"code": code, "message": "refused", "audit_ref": None}
            if getattr(self, "refuse_detail", None) is not None:
                error["detail"] = dict(self.refuse_detail)   # plan_invalid's reason (branch 56b)
            return status, {"error": error}
        facts = self.facts.get(tool) or generic_facts(tool, parameters)
        envelope = self.keys.envelope(claims.raw, operation, facts, surface=surface)
        self.returned.append(copy.deepcopy(envelope))
        return 200, envelope

    def _routes(self) -> None:
        app = self.app

        @app.exception_handler(IfpError)
        async def _ifp(request, exc: IfpError):
            return _error(exc.status, exc.code)

        @app.get("/healthz")
        async def healthz():
            return {"status": "ok", "service": "query-api", "cell": self.keys.cell}

        @app.post("/v1/{contract}/{operation}")
        async def rest(contract: str, operation: str, request: Request):
            caller, claims = self.checks.check(request)
            try:
                parameters = json.loads(await request.body())
            except ValueError:
                return _error(422, "validation_failed")
            status, body = self._answer(claims, contract, operation, parameters, "rest")
            return JSONResponse(status_code=status, content=body)

        @app.post("/v1/{contract}/{operation}/other-region")
        async def other_region(contract: str, operation: str, request: Request):
            caller, claims = self.checks.check(request)
            parameters = json.loads(await request.body())
            status, body = self._answer(claims, contract, operation + "/other-region", parameters, "rest")
            return JSONResponse(status_code=status, content=body)

        @app.post("/mcp/{contract}")
        async def mcp(contract: str, request: Request):
            caller, claims = self.checks.check(request)
            message = json.loads(await request.body())
            if request.headers.get("mcp-method") != message.get("method"):
                return _error(400, "validation_failed")
            if message.get("method") != "tools/call":
                return JSONResponse({"jsonrpc": "2.0", "id": message.get("id"),
                                     "error": {"code": -32601, "message": "Method not found"}})
            params = message.get("params") or {}
            name = params.get("name")
            if request.headers.get("mcp-name") not in (None, name):
                return _error(400, "validation_failed")
            operation = name[:-len("__other_region")] + "/other-region" if str(name).endswith("__other_region") else name
            status, body = self._answer(claims, contract, operation, params.get("arguments") or {}, "mcp")
            if status == 200:
                result = {"content": [{"type": "text", "text": json.dumps(body)}], "structuredContent": body,
                          "isError": False, "resultType": "complete"}
            else:
                error = {"status": status, "error": body["error"]}
                result = {"content": [{"type": "text", "text": json.dumps(error)}], "structuredContent": error,
                          "isError": True, "resultType": "complete"}
            return JSONResponse({"jsonrpc": "2.0", "id": message.get("id"), "result": result})

    def stop(self) -> None:
        self.server.stop()
