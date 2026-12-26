"""The callees of the query API (api/query-api.md, section 11) and what their answers mean.

    Registry     POST /v1/builds/resolve, GET /v1/restrictions,          (registry-api, 5.2, 5.4)
                 POST /v1/builds/restricted-membership (from branch 45)
    Policy       POST /v1/data/ifp/query                                 (opa, api/opa-policy.md 4, 6)
    Slots        POST /v1/sparql at ontop-slot-<nn>                      (api/ontop-supervisor.md 6.1, until branch 54)
    GraphSlots   POST /v1/run at neo4j-slot-<nn>                         (api/neo4j-supervisor.md; app/graph.py)
    BuildDb      the build's own tables, as the build's reader r_<hex>   (tokens.md 6)
    Embedding    POST /embed at embedding-<cell>                         (api/embedding.md 4.1)
    Catalog      GET /v1/products, /v1/glossary at catalog-api           (api/catalog-api.md 5.7-5.11)

Every service call carries a fresh assertion (ifp_common.http). A callee that is starting may
answer 503 for a few seconds (the registry until its release.loaded is recorded); such an
answer, and a refused connection, is tried again within a short budget before the request is
refused. A "no" is never tried again.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import time
import uuid
from dataclasses import dataclass

import httpx

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient, service_client
from ifp_common.logging import log_event
from ifp_common.templates import ID_BASE

BUILD_UNAVAILABLE_MESSAGE = "The view of this session cannot be read now. Try again in a moment."
REGISTRY_UNAVAILABLE_MESSAGE = "The registry of views cannot be reached."
POLICY_UNAVAILABLE_MESSAGE = "The policy engine cannot be reached."
POLICY_DENIED_MESSAGE = "The policy does not allow this request."
GRAPH_CALL_CAP_MESSAGE = "This session or person has run as many graph traversals or algorithms as allowed for now."
NO_BUILD_MESSAGE = "There is no view for the date of this session. One can be requested."
IDENTITY_MESSAGE = "The view does not match this session, so nothing was read."
TIMEOUT_MESSAGE = "The operation took longer than allowed."
SESSION_EXPIRED_MESSAGE = "The session has expired or is not valid yet. Ask the question again."

STARTING_RETRY_SECONDS = 3.0
POLICY_TIMEOUT_SECONDS = 2.0

_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_SLOT_IDENTITY = re.compile(r"^ontop-slot-[0-9]{2}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def build_unavailable() -> IfpError:
    return IfpError(503, "build_unavailable", BUILD_UNAVAILABLE_MESSAGE)


def registry_unavailable() -> IfpError:
    return IfpError(503, "registry_api_unavailable", REGISTRY_UNAVAILABLE_MESSAGE)


def identity_mismatch() -> IfpError:
    return IfpError(409, "build_identity_mismatch", IDENTITY_MESSAGE)


class NoLiveBuild(Exception):
    """The registry has no live build for the session's projection, scope and time pair."""


async def _starting_retry(call, *, budget: float = STARTING_RETRY_SECONDS) -> httpx.Response:
    """Run `call` (one request); while the callee cannot be reached or answers 503, try again
    until the budget is spent. Returns the last answer; raises the last IfpError."""
    deadline = time.monotonic() + budget
    pause = 0.25
    while True:
        try:
            response = await call()
        except IfpError:
            if time.monotonic() + pause > deadline:
                raise
        else:
            if response.status_code != 503 or time.monotonic() + pause > deadline:
                return response
        await asyncio.sleep(pause)
        pause = min(pause * 2, 1.0)


# ------------------------------------------------------------------ registry-api


