"""steward-query-<cell> (QUERY_API_MODE=steward): free-form read-only SPARQL for data stewards
and compliance officers, and the restriction list of the compliance screen
(api/query-api.md, sections 4 and 8).

    POST /v1/steward/sparql          section 8: one SELECT or ASK on the steward Ontop endpoints
                                     (STEWARD_ENGINE=ontop, the default until branch 53)
    POST /v1/steward/cypher          section 8.2 (branch 46): one read-only Cypher query on a
                                     steward copy (STEWARD_ENGINE=neo4j); see steward_cypher below
    GET  /v1/steward/restrictions    section 8.1: the registry's restriction list (oversight only)

Caller: oversight-service only, with a session token of kind steward. The sequence:

     1  service assertion                ifp_common.deps.require_caller("oversight-service")
     2  session token                    ifp_common.deps.require_session("steward-query", check_open=True)
     4  session open                     (the same dependency: GET /v1/sessions/{sid}/state)
     3  session kind steward             here: 403 session_kind_not_allowed, call.refused
        (8.1) flags.oversight            here: 403 oversight_session_required, call.refused
     6  query.opened                     the body as an encrypted payload; its id is audit_ref
     7  parameters, the read-only check  422 validation_failed, 422 query_not_allowed
        all walls                        the token has all_walls, a basis and all_walls_exp ahead
    11  policy                           opa, ifp/query/allow (steward_sparql, restriction_list)
        the query                        ontop-steward or ontop-steward-allwalls, POST /v1/sparql
        restrictions                     not all walls: rows naming a restricted entity are removed
    15  envelope                         signer steward-query, build null, no provenance
    16  query.closed                     only then is the answer returned

No contract and no build: steps 5, 9, 10, 12 and 13 of section 4 do not apply here.
Importing this module needs nothing; build_steward_app() does the start-up work.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from dataclasses import dataclass, field

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from ifp_common import ids, keys
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, request_path, require_caller, require_session
from ifp_common.envelope import sign_envelope
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError
from ifp_common.http import ServiceClient, service_client
from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging
from ifp_common.release import load_release
from ifp_common.session import SessionClaims

from app import clients
from app.api import parameters_payload, parse_body
from app.sparql_check import QueryNotAllowed, check_steward_query

INSTANCE = "steward-query"
SESSION_KIND = "steward"
CALLER = "oversight-service"
GENERATED_DIR = "/app/generated"
ID_PREFIX = "https://ifp.example/id/"
DEFAULT_LIMIT = 200
SESSION_CLAIMS_FOR_POLICY = ("sid", "kind", "sub_type", "roles", "agent", "projection", "contract", "holder",
                             "wall_scope", "walls", "all_walls", "region", "purpose", "tp", "flags")
OPERATION = {"contract": "steward", "name": "sparql", "template_version": "free-form", "surface": "rest"}
NO_PROVENANCE = {"data_product": None, "owner": None, "valid_from": None, "valid_to": None, "known_at": None,
                 "quality_score": None, "freshness_ok": None, "synthetic": None}
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0

KIND_MESSAGE = "This kind of session is not served here."
OVERSIGHT_MESSAGE = "This is for the compliance function only."
NOT_ALLOWED_MESSAGE = "Only one read-only SELECT or ASK query is allowed."
ALL_WALLS_MESSAGE = "This session is not an approved all-walls session."
ONTOP_UNAVAILABLE_MESSAGE = "The steward view of the records cannot be reached."
COPY_UNAVAILABLE_MESSAGE = "No steward copy of the records is ready."
CYPHER_NOT_ALLOWED_MESSAGE = ("Only one read-only Cypher query is allowed: MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, "
                              "RETURN, ORDER BY, SKIP, LIMIT and EXISTS, COUNT or COLLECT subqueries.")
OTHER_ENGINE_MESSAGE = "Nothing was found at this address."
CYPHER_OPERATION = {"contract": "steward", "name": "cypher", "template_version": "free-form", "surface": "rest"}
INTERNAL_MESSAGE = "An internal error occurred."


class StartProblem(SystemExit):
    def __init__(self, message: str):
        super().__init__(f"query-api cannot start: {message}")
        self.message = message


@dataclass
class StewardRuntime:
    settings: object
    keyset: KeySet
    release: dict
    audit: object
    session_client: object
    registry: ServiceClient
    policy: clients.Policy
    ontop: ServiceClient
    ontop_allwalls: ServiceClient
    # STEWARD_ENGINE=neo4j: {"ro": (a, b), "allwalls": (a, b)} of the steward instances
    neo4j: dict | None = None
    http: httpx.AsyncClient | None = None
    released: bool = False
    tasks: list = field(default_factory=list)


# ------------------------------------------------------------------ small helpers


def query_not_allowed() -> IfpError:
    return IfpError(422, "query_not_allowed", NOT_ALLOWED_MESSAGE)


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def ontop_unavailable() -> IfpError:
    return IfpError(503, "ontop_steward_unavailable", ONTOP_UNAVAILABLE_MESSAGE)


def check_body(body: object, row_limit: int) -> tuple[str, bool, int]:
    """Section 8: query (1 to 8000 characters), all_walls (boolean), limit (1 to STEWARD_ROW_LIMIT,
    default 200). Nothing else: a body naming a scope, a build or a region is refused."""
    if not isinstance(body, dict) or not {"query", "all_walls"} <= set(body) <= {"query", "all_walls", "limit"}:
        raise invalid()
    query, all_walls, limit = body["query"], body["all_walls"], body.get("limit", DEFAULT_LIMIT)
    if not isinstance(query, str) or not 1 <= len(query) <= 8000 or not isinstance(all_walls, bool):
        raise invalid()
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= row_limit:
        raise invalid()
    return query, all_walls, limit


def all_walls_holds(session: SessionClaims) -> bool:
    """The token is an approved all-walls session (section 8; tokens.md 3.3, check 10)."""
    flags = session.flags
    exp = flags.get("all_walls_exp")
    return (session.all_walls is True and flags.get("all_walls_basis") in ("approval", "compliance_role")
            and isinstance(exp, int) and not isinstance(exp, bool) and exp > int(now().timestamp())
            and (flags.get("all_walls_basis") != "approval" or flags.get("approval_id") is not None))


def restricted_addresses(listing: dict) -> tuple[set[str], set[str]]:
    """The addresses https://ifp.example/id/<class>/<id> of the restricted entities, and their
    ids (business ids are unique across classes: api/query-api.md, Choices)."""
    from app.generated import snake

    addresses, entity_ids = set(), set()
    for item in listing.get("items") or []:
        for entity in item.get("entities") or []:
            if isinstance(entity, dict) and isinstance(entity.get("id"), str):
                entity_ids.add(entity["id"])
                if isinstance(entity.get("class"), str):
                    addresses.add(f"{ID_PREFIX}{snake(entity['class'])}/{entity['id']}")
    return addresses, entity_ids


def row_is_restricted(values: dict, addresses: set[str], entity_ids: set[str]) -> bool:
    for value in values.values():
        if isinstance(value, str) and value.startswith(ID_PREFIX):
            if value in addresses or value.rsplit("/", 1)[-1] in entity_ids:
                return True
    return False


def rows_of(document: dict, form: str) -> list[dict]:
    """The SPARQL JSON result as rows of variable -> text (every value a string or null)."""
    if form == "ask":
        if not isinstance(document.get("boolean"), bool):
            raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
        return [{"result": "true" if document["boolean"] else "false"}]
    head = document.get("head") if isinstance(document.get("head"), dict) else {}
    names = [name for name in head.get("vars") or [] if isinstance(name, str)]
    bindings = (document.get("results") or {}).get("bindings")
    if not isinstance(bindings, list):
        raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
    rows = []
    for binding in bindings:
        if not isinstance(binding, dict):
            raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
        row = {name: None for name in names}
        for name, term in binding.items():
            value = term.get("value") if isinstance(term, dict) else None
            row[str(name)] = value if isinstance(value, str) else None
        rows.append(row)
    return rows


def _closed_fields(*, envelope_id=None, kind="graph", fact_count=0, truncated=False, started: float) -> dict:
    return {"envelope_id": envelope_id, "kind": kind, "fact_count": fact_count, "truncated": truncated,
            "template_version": "free-form" if kind == "graph" else None,
            "duration_ms": int((time.monotonic() - started) * 1000), "standing_restriction_notice": False}


def _outcome(error: IfpError) -> str:
    return "error" if error.status >= 500 else "refused"


# ------------------------------------------------------------------ steward copies (branch 46)


def copy_unavailable() -> IfpError:
    return IfpError(503, "steward_copy_unavailable", COPY_UNAVAILABLE_MESSAGE)


def _typed_kind(value) -> str | None:
    """What a typed value of the supervisor's answer is (api/neo4j-supervisor.md, 6.2)."""
    if isinstance(value, dict):
        keys = set(value)
        if keys == {"id", "labels", "properties"} and isinstance(value["labels"], list) \
                and isinstance(value["properties"], dict):
            return "node"
        if keys == {"type", "start", "end", "properties"} and isinstance(value["properties"], dict):
            return "relationship"
        if keys == {"nodes", "relationships"} and isinstance(value["nodes"], list) \
                and isinstance(value["relationships"], list):
            return "path"
        return "map"
    if isinstance(value, list):
        return "list"
    return None


