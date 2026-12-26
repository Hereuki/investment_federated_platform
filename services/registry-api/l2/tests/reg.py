"""What the database tests of registry-api share: signed calls, the builder's steps, the
database as the owner role, the audit stand-in, and requests fired from several processes
at the same moment.

Everything a test does to the registry goes through its HTTP API with a real assertion,
signed with the key that keys-init made for the calling identity. The database is touched
directly (as registry_owner) only to empty it between tests, to move a time into the past,
to seed rows for a contention test, and to look at the result.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import multiprocessing
import os
import secrets
import time

import httpx
import jwt
import psycopg
from cryptography.hazmat.primitives import serialization
from psycopg.rows import dict_row

from ifp_common.assertion import AssertionSigner
from ifp_common.envelope import canonical_json

UTC = datetime.timezone.utc
CELL = os.environ.get("IFP_CELL", "eu")
REGISTRY = os.environ.get("REGISTRY_URL", "http://registry-api-eu:8000")
TWIN = os.environ.get("REGISTRY_TWIN_URL", "http://registry-api-twin-eu:8000")
BARE = os.environ.get("REGISTRY_BARE_URL", "http://registry-api-bare-eu:8000")
GRAPH = os.environ.get("REGISTRY_GRAPH_URL", "http://registry-api-graph-eu:8000")  # Research both (and Trading neo4j)
AUDIT = os.environ.get("AUDIT_URL", "http://audit-service-eu:8000")
KEYS = os.environ.get("TEST_KEYS_DIR", "/keys")
DB_HOST = os.environ.get("PLATFORM_DB_HOST", "platform-db-eu")
SCRATCH_DB_HOST = os.environ.get("SCRATCH_DB_HOST", "platform-db-scratch-eu")
# The fixture's state (compose.test.yaml): Trading switched to Neo4j on every instance, so the
# Ontop pool is 9 (9 + Trading's standing build = caps.slots_per_cell, 10) and the Neo4j pool the
# 2 extra spares of branch 44. Trading's builds take Neo4j slots and need their membership record.
SLOTS = 9
GRAPH_SLOTS = 2  # drawing 07: the Neo4j pool from branch 44
NEO4J_PROJECTIONS = ("trading",)  # REGISTRY_ENGINE_<PROJECTION>=neo4j on every instance

PERSON_A = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
PERSON_B = "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c"
PERSON_C = "5c6d7e8f-9a0b-4c1d-8e2f-3a4b5c6d7e8f"
QUERY_INSTANCES = ("query-api", "steward-query", "systems-query", "xregion-query")
# The eight standing builds of the demo, per cell (generated/policy/data.json, standing_builds).
STANDING_PAIRS = (
    ("research", "eu-public"), ("research", "eu-rl01"), ("risk", "eu-m001"), ("risk", "eu-m002"),
    ("client", "eu-m001"), ("client", "eu-m002"), ("trading", "eu-m001"), ("ops", "eu-public"),
)
# The seven of them that take an Ontop slot in the fixture's state (Trading is on Neo4j).
ONTOP_STANDING_PAIRS = tuple(pair for pair in STANDING_PAIRS if pair[0] not in NEO4J_PROJECTIONS)
WALLS_OF_SCOPE = {"eu-public": [], "eu-m001": ["M-EU-001"], "eu-m002": ["M-EU-002"], "eu-rl01": ["RL-EU-01"],
                  "eu-all": ["M-EU-001", "M-EU-002", "RL-EU-01"]}


def ts(moment: datetime.datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def now() -> datetime.datetime:
    return datetime.datetime.now(UTC)


# ------------------------------------------------------------------ keys and signed calls

_signers: dict[str, AssertionSigner] = {}
_clients: dict[str, httpx.Client] = {}


def identities() -> list[str]:
    """Every identity whose assertion key this container can read."""
    folder = os.path.join(KEYS, "private")
    return sorted(name for name in os.listdir(folder)
                  if os.access(os.path.join(folder, name, "assertion.key"), os.R_OK))


def _private_key(identity: str, name: str = "assertion.key"):
    with open(os.path.join(KEYS, "private", identity, name), "rb") as handle:
        return serialization.load_pem_private_key(handle.read(), password=None)


def assertion(identity: str, method: str, path: str, *, audience: str = "registry-api") -> str:
    if identity not in _signers:
        _signers[identity] = AssertionSigner(identity, CELL, _private_key(identity))
    return _signers[identity].make(audience, method, path)


def http(base: str) -> httpx.Client:
    if base not in _clients:
        _clients[base] = httpx.Client(base_url=base, timeout=40.0)
    return _clients[base]


def call(identity: str | None, method: str, path: str, *, params=None, json=None, headers=None,
         base: str = REGISTRY) -> httpx.Response:
    """One call to the registry in the name of `identity`, with a fresh assertion."""
    all_headers = dict(headers or {})
    if identity is not None:
        all_headers["X-IFP-Assertion"] = assertion(identity, method, path)
    return http(base).request(method, path, params=params, json=json, headers=all_headers)


def code(response: httpx.Response) -> str | None:
    """The error code of an answer; None for a success."""
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def approval(kind: str, target: dict, *, reason_code: str = "inside_information", requested_by: str = PERSON_A,
             approved_by: str = PERSON_B, **changes) -> str:
    """An approval token as session-service signs it (tokens.md, 5.3), with the cell's real
    session key. `changes` replace claims; a value of ... removes the claim."""
    at = int(time.time())
    apr = "apr_" + secrets.token_hex(16)
    claims = {"iss": "session-service", "cell": CELL, "aud": "registry-api", "apr": apr, "jti": apr, "kind": kind,
              "requested_by": requested_by, "approved_by": approved_by, "target": target,
              "reason_code": reason_code, "iat": at, "exp": at + 120}
    claims.update(changes)
    if "apr" in changes and "jti" not in changes:
        claims["jti"] = claims["apr"]
    claims = {name: value for name, value in claims.items() if value is not ...}
    return jwt.encode(claims, _private_key("session-service", "session.key"), algorithm="EdDSA",
                      headers={"typ": "ifp-approval+jwt", "kid": f"{CELL}.session-service.session"})


# ------------------------------------------------------------------ the steps of a build


def standing_body(projection: str, scope: str, *, by: str = "first-builds", reason: str = "first_start",
                  **more) -> dict:
    return {"projection": projection, "wall_scope": scope, "kind": "standing", "time_mode": "latest",
            "requested_by": "service:" + by, "reason": reason, **more}


def requested_body(projection: str, scope: str, as_of: str = "2026-06-30", known_at: str = "2026-07-15T23:59:59Z",
                   person: str = PERSON_A) -> dict:
    return {"projection": projection, "wall_scope": scope, "kind": "requested", "time_mode": "fixed",
            "as_of": as_of, "known_at": known_at, "requested_by": "person:" + person}


def queue_standing(projection: str, scope: str, *, by: str = "first-builds", base: str = REGISTRY,
                   **more) -> httpx.Response:
    return call(by, "POST", "/v1/build-requests", json=standing_body(projection, scope, by=by, **more), base=base)


def queue_requested(projection: str, scope: str, base: str = REGISTRY, **more) -> httpx.Response:
    return call("query-api", "POST", "/v1/build-requests", json=requested_body(projection, scope, **more), base=base)


def builder(method: str, path: str, *, json=None, params=None, base: str = REGISTRY) -> httpx.Response:
    return call("projection-builder", method, path, json=json, params=params, base=base)


def claim(base: str = REGISTRY) -> httpx.Response:
    return builder("POST", "/v1/build-requests/claim", json={}, base=base)


def reserve(build_id: str, base: str = REGISTRY, pool: str | None = None) -> httpx.Response:
    return builder("POST", f"/v1/builds/{build_id}/reserve-slot", json={"pool": pool} if pool else {}, base=base)


def pool_of(projection: str) -> str:
    """The pool a standing or requested build of `projection` takes in the fixture's state."""
    return "neo4j" if projection in NEO4J_PROJECTIONS else "ontop"