def _check_build(build: object) -> dict:
    """The fields of a build the query API relies on (api/registry-api.md, 4)."""
    if not isinstance(build, dict):
        raise ValueError("build")
    if not (isinstance(build.get("build_id"), str) and _BUILD_ID.fullmatch(build["build_id"])):
        raise ValueError("build_id")
    for name in ("projection", "wall_scope", "region", "status", "time_mode"):
        if not isinstance(build.get(name), str):
            raise ValueError(name)
    for name in ("synthetic", "resident"):
        if not isinstance(build.get(name), bool):
            raise ValueError(name)
    if not (isinstance(build.get("manifest_sha256"), str) and _SHA.fullmatch(build["manifest_sha256"])):
        raise ValueError("manifest_sha256")
    if not (isinstance(build.get("published_at"), str) and _TIMESTAMP.fullmatch(build["published_at"])):
        raise ValueError("published_at")
    if not (isinstance(build.get("as_of"), str) and _DATE.fullmatch(build["as_of"])):
        raise ValueError("as_of")
    if not (isinstance(build.get("known_at"), str) and _TIMESTAMP.fullmatch(build["known_at"])):
        raise ValueError("known_at")
    slot_no = build.get("slot_no")
    if slot_no is not None and (isinstance(slot_no, bool) or not isinstance(slot_no, int) or not 1 <= slot_no <= 99):
        raise ValueError("slot_no")
    identity = build.get("slot_identity")
    if slot_no is not None and (not isinstance(identity, str) or identity != f"ontop-slot-{slot_no:02d}"):
        raise ValueError("slot_identity")
    # The Neo4j slot of the build during the migration (drawing 07, migration 2; registry-api.md 4).
    graph_slot_no = build.get("graph_slot_no")
    if graph_slot_no is not None and (isinstance(graph_slot_no, bool) or not isinstance(graph_slot_no, int)
                                      or not 1 <= graph_slot_no <= 99):
        raise ValueError("graph_slot_no")
    graph_identity = build.get("graph_slot_identity")
    if graph_slot_no is not None and graph_identity is not None and graph_identity != f"neo4j-slot-{graph_slot_no:02d}":
        raise ValueError("graph_slot_identity")
    return build