def _text(value) -> str:
    flat = flatten(value)
    return "null" if flat is None else flat


def _props_text(props: dict) -> str:
    return "{" + ", ".join(f"{key}: {_text(item)}" for key, item in sorted(props.items())) + "}"


def flatten(value) -> str | None:
    """The result rule, step 2 (api/query-api.md 8.2): every value as text. A node as its id and
    its properties ("<id> {<key>: <value>, ...}", keys sorted); a relationship as its type, the
    ids of its two ends and its properties; a path as the ids of its nodes in order; a list as its
    items; a number as text; null as null."""
    import json

    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    kind = _typed_kind(value)
    if kind == "node":
        return f"{_text(value['id'])} {_props_text(value['properties'])}"
    if kind == "relationship":
        return f"{value['type']} {_text(value['start'])}->{_text(value['end'])} {_props_text(value['properties'])}"
    if kind == "path":
        return ", ".join(_text(item) for item in value["nodes"])
    if kind == "list":
        return json.dumps([flatten(item) for item in value], ensure_ascii=False)
    if kind == "map":
        return json.dumps({str(k): flatten(v) for k, v in value.items()}, ensure_ascii=False, sort_keys=True)
    return str(value)


def ids_in(value):
    """The result rule, step 1: every id or text a typed value holds, recursively: a node's id
    and its properties, a relationship's start, end and properties, the nodes of a path, every
    item of a list and value of a map, every plain string (an address
    https://ifp.example/id/<class>/<id> also gives its id)."""
    if isinstance(value, str):
        yield value
        if value.startswith(ID_PREFIX):
            yield value.rsplit("/", 1)[-1]
        return
    kind = _typed_kind(value)
    if kind == "node":
        yield from ids_in(value["id"])
        yield from ids_in(list(value["properties"].values()))
    elif kind == "relationship":
        yield from ids_in([value["start"], value["end"]])
        yield from ids_in(list(value["properties"].values()))
    elif kind == "path":
        yield from ids_in(value["nodes"])
    elif kind == "list":
        for item in value:
            yield from ids_in(item)
    elif kind == "map":
        for item in value.values():
            yield from ids_in(item)


