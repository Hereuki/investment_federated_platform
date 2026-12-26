"""Steward sessions (5.4) and two-person approvals (5.10) of session-service
(docs/contracts/api/session-service.md; tokens.md, sections 3 and 5).

    POST /v1/steward-sessions                          a steward session: <cell>-public, or all walls
    POST /v1/approvals                                 request an action (the first person)
    GET  /v1/approvals, GET /v1/approvals/{id}         list and read (an officer: all; a steward: own)
    POST /v1/approvals/{id}/decision                   approve or reject (the second person)
    POST /v1/approvals/{id}/cancel                     the requester withdraws; revokes its sessions
    POST /v1/approvals/{id}/token                      the one-use approval token (restrictions, erasure)

Every path is for oversight-service only, with the acting person's own Keycloak token. Who may
act is read from that token and from nothing else: the roles of tokens.md, 5.1, this cell's
region, and a sign-in no older than APPROVAL_MAX_AUTH_AGE_SECONDS. Every refusal of a rule is
audited as approval.refused; every change of a record is committed together with its event.

The routes are mounted by app.api.create_session_app.
"""

from __future__ import annotations

import datetime
import re

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ifp_common import clock, ids
from ifp_common.assertion import Caller, require_caller
from ifp_common.errors import IfpError
from ifp_common.keycloak import FRESH_SIGN_IN_MESSAGE, Entitlements, KeycloakClaims, entitlements_from_claims, \
    require_person
from ifp_common.logging import log_event
from ifp_common.session import APPROVAL_AUDIENCE_OF_KIND, APPROVAL_REASON_CODES, sign_approval_token

from app.api import CALLERS, NOT_ENTITLED_MESSAGE, Runtime, audit_close, invalid, issue, no_flags, not_found, \
    refused, runtime_of
from app.opa import session_input

KINDS = ("all_walls_session", "restriction_add", "restriction_remove", "erasure")
STATUSES = ("pending", "approved", "rejected", "cancelled", "expired", "used")
# tokens.md, 5.1: who may request each kind; every kind is approved by a compliance officer.
REQUESTER_ROLE = {"all_walls_session": "data-steward", "restriction_add": "compliance-officer",
                  "restriction_remove": "compliance-officer", "erasure": "compliance-officer"}
APPROVER_ROLE = "compliance-officer"
STEWARD_ROLES = ("data-steward", "compliance-officer")
MAX_ENTITIES = 50
DEFAULT_LIMIT, MAX_LIMIT = 50, 200

# tokens.md, 3.2: the audience of a steward session token.
# tokens.md 3.5, kind steward: the Ontop endpoints until branch 54 and the Neo4j steward instances
# (from branch 46; their supervisors require these audiences).
AUD_STEWARD = ["steward-query", "ontop-steward", "neo4j-steward", "catalog-api", "audit-service"]
AUD_ALL_WALLS = ["ontop-steward-allwalls", "neo4j-steward-allwalls"]
STEWARD_CONTRACT = "steward"

_ENTITY_CLASS = re.compile(r"^[a-z][a-z0-9]{0,31}:[A-Za-z][A-Za-z0-9_]{0,127}$")
_BUSINESS_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+=,#-]{0,199}$")
_SUBJECT = re.compile(r"^(person|system):[A-Za-z0-9_.:@+=,#-]{1,180}$"
                      r"|^data_subject:[A-Za-z][A-Za-z0-9_]{0,60}/[A-Za-z0-9_.:@+=,#-]{1,120}$")
_CURSOR = re.compile(r"^[0-9]{1,6}$")

ROLE_MESSAGE = "Your role does not allow this action in this cell."
SAME_PERSON_MESSAGE = "A second person must decide; you cannot decide your own request."
NOT_PENDING_MESSAGE = "This request is no longer waiting for a decision."
EXPIRED_MESSAGE = "This request has passed its time limit. Make a new request."
NO_TOKEN_MESSAGE = "This kind of approval is not carried out with an approval token."
USED_MESSAGE = "This approval has been used already. Make a new request."
NOT_APPROVED_MESSAGE = "This request has not been approved."
ALL_WALLS_MESSAGE = "No approved all-walls window of yours is valid now. Ask a compliance officer to approve one."

