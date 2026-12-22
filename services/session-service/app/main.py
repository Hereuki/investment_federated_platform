"""session-service, demo-branch depth (api/session-service.md).

Built: 5.1 JWKS, 5.2 contexts, 5.3 agent sessions, 5.6 build-test sessions, 5.8 state, 5.9 close.
Every other path answers 501 not_implemented (README, "Not built in the demo branch").
"""

from __future__ import annotations

import contextlib
import datetime
import os
import uuid
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from starlette.concurrency import run_in_threadpool

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, require_caller
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.ids import new_id
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import sign_session_token
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

from app import store
from app.config import load_settings
from app.keycloak import KeycloakVerifier, entitlements_from_claims
from app.policy import (AGENT_AUD, AGENTS, BUILD_TEST_AUD, BUILD_TEST_PURPOSE, BUILD_TEST_TTL_SECONDS,
                        BUILDER_ACTOR, Policy)

settings = load_settings()
policy = Policy.load(settings.ifp_cell, settings.ifp_region)
OTHER_CELL = {"eu": "us", "us": "eu"}[settings.ifp_cell]
CLOSER_OF_KIND = {"agent": "ask-service", "steward": "oversight-service",
                  "build_test": "projection-builder", "xregion": "xregion-broker"}

keycloak = KeycloakVerifier(
    settings.keycloak_issuer, settings.keycloak_internal_url, settings.platform_audience,
    allowed_azp=[f"ifp-portal-{settings.ifp_cell}"], cache_seconds=settings.keycloak_jwks_cache_seconds,
)
opa = service_client("opa", settings.opa_url, timeout=2.0)
audit = AuditClient(settings.audit_url)


# ------------------------------------------------------------------ readiness


async def _db_ok() -> bool:
    conn = await store.connect(settings)
    async with conn:
        await conn.execute("SELECT 1")
    return True


async def _keys_ok() -> bool:
    KeySet.load()
    return os.path.exists(os.path.join(settings.ifp_keys_dir, "own", "session.key"))


async def _identity_ok() -> bool:
    return bool((await keycloak.jwks())["keys"])


async def _get_ok(url: str) -> bool:
    import httpx

    async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
        return (await client.get(url)).status_code == 200


async def _policy_ok() -> bool:
    return await _get_ok(settings.opa_url.rstrip("/") + "/health")


async def _audit_ok() -> bool:
    return await _get_ok(settings.audit_url.rstrip("/") + "/healthz")


app = create_app(settings, ready_checks={
    "db": _db_ok, "keys": _keys_ok, "identity": _identity_ok, "policy": _policy_ok, "audit": _audit_ok,
})
app.state.audit = audit  # refused assertions are audited as call.refused

_inner_lifespan = app.router.lifespan_context


@contextlib.asynccontextmanager
async def _lifespan(application):
    applied = await run_in_threadpool(store.migrate, settings)
    log_event("migrations_applied", count=len(applied))
    async with _inner_lifespan(application):
        yield
    await opa.aclose()
    await audit.aclose()


app.router.lifespan_context = _lifespan


# ------------------------------------------------------------------ helpers


async def _person(request: Request):
    token, well_formed = bearer_token(request)
    try:
        if not well_formed:
            raise IfpError(401, "keycloak_token_invalid", "The identity token is not valid.")
        return await keycloak.verify(token)
    except IfpError as error:
        if error.status < 500:
            try:
                error.audit_ref = await audit.event(
                    "call.refused", outcome="refused", reason_code=error.code,
                    fields={"caller": None, "path": request.url.path, "method": request.method},
                )
            except IfpError:
                pass
        raise


async def _refuse(code: str, *, status: int = 403, actor: str, wall_scope: str | None, agent: str | None,
                  reasons: list | None = None, decision_id: str | None = None, kind: str = "agent") -> IfpError:
    """session.refused, best effort; returns the error to raise."""
    ref = None
    try:
        ref = await audit.event(
            "session.refused", outcome="refused", reason_code=code,
            ids={"actor": actor, "wall_scope": wall_scope, "decision_id": decision_id},
            fields={"kind": kind, "agent": agent, "policy_reasons": reasons or [code]},
        )
    except IfpError:
        pass
    messages = {"not_entitled": "You are not entitled to this working context.",
                "policy_denied": "The policy does not allow this session."}
    return IfpError(status, code, messages.get(code, "Refused."), audit_ref=ref)