def cypher_row_is_restricted(row: list, addresses: set[str], entity_ids: set[str]) -> bool:
    """A row is removed (not all walls) when any id or text in it equals a restricted id.
    Known limit (test plan): an id hidden by a string function (substring, toLower) passes."""
    return any(found in entity_ids or found in addresses for found in ids_in(row))


def newest_ready(statuses: list[tuple[ServiceClient, dict | None]]) -> list[ServiceClient]:
    """The instances to try, best first: state ready, the newer load_stamp.loaded_at first (the
    other drains: drawing 07)."""
    ready = []
    for client, status in statuses:
        stamp = (status or {}).get("load_stamp")
        if (status or {}).get("state") == "ready" and isinstance(stamp, dict) and isinstance(stamp.get("loaded_at"), str):
            ready.append((stamp["loaded_at"], client))
    return [client for _, client in sorted(ready, key=lambda item: item[0], reverse=True)]


def envelope_extras(identity: str) -> tuple[dict, dict]:
    """The envelope fields completion and engine and the fact field marks (tokens.md 4.3, 4.4,
    from branch 45), when this image's ifp_common.envelope knows them (integration/phase-h); else
    nothing. completion is null: a steward query is not a traversal."""
    from ifp_common import envelope as envelope_module

    body = {}
    if "completion" in envelope_module._BODY_FIELDS:
        body["completion"] = None
    if "engine" in envelope_module._BODY_FIELDS:
        body["engine"] = {"name": "neo4j", "version": "5.26.35", "gds": None, "slot": identity, "seed": None}
    fact = {"marks": []} if "marks" in envelope_module._FACT_FIELDS else {}
    return body, fact

# ------------------------------------------------------------------ the application