class Registry:
    def __init__(self, url: str, client: ServiceClient | None = None):
        self.client = client or service_client("registry-api", url)

    async def resolve(self, projection: str, wall_scope: str, time_pair: dict) -> dict:
        """Step 9: the live build of the session. Raises NoLiveBuild on 404 no_live_build,
        503 registry_api_unavailable otherwise. The answer must carry the complete list of
        restricted entities: a list that is null or missing would let restricted facts through,
        so it refuses the request."""
        body = {"projection": projection, "wall_scope": wall_scope, "time_pair": time_pair}
        try:
            response = await _starting_retry(lambda: self.client.request("POST", "/v1/builds/resolve", json=body))
        except IfpError:
            raise registry_unavailable() from None
        if response.status_code == 404:
            code = _error_code(response)
            if code == "no_live_build":
                raise NoLiveBuild()
            raise registry_unavailable()
        if response.status_code != 200:
            log_event("registry_refused", "error", status=response.status_code, code=_error_code(response))
            raise registry_unavailable()
        try:
            answer = response.json()
            _check_build(answer["build"])
            entities = answer["restricted_entities"]
            if not isinstance(entities, list) or not all(
                    isinstance(item, dict) and isinstance(item.get("id"), str) for item in entities):
                raise ValueError("restricted_entities")
            if not isinstance(answer.get("standing_restriction_notice"), bool):
                raise ValueError("standing_restriction_notice")
        except (ValueError, KeyError, TypeError) as exc:
            log_event("registry_answer_invalid", "error", field=str(exc)[:60])
            raise registry_unavailable() from None
        return answer

    async def restrictions(self) -> dict:
        """GET /v1/restrictions (state active): the restriction list and the cell's
        last_restriction_change_at."""
        try:
            response = await _starting_retry(lambda: self.client.request("GET", "/v1/restrictions",
                                                                          params={"state": "active"}))
        except IfpError:
            raise registry_unavailable() from None
        if response.status_code != 200:
            log_event("registry_refused", "error", status=response.status_code, code=_error_code(response))
            raise registry_unavailable()
        try:
            answer = response.json()
            if not isinstance(answer.get("items"), list):
                raise ValueError("items")
            entities = []
            for item in answer["items"]:
                for entity in item["entities"]:
                    if not isinstance(entity, dict) or not isinstance(entity.get("id"), str):
                        raise ValueError("entities")
                    entities.append(entity)
            changed = answer.get("last_restriction_change_at")
            if changed is not None and not (isinstance(changed, str) and _TIMESTAMP.fullmatch(changed)):
                raise ValueError("last_restriction_change_at")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            log_event("registry_answer_invalid", "error", field=str(exc)[:60])
            raise registry_unavailable() from None
        return {"entities": entities, "last_restriction_change_at": changed}

    async def restricted_membership(self, build_ids: list[str]) -> dict[str, bool | None]:
        """POST /v1/builds/restricted-membership {"build_ids": [1..50]} (api/registry-api.md):
        per build, whether its membership record holds an entity restricted now: true, false, or
        null (no membership record; the caller treats it as true, fail closed). Yes or no only,
        nothing of the build. Every asked build must be answered, else 503: a missing answer
        would let a withheld fact through."""
        asked = sorted(set(build_ids))
        if not 1 <= len(asked) <= 50:
            raise ValueError("1 to 50 build ids")
        try:
            response = await _starting_retry(lambda: self.client.request(
                "POST", "/v1/builds/restricted-membership", json={"build_ids": asked}))
        except IfpError:
            raise registry_unavailable() from None
        if response.status_code != 200:
            log_event("registry_refused", "error", status=response.status_code, code=_error_code(response))
            raise registry_unavailable()
        try:
            out: dict[str, bool | None] = {}
            for item in response.json()["items"]:
                holds = item["holds_restricted_entity"]
                if holds not in (True, False, None) or item.get("build_id") not in asked:
                    raise ValueError("items")
                out[item["build_id"]] = holds
            if set(out) != set(asked):
                raise ValueError("items")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            log_event("registry_answer_invalid", "error", field=str(exc)[:60])
            raise registry_unavailable() from None
        return out

    async def aclose(self) -> None:
        await self.client.aclose()


def _error_code(response: httpx.Response) -> str | None:
    try:
        code = response.json()["error"]["code"]
    except Exception:
        return None
    return code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,60}", code) else None


# ------------------------------------------------------------------ opa


class Policy:
    """The decision ifp/query/allow (api/opa-policy.md, sections 4 and 6). Only 200 with
    result.allow exactly true goes on; any other answer is 403 policy_denied; no answer within
    2 seconds is 503 policy_unavailable. Never cached, never retried."""

    def __init__(self, url: str, client: ServiceClient | None = None):
        self.client = client or service_client("opa", url, timeout=POLICY_TIMEOUT_SECONDS)

    async def decide(self, opa_input: dict) -> str:
        try:
            response = await self.client.request("POST", "/v1/data/ifp/query", json={"input": opa_input})
        except IfpError:
            raise IfpError(503, "policy_unavailable", POLICY_UNAVAILABLE_MESSAGE) from None
        answer: dict = {}
        if response.status_code == 200:
            try:
                answer = response.json()
            except ValueError:
                answer = {}
        if not isinstance(answer, dict):
            answer = {}
        decision_id = answer.get("decision_id")
        if not isinstance(decision_id, str) or not decision_id:
            decision_id = str(uuid.uuid4())
            log_event("decision_id_made", ids={"decision_id": decision_id})
        result = answer.get("result")
        if not isinstance(result, dict) or result.get("allow") is not True:
            deny = result.get("deny") if isinstance(result, dict) else None
            reasons = [code for code in deny if isinstance(code, str)][:10] if isinstance(deny, list) else []
            log_event("policy_denied", "warning", ids={"decision_id": decision_id}, status=response.status_code,
                      reasons=reasons)
            if reasons == ["graph_call_cap_reached"]:
                # api/query-api.md 4.3, step 1: the call caps, decided by the policy on the counts
                error = IfpError(429, "graph_call_cap_reached", GRAPH_CALL_CAP_MESSAGE)
            else:
                error = IfpError(403, "policy_denied", POLICY_DENIED_MESSAGE)
            error.decision_id = decision_id  # type: ignore[attr-defined]
            raise error
        return decision_id

    async def aclose(self) -> None:
        await self.client.aclose()


