"""The HTTP API of registry-api (docs/contracts/api/registry-api.md, section 5).

create_registry_app() builds the application from its parts, so that the unit tests can give
it a database of their own. app.main gives it the real ones.

Who may call what is written once, in the table CALLERS below, next to the section of the
contract it comes from. Every route names its line of that table.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import re
import sys
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from ifp_common import clock
from ifp_common.app import create_app
from ifp_common.assertion import NOT_ALLOWED_MESSAGE, Caller, require_caller
from ifp_common.audit import AuditClient
from ifp_common.deps import keyset_of, request_path
from ifp_common.envelope import canonical_json
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError
from ifp_common.logging import log_event
from ifp_common.session import verify_approval_token
from ifp_common.walls import WallScope

from app import generated, repo, views
from app.config import Settings
from app.db import UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE, Database
from app.manifest import check_manifest
from app.models import (
    BUILD_STATUSES, KINDS, NAME, PERSON, REQUEST_STATUSES, BuildRequestBody, Empty, FailBody, MembershipBody,
    PublishBody, RefuseBody, ReserveBody, ResolveBody, RestrictedMembershipBody, RestrictionBody,
)
from app.policy import Policy

# ---- who may call which route (section 2 of the contract; topology.yaml, allowed_calls)
QUERY_INSTANCES = ("query-api", "steward-query", "systems-query", "xregion-query")
CALLERS = {
    "live_builds": ("ask-service", "oversight-service"),                                    # 5.1
    "resolve": ("query-api", "systems-query", "xregion-query", "ask-service"),              # 5.2
    "builds_and_slots": ("oversight-service", "projection-builder"),                        # 5.3
    "restrictions_read": QUERY_INSTANCES,                                                   # 5.4
    "restrictions_change": ("oversight-service",),                                          # 5.5
    "queue": ("first-builds", "projection-builder", "query-api"),                           # 5.6
    "requests_read": ("first-builds", "query-api", "projection-builder", "ask-service"),    # 5.7
    "builder": ("projection-builder",),                                                     # 5.8 to 5.14
    # Drawing 07: yes or no only, so no wall filter; the query API instances that answer
    # embedding facts (derived_withheld) and check stored envelopes (restriction_check).
    "restricted_membership": ("query-api", "systems-query", "xregion-query"),
}
# 5.2: the query API instances that are given the restricted entities with a resolve.
RESOLVE_WITH_RESTRICTIONS = ("query-api", "systems-query", "xregion-query")
# 5.4: the one instance that may read removed restrictions (the compliance screen).
RESTRICTIONS_ALL = "steward-query"
# 5.6: which kind of build a caller may ask for.
KIND_OF_CALLER = {"first-builds": "standing", "projection-builder": "standing", "query-api": "requested"}
# 5.3, 5.7: callers that act for a session and so must say its wall scope.
THE_BUILDER = "projection-builder"
MUST_GIVE_PROJECTION_AND_SCOPE = ("ask-service", "query-api")

DEFAULT_LIMIT, MAX_LIMIT = 50, 200
APPROVAL_HEADER = "X-IFP-Approval"
APPROVAL_INVALID_MESSAGE = "The approval for this change is not valid."
NO_LIVE_BUILD_MESSAGE = "No view is live for this context and time."
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0

_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_REQUEST_ID = re.compile(r"^req_[0-9a-f]{32}$")
_SUB = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")  # a Keycloak sub, as it goes into audit fields


@dataclass
class Runtime:
    """What the routes work with. One per application."""

    settings: Settings
    policy: Policy
    db: Database
    audit: AuditClient
    released: bool = False  # True once release.loaded is in the audit trail
    release_path: str = generated.RELEASE_PATH
    tasks: list = field(default_factory=list)


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def engines_of(rt: Runtime, projection: str) -> tuple[str, ...]:
    """The pools a build of this projection is published to (REGISTRY_ENGINE_<PROJECTION>)."""
    return rt.settings.engines_of(projection)


# ------------------------------------------------------------------ small helpers


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def query(request: Request, allowed: tuple[str, ...], repeatable: tuple[str, ...] = ()) -> dict:
    """The query parameters of a request, strictly: an unknown name is refused, and so is a
    name given twice (a caller that sends two wall scopes gets neither)."""
    out: dict = {}
    for name in request.query_params.keys():
        values = request.query_params.getlist(name)
        if name not in allowed:
            raise invalid()
        if name in repeatable:
            out[name] = values
        elif len(values) != 1:
            raise invalid()
        else:
            out[name] = values[0]
    return out


def known_scope(policy: Policy, scope_id: object) -> WallScope:
    """The registered wall scope of this cell, or 404 not_found: an unknown id, a scope of
    the other cell and a text that names two scopes are all "no such scope"."""
    scope = policy.scope(scope_id)
    if scope is None:
        raise repo.not_found()
    return scope


def visible(scope: WallScope | None, rows: list[dict], walls: str = "walls") -> list[dict]:
    """The wall rule of section 4, applied a second time on what the database returned: a
    row is kept only if every wall of the row is in the scope. The SQL filter already did
    this; a row dropped here is a defect, and it is logged, not returned."""
    if scope is None:
        return rows
    kept = [row for row in rows if scope.sees(row[walls])]
    if len(kept) != len(rows):
        log_event("wall_filter_second_check_dropped_rows", "error", dropped=len(rows) - len(kept))
    return kept


def page_limit(values: dict) -> int:
    text = values.get("limit")
    if text is None:
        return DEFAULT_LIMIT
    if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= MAX_LIMIT:
        raise invalid()
    return int(text)


def page_after(values: dict):
    text = values.get("cursor")
    if text is None:
        return None
    try:
        return views.read_cursor(text)
    except ValueError:
        raise invalid() from None


def one_of(values: list[str] | str | None, allowed: tuple[str, ...]):
    """A parameter that must be one (or each one) of a list of words."""
    if values is None:
        return values
    for value in ([values] if isinstance(values, str) else values):
        if value not in allowed:
            raise invalid()
    return values


async def refuse_caller(request: Request, caller: Caller) -> IfpError:
    """403 caller_not_allowed for a caller that is on the route's list but may not do THIS
    (5.4: state=all; 5.6: the other kind of build). Logged and audited like the allow-list
    refusal of the shared library: event call.refused, whose id becomes the audit_ref."""
    error = IfpError(403, "caller_not_allowed", NOT_ALLOWED_MESSAGE)
    log_event("assertion_refused", "warning", iss=caller.identity, aud=runtime_of(request).settings.ifp_service,
              code=error.code)
    path = request_path(request)
    try:
        error.audit_ref = await runtime_of(request).audit.event(
            "call.refused", outcome="refused", reason_code=error.code,
            fields={"caller": caller.identity, "path": path if re.fullmatch(r"[A-Za-z0-9_.:/@+=,#-]{0,200}", path) else None,
                    "method": request.method},
        )
    except IfpError:
        pass  # refused either way
    return error


async def audited(rt: Runtime, event_type: str, *, ids: dict, fields: dict, same: dict | None = None) -> str:
    """Write the audit event of a state change, as the last step inside its transaction, and
    return the event's id. If it cannot be written this raises 503 audit_unavailable and the
    transaction is rolled back.

    The idempotency key of the event is derived from the change itself: the event type, its
    ids and fields, and `same` (what tells two changes with equal fields apart). A call that
    is repeated after its transaction was rolled back - because audit-service answered too
    late, or this process died before the commit - sends the same key, and audit-service
    returns the event it stored the first time instead of storing a second one
    (api/audit-service.md, 5.1: a repeated key within AUDIT_IDEMPOTENCY_SECONDS).
    """
    content = {"event_type": event_type, "ids": ids, "fields": fields, "same": same or {}}
    key = hashlib.sha256(canonical_json(content)).hexdigest()[:32]
    receipt = await rt.audit.event_receipt(event_type, ids=ids, fields=fields, idempotency_key=key)
    return receipt.event_id


def notice_is_due(build: dict, last_change) -> bool:
    """The standing restriction notice (5.2): true for a build that is older than the last
    change of the restriction list. A build is as old as its content: the earlier of the
    moment its tests passed (published_at) and the moment of its last switch (live_at). A
    rollback makes an old build live again with a new live_at; it still owes the notice."""
    if last_change is None:
        return False
    return last_change > min(build["published_at"], build["live_at"])


async def serving(request: Request) -> None:
    """Before release.loaded is recorded no /v1/ route is served (section 7)."""
    if not runtime_of(request).released:
        raise IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)


def approval(kind: str):
    """The approval token of a restriction change (5.5; tokens.md, 5.3): signature with the
    session key, type, cell, audience registry-api, expiry, two different people, and the
    kind of change this route makes. Every failure is 403 approval_invalid."""

    async def dependency(request: Request,
                         caller: Caller = Depends(require_caller(*CALLERS["restrictions_change"]))) -> dict:
        values = request.headers.getlist(APPROVAL_HEADER)
        try:
            if len(values) != 1:
                raise IfpError(403, "approval_invalid", APPROVAL_INVALID_MESSAGE)
            claims = verify_approval_token(
                values[0], runtime_of(request).settings.ifp_service, keyset_of(request.app),
                cell=runtime_of(request).settings.ifp_cell,
            )
            people = (claims["requested_by"], claims["approved_by"])
            if claims["kind"] != kind or not all(_SUB.fullmatch(person) for person in people):
                raise IfpError(403, "approval_invalid", APPROVAL_INVALID_MESSAGE)
        except IfpError as error:
            log_event("approval_refused", "warning", iss=caller.identity, code=error.code)
            raise
        return claims

    return dependency


def approval_mismatch(request_caller: str) -> IfpError:
    log_event("approval_refused", "warning", iss=request_caller, code="approval_invalid")
    return IfpError(403, "approval_invalid", APPROVAL_INVALID_MESSAGE)


def _entity_set(entities: object) -> set[tuple[str, str]] | None:
    """The entities of an approval's target as a set; None if it is not a list of entities."""
    if not isinstance(entities, list) or not entities:
        return None
    out = set()
    for entity in entities:
        if not isinstance(entity, dict) or set(entity) != {"class", "id"}:
            return None
        if not isinstance(entity["class"], str) or not isinstance(entity["id"], str):
            return None
        out.add((entity["class"], entity["id"]))
    return out


