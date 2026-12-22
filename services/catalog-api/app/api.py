"""The HTTP API of catalog-api (docs/contracts/api/catalog-api.md, section 5).

create_catalog_app() builds the application from its parts, so that the unit tests can give it
a store of their own. app.main gives it the real ones.

Who may call what is written once, in the table CALLERS below, next to the section of the
contract it comes from. Every route names its line of that table.

The wall filter (section 4): an entry is visible to a session if every wall of the entry is
among the walls of the session's one scope, or the session is all-walls. The scope is read from
the session token only. An entry that is not visible does not exist for the caller.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import os
import sys
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from ifp_common import release as release_module
from ifp_common import walls as walls_module
from ifp_common.app import create_app
from ifp_common.assertion import NOT_ALLOWED_MESSAGE, Caller, require_caller
from ifp_common.audit import AuditClient
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims, require_session

from app import rules
from app.config import Settings
from app.db import UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE

AUDIENCE = "catalog-api"

# ---- who may call which route (section 2 of the contract; topology.yaml, allowed_calls)
READERS = ("query-api", "systems-query", "oversight-service")
CALLERS = {
    "lists": ("ingest-batch",),                                     # 5.1
    "register": ("ingest-batch",),                                  # 5.2
    "lineage_write": ("ingest-batch", "projection-builder"),        # 5.3
    "quality": ("ingest-batch",),                                   # 5.4
    "freshness": ("ingest-batch", "tick-ingest"),                   # 5.5
    "source_stamps": ("projection-builder",),                       # 5.6
    "read": READERS,                                                # 5.7 to 5.10
}
# 5.5: tick-ingest sets the freshness of this one product only.
TICK_INGEST, TICK_PRODUCT = "tick-ingest", "market.ticks"
# 4, check 3: oversight-service reads with a steward session only.
STEWARD_CALLER = "oversight-service"
STEWARD_MESSAGE = "This call needs a steward session."

MAX_BODY_BYTES = 4 * 1024 * 1024  # the glossary of the demo is about 70 KB, a contract a few KB
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0


@dataclass
class Runtime:
    """What the routes work with. One per application."""

    settings: Settings
    store: object  # app.store.PgStore, or the stand-in of the unit tests
    audit: AuditClient
    released: bool = False  # True once release.loaded is in the audit trail
    release_path: str = release_module.DEFAULT_PATH
    tasks: list = field(default_factory=list)

    @property
    def cell(self) -> str:
        return self.settings.ifp_cell

    @property
    def region(self) -> str:
        return rules.REGION_OF_CELL[self.settings.ifp_cell]


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def now() -> datetime.datetime:
    from ifp_common import clock

    return clock.now()


# ------------------------------------------------------------------ request helpers


def query(request: Request, allowed: tuple[str, ...]) -> dict:
    """The query parameters, strictly: an unknown name is refused, and so is a name given twice."""
    out: dict = {}
    for name in request.query_params.keys():
        values = request.query_params.getlist(name)
        if name not in allowed or len(values) != 1:
            raise rules.invalid()
        out[name] = values[0]
    return out


def _no_constant(name: str):
    raise ValueError("not a JSON number")


async def body_of(request: Request):
    """The JSON body, at most MAX_BODY_BYTES. Anything else is 422 validation_failed."""
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
        raise rules.invalid()
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise rules.invalid()
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks).decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise rules.invalid() from None


async def serving(request: Request) -> None:
    """Before release.loaded is recorded no /v1/ route is served (section 7)."""
    if not runtime_of(request).released:
        raise IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)


async def reader(request: Request, caller: Caller = Depends(require_caller(*CALLERS["read"])),
                 session: SessionClaims = Depends(require_session(AUDIENCE))) -> SessionClaims:
    """Section 4: assertion of a reader, a session token for catalog-api, and for
    oversight-service a steward session."""
    if caller.identity == STEWARD_CALLER and not (session.kind == "steward" and session.flags.get("steward") is True):
        log_event("session_refused", "warning", iss=caller.identity, code="steward_session_required")
        raise IfpError(403, "steward_session_required", STEWARD_MESSAGE)
    return session


def visible_products(products: dict[str, dict], session: SessionClaims) -> dict[str, dict]:
    return {pid: product for pid, product in products.items() if session.sees(product["walls"])}


async def one_visible(rt: Runtime, product_id: str, session: SessionClaims, *, with_contract: bool = False) -> dict:
    """The product if it exists and the session may see it; 404 not_found otherwise (the
    same answer for both, so the existence of a walled product is not given away)."""
    if not rules.PRODUCT_ID.fullmatch(product_id):
        raise rules.not_found()
    products = await rt.store.products(product_id, with_contract=with_contract)
    product = products.get(product_id)
    if product is None or not session.sees(product["walls"]):
        raise rules.not_found()
    return product


# ------------------------------------------------------------------ the routes

v1 = APIRouter(prefix="/v1", dependencies=[Depends(serving)])


@v1.put("/owners")
async def put_owners(request: Request, caller: Caller = Depends(require_caller(*CALLERS["lists"]))) -> dict:
    """5.1: replace the owner list in one transaction."""
    owners = rules.check_owners(await body_of(request))
    result = await runtime_of(request).store.replace_owners(owners)
    if result == "owner_in_use":
        raise IfpError(409, "owner_in_use", "An owner that a data product still names cannot be dropped.")
    return {"count": result}


@v1.put("/glossary")
async def put_glossary(request: Request, caller: Caller = Depends(require_caller(*CALLERS["lists"]))) -> dict:
    """5.1: replace the glossary in one transaction."""
    terms = rules.check_glossary(await body_of(request))
    return {"count": await runtime_of(request).store.replace_glossary(terms)}


@v1.put("/products/{product_id}")
async def register_product(product_id: str, request: Request,
                           caller: Caller = Depends(require_caller(*CALLERS["register"]))) -> JSONResponse:
    """5.2: register a data product (idempotent)."""
    rt = runtime_of(request)
    product = rules.check_product(product_id, await body_of(request))

    def check(*, owner_known: bool, input_rules: dict) -> None:
        rules.check_registration(product, owner_known=owner_known, input_rules=input_rules, region=rt.region)

    stored, created = await rt.store.register(product, check)
    return JSONResponse(status_code=201 if created else 200, content=rules.product_view(stored, now()))


@v1.post("/lineage")
async def post_lineage(request: Request,
                       caller: Caller = Depends(require_caller(*CALLERS["lineage_write"]))) -> JSONResponse:
    """5.3: record one OpenLineage run event."""
    rt = runtime_of(request)
    event = rules.check_lineage_event(await body_of(request), rt.cell)
    created = await rt.store.record_event(event, rt.cell)
    return JSONResponse(status_code=201 if created else 200, content={"event_id": event["event_id"]})


@v1.post("/products/{product_id}/quality")
async def post_quality(product_id: str, request: Request,
                       caller: Caller = Depends(require_caller(*CALLERS["quality"]))) -> JSONResponse:
    """5.4: record a quality score."""
    score = rules.check_quality(await body_of(request))
    if not rules.PRODUCT_ID.fullmatch(product_id):
        raise rules.not_found()
    result = await runtime_of(request).store.add_quality(product_id, score)
    if result == "not_found":
        raise rules.not_found()
    if result == "already_recorded":
        raise IfpError(409, "already_recorded", "A score of this product at this moment is recorded already.")
    return JSONResponse(status_code=201, content=rules.quality_answer(product_id, result))


@v1.put("/products/{product_id}/freshness")
async def put_freshness(product_id: str, request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["freshness"]))) -> dict:
    """5.5: record a load. tick-ingest may do so for market.ticks only."""
    if caller.identity == TICK_INGEST and product_id != TICK_PRODUCT:
        log_event("assertion_refused", "warning", iss=caller.identity, code="caller_not_allowed")
        raise IfpError(403, "caller_not_allowed", NOT_ALLOWED_MESSAGE)
    loaded, known = rules.check_freshness(await body_of(request))
    if not rules.PRODUCT_ID.fullmatch(product_id):
        raise rules.not_found()
    row = await runtime_of(request).store.set_freshness(product_id, loaded, known)
    if row is None:
        raise rules.not_found()
    return rules.freshness_answer(product_id, row, now())


@v1.get("/source-stamps")
async def source_stamps(request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["source_stamps"]))) -> dict:
    """5.6: what a build copies about its sources. Every asked product must be registered."""
    values = query(request, ("products",))
    if "products" not in values:
        raise rules.invalid("products")
    asked = values["products"].split(",")
    if not asked or len(asked) > rules.MAX_STAMP_PRODUCTS or len(set(asked)) != len(asked) \
            or not all(rules.PRODUCT_ID.fullmatch(name) for name in asked):
        raise rules.invalid("products")
    products = await runtime_of(request).store.products()
    if any(name not in products for name in asked):
        raise IfpError(422, "source_not_registered", "A source product of this build is not registered.")
    moment = now()
    return {"items": [rules.stamp_view(products[name], moment) for name in asked], "next_cursor": None}


@v1.get("/products")
async def list_products(request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.7: the products the session may see, ordered by product_id."""
    values = query(request, ("family", "owner", "below_quality_target", "stale", "limit", "cursor"))
    if "family" in values and values["family"] not in rules.FAMILIES:
        raise rules.invalid("family")
    below, stale = rules.flag_of(values, "below_quality_target"), rules.flag_of(values, "stale")
    rules.limit_of(values)
    moment = now()
    products = visible_products(await runtime_of(request).store.products(), session)
    chosen = [
        product for _, product in sorted(products.items())
        if values.get("family", product["family"]) == product["family"]
        and values.get("owner", product["owner"]) == product["owner"]
        and (below is None or rules.below_target(product) == below)
        and (stale is None or rules.is_stale(product, moment) == stale)
    ]
    found = rules.page(chosen, lambda product: product["product_id"], values)
    return {"items": [rules.product_view(product, moment) for product in found["items"]],
            "next_cursor": found["next_cursor"]}