# ------------------------------------------------------------------ ontop slots


@dataclass
class SlotAnswer:
    document: dict
    generation: str | None


class Slots:
    """POST /v1/sparql at the build's slot. The assertion's audience is the slot's identity
    (ontop-slot-NN); the session token goes along (its aud holds ontop-slot). The supervisor
    does not ask whether the session is open: the query API has asked (step 4)."""

    def __init__(self, url_template: str, transport: httpx.AsyncBaseTransport | None = None):
        self.url_template = url_template
        self.transport = transport
        self.clients: dict[str, ServiceClient] = {}

    def client(self, slot_no: int, identity: str, timeout: float) -> ServiceClient:
        if identity not in self.clients:
            url = self.url_template.replace("{nn}", f"{slot_no:02d}")
            self.clients[identity] = ServiceClient(identity, url, timeout=timeout, transport=self.transport)
        return self.clients[identity]

    async def sparql(self, build: dict, session_token: str, query: str, timeout_seconds: int) -> SlotAnswer:
        """One query on the build's slot; the slot's refusals as the codes of api/query-api.md
        step 13: 504 query_timeout; 409 build_identity_mismatch (passed on as that code);
        503 build_unavailable for 502 ontop_error, 503 slot_idle / slot_not_ready, 413
        result_too_large and a slot that cannot be reached."""
        timeout_seconds = max(1, int(timeout_seconds))
        client = self.client(build["slot_no"], build["slot_identity"], timeout_seconds + 5)
        body = {"query": query, "build_id": build["build_id"], "timeout_seconds": timeout_seconds}
        started = time.monotonic()
        try:
            response = await client.request("POST", "/v1/sparql", json=body, bearer=session_token)
        except IfpError:
            if time.monotonic() - started >= timeout_seconds:
                raise IfpError(504, "query_timeout", TIMEOUT_MESSAGE) from None
            log_event("slot_unreachable", "warning", ids={"build_id": build["build_id"]}, slot=build["slot_identity"])
            raise build_unavailable() from None
        if response.status_code == 200:
            try:
                document = response.json()
            except ValueError:
                raise build_unavailable() from None
            if not isinstance(document, dict):
                raise build_unavailable()
            return SlotAnswer(document, response.headers.get("X-IFP-Slot-Generation"))
        code = _error_code(response)
        log_event("slot_refused", "warning", ids={"build_id": build["build_id"]}, slot=build["slot_identity"],
                  status=response.status_code, code=code)
        if response.status_code == 504 or code == "query_timeout":
            raise IfpError(504, "query_timeout", TIMEOUT_MESSAGE)
        if code in ("build_identity_mismatch", "slot_assignment_mismatch"):
            raise identity_mismatch()
        if code == "session_expired":
            raise IfpError(401, "session_expired", SESSION_EXPIRED_MESSAGE)
        if response.status_code in (502, 503, 413) or code in ("ontop_error", "slot_idle", "slot_not_ready",
                                                               "result_too_large"):
            raise build_unavailable()
        # sparql_rejected (a compiled template Ontop does not take) or a refused credential of
        # this service: a defect here, not the caller's.
        raise IfpError(500, "internal_error", "An internal error occurred.")

    async def aclose(self) -> None:
        for client in self.clients.values():
            await client.aclose()


# ------------------------------------------------------------------ the build's own tables


