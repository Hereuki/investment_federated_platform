"""The HTTP API of session-service (docs/contracts/api/session-service.md, section 5).

create_session_app() builds the application from its parts, so that the unit tests can give
it stand-ins (a database in memory, a fake opa, a fake audit service, a test Keycloak key).
app.main gives it the real ones.

Who may call what is written once, in CALLERS, next to the section of the contract.

Built in branch 17: 5.1 JWKS, 5.2 contexts, 5.3 agent sessions, 5.6 build-test sessions, 5.7
cross-region sessions (the side of the cell that is asked), 5.8 state, 5.9 close and the expiry
sweep. Built in branch 31, in app/approvals.py: 5.4 steward sessions and 5.10 approvals. Built
in branch 33: 5.5 system sessions (app/systems.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import re
from dataclasses import dataclass, field

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ifp_common import clock, ids
from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.audit import AuditClient
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError
from ifp_common.keycloak import Entitlements, KeycloakClaims, KeycloakVerifier, entitlements_from_claims, require_person
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import sign_session_token
from ifp_common.walls import WallScope

from app import release as release_module
from app.config import Settings
from app.opa import Decision, PolicyEngine, session_input
from app.policydata import AGENTS, CELLS, Contract, Policy
from app.store import BudgetExhausted
from app.systems import open_system_session

# ---- who may call which route (section 5 of the contract)
CALLERS = {
    "jwks": ("ask-service", "oversight-service"),                                        # 5.1
    "contexts": ("ask-service",),                                                         # 5.2
    "sessions": ("ask-service",),                                                         # 5.3
    "steward_sessions": ("oversight-service",),                                           # 5.4
    "system_sessions": ("sys-*",),                                                        # 5.5
    "build_test_sessions": ("projection-builder",),                                       # 5.6
    "xregion_sessions": ("xregion-broker",),                                              # 5.7
    "state": ("query-api", "steward-query", "systems-query", "xregion-query", "llm-gateway"),  # 5.8
    "close": ("ask-service", "oversight-service", "projection-builder", "xregion-broker"),     # 5.9
    "approvals": ("oversight-service",),                                                  # 5.10
}
# 5.9: which service closes which kind of session.
KIND_CLOSED_BY = {"ask-service": "agent", "oversight-service": "steward", "projection-builder": "build_test",
                  "xregion-broker": "xregion"}
CLOSE_REASONS = ("answer_filed", "work_done", "turn_failed", "cancelled")

# tokens.md, 3.2: the audience of each kind of session token. Every slot shares the session
# audience graph-slot (session-service.md 5.12: the former name is never written again).
AUD_AGENT = ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"]
AUD_BUILD_TEST = ["graph-slot"]
AUD_XREGION = ["xregion-query", "graph-slot", "audit-service"]

BUILD_TEST_SUB = "service:projection-builder"
BUILD_TEST_PURPOSE = "build_verification"
XREGION_PURPOSE = "cross_region_aggregate"
SWEEP_EVERY_SECONDS = 60
SWEEP_GIVE_UP = datetime.timedelta(minutes=30)  # branch 37: see sweep_expired
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0
CLOCK_LEEWAY_SECONDS = 5

NOT_ENTITLED_MESSAGE = "You are not entitled to this working context with this agent."
POLICY_DENIED_MESSAGE = "The access policy does not allow this session."
NOT_FOUND_MESSAGE = "Nothing was found at this address."
BUDGET_MESSAGE = "The cross-region questions of today are used up. Try again tomorrow."

_RUN = re.compile(r"^run_[0-9a-f]{32}$")
_CNV = re.compile(r"^cnv_[0-9a-f]{32}$")
_TRN = re.compile(r"^trn_[0-9a-f]{32}$")
_QH = re.compile(r"^[A-Za-z0-9_-]{43}$")
_SCOPE_ID = re.compile(r"^(eu|us)-[a-z0-9_]{1,40}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@dataclass
class Runtime:
    """What the routes work with. One per application."""

    settings: Settings
    policy: Policy
    store: object  # app.store.PgStore, or the unit tests' stand-in
    audit: AuditClient
    opa: PolicyEngine
    keycloak: KeycloakVerifier
    keyset: KeySet | None = None
    released: bool = False  # True once release.loaded is in the audit trail
    release_path: str = release_module.RELEASE_PATH
    tasks: list = field(default_factory=list)
    http: httpx.AsyncClient | None = None  # for the ready check of audit-service


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


# ------------------------------------------------------------------ request bodies


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SessionBody(Strict):
    context_id: str
    agent: str
    time_pair: dict
    conversation_id: str | None
    turn_id: str | None
    run_id: str | None
    question_hash: str | None


class BuildTestBody(Strict):
    projection: str
    wall_scope: str
    time_pair: dict


class XregionBody(Strict):
    context_id: str
    agent: str


class CloseBody(Strict):
    reason: str


def check_time_pair(tp: object, now: datetime.datetime) -> dict:
    """{"mode": "latest"} or {"mode": "fixed", "as_of": <date>, "known_at": <timestamp>}, with
    known_at not in the future and as_of not after the date of known_at (5.3)."""
    if tp == {"mode": "latest"}:
        return {"mode": "latest"}
    if not isinstance(tp, dict) or set(tp) != {"mode", "as_of", "known_at"} or tp["mode"] != "fixed":
        raise invalid()
    as_of, known_at = tp["as_of"], tp["known_at"]
    if not (isinstance(as_of, str) and _DATE.fullmatch(as_of) and isinstance(known_at, str)
            and _TIMESTAMP.fullmatch(known_at)):
        raise invalid()
    try:
        as_of_date = datetime.date.fromisoformat(as_of)
        known = datetime.datetime.strptime(known_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        raise invalid() from None
    if known > now + datetime.timedelta(seconds=CLOCK_LEEWAY_SECONDS) or as_of_date > known.date():
        raise invalid()
    return {"mode": "fixed", "as_of": as_of, "known_at": known_at}


def check_run_ids(body: SessionBody) -> None:
    """The run id, conversation id, turn id and question hash are all given (a turn) or all
    null (a session that carries no question). A turn never goes without its run id."""
    values = (body.run_id, body.conversation_id, body.turn_id, body.question_hash)
    if all(value is None for value in values):
        return
    if any(value is None for value in values):
        raise invalid()
    if not (_RUN.fullmatch(body.run_id) and _CNV.fullmatch(body.conversation_id)
            and _TRN.fullmatch(body.turn_id) and _QH.fullmatch(body.question_hash)):
        raise invalid()


# ------------------------------------------------------------------ entitlements (the service's own check)


def entitled(policy: Policy, ent: Entitlements, scope: WallScope | None, agent: str) -> bool:
    """Steps 2 and 3 of 5.3 (rules 1 and 2 of tokens.md, 3.2), written here and again,
    separately, in opa's rules: the scope is one registered scope of this cell and not the
    all-walls scope; its region is held; every wall of it is held (a wall counts only if this
    cell registers it); one of the person's roles may use the agent; the agent has a
    standing build for the scope."""
    if scope is None or scope.all_walls or scope.cell != policy.cell:
        return False
    if scope.region not in ent.regions:
        return False
    held = set(ent.walls) & policy.registered_walls(scope.cell)
    if not set(scope.walls) <= held:
        return False
    return agent in policy.agents_of_roles(ent.roles) and policy.has_standing_build(agent, scope)


def contexts_for(policy: Policy, ent: Entitlements, cell: str) -> list[dict]:
    """The working contexts of 5.2 in one cell, from the token's entitlements and the policy
    data only."""
    allowed = policy.agents_of_roles(ent.roles)
    held = set(ent.walls) & policy.registered_walls(cell)
    items = []
    for scope in sorted(policy.scopes_of(cell), key=lambda s: s.id):
        if scope.all_walls or scope.region not in ent.regions or not set(scope.walls) <= held:
            continue
        agents = [agent for agent in allowed if policy.has_standing_build(agent, scope)]
        if agents:
            items.append({"scope": scope, "agents": agents})
    return items


# ------------------------------------------------------------------ audit helpers


def _safe_scope(value: object) -> str | None:
    return value if isinstance(value, str) and _SCOPE_ID.fullmatch(value) else None


def _safe_agent(value: object) -> str | None:
    return value if value in AGENTS else None


async def refused(rt: Runtime, error: IfpError, *, actor: str, kind: str, wall_scope: object, agent: object,
                  decision: Decision | None = None) -> IfpError:
    """Audit a refused session (session.refused, best effort) and return the error with the
    event's id. The refusal is returned even if the event cannot be written (5.3)."""
    reasons = decision.deny if decision is not None and decision.deny else [error.code]
    try:
        error.audit_ref = await rt.audit.event(
            "session.refused", outcome="refused", reason_code=error.code,
            ids={"actor": actor, "wall_scope": _safe_scope(wall_scope),
                 "decision_id": decision.decision_id if decision else None},
            fields={"kind": kind, "agent": _safe_agent(agent), "policy_reasons": reasons},
        )
    except IfpError:
        log_event("refusal_not_audited", "warning", kind=kind, code=error.code)
    log_event("session_refused", "info", kind=kind, code=error.code)
    return error