@v1.get("/products/{product_id}")
async def get_product(product_id: str, request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.7: one product, with its contract."""
    query(request, ())
    product = await one_visible(runtime_of(request), product_id, session, with_contract=True)
    return rules.product_view(product, now(), with_contract=True)


@v1.get("/products/{product_id}/lineage")
async def product_lineage(product_id: str, request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.8: the lineage graph around a product, and the builds that read it."""
    values = query(request, ("depth",))
    depth = rules.DEFAULT_DEPTH
    if "depth" in values:
        if not values["depth"].isdigit() or not 1 <= int(values["depth"]) <= rules.MAX_DEPTH:
            raise rules.invalid("depth")
        depth = int(values["depth"])
    rt = runtime_of(request)
    products = await rt.store.products()
    if product_id not in products or not session.sees(products[product_id]["walls"]):
        raise rules.not_found()
    graph = rules.lineage_graph(product_id, products, depth, session.sees)
    builds = []
    for row in await rt.store.newest_build_events():
        build = rules.build_of(row)
        if build is None or ("product:" + product_id) not in row["inputs"] or not session.sees(row["walls"]):
            continue
        builds.append({"projection": build[0], "wall_scope": build[1], "last_event_time": rules.ts(row["event_time"])})
    graph["builds"] = sorted(builds, key=lambda item: (item["projection"], item["wall_scope"]))
    return graph


@v1.get("/lineage/events")
async def lineage_events(request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.8: lineage events, newest first, filtered by the wall rule."""
    values = query(request, ("product_id", "job_name", "run_id", "from", "to", "limit", "cursor"))
    limit = rules.limit_of(values)
    filters: dict = {}
    for name, key in (("product_id", "product_id"), ("job_name", "job_name"), ("run_id", "run_id")):
        if name in values:
            if not rules.is_text(values[name], max_len=300):
                raise rules.invalid(name)
            filters[key] = values[name]
    for name, key in (("from", "time_from"), ("to", "time_to")):
        if name in values:
            moment = rules.parse_ts(values[name])
            if moment is None:
                raise rules.invalid(name)
            filters[key] = moment
    if "cursor" in values:
        after = rules.decode_cursor(values["cursor"])
        moment = rules.parse_ts(after[0]) if isinstance(after, list) and len(after) == 2 else None
        if moment is None or not isinstance(after[1], str):
            raise rules.invalid("cursor")
        filters["after"] = (moment, after[1])
    rows = await runtime_of(request).store.events(walls=list(session.walls), all_walls=session.all_walls,
                                                  limit=limit + 1, **filters)
    # The same rule again in Python: a row the store let through by mistake is still left out.
    rows = [row for row in rows if session.sees(row["walls"])]
    chosen = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = chosen[-1]
        next_cursor = rules.encode_cursor([last["event_time"].isoformat(), last["event_id"]])
    return {"items": [rules.event_view(row) for row in chosen], "next_cursor": next_cursor}


@v1.get("/glossary")
async def list_glossary(request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.9: glossary terms. No wall filter."""
    values = query(request, ("domain", "kind", "q", "limit", "cursor"))
    if "kind" in values and values["kind"] not in rules.TERM_KINDS:
        raise rules.invalid("kind")
    if "q" in values and not rules.is_text(values["q"], max_len=200):
        raise rules.invalid("q")
    rules.limit_of(values)
    chosen = [
        row for row in await runtime_of(request).store.glossary()
        if values.get("domain", row["domain"]) == row["domain"] and values.get("kind", row["kind"]) == row["kind"]
        and ("q" not in values or rules.term_matches(row, values["q"]))
    ]
    found = rules.page(chosen, lambda row: row["term"], values)
    return {"items": [rules.term_view(row) for row in found["items"]], "next_cursor": found["next_cursor"]}


@v1.get("/glossary/{term:path}")
async def get_term(term: str, request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.9: one glossary term, written with its prefix."""
    query(request, ())
    for row in await runtime_of(request).store.glossary():
        if row["term"] == term:
            return rules.term_view(row)
    raise rules.not_found()


@v1.get("/owners")
async def list_owners(request: Request, session: SessionClaims = Depends(reader)) -> dict:
    """5.10: the owners. No wall filter."""
    values = query(request, ("limit", "cursor"))
    rows = await runtime_of(request).store.owners()
    found = rules.page(rows, lambda row: row["owner"], values)
    return {"items": [rules.owner_view(row) for row in found["items"]], "next_cursor": found["next_cursor"]}


# ------------------------------------------------------------------ release.loaded, the application


def load_release(path: str) -> tuple[dict | None, str | None]:
    """(the release fingerprint, None) or (None, the reason it cannot be used)."""
    if not os.path.isfile(path):
        return None, "release_file_missing"
    try:
        return release_module.load_release(path), None
    except (OSError, ValueError, RecursionError):
        return None, "release_file_unusable"


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """Write the audit event release.loaded (section 6). Until it is written, no /v1/ route is
    served. Tried again and again: audit-service may start after this one."""
    delay = RELEASE_RETRY_FIRST_SECONDS
    last_reason = None
    while True:
        document, reason = load_release(rt.release_path)
        if document is not None:
            try:
                audit_ref = await rt.audit.release_loaded(document)
            except IfpError:
                reason = "audit_unavailable"
            except (ValueError, KeyError, TypeError):
                reason = "release_file_unusable"  # values the audit trail does not take
            else:
                rt.released = True
                log_event("release_recorded", audit_ref=audit_ref, release=document["release"])
                return
        if reason != last_reason:
            if reason.startswith("release_file"):
                print(f"catalog-api: the release fingerprint {rt.release_path} is missing or cannot be used; "
                      "no /v1/ route is served.", file=sys.stderr, flush=True)
            log_event("release_not_recorded", "error", reason=reason)
            last_reason = reason
        await sleep(delay)
        delay = min(delay * 2, RELEASE_RETRY_MAX_SECONDS)


def create_catalog_app(rt: Runtime, *, keyset=None, start_release_task: bool = True) -> FastAPI:
    """The application. `keyset`: the public keys (default: read from IFP_KEYS_DIR at first use)."""

    async def platform_db() -> bool:
        return await rt.store.ping()

    async def release_recorded() -> bool:
        return rt.released

    app = create_app(rt.settings, ready_checks={"platform_db": platform_db, "release_recorded": release_recorded})
    app.state.runtime = rt
    app.state.audit = rt.audit  # the shared dependencies audit a refused assertion with it (call.refused)
    app.state.wall_scopes = walls_module.NOT_HELD  # the image holds no policy data (generated-layout.md, 7.1)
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
            await rt.store.close()

    app.router.lifespan_context = lifespan
    return app