def create_steward_app(rt: StewardRuntime, *, start_tasks: bool = True) -> FastAPI:
    settings = rt.settings

    async def keys_ready() -> bool:
        cell = settings.ifp_cell
        return all(rt.keyset.find(kid) is not None for kid in
                   (f"{cell}.session-service.session", f"{cell}.{INSTANCE}.envelope", f"{cell}.{INSTANCE}.assertion"))

    async def generated_ready() -> bool:
        return bool(rt.release.get("release"))

    async def _healthz(url: str) -> bool:
        if rt.http is None:
            return False
        try:
            return (await rt.http.get(url)).status_code == 200
        except httpx.HTTPError:
            return False

    async def session_ready() -> bool:
        return await _healthz(settings.session_url.rstrip("/") + "/healthz")

    async def policy_ready() -> bool:
        return await _healthz(settings.opa_url.rstrip("/") + "/health")

    async def audit_ready() -> bool:
        return await _healthz(settings.audit_url.rstrip("/") + "/healthz")

    async def registry_ready() -> bool:
        return await _healthz(settings.registry_url.rstrip("/") + "/healthz")

    app = create_app(settings, ready_checks={
        "keys": keys_ready, "generated": generated_ready, "session_service": session_ready,
        "policy": policy_ready, "audit": audit_ready, "registry": registry_ready,
    })
    app.state.keyset = rt.keyset
    app.state.session_client = rt.session_client
    app.state.audit = rt.audit
    app.state.runtime = rt

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        rt.http = httpx.AsyncClient(timeout=2.5, trust_env=False, follow_redirects=False)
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
            extra = [c.aclose for pair in (rt.neo4j or {}).values() for c in pair]
            for closer in (rt.audit.aclose, rt.registry.aclose, rt.policy.aclose, rt.ontop.aclose,
                           rt.ontop_allwalls.aclose, getattr(rt.session_client, "aclose", None), *extra):
                if closer is not None:
                    with contextlib.suppress(Exception):
                        await closer()
            await rt.http.aclose()
            rt.http = None

    app.router.lifespan_context = lifespan

    async def refuse(request: Request, caller: Caller, error: IfpError) -> IfpError:
        """A refusal before query.opened, written as call.refused (assertion only)."""
        fields = {"caller": caller.identity, "path": request_path(request), "method": request.method}
        log_event("call_refused", "warning", code=error.code, caller=caller.identity)
        try:
            error.audit_ref = await rt.audit.event("call.refused", outcome="refused", reason_code=error.code,
                                                   fields=fields)
        except IfpError:
            pass
        return error

    async def ask_policy(caller: Caller, session: SessionClaims, operation: str, kind: str, all_walls: bool) -> str:
        opa_input = {
            "cell": settings.ifp_cell, "region": settings.ifp_region, "instance": INSTANCE, "caller": caller.identity,
            "session": {name: session.raw.get(name) for name in SESSION_CLAIMS_FOR_POLICY},
            "request": {"contract": "steward", "operation": operation, "kind": kind, "surface": "rest",
                        "all_walls": all_walls},
            "build": None,
        }
        return await rt.policy.decide(opa_input)

    async def restrictions(state: str) -> dict:
        """GET /v1/restrictions at the registry (api/registry-api.md, 5.4)."""
        try:
            response = await clients._starting_retry(
                lambda: rt.registry.request("GET", "/v1/restrictions", params={"state": state}))
        except IfpError:
            raise clients.registry_unavailable() from None
        if response.status_code != 200:
            log_event("registry_refused", "error", status=response.status_code, code=clients._error_code(response))
            raise clients.registry_unavailable()
        try:
            answer = response.json()
            if not isinstance(answer, dict) or not isinstance(answer.get("items"), list):
                raise ValueError("items")
            for item in answer["items"]:
                if not isinstance(item, dict) or not isinstance(item.get("entities"), list):
                    raise ValueError("entities")
        except ValueError:
            log_event("registry_answer_invalid", "error")
            raise clients.registry_unavailable() from None
        return answer

    async def run_on_ontop(token: str, query: str, all_walls: bool, deadline: float) -> dict:
        client = rt.ontop_allwalls if all_walls else rt.ontop
        remaining = int(deadline - time.monotonic())
        if remaining < 1:
            raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE)
        try:
            response = await client.request("POST", "/v1/sparql", json={"query": query, "timeout_seconds": remaining},
                                            bearer=token)
        except IfpError:
            log_event("ontop_steward_unreachable", "warning", endpoint=client.audience)
            raise ontop_unavailable() from None
        if response.status_code == 200:
            try:
                document = response.json()
            except ValueError:
                raise IfpError(500, "internal_error", INTERNAL_MESSAGE) from None
            if not isinstance(document, dict):
                raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
            return document
        code = clients._error_code(response)
        log_event("ontop_steward_refused", "warning", endpoint=client.audience, status=response.status_code, code=code)
        if response.status_code == 422 and code == "sparql_rejected":
            raise query_not_allowed()
        try:
            error = response.json()["error"]
            raise IfpError(response.status_code, error["code"], error["message"])  # passed on unchanged
        except (ValueError, KeyError, TypeError):
            raise ontop_unavailable() from None

    # -------------------------------------------------------------- POST /v1/steward/sparql (8)

    @app.post("/v1/steward/sparql")
    async def steward_sparql(request: Request, caller: Caller = Depends(require_caller(CALLER)),
                             session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        started = time.monotonic()
        if settings.steward_engine != "ontop":                                         # branch 46
            raise IfpError(404, "not_found", OTHER_ENGINE_MESSAGE)
        if session.kind != SESSION_KIND:                                                    # 3
            raise await refuse(request, caller, IfpError(403, "session_kind_not_allowed", KIND_MESSAGE))
        token, _ = bearer_token(request)
        raw = await request.body()
        body, parsed = parse_body(raw) if len(raw) <= 64 * 1024 else (None, False)
        opened = await rt.audit.opened(                                                      # 6
            "query.opened", session_token=token, ids={"operation": "steward/sparql"},
            fields={"surface": "rest", "caller": caller.identity, "instance": INSTANCE, "kind": "steward_sparql"},
            payloads=[parameters_payload(raw, body, parsed)])
        state: dict = {"decision_id": None}
        try:
            if not parsed:
                raise invalid()
            query, all_walls, limit = check_body(body, settings.steward_row_limit)          # 7
            try:
                form = check_steward_query(query)
            except QueryNotAllowed as why:
                log_event("steward_query_refused", "info", ids={"session_id": session.sid}, rule=str(why))
                raise query_not_allowed() from None
            if all_walls and not all_walls_holds(session):
                raise IfpError(403, "all_walls_not_approved", ALL_WALLS_MESSAGE)
            try:
                state["decision_id"] = await ask_policy(caller, session, "sparql", "steward_sparql", all_walls)  # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            deadline = started + settings.query_timeout_seconds
            try:
                async with asyncio.timeout(settings.query_timeout_seconds):
                    document = await run_on_ontop(token, query, all_walls, deadline)
            except TimeoutError:
                raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE) from None
            rows = rows_of(document, form)
            if not all_walls:                                                                # restrictions
                addresses, entity_ids = restricted_addresses(await restrictions("active"))
                rows = [row for row in rows if not row_is_restricted(row, addresses, entity_ids)]
            truncated = len(rows) > limit
            rows = rows[:limit]
            envelope_id = ids.new_id("env")
            facts = [{
                "fact_id": f"{envelope_id}:{number}", "statement": f"Row {number} of a steward query.",
                "subject": {"class": None, "id": None, "label": None}, "values": row,
                "provenance": dict(NO_PROVENANCE), "live": False,
            } for number, row in enumerate(rows, start=1)]
            stamp = now()
            envelope = sign_envelope({                                                       # 15
                "envelope_id": envelope_id, "kind": "graph", "cell": settings.ifp_cell, "region": settings.ifp_region,
                "signer": INSTANCE, "issued_at": ts(stamp), "session_id": session.sid, "run_id": session.run,
                "audit_ref": opened, "operation": dict(OPERATION), "build": None,
                "time_pair": {"mode": "latest", "as_of": stamp.date().isoformat(), "known_at": ts(stamp)},
                "versions": versions(rt.release), "facts": facts,
                "withheld": {"items_outside_view": 0, "standing_restriction_notice": False},
                "truncated": truncated, "origin": None,
            })
        except Exception as exc:
            error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
            if error is not exc:
                log_event("internal_error", "error", exception=type(exc).__name__)
            try:
                await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                      ids={"decision_id": state["decision_id"]}, fields=_closed_fields(started=started))
            except IfpError:
                pass
            error.audit_ref = opened
            raise error from None
        await rt.audit.closed(                                                                # 16
            opened, "query.closed", ids={"decision_id": state["decision_id"]},
            fields=_closed_fields(envelope_id=envelope_id, fact_count=len(facts), truncated=truncated, started=started),
            payloads=[{"kind": "envelope", "json": envelope, "subjects": []}])
        return JSONResponse(envelope)

    # -------------------------------------------------------------- POST /v1/steward/cypher (46)

    async def statuses(copy: str) -> list:
        """GET /v1/status of both instances of one copy (a refusal or no answer: no status)."""
        async def one(client: ServiceClient):
            try:
                response = await client.request("GET", "/v1/status")
            except IfpError:
                return client, None
            if response.status_code != 200:
                return client, None
            try:
                answer = response.json()
            except ValueError:
                return client, None
            return client, answer if isinstance(answer, dict) else None

        return list(await asyncio.gather(*(one(client) for client in rt.neo4j[copy])))

    async def run_on_copy(token: str, query: str, all_walls: bool, limit: int, deadline: float) -> dict:
        """The query on the ready instance with the newer load stamp; on the other ready one if
        that one started to drain meanwhile (503 slot_not_ready)."""
        order = newest_ready(await statuses("allwalls" if all_walls else "ro"))
        if not order:
            log_event("steward_copy_unavailable", "warning", copy="allwalls" if all_walls else "ro")
            raise copy_unavailable()
        for client in order:
            remaining = int(deadline - time.monotonic())
            if remaining < 1:
                raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE)
            try:
                response = await client.request(
                    "POST", "/v1/cypher", bearer=token,
                    json={"query": query, "timeout_seconds": min(remaining, settings.query_timeout_seconds),
                          "row_limit": min(limit + 1, settings.steward_row_limit)})
            except IfpError:
                log_event("steward_copy_unreachable", "warning", instance=client.audience)
                continue
            if response.status_code == 200:
                try:
                    answer = response.json()
                except ValueError:
                    raise IfpError(500, "internal_error", INTERNAL_MESSAGE) from None
                if not isinstance(answer, dict) or not isinstance(answer.get("rows"), list) \
                        or not isinstance(answer.get("columns"), list) or not isinstance(answer.get("load_stamp"), dict):
                    raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
                answer["_instance"] = client.audience
                return answer
            code = clients._error_code(response)
            log_event("steward_copy_refused", "warning", instance=client.audience, status=response.status_code, code=code)
            if response.status_code == 503 and code in ("slot_not_ready", "slot_loading", "slot_idle"):
                continue
            if response.status_code == 422 and code in ("cypher_rejected", "validation_failed"):
                raise IfpError(422, "query_not_allowed", CYPHER_NOT_ALLOWED_MESSAGE)
            if response.status_code in (403, 413, 502, 504):
                try:
                    error = response.json()["error"]
                    raise IfpError(response.status_code, error["code"], error["message"])   # passed on unchanged
                except (ValueError, KeyError, TypeError):
                    pass
            raise copy_unavailable()
        raise copy_unavailable()

    @app.post("/v1/steward/cypher")
    async def steward_cypher(request: Request, caller: Caller = Depends(require_caller(CALLER)),
                             session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        """Section 8.2 (branch 46; drawing 07, steward route). The order of section 8, with Cypher:
        3 kind steward; 6 query.opened (the text goes to audit-service in its payload, and only
        there); 7 the body; all walls; 11 policy (the free-form steward kind); the query on the
        ready steward instance with the newer load stamp, whose supervisor runs guards 1 to 4;
        the result rule: values flattened to strings and, not all walls, every row naming a
        restricted entity removed; 15 envelope, its time pair the copy's load time; 16
        query.closed."""
        started = time.monotonic()
        if settings.steward_engine != "neo4j":
            raise IfpError(404, "not_found", OTHER_ENGINE_MESSAGE)
        if session.kind != SESSION_KIND:                                                    # 3
            raise await refuse(request, caller, IfpError(403, "session_kind_not_allowed", KIND_MESSAGE))
        token, _ = bearer_token(request)
        raw = await request.body()
        body, parsed = parse_body(raw) if len(raw) <= 64 * 1024 else (None, False)
        opened = await rt.audit.opened(                                                      # 6
            "query.opened", session_token=token, ids={"operation": "steward/cypher"},
            fields={"surface": "rest", "caller": caller.identity, "instance": INSTANCE, "kind": "steward_cypher"},
            payloads=[parameters_payload(raw, body, parsed)])
        state: dict = {"decision_id": None}
        try:
            if not parsed:
                raise invalid()
            query, all_walls, limit = check_body(body, settings.steward_row_limit)          # 7
            if all_walls and not all_walls_holds(session):
                raise IfpError(403, "all_walls_not_approved", ALL_WALLS_MESSAGE)
            try:
                # request.kind steward_cypher (api/opa-policy.md; the rego gains it at
                # integration/phase-h, beside steward_sparql until 54).
                state["decision_id"] = await ask_policy(caller, session, "cypher", "steward_cypher", all_walls)  # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            deadline = started + settings.query_timeout_seconds + 5
            try:
                async with asyncio.timeout(settings.query_timeout_seconds + 5):
                    answer = await run_on_copy(token, query, all_walls, limit, deadline)
            except TimeoutError:
                raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE) from None
            columns = [str(name) for name in answer["columns"]]
            raw_rows = [row for row in answer["rows"] if isinstance(row, list) and len(row) == len(columns)]
            if len(raw_rows) != len(answer["rows"]):
                raise IfpError(500, "internal_error", INTERNAL_MESSAGE)
            if not all_walls:                                                                # the result rule
                addresses, entity_ids = restricted_addresses(await restrictions("active"))
                raw_rows = [row for row in raw_rows if not cypher_row_is_restricted(row, addresses, entity_ids)]
            truncated = bool(answer.get("truncated")) or len(raw_rows) > limit
            rows = [{name: flatten(value) for name, value in zip(columns, row)} for row in raw_rows[:limit]]
            load = answer["load_stamp"]
            loaded_at = load.get("loaded_at") if isinstance(load.get("loaded_at"), str) else None
            body_extra, fact_extra = envelope_extras(answer["_instance"])
            envelope_id = ids.new_id("env")
            facts = [{
                "fact_id": f"{envelope_id}:{number}", "statement": f"Row {number} of a steward query.",
                "subject": {"class": None, "id": None, "label": None}, "values": row,
                "provenance": dict(NO_PROVENANCE), "live": False, **fact_extra,
            } for number, row in enumerate(rows, start=1)]
            stamp = now()
            known_at = loaded_at or ts(stamp)
            envelope = sign_envelope({                                                       # 15
                "envelope_id": envelope_id, "kind": "graph", "cell": settings.ifp_cell, "region": settings.ifp_region,
                "signer": INSTANCE, "issued_at": ts(stamp), "session_id": session.sid, "run_id": session.run,
                "audit_ref": opened, "operation": dict(CYPHER_OPERATION), "build": None,
                # The copy's slice was frozen at load: every answer shows the load time.
                "time_pair": {"mode": "latest", "as_of": known_at[:10], "known_at": known_at},
                "versions": dict(versions(rt.release), mapping=None),
                "facts": facts,
                "withheld": {"items_outside_view": 0, "standing_restriction_notice": False},
                "truncated": truncated, "origin": None, **body_extra,
            })
        except Exception as exc:
            error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
            if error is not exc:
                log_event("internal_error", "error", exception=type(exc).__name__)
            try:
                await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                      ids={"decision_id": state["decision_id"]}, fields=_closed_fields(started=started))
            except IfpError:
                pass
            error.audit_ref = opened
            raise error from None
        await rt.audit.closed(                                                                # 16
            opened, "query.closed", ids={"decision_id": state["decision_id"]},
            fields=_closed_fields(envelope_id=envelope_id, fact_count=len(facts), truncated=truncated, started=started),
            payloads=[{"kind": "envelope", "json": envelope, "subjects": []}])
        return JSONResponse(envelope)

    # -------------------------------------------------------------- GET /v1/steward/restrictions (8.1)

    @app.get("/v1/steward/restrictions")
    async def steward_restrictions(request: Request, caller: Caller = Depends(require_caller(CALLER)),
                                   session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        started = time.monotonic()
        if session.kind != SESSION_KIND:                                                    # 3
            raise await refuse(request, caller, IfpError(403, "session_kind_not_allowed", KIND_MESSAGE))
        if session.flags.get("oversight") is not True:                                     # the second barrier
            raise await refuse(request, caller, IfpError(403, "oversight_session_required", OVERSIGHT_MESSAGE))
        token, _ = bearer_token(request)
        query = dict(request.query_params)
        opened = await rt.audit.opened(                                                      # 6
            "query.opened", session_token=token, ids={"operation": "steward/restriction_list"},
            fields={"surface": "rest", "caller": caller.identity, "instance": INSTANCE, "kind": "restriction_list"},
            payloads=[{"kind": "parameters", "json": {"state": query.get("state", "active")}
                       if set(query) <= {"state"} else {"refused": True}}])
        state: dict = {"decision_id": None}
        try:
            listed_state = query.get("state", "active")
            if set(query) - {"state"} or len(request.query_params.getlist("state")) > 1 \
                    or listed_state not in ("active", "all"):
                raise invalid()                                                              # 7
            try:
                state["decision_id"] = await ask_policy(caller, session, "restriction_list", "restriction_list",
                                                        False)                               # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            answer = await restrictions(listed_state)
        except Exception as exc:
            error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
            try:
                await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                      ids={"decision_id": state["decision_id"]},
                                      fields=_closed_fields(kind=None, started=started))
            except IfpError:
                pass
            error.audit_ref = opened
            raise error from None
        await rt.audit.closed(opened, "query.closed", ids={"decision_id": state["decision_id"]},    # 16
                              fields=_closed_fields(kind=None, fact_count=len(answer["items"]), started=started))
        return JSONResponse({**answer, "audit_ref": opened})

    return app