def _when(seconds: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(seconds, tz=datetime.timezone.utc)


async def issue(rt: Runtime, request: Request, *, caller: Caller, claims: dict, opa_input: dict, actor: str,
                time_mode: str, budget: tuple[int, datetime.datetime] | None = None,
                approval_id: str | None = None) -> dict:
    """Steps 5 to 7 of 5.3 for every kind: ask opa, write the row and session.opened in one
    transaction, return the signed token. `claims` are the token's claims without sid, pdi and
    times; they are filled here."""
    kind, scope_id, agent = claims["kind"], claims["wall_scope"], claims["agent"]
    try:
        decision = await rt.opa.decide(opa_input)
    except IfpError as error:
        raise await refused(rt, error, actor=actor, kind=kind, wall_scope=scope_id, agent=agent)
    if not decision.allow:
        error = IfpError(403, "policy_denied", POLICY_DENIED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind=kind, wall_scope=scope_id, agent=agent, decision=decision)

    sid = ids.new_id("ses")
    iat = int(clock.now().timestamp())
    ttl = rt.settings.build_test_ttl_seconds if kind == "build_test" else rt.settings.session_ttl_seconds
    exp = iat + ttl
    if claims["flags"]["all_walls_exp"] is not None:
        exp = min(exp, claims["flags"]["all_walls_exp"])
    full = dict(claims, sid=sid, pdi=decision.decision_id, iat=iat, nbf=iat, exp=exp)
    token = sign_session_token(full, scopes=rt.policy.scopes)
    issued_at, expires_at = _when(iat), _when(exp)
    row = {
        "sid": sid, "kind": kind, "sub": claims["sub"], "agent": agent, "projection": claims["projection"],
        "contract": claims["contract"], "holder": claims["holder"], "wall_scope": scope_id,
        "all_walls": claims["all_walls"], "purpose": claims["purpose"], "run_id": claims["run"],
        "conversation_id": claims["cnv"], "turn_id": claims["trn"], "approval_id": approval_id,
        "policy_decision_id": decision.decision_id, "issued_at": issued_at, "expires_at": expires_at,
    }

    async def write_event() -> str:
        return await rt.audit.event(
            "session.opened",
            ids={"session_id": sid, "actor": actor, "wall_scope": scope_id, "run_id": claims["run"],
                 "turn_id": claims["trn"], "conversation_id": claims["cnv"], "decision_id": decision.decision_id},
            fields={"kind": kind, "agent": agent, "contract": claims["contract"], "purpose": claims["purpose"],
                    "holder": claims["holder"], "time_mode": time_mode, "all_walls": claims["all_walls"],
                    "all_walls_basis": claims["flags"]["all_walls_basis"], "approval_id": approval_id,
                    "expires_at": clock.ts(expires_at), "asked_by": caller.identity},
        )

    try:
        audit_ref = await rt.store.open_session(row, write_event, budget=budget)
    except BudgetExhausted:
        error = IfpError(429, "xregion_budget_exhausted", BUDGET_MESSAGE)
        raise await refused(rt, error, actor=actor, kind=kind, wall_scope=scope_id, agent=agent,
                            decision=decision) from None
    log_event("session_opened", ids={"session_id": sid, "run_id": claims["run"], "decision_id": decision.decision_id},
              kind=kind, wall_scope=scope_id, agent=agent, asked_by=caller.identity)
    return {
        "session_token": token,
        "session": {
            "sid": sid, "kind": kind, "sub": claims["sub"], "agent": agent, "projection": claims["projection"],
            "contract": claims["contract"], "holder": claims["holder"], "wall_scope": scope_id,
            "walls": claims["walls"], "all_walls": claims["all_walls"],
            "region": claims["region"], "purpose": claims["purpose"], "run_id": claims["run"],
            "conversation_id": claims["cnv"], "turn_id": claims["trn"], "time_pair": claims["tp"],
            "issued_at": clock.ts(issued_at), "expires_at": clock.ts(expires_at),
            "policy_decision_id": decision.decision_id,
        },
        "audit_ref": audit_ref,
    }


def no_flags(**changes) -> dict:
    flags = {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
             "approval_id": None, "all_walls_exp": None}
    flags.update(changes)
    return flags


# ------------------------------------------------------------------ the routes

v1 = APIRouter(prefix="/v1")


@v1.get("/keycloak/jwks")
async def keycloak_jwks(request: Request, caller: Caller = Depends(require_caller(*CALLERS["jwks"]))):
    """5.1: Keycloak's JWKS, unchanged, for the two services that have no network to Keycloak."""
    document = await runtime_of(request).keycloak.jwks()
    return JSONResponse(document, headers={"Cache-Control": "max-age=600"})


@v1.get("/contexts")
async def contexts(request: Request, caller: Caller = Depends(require_caller(*CALLERS["contexts"])),
                   person: KeycloakClaims = Depends(require_person())) -> dict:
    """5.2: the working contexts of the person in this cell. opa is not asked: nothing is
    granted here. No audit event."""
    if request.query_params:
        raise invalid()
    rt = runtime_of(request)
    policy = rt.policy
    ent = entitlements_from_claims(person)
    here = contexts_for(policy, ent, policy.cell)
    other = [cell for cell in CELLS if cell != policy.cell]
    return {
        "person": {
            "sub": person.sub, "preferred_username": person.preferred_username, "name": person.name,
            "roles": ent.roles, "regions": ent.regions,
            "steward": policy.role_flag(ent.roles, "steward"), "oversight": policy.role_flag(ent.roles, "oversight"),
            "all_walls": policy.role_flag(ent.roles, "all_walls"), "auth_time": person.auth_time,
        },
        "items": [{
            "context_id": item["scope"].id, "label": item["scope"].label, "region": item["scope"].region,
            "walls": sorted(item["scope"].walls), "walled": bool(item["scope"].walls), "agents": item["agents"],
            "default_agent": item["agents"][0],
        } for item in here],
        "other_cell_contexts": [{
            "cell": cell, "context_id": item["scope"].id, "label": item["scope"].label,
            "region": item["scope"].region,
        } for cell in other for item in contexts_for(policy, ent, cell)],
        "next_cursor": None,
    }


@v1.post("/sessions", status_code=201)
async def open_session(body: SessionBody, request: Request,
                       caller: Caller = Depends(require_caller(*CALLERS["sessions"])),
                       person: KeycloakClaims = Depends(require_person())) -> dict:
    """5.3: a session for one agent run, bound to ONE wall scope."""
    rt = runtime_of(request)
    policy, settings = rt.policy, rt.settings
    now = clock.now()
    if body.agent not in AGENTS:
        raise invalid()
    tp = check_time_pair(body.time_pair, now)
    check_run_ids(body)
    actor = f"person:{person.sub}"
    ent = entitlements_from_claims(person)

    # Steps 2 and 3: the service's own check. opa is not needed to refuse.
    scope = policy.scope(body.context_id)
    contract: Contract | None = policy.agent_contract(body.agent)
    if not entitled(policy, ent, scope, body.agent) or contract is None:
        error = IfpError(403, "not_entitled", NOT_ENTITLED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind="agent", wall_scope=body.context_id, agent=body.agent)

    # Step 4: everything else is derived, never taken from the request.
    claims = {
        "region": settings.ifp_region, "aud": list(AUD_AGENT), "kind": "agent", "sub": actor, "sub_type": "person",
        "roles": ent.roles, "agent": body.agent, "projection": contract.projection, "contract": contract.contract,
        "holder": f"agent-{body.agent}-{scope.slug}", "wall_scope": scope.id, "walls": scope.token_walls(),
        "all_walls": False, "purpose": contract.purpose, "run": body.run_id, "cnv": body.conversation_id,
        "trn": body.turn_id, "qh": body.question_hash, "tp": tp, "flags": no_flags(),
    }
    opa_input = session_input(
        cell=policy.cell, region=settings.ifp_region, caller=caller.identity, kind="agent", subject_type="person",
        subject_id=person.sub, auth_time=person.auth_time, entitlements=ent.as_dict(), wall_scope=scope.id,
        agent=body.agent, contract=contract.contract, purpose=contract.purpose)
    return await issue(rt, request, caller=caller, claims=claims, opa_input=opa_input, actor=actor,
                       time_mode=tp["mode"])


@v1.post("/build-test-sessions", status_code=201)
async def open_build_test_session(body: BuildTestBody, request: Request,
                                  caller: Caller = Depends(require_caller(*CALLERS["build_test_sessions"]))) -> dict:
    """5.6: a session for the builder's publish tests. Assertion only; no person."""
    rt = runtime_of(request)
    policy, settings = rt.policy, rt.settings
    tp = check_time_pair(body.time_pair, clock.now())
    scope = policy.scope(body.wall_scope)
    contract = policy.projection_contract(body.projection)
    if scope is None or scope.all_walls or contract is None:
        raise invalid()
    claims = {
        "region": settings.ifp_region, "aud": list(AUD_BUILD_TEST), "kind": "build_test", "sub": BUILD_TEST_SUB,
        "sub_type": "service", "roles": [], "agent": None, "projection": body.projection,
        "contract": contract.contract, "holder": None, "wall_scope": scope.id, "walls": scope.token_walls(),
        "all_walls": False, "purpose": BUILD_TEST_PURPOSE, "run": None, "cnv": None, "trn": None, "qh": None,
        "tp": tp, "flags": no_flags(),
    }
    opa_input = session_input(
        cell=policy.cell, region=settings.ifp_region, caller=caller.identity, kind="build_test",
        subject_type="service", subject_id="projection-builder", auth_time=None,
        entitlements={}, wall_scope=scope.id, agent=None, contract=contract.contract, purpose=BUILD_TEST_PURPOSE)
    return await issue(rt, request, caller=caller, claims=claims, opa_input=opa_input, actor=BUILD_TEST_SUB,
                       time_mode=tp["mode"])


def _portal_clients() -> list[str]:
    return [f"ifp-portal-{cell}" for cell in CELLS]


@v1.post("/xregion-sessions", status_code=201)
async def open_xregion_session(body: XregionBody, request: Request,
                               caller: Caller = Depends(require_caller(*CALLERS["xregion_sessions"])),
                               person: KeycloakClaims = Depends(require_person(allowed_azp=_portal_clients()))
                               ) -> dict:
    """5.7: an aggregate-only session for a question asked in the other cell. The token was
    exchanged by the other cell's portal for THIS cell's audience."""
    rt = runtime_of(request)
    policy, settings = rt.policy, rt.settings
    if body.agent not in AGENTS:
        raise invalid()
    actor = f"person:{person.sub}"
    ent = entitlements_from_claims(person)
    scope = policy.scope(body.context_id)
    contract = policy.agent_contract(body.agent)
    if not entitled(policy, ent, scope, body.agent) or contract is None:
        error = IfpError(403, "not_entitled", NOT_ENTITLED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind="xregion", wall_scope=body.context_id, agent=body.agent)
    tp = {"mode": "latest"}
    claims = {
        "region": settings.ifp_region, "aud": list(AUD_XREGION), "kind": "xregion", "sub": actor,
        "sub_type": "person", "roles": ent.roles, "agent": body.agent, "projection": contract.projection,
        "contract": contract.contract, "holder": None, "wall_scope": scope.id, "walls": scope.token_walls(),
        "all_walls": False, "purpose": XREGION_PURPOSE, "run": None, "cnv": None, "trn": None, "qh": None,
        "tp": tp, "flags": no_flags(aggregate_only=True),
    }
    opa_input = session_input(
        cell=policy.cell, region=settings.ifp_region, caller=caller.identity, kind="xregion", subject_type="person",
        subject_id=person.sub, auth_time=person.auth_time, entitlements=ent.as_dict(), wall_scope=scope.id,
        agent=body.agent, contract=contract.contract, purpose=XREGION_PURPOSE, aggregate_only=True)
    now = clock.now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return await issue(rt, request, caller=caller, claims=claims, opa_input=opa_input, actor=actor,
                       time_mode="latest", budget=(policy.xregion_per_day(), day_start))


def _state_body(row: dict, now: datetime.datetime) -> dict:
    return {
        "sid": row["sid"],
        "open": row["closed_at"] is None and row["expires_at"] > now,
        "expires_at": clock.ts(row["expires_at"]),
        "closed_at": clock.ts(row["closed_at"]) if row["closed_at"] is not None else None,
        "close_reason": row["close_reason"],
    }


@v1.get("/sessions/{sid}/state")
async def session_state(sid: str, request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["state"]))) -> dict:
    """5.8: is this session still open? Never cached by the caller. No audit event."""
    if request.query_params:
        raise invalid()
    if not ids.is_id(sid, "ses"):
        raise not_found()
    row = await runtime_of(request).store.state(sid)
    if row is None:
        raise not_found()
    return _state_body(row, clock.now())