# ------------------------------------------------------------------ the routes

v1 = APIRouter(prefix="/v1", dependencies=[Depends(serving)])


@v1.get("/live-builds")
async def live_builds(request: Request, caller: Caller = Depends(require_caller(*CALLERS["live_builds"]))) -> dict:
    """5.1: which projections are live for a wall scope."""
    rt = runtime_of(request)
    values = query(request, ("wall_scope",))
    if "wall_scope" not in values:
        raise invalid()
    scope = known_scope(rt.policy, values["wall_scope"])
    async with rt.db.transaction(read_only=True) as conn:
        rows = await repo.live_builds(conn, scope.id)
    return {"items": [views.live_build_view(row) for row in visible(scope, rows)], "next_cursor": None}


@v1.post("/builds/resolve")
async def resolve(body: ResolveBody, request: Request,
                  caller: Caller = Depends(require_caller(*CALLERS["resolve"]))) -> dict:
    """5.2: the build to answer from, with the restriction notice and - for the query API
    instances only - the restricted entities."""
    rt = runtime_of(request)
    scope = known_scope(rt.policy, body.wall_scope)
    if body.projection not in rt.policy.projections:
        raise repo.not_found()
    with_entities = caller.identity in RESOLVE_WITH_RESTRICTIONS
    async with rt.db.transaction(read_only=True) as conn:
        build = await repo.resolve(conn, body.projection, scope.id, body.time_pair.as_values(), clock.now())
        last_change = await repo.last_restriction_change(conn)
        in_force = await repo.restrictions(conn, with_removed=False) if with_entities else None
    if build is None or not visible(scope, [build]):
        raise IfpError(404, "no_live_build", NO_LIVE_BUILD_MESSAGE)
    return {
        "build": views.build_view(build),
        "standing_restriction_notice": notice_is_due(build, last_change),
        "last_restriction_change_at": views.ts(last_change),
        "restricted_entities": views.restricted_entities(in_force) if with_entities else None,
    }