def versions(release: dict) -> dict:
    """The envelope's `versions`: no contract file for the free-form route; the steward mapping's
    fingerprint when release.json lists it."""
    files = release.get("files") or {}
    parts = release.get("parts") or {}
    return {"contract": "free-form", "ontology": release.get("ontology_version"),
            "mapping": files.get("ontop/steward/mapping.obda") or parts.get("mappings"),
            "policy": parts.get("policy"), "release": release.get("release")}


async def record_release(rt: StewardRuntime, sleep=asyncio.sleep) -> None:
    """release.loaded at every start, tried again until audit-service takes it."""
    pause = RELEASE_RETRY_FIRST_SECONDS
    fields = {name: rt.release[name] for name in
              ("release", "ontology_version", "compiler_version", "parts", "contract_versions")}
    while True:
        try:
            audit_ref = await rt.audit.release_loaded(fields)
            rt.released = True
            log_event("release_recorded", audit_ref=audit_ref, release=fields["release"])
            return
        except IfpError:
            log_event("release_not_recorded", "warning", retry_in=pause)
        await sleep(pause)
        pause = min(pause * 2, RELEASE_RETRY_MAX_SECONDS)


# ------------------------------------------------------------------ start-up


def read_keys(settings) -> KeySet:
    try:
        keyset = KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        keys.own_private_key("assertion", settings.ifp_keys_dir)
        keys.own_private_key("envelope", settings.ifp_keys_dir)
    except Exception as exc:
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    cell = settings.ifp_cell
    for kid, what in ((f"{cell}.session-service.session", "the session key of session-service"),
                      (f"{cell}.{INSTANCE}.envelope", "this instance's envelope key")):
        if keyset.find(kid) is None:
            raise StartProblem(f"the public key set has no {what} (public/keys.json).")
    return keyset