def read_credentials(folder: str, build_id: str) -> dict:
    """BUILD_CREDS_DIR/<build_id>.json (tokens.md 6). Missing or not this build's: 503."""
    path = os.path.join(folder, build_id + ".json")
    try:
        with open(path, "rb") as handle:
            creds = json.loads(handle.read().decode("utf-8"))
        db = creds["db"]
        if creds.get("build_id") != build_id:
            raise ValueError("another build's file")
        for name in ("host", "name", "user", "password"):
            if not isinstance(db.get(name), str) or not db[name]:
                raise ValueError(name)
        if db["user"] != "r_" + build_id[2:]:
            raise ValueError("user")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        log_event("build_creds_unusable", "error", ids={"build_id": build_id})
        raise build_unavailable() from None
    return creds


@dataclass
class BuildFacts:
    identity: list[tuple]
    stamps: dict
    items_outside_view: int | None


class BuildDb:
    """The query API's own connection to one build, as the build's reader r_<hex> (search_path
    = the build schema): the SQL identity probe, the source stamps, the withheld count, and
    the stored SQL of the reserved fall-back. At most BUILD_DB_POOL_MAX connections per build."""

    def __init__(self, pool_max: int = 4, timeout_seconds: int = 20):
        self.pool_max = pool_max
        self.timeout_seconds = timeout_seconds
        self.gates: dict[str, asyncio.Semaphore] = {}

    def _gate(self, build_id: str) -> asyncio.Semaphore:
        if build_id not in self.gates:
            self.gates[build_id] = asyncio.Semaphore(self.pool_max)
        return self.gates[build_id]

    async def _connect(self, creds: dict):
        import psycopg

        db = creds["db"]
        return await psycopg.AsyncConnection.connect(
            host=db["host"], port=int(db.get("port") or 5432), dbname=db["name"], user=db["user"],
            password=db["password"], connect_timeout=5, autocommit=True, application_name="query-api",
            options=f"-c statement_timeout={self.timeout_seconds * 1000} -c default_transaction_read_only=on",
        )

    async def read(self, creds: dict, probe_sql: str) -> BuildFacts:
        """Step 12 (SQL form) and what the envelope needs from the build: its source stamps
        and its standing withheld count."""
        import psycopg

        async with self._gate(creds["build_id"]):
            try:
                async with await self._connect(creds) as connection:
                    identity = [tuple(row) for row in await (await connection.execute(probe_sql)).fetchall()]
                    stamps_rows = await (await connection.execute(
                        "SELECT data_product, owner, quality_score, freshness_ok, synthetic FROM source_stamp"
                    )).fetchall()
                    withheld = await (await connection.execute(
                        "SELECT items_outside_view FROM withheld_count")).fetchall()
            except psycopg.Error as exc:
                log_event("build_db_refused", "warning", ids={"build_id": creds["build_id"]},
                          error=type(exc).__name__)
                raise build_unavailable() from None
        from ifp_common.decimals import fixed

        stamps = {
            str(row[0]): {
                "owner": row[1],
                "quality_score": None if row[2] is None else fixed(row[2], 3),
                "freshness_ok": row[3] is True,
                "synthetic": row[4] is True,
            }
            for row in stamps_rows
        }
        count = int(withheld[0][0]) if len(withheld) == 1 and withheld[0][0] is not None else None
        return BuildFacts(identity=identity, stamps=stamps, items_outside_view=count)

    async def run_translated(self, creds: dict, translated: dict, values: dict) -> list[dict]:
        """The reserved fall-back (QUERY_ENGINE=translated_sql): the template's stored SQL,
        with every value bound, never pasted. Rows as SPARQL-JSON-like bindings."""
        import psycopg

        params = [values[name] for name in translated["parameters"]]
        async with self._gate(creds["build_id"]):
            try:
                async with await self._connect(creds) as connection:
                    cursor = await connection.execute(_positional(translated["sql"]), params)
                    rows = await cursor.fetchall()
            except psycopg.Error as exc:
                log_event("build_db_refused", "warning", ids={"build_id": creds["build_id"]},
                          error=type(exc).__name__)
                raise build_unavailable() from None
        columns = translated["columns"]
        bindings = []
        for row in rows:
            binding = {}
            for name, value in zip(columns, row):
                if value is None:
                    continue
                text = value.isoformat().replace("+00:00", "Z") if hasattr(value, "isoformat") else str(value)
                # The stored SQL rebuilds an entity's address as text; Ontop's answer types it
                # "uri". Typed the same, the facts of both engines are the same (case 34).
                binding[name] = {"type": "uri" if text.startswith(ID_BASE) else "literal", "value": text}
            bindings.append(binding)
        return bindings


    async def _rows(self, creds: dict, sql: str, params: dict) -> list[dict]:
        import psycopg

        async with self._gate(creds["build_id"]):
            try:
                async with await self._connect(creds) as connection:
                    cursor = await connection.execute(sql, params)
                    names = [column.name for column in cursor.description]
                    return [dict(zip(names, row)) for row in await cursor.fetchall()]
            except psycopg.Error as exc:
                log_event("build_db_refused", "warning", ids={"build_id": creds["build_id"]},
                          error=type(exc).__name__)
                raise build_unavailable() from None

    async def search(self, creds: dict, identity: tuple, vector: list[float], *, profile: str | None,
                     subject_classes: list[str] | None, restricted: frozenset[str], limit: int) -> list[dict]:
        """semantic_search (api/query-api.md 6.1): the build's chunks nearest to `vector` by
        cosine distance, nearest first. Chunks that reference a restricted entity are left out
        before the limit (4.2). Exact: the order is the similarity, so the planner computes every
        distance (a build holds a few hundred chunks) and a filter never shortens the answer."""
        return await self._rows(creds, SEARCH_SQL, {
            **_identity_params(identity), "vector": vector_text(vector), "profile": profile,
            "classes": subject_classes, "restricted": sorted(restricted), "limit": limit})

    async def deny_expansion(self, creds: dict, document: dict, restricted: frozenset[str]) -> list[str]:
        """The deny list (api/query-api.md 4.3, step 2): the restricted ids expanded to their
        dependants with graph/deny/<contract>.json (generated-layout.md 7.13), run on the build's
        staging tables as its reader: the steps in order, `rounds` times, each with every id found
        so far, stopping early when a round finds nothing new. Sorted, without repeats. The list and
        its ids are never logged or stored (an error names the build only)."""
        import psycopg

        deny = set(restricted)
        steps = document.get("steps") or []
        if not deny or not steps:
            return sorted(deny)
        async with self._gate(creds["build_id"]):
            try:
                async with await self._connect(creds) as connection:
                    for _ in range(int(document.get("rounds") or 0)):
                        before = len(deny)
                        for step in steps:
                            cursor = await connection.execute(_positional(step["sql"]), [sorted(deny)])
                            for row in await cursor.fetchall():
                                if row and isinstance(row[0], str):
                                    deny.add(row[0])
                        if len(deny) == before:
                            break
            except psycopg.Error as exc:
                log_event("build_db_refused", "warning", ids={"build_id": creds["build_id"]},
                          error=type(exc).__name__)
                raise build_unavailable() from None
        return sorted(deny)

    async def series(self, creds: dict, identity: tuple, series: str, *, date_from, date_to, limit: int) -> list[dict]:
        """series_at (api/query-api.md 6.2): the points of one series of the build's tick_slice,
        newest first."""
        return await self._rows(creds, SERIES_SQL, {
            **_identity_params(identity), "series": series, "date_from": date_from, "date_to": date_to,
            "limit": limit})