async def audit_close(rt: Runtime, sid: str, closed_by: str, reason: str) -> str | None:
    """session.closed for the first close of a session. A close is never held back by the audit
    service: if the event cannot be written, the log says close_not_audited and None comes back."""
    try:
        return await rt.audit.event("session.closed", outcome="ok", reason_code=reason,
                                    ids={"session_id": sid}, fields={"closed_by": closed_by})
    except IfpError:
        log_event("close_not_audited", "error", ids={"session_id": sid}, reason=reason, closed_by=closed_by)
        return None


@v1.post("/sessions/{sid}/close")
async def close_session(sid: str, body: CloseBody, request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["close"]))) -> dict:
    """5.9: the holder's service closes a session. Assertion only."""
    rt = runtime_of(request)
    if body.reason not in CLOSE_REASONS:
        raise invalid()
    if not ids.is_id(sid, "ses"):
        raise not_found()
    now = clock.now()
    result = await rt.store.close(sid, body.reason, now, KIND_CLOSED_BY[caller.identity])
    if result is None:
        raise not_found()  # no such session, or one this caller may not close
    row, first = result
    audit_ref = await audit_close(rt, sid, caller.identity, row["close_reason"]) if first else None
    if first:
        log_event("session_closed", ids={"session_id": sid}, reason=row["close_reason"], closed_by=caller.identity)
    return dict(_state_body(row, now), audit_ref=audit_ref)