async def _ask_opa(opa_input: dict) -> tuple[bool, list, str]:
    try:
        response = await opa.request("POST", "/v1/data/ifp/session", json={"input": opa_input})
    except IfpError:
        raise IfpError(503, "policy_unavailable", "The policy engine cannot be reached.") from None
    decision_id = None
    allow, deny = False, ["no_decision"]
    if response.status_code == 200:
        try:
            body = response.json()
            result = body.get("result") or {}
            allow = result.get("allow") is True
            deny = [d for d in (result.get("deny") or []) if isinstance(d, str)]
            decision_id = body.get("decision_id")
        except ValueError:
            allow = False
    if not isinstance(decision_id, str) or not decision_id:
        decision_id = str(uuid.uuid4())
        log_event("decision_id_made", ids={"decision_id": decision_id})
    return allow, deny, decision_id


def _state_body(row: dict) -> dict:
    return {
        "sid": row["sid"], "open": bool(row["open"]),
        "expires_at": ts(row["expires_at"]),
        "closed_at": ts(row["closed_at"]) if row["closed_at"] else None,
        "close_reason": row["close_reason"],
    }


# ------------------------------------------------------------------ 5.1 JWKS


@app.get("/v1/keycloak/jwks")
async def get_jwks(caller: Caller = Depends(require_caller("ask-service", "oversight-service"))):
    document = await keycloak.jwks()
    return JSONResponse(document, headers={"Cache-Control": "max-age=600"})


# ------------------------------------------------------------------ 5.2 contexts


@app.get("/v1/contexts")
async def get_contexts(request: Request, caller: Caller = Depends(require_caller("ask-service"))):
    person = await _person(request)
    ents = entitlements_from_claims(person, policy.walls_of_cell()).as_dict()
    other = entitlements_from_claims(person, policy.walls_of_cell(OTHER_CELL)).as_dict()
    return {
        "person": {
            "sub": person.sub, "preferred_username": person.preferred_username, "name": person.name,
            "roles": ents["roles"], "regions": ents["regions"],
            "steward": policy.role_flag(ents["roles"], "steward"),
            "oversight": policy.role_flag(ents["roles"], "oversight"),
            "all_walls": policy.role_flag(ents["roles"], "all_walls"),
            "auth_time": person.auth_time,
        },
        "items": policy.contexts(ents),
        "other_cell_contexts": [
            {"cell": OTHER_CELL, "context_id": c["context_id"], "label": c["label"], "region": c["region"]}
            for c in policy.contexts(other, OTHER_CELL)
        ],
        "next_cursor": None,
    }


# ------------------------------------------------------------------ 5.3 agent sessions

Hex32 = r"[0-9a-f]{32}"
CnvId = Annotated[str, StringConstraints(pattern=rf"^cnv_{Hex32}$")]
TrnId = Annotated[str, StringConstraints(pattern=rf"^trn_{Hex32}$")]
RunId = Annotated[str, StringConstraints(pattern=rf"^run_{Hex32}$")]
QHash = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class TimePair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["latest", "fixed"]
    as_of: datetime.date | None = None
    known_at: datetime.datetime | None = None


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    agent: Literal[AGENTS]
    time_pair: TimePair
    conversation_id: CnvId | None
    turn_id: TrnId | None
    run_id: RunId | None
    question_hash: QHash | None


def _time_pair_claim(tp: TimePair) -> dict:
    invalid = IfpError(422, "validation_failed", "The request is not valid.")
    if tp.mode == "latest":
        if tp.as_of is not None or tp.known_at is not None:
            raise invalid
        return {"mode": "latest"}
    if tp.as_of is None or tp.known_at is None or tp.known_at.tzinfo is None:
        raise invalid
    known = tp.known_at.astimezone(datetime.timezone.utc)
    if known > now() or tp.as_of > known.date():
        raise invalid
    return {"mode": "fixed", "as_of": tp.as_of.isoformat(), "known_at": ts(known)}


