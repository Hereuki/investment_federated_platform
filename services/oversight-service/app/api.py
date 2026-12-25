"""The API of oversight-service (docs/contracts/api/oversight-service.md, section 5).

Every path but health needs ask-service's assertion (the only caller) and the person's own
Keycloak token, checked with Keycloak's keys from session-service. Then the area gate:

    steward area    /v1/steward/...                 some role has steward: true
    approvals       /v1/oversight/approvals...      steward: true or oversight: true
    oversight area  restrictions, audit look-up     some role has oversight: true

The gate only keeps obviously wrong requests away (403 not_entitled, call.refused). The binding
checks are made elsewhere: by session-service on the person's own token, by catalog-api,
audit-service, steward-query and the Ontop supervisor on the steward session token, by
registry-api and audit-service on the approval token. This service holds no data and never
holds two people's tokens at once.

| 5.1  | GET  /v1/steward/glossary[/{term}]                 | catalog-api, steward session  |
| 5.2  | GET  /v1/steward/data-products[/{product_id}]       | catalog-api, steward session  |
| 5.3  | GET  /v1/steward/contracts[/{contract}]             | the image's compiled contracts |
| 5.4  | GET  /v1/steward/builds                             | registry-api                  |
| 5.5  | GET  /v1/steward/feedback                           | audit-service, steward session |
| 5.6  | GET  /v1/steward/console/operations, POST .../queries | steward-query, steward session |
|      | (STEWARD_ENGINE=neo4j, branch 46: the operation is "cypher", sent to /v1/steward/cypher) |  |
| 5.7  | POST/GET /v1/oversight/approvals, GET .../{id}      | session-service               |
| 5.8  | POST /v1/oversight/approvals/{id}/decision          | session-service; executes     |
| 5.9  | POST /v1/oversight/approvals/{id}/cancel            | session-service               |
| 5.10 | GET/POST /v1/oversight/restrictions, DELETE .../{id} | steward-query; session-service |
| 5.11 | GET  /v1/oversight/audit/{audit_ref}                | audit-service, steward session |
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from ifp_common import ids
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.deps import bearer_token, request_path, require_caller
from ifp_common.envelope import verify_envelope
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError
from ifp_common.http import unavailable_code
from ifp_common.keycloak import KeycloakClaims, KeycloakVerifier, entitlements_from_claims, require_person
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import APPROVAL_AUDIENCE_OF_KIND, verify_approval_token, verify_session_token

from app.callees import Callee, Callees
from app.generated import Generated

ASK = "ask-service"
STEWARD_QUERY = "steward-query"
APPROVAL_HEADER_KINDS = ("restriction_add", "restriction_remove", "erasure")
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0
EXECUTE_PAUSE_SECONDS = 1.0

CONSOLE_OPERATIONS = {"items": [{
    "operation": "sparql",
    "summary": "Read-only SPARQL query over the records in place.",
    "parameters": [{"name": "query", "type": "string", "required": True, "max_length": 8000},
                   {"name": "limit", "type": "integer", "required": False, "default": 200,
                    "minimum": 1, "maximum": 1000}],
    "all_walls_possible": True,
}], "next_cursor": None}
# STEWARD_ENGINE=neo4j (branch 46): the one console operation is Cypher on a steward copy.
CYPHER_OPERATIONS = {"items": [{
    "operation": "cypher",
    "summary": "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded.",
    "parameters": [{"name": "query", "type": "string", "required": True, "max_length": 8000},
                   {"name": "limit", "type": "integer", "required": False, "default": 200,
                    "minimum": 1, "maximum": 1000}],
    "all_walls_possible": True,
}], "next_cursor": None}
STEWARD_PATH = {"sparql": "/v1/steward/sparql", "cypher": "/v1/steward/cypher"}


def console_operations_of(settings) -> dict:
    return CYPHER_OPERATIONS if getattr(settings, "steward_engine", "ontop") == "neo4j" else CONSOLE_OPERATIONS

_TERM = re.compile(r"^[a-z][a-z0-9]{0,31}:[A-Za-z][A-Za-z0-9_]{0,127}$")
_PRODUCT = re.compile(r"^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$")
_CONTRACT = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_AUDIT_TEXT = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]{1,200}$")

NOT_ENTITLED_MESSAGE = "Your role does not allow this area."
NOT_FOUND_MESSAGE = "Nothing was found at this address."
INTERNAL_MESSAGE = "An internal error occurred."

router = APIRouter()
ASK_ONLY = require_caller(ASK)
PERSON = require_person()


@dataclass
class Runtime:
    settings: object
    generated: Generated
    keyset: KeySet
    audit: AuditClient
    keycloak: KeycloakVerifier
    callees: Callees
    released: bool = False
    tasks: list = field(default_factory=list)
    execute_pause: float = EXECUTE_PAUSE_SECONDS


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


def person_token(request: Request) -> str:
    token, _ = bearer_token(request)
    return token or ""


# ------------------------------------------------------------------ the area gate (section 4)


async def gate(request: Request, caller: Caller, person: KeycloakClaims, area: str) -> None:
    """steward: a role with steward true; approvals: steward or oversight; oversight: oversight.
    A refusal is 403 not_entitled and the event call.refused."""
    rt = runtime_of(request)
    if rt.settings.role_gate == "off":
        return
    roles = entitlements_from_claims(person).roles
    flags = {"steward": ("steward",), "approvals": ("steward", "oversight"), "oversight": ("oversight",)}[area]
    if any(rt.generated.role_flag(roles, flag) for flag in flags):
        return
    error = IfpError(403, "not_entitled", NOT_ENTITLED_MESSAGE)
    path = request_path(request)
    try:
        error.audit_ref = await rt.audit.event(
            "call.refused", outcome="refused", reason_code="not_entitled",
            fields={"caller": caller.identity, "path": path if _AUDIT_TEXT.fullmatch(path) else None,
                    "method": request.method})
    except IfpError:
        log_event("refusal_not_audited", "warning", code="not_entitled")
    log_event("area_refused", "info", area=area)
    raise error


def steward_gate(area: str):
    async def dependency(request: Request, caller: Caller = Depends(ASK_ONLY),
                         person: KeycloakClaims = Depends(PERSON)) -> KeycloakClaims:
        await gate(request, caller, person, area)
        return person

    return dependency


STEWARD = steward_gate("steward")
APPROVALS = steward_gate("approvals")
OVERSIGHT = steward_gate("oversight")


# ------------------------------------------------------------------ passing answers on


def body_of(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return None


def passed_on(client: Callee, response: httpx.Response) -> JSONResponse:
    """A callee's answer, unchanged: a 2xx answer with its status and body; an error with the
    same status, code, message and audit_ref (README.md 4.4, rule 4)."""
    client.pass_on(response)  # raises IfpError for anything but 2xx
    body = body_of(response)
    if body is None:
        raise client.unavailable()
    return JSONResponse(status_code=response.status_code, content=body)


def query_values(request: Request, allowed: tuple[str, ...], repeatable: tuple[str, ...] = ()) -> dict:
    """The query parameters, each at most once (except `repeatable`), none outside `allowed`."""
    params = request.query_params
    if set(params) - set(allowed):
        raise invalid()
    out: dict = {}
    for name in params:
        values = params.getlist(name)
        if name in repeatable:
            out[name] = values
        elif len(values) != 1:
            raise invalid()
        else:
            out[name] = values[0]
    return out


def all_walls_of(values: dict) -> tuple[bool, str | None]:
    """The all-walls choice of a steward read: all_walls=true and, for a data steward, the
    approval id (4.1). Removed from `values`."""
    text = values.pop("all_walls", "false")
    approval_id = values.pop("approval_id", None)
    if text not in ("true", "false"):
        raise invalid()
    if approval_id is not None and not ids.is_id(approval_id, "apr"):
        raise invalid()
    return text == "true", approval_id


# ------------------------------------------------------------------ the steward session of a request (4.1)


@dataclass
class StewardSession:
    token: str
    sid: str
    claims: dict


@contextlib.asynccontextmanager
async def steward_session(rt: Runtime, token: str, *, all_walls: bool, approval_id: str | None
                          ) -> AsyncIterator[StewardSession]:
    """One steward session for one request: opened with the person's token, closed when the
    request ends (reason work_done), whatever the outcome."""
    client = rt.callees.session
    response = await client.call("POST", "/v1/steward-sessions", json={"all_walls": all_walls,
                                                                        "approval_id": approval_id}, bearer=token)
    client.pass_on(response)
    try:
        answer = response.json()
        # Checked like any service that accepts it would (tokens.md 3.3, checks 2 to 5), with
        # steward-query's audience name: this service only carries the token on.
        claims = verify_session_token(answer["session_token"], STEWARD_QUERY, rt.keyset, None,
                                      cell=rt.settings.ifp_cell)
        session = StewardSession(token=answer["session_token"], sid=claims.sid, claims=claims.raw)
    except (ValueError, KeyError, TypeError, IfpError):
        log_event("steward_session_unusable", "error")
        raise client.unavailable() from None
    try:
        yield session
    finally:
        try:
            closed = await client.call("POST", f"/v1/sessions/{session.sid}/close", json={"reason": "work_done"})
            if closed.status_code != 200:
                log_event("session_not_closed", "warning", ids={"session_id": session.sid}, status=closed.status_code)
        except IfpError:
            log_event("session_not_closed", "warning", ids={"session_id": session.sid}, status=None)


async def read_with_session(rt: Runtime, request: Request, client: Callee, path: str, params: dict | None, *,
                            all_walls: bool, approval_id: str | None) -> JSONResponse:
    async with steward_session(rt, person_token(request), all_walls=all_walls, approval_id=approval_id) as session:
        response = await client.call("GET", path, params=params, bearer=session.token)
        return passed_on(client, response)


# ------------------------------------------------------------------ 5.1 glossary, 5.2 data products


@router.get("/v1/steward/glossary")
async def glossary(request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("domain", "kind", "q", "limit", "cursor", "all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    return await read_with_session(rt, request, rt.callees.catalog, "/v1/glossary", values,
                                   all_walls=all_walls, approval_id=approval_id)


@router.get("/v1/steward/glossary/{term}")
async def glossary_term(term: str, request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    if not _TERM.fullmatch(term):
        raise not_found()
    return await read_with_session(rt, request, rt.callees.catalog, f"/v1/glossary/{term}", None,
                                   all_walls=all_walls, approval_id=approval_id)


@router.get("/v1/steward/data-products")
async def data_products(request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("family", "owner", "below_quality_target", "stale", "limit", "cursor",
                                    "all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    return await read_with_session(rt, request, rt.callees.catalog, "/v1/products", values,
                                   all_walls=all_walls, approval_id=approval_id)


@router.get("/v1/steward/data-products/{product_id}")
async def data_product(product_id: str, request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("depth", "all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    if not _PRODUCT.fullmatch(product_id):
        raise not_found()
    catalog = rt.callees.catalog
    async with steward_session(rt, person_token(request), all_walls=all_walls, approval_id=approval_id) as session:
        product = await catalog.call("GET", f"/v1/products/{product_id}", bearer=session.token)
        catalog.pass_on(product)
        lineage = await catalog.call("GET", f"/v1/products/{product_id}/lineage",
                                     params={"depth": values["depth"]} if "depth" in values else None,
                                     bearer=session.token)
        catalog.pass_on(lineage)
        first, second = body_of(product), body_of(lineage)
        if first is None or second is None:
            raise catalog.unavailable()
        return {"product": first, "lineage": second}


# ------------------------------------------------------------------ 5.3 contracts (no call, no session)


@router.get("/v1/steward/contracts")
async def contracts(request: Request, person: KeycloakClaims = Depends(STEWARD)) -> dict:
    rt = runtime_of(request)
    query_values(request, ())
    return {"items": [rt.generated.contract_item(name) for name in sorted(rt.generated.contracts)],
            "next_cursor": None}


@router.get("/v1/steward/contracts/{contract}")
async def contract(contract: str, request: Request, person: KeycloakClaims = Depends(STEWARD)) -> dict:
    rt = runtime_of(request)
    query_values(request, ())
    if not _CONTRACT.fullmatch(contract) or contract not in rt.generated.contracts:
        raise not_found()
    return rt.generated.contracts[contract]


# ------------------------------------------------------------------ 5.4 builds


@router.get("/v1/steward/builds")
async def builds(request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("status", "projection", "kind", "limit", "cursor", "all_walls", "approval_id"),
                          repeatable=("status",))
    all_walls, approval_id = all_walls_of(values)
    values.setdefault("status", ["live"])
    registry, cell = rt.callees.registry, rt.settings.ifp_cell
    if not all_walls:
        response = await registry.call("GET", "/v1/builds", params={**values, "wall_scope": f"{cell}-public"})
        return passed_on(registry, response)
    # The all-walls session is the proof that this person may see every build.
    async with steward_session(rt, person_token(request), all_walls=True, approval_id=approval_id):
        response = await registry.call("GET", "/v1/builds", params={**values, "wall_scope": f"{cell}-all"})
        return passed_on(registry, response)


# ------------------------------------------------------------------ 5.5 feedback queue


def feedback_item(event: dict) -> dict:
    fields = event.get("fields") or {}
    return {"turn_id": event.get("turn_id"), "rating": fields.get("rating"), "category": fields.get("category"),
            "incident": fields.get("incident") is True, "answer_ref": fields.get("answer_ref"),
            "wall_scope": event.get("wall_scope"), "recorded_at": event.get("event_time"),
            "audit_ref": event.get("event_id")}


@router.get("/v1/steward/feedback")
async def feedback(request: Request, person: KeycloakClaims = Depends(STEWARD)):
    rt = runtime_of(request)
    values = query_values(request, ("from", "to", "limit", "cursor", "all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    audit = rt.callees.audit
    async with steward_session(rt, person_token(request), all_walls=all_walls, approval_id=approval_id) as session:
        response = await audit.call("GET", "/v1/events", params={**values, "event_type": "feedback.recorded"},
                                    bearer=session.token)
        audit.pass_on(response)
        body = body_of(response)
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            raise audit.unavailable()
        return {"items": [feedback_item(event) for event in body["items"] if isinstance(event, dict)
                          and event.get("event_type", "feedback.recorded") == "feedback.recorded"],
                "next_cursor": body.get("next_cursor")}


# ------------------------------------------------------------------ 5.6 the query console


@router.get("/v1/steward/console/operations")
async def console_operations(request: Request, person: KeycloakClaims = Depends(STEWARD)) -> dict:
    query_values(request, ())
    return json.loads(json.dumps(console_operations_of(runtime_of(request).settings)))


async def json_body(request: Request, limit: int = 64 * 1024) -> object:
    raw = await request.body()
    if len(raw) > limit:
        raise invalid()
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise invalid() from None


@router.post("/v1/steward/console/queries")
async def console_query(request: Request, person: KeycloakClaims = Depends(STEWARD)) -> dict:
    rt = runtime_of(request)
    query_values(request, ())
    body = await json_body(request)
    if not isinstance(body, dict) or set(body) != {"operation", "parameters", "all_walls", "approval_id"}:
        raise invalid()
    operation = console_operations_of(rt.settings)["items"][0]["operation"]
    if body["operation"] != operation:
        raise invalid()
    parameters, all_walls, approval_id = body["parameters"], body["all_walls"], body["approval_id"]
    if not isinstance(parameters, dict) or not {"query"} <= set(parameters) <= {"query", "limit"}:
        raise invalid()
    query, limit = parameters["query"], parameters.get("limit", 200)
    if not isinstance(query, str) or not 1 <= len(query) <= 8000 or not isinstance(all_walls, bool):
        raise invalid()
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise invalid()
    if approval_id is not None and not (isinstance(approval_id, str) and ids.is_id(approval_id, "apr")):
        raise invalid()
    client = rt.callees.steward_query
    async with steward_session(rt, person_token(request), all_walls=all_walls, approval_id=approval_id) as session:
        response = await client.call("POST", STEWARD_PATH[operation],
                                     json={"query": query, "all_walls": all_walls, "limit": limit},
                                     bearer=session.token)
        client.pass_on(response)
        envelope = body_of(response)
        if not isinstance(envelope, dict):
            raise client.unavailable()
        checked = verify_envelope(envelope, rt.keyset, signer=STEWARD_QUERY)  # 422 envelope_invalid
        flags = session.claims.get("flags") or {}
        time_pair = checked.get("time_pair") or {}
        return {"envelope": checked, "verified": True, "all_walls": all_walls,
                "all_walls_basis": flags.get("all_walls_basis") if all_walls else None,
                "session_id": session.sid, "audit_ref": checked["audit_ref"],
                # cypher: when the steward copy that answered was loaded (5.6); null for sparql
                "copy_loaded_at": time_pair.get("known_at") if operation == "cypher" else None}


# ------------------------------------------------------------------ 5.7 to 5.9 approvals


async def to_session_service(rt: Runtime, request: Request, method: str, path: str, *, json_body_=None,
                             params: dict | None = None) -> httpx.Response:
    client = rt.callees.session
    return await client.call(method, path, json=json_body_, params=params, bearer=person_token(request))


@router.post("/v1/oversight/approvals")
async def request_approval(request: Request, person: KeycloakClaims = Depends(APPROVALS)):
    rt = runtime_of(request)
    query_values(request, ())
    body = await json_body(request)
    if not isinstance(body, dict):
        raise invalid()
    response = await to_session_service(rt, request, "POST", "/v1/approvals", json_body_=body)
    return passed_on(rt.callees.session, response)


@router.get("/v1/oversight/approvals")
async def list_approvals(request: Request, person: KeycloakClaims = Depends(APPROVALS)):
    rt = runtime_of(request)
    values = query_values(request, ("status", "kind", "limit", "cursor"))
    response = await to_session_service(rt, request, "GET", "/v1/approvals", params=values or None)
    return passed_on(rt.callees.session, response)


@router.get("/v1/oversight/approvals/{approval_id}")
async def read_approval(approval_id: str, request: Request, person: KeycloakClaims = Depends(APPROVALS)):
    rt = runtime_of(request)
    query_values(request, ())
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    response = await to_session_service(rt, request, "GET", f"/v1/approvals/{approval_id}")
    return passed_on(rt.callees.session, response)


@router.post("/v1/oversight/approvals/{approval_id}/cancel")
async def cancel_approval(approval_id: str, request: Request, person: KeycloakClaims = Depends(APPROVALS)):
    rt = runtime_of(request)
    query_values(request, ())
    if (await request.body()).strip() not in (b"", b"{}"):
        raise invalid()
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    response = await to_session_service(rt, request, "POST", f"/v1/approvals/{approval_id}/cancel")
    return passed_on(rt.callees.session, response)


def execution(state: str, *, code: str | None = None, restriction_id: str | None = None,
              audit_ref: str | None = None) -> dict:
    return {"state": state, "code": code, "restriction_id": restriction_id, "audit_ref": audit_ref}


def _code_of(response: httpx.Response) -> str | None:
    body = body_of(response)
    try:
        code = body["error"]["code"]
    except (TypeError, KeyError):
        return None
    return code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,60}", code) else None


async def execute_once(rt: Runtime, request: Request, record: dict, approval_token: str) -> tuple[str, dict | None]:
    """One try of the executing call. Returns ("done", answer), ("retry", None) when the callee
    cannot be reached or answers 503, or ("failed:<code>", None)."""
    kind, target = record["kind"], record["target"]
    if kind == "erasure":
        audit = rt.callees.audit
        try:
            async with steward_session(rt, person_token(request), all_walls=False, approval_id=None) as session:
                response = await audit.request("POST", "/v1/erasures", json={"subject_id": target["subject_id"]},
                                               bearer=session.token, approval=approval_token)
        except IfpError as error:
            if error.code == unavailable_code("audit-service"):
                return "retry", None
            if error.status == 503:
                return "retry", None
            return f"failed:{error.code}", None
        client, ok = audit, (200,)
    else:
        client = rt.callees.registry
        try:
            if kind == "restriction_add":
                response = await client.request("POST", "/v1/restrictions",
                                                json={"entities": target["entities"],
                                                      "reason_code": record["reason_code"]},
                                                approval=approval_token)
                ok = (201,)
            else:
                response = await client.request("DELETE", f"/v1/restrictions/{target['restriction_id']}",
                                                approval=approval_token)
                ok = (200,)
        except IfpError:
            return "retry", None
    if response.status_code in ok:
        body = body_of(response)
        return "done", body if isinstance(body, dict) else {}
    if response.status_code == 503:
        return "retry", None
    return f"failed:{_code_of(response) or unavailable_code(client.audience)}", None


async def execute(rt: Runtime, request: Request, record: dict, approval_token: str, expires_at: float) -> dict:
    """The approved action, at the service that owns the data, with the one-use approval token.
    Tried again while the token lives, at most EXECUTE_ATTEMPTS times. Never reported as done
    unless the executing service confirmed it."""
    owner = "audit-service" if record["kind"] == "erasure" else "registry-api"
    attempts = rt.settings.execute_attempts
    for attempt in range(1, attempts + 1):
        outcome, answer = await execute_once(rt, request, record, approval_token)
        if outcome == "done":
            log_event("approval_executed", kind=record["kind"], attempt=attempt)
            return execution("done", restriction_id=answer.get("restriction_id"), audit_ref=answer.get("audit_ref"))
        if outcome.startswith("failed:"):
            log_event("approval_execution_refused", "warning", kind=record["kind"], code=outcome[7:])
            return execution("failed", code=outcome[7:])
        if attempt < attempts and time.time() + rt.execute_pause < expires_at:
            await asyncio.sleep(rt.execute_pause)
            continue
        break
    log_event("approval_execution_failed", "error", kind=record["kind"], attempts=attempt)
    return execution("failed", code=unavailable_code(owner))


@router.post("/v1/oversight/approvals/{approval_id}/decision")
async def decide(approval_id: str, request: Request, person: KeycloakClaims = Depends(OVERSIGHT)):
    rt = runtime_of(request)
    query_values(request, ())
    body = await json_body(request)
    if not isinstance(body, dict):
        raise invalid()
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    session = rt.callees.session
    response = await to_session_service(rt, request, "POST", f"/v1/approvals/{approval_id}/decision", json_body_=body)
    session.pass_on(response)
    record = body_of(response)
    if not isinstance(record, dict) or not isinstance(record.get("kind"), str):
        raise session.unavailable()
    if record.get("status") != "approved" or record["kind"] not in APPROVAL_HEADER_KINDS:
        return {"approval": record, "execution": execution("not_needed")}
    # Approved restriction or erasure: executed at once, by the approver.
    try:
        issued = await to_session_service(rt, request, "POST", f"/v1/approvals/{approval_id}/token")
    except IfpError as error:
        log_event("approval_token_not_issued", "error", kind=record["kind"], code=error.code)
        return {"approval": record, "execution": execution("failed", code=error.code)}
    if issued.status_code != 201:
        return {"approval": record, "execution": execution("failed", code=_code_of(issued)
                                                           or unavailable_code("session-service"))}
    try:
        answer = issued.json()
        approval_token, used = answer["approval_token"], answer["approval"]
        claims = verify_approval_token(approval_token, APPROVAL_AUDIENCE_OF_KIND[record["kind"]], rt.keyset,
                                       cell=rt.settings.ifp_cell)
        expires_at = claims["exp"]
    except (ValueError, KeyError, TypeError, IfpError):
        log_event("approval_token_unusable", "error", kind=record["kind"])
        return {"approval": record, "execution": execution("failed", code=unavailable_code("session-service"))}
    return {"approval": used, "execution": await execute(rt, request, used, approval_token, float(expires_at))}


# ------------------------------------------------------------------ 5.10 restrictions


@router.get("/v1/oversight/restrictions")
async def restrictions(request: Request, person: KeycloakClaims = Depends(OVERSIGHT)):
    rt = runtime_of(request)
    values = query_values(request, ("state",))
    if values.get("state", "active") not in ("active", "all"):
        raise invalid()
    return await read_with_session(rt, request, rt.callees.steward_query, "/v1/steward/restrictions",
                                   values or None, all_walls=False, approval_id=None)


@router.post("/v1/oversight/restrictions")
async def ask_to_add(request: Request, person: KeycloakClaims = Depends(OVERSIGHT)):
    rt = runtime_of(request)
    query_values(request, ())
    body = await json_body(request)
    if not isinstance(body, dict) or set(body) != {"entities", "reason_code"}:
        raise invalid()
    response = await to_session_service(rt, request, "POST", "/v1/approvals", json_body_={
        "kind": "restriction_add", "target": {"entities": body["entities"]}, "reason_code": body["reason_code"]})
    return passed_on(rt.callees.session, response)


@router.delete("/v1/oversight/restrictions/{restriction_id}")
async def ask_to_lift(restriction_id: str, request: Request, person: KeycloakClaims = Depends(OVERSIGHT)):
    rt = runtime_of(request)
    values = query_values(request, ("reason_code",))
    if "reason_code" not in values:
        raise invalid()
    if not ids.is_id(restriction_id, "rst"):
        raise not_found()
    response = await to_session_service(rt, request, "POST", "/v1/approvals", json_body_={
        "kind": "restriction_remove", "target": {"restriction_id": restriction_id},
        "reason_code": values["reason_code"]})
    return passed_on(rt.callees.session, response)


# ------------------------------------------------------------------ 5.11 audit look-up


@router.get("/v1/oversight/audit/{audit_ref}")
async def audit_look_up(audit_ref: str, request: Request, person: KeycloakClaims = Depends(OVERSIGHT)):
    rt = runtime_of(request)
    values = query_values(request, ("all_walls", "approval_id"))
    all_walls, approval_id = all_walls_of(values)
    if not ids.is_id(audit_ref, "evt"):
        raise invalid()
    return await read_with_session(rt, request, rt.callees.audit, f"/v1/events/{audit_ref}", None,
                                   all_walls=all_walls, approval_id=approval_id)


# ------------------------------------------------------------------ release.loaded, the application


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    pause = RELEASE_RETRY_FIRST_SECONDS
    fields = rt.generated.release_fields()
    while True:
        try:
            audit_ref = await rt.audit.event("release.loaded", fields=fields)
            rt.released = True
            log_event("release_recorded", audit_ref=audit_ref, release=fields["release"])
            return
        except IfpError:
            log_event("release_not_recorded", "warning", retry_in=pause)
        await sleep(pause)
        pause = min(pause * 2, RELEASE_RETRY_MAX_SECONDS)


def create_oversight_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    settings = rt.settings

    async def keys_ready() -> bool:
        cell = settings.ifp_cell
        return all(rt.keyset.find(kid) is not None for kid in
                   (f"{cell}.session-service.session", f"{cell}.{STEWARD_QUERY}.envelope", f"{cell}.{ASK}.assertion"))

    async def generated_ready() -> bool:
        return bool(rt.generated.contracts) and bool(rt.generated.role_agents)

    async def identity_ready() -> bool:
        return await rt.keycloak.ready()

    async def session_ready() -> bool:
        return await rt.callees.healthz("session-service")

    async def registry_ready() -> bool:
        return await rt.callees.healthz("registry-api")

    async def audit_ready() -> bool:
        return await rt.callees.healthz("audit-service")

    app = create_app(settings, ready_checks={"keys": keys_ready, "generated": generated_ready,
                                             "identity": identity_ready, "session_service": session_ready,
                                             "registry": registry_ready, "audit": audit_ready})
    app.state.runtime = rt
    app.state.keyset = rt.keyset
    app.state.keycloak = rt.keycloak
    app.state.audit = rt.audit  # the shared dependencies audit a refused credential with it
    app.include_router(router)
    if settings.role_gate == "off":
        log_event("role_gate_off", "warning", note="test setting: the area gate of section 4 is not applied")

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        if start_tasks:
            rt.tasks.append(asyncio.create_task(record_release(rt)))
        try:
            async with inner(application):
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            rt.tasks.clear()
            await rt.audit.aclose()
            await rt.callees.aclose()

    app.router.lifespan_context = lifespan
    return app