def _scope_of_caller(rt: Runtime, caller: Caller, values: dict) -> WallScope | None:
    """5.3: every caller but the builder acts for a session and must say its wall scope."""
    if "wall_scope" in values:
        return known_scope(rt.policy, values["wall_scope"])
    if caller.identity != THE_BUILDER:
        raise invalid()
    return None


@v1.get("/builds")
async def list_builds(request: Request,
                      caller: Caller = Depends(require_caller(*CALLERS["builds_and_slots"]))) -> dict:
    """5.3: builds, newest first, filtered by the wall rule."""
    rt = runtime_of(request)
    values = query(request, ("wall_scope", "status", "projection", "kind", "limit", "cursor"), ("status",))
    scope = _scope_of_caller(rt, caller, values)
    statuses = one_of(values.get("status"), BUILD_STATUSES) or []
    kind = one_of(values.get("kind"), KINDS)
    projection = values.get("projection")
    if projection is not None and not NAME.fullmatch(projection):
        raise invalid()
    limit, after = page_limit(values), page_after(values)
    async with rt.db.transaction(read_only=True) as conn:
        rows = await repo.list_builds(conn, scope=scope, statuses=statuses, projection=projection, kind=kind,
                                      limit=limit, after=after)
    more, rows = len(rows) > limit, rows[:limit]
    next_cursor = views.make_cursor(rows[-1]["created_at"], rows[-1]["build_id"]) if more else None
    return {"items": [views.build_view(row) for row in visible(scope, rows)], "next_cursor": next_cursor}