async def sweep_expired(rt: Runtime) -> int:
    """Close the open sessions past expires_at (reason expired) and write session.closed for
    each, closed_by session-service. Returns how many were closed. A session is closed only once
    its event is stored: while audit-service cannot be reached (on a second start this service
    is up before it) the expired sessions stay open for the next round, so no session.opened is
    left without its close in the trail (branch 37)."""
    async def audited(row: dict) -> bool:
        if await audit_close(rt, row["sid"], "session-service", "expired") is not None:
            return True
        # The close may be in the trail already: a sweep stopped between its event and its commit
        # (seen on the clean run when the platform was stopped) is answered 409 pair_already_closed
        # ever after, which the audit client reports as unavailable. Past SWEEP_GIVE_UP the
        # session is closed without a new event, and the log says so.
        if clock.now() - row["expires_at"] > SWEEP_GIVE_UP:
            log_event("close_given_up", "warning", ids={"session_id": row["sid"]}, reason="expired")
            return True
        return False

    closed = await rt.store.close_expired(clock.now(), audit=audited)
    if closed:
        log_event("sessions_expired", count=len(closed))
    return len(closed)


async def sweeper(rt: Runtime, sleep=asyncio.sleep) -> None:
    while True:
        try:
            await sweep_expired(rt)
        except IfpError:
            pass  # the database is away; the next round tries again
        except Exception as exc:  # never let the sweep die
            log_event("sweep_failed", "error", exception=type(exc).__name__)
        await sleep(SWEEP_EVERY_SECONDS)