# The platform operations' SQL, run as the build's reader (search_path = the build schema, so
# the tables are unqualified). Each repeats the build-identity check, so a wrong build returns no
# row; values are bound, never pasted. The distance operator is named with its schema
# (data-model.md 3.1).
_IDENTITY_SQL = ("EXISTS (SELECT 1 FROM build_identity b WHERE b.build_id = %(_build_id)s "
                 "AND b.projection = %(_projection)s AND b.wall_scope = %(_wall_scope)s AND b.region = %(_region)s)")

SEARCH_SQL = (
    "SELECT c.chunk_id, c.subject_class, c.subject_id, c.refs, c.profile, c.text, c.source, c.valid_from, "
    "c.known_at, 1 - (c.embedding OPERATOR(public.<=>) %(vector)s::public.vector) AS similarity "
    "FROM chunk c WHERE " + _IDENTITY_SQL + " "
    "AND (%(profile)s::text IS NULL OR c.profile = %(profile)s::text) "
    "AND (%(classes)s::text[] IS NULL OR c.subject_class = ANY(%(classes)s::text[])) "
    "AND NOT EXISTS (SELECT 1 FROM unnest(c.refs) AS r(ref) "
    "WHERE substr(r.ref, strpos(r.ref, '/') + 1) = ANY(%(restricted)s::text[])) "
    "ORDER BY similarity DESC, c.chunk_id LIMIT %(limit)s"
)