@app.post("/v1/sessions", status_code=201)
async def open_session(body: SessionRequest, request: Request,
                       caller: Caller = Depends(require_caller("ask-service"))):
    person = await _person(request)
    tp = _time_pair_claim(body.time_pair)
    ents = entitlements_from_claims(person, policy.walls_of_cell()).as_dict()
    actor = "person:" + person.sub
    scope = policy.scopes.get(body.context_id)
    # The audit service records only a wall scope of this cell (its README, "Events").
    in_cell = scope is not None and scope["cell"] == settings.ifp_cell
    refuse = dict(actor=actor, wall_scope=body.context_id if in_cell else None, agent=body.agent)

    # Steps 2 and 3: this service's own check, before opa is asked.
    if scope is None or scope["cell"] != settings.ifp_cell or scope.get("all_walls"):
        raise await _refuse("not_entitled", **refuse)
    if (not policy.scope_entitled(scope, ents) or body.agent not in policy.agents_of(ents["roles"])
            or not policy.has_standing_build(body.agent, scope["slug"])):
        raise await _refuse("not_entitled", **refuse)
    found = policy.agent_contract(body.agent)
    if found is None:
        raise await _refuse("not_entitled", **refuse)
    contract_name, contract = found

    # Step 4: derived, never taken from the request.
    holder = f"agent-{body.agent}-{scope['slug']}"
    opa_input = {
        "cell": settings.ifp_cell, "region": settings.ifp_region, "caller": caller.identity, "kind": "agent",
        "subject": {"type": "person", "id": person.sub, "auth_time": person.auth_time},
        "entitlements": ents,
        "requested": {"wall_scope": body.context_id, "agent": body.agent, "contract": contract_name,
                      "purpose": contract["purpose"], "all_walls": False, "all_walls_basis": None,
                      "aggregate_only": False},
        "approval": None,
    }
    # Step 5: opa.
    allow, deny, decision_id = await _ask_opa(opa_input)
    if not allow:
        log_event("policy_denied", ids={"decision_id": decision_id}, reasons=deny)
        raise await _refuse("policy_denied", reasons=deny, decision_id=decision_id, **refuse)

    issued = int(now().timestamp())
    expires = issued + settings.session_ttl_seconds
    sid = new_id("ses")
    claims = {
        "region": settings.ifp_region, "aud": list(AGENT_AUD), "sid": sid, "kind": "agent",
        "sub": actor, "sub_type": "person", "roles": ents["roles"],
        "agent": body.agent, "projection": contract["projection"], "contract": contract_name,
        "holder": holder, "wall_scope": body.context_id, "purpose": contract["purpose"],
        "run": body.run_id, "cnv": body.conversation_id, "trn": body.turn_id, "qh": body.question_hash,
        "tp": tp,
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": decision_id, "iat": issued, "nbf": issued, "exp": expires,
    }
    token = sign_session_token(claims)
    expires_at = ts(datetime.datetime.fromtimestamp(expires, datetime.timezone.utc))

    # Step 6: the row and session.opened in one transaction; no event, no row, no token.
    conn = await store.connect(settings)
    try:
        async with conn:
            async with conn.transaction():
                await conn.execute(store.INSERT, {
                    "sid": sid, "kind": "agent", "sub": actor, "agent": body.agent,
                    "projection": contract["projection"], "contract": contract_name, "holder": holder,
                    "wall_scope": body.context_id, "all_walls": False, "purpose": contract["purpose"],
                    "run_id": body.run_id, "conversation_id": body.conversation_id, "turn_id": body.turn_id,
                    "pdi": decision_id, "iat": issued, "exp": expires,
                })
                audit_ref = await audit.opened(
                    "session.opened",
                    ids={"session_id": sid, "actor": actor, "wall_scope": body.context_id,
                         "run_id": body.run_id, "turn_id": body.turn_id,
                         "conversation_id": body.conversation_id, "decision_id": decision_id},
                    fields={"kind": "agent", "agent": body.agent, "contract": contract_name,
                            "purpose": contract["purpose"], "holder": holder, "time_mode": tp["mode"],
                            "all_walls": False, "all_walls_basis": None, "approval_id": None,
                            "expires_at": expires_at, "asked_by": caller.identity},
                )
    except psycopg.Error:
        raise IfpError(503, "platform_db_unavailable", "The platform database cannot be reached.") from None

    # Step 7.
    return {
        "session_token": token,
        "session": {
            "sid": sid, "kind": "agent", "sub": actor, "agent": body.agent,
            "projection": contract["projection"], "contract": contract_name, "holder": holder,
            "wall_scope": body.context_id, "walls": sorted(scope["walls"]), "all_walls": False,
            "region": settings.ifp_region, "purpose": contract["purpose"], "run_id": body.run_id,
            "conversation_id": body.conversation_id, "turn_id": body.turn_id, "time_pair": tp,
            "issued_at": ts(datetime.datetime.fromtimestamp(issued, datetime.timezone.utc)),
            "expires_at": expires_at, "policy_decision_id": decision_id,
        },
        "audit_ref": audit_ref,
    }