router = APIRouter(prefix="/v1")
APPROVALS = require_caller(*CALLERS["approvals"])
STEWARD_SESSIONS = require_caller(*CALLERS["steward_sessions"])
PERSON = require_person()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StewardSessionBody(Strict):
    all_walls: bool
    approval_id: str | None


class ApprovalBody(Strict):
    kind: str
    target: dict
    reason_code: str


class DecisionBody(Strict):
    decision: str


# ------------------------------------------------------------------ small rules


def _ts(value: datetime.datetime | None) -> str | None:
    return clock.ts(value) if value is not None else None


def _when(seconds: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(seconds, tz=datetime.timezone.utc)


def record(row: dict) -> dict:
    """The record of tokens.md, 5.2, as the API answers it."""
    return {
        "approval_id": row["approval_id"], "kind": row["kind"], "cell": row["cell"], "status": row["status"],
        "requested_by": row["requested_by"], "requested_at": _ts(row["requested_at"]),
        "request_auth_time": _ts(row["request_auth_time"]), "target": row["target"],
        "reason_code": row["reason_code"], "decided_by": row["decided_by"], "decided_at": _ts(row["decided_at"]),
        "decision_auth_time": _ts(row["decision_auth_time"]), "valid_until": _ts(row["valid_until"]),
        "used_at": _ts(row["used_at"]),
    }


def check_target(kind: str, target: dict) -> dict:
    """The shape of `target` for each kind (tokens.md, 5.2); content-free ids only."""
    if kind == "all_walls_session":
        if target != {}:
            raise invalid()
        return {}
    if kind == "restriction_add":
        entities = target.get("entities") if set(target) == {"entities"} else None
        if not isinstance(entities, list) or not 1 <= len(entities) <= MAX_ENTITIES:
            raise invalid()
        out, seen = [], set()
        for entity in entities:
            if not isinstance(entity, dict) or set(entity) != {"class", "id"}:
                raise invalid()
            klass, entity_id = entity["class"], entity["id"]
            if not (isinstance(klass, str) and _ENTITY_CLASS.fullmatch(klass)
                    and isinstance(entity_id, str) and _BUSINESS_ID.fullmatch(entity_id)):
                raise invalid()
            if (klass, entity_id) not in seen:
                seen.add((klass, entity_id))
                out.append({"class": klass, "id": entity_id})
        return {"entities": out}
    if kind == "restriction_remove":
        value = target.get("restriction_id") if set(target) == {"restriction_id"} else None
        if not (isinstance(value, str) and ids.is_id(value, "rst")):
            raise invalid()
        return {"restriction_id": value}
    if kind == "erasure":
        value = target.get("subject_id") if set(target) == {"subject_id"} else None
        if not (isinstance(value, str) and _SUBJECT.fullmatch(value)):
            raise invalid()
        return {"subject_id": value}
    raise invalid()


def target_count(kind: str, target: dict) -> int:
    """approval.requested carries the target as a count only (section 6)."""
    if kind == "all_walls_session":
        return 0
    if kind == "restriction_add":
        return len(target["entities"])
    return 1


def holds_role(rt: Runtime, ent: Entitlements, role: str) -> bool:
    """The role of tokens.md 5.1 and this cell's region, both from the person's own token."""
    return role in ent.roles and rt.settings.ifp_region in ent.regions


def is_fresh(rt: Runtime, person: KeycloakClaims, now: datetime.datetime, max_age: int | None = None) -> bool:
    limit = rt.settings.approval_max_auth_age_seconds if max_age is None else max_age
    auth_time = person.auth_time
    seconds = int(now.timestamp())
    return auth_time is not None and auth_time <= seconds + 5 and seconds - auth_time <= limit


def is_officer(rt: Runtime, ent: Entitlements) -> bool:
    return holds_role(rt, ent, APPROVER_ROLE)


async def approval_refused(rt: Runtime, error: IfpError, *, actor: str, approval_id: str | None,
                           kind: object) -> IfpError:
    """approval.refused for a rule of 5.10 that failed (best effort: the refusal is returned even
    when the event cannot be written, with audit_ref null)."""
    try:
        error.audit_ref = await rt.audit.event(
            "approval.refused", outcome="refused", reason_code=error.code, ids={"actor": actor},
            fields={"approval_id": approval_id, "kind": kind if kind in KINDS else None})
    except IfpError:
        log_event("refusal_not_audited", "warning", code=error.code)
    log_event("approval_refused", "info", code=error.code, kind=kind if kind in KINDS else None)
    return error


def decided_event(rt: Runtime, *, actor: str, row: dict, step: str, decision: str):
    async def write() -> str:
        return await rt.audit.event(
            "approval.decided", ids={"actor": actor},
            fields={"approval_id": row["approval_id"], "kind": row["kind"], "step": step, "decision": decision})
    return write


async def expire_if_old(rt: Runtime, tx, now: datetime.datetime, *, field: str, seconds: int) -> bool:
    """A pending record older than APPROVAL_PENDING_SECONDS, or an approved one past valid_until,
    becomes expired, audited as approval.decided with decision expired (actor: the requester).
    True when it expired now."""
    row = tx.row
    if field == "requested_at":
        too_old = now - row["requested_at"] > datetime.timedelta(seconds=seconds)
    else:
        too_old = row["valid_until"] is not None and now > row["valid_until"]
    if not too_old:
        return False
    await tx.update(status="expired")
    await decided_event(rt, actor="person:" + row["requested_by"], row=tx.row, step="decided", decision="expired")()
    log_event("approval_expired", ids={}, kind=row["kind"])
    return True


# ------------------------------------------------------------------ 5.4 steward sessions


@router.post("/steward-sessions", status_code=201)
async def open_steward_session(body: StewardSessionBody, request: Request,
                               caller: Caller = Depends(STEWARD_SESSIONS),
                               person: KeycloakClaims = Depends(PERSON)) -> dict:
    """5.4: a session for the steward route. Not all walls: the cell's public scope. All walls:
    a compliance officer alone (within 1800 s of the sign-in), or a data steward with an approved
    all_walls_session record of their own."""
    rt = runtime_of(request)
    policy, settings = rt.policy, rt.settings
    now = clock.now()
    actor = f"person:{person.sub}"
    ent = entitlements_from_claims(person)
    cell = policy.cell
    asked_scope = f"{cell}-all" if body.all_walls else f"{cell}-public"
    if body.approval_id is not None and not ids.is_id(body.approval_id, "apr"):
        raise invalid()
    steward = policy.role_flag(ent.roles, "steward") and settings.ifp_region in ent.regions
    if not steward:
        error = IfpError(403, "not_entitled", NOT_ENTITLED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind="steward", wall_scope=asked_scope, agent=None)
    oversight = policy.role_flag(ent.roles, "oversight")
    officer = policy.role_flag(ent.roles, "all_walls")
    basis, approval_id, all_walls_exp, approval_input = None, None, None, None
    if body.all_walls:
        if officer and body.approval_id is None:
            # A compliance officer's lone window: the ALL_WALLS_WINDOW_SECONDS after the sign-in.
            if not is_fresh(rt, person, now, settings.all_walls_window_seconds):
                error = IfpError(403, "fresh_sign_in_required", FRESH_SIGN_IN_MESSAGE)
                raise await refused(rt, error, actor=actor, kind="steward", wall_scope=asked_scope, agent=None)
            basis, all_walls_exp = "compliance_role", person.auth_time + settings.all_walls_window_seconds
        else:
            row = await rt.store.approval(body.approval_id) if body.approval_id is not None else None
            valid = (row is not None and row["kind"] == "all_walls_session" and row["status"] == "approved"
                     and row["cell"] == cell and row["requested_by"] == person.sub
                     and row["decided_by"] not in (None, person.sub)
                     and row["valid_until"] is not None and row["valid_until"] > now)
            if not valid:
                error = IfpError(403, "all_walls_not_approved", ALL_WALLS_MESSAGE)
                raise await refused(rt, error, actor=actor, kind="steward", wall_scope=asked_scope, agent=None)
            basis, approval_id = "approval", row["approval_id"]
            all_walls_exp = int(row["valid_until"].timestamp())
            approval_input = {"approval_id": row["approval_id"], "kind": row["kind"], "status": row["status"],
                              "requested_by": row["requested_by"], "decided_by": row["decided_by"],
                              "valid_until": clock.ts(row["valid_until"])}
    scope = policy.scope(asked_scope)
    if scope is None:
        raise invalid()
    # policy/purposes.yaml: compliance_oversight is the compliance officer's, stewardship the steward's.
    purpose = "compliance_oversight" if "compliance-officer" in ent.roles else "stewardship"
    aud = list(AUD_STEWARD) + (list(AUD_ALL_WALLS) if body.all_walls else [])
    claims = {
        "region": settings.ifp_region, "aud": aud, "kind": "steward", "sub": actor, "sub_type": "person",
        "roles": ent.roles, "agent": None, "projection": None, "contract": STEWARD_CONTRACT, "holder": None,
        "wall_scope": scope.id, "walls": scope.token_walls(), "all_walls": bool(body.all_walls), "purpose": purpose,
        "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": no_flags(steward=True, oversight=oversight, all_walls_basis=basis, approval_id=approval_id,
                          all_walls_exp=all_walls_exp),
    }
    opa_input = session_input(
        cell=cell, region=settings.ifp_region, caller=caller.identity, kind="steward", subject_type="person",
        subject_id=person.sub, auth_time=person.auth_time, entitlements=ent.as_dict(), wall_scope=scope.id,
        agent=None, contract=STEWARD_CONTRACT, purpose=purpose, all_walls=bool(body.all_walls),
        all_walls_basis=basis, approval=approval_input)
    if all_walls_exp is not None and all_walls_exp <= int(now.timestamp()):
        error = IfpError(403, "all_walls_not_approved", ALL_WALLS_MESSAGE)
        raise await refused(rt, error, actor=actor, kind="steward", wall_scope=asked_scope, agent=None)
    return await issue(rt, request, caller=caller, claims=claims, opa_input=opa_input, actor=actor,
                       time_mode="latest", approval_id=approval_id)


# ------------------------------------------------------------------ 5.10 approvals


@router.post("/approvals", status_code=201)
async def request_approval(body: ApprovalBody, request: Request, caller: Caller = Depends(APPROVALS),
                           person: KeycloakClaims = Depends(PERSON)) -> dict:
    """The first person asks for an action. Nothing is changed by this."""
    rt = runtime_of(request)
    now = clock.now()
    actor = f"person:{person.sub}"
    ent = entitlements_from_claims(person)
    if body.kind not in KINDS or body.reason_code not in APPROVAL_REASON_CODES:
        raise invalid()
    if not holds_role(rt, ent, REQUESTER_ROLE[body.kind]):
        raise await approval_refused(rt, IfpError(403, "not_entitled", ROLE_MESSAGE), actor=actor,
                                     approval_id=None, kind=body.kind)
    if not is_fresh(rt, person, now):
        raise await approval_refused(rt, IfpError(403, "fresh_sign_in_required", FRESH_SIGN_IN_MESSAGE),
                                     actor=actor, approval_id=None, kind=body.kind)
    target = check_target(body.kind, body.target)
    row = {
        "approval_id": ids.new_id("apr"), "kind": body.kind, "cell": rt.policy.cell, "status": "pending",
        "requested_by": person.sub, "requested_at": now, "request_auth_time": _when(person.auth_time),
        "target": target, "reason_code": body.reason_code, "decided_by": None, "decided_at": None,
        "decision_auth_time": None, "valid_until": None, "used_at": None,
    }

    async def write_event() -> str:
        return await rt.audit.event(
            "approval.requested", ids={"actor": actor},
            fields={"approval_id": row["approval_id"], "kind": body.kind, "reason_code": body.reason_code,
                    "target_count": target_count(body.kind, target)})

    await rt.store.insert_approval(row, write_event)
    log_event("approval_requested", kind=body.kind)
    return record(row)


def _visible(rt: Runtime, ent: Entitlements, person: KeycloakClaims, row: dict | None) -> bool:
    """A compliance officer sees every record of this cell; a data steward their own requests."""
    if row is None or row["cell"] != rt.policy.cell:
        return False
    return is_officer(rt, ent) or row["requested_by"] == person.sub


@router.get("/approvals")
async def list_approvals(request: Request, caller: Caller = Depends(APPROVALS),
                         person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    ent = entitlements_from_claims(person)
    params = request.query_params
    if set(params) - {"status", "kind", "limit", "cursor"} or any(len(params.getlist(n)) > 1 for n in params):
        raise invalid()
    status, kind = params.get("status"), params.get("kind")
    if (status is not None and status not in STATUSES) or (kind is not None and kind not in KINDS):
        raise invalid()
    limit_text, cursor = params.get("limit"), params.get("cursor")
    if limit_text is not None and not (limit_text.isdigit() and 1 <= int(limit_text) <= MAX_LIMIT):
        raise invalid()
    if cursor is not None and not _CURSOR.fullmatch(cursor):
        raise invalid()
    limit, offset = int(limit_text or DEFAULT_LIMIT), int(cursor or 0)
    if is_officer(rt, ent):
        requested_by = None
    elif holds_role(rt, ent, "data-steward"):
        requested_by = person.sub
    else:
        raise IfpError(403, "not_entitled", ROLE_MESSAGE)
    rows = await rt.store.approvals(cell=rt.policy.cell, status=status, kind=kind, requested_by=requested_by,
                                    limit=limit, offset=offset)
    more = len(rows) > limit
    return {"items": [record(row) for row in rows[:limit]], "next_cursor": str(offset + limit) if more else None}


@router.get("/approvals/{approval_id}")
async def read_approval(approval_id: str, request: Request, caller: Caller = Depends(APPROVALS),
                        person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    if request.query_params:
        raise invalid()
    ent = entitlements_from_claims(person)
    row = await rt.store.approval(approval_id) if ids.is_id(approval_id, "apr") else None
    if not _visible(rt, ent, person, row):
        raise not_found()
    return record(row)


@router.post("/approvals/{approval_id}/decision")
async def decide(approval_id: str, body: DecisionBody, request: Request, caller: Caller = Depends(APPROVALS),
                 person: KeycloakClaims = Depends(PERSON)) -> dict:
    """The second person decides. Checks in the order of the contract's table."""
    rt = runtime_of(request)
    settings = rt.settings
    now = clock.now()
    actor = f"person:{person.sub}"
    ent = entitlements_from_claims(person)
    if body.decision not in ("approve", "reject"):
        raise invalid()
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    expired = False
    async with rt.store.approval_tx(approval_id) as tx:
        row = tx.row
        if row is None or row["cell"] != rt.policy.cell:
            raise not_found()
        refusal = None
        if not holds_role(rt, ent, APPROVER_ROLE):
            refusal = IfpError(403, "not_entitled", ROLE_MESSAGE)
        elif row["requested_by"] == person.sub:
            refusal = IfpError(403, "same_person", SAME_PERSON_MESSAGE)
        elif not is_fresh(rt, person, now):
            refusal = IfpError(403, "fresh_sign_in_required", FRESH_SIGN_IN_MESSAGE)
        elif row["status"] != "pending":
            refusal = IfpError(409, "approval_not_pending", NOT_PENDING_MESSAGE)
        if refusal is None:
            expired = await expire_if_old(rt, tx, now, field="requested_at", seconds=settings.approval_pending_seconds)
        if refusal is None and not expired:
            approve = body.decision == "approve"
            window = settings.all_walls_window_seconds if row["kind"] == "all_walls_session" \
                else settings.approval_use_seconds
            await tx.update(status="approved" if approve else "rejected", decided_by=person.sub, decided_at=now,
                            decision_auth_time=_when(person.auth_time),
                            valid_until=now + datetime.timedelta(seconds=window) if approve else None)
            await decided_event(rt, actor=actor, row=tx.row, step="decided",
                                decision="approved" if approve else "rejected")()
            result = record(tx.row)
    if refusal is not None:
        raise await approval_refused(rt, refusal, actor=actor, approval_id=approval_id, kind=row["kind"])
    if expired:
        raise await approval_refused(rt, IfpError(410, "approval_expired", EXPIRED_MESSAGE), actor=actor,
                                     approval_id=approval_id, kind=row["kind"])
    log_event("approval_decided", kind=row["kind"], decision=body.decision)
    return result


@router.post("/approvals/{approval_id}/cancel")
async def cancel(approval_id: str, request: Request, caller: Caller = Depends(APPROVALS),
                 person: KeycloakClaims = Depends(PERSON)) -> dict:
    """The requester withdraws. Every open session issued under the approval is closed, revoked."""
    rt = runtime_of(request)
    if request.query_params or (await request.body()).strip() not in (b"", b"{}"):
        raise invalid()
    now = clock.now()
    actor = f"person:{person.sub}"
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    async with rt.store.approval_tx(approval_id) as tx:
        row = tx.row
        if row is None or row["cell"] != rt.policy.cell or row["requested_by"] != person.sub:
            raise not_found()
        refusal = None
        if row["status"] not in ("pending", "approved"):
            refusal = IfpError(409, "approval_not_pending", NOT_PENDING_MESSAGE)
        revoked: list[dict] = []
        if refusal is None:
            await tx.update(status="cancelled")
            revoked = await tx.revoke_sessions(now)
            await decided_event(rt, actor=actor, row=tx.row, step="cancelled", decision="cancelled")()
            result = record(tx.row)
    if refusal is not None:
        raise await approval_refused(rt, refusal, actor=actor, approval_id=approval_id, kind=row["kind"])
    for session in revoked:  # after the commit: a close never waits for the audit service
        await audit_close(rt, session["sid"], "session-service", "revoked")
    log_event("approval_cancelled", kind=row["kind"], sessions_revoked=len(revoked))
    return result


@router.post("/approvals/{approval_id}/token", status_code=201)
async def approval_token(approval_id: str, request: Request, caller: Caller = Depends(APPROVALS),
                         person: KeycloakClaims = Depends(PERSON)):
    """The one-use approval token (tokens.md, 5.3), to the requester or the approver. The record
    becomes used before the token is returned."""
    rt = runtime_of(request)
    if request.query_params or (await request.body()).strip() not in (b"", b"{}"):
        raise invalid()
    now = clock.now()
    actor = f"person:{person.sub}"
    if not ids.is_id(approval_id, "apr"):
        raise not_found()
    expired = False
    async with rt.store.approval_tx(approval_id) as tx:
        row = tx.row
        if row is None or row["cell"] != rt.policy.cell:
            raise not_found()
        refusal = None
        if row["kind"] not in APPROVAL_AUDIENCE_OF_KIND:
            refusal = IfpError(409, "approval_has_no_token", NO_TOKEN_MESSAGE)
        elif person.sub not in (row["requested_by"], row["decided_by"]):
            raise not_found()
        elif row["status"] == "used":
            refusal = IfpError(409, "approval_already_used", USED_MESSAGE)
        elif row["status"] != "approved":
            refusal = IfpError(409, "approval_not_approved", NOT_APPROVED_MESSAGE)
        if refusal is None:
            expired = await expire_if_old(rt, tx, now, field="valid_until", seconds=0)
        if refusal is None and not expired:
            await tx.update(status="used", used_at=now)
            iat = int(now.timestamp())
            exp = iat + rt.settings.approval_token_ttl_seconds
            token = sign_approval_token({
                "aud": APPROVAL_AUDIENCE_OF_KIND[row["kind"]], "apr": row["approval_id"], "kind": row["kind"],
                "requested_by": row["requested_by"], "approved_by": row["decided_by"], "target": row["target"],
                "reason_code": row["reason_code"], "iat": iat, "exp": exp,
            })
            await decided_event(rt, actor=actor, row=tx.row, step="token_issued", decision="approved")()
            result = {"approval_token": token, "expires_at": clock.ts(_when(exp)), "approval": record(tx.row)}
    if refusal is not None:
        raise await approval_refused(rt, refusal, actor=actor, approval_id=approval_id, kind=row["kind"])
    if expired:
        raise await approval_refused(rt, IfpError(410, "approval_expired", EXPIRED_MESSAGE), actor=actor,
                                     approval_id=approval_id, kind=row["kind"])
    log_event("approval_token_issued", kind=row["kind"])
    return JSONResponse(status_code=201, content=result)