def sha256_of(manifest: dict) -> str:
    return hashlib.sha256(canonical_json(manifest)).hexdigest()


def sha256_text(text: str) -> str:
    """SHA-256 of a text as UTF-8, 64 hex (the membership record's hash, registry-api.md 5.16)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def manifest_of(build: dict, **changes) -> dict:
    """The manifest the builder would write for a build (data-model.md, 3.4): `build` is a
    claim answer, or a row with build_id, projection, wall_scope, walls, region, kind,
    time_mode, as_of and known_at. Reports passed publish tests, at this moment."""
    if "request" in build:
        build = {**build["request"], "build_id": build["build_id"], "walls": build["walls"],
                 "region": build["region"]}
    moment = ts(now())
    standing = build["kind"] == "standing"
    as_of = build["as_of"] if isinstance(build["as_of"], str) else None
    known_at = build["known_at"] if isinstance(build["known_at"], str) else None
    document = {
        "build_id": build["build_id"], "projection": build["projection"], "wall_scope": build["wall_scope"],
        "walls": list(build["walls"]), "region": build["region"], "kind": build["kind"],
        "time_pair": {"mode": build["time_mode"], "as_of": as_of or moment[:10], "known_at": known_at or moment},
        "data_cutoff": known_at or moment,
        "spec_version": "1.0.0", "contract_version": "1.0.0", "ontology_version": "1.0.0",
        "mapping_version": "sha256:" + "a" * 64, "policy_version": "sha256:" + "b" * 64,
        "release": "sha256:" + "c" * 64,
        "embedding_model": "BAAI/bge-small-en-v1.5", "embedding_dimensions": 384,
        "sources": [{"data_product": "internal.holdings", "last_batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
                     "synthetic": True, "records_availability": True}],
        "sources_left_out": [] if standing else ["internal.engagements"],
        "row_counts": {"n_holding": 80, "e_holds_instrument": 80, "chunk": 212},
        "synthetic": True, "resident": True, "items_outside_view": 117,
        "publish_tests": {"mode": "full" if standing else "structural", "passed": 14, "failed": 0},
        "built_at": moment,
    }
    document.update(changes)
    return document


def publish(build_id: str, manifest: dict, *, sha: str | None = None, rollback: bool = False,
            base: str = REGISTRY) -> httpx.Response:
    body = {"manifest": manifest, "manifest_sha256": sha or sha256_of(manifest)}
    if rollback:
        body["rollback"] = True
    return builder("POST", f"/v1/builds/{build_id}/publish", json=body, base=base)


def to_testing(projection: str, scope: str, *, kind: str = "standing", base: str = REGISTRY, **more) -> dict:
    """Queue, claim and reserve: a build in `testing`. Returns the claim answer plus "slot"."""
    queued = (queue_standing(projection, scope, base=base, **more) if kind == "standing"
              else queue_requested(projection, scope, base=base, **more))
    assert queued.status_code == 201, queued.text
    claimed = claim(base)
    assert claimed.status_code == 200, claimed.text
    answer = claimed.json()
    assert answer["request"]["request_id"] == queued.json()["request_id"] and answer["resumed"] is False
    slot = reserve(answer["build_id"], base, pool_of(projection) if pool_of(projection) == "neo4j" else None)
    assert slot.status_code == 200, slot.text
    if slot.json().get("pool") == "neo4j":
        # A build on the Neo4j pool goes live only with its membership record (registry-api.md 5.16).
        ids = ["ISS-GL-0042"]
        recorded = call("projection-builder", "PUT", f"/v1/builds/{answer['build_id']}/membership", base=base,
                        json={"entity_ids": ids, "count": len(ids), "sha256": sha256_text("\n".join(ids))})
        assert recorded.status_code in (200, 201), recorded.text
    return {**answer, "slot": slot.json()}


def make_live(projection: str, scope: str, *, kind: str = "standing", base: str = REGISTRY, **more) -> dict:
    """Queue, claim, reserve and publish. Returns the publish answer plus "manifest"."""
    testing = to_testing(projection, scope, kind=kind, base=base, **more)
    manifest = manifest_of(testing)
    published = publish(testing["build_id"], manifest, base=base)
    assert published.status_code == 200, published.text
    return {**published.json(), "manifest": manifest, "slot": testing["slot"]}


def resolve(projection: str, scope: str, time_pair: dict | None = None, *, by: str = "query-api",
            base: str = REGISTRY) -> httpx.Response:
    return call(by, "POST", "/v1/builds/resolve", base=base,
                json={"projection": projection, "wall_scope": scope, "time_pair": time_pair or {"mode": "latest"}})


def release_and_retire(build_id: str, slot_no: int | None, pool: str = "ontop") -> None:
    """What the builder does with a replaced build: free its slot, then retire it."""
    if slot_no is not None:
        released = builder("POST", f"/v1/slots/{slot_no}/release", params={"pool": pool}, json={})
        assert released.status_code == 200, released.text
    retired = builder("POST", f"/v1/builds/{build_id}/retire", json={})
    assert retired.status_code == 200, retired.text


# ------------------------------------------------------------------ the database


def connect(user: str = "registry_owner", *, host: str = DB_HOST, dbname: str = "registry",
            password: str | None = None, **more) -> psycopg.Connection:
    if password is None:
        password = os.environ["IFP_PW_" + user.upper()]
    return psycopg.connect(host=host, port=5432, dbname=dbname, user=user, password=password, autocommit=True,
                           row_factory=dict_row, connect_timeout=5, options="-c timezone=UTC", **more)


def sql(query: str, params=(), *, user: str = "registry_owner", host: str = DB_HOST) -> list[dict]:
    with connect(user, host=host) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else []


def reset_state() -> None:
    """An empty registry: no build, no request, no restriction, SLOTS idle Ontop slots and GRAPH_SLOTS
    idle Neo4j slots of generation 0."""
    with connect() as connection, connection.transaction():
        # reg.cell_state is emptied and made again: its trigger lets nobody, not even the
        # owner, set the time of the last restriction change back.
        connection.execute("TRUNCATE reg.build_request, reg.build, reg.slot, reg.build_membership, "
                           "reg.build_member_set, reg.restriction, reg.cell_state")
        connection.execute("INSERT INTO reg.slot (pool, slot_no, state, generation, updated_at) "
                           "SELECT 'ontop', n, 'idle', 0, now() FROM generate_series(1, %s) AS n", (SLOTS,))
        connection.execute("INSERT INTO reg.slot (pool, slot_no, state, generation, updated_at) "
                           "SELECT 'neo4j', n, 'idle', 0, now() FROM generate_series(1, %s) AS n", (GRAPH_SLOTS,))
        connection.execute("INSERT INTO reg.cell_state (one_row) VALUES (true)")


def backdate_published_at(build_id: str, interval: str) -> None:
    """Make a build look as if its tests had passed `interval` ago. The tables refuse a change
    of published_at even to the owner (trigger build_guard), so the owner switches the trigger
    off for this one statement - something no role of the service can do."""
    with connect() as connection, connection.transaction():
        connection.execute("ALTER TABLE reg.build DISABLE TRIGGER build_guard")
        connection.execute("UPDATE reg.build SET published_at = now() - %s::interval WHERE build_id = %s",
                           (interval, build_id))
        connection.execute("ALTER TABLE reg.build ENABLE TRIGGER build_guard")


def dump() -> dict:
    """Every row of the registry, for "nothing changed" checks."""
    return {
        "build": sql("SELECT * FROM reg.build ORDER BY build_id"),
        "build_request": sql("SELECT * FROM reg.build_request ORDER BY request_id"),
        "slot": sql("SELECT * FROM reg.slot ORDER BY pool, slot_no"),
        "build_membership": sql("SELECT * FROM reg.build_membership ORDER BY build_id, entity_id"),
        "build_member_set": sql("SELECT * FROM reg.build_member_set ORDER BY build_id"),
        "restriction": sql("SELECT * FROM reg.restriction ORDER BY restriction_id"),
        "cell_state": sql("SELECT * FROM reg.cell_state"),
    }


def seed_building(projection: str, scope: str, count: int = 1) -> list[str]:
    """Rows of reg.build in `building` that no request stands behind, written as the owner:
    the only way to have several builds wait for a slot or a switch at the same time (the
    API claims one request at a time)."""
    made = []
    with connect() as connection:
        for _ in range(count):
            build_id = "b_" + secrets.token_hex(16)
            connection.execute(
                "INSERT INTO reg.build (build_id, projection, wall_scope, walls, region, kind, time_mode, status, "
                "created_at) VALUES (%s, %s, %s, %s, 'EU', 'standing', 'latest', 'building', now())",
                (build_id, projection, scope, WALLS_OF_SCOPE[scope]))
            made.append(build_id)
    return made


def seeded_row(build_id: str, projection: str, scope: str) -> dict:
    return {"build_id": build_id, "projection": projection, "wall_scope": scope, "walls": WALLS_OF_SCOPE[scope],
            "region": "EU", "kind": "standing", "time_mode": "latest", "as_of": None, "known_at": None}


def problems() -> list[str]:
    """Every broken rule of the registry's state, read from the tables. Empty when all hold.
    Checked after every test and inside the contention tests."""
    found = []
    slots = sql("SELECT * FROM reg.slot WHERE pool = 'ontop' ORDER BY slot_no")
    builds = {row["build_id"]: row for row in sql("SELECT * FROM reg.build")}
    with_record = {row["build_id"] for row in sql("SELECT build_id FROM reg.build_member_set")}
    requests = sql("SELECT * FROM reg.build_request")
    if [slot["slot_no"] for slot in slots] != list(range(1, SLOTS + 1)):
        found.append(f"slots are {[slot['slot_no'] for slot in slots]}")
    live = {}
    for build in builds.values():
        if build["status"] == "live" and build["kind"] == "standing":
            live.setdefault((build["projection"], build["wall_scope"]), []).append(build["build_id"])
    found += [f"{len(ids)} live standing builds for {pair}" for pair, ids in live.items() if len(ids) != 1]
    holders = {}
    for slot in slots:
        if (slot["state"] == "idle") != (slot["build_id"] is None):
            found.append(f"slot {slot['slot_no']} is {slot['state']} with build {slot['build_id']}")
        if slot["build_id"] is not None:
            holders.setdefault(slot["build_id"], []).append(slot["slot_no"])
            build = builds.get(slot["build_id"])
            if build is None or build["slot_no"] != slot["slot_no"]:
                found.append(f"slot {slot['slot_no']} names a build that does not name it")
    found += [f"build {build_id} is in slots {numbers}" for build_id, numbers in holders.items() if len(numbers) != 1]
    state_of = {slot["slot_no"]: slot["state"] for slot in slots}
    for build in builds.values():
        slot_no, status = build["slot_no"], build["status"]
        if slot_no is not None and holders.get(build["build_id"]) != [slot_no]:
            found.append(f"build {build['build_id']} names slot {slot_no}, which does not name it")
        ontop = build["graph_slot_no"] is None  # drawing 07: a build on the Neo4j pool only has no Ontop slot
        if status in ("testing", "live") and slot_no is None and ontop:
            found.append(f"a {status} build has no slot")
        if status in ("building", "retired") and (slot_no is not None or build["graph_slot_no"] is not None):
            found.append(f"a {status} build holds slot {slot_no}")
        if status == "failed" and build["retired_at"] is not None and slot_no is not None:
            found.append("a failed and retired build holds a slot")
        if status == "live" and build["kind"] == "standing" and slot_no is not None \
                and state_of.get(slot_no) != "assigned":
            found.append(f"the slot of a live standing build is {state_of.get(slot_no)}")
        if status == "testing" and slot_no is not None and state_of.get(slot_no) != "assigned":
            found.append(f"the slot of a testing build is {state_of.get(slot_no)}")
        if status in ("live", "previous") and build["manifest_sha256"] is None:
            found.append(f"a {status} build has no manifest")
    found += graph_problems(builds, with_record)
    claimed = [request for request in requests if request["status"] == "claimed"]
    if len(claimed) > 1:
        found.append(f"{len(claimed)} requests are claimed")
    for request in requests:
        build = builds.get(request["build_id"]) if request["build_id"] else None
        if request["status"] == "claimed" and (build is None or build["status"] not in ("building", "testing")):
            found.append(f"a claimed request has a build that is {build and build['status']}")
        if request["status"] == "done" and (build is None or build["status"] not in ("live", "previous", "retired")):
            found.append(f"a done request has a build that is {build and build['status']}")
        if request["status"] == "queued" and build is not None:
            found.append("a queued request has a build")
    return found


def graph_problems(builds: dict, with_record: set) -> list[str]:
    """The rules of the Neo4j pool (drawing 07, from branch 44), read from the tables."""
    found = []
    slots = sql("SELECT * FROM reg.slot WHERE pool = 'neo4j' ORDER BY slot_no")
    if [slot["slot_no"] for slot in slots] != list(range(1, GRAPH_SLOTS + 1)):
        found.append(f"neo4j slots are {[slot['slot_no'] for slot in slots]}")
    holders = {}
    for slot in slots:
        if (slot["state"] == "idle") != (slot["build_id"] is None):
            found.append(f"neo4j slot {slot['slot_no']} is {slot['state']} with build {slot['build_id']}")
        if slot["build_id"] is not None:
            holders.setdefault(slot["build_id"], []).append(slot["slot_no"])
            build = builds.get(slot["build_id"])
            if build is None or build["graph_slot_no"] != slot["slot_no"]:
                found.append(f"neo4j slot {slot['slot_no']} names a build that does not name it")
    state_of = {slot["slot_no"]: slot["state"] for slot in slots}
    for build in builds.values():
        number = build["graph_slot_no"]
        if number is not None and holders.get(build["build_id"]) != [number]:
            found.append(f"build {build['build_id']} names neo4j slot {number}, which does not name it")
        if build["status"] == "live" and build["kind"] == "standing" and number is not None \
                and state_of.get(number) != "assigned":
            found.append(f"the neo4j slot of a live standing build is {state_of.get(number)}")
        if build["status"] in ("live", "previous") and number is not None and build["build_id"] not in with_record:
            found.append(f"a {build['status']} build with a neo4j slot has no membership record")
    return found


# ------------------------------------------------------------------ the audit stand-in


def audit_events(event_type: str | None = None) -> list[dict]:
    items = httpx.get(AUDIT + "/_test/events", timeout=10).json()["items"]
    return [item for item in items if event_type is None or item["event_type"] == event_type]


def audit_reset() -> None:
    assert httpx.post(AUDIT + "/_test/reset", timeout=10).status_code == 200


def audit_mode(mode: str, event_types: list[str] | None = None, times: int | None = None) -> None:
    answer = httpx.post(AUDIT + "/_test/mode", json={"mode": mode, "event_types": event_types, "times": times},
                        timeout=10)
    assert answer.status_code == 200, answer.text


def audit_state() -> dict:
    return httpx.get(AUDIT + "/_test/state", timeout=10).json()


def audit_release() -> None:
    assert httpx.post(AUDIT + "/_test/release", timeout=10).status_code == 200


# ------------------------------------------------------------------ several processes at once


def _fire(job: tuple) -> tuple:
    """Runs in a worker process: sign, wait for the common start, send. Returns
    (status, body or None, seconds since the common start when the answer came)."""
    start_at, base, identity, method, path, params, body, headers, delay = job
    start_at += delay
    all_headers = dict(headers or {})
    all_headers["X-IFP-Assertion"] = assertion(identity, method, path)
    client = http(base)
    while True:
        left = start_at - time.time()
        if left <= 0:
            break
        time.sleep(min(left, 0.002))
    response = client.request(method, path, params=params, json=body, headers=all_headers)
    try:
        answer = response.json() if response.content else None
    except ValueError:
        answer = None
    return response.status_code, answer, time.time() - start_at


def _warm(_: int) -> int:
    assertion("projection-builder", "GET", "/healthz")
    for base in (REGISTRY, TWIN):
        http(base).get("/healthz")
    time.sleep(1.0)
    return os.getpid()


class Racers:
    """Worker processes that send their requests at the same moment (or, with a delay given
    in the job, that many seconds after it). Half of the tests' jobs go to the second
    registry instance, so that two server processes work on the same database."""

    def __init__(self, workers: int):
        self.workers = workers
        self.pool = concurrent.futures.ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"))
        self.pids = set(self.pool.map(_warm, range(workers)))

    def race(self, jobs: list[tuple], lead: float = 0.06) -> list[tuple]:
        assert len(jobs) <= self.workers
        start_at = time.time() + lead
        futures = [self.pool.submit(_fire, (start_at, *job)) for job in jobs]
        return [future.result(timeout=120) for future in futures]

    def close(self) -> None:
        self.pool.shutdown(wait=True, cancel_futures=True)


def job(identity: str, method: str, path: str, *, base: str = REGISTRY, params=None, json=None, headers=None,
        delay: float = 0.0) -> tuple:
    return base, identity, method, path, params, json, headers, delay