# ------------------------------------------------------------------ 5.6 build-test sessions


class BuildTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    projection: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    wall_scope: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    time_pair: TimePair


@app.post("/v1/build-test-sessions", status_code=201)
async def open_build_test_session(body: BuildTestRequest,
                                  caller: Caller = Depends(require_caller("projection-builder"))):
    """Assertion only; no person. Token kind build_test, aud ["ontop-slot"], 900 seconds."""
    tp = _time_pair_claim(body.time_pair)
    invalid = IfpError(422, "validation_failed", "The request is not valid.")
    scope = policy.scopes.get(body.wall_scope)
    if scope is None or scope["cell"] != settings.ifp_cell or scope.get("all_walls"):
        raise invalid
    found = policy.projection_contract(body.projection)
    if found is None:
        raise invalid
    contract_name, _contract = found

    opa_input = {
        "cell": settings.ifp_cell, "region": settings.ifp_region, "caller": caller.identity,
        "kind": "build_test",
        "subject": {"type": "service", "id": caller.identity, "auth_time": None},
        "entitlements": {"roles": [], "regions": [], "walls": []},
        "requested": {"wall_scope": body.wall_scope, "agent": None, "contract": contract_name,
                      "purpose": BUILD_TEST_PURPOSE, "all_walls": False, "all_walls_basis": None,
                      "aggregate_only": False},
        "approval": None,
    }
    allow, deny, decision_id = await _ask_opa(opa_input)
    if not allow:
        log_event("policy_denied", ids={"decision_id": decision_id}, reasons=deny)
        raise await _refuse("policy_denied", reasons=deny, decision_id=decision_id, actor=BUILDER_ACTOR,
                            wall_scope=body.wall_scope, agent=None, kind="build_test")

    issued = int(now().timestamp())
    expires = issued + BUILD_TEST_TTL_SECONDS
    sid = new_id("ses")
    claims = {
        "region": settings.ifp_region, "aud": list(BUILD_TEST_AUD), "sid": sid, "kind": "build_test",
        "sub": BUILDER_ACTOR, "sub_type": "service", "roles": [],
        "agent": None, "projection": body.projection, "contract": contract_name,
        "holder": None, "wall_scope": body.wall_scope, "purpose": BUILD_TEST_PURPOSE,
        "run": None, "cnv": None, "trn": None, "qh": None, "tp": tp,
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": decision_id, "iat": issued, "nbf": issued, "exp": expires,
    }
    token = sign_session_token(claims)
    expires_at = ts(datetime.datetime.fromtimestamp(expires, datetime.timezone.utc))

    conn = await store.connect(settings)
    try:
        async with conn:
            async with conn.transaction():
                await conn.execute(store.INSERT, {
                    "sid": sid, "kind": "build_test", "sub": BUILDER_ACTOR, "agent": None,
                    "projection": body.projection, "contract": contract_name, "holder": None,
                    "wall_scope": body.wall_scope, "all_walls": False, "purpose": BUILD_TEST_PURPOSE,
                    "run_id": None, "conversation_id": None, "turn_id": None,
                    "pdi": decision_id, "iat": issued, "exp": expires,
                })
                audit_ref = await audit.opened(
                    "session.opened",
                    ids={"session_id": sid, "actor": BUILDER_ACTOR, "wall_scope": body.wall_scope,
                         "run_id": None, "turn_id": None, "conversation_id": None, "decision_id": decision_id},
                    fields={"kind": "build_test", "agent": None, "contract": contract_name,
                            "purpose": BUILD_TEST_PURPOSE, "holder": None, "time_mode": tp["mode"],
                            "all_walls": False, "all_walls_basis": None, "approval_id": None,
                            "expires_at": expires_at, "asked_by": caller.identity},
                )
    except psycopg.Error:
        raise IfpError(503, "platform_db_unavailable", "The platform database cannot be reached.") from None

    return {
        "session_token": token,
        "session": {
            "sid": sid, "kind": "build_test", "sub": BUILDER_ACTOR, "agent": None,
            "projection": body.projection, "contract": contract_name, "holder": None,
            "wall_scope": body.wall_scope, "walls": sorted(scope["walls"]), "all_walls": False,
            "region": settings.ifp_region, "purpose": BUILD_TEST_PURPOSE, "run_id": None,
            "conversation_id": None, "turn_id": None, "time_pair": tp,
            "issued_at": ts(datetime.datetime.fromtimestamp(issued, datetime.timezone.utc)),
            "expires_at": expires_at, "policy_decision_id": decision_id,
        },
        "audit_ref": audit_ref,
    }


