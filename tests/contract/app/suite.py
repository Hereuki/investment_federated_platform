"""contract-tests-<cell>: generated requests against every OpenAPI document an outside system
can reach, from inside the network view of api-door-<cell> (http://localhost:<port>, exactly as a
registered system on the host), with the identity and key of sys-sample-dashboard.

What it can reach (topology.yaml: api-door-<cell> is on <cell>-id-systems, <cell>-systems,
<cell>-systems-client, <cell>-systems-door): the door's three groups of paths; behind them
systems-query serves the OpenAPI documents of registered systems only (the agent contracts are
not served there, api/query-api.md 5.3), session-service serves no document (openapi_url=None,
libs/ifp_common/app.py), Keycloak has no OpenAPI feature. So the documents are: the one of
sys-sample-dashboard, through the door. Every other contract is checked to be NOT served.

    C1  sign-in and system session through the door (api/session-service.md 5.5): the "no wall" scope
    C2  the served document is OpenAPI 3.1, the generated one byte for byte in content, with exactly
        the contract's operations (CMP-22) and no other-region form
    C3  QRY-27, every operation of the document: generated requests (valid; an unknown field such as
        wall_scope; not an object; each required field missing, of the wrong type, breaking its
        pattern, far too long; no body; not JSON): no 5xx; a 200 is an Envelope of the document's
        schema, signed by systems-query for this session and the "no wall" scope; every error is the
        standard error body and the document's Error schema; an invalid input is 422
        validation_failed
    C4  QRY-27, the credentials of every operation: no session, a forged session, no assertion, an
        assertion for another path: 401 with the standard body and the Error schema
    C5  every agent contract (generated/openapi/<agent>.openapi.json) is not served at the door:
        its document 404 not_found, its first operation refused (ART-43 for systems)
    C6  GET /v1/keys/envelope (the systems envelope key) and session-service's system-session path:
        generated bodies refused 422 validation_failed with the standard body
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _jws
from ifp_common.assertion import AssertionSigner
from ifp_common.envelope import verify_envelope
from ifp_common.keys import KeySet

from app import schema
from app.report import Report

CONTRACT = "sys-sample-dashboard"
DATA = os.path.join(os.path.dirname(__file__), "data")
TOKEN_PATH = "/realms/ifp/protocol/openid-connect/token"
SESSION_AT_DOOR, SESSION_PATH = "/session/v1/system-sessions", "/v1/system-sessions"
AGENT_CONTRACTS = ("client", "ops", "research", "risk", "trading")


def code_of(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:  # noqa: BLE001
        return None


def example(prop: dict):
    """A valid value for one parameter (the "for example X" of its description, as in L2)."""
    found = re.search(r"for example ([A-Za-z0-9._:-]+)", prop.get("description", ""))
    if found:
        return found.group(1).rstrip(".,")
    kinds = prop.get("type")
    kinds = [kinds] if isinstance(kinds, str) else (kinds or ["string"])
    if "enum" in prop:
        return next(value for value in prop["enum"] if value is not None)
    if "integer" in kinds:
        return prop.get("minimum", 1)
    if "boolean" in kinds:
        return True
    return "X-0001"


def bad_value(prop: dict):
    kinds = prop.get("type")
    kinds = [kinds] if isinstance(kinds, str) else (kinds or ["string"])
    return 12345 if "string" in kinds else "not-a-number"


def generated_requests(schema_doc: dict, valid_override: dict | None = None) -> list[tuple[str, bytes | None, bool]]:
    """(what, raw body, is the input valid)."""
    props, required = schema_doc.get("properties", {}), schema_doc.get("required", [])
    valid = {name: example(props[name]) for name in required}
    valid.update(valid_override or {})
    out = [("valid", valid, True), ("an unknown field", dict(valid, wall_scope="eu-m002"), False),
           ("not an object", [valid], False), ("null", None, False)]
    for name in required:
        out.append((f"{name} missing", {k: v for k, v in valid.items() if k != name}, False))
        out.append((f"{name} of the wrong type", dict(valid, **{name: bad_value(props[name])}), False))
        if "pattern" in props[name]:
            out.append((f"{name} breaking its pattern", dict(valid, **{name: "a b\"}"}), False))
        out.append((f"{name} far too long", dict(valid, **{name: "A" * 5000}), False))
    encoded = [(what, json.dumps(body).encode(), ok) for what, body, ok in out]
    encoded.append(("no body", b"", False))
    encoded.append(("not JSON", b"{jurisdiction: JUR", False))
    return encoded


class Door:
    def __init__(self, settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self.cell = settings.ifp_cell
        self.signer = AssertionSigner.from_env()
        self.http = httpx.Client(base_url=settings.door_url, timeout=30, trust_env=False, transport=transport)

    def headers(self, audience: str, method: str, path: str, bearer: str | None = None) -> dict:
        out = {"X-IFP-Assertion": self.signer.make(audience, method, path), "Content-Type": "application/json"}
        if bearer:
            out["Authorization"] = "Bearer " + bearer
        return out

    def keycloak_token(self) -> httpx.Response:
        secret = self.settings.system_client_secret.get_secret_value()
        basic = base64.b64encode(f"{self.settings.system_client_id}:{secret}".encode()).decode()
        return self.http.post(TOKEN_PATH, data={"grant_type": "client_credentials", "scope": "openid"},
                              headers={"Authorization": "Basic " + basic})

    def system_session(self, keycloak_token: str) -> httpx.Response:
        return self.http.post(SESSION_AT_DOOR, content=b"{}",
                              headers=self.headers("session-service", "POST", SESSION_PATH, keycloak_token))


def error_holds(response: httpx.Response, components: dict) -> list[str]:
    try:
        body = response.json()
    except ValueError:
        return ["the error body is not JSON"]
    problems = schema.errors({"$ref": "#/components/schemas/Error"}, body, components)
    if not problems and (set(body) != {"error"} or set(body["error"]) != {"code", "message", "audit_ref"}):
        problems = ["the error body has other keys"]
    return problems


def forged_session(cell: str) -> str:
    now = _jws.now_seconds()
    claims = {"iss": "session-service", "aud": ["systems-query"], "cell": cell, "iat": now, "exp": now + 600,
              "sid": "ses_" + secrets.token_hex(16), "kind": "system", "wall_scope": f"{cell}-public", "walls": []}
    return _jws.encode("ifp-session+jwt", f"{cell}.session-service.session", claims, Ed25519PrivateKey.generate())


def run_suite(report: Report, door: Door) -> None:
    cell = door.cell
    generated = json.load(open(os.path.join(DATA, "openapi", f"{CONTRACT}.openapi.json"), encoding="utf-8"))
    components = generated["components"]["schemas"]

    # ---- C1
    token = door.keycloak_token()
    if not report.check("C1 the system's Keycloak token through the door", token.status_code == 200,
                        f"POST {TOKEN_PATH} with client credentials: {token.status_code}"):
        return
    made = door.system_session(token.json()["access_token"])
    body = made.json() if made.headers.get("content-type", "").startswith("application/json") else {}
    session = body.get("session") or {}
    if not report.check("C1 a system session for the no-wall scope", made.status_code == 201 and
                        session.get("wall_scope") == f"{cell}-public" and session.get("walls") == [],
                        f"POST {SESSION_AT_DOOR}: {made.status_code}, scope {session.get('wall_scope')}, "
                        f"walls {session.get('walls')}"):
        return
    bearer, sid = body["session_token"], session["sid"]
    keyset = KeySet.load()

    # ---- C2
    path = f"/openapi/{CONTRACT}.json"
    served = door.http.get(path, headers=door.headers("systems-query", "GET", path, bearer))
    document = served.json() if served.status_code == 200 else {}
    paths = sorted(document.get("paths", {}))
    report.check("C2 the served document is the generated one", served.status_code == 200 and document == generated
                 and document.get("openapi", "").startswith("3.1") and not any(p.endswith("/other-region") for p in paths),
                 f"GET {path}: {served.status_code}, OpenAPI {document.get('openapi')}, paths {paths}, "
                 f"equal to generated/openapi/{CONTRACT}.openapi.json: {document == generated}")
    if not document:
        return

    # ---- C3 and C4, every operation
    for op_path, item in sorted(document["paths"].items()):
        operation = item["post"]
        schema_doc = operation["requestBody"]["content"]["application/json"]["schema"]
        override = {"eu": {"jurisdiction": "JUR-LU", "fund": "FND-EU-0001"},
                    "us": {"jurisdiction": "JUR-US", "fund": "FND-US-0001"}}[cell]
        override = {k: v for k, v in override.items() if k in schema_doc.get("properties", {})}
        wrong, counts = [], {"200": 0, "4xx": 0}
        for what, raw, valid in generated_requests(schema_doc, override):
            response = door.http.post(op_path, content=raw, headers=door.headers("systems-query", "POST", op_path, bearer))
            status = response.status_code
            if status >= 500:
                wrong.append(f"{what}: {status} {code_of(response)}")
                continue
            if status == 200:
                counts["200"] += 1
                answer = response.json()
                problems = schema.errors({"$ref": "#/components/schemas/Envelope"}, answer, components)
                try:
                    verified = verify_envelope(answer, keyset, signer="systems-query", session_id=sid)
                    if verified.get("build", {}).get("wall_scope") != f"{cell}-public":
                        problems.append("the envelope is not of the no-wall scope")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"envelope not verified: {getattr(exc, 'code', type(exc).__name__)}")
                if problems or not valid:
                    wrong.append(f"{what}: 200 " + ("; ".join(problems[:3]) if problems else "for an invalid input"))
            else:
                counts["4xx"] += 1
                problems = error_holds(response, components)
                if not valid and (status, code_of(response)) != (422, "validation_failed"):
                    problems.append(f"{status} {code_of(response)}, expected 422 validation_failed")
                if valid:
                    problems.append(f"{status} {code_of(response)} for a valid input")
                if problems:
                    wrong.append(f"{what}: " + "; ".join(problems[:3]))
        report.check(f"C3 QRY-27 generated requests {operation['operationId']}", not wrong and counts["200"] >= 1,
                     f"POST {op_path}: {counts['200'] + counts['4xx']} requests, {counts['200']} envelopes (schema, "
                     f"signature, session, scope), {counts['4xx']} errors (standard body, Error schema, 422 "
                     f"validation_failed)" + ("; " + "; ".join(wrong[:6]) if wrong else ""))

        valid_body = json.dumps({k: example(schema_doc["properties"][k]) for k in schema_doc.get("required", [])}
                                | override).encode()
        variants = [
            ("no session", door.headers("systems-query", "POST", op_path), ("session_missing",)),
            ("a forged session", door.headers("systems-query", "POST", op_path, forged_session(cell)),
             ("session_invalid",)),
            ("no assertion", {"Content-Type": "application/json", "Authorization": "Bearer " + bearer},
             ("assertion_missing",)),
            ("an assertion for another path", door.headers("systems-query", "POST", op_path + "x", bearer),
             ("assertion_invalid",)),
        ]
        wrong = []
        for what, headers, codes in variants:
            response = door.http.post(op_path, content=valid_body, headers=headers)
            problems = error_holds(response, components) if response.status_code >= 400 else ["accepted"]
            if response.status_code != 401 or code_of(response) not in codes:
                problems.append(f"{response.status_code} {code_of(response)}, expected 401 {codes[0]}")
            if problems:
                wrong.append(f"{what}: " + "; ".join(problems[:3]))
        report.check(f"C4 QRY-27 credentials {operation['operationId']}", not wrong,
                     f"POST {op_path}: no session, forged session, no assertion, assertion for another path"
                     + ("; " + "; ".join(wrong) if wrong else ": 401 with the code of tokens.md each, standard body"))

    # ---- C5
    wrong = []
    for agent in AGENT_CONTRACTS:
        doc_path = f"/openapi/{agent}.json"
        response = door.http.get(doc_path, headers=door.headers("systems-query", "GET", doc_path, bearer))
        if (response.status_code, code_of(response)) != (404, "not_found") or error_holds(response, components):
            wrong.append(f"{doc_path}: {response.status_code} {code_of(response)}")
        agent_doc = json.load(open(os.path.join(DATA, "openapi", f"{agent}.openapi.json"), encoding="utf-8"))
        first = sorted(agent_doc["paths"])[0]
        response = door.http.post(first, content=b"{}", headers=door.headers("systems-query", "POST", first, bearer))
        if response.status_code not in (403, 404) or error_holds(response, components):
            wrong.append(f"POST {first}: {response.status_code} {code_of(response)}")
    report.check("C5 no agent contract is served at the systems door", not wrong,
                 f"{len(AGENT_CONTRACTS)} agent contracts: document and first operation" +
                 ("; " + "; ".join(wrong) if wrong else ": 404 not_found / refused, standard body each"))

    # ---- C6
    key_path = "/v1/keys/envelope"
    response = door.http.get(key_path, headers=door.headers("systems-query", "GET", key_path))
    key = response.json() if response.status_code == 200 else {}
    wrong = [] if (set(key) == {"kid", "alg", "public_key_pem"} and key.get("kid") == f"{cell}.systems-query.envelope") \
        else [f"{key_path}: {response.status_code} {sorted(key)}"]
    fresh = door.keycloak_token().json().get("access_token")
    for what, raw in (("an unknown field", b'{"wall_scope": "eu-m002"}'), ("not an object", b"[]"),
                      ("not JSON", b"{x"), ("a scope", b'{"walls": ["M-EU-002"]}')):
        response = door.http.post(SESSION_AT_DOOR, content=raw,
                                  headers=door.headers("session-service", "POST", SESSION_PATH, fresh))
        if (response.status_code, code_of(response)) != (422, "validation_failed") or error_holds(response, components):
            wrong.append(f"system session with {what}: {response.status_code} {code_of(response)}")
    report.check("C6 the envelope key and the system-session path", not wrong,
                 f"GET {key_path} gives the key of {cell}.systems-query.envelope; POST {SESSION_AT_DOOR} with 4 "
                 "generated bodies" + ("; " + "; ".join(wrong) if wrong else ": 422 validation_failed, standard body each"))


def run(settings) -> int:
    report = Report(f"contract-tests-{settings.ifp_cell}")
    door = Door(settings)
    try:
        run_suite(report, door)
    finally:
        door.http.close()
    return report.finish()