# ---- 5.5 system sessions (branch 33); 5.4 and 5.10 are app/approvals.py (branch 31)


@v1.post("/system-sessions", status_code=201)
async def system_sessions(request: Request, caller: Caller = Depends(require_caller(*CALLERS["system_sessions"]))):
    """5.5: a session for a registered system, always the "no wall" scope (app/systems.py)."""
    return await open_system_session(runtime_of(request), request, caller)


# ------------------------------------------------------------------ release.loaded, the application


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """Write release.loaded (section 6), retried in the background until audit-service takes it."""
    pause = RELEASE_RETRY_FIRST_SECONDS
    document = release_module.load_release(rt.release_path)
    while True:
        try:
            audit_ref = await rt.audit.release_loaded(document)
            rt.released = True
            log_event("release_recorded", audit_ref=audit_ref, release=document["release"])
            return
        except IfpError:
            log_event("release_not_recorded", "warning", retry_in=pause)
        await sleep(pause)
        pause = min(pause * 2, RELEASE_RETRY_MAX_SECONDS)


def create_session_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    async def db() -> bool:
        return await rt.store.ping()

    async def keys() -> bool:
        keyset = rt.keyset
        return keyset is not None and keyset.find(f"{rt.settings.ifp_cell}.session-service.session") is not None

    async def identity() -> bool:
        return await rt.keycloak.ready()

    async def policy() -> bool:
        return await rt.opa.ready()

    async def audit() -> bool:
        client = rt.http
        if client is None:
            return False
        try:
            return (await client.get(rt.settings.audit_url + "/healthz")).status_code == 200
        except httpx.HTTPError:
            return False

    app = create_app(rt.settings, ready_checks={"db": db, "keys": keys, "identity": identity, "policy": policy,
                                                "audit": audit})
    app.state.runtime = rt
    app.state.audit = rt.audit  # the shared dependencies audit a refused credential with it
    app.state.keycloak = rt.keycloak
    if rt.keyset is not None:
        app.state.keyset = rt.keyset
    app.include_router(v1)
    from app import approvals  # 5.4 and 5.10 (branch 31); imported here: it imports this module

    app.include_router(approvals.router)

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        if rt.http is None:
            rt.http = httpx.AsyncClient(timeout=3.0, follow_redirects=False, trust_env=False)
        if start_tasks:
            rt.tasks.append(asyncio.create_task(record_release(rt)))
            rt.tasks.append(asyncio.create_task(sweeper(rt)))
        try:
            async with inner(application):
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            rt.tasks.clear()
            await rt.audit.aclose()
            await rt.opa.aclose()
            await rt.http.aclose()
            rt.http = None
            close = getattr(rt.store, "aclose", None)
            if close is not None:
                await close()

    app.router.lifespan_context = lifespan
    return app