SERIES_SQL = (
    "SELECT t.series_id, t.subject_class, t.subject_id, t.kind, t.ts, t.value, t.unit, t.known_at, t.source "
    "FROM tick_slice t WHERE " + _IDENTITY_SQL + " AND t.series_id = %(series)s "
    "AND (%(date_from)s::date IS NULL OR (t.ts AT TIME ZONE 'UTC')::date >= %(date_from)s::date) "
    "AND (%(date_to)s::date IS NULL OR (t.ts AT TIME ZONE 'UTC')::date <= %(date_to)s::date) "
    "ORDER BY t.ts DESC LIMIT %(limit)s"
)


def _identity_params(identity: tuple) -> dict:
    build_id, projection, wall_scope, region = identity
    return {"_build_id": build_id, "_projection": projection, "_wall_scope": wall_scope, "_region": region}


def vector_text(vector: list[float]) -> str:
    """A vector in the text form PostgreSQL casts to vector(384): [0.0132,-0.0518,...]."""
    return "[" + ",".join(repr(float(number)) for number in vector) + "]"


def _positional(sql: str) -> str:
    """$1, $2 ... of the stored SQL as psycopg's %s, in order (each $n is used once, in order,
    by the compiler's output)."""
    return re.sub(r"\$[0-9]+", "%s", sql.replace("%", "%%"))


# ------------------------------------------------------------------ embedding (api/embedding.md)

EMBEDDING_UNAVAILABLE_MESSAGE = "The search cannot be run now. Try again in a moment."
EMBEDDING_DIMENSIONS = 384
EMBEDDING_TIMEOUT_SECONDS = 10.0
EMBEDDING_BUSY_RETRIES = 3


def embedding_unavailable() -> IfpError:
    return IfpError(503, "embedding_unavailable", EMBEDDING_UNAVAILABLE_MESSAGE)


