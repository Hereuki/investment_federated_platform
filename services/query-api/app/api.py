"""query-api-<cell> in mode agents: EP3 over REST and MCP (api/query-api.md). The same
application is systems-query-<cell> in mode systems (PROFILES below; app/systems.py).

Every path but health goes through the sequence of section 4, in its order:

     1  service assertion                 ifp_common.deps.require_caller
     2  session token                     ifp_common.deps.require_session (checks 1-6 of tokens.md 3.3)
     3  session kind fits the instance    here: 403 session_kind_not_allowed, call.refused
     4  session open                      require_session(check_open=True): GET /v1/sessions/{sid}/state
     5  contract and operation            here: 404 not_found, call.refused
     6  query.opened                      the parameters as an encrypted payload; its id is audit_ref
     7  parameters                        the input schema of the OpenAPI document, then the encoders
     9  build                             POST /v1/builds/resolve; the build's credential file
    10  staleness                         latest only: published_at within max_build_age_hours
    11  policy                            opa, ifp/query/allow
    12  identity probe                    SQL as the build's reader, then the SPARQL ASK on the slot
                                          (a contract on Neo4j: the SQL form on staging only)
    13  run                               the filled template on the build's slot (or its stored SQL,
                                          QUERY_ENGINE=translated_sql); a contract on Neo4j
                                          (QUERY_ENGINE_<CONTRACT>=neo4j): POST /v1/run on the
                                          build's Neo4j slot, by template id, parameters bound;
                                          a platform operation reads the build's tables (or catalog-api)
    14  restrictions                      the registry's restricted entities of step 9 (or its list)
    15  envelope                          shaped and signed (tokens.md 4)
    16  query.closed                      only then is the envelope returned

(Step 8 is the own rule of latest_value, a platform operation.) Failures of steps 1 to 5 are
written as call.refused, every failure from step 7 on as query.closed with outcome refused or
error, so that each query.opened has its pair.

Built in branch 45 (drawing 07): the engine switch per contract (app/engine.py), step 13 on a
Neo4j slot (app/graph.py), the kinds traversal and algorithm with their budget
(operation_budget_seconds; look-ups keep QUERY_TIMEOUT_SECONDS), the algorithm lock
(app/algolock.py), the deny expansion sent as $deny for those two kinds only, 409
derived_withheld for a build-time derived answer (FastRP) on a build that holds an entity
restricted now, restriction_check on stored envelopes through the registry's membership record,
decimals restored from scaled integers, the marks derived and model-derived, the calls per
session and per person in the policy input, and the receipt fields of query.closed.

Built in branch 18: the template operations of the agent contracts (REST), the OpenAPI
document of the caller's own contract, and restriction_check. Built in branch 26: the MCP
surface (app/mcp_surface.py: the official SDK, stateless, revision 2026-07-28; the same
`perform` as REST) and its metadata document, and the platform operations semantic_search,
series_at and catalog_lookup. Built in branch 27: request_build (app/build_requests.py,
api/query-api.md 6.4), on REST and as an MCP tool. Built in branch 30: latest_value
(app/live.py, 6.3), on both surfaces. Answered 501 not_implemented after the credential checks
until its branch: the other-region form of a total (34).
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import decimal
import json
import os
import time
import urllib.parse
from dataclasses import dataclass, field

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response

from ifp_common import ids
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, request_path, require_caller, require_session
from ifp_common.envelope import marks_of, sign_envelope, verify_envelope
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from ifp_common import templates as ifp_templates

from app import build_requests, clients, graph, live, shaping
from app.engine import NEO4J_ONLY_KINDS
from app.generated import OTHER_REGION_SUFFIX, Generated
from app.mcp_surface import MAX_POST_BYTES as MCP_MAX_POST_BYTES
from app.mcp_surface import PROTOCOL as MCP_PROTOCOL
from app.mcp_surface import McpSurface, parse_message

INSTANCE = "query-api"
SESSION_KIND = "agent"
NOT_FOUND_MESSAGE = "Nothing was found at this address."
KIND_MESSAGE = "This kind of session is not served here."
NOT_ALLOWED_MESSAGE = "This caller is not allowed to call this service."
STALE_MESSAGE = "The view is older than this agent allows."
NOT_IMPLEMENTED_MESSAGE = "This operation is not built yet in this instance."
INTERNAL_MESSAGE = "An internal error occurred."
ENVELOPE_INVALID_MESSAGE = "A result could not be verified."
FOREIGN_MESSAGE = "A result belongs to another session."
DERIVED_WITHHELD_MESSAGE = ("This answer is derived from the whole view, and the view holds an entity that is "
                            "restricted now, so it is withheld.")
# The kind the policy engine is asked with, by the template's kind (api/opa-policy.md 6.1).
POLICY_KIND_OF_TEMPLATE = {"graph": "template", "traversal": "traversal", "algorithm": "algorithm"}
# The marks of a derived fact (tokens.md 4.4): a query-time derived value, and embedding similarity.
MARKS = ("derived", "model-derived")
# The Ontop version of a template's engine field when its stored SQL does not name it (until 54).
ONTOP_VERSION = "5.5.0"
STOPPED_STATEMENT = {"budget": "Stopped at the budget, {n} steps reached.",
                     "node_cap": "Stopped at the node cap, {n} steps reached."}
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0
MAX_CHECK_BODY_BYTES = 4 * 1024 * 1024
SESSION_CLAIMS_FOR_POLICY = ("sid", "kind", "sub_type", "roles", "agent", "projection", "contract", "holder",
                             "wall_scope", "walls", "all_walls", "region", "purpose", "tp", "flags")
BUILD_FIELDS_FOR_POLICY = ("build_id", "projection", "wall_scope", "region", "status", "time_mode", "as_of",
                           "known_at")

# The branch that builds what is answered 501 today.
LATER: dict[str, int] = {}
# The envelope kind of each platform operation (5.1).
PLATFORM_KINDS = {"semantic_search": "search", "series_at": "series", "catalog_lookup": "catalog",
                  "latest_value": "live", "request_build": None}

# The instances this application can be (api/query-api.md, section 2), by QUERY_API_MODE:
# identity (= audience name = envelope signer), the session kind it accepts, the callers of the
# contract paths (OpenAPI document, MCP, other region) and the callers of an operation.
# The systems instance adds and removes a few paths of its own (app/systems.py).
PROFILES = {
    "agents": (INSTANCE, SESSION_KIND, ("agent-*",), ("agent-*", "ask-service")),
    "systems": ("systems-query", "system", ("sys-*",), ("sys-*",)),
}


@dataclass
class Runtime:
    settings: object
    generated: Generated
    keyset: KeySet
    audit: object
    session_client: object
    registry: clients.Registry
    policy: clients.Policy
    slots: clients.Slots
    build_db: clients.BuildDb
    embedding: clients.Embedding | None = None
    catalog: clients.Catalog | None = None
    http: httpx.AsyncClient | None = None
    released: bool = False
    tasks: list = field(default_factory=list)
    live_check: object = None  # async () -> bool; replaced in the tests
    live_db: object = None  # app.live.LiveDb, made at first use; replaced in the tests
    # branch 45 (drawing 07): the engine of every served contract, and the Neo4j path
    engines: dict = field(default_factory=dict)
    graph_caps: dict | None = None
    graph_slots: object = None      # app.graph.GraphSlots
    algorithm_lock: object = None   # app.algolock.AlgorithmLock
    graph_calls: object = None      # app.calls.CallCounter


class _SlotMoved(IfpError):
    """The slot answered 409 build_identity_mismatch: it serves another build than the registry
    named (a switch between step 9 and step 13). The request resolves once more."""


# ------------------------------------------------------------------ small helpers


def _plain(value):
    """A parsed request body as the audit payload: a decimal as text (no float is signed)."""
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _no_constant(name: str):
    raise ValueError("NaN and Infinity are not JSON")


def parse_body(raw: bytes):
    """The request body as JSON (floats as Decimal, so no value passes through binary floating
    point). Returns (value, ok)."""
    if not raw:
        return None, False
    try:
        return json.loads(raw.decode("utf-8"), parse_float=decimal.Decimal, parse_constant=_no_constant), True
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None, False


def parameters_payload(raw: bytes, body, ok: bool) -> dict:
    """The payload of query.opened, kind parameters: the request body as it came, as JSON
    when it is JSON, as text otherwise (both are encrypted under the person's key)."""
    if ok:
        return {"kind": "parameters", "json": _plain(body)}
    if len(raw) > shaping.MAX_BODY_BYTES:
        return {"kind": "parameters", "text": f"(a request body of {len(raw)} bytes, not kept)"}
    return {"kind": "parameters", "text": raw.decode("utf-8", "replace")}


def _closed_fields(*, envelope_id=None, kind="graph", fact_count=0, truncated=False, template_version=None,
                   started: float, notice: bool = False, receipt: dict | None = None) -> dict:
    fields = {
        "envelope_id": envelope_id,
        "kind": kind,
        "fact_count": fact_count,
        "truncated": truncated,
        "template_version": template_version,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "standing_restriction_notice": notice,
    }
    if receipt:
        # The receipt (api/audit-service.md 5.2, from branch 45): engine, engine_version,
        # gds_version, slot_identity, seed, completion_state, steps_reached, caps. Codes and
        # numbers only: never a parameter, a deny id or a value.
        fields.update(receipt)
    return fields


def receipt_of(engine: dict | None, completion: dict | None, caps: dict | None) -> dict:
    """The receipt fields of query.closed for an answer of a slot."""
    engine = engine or {}
    return {"engine": engine.get("name"), "engine_version": engine.get("version"), "gds_version": engine.get("gds"),
            "slot_identity": engine.get("slot"), "seed": engine.get("seed"),
            "completion_state": (completion or {}).get("state"), "steps_reached": (completion or {}).get("steps_reached"),
            "caps": caps}


def with_branch_45_fields(facts: list) -> list:
    """Every fact of an envelope made from branch 45 carries `marks` and `provenance.walls`
    (tokens.md 4.4): [] and null unless the Neo4j path set them."""
    for fact in facts:
        fact.setdefault("marks", [])
        fact["provenance"].setdefault("walls", None)
    return facts


def uses_embedding(template: dict) -> bool:
    """An answer from the stored FastRP vectors: the algorithm `cosine` (generated-layout.md 4.4)."""
    return template.get("kind") == "algorithm" and ((template.get("algorithm") or {}).get("name") == "cosine")


def marks_of_template(template: dict) -> list[str]:
    """tokens.md 4.4: every fact of a traversal or algorithm is `derived`; an embedding similarity
    also `model-derived`; a look-up's facts carry none."""
    if template.get("kind") not in NEO4J_ONLY_KINDS:
        return []
    return ["derived", "model-derived"] if uses_embedding(template) else ["derived"]


def ontop_engine(template: dict, build: dict) -> dict | None:
    """The envelope's `engine` of an answer of an Ontop slot (until branch 54); null for the
    stored SQL of the fall-back, which uses no slot."""
    if not build.get("slot_identity"):
        return None
    version = (template.get("translated_sql") or {}).get("ontop_version") or ONTOP_VERSION
    return {"name": "ontop", "version": version, "gds": None, "slot": build["slot_identity"], "seed": None}


def graph_facts(template: dict, answer, envelope_id: str, build_facts, build: dict, resolved: dict):
    """The facts of a Neo4j slot's answer: decimals restored, the output filter (step 14), the
    marks and provenance.walls of a derived fact, and for a stopped traversal its own last fact
    ("Stopped at the budget, N steps reached.")."""
    result_template = template
    if "limit" not in template["result"]:  # a traversal has no limit: its node cap bounds it
        result_template = dict(template, result=dict(template["result"], limit=template.get("node_cap") or 0))
    try:
        bindings, walls = graph.bindings_of_rows(result_template, answer.columns, answer.rows)
        facts, truncated, entities = shaping.shape_facts(result_template, bindings, envelope_id, build_facts.stamps,
                                                         build["synthetic"])
    except shaping.RowRefused as refused:
        log_event("total_row_refused", "error", ids={"build_id": build["build_id"]}, rule=str(refused))
        raise IfpError(500, "internal_error", INTERNAL_MESSAGE) from None
    except (ValueError, TypeError, KeyError):
        log_event("slot_answer_invalid", "error", ids={"build_id": build["build_id"]})
        raise IfpError(500, "internal_error", INTERNAL_MESSAGE) from None
    marks = marks_of_template(template)
    for fact, fact_walls in zip(facts, walls):
        fact["marks"] = list(marks)
        fact["provenance"]["walls"] = fact_walls if marks else None
    facts, entities = shaping.without_restricted(facts, entities, shaping.restricted_ids(resolved["restricted_entities"]),
                                                 envelope_id)
    completion = answer.completion
    if completion is not None and completion["state"] == "stopped":
        facts.append({
            "fact_id": f"{envelope_id}:{len(facts) + 1}",
            "statement": STOPPED_STATEMENT[completion["reason"]].format(n=completion["steps_reached"]),
            "subject": {"class": None, "id": None, "label": None},
            "values": {},
            "provenance": {"data_product": None, "owner": None, "valid_from": None, "valid_to": None,
                           "known_at": None, "quality_score": None, "freshness_ok": True,
                           "synthetic": bool(build["synthetic"]), "walls": None},
            "live": False,
            "marks": [],
        })
        entities.append([])
    return facts, truncated, entities


def _outcome(error: IfpError) -> str:
    return "error" if error.status >= 500 or error.code == "build_identity_mismatch" else "refused"


def _parse_ts(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


# ------------------------------------------------------------------ the application


def create_agents_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    settings = rt.settings
    generated = rt.generated
    # The instance this application is (PROFILES). These local names shadow the module's
    # defaults of the agents instance, so every step below uses the running instance's own.
    INSTANCE, SESSION_KIND, CALLERS, OPERATION_CALLERS = PROFILES[settings.query_api_mode]  # noqa: N806

    # -------------------------------------------------------------- health (5.7)

    async def keys_ready() -> bool:
        cell = settings.ifp_cell
        return all(rt.keyset.find(kid) is not None for kid in
                   (f"{cell}.session-service.session", f"{cell}.{INSTANCE}.envelope", f"{cell}.{INSTANCE}.assertion"))

    async def generated_ready() -> bool:
        return bool(generated.served)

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

    async def build_creds_ready() -> bool:
        return os.path.isdir(settings.build_creds_dir) and os.access(settings.build_creds_dir, os.R_OK | os.X_OK)

    async def live_db_ready() -> bool:
        if rt.live_check is not None:
            return bool(await rt.live_check())
        import psycopg

        try:
            async with await psycopg.AsyncConnection.connect(
                host=settings.live_db_host, dbname=settings.live_db_name, user="live_reader",
                password=settings.ifp_pw_live_reader.get_secret_value(), connect_timeout=2, autocommit=True,
            ) as connection:
                await connection.execute("SELECT 1")
            return True
        except psycopg.Error:
            return False

    app = create_app(settings, ready_checks={
        "keys": keys_ready, "generated": generated_ready, "session_service": session_ready,
        "policy": policy_ready, "audit": audit_ready, "registry": registry_ready,
        "build_creds": build_creds_ready,
        **({"live_db": live_db_ready} if settings.query_api_mode == "agents" else {}),  # 5.7: agents only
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
            async with inner(application), app.state.mcp_surface.run():
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            rt.tasks.clear()
            for closer in (rt.audit.aclose, rt.registry.aclose, rt.policy.aclose, rt.slots.aclose,
                           getattr(rt.session_client, "aclose", None), getattr(rt.embedding, "aclose", None),
                           getattr(rt.catalog, "aclose", None), getattr(rt.graph_slots, "aclose", None),
                           getattr(rt.algorithm_lock, "aclose", None)):
                if closer is not None:
                    with contextlib.suppress(Exception):
                        await closer()
            await rt.http.aclose()
            rt.http = None

    app.router.lifespan_context = lifespan

    # -------------------------------------------------------------- steps 3 and 5

    async def refuse(request: Request, caller: Caller, error: IfpError) -> IfpError:
        """A refusal of step 3 or 5, written as call.refused (assertion only). The call is
        refused whether or not the event can be written."""
        fields = {"caller": caller.identity, "path": request_path(request), "method": request.method}
        if len(fields["path"]) > 200 or not all(ch.isalnum() or ch in "_.:/@+=,#-" for ch in fields["path"]):
            fields["path"] = None
        log_event("call_refused", "warning", code=error.code, caller=caller.identity)
        try:
            error.audit_ref = await rt.audit.event("call.refused", outcome="refused", reason_code=error.code,
                                                   fields=fields)
        except IfpError:
            pass
        return error

    async def credentials_and_contract(request: Request, caller: Caller, session: SessionClaims,
                                       contract: str, operation: str | None) -> str | None:
        """Steps 3 and 5. Returns the kind of the operation ('template' or 'platform'), or None
        when no operation is named."""
        if session.kind != SESSION_KIND:
            raise await refuse(request, caller, IfpError(403, "session_kind_not_allowed", KIND_MESSAGE))
        if contract != session.contract or contract not in generated.served:
            raise await refuse(request, caller, IfpError(404, "not_found", NOT_FOUND_MESSAGE))
        if operation is None:
            return None
        kind = generated.operation_kind(contract, operation)
        if kind is None:
            raise await refuse(request, caller, IfpError(404, "not_found", NOT_FOUND_MESSAGE))
        return kind

    # -------------------------------------------------------------- steps 9 to 13

    async def resolve(session: SessionClaims, engine: str = "ontop") -> dict:
        """Step 9: the build, its slot (its Ontop slot, or its Neo4j slot for a contract on
        Neo4j) and the credential file."""
        try:
            answer = await rt.registry.resolve(session.projection, session.wall_scope, session.tp)
        except clients.NoLiveBuild:
            if session.tp.get("mode") == "fixed":
                raise IfpError(409, "no_build_for_time_pair", clients.NO_BUILD_MESSAGE) from None
            raise clients.build_unavailable() from None
        build = answer["build"]
        if build.get("graph_slot_no" if engine == "neo4j" else "slot_no") is None:
            raise clients.build_unavailable()
        return answer

    def check_labels(build: dict, session: SessionClaims) -> None:
        """What the registry says of the build must be the session's: projection, wall scope,
        region, live, and the session's time pair. Otherwise the registry points at another
        build: refused as an identity mismatch, with the alarm."""
        same = (build["projection"] == session.projection and build["wall_scope"] == session.wall_scope
                and build["region"] == session.region and build["status"] == "live"
                and build["time_mode"] == session.tp.get("mode"))
        if same and session.tp.get("mode") == "fixed":
            same = build["as_of"] == session.tp.get("as_of") and build["known_at"] == session.tp.get("known_at")
        if not same:
            raise alarm(build["build_id"], session, "registry")

    def check_age(build: dict, contract: dict, session: SessionClaims) -> None:
        """Step 10 (latest only)."""
        if session.tp.get("mode") != "latest":
            return
        hours = int((contract.get("guarantees") or {}).get("max_build_age_hours") or 0)
        if hours and now() - _parse_ts(build["published_at"]) > datetime.timedelta(hours=hours):
            raise IfpError(409, "build_too_stale", STALE_MESSAGE)

    def alarm(build_id: str, session: SessionClaims, form: str) -> IfpError:
        log_event("build_identity_alarm", "error", ids={"build_id": build_id, "session_id": session.sid},
                  form=form)
        return clients.identity_mismatch()

    async def ask_policy(caller: Caller, session: SessionClaims, contract: str, operation: str, kind: str,
                         build: dict | None, surface: str = "rest", counts: dict | None = None) -> str:
        """Step 11, with exactly the input fields of api/opa-policy.md 6.1. For the kinds
        traversal and algorithm also request.graph_calls_in_session and
        request.algorithm_calls_by_person_last_hour (app/calls.py; this call not counted)."""
        request_fields = {"contract": contract, "operation": operation, "kind": kind, "surface": surface,
                          "all_walls": False}
        if counts is not None:
            request_fields.update(counts)
        opa_input = {
            "cell": settings.ifp_cell, "region": settings.ifp_region, "instance": INSTANCE,
            "caller": caller.identity,
            "session": {name: session.raw.get(name) for name in SESSION_CLAIMS_FOR_POLICY},
            "request": request_fields,
            "build": None if build is None else {name: build.get(name) for name in BUILD_FIELDS_FOR_POLICY},
        }
        return await rt.policy.decide(opa_input)

    async def slot_call(build: dict, token: str, query: str, deadline: float) -> clients.SlotAnswer:
        remaining = int(deadline - time.monotonic())
        if remaining < 1:
            raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE)
        try:
            return await rt.slots.sparql(build, token, query, remaining)
        except IfpError as error:
            if error.code == "build_identity_mismatch":
                raise _SlotMoved(409, "build_identity_mismatch", clients.IDENTITY_MESSAGE) from None
            raise

    async def run_graph(*, caller, session, token, contract, operation, template, parameters, state):
        """Steps 9 to 13 for a template of a contract on Neo4j (api/query-api.md 4, 4.3, 4.4).
        Returns (resolved answer, build facts, the slot's answer).

        Step 12 is the SQL identity probe on the staging schema only (every compiled Cypher
        matches :Build, and the supervisor re-checks :Build). Step 12a, for a traversal or an
        algorithm: the call caps (429 graph_call_cap_reached), the deny expansion (sent as `deny`
        inside the call only), the embedding check for an answer from the FastRP vectors (409
        derived_withheld when the build's membership holds an entity restricted now, or has no
        record), and for an algorithm the cell's lock, released only after the supervisor's
        answer confirmed the end. A slot that serves another build is asked once more after a new
        look-up, as on Ontop."""
        contract_doc = generated.contracts[contract]
        kind = template.get("kind", "graph")
        caps = rt.graph_caps or {}
        heavy = kind in NEO4J_ONLY_KINDS
        timeout = int(caps.get("graph_budget_seconds", 20)) if heavy else settings.query_timeout_seconds
        for attempt in (1, 2):
            resolved = await resolve(session, "neo4j")                          # 9
            build = resolved["build"]
            state["build_id"] = build["build_id"]
            check_labels(build, session)
            creds = clients.read_credentials(settings.build_creds_dir, build["build_id"])
            check_age(build, contract_doc, session)                             # 10
            counts = rt.graph_calls.counts(session.sid, session.sub, kind) if heavy else None
            state["decision_id"] = None
            try:
                state["decision_id"] = await ask_policy(caller, session, contract, operation,
                                                        POLICY_KIND_OF_TEMPLATE.get(kind, "template"), build,
                                                        state.get("surface", "rest"), counts=counts)  # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            expected = (build["build_id"], session.projection, session.wall_scope, session.region)
            facts = await rt.build_db.read(creds, generated.probe["sql"])        # 12, on staging only
            if facts.identity != [expected]:
                raise alarm(build["build_id"], session, "sql")
            try:
                bound = ifp_templates.bind(template, parameters)
            except ValueError:
                raise shaping.validation_failed() from None
            deny = None
            if heavy:                                                            # 12a
                if attempt == 1 and rt.graph_calls.reached(counts, kind, caps):
                    raise IfpError(429, "graph_call_cap_reached", clients.GRAPH_CALL_CAP_MESSAGE)
                restricted = shaping.restricted_ids(resolved["restricted_entities"])
                deny = await rt.build_db.deny_expansion(creds, generated.deny_expansion(contract), restricted)
                if uses_embedding(template):
                    membership = await rt.registry.restricted_membership([build["build_id"]])
                    if membership.get(build["build_id"]) is not False:          # true, or null: fail closed
                        raise IfpError(409, "derived_withheld", DERIVED_WITHHELD_MESSAGE)
                if attempt == 1:
                    rt.graph_calls.add(session.sid, session.sub, kind)
            held = None
            if kind == "algorithm":
                held = await rt.algorithm_lock.acquire(creds)                   # the cell's lock
            call_started = rt.algorithm_lock.clock() if held is not None else 0.0
            confirmed = False
            try:
                answer = await rt.graph_slots.run(build, token, generated.template_id(contract, operation),
                                                  bound, timeout, deny)          # 13
                confirmed = answer.ended
            except graph.GraphCallFailed as error:
                confirmed = error.ended
                if error.code == "build_identity_mismatch":
                    if attempt == 1:
                        log_event("slot_moved_resolving_again", "warning", ids={"build_id": build["build_id"]})
                        continue
                    raise alarm(build["build_id"], session, "slot") from None
                raise IfpError(error.status, error.code, error.message) from None
            finally:
                del deny
                if held is not None:
                    await held.release(confirmed=confirmed,
                                       hold_until=call_started + timeout + graph.CONFIRM_EXTRA_SECONDS)
            if answer.engine.get("slot") is None:
                answer.engine["slot"] = graph.slot_identity(build)
            state["receipt"] = receipt_of(answer.engine, answer.completion, {
                "budget_seconds": timeout, "node_cap": template.get("node_cap"), "size_rule": template.get("size_rule")})
            return resolved, facts, answer
        raise alarm(state.get("build_id") or "", session, "slot")  # not reached

    async def run_template(*, caller, session, token, contract, operation, template, parameters, state, deadline):
        """Steps 9 to 13 for a template. Returns (resolved answer, build facts, bindings).
        A slot that serves another build than the registry named is asked once more after a
        new look-up (a switch between the look-up and the query); a second mismatch is refused."""
        contract_doc = generated.contracts[contract]
        for attempt in (1, 2):
            resolved = await resolve(session)                                   # 9
            build = resolved["build"]
            state["build_id"] = build["build_id"]
            check_labels(build, session)
            creds = clients.read_credentials(settings.build_creds_dir, build["build_id"])
            check_age(build, contract_doc, session)                             # 10
            state["decision_id"] = None
            try:
                state["decision_id"] = await ask_policy(caller, session, contract, operation, "template", build,
                                                        state.get("surface", "rest"))  # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            expected = (build["build_id"], session.projection, session.wall_scope, session.region)
            facts = await rt.build_db.read(creds, generated.probe["sql"])        # 12, SQL form
            if facts.identity != [expected]:
                raise alarm(build["build_id"], session, "sql")
            platform = shaping.platform_values(*expected)
            try:
                if settings.query_engine == "translated_sql":
                    values = dict(platform)
                    values.update(parameters)
                    bindings = await rt.build_db.run_translated(creds, template["translated_sql"], values)  # 13
                else:
                    ask = await slot_call(build, token, shaping.fill(generated.probe, {}, platform), deadline)  # 12
                    if ask.document.get("boolean") is not True:
                        raise alarm(build["build_id"], session, "sparql")
                    answer = await slot_call(build, token, shaping.fill(template, parameters, platform), deadline)  # 13
                    bindings = (answer.document.get("results") or {}).get("bindings")
                    if not isinstance(bindings, list):
                        raise clients.build_unavailable()
            except _SlotMoved:
                if attempt == 1:
                    log_event("slot_moved_resolving_again", "warning", ids={"build_id": build["build_id"]})
                    continue
                raise alarm(build["build_id"], session, "slot") from None
            return resolved, facts, bindings
        raise alarm(state.get("build_id") or "", session, "slot")  # not reached

    # -------------------------------------------------------------- steps 9 to 13 of a platform operation

    async def build_and_probe(*, caller, session, contract, operation, state) -> tuple[dict, clients.BuildFacts, dict, tuple]:
        """Steps 9 to 12 for a platform operation that reads the build's tables (semantic_search,
        series_at): the build, its labels, the credential file, the age, the policy (kind
        platform, with the build) and the SQL form of the identity probe. These operations do not
        go through the slot, so the ASK form is not sent (4.1). The build resolves with the
        contract's engine: a switched contract's build has a Neo4j slot and no Ontop slot."""
        resolved = await resolve(session, rt.engines.get(contract, "ontop"))      # 9
        build = resolved["build"]
        state["build_id"] = build["build_id"]
        check_labels(build, session)
        creds = clients.read_credentials(settings.build_creds_dir, build["build_id"])
        check_age(build, generated.contracts[contract], session)                  # 10
        try:
            state["decision_id"] = await ask_policy(caller, session, contract, operation, "platform", build,
                                                    state["surface"])              # 11
        except IfpError as error:
            state["decision_id"] = getattr(error, "decision_id", None)
            raise
        expected = (build["build_id"], session.projection, session.wall_scope, session.region)
        facts = await rt.build_db.read(creds, generated.probe["sql"])            # 12, SQL form
        if facts.identity != [expected]:
            raise alarm(build["build_id"], session, "sql")
        return resolved, facts, creds, expected

    async def run_search(*, caller, session, contract, parameters, state, envelope_id) -> dict:
        """semantic_search (6.1): the text is embedded after the policy decision and after
        query.opened (api/embedding.md 5), then the build's chunks are searched as its reader."""
        resolved, build_facts, creds, expected = await build_and_probe(
            caller=caller, session=session, contract=contract, operation="semantic_search", state=state)
        vector = await rt.embedding.embed(parameters["text"])
        restricted = shaping.restricted_ids(resolved["restricted_entities"])
        classes = shaping.class_forms(parameters["subject_class"]) if parameters.get("subject_class") else None
        rows = await rt.build_db.search(creds, expected, vector, profile=parameters.get("profile"),
                                        subject_classes=classes, restricted=restricted,
                                        limit=int(parameters.get("limit", 5)))          # 13, 14 (before the limit)
        build = resolved["build"]
        facts, entities = shaping.search_facts(rows, envelope_id, build_facts.stamps, build["synthetic"],
                                               restricted)                              # 14 (again)
        return {"kind": "search", "resolved": resolved, "build_facts": build_facts, "facts": facts,
                "entities": entities, "truncated": False}

    async def run_series(*, caller, session, contract, parameters, state, envelope_id) -> dict:
        """series_at (6.2): the series' points of the build's tick_slice, newest first."""
        resolved, build_facts, creds, expected = await build_and_probe(
            caller=caller, session=session, contract=contract, operation="series_at", state=state)
        limit = int(parameters.get("limit", 30))
        rows = await rt.build_db.series(creds, expected, parameters["series"], date_from=parameters.get("from"),
                                        date_to=parameters.get("to"), limit=limit + 1)    # 13
        build = resolved["build"]
        facts, truncated, entities = shaping.series_facts(
            rows, limit, envelope_id, build_facts.stamps, build["synthetic"],
            shaping.restricted_ids(resolved["restricted_entities"]))                    # 14
        return {"kind": "series", "resolved": resolved, "build_facts": build_facts, "facts": facts,
                "entities": entities, "truncated": truncated}

    async def run_catalog(*, caller, session, token, contract, parameters, state, envelope_id) -> dict:
        """catalog_lookup (6.5): no build (steps 9, 10 and 12 are skipped); the policy without a
        build; catalog-api with the caller's session token (it filters by the token's walls);
        then step 14 with the registry's restriction list, as for every operation without a
        build."""
        try:
            state["decision_id"] = await ask_policy(caller, session, contract, "catalog_lookup", "platform", None,
                                                    state["surface"])              # 11
        except IfpError as error:
            state["decision_id"] = getattr(error, "decision_id", None)
            raise
        kind, product, term = parameters["kind"], parameters.get("product"), parameters.get("term")
        quoted = urllib.parse.quote(product or "", safe="")
        if kind in ("data_product", "quality", "freshness"):
            answer = await rt.catalog.get(f"/v1/products/{quoted}", token)          # 13
        elif kind == "lineage":
            answer = await rt.catalog.get(f"/v1/products/{quoted}/lineage", token, {"depth": "1"})
        elif kind == "glossary_term":
            answer = await rt.catalog.get(f"/v1/glossary/{urllib.parse.quote(term or '', safe=':')}", token)
        elif kind == "quality_below_target":
            answer = await rt.catalog.products(token, "below_quality_target")
        else:  # stale
            answer = await rt.catalog.products(token, "stale")
        try:
            facts = shaping.catalog_facts(kind, answer, envelope_id, product)
        except (AttributeError, TypeError, KeyError):
            log_event("catalog_answer_invalid", "error")
            raise clients.catalog_unavailable() from None
        listing = await rt.registry.restrictions()                                  # 14
        facts, _ = shaping.without_restricted(facts, [[] for _ in facts], shaping.restricted_ids(listing["entities"]),
                                              envelope_id)
        today = now()
        return {"kind": "catalog", "resolved": None, "build_facts": None, "facts": facts,
                "entities": [[] for _ in facts], "truncated": False,
                "time_pair": {"mode": "latest", "as_of": today.date().isoformat(), "known_at": ts(today)}}

    def check_platform_parameters(operation: str, parameters: dict) -> None:
        """The rules of section 6 a schema cannot state: catalog_lookup names a product for the
        first four kinds and a term for glossary_term, and nothing else; series_at's dates are
        in order."""
        if operation == "catalog_lookup":
            kind = parameters["kind"]
            needs = {"data_product": "product", "quality": "product", "freshness": "product", "lineage": "product",
                     "glossary_term": "term"}.get(kind)
            for name in ("product", "term"):
                given = parameters.get(name) is not None
                if given != (name == needs):
                    raise shaping.validation_failed()
        if operation == "series_at":
            date_from, date_to = parameters.get("from"), parameters.get("to")
            if date_from is not None and date_to is not None and date_from > date_to:
                raise shaping.validation_failed()

    # -------------------------------------------------------------- one operation, either surface (5.1, 5.2)

    async def perform(request: Request, caller: Caller, session: SessionClaims, token: str, contract: str,
                      operation: str, raw: bytes, body, parsed: bool, surface: str) -> dict:
        """Steps 3 and 5 to 16 of one operation; the surface changes only `operation.surface`,
        the audit field `surface` and the policy input. Returns the signed envelope or raises
        the refusal (IfpError, with the audit reference once query.opened is written)."""
        started = time.monotonic()
        kind = await credentials_and_contract(request, caller, session, contract, operation)   # 3, 5
        if caller.identity == "ask-service" and operation != "request_build":
            # ask-service may call request_build and restriction_check only (api/query-api.md 2).
            raise await refuse(request, caller, IfpError(403, "caller_not_allowed", NOT_ALLOWED_MESSAGE))
        if kind == "platform" and operation == live.OPERATION:                                 # branch 30
            return await live.run_latest_value(rt, live.Steps(resolve, check_labels, check_age, ask_policy, alarm),
                                               caller=caller, session=session, token=token, contract=contract,
                                               raw=raw, body=body, parsed=parsed, surface=surface,
                                               started=started)
        if kind == "platform" and operation in LATER:
            raise IfpError(501, "not_implemented", f"{NOT_IMPLEMENTED_MESSAGE} (branch {LATER[operation]})")
        template = generated.templates.get((contract, operation)) if kind == "template" else None
        template_version = template["version"] if template is not None else "platform"
        template_kind = template.get("kind", "graph") if template is not None else None
        engine = rt.engines.get(contract, "ontop") if template is not None else None

        opened = await rt.audit.opened(                                                       # 6
            "query.opened", session_token=token, ids={"operation": f"{contract}/{operation}"},
            fields={"surface": surface, "caller": caller.identity, "instance": INSTANCE},
            payloads=[parameters_payload(raw, body, parsed)])
        state: dict = {"build_id": None, "decision_id": None, "surface": surface, "receipt": None}
        closed_kind = (template_kind if template_kind in NEO4J_ONLY_KINDS else "graph") if template is not None \
            else PLATFORM_KINDS.get(operation)
        try:
            if not parsed:
                raise shaping.validation_failed()
            parameters = shaping.check_parameters(                                              # 7
                body, generated.request_schemas[(contract, operation)], generated.components[contract], template)
            if template is None:
                check_platform_parameters(operation, parameters)
            envelope_id = ids.new_id("env")
            # On Neo4j the slot's own limits end the call (a look-up QUERY_TIMEOUT_SECONDS, a
            # traversal or algorithm caps.graph_budget_seconds); this side waits for the answer
            # that confirms it, at most that + 20 s (api/query-api.md 4.4), plus the steps around.
            if engine == "neo4j":
                heavy = template_kind in NEO4J_ONLY_KINDS
                slot_timeout = int((rt.graph_caps or {}).get("graph_budget_seconds", 20)) if heavy \
                    else settings.query_timeout_seconds
                budget = slot_timeout + graph.CONFIRM_EXTRA_SECONDS + 10
            else:
                budget = settings.query_timeout_seconds
            deadline = started + budget
            try:
                async with asyncio.timeout(budget):
                    if template is not None and engine == "neo4j":
                        resolved, build_facts, answer = await run_graph(
                            caller=caller, session=session, token=token, contract=contract, operation=operation,
                            template=template, parameters=parameters, state=state)
                        result = {"kind": closed_kind, "resolved": resolved, "build_facts": build_facts,
                                  "answer": answer}
                    elif template is not None:
                        resolved, build_facts, bindings = await run_template(
                            caller=caller, session=session, token=token, contract=contract, operation=operation,
                            template=template, parameters=parameters, state=state, deadline=deadline)
                        result = {"kind": "graph", "resolved": resolved, "build_facts": build_facts,
                                  "bindings": bindings}
                    elif operation == "semantic_search":
                        result = await run_search(caller=caller, session=session, contract=contract,
                                                  parameters=parameters, state=state, envelope_id=envelope_id)
                    elif operation == "series_at":
                        result = await run_series(caller=caller, session=session, contract=contract,
                                                  parameters=parameters, state=state, envelope_id=envelope_id)
                    else:
                        result = await run_catalog(caller=caller, session=session, token=token, contract=contract,
                                                   parameters=parameters, state=state, envelope_id=envelope_id)
            except TimeoutError:
                if engine == "neo4j":  # no answer confirmed the end in time (api/query-api.md 4.4)
                    raise clients.build_unavailable() from None
                raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE) from None
            resolved = result["resolved"]
            build = resolved["build"] if resolved is not None else None
            completion = None
            if template is not None and engine == "neo4j":
                answer = result["answer"]
                completion = answer.completion
                envelope_engine = dict(answer.engine)
                facts, truncated, entities = graph_facts(template, answer, envelope_id, result["build_facts"],
                                                         build, resolved)                 # 14 inside
            elif template is not None:
                try:
                    facts, truncated, entities = shaping.shape_facts(
                        template, result["bindings"], envelope_id, result["build_facts"].stamps, build["synthetic"])
                except shaping.RowRefused as refused:
                    log_event("total_row_refused", "error", ids={"build_id": build["build_id"]}, rule=str(refused))
                    raise IfpError(500, "internal_error", INTERNAL_MESSAGE) from None
                facts, entities = shaping.without_restricted(                                  # 14
                    facts, entities, shaping.restricted_ids(resolved["restricted_entities"]), envelope_id)
                envelope_engine = ontop_engine(template, build) if settings.query_engine != "translated_sql" else None
                state["receipt"] = receipt_of(envelope_engine, None, None)
            else:
                facts, truncated, entities = result["facts"], result["truncated"], result["entities"]
                envelope_engine = None  # a platform operation uses no slot
            with_branch_45_fields(facts)
            if build is not None:
                withheld = result["build_facts"].items_outside_view
                if withheld is None:
                    withheld = int(build.get("items_outside_view") or 0)
                notice = bool(resolved["standing_restriction_notice"])
                envelope_build = {"build_id": build["build_id"], "manifest_ref": "sha256:" + build["manifest_sha256"],
                                  "projection": build["projection"], "wall_scope": build["wall_scope"],
                                  "synthetic": build["synthetic"], "resident": build["resident"],
                                  "built_at": build["published_at"]}
                time_pair = {"mode": build["time_mode"], "as_of": build["as_of"], "known_at": build["known_at"]}
            else:  # catalog_lookup: an answer of no build (6.5)
                withheld, notice, envelope_build, time_pair = 0, False, None, result["time_pair"]
            envelope = sign_envelope({                                                          # 15
                "envelope_id": envelope_id, "kind": result["kind"], "cell": settings.ifp_cell,
                "region": settings.ifp_region, "signer": INSTANCE, "issued_at": ts(now()),
                "session_id": session.sid, "run_id": session.run, "audit_ref": opened,
                "operation": {"contract": contract, "name": operation, "template_version": template_version,
                              "surface": surface},
                "completion": completion,
                "engine": envelope_engine,
                "build": envelope_build,
                "time_pair": time_pair,
                "versions": generated.versions(contract),
                "facts": facts,
                "withheld": {"items_outside_view": withheld, "standing_restriction_notice": notice},
                "truncated": truncated,
                "origin": None,
            })
        except Exception as exc:
            error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
            if error is not exc:
                log_event("internal_error", "error", ids={"build_id": state["build_id"]},
                          exception=type(exc).__name__)
            if type(error) is _SlotMoved:
                error = clients.identity_mismatch()
            try:
                await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                      ids={"build_id": state["build_id"], "decision_id": state["decision_id"]},
                                      fields=_closed_fields(kind=closed_kind, template_version=template_version,
                                                            started=started, receipt=state["receipt"]))
            except IfpError:
                pass  # the refusal stands; the opened event without its pair is found by verify
            error.audit_ref = opened
            raise error from None
        await rt.audit.closed(                                                                  # 16
            opened, "query.closed", ids={"build_id": state["build_id"], "decision_id": state["decision_id"]},
            fields=_closed_fields(envelope_id=envelope_id, kind=result["kind"], fact_count=len(facts),
                                  truncated=truncated, template_version=template_version, started=started,
                                  notice=notice, receipt=state["receipt"]),
            payloads=[{"kind": "envelope", "json": envelope,
                       "subjects": shaping.data_subjects(entities, generated.person_classes)}])
        return envelope

    async def run_operation(request: Request, caller: Caller, session: SessionClaims, contract: str,
                            operation: str) -> dict:
        """POST /v1/<contract>/<operation>: the REST surface."""
        token, _ = bearer_token(request)
        raw = await request.body()
        body, parsed = parse_body(raw) if len(raw) <= shaping.MAX_BODY_BYTES else (None, False)
        return await perform(request, caller, session, token, contract, operation, raw, body, parsed, "rest")

    # -------------------------------------------------------------- POST /v1/_platform/restriction_check (5.5)

    @app.post("/v1/_platform/restriction_check")
    async def restriction_check(request: Request,
                                caller: Caller = Depends(require_caller("ask-service")),
                                session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        started = time.monotonic()
        await credentials_and_contract(request, caller, session, session.contract, None)       # 3, 5
        token, _ = bearer_token(request)
        raw = await request.body()
        body, parsed = parse_body(raw) if len(raw) <= MAX_CHECK_BODY_BYTES else (None, False)
        envelope_ids = []
        if parsed and isinstance(body, dict) and isinstance(body.get("envelopes"), list):
            for item in body["envelopes"]:
                envelope_id = ((item or {}).get("body") or {}).get("envelope_id") if isinstance(item, dict) else None
                envelope_ids.append(envelope_id if isinstance(envelope_id, str) and ids.is_id(envelope_id, "env")
                                    else None)
        opened = await rt.audit.opened(                                                       # 6
            "query.opened", session_token=token, ids={"operation": "_platform/restriction_check"},
            fields={"surface": "rest", "caller": caller.identity, "instance": INSTANCE},
            payloads=[{"kind": "parameters", "json": {"envelope_ids": envelope_ids}}])
        state: dict = {"decision_id": None}
        notice = False
        try:
            if not parsed or not isinstance(body, dict) or set(body) != {"envelopes"} \
                    or not isinstance(body["envelopes"], list) or not 1 <= len(body["envelopes"]) <= 50:
                raise shaping.validation_failed()                                               # 7
            checked = []
            for envelope in body["envelopes"]:
                envelope_body = verify_envelope(envelope, rt.keyset, signer=INSTANCE)
                if envelope_body["build"] is not None and envelope_body["origin"] is None:
                    if (envelope_body["build"].get("wall_scope") != session.wall_scope
                            or envelope_body["build"].get("projection") != session.projection):
                        raise IfpError(403, "envelope_foreign_session", FOREIGN_MESSAGE)
                checked.append(envelope_body)
            try:
                state["decision_id"] = await ask_policy(caller, session, session.contract, "restriction_check",
                                                        "restriction_check", None)               # 11
            except IfpError as error:
                state["decision_id"] = getattr(error, "decision_id", None)
                raise
            listing = await rt.registry.restrictions()                                          # 14
            restricted = shaping.restricted_ids(listing["entities"])
            restricted_fact_ids = []
            for envelope_body in checked:
                if envelope_body["build"] is None or envelope_body["origin"] is not None:
                    continue  # a catalog answer or a total of the other cell names no restricted entity
                operation = envelope_body["operation"]
                template = generated.templates.get((operation.get("contract"), operation.get("name")))
                entity_columns = None
                if template is not None:
                    entity_columns = {column["name"] for column in template["result"]["columns"]
                                      if column.get("type") == "entity"}
                for fact in envelope_body["facts"]:
                    if shaping.fact_is_restricted(fact, entity_columns, restricted):
                        restricted_fact_ids.append(fact["fact_id"])
            changed = listing["last_restriction_change_at"]
            # Stored derived facts (drawing 07), retired builds included: the registry's
            # membership record says whether the envelope's build holds an entity restricted now.
            # Then every embedding fact (model-derived) is withheld, and every derived fact made
            # before the last restriction change (its deny list was the older one).
            marked = [(envelope_body, fact) for envelope_body in checked
                      if envelope_body["build"] is not None and envelope_body["origin"] is None
                      for fact in envelope_body["facts"]
                      if marks_of(fact) and fact["fact_id"] not in restricted_fact_ids]
            if marked:
                membership = await rt.registry.restricted_membership(
                    sorted({envelope_body["build"]["build_id"] for envelope_body, _ in marked}))
                for envelope_body, fact in marked:
                    if membership.get(envelope_body["build"]["build_id"]) is False:  # null: fail closed
                        continue
                    marks = marks_of(fact)
                    before = changed is not None and _parse_ts(changed) > _parse_ts(envelope_body["issued_at"])
                    if "model-derived" in marks or ("derived" in marks and before):
                        restricted_fact_ids.append(fact["fact_id"])
            issued = [envelope_body["issued_at"] for envelope_body in checked]
            notice = any(envelope_body["withheld"].get("standing_restriction_notice") is True
                         for envelope_body in checked) or (
                changed is not None and _parse_ts(changed) > min(_parse_ts(item) for item in issued))
        except Exception as exc:
            error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
            if error is not exc:
                log_event("internal_error", "error", exception=type(exc).__name__)
            try:
                await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                      ids={"decision_id": state["decision_id"]},
                                      fields=_closed_fields(kind=None, started=started))
            except IfpError:
                pass
            error.audit_ref = opened
            raise error from None
        await rt.audit.closed(opened, "query.closed", ids={"decision_id": state["decision_id"]},   # 16
                              fields=_closed_fields(kind=None, started=started, notice=notice))
        return {"checked_at": ts(now()), "restricted_fact_ids": restricted_fact_ids,
                "standing_restriction_notice": notice, "audit_ref": opened}

    # -------------------------------------------------------------- GET /openapi/<contract>.json (5.3)

    @app.get("/openapi/{name}")
    async def openapi_document(name: str, request: Request,
                               caller: Caller = Depends(require_caller(*CALLERS)),
                               session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        contract = name[: -len(".json")] if name.endswith(".json") else "\0"
        await credentials_and_contract(request, caller, session, contract, None)               # 3, 5
        return Response(content=generated.openapi[contract], media_type="application/json")

    # -------------------------------------------------------------- MCP (5.2, 5.4)

    resource_base = f"http://{INSTANCE}-{settings.ifp_cell}:8000"

    def tools_of(contract: str) -> list[dict]:
        return list(generated.tools[contract].get("tools", []))

    async def mcp_call(context: dict, name: str, arguments, raw: bytes) -> dict:
        """tools/call: the same operation as REST (perform), with surface mcp. A tool of the
        other-region form is answered as its REST path is (501 until branch 34)."""
        request, caller, session = context["request"], context["caller"], context["session"]
        contract = context["contract"]
        if isinstance(name, str) and name.endswith(OTHER_REGION_SUFFIX):
            base = name[: -len(OTHER_REGION_SUFFIX)]
            template = generated.templates.get((contract, base))
            if generated.operation_kind(contract, base) == "template" and template is not None \
                    and template.get("aggregate") and template.get("cross_region") is not False:
                raise IfpError(501, "not_implemented", f"{NOT_IMPLEMENTED_MESSAGE} (branch 34)")
        if not isinstance(name, str) or not name:
            raise await refuse(request, caller, IfpError(404, "not_found", NOT_FOUND_MESSAGE))
        if len(raw) > shaping.MAX_BODY_BYTES:
            body, parsed = None, False
        else:
            body, parsed = arguments, isinstance(arguments, dict)
        if name == build_requests.OPERATION:                                                  # 6.4, branch 27
            return await build_requests.perform(
                rt, request=request, caller=caller, session=session, token=context["token"], contract=contract,
                raw=raw, body=body, parsed=parsed, surface="mcp", credentials=credentials_and_contract,
                ask_policy=ask_policy, parameters_payload=parameters_payload)
        return await perform(request, caller, session, context["token"], contract, name, raw, body, parsed, "mcp")

    mcp_surface = McpSurface(version=str(generated.release.get("release") or "0"), tools_of=tools_of,
                             call=mcp_call, allowed_hosts=settings.mcp_allowed_hosts)
    app.state.mcp_surface = mcp_surface

    @app.middleware("http")
    async def mcp_bearer_challenge(request: Request, call_next):
        """A 401 of the MCP surface carries the header MCP asks for (5.2; RFC 9728)."""
        response = await call_next(request)
        path = request.url.path
        if response.status_code == 401 and path.startswith("/mcp/"):
            contract = path[len("/mcp/"):].split("/", 1)[0]
            if contract in generated.served:
                response.headers["WWW-Authenticate"] = (
                    f'Bearer resource_metadata="{resource_base}/.well-known/oauth-protected-resource/mcp/{contract}"')
            else:
                response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.post("/mcp/{contract}")
    async def mcp(contract: str, request: Request,
                  caller: Caller = Depends(require_caller(*CALLERS)),
                  session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        await credentials_and_contract(request, caller, session, contract, None)               # 3, 5
        raw = await request.body()
        if len(raw) > MCP_MAX_POST_BYTES:
            raise IfpError(400, "validation_failed", shaping.VALIDATION_MESSAGE)
        message = parse_message(raw)
        if message is not None:
            # The revision's header must name the body's method (5.2), and the revision is
            # 2026-07-28; a POST that differs is HTTP 400 before the SDK sees it.
            if request.headers.get("mcp-method") != message.get("method") \
                    or request.headers.get("mcp-protocol-version") != MCP_PROTOCOL:
                raise IfpError(400, "validation_failed", shaping.VALIDATION_MESSAGE)
        token, _ = bearer_token(request)
        context = {"request": request, "caller": caller, "session": session, "token": token, "contract": contract,
                   "message": message}
        return await mcp_surface.handle(request, raw, context)

    @app.get("/.well-known/oauth-protected-resource/mcp/{contract}")
    async def mcp_metadata(contract: str, caller: Caller = Depends(require_caller(*CALLERS))):
        """5.4: needs the assertion only and reveals nothing but the address itself."""
        if contract not in generated.served:
            raise IfpError(404, "not_found", NOT_FOUND_MESSAGE)
        return {"resource": f"{resource_base}/mcp/{contract}", "authorization_servers": [],
                "bearer_methods_supported": ["header"], "resource_name": f"IFP query API - contract {contract}"}

    # -------------------------------------------------------------- other region (9.1): branch 34

    @app.post("/v1/{contract}/{operation}/other-region")
    async def other_region(contract: str, operation: str, request: Request,
                           caller: Caller = Depends(require_caller(*CALLERS)),
                           session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        kind = await credentials_and_contract(request, caller, session, contract, operation)   # 3, 5
        template = generated.templates.get((contract, operation))
        if kind != "template" or template is None or not template.get("aggregate") \
                or template.get("cross_region") is False:  # a total that stays in its cell (branch 39)
            raise await refuse(request, caller, IfpError(404, "not_found", NOT_FOUND_MESSAGE))
        raise IfpError(501, "not_implemented", f"{NOT_IMPLEMENTED_MESSAGE} (branch 34)")

    # -------------------------------------------------------------- the operations (5.1)

    @app.post("/v1/{contract}/{operation}")
    async def operation_route(contract: str, operation: str, request: Request,
                              caller: Caller = Depends(require_caller(*OPERATION_CALLERS)),
                              session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        if operation == build_requests.OPERATION:                                            # 6.4, branch 27
            return await build_requests.handle(rt, request=request, caller=caller, session=session, contract=contract,
                                               credentials=credentials_and_contract, ask_policy=ask_policy,
                                               parse_body=parse_body, parameters_payload=parameters_payload)
        return JSONResponse(await run_operation(request, caller, session, contract, operation))

    return app


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """release.loaded at every start (api/query-api.md 10), with the fingerprints of the baked
    contracts, mappings and policy data; tried again (1 s, doubling, at most 30 s) until
    audit-service takes it, so the start order does not matter."""
    pause = RELEASE_RETRY_FIRST_SECONDS
    fields = rt.generated.release_fields()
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