def read_release(folder: str = GENERATED_DIR) -> dict:
    try:
        release = load_release(os.path.join(folder, "release.json"))
    except FileNotFoundError:
        raise StartProblem(f"{folder}/release.json is missing. The generated files are baked into the image.") from None
    except (OSError, ValueError) as exc:
        raise StartProblem(f"{exc}. The generated files are baked into the image.") from None
    if not os.path.isfile(os.path.join(folder, "policy", "data.json")):
        raise StartProblem(f"{folder}/policy/data.json is missing. The generated files are baked into the image.")
    return release


def build_steward_runtime(settings, folder: str = GENERATED_DIR) -> StewardRuntime:
    keyset = read_keys(settings)
    release = read_release(folder)
    timeout = settings.query_timeout_seconds + 5
    log_event("start_prepared", release=release.get("release"), mode="steward", engine=settings.steward_engine)
    return StewardRuntime(
        settings=settings, keyset=keyset, release=release, audit=AuditClient(settings.audit_url),
        session_client=service_client("session-service", settings.session_url),
        registry=service_client("registry-api", settings.registry_url),
        policy=clients.Policy(settings.opa_url),
        ontop=ServiceClient("ontop-steward", settings.steward_ontop_url, timeout=timeout),
        ontop_allwalls=ServiceClient("ontop-steward-allwalls", settings.steward_allwalls_ontop_url, timeout=timeout),
        neo4j=neo4j_clients(settings, timeout) if settings.steward_engine == "neo4j" else None,
    )


def neo4j_clients(settings, timeout: float) -> dict:
    """The four steward instances (branch 46). The assertion audience is the instance's identity,
    the host name of its URL without the cell: neo4j-steward-a-eu -> neo4j-steward-a."""
    from urllib.parse import urlsplit

    def pair(urls: str, prefix: str) -> tuple:
        clients_ = []
        for letter, url in zip("ab", (u.strip() for u in urls.split(",") if u.strip())):
            host = urlsplit(url).hostname or ""
            identity = f"{prefix}-{letter}"
            if host not in (identity, f"{identity}-{settings.ifp_cell}"):
                raise StartProblem(f"the steward instance URL {url} is not {identity} (STEWARD_*NEO4J_URLS, a then b).")
            clients_.append(ServiceClient(identity, url, timeout=timeout))
        return tuple(clients_)

    return {"ro": pair(settings.steward_neo4j_urls, "neo4j-steward"),
            "allwalls": pair(settings.steward_allwalls_neo4j_urls, "neo4j-steward-allwalls")}


def build_steward_app(settings):
    setup_logging()
    return create_steward_app(build_steward_runtime(settings))