class Embedding:
    """POST /embed at embedding-<cell> (api/embedding.md 4.1, 5): one text, normalize and
    truncate true, no prefix; 10 seconds per call; the answer must be one vector of 384
    numbers. The status code alone decides: 429 is waited for (1 s, at most 3 times); any other
    4xx is a defect here (log embedding_caller_error, never retried); a 5xx, no answer or a wrong
    vector is 503 embedding_unavailable. The server has no credential: its protection is the
    network. While it starts (no connection, 503) it is tried again within a short budget, as
    every callee of this service. The text and the vector are never logged."""

    def __init__(self, url: str, transport: httpx.AsyncBaseTransport | None = None, sleep=asyncio.sleep):
        self.client = httpx.AsyncClient(base_url=url.rstrip("/"), timeout=httpx.Timeout(EMBEDDING_TIMEOUT_SECONDS),
                                        transport=transport, trust_env=False, follow_redirects=False)
        self.sleep = sleep

    async def embed(self, text: str) -> list[float]:
        started = time.monotonic()
        busy = 0
        while True:
            async def call():
                try:
                    return await self.client.post("/embed", json={"inputs": [text], "normalize": True,
                                                                  "truncate": True})
                except httpx.TimeoutException:
                    raise IfpError(504, "embedding_timeout", "x") from None
                except httpx.HTTPError:
                    raise IfpError(503, "embedding_unavailable", "x") from None

            try:
                response = await _starting_retry(call)
            except IfpError as error:
                log_event("embedding_failed", "warning", reason=error.code,
                          duration_ms=int((time.monotonic() - started) * 1000))
                raise embedding_unavailable() from None
            if response.status_code == 429 and busy < EMBEDDING_BUSY_RETRIES:
                busy += 1
                await self.sleep(1.0)
                continue
            break
        if 400 <= response.status_code < 500 and response.status_code != 429:
            log_event("embedding_caller_error", "error", status=response.status_code, inputs=1)
            raise embedding_unavailable()
        if response.status_code != 200:
            log_event("embedding_failed", "warning", status=response.status_code)
            raise embedding_unavailable()
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if (not isinstance(answer, list) or len(answer) != 1 or not isinstance(answer[0], list)
                or len(answer[0]) != EMBEDDING_DIMENSIONS
                or not all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)
                           for n in answer[0])):
            log_event("embedding_answer_invalid", "error", vectors=len(answer) if isinstance(answer, list) else None,
                      dimensions=len(answer[0]) if isinstance(answer, list) and answer and isinstance(answer[0], list)
                      else None)
            raise embedding_unavailable()
        log_event("embedding_done", "debug", duration_ms=int((time.monotonic() - started) * 1000))
        return [float(n) for n in answer[0]]

    async def aclose(self) -> None:
        await self.client.aclose()


# ------------------------------------------------------------------ catalog-api (api/catalog-api.md 5.7-5.11)

CATALOG_UNAVAILABLE_MESSAGE = "The data catalog cannot be reached."
CATALOG_PAGE = 100
CATALOG_MAX_ITEMS = 500


def catalog_unavailable() -> IfpError:
    return IfpError(503, "catalog_api_unavailable", CATALOG_UNAVAILABLE_MESSAGE)


class Catalog:
    """The reads of catalog-api for catalog_lookup, with the assertion and the caller's session
    token; the catalog filters its entries by the token's walls. 404 (unknown, or outside the
    session's walls) is None: no facts. Not reachable, 5xx or an answer of another shape is 503
    catalog_api_unavailable; an expired session is 401 session_expired."""

    def __init__(self, url: str, client: ServiceClient | None = None):
        self.client = client or service_client("catalog-api", url)

    async def get(self, path: str, token: str, params: dict | None = None) -> dict | None:
        try:
            response = await _starting_retry(lambda: self.client.request("GET", path, bearer=token, params=params))
        except IfpError:
            raise catalog_unavailable() from None
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            code = _error_code(response)
            log_event("catalog_refused", "warning", status=response.status_code, code=code)
            if code == "session_expired":
                raise IfpError(401, "session_expired", SESSION_EXPIRED_MESSAGE)
            raise catalog_unavailable()
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            log_event("catalog_answer_invalid", "error")
            raise catalog_unavailable()
        return answer

    async def products(self, token: str, flag: str) -> list[dict]:
        """GET /v1/products?<flag>=true, every page (at most CATALOG_MAX_ITEMS products)."""
        items: list[dict] = []
        cursor = None
        while True:
            params = {flag: "true", "limit": str(CATALOG_PAGE)}
            if cursor:
                params["cursor"] = cursor
            answer = await self.get("/v1/products", token, params)
            page = (answer or {}).get("items")
            if not isinstance(page, list) or not all(isinstance(item, dict) for item in page):
                log_event("catalog_answer_invalid", "error")
                raise catalog_unavailable()
            items.extend(page)
            cursor = (answer or {}).get("next_cursor")
            if not cursor or len(items) >= CATALOG_MAX_ITEMS:
                return items[:CATALOG_MAX_ITEMS]

    async def aclose(self) -> None:
        await self.client.aclose()