# ------------------------------------------------------------------ 5.8 state, 5.9 close



async def _row(conn, sid: str) -> dict:
    cursor = await conn.execute(store.STATE, (sid,))
    row = await cursor.fetchone()
    if row is None:
        raise IfpError(404, "not_found", "No such session.")
    return row


@app.get("/v1/sessions/{sid}/state")
async def session_state(sid: str, caller: Caller = Depends(require_caller(
        "query-api", "steward-query", "systems-query", "xregion-query", "llm-gateway"))):
    if not sid.startswith("ses_") or len(sid) != 36:
        raise IfpError(404, "not_found", "No such session.")
    conn = await store.connect(settings)
    async with conn:
        return _state_body(await _row(conn, sid))


class CloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Literal["answer_filed", "work_done", "turn_failed", "cancelled"]


@app.post("/v1/sessions/{sid}/close")
async def close_session(sid: str, body: CloseRequest, caller: Caller = Depends(require_caller(
        "ask-service", "oversight-service", "projection-builder", "xregion-broker"))):
    if not sid.startswith("ses_") or len(sid) != 36:
        raise IfpError(404, "not_found", "No such session.")
    conn = await store.connect(settings)
    async with conn:
        row = await _row(conn, sid)
        if CLOSER_OF_KIND.get(row["kind"]) != caller.identity:
            raise IfpError(404, "not_found", "No such session.")
        if row["closed_at"] is not None:
            return {**_state_body(row), "audit_ref": None}
        cursor = await conn.execute(store.CLOSE, (body.reason, sid))
        first = await cursor.fetchone() is not None
        await conn.commit()
        row = await _row(conn, sid)
    audit_ref = None
    if first:
        try:
            audit_ref = await audit.event(
                "session.closed", reason_code=body.reason,
                ids={"session_id": sid}, fields={"closed_by": caller.identity},
            )
        except IfpError:
            log_event("close_not_audited", "error", ids={"session_id": sid})
    return {**_state_body(row), "audit_ref": audit_ref}


# ------------------------------------------------------------------ not built in the demo branch

_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.api_route("/{path:path}", methods=_ALL_METHODS, include_in_schema=False)
async def not_implemented(path: str) -> None:
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)
