"""What the L2 and L3 tests of the builder share: database connections, builds made in this
process exactly the way the service makes them (app.pipeline, app.store), and calls to the
services of the project with the builder's own key.

Every value here belongs to the throw-away project of compose.test.yaml.
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import math
import os
import secrets
import time
from dataclasses import dataclass

import httpx
import psycopg

from ifp_common import clock
from ifp_common.http import ServiceClient

from app import generated, pipeline, store
from app.config import load_settings
from app.worker import new_password

CELL, REGION = "eu", "EU"
SETTINGS = load_settings()
GEN = generated.load("/app/generated")
MARKERS = {
    "M-EU-001": ["WALLMARK-MEU001-K7Q2", "710001.11"],
    "M-EU-002": ["WALLMARK-MEU002-P4X9", "720002.22"],
    "RL-EU-01": ["WALLMARK-RLEU01-D8T5", "730001.33"],
}


# ------------------------------------------------------------------ databases


def serving(user: str, password: str | None = None, **kw):
    password = password or os.environ[f"IFP_PW_{user.upper()}"]
    return psycopg.connect(host="serving-db-eu", dbname="serving", user=user, password=password, connect_timeout=10,
                           autocommit=True, **kw)


def record(user: str):
    return psycopg.connect(host="record-db-eu", dbname="record", user=user,
                           password=os.environ[f"IFP_PW_{user.upper()}"], connect_timeout=10, autocommit=True)


def reader(build_id: str, password: str):
    return serving("r_" + build_id[2:], password)


def tables_of(build_id: str) -> list[str]:
    with serving("build_verifier") as db:
        return [r[0] for r in db.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relkind = 'r' ORDER BY c.relname", (build_id,)).fetchall()]


def count(build_id: str, table: str, where: str = "true", params=()) -> int:
    with serving("build_verifier") as db:
        return db.execute(f'SELECT count(*) FROM "{build_id}"."{table}" WHERE {where}', params).fetchone()[0]


def markers_in(build_id: str, markers: list[str]) -> list[tuple[str, str]]:
    """Every (table, marker) where a row of the build holds the marker in any column."""
    found = []
    with serving("build_verifier") as db:
        for table in tables_of(build_id):
            for marker in markers:
                hit = db.execute(f'SELECT count(*) FROM "{build_id}"."{table}" t WHERE t::text LIKE %s',
                                 (f"%{marker}%",)).fetchone()[0]
                if hit:
                    found.append((table, marker))
    return found


# ------------------------------------------------------------------ calls as projection-builder


def call(audience: str, url: str, method: str, path: str, **kw) -> httpx.Response:
    async def go():
        client = ServiceClient(audience, url, timeout=60)
        try:
            return await client.request(method, path, **kw)
        finally:
            await client.aclose()
    return asyncio.run(go())


def registry(method: str, path: str, **kw) -> httpx.Response:
    return call("registry-api", "http://registry-api-eu:8000", method, path, **kw)


def catalog_stamps(products: list[str]) -> list[dict]:
    response = call("catalog-api", "http://catalog-api-eu:8000", "GET", "/v1/source-stamps",
                    params={"products": ",".join(products)})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def build_test_session(projection: str = "risk", wall_scope: str = "eu-m001", time_pair=None) -> tuple[str, str]:
    response = call("session-service", "http://session-service-eu:8000", "POST", "/v1/build-test-sessions",
                    json={"projection": projection, "wall_scope": wall_scope,
                          "time_pair": time_pair or {"mode": "latest"}})
    assert response.status_code == 201, response.text
    body = response.json()
    return body["session_token"], body["session"]["sid"]


def close_session(sid: str) -> None:
    call("session-service", "http://session-service-eu:8000", "POST", f"/v1/sessions/{sid}/close",
         json={"reason": "work_done"})


def slot_status(slot_no: int) -> dict:
    nn = f"{slot_no:02d}"
    response = call(f"neo4j-slot-{nn}", f"http://neo4j-slot-{nn}-eu:8000", "GET", "/v1/status")
    assert response.status_code == 200, response.text
    return response.json()


def run_template(slot_no: int, token: str, build_id: str, template_id: str, parameters: dict) -> httpx.Response:
    """POST /v1/run on a Neo4j slot (api/neo4j-supervisor.md 6.1): a compiled template by id,
    the parameters as the query API binds them (ifp_common.templates.bind), no deny."""
    nn = f"{slot_no:02d}"
    return call(f"neo4j-slot-{nn}", f"http://neo4j-slot-{nn}-eu:8000", "POST", "/v1/run",
                json={"template_id": template_id, "build_id": build_id, "parameters": parameters,
                      "timeout_seconds": 20}, bearer=token)


def bindings(template: dict, response: httpx.Response) -> list[dict]:
    """The slot's rows restored (decimals from scaled integers; ifp_common.templates.restore) in
    the column -> {"value": ...} form that ifp_common.questions.matches compares."""
    from ifp_common.templates import restore

    body = response.json()
    rows = restore(template, body["columns"], body["rows"])
    out = []
    for row in rows:
        out.append({name: {"type": "literal", "value": ("true" if value is True else "false" if value is False
                                                         else str(value))}
                    for name, value in row.items() if value is not None})
    return out


def live_build(projection: str = "risk", wall_scope: str = "eu-m001") -> dict | None:
    response = registry("GET", "/v1/builds", params={"status": "live", "kind": "standing",
                                                      "projection": projection, "wall_scope": wall_scope})
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    return items[0] if items else None


def audit_events() -> list[dict]:
    return httpx.get("http://audit-service-eu:8000/_test/events", timeout=10).json()["items"]


def embedding_mode(mode: str) -> None:
    httpx.post("http://embedding-eu:8000/_test/mode", json={"mode": mode}, timeout=10).raise_for_status()


def wait(predicate, timeout: float = 300, every: float = 2, what: str = "condition"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(every)
    raise AssertionError(f"{what} not reached in {timeout} s (last: {last!r})")


# ------------------------------------------------------------------ builds made in this process


def vectors(texts: list[str]) -> list[list[float]]:
    """The vectors of the embedding stand-in (fake_embedding.py): same text, same vector."""
    out = []
    for text in texts:
        numbers, counter = [], 0
        while len(numbers) < 384:
            digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
            numbers.extend((b - 127.5) / 127.5 for b in digest)
            counter += 1
        numbers = numbers[:384]
        norm = math.sqrt(sum(n * n for n in numbers)) or 1.0
        out.append([round(n / norm, 6) for n in numbers])
    return out


@dataclass
class Built:
    ctx: store.Ctx
    contents: store.Contents
    selection: store.Selection
    password: str | None

    @property
    def build_id(self) -> str:
        return self.ctx.build_id


def make(projection: str, wall_scope: str, *, walls: list | None = None, time_mode: str = "latest",
         as_of: datetime.date | None = None, known_at: datetime.datetime | None = None, scope_filter: bool = True,
         set_scope: bool = True, declared_walls: list | None = None, patch_items=None, row_cap: int | None = None,
         lock: bool = True) -> Built:
    """Steps 1 to 5 and the lock, as app.worker does them, without the queue and the slot."""
    plan = GEN.plans[projection]
    scope = GEN.scope(wall_scope)
    walls = sorted(walls if walls is not None else scope["walls"])
    now = clock.now().replace(microsecond=0)
    ctx = store.Ctx(build_id="b_" + secrets.token_hex(16), request_id="req_" + secrets.token_hex(16),
                    projection=projection, wall_scope=wall_scope, walls=walls, region=REGION,
                    kind="standing" if time_mode == "latest" else "requested", time_mode=time_mode,
                    as_of=as_of or SETTINGS.ifp_demo_date or now.date(), known_at=known_at or now, cutoff=now)
    items = catalog_stamps(plan["sources"])
    if patch_items:
        patch_items(items)
    by_product, used, left_out = pipeline.sources(plan, items, time_mode)
    ctx.sources = used
    store.create_schema(SETTINGS, plan, ctx.build_id, declared_walls or walls)
    selection = store.select(SETTINGS, plan, ctx, scope_filter=scope_filter, set_scope=set_scope,
                             declared_walls=declared_walls)
    analysed = pipeline.analyse(plan, selection, REGION)
    pipeline.check_vectors(analysed.chunks, vectors([c["text"] for c in analysed.chunks]))
    contents = pipeline.compose(ctx=ctx, plan=plan, gen=GEN, row_cap=row_cap or SETTINGS.build_row_cap,
                                selection=selection, analysed=analysed, by_product=by_product, used=used,
                                left_out=left_out, items=items,
                                tests_mode="full" if time_mode == "latest" else "structural", tests_planned=8)
    store.write(SETTINGS, plan, ctx, contents)
    password = None
    if lock:
        password = new_password()
        store.lock(SETTINGS, ctx.build_id, password)
    return Built(ctx=ctx, contents=contents, selection=selection, password=password)


def record_count(record_table: str, walls: list | None, as_of, known_at, cutoff, sources: list[str],
                 key: str = "id") -> int:
    """An independent count of the selection rule (data-model.md, 2.8) as record_owner, who sees
    every row: with `walls` the rows within the scope and region, without it every row."""
    scope = ""
    params = {"k": known_at, "c": cutoff, "a": as_of, "s": sources}
    if walls is not None:
        scope = " AND walls <@ %(w)s::text[] AND residency IN ('GLOBAL', 'EU')"
        params["w"] = "{" + ",".join(walls) + "}"
    sql = (f"WITH known AS (SELECT DISTINCT ON ({key}, valid_from) * FROM {record_table} "
           f"WHERE known_at <= %(k)s AND recorded_at <= %(c)s AND source = ANY(%(s)s){scope} "
           f"ORDER BY {key}, valid_from, known_at DESC, recorded_at DESC, row_id DESC) "
           f"SELECT count(*) FROM (SELECT DISTINCT ON ({key}) * FROM known WHERE NOT retracted "
           f"AND valid_from <= %(a)s AND (valid_to IS NULL OR valid_to > %(a)s) ORDER BY {key}, valid_from DESC) x")
    with record("record_owner") as db:
        return db.execute(sql, params).fetchone()[0]


def manifest_of(build_id: str) -> dict:
    with serving("build_verifier") as db:
        return db.execute(f'SELECT document FROM "{build_id}".manifest').fetchone()[0]


def dump(obj) -> str:
    return json.dumps(obj, default=str, sort_keys=True)