@v1.post("/builds/restricted-membership")
async def restricted_membership(body: RestrictedMembershipBody, request: Request,
                                caller: Caller = Depends(require_caller(*CALLERS["restricted_membership"]))) -> dict:
    """Drawing 07: for each build, whether its membership record holds an entity of a
    restriction in force. Yes or no only: no build data, no entity, so no wall filter. A build
    without a membership record is answered null; callers treat it as yes (fail closed)."""
    rt = runtime_of(request)
    async with rt.db.transaction(read_only=True) as conn:
        answers = await repo.restricted_membership(conn, body.build_ids)
    return {"items": [{"build_id": build_id, "holds_restricted_entity": answers.get(build_id)}
                      for build_id in body.build_ids]}


@v1.get("/builds/due-for-retire")
async def due_for_retire(request: Request, caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.14: what the builder must remove. Sets the slot of an expired requested build to draining."""
    rt = runtime_of(request)
    query(request, ())
    async with rt.db.transaction() as conn:
        rows = await repo.due_for_retire(conn, clock.now())
    return {"items": [views.build_view(row) for row in rows], "next_cursor": None}


@v1.get("/builds/{build_id}")
async def get_build(build_id: str, request: Request,
                    caller: Caller = Depends(require_caller(*CALLERS["builds_and_slots"]))) -> dict:
    """5.3: one build with its manifest. Outside the wall filter it does not exist."""
    rt = runtime_of(request)
    scope = _scope_of_caller(rt, caller, query(request, ("wall_scope",)))
    if not _BUILD_ID.fullmatch(build_id):
        raise repo.not_found()
    async with rt.db.transaction(read_only=True) as conn:
        row = await repo.get_build(conn, build_id, scope)
    if row is None or not visible(scope, [row]):
        raise repo.not_found()
    return {**views.build_view(row), "manifest": row["manifest"]}


@v1.get("/slots")
async def list_slots(request: Request,
                     caller: Caller = Depends(require_caller(*CALLERS["builds_and_slots"]))) -> dict:
    """5.3: the slots of both pools (or of the pool asked for, from branch 44). The build of a
    slot is shown only inside the wall filter."""
    rt = runtime_of(request)
    values = query(request, ("wall_scope", "pool"))
    pool = one_of(values.pop("pool", None), ("ontop", "neo4j"))
    scope = _scope_of_caller(rt, caller, values)
    async with rt.db.transaction(read_only=True) as conn:
        rows = await repo.slots(conn, pool)
    items = [
        views.slot_view(row, show_build=row["build_id"] is not None and (scope is None or scope.sees(row["build_walls"])))
        for row in rows
    ]
    return {"items": items, "next_cursor": None}


@v1.get("/restrictions")
async def list_restrictions(request: Request,
                            caller: Caller = Depends(require_caller(*CALLERS["restrictions_read"]))) -> dict:
    """5.4: the restriction list, for the query API instances only. Never cut."""
    rt = runtime_of(request)
    state = query(request, ("state",)).get("state", "active")
    one_of(state, ("active", "all"))
    if state == "all" and caller.identity != RESTRICTIONS_ALL:
        raise await refuse_caller(request, caller)
    async with rt.db.transaction(read_only=True) as conn:
        rows = await repo.restrictions(conn, with_removed=state == "all")
        last_change = await repo.last_restriction_change(conn)
    return {
        "items": [views.restriction_view(row) for row in rows],
        "next_cursor": None,
        "last_restriction_change_at": views.ts(last_change),
    }


@v1.post("/restrictions")
async def add_restriction(body: RestrictionBody, request: Request,
                          claims: dict = Depends(approval("restriction_add"))) -> JSONResponse:
    """5.5: add a restriction. Needs the approval of two people for exactly these entities."""
    rt = runtime_of(request)
    entities = body.entity_list()
    target = claims["target"]
    if (
        set(target) != {"entities"}
        or _entity_set(target["entities"]) != {(entity["class"], entity["id"]) for entity in entities}
        or claims["reason_code"] != body.reason_code
    ):
        raise approval_mismatch("oversight-service")
    async with rt.db.transaction() as conn:
        row = await repo.add_restriction(
            conn, entities=entities, reason_code=body.reason_code, approval_id=claims["apr"],
            requested_by=claims["requested_by"], approved_by=claims["approved_by"], now=clock.now(),
        )
        # Written before the commit; if it cannot be written the block rolls back. The event
        # holds a count and never an entity.
        audit_ref = await audited(
            rt, "restriction.added", ids={"actor": "person:" + claims["requested_by"]},
            fields={"restriction_id": row["restriction_id"], "approval_id": claims["apr"],
                    "requested_by": claims["requested_by"], "approved_by": claims["approved_by"],
                    "reason_code": body.reason_code, "entity_count": len(entities)},
        )
    return JSONResponse(status_code=201, content={**views.restriction_view(row), "audit_ref": audit_ref})


@v1.delete("/restrictions/{restriction_id}")
async def remove_restriction(restriction_id: str, request: Request,
                             claims: dict = Depends(approval("restriction_remove"))) -> dict:
    """5.5: remove a restriction. Needs the approval of two people for exactly this one."""
    rt = runtime_of(request)
    if claims["target"] != {"restriction_id": restriction_id}:
        raise approval_mismatch("oversight-service")
    async with rt.db.transaction() as conn:
        row = await repo.remove_restriction(
            conn, restriction_id=restriction_id, approval_id=claims["apr"],
            requested_by=claims["requested_by"], approved_by=claims["approved_by"], now=clock.now(),
        )
        audit_ref = await audited(
            rt, "restriction.removed", ids={"actor": "person:" + claims["requested_by"]},
            fields={"restriction_id": row["restriction_id"], "approval_id": claims["apr"],
                    "requested_by": claims["requested_by"], "approved_by": claims["approved_by"]},
        )
    return {**views.restriction_view(row), "audit_ref": audit_ref}


@v1.post("/build-requests")
async def queue_build(body: BuildRequestBody, request: Request,
                      caller: Caller = Depends(require_caller(*CALLERS["queue"]))) -> JSONResponse:
    """5.6: put a build in the queue."""
    rt = runtime_of(request)
    if KIND_OF_CALLER[caller.identity] != body.kind:
        raise await refuse_caller(request, caller)
    scope = rt.policy.scope(body.wall_scope)
    if scope is None or scope.all_walls or body.projection not in rt.policy.projections:
        raise invalid()
    if body.kind == "standing" and body.requested_by != "service:" + caller.identity:
        raise invalid()  # a service asks in its own name
    as_of, known_at = body.times()
    audit_ref = None
    async with rt.db.transaction() as conn:
        row, existing = await repo.queue_request(
            conn, projection=body.projection, wall_scope=scope.id, kind=body.kind, time_mode=body.time_mode,
            as_of=as_of, known_at=known_at, requested_by=body.requested_by,
            reason=body.reason if body.kind == "standing" else "question",
            only_if_no_live_build=body.only_if_no_live_build,
            rebuild_if_older_than_seconds=body.rebuild_if_older_than_seconds,
            cap_per_day=rt.policy.requested_builds_per_person_per_day, now=clock.now(),
            engines=engines_of(rt, body.projection),
        )
        if not existing and body.kind == "standing":
            # A request by a service is audited here (a person's request by query-api): one
            # event per new row, before the commit.
            audit_ref = await audited(
                rt, "build.requested", ids={"actor": row["requested_by"], "wall_scope": row["wall_scope"]},
                fields={"request_id": row["request_id"], "projection": row["projection"],
                        "time_mode": row["time_mode"], "reason": row["reason"], "kind": row["kind"]},
            )
    content = {**views.request_view(row), "existing": existing, "audit_ref": audit_ref}
    return JSONResponse(status_code=200 if existing else 201, content=content)


@v1.get("/build-requests")
async def list_requests(request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["requests_read"]))) -> dict:
    """5.7: build requests, newest first."""
    rt = runtime_of(request)
    values = query(request, ("status", "kind", "requested_by", "projection", "wall_scope", "as_of", "known_at",
                             "limit", "cursor"), ("status",))
    if caller.identity in MUST_GIVE_PROJECTION_AND_SCOPE and not ("projection" in values and "wall_scope" in values):
        raise invalid()
    scope_id = known_scope(rt.policy, values["wall_scope"]).id if "wall_scope" in values else None
    projection, requested_by = values.get("projection"), values.get("requested_by")
    if projection is not None and not NAME.fullmatch(projection):
        raise invalid()
    if requested_by is not None and not (PERSON.fullmatch(requested_by) or requested_by.startswith("service:")):
        raise invalid()
    try:
        as_of = views.parse_date(values["as_of"]) if "as_of" in values else None
        known_at = views.parse_timestamp(values["known_at"]) if "known_at" in values else None
    except ValueError:
        raise invalid() from None
    statuses = one_of(values.get("status"), REQUEST_STATUSES) or []
    kind = one_of(values.get("kind"), KINDS)
    limit, after = page_limit(values), page_after(values)
    async with rt.db.transaction(read_only=True) as conn:
        rows = await repo.list_requests(conn, statuses=statuses, kind=kind, requested_by=requested_by,
                                        projection=projection, wall_scope=scope_id, as_of=as_of, known_at=known_at,
                                        limit=limit, after=after)
    more, rows = len(rows) > limit, rows[:limit]
    next_cursor = views.make_cursor(rows[-1]["requested_at"], rows[-1]["request_id"]) if more else None
    return {"items": [views.request_view(row) for row in rows], "next_cursor": next_cursor}


@v1.post("/build-requests/claim")
async def claim(request: Request, body: Empty | None = None,
                caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> Response:
    """5.8: the builder takes the next request; 204 when the queue is empty."""
    rt = runtime_of(request)
    async with rt.db.transaction() as conn:
        claimed = await repo.claim(conn, rt.policy, clock.now(), rt.settings.engine_of)
    if claimed is None:
        return Response(status_code=204)
    return JSONResponse(content={**claimed, "request": views.claimed_request_view(claimed["request"])})


@v1.get("/build-requests/{request_id}")
async def get_request(request_id: str, request: Request,
                      caller: Caller = Depends(require_caller(*CALLERS["requests_read"]))) -> dict:
    """5.7: one build request. A caller that acts for a session must say its wall scope, and
    a request outside that scope does not exist for it."""
    rt = runtime_of(request)
    values = query(request, ("wall_scope",))
    if caller.identity in MUST_GIVE_PROJECTION_AND_SCOPE and "wall_scope" not in values:
        raise invalid()
    scope = known_scope(rt.policy, values["wall_scope"]) if "wall_scope" in values else None
    if not _REQUEST_ID.fullmatch(request_id):
        raise repo.not_found()
    async with rt.db.transaction(read_only=True) as conn:
        row = await repo.get_request(conn, request_id)
    if row is None:
        raise repo.not_found()
    if scope is not None:
        of_request = rt.policy.scope(row["wall_scope"])
        if of_request is None or not scope.sees(of_request.walls):
            raise repo.not_found()
    return views.request_view(row)


@v1.post("/build-requests/{request_id}/refuse")
async def refuse(request_id: str, body: RefuseBody, request: Request,
                 caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.9: the policy engine said no."""
    rt = runtime_of(request)
    if not _REQUEST_ID.fullmatch(request_id):
        raise repo.not_found()
    async with rt.db.transaction() as conn:
        row = await repo.refuse(conn, request_id, body.refusal_code, clock.now())
    return views.request_view(row)


def _build_id(build_id: str) -> str:
    if not _BUILD_ID.fullmatch(build_id):
        raise repo.not_found()
    return build_id


@v1.post("/builds/{build_id}/reserve-slot")
async def reserve_slot(build_id: str, request: Request, body: ReserveBody | None = None,
                       caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.10: the idle slot with the lowest number of a pool (Ontop unless the body names
    "neo4j"); the build is now being tested."""
    rt = runtime_of(request)
    pool = body.pool if body is not None else "ontop"
    async with rt.db.transaction() as conn:
        slot = await repo.reserve_slot(conn, _build_id(build_id), clock.now(), pool, rt.settings.engines_of)
    return {"pool": pool, "slot_no": slot["slot_no"], "slot_identity": views.slot_identity(slot["slot_no"], pool),
            "generation": slot["generation"]}


@v1.put("/builds/{build_id}/membership")
async def write_membership(build_id: str, body: MembershipBody, request: Request,
                           caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.16 (drawing 07): the build's entity ids, once per build. Never changed or deleted."""
    rt = runtime_of(request)
    async with rt.db.transaction() as conn:
        return await repo.write_membership(conn, _build_id(build_id), body.entity_ids, body.count, body.sha256,
                                           clock.now())


@v1.post("/builds/{build_id}/publish")
async def publish(build_id: str, body: PublishBody, request: Request,
                  caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.11: the switch. The old build stays live until this transaction commits; it commits
    only after the audit event build.switched was written."""
    rt = runtime_of(request)
    now = clock.now()
    async with rt.db.transaction() as conn:
        build = await repo.lock_build_for_publish(conn, _build_id(build_id), rollback=body.rollback,
                                                  engines_of=rt.settings.engines_of)
        facts = check_manifest(body.manifest, body.manifest_sha256, build, now, rollback=body.rollback,
                               row_cap=rt.policy.build_row_cap)
        live, replaced = await repo.switch(conn, build, body.manifest, body.manifest_sha256, facts,
                                           ttl_hours=rt.policy.requested_build_ttl_hours, now=now)
        # `same`: a build is switched once per reservation of a slot, so the manifest and the
        # slot's generation tell this switch from every other switch of the same build.
        audit_ref = await audited(
            rt, "build.switched", ids={"build_id": live["build_id"], "wall_scope": live["wall_scope"]},
            fields={"projection": live["projection"], "kind": live["kind"], "time_mode": live["time_mode"],
                    "slot_no": live["slot_no"], "membership_count": build.get("membership_count"),
                    "previous_build_id": replaced["build_id"] if replaced else None, "rollback": body.rollback},
            same={"manifest_sha256": body.manifest_sha256, "slot_generation": build["slot_generation"]},
        )
    return {"build": views.build_view(live), "replaced": replaced, "audit_ref": audit_ref}


@v1.post("/builds/{build_id}/fail")
async def fail(build_id: str, body: FailBody, request: Request,
               caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.12: the build failed. The live build is not touched."""
    rt = runtime_of(request)
    async with rt.db.transaction() as conn:
        build = await repo.fail(conn, _build_id(build_id), body.failure_code, clock.now())
    return {"build": views.build_view(build), "slot_no": build["slot_no"],
            "graph_slot_no": build.get("graph_slot_no")}


@v1.post("/builds/{build_id}/expire")
async def expire(build_id: str, request: Request, body: Empty | None = None,
                 caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.14: end the life of a live requested build now."""
    rt = runtime_of(request)
    async with rt.db.transaction() as conn:
        build = await repo.expire(conn, _build_id(build_id), clock.now())
    return views.build_view(build)


@v1.post("/builds/{build_id}/retire")
async def retire(build_id: str, request: Request, body: Empty | None = None,
                 caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.14: the builder removed the build's files and schema."""
    rt = runtime_of(request)
    async with rt.db.transaction() as conn:
        build = await repo.retire(conn, _build_id(build_id), clock.now())
    return views.build_view(build)


@v1.post("/slots/{slot_no}/release")
async def release_slot(slot_no: str, request: Request, body: Empty | None = None,
                       caller: Caller = Depends(require_caller(*CALLERS["builder"]))) -> dict:
    """5.13: a drained slot becomes idle. So does a slot that was reserved for a rollback that
    is not carried out. The slot of a build that answers questions is never released. Query
    `pool`: ontop (default until branch 54) or neo4j (from branch 44)."""
    rt = runtime_of(request)
    pool = one_of(query(request, ("pool",)).get("pool", "ontop"), ("ontop", "neo4j"))
    if not re.fullmatch(r"[1-9][0-9]?", slot_no):
        raise repo.not_found()
    async with rt.db.transaction() as conn:
        slot = await repo.release_slot(conn, int(slot_no), clock.now(), pool)
    return {"pool": pool, "slot_no": slot["slot_no"], "generation": slot["generation"]}


# ------------------------------------------------------------------ release.loaded, the application


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """Write the audit event release.loaded (section 6). Until it is written, no /v1/ route is
    served. Tried again and again: the audit service may start after this one."""
    delay = RELEASE_RETRY_FIRST_SECONDS
    last_reason = None
    while True:
        try:
            document = generated.load_release(rt.release_path)
            audit_ref = await rt.audit.release_loaded(document)
        except generated.GeneratedFileProblem as problem:
            reason = "release_file_missing" if problem.missing else "release_file_unusable"
            if reason != last_reason:
                print(f"registry-api: {problem}", file=sys.stderr, flush=True)
        except IfpError:
            reason = "audit_unavailable"
        except (ValueError, KeyError, TypeError):
            reason = "release_file_unusable"  # values the audit trail does not take
        else:
            rt.released = True
            log_event("release_recorded", audit_ref=audit_ref, release=document["release"])
            return
        if reason != last_reason:
            log_event("release_not_recorded", "error", reason=reason)
            last_reason = reason
        await sleep(delay)
        delay = min(delay * 2, RELEASE_RETRY_MAX_SECONDS)


def create_registry_app(rt: Runtime, *, keyset=None, start_release_task: bool = True) -> FastAPI:
    """The application. `keyset`: the public keys (default: read from IFP_KEYS_DIR at first use)."""

    async def platform_db() -> bool:
        return await rt.db.ping()

    async def release_recorded() -> bool:
        return rt.released

    app = create_app(rt.settings, ready_checks={"platform_db": platform_db, "release_recorded": release_recorded})
    app.state.runtime = rt
    app.state.audit = rt.audit  # the shared dependencies audit a refused assertion with it
    if keyset is not None:
        app.state.keyset = keyset
    app.include_router(v1)

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        if start_release_task:
            rt.tasks.append(asyncio.create_task(record_release(rt)))
        try:
            async with inner(application):
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            await rt.audit.aclose()
            await rt.db.close()

    app.router.lifespan_context = lifespan
    return app
