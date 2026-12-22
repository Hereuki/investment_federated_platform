"""Slice check of plan branch 16 (compose.test.yaml): after first-builds has ended, the Risk
eu-m001 build is live on a slot and the slice template run through the slot returns the
M-EU-001 changes, MOMENTUM -0.12 first by size. Plus the EP2 barriers on this path.
Prints PASS/FAIL lines; exit code 1 if anything failed."""

import asyncio
import json
import os
import stat
import sys

import httpx
import psycopg

from ifp_common.assertion import AssertionSigner
from ifp_common.http import ServiceClient
from ifp_common.keys import load_private_key

from app import generated
from app.questions import fill

FAKES = "http://registry-api:8000"
FAILURES: list[str] = []
SERVING = dict(host="serving-db", dbname="serving", connect_timeout=10)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"), flush=True)
    if not ok:
        FAILURES.append(name)


async def main() -> None:
    status = json.load(open("/status/first-builds.json", encoding="utf-8"))
    by_scope = {(b["agent"], b["wall_scope"]): b for b in status["builds"]}
    check("first-builds: complete, Risk eu-m001 live", status["complete"]
          and by_scope[("risk", "eu-m001")]["state"] == "live", status["summary"])
    check("first-builds: the projections without a plan are reported failed, nothing pending",
          status["summary"]["pending"] == 0 and by_scope[("research", "eu-public")]["state"] == "failed",
          status["summary"])
    with httpx.Client(base_url=FAKES, timeout=10) as fake:
        live = [b for b in fake.get("/v1/builds", params={"status": "live"}).json()["items"]
                if (b["projection"], b["wall_scope"]) == ("risk", "eu-m001")]
        check("registry: one live Risk eu-m001 build", len(live) == 1, live)
        build = live[0]
        token = fake.post("/_test/agent-session", json={"wall_scope": "eu-m001"}).json()["session_token"]
        events = fake.get("/_events").json()
        slots = fake.get("/v1/slots").json()["items"]
    build_id, slot_no = build["build_id"], build["slot_no"]
    mine = [e for e in events if e["ids"].get("build_id") == build_id]
    check("audit: build.started and build.published for the build, with an assertion",
          [e["event_type"] for e in mine] == ["build.started", "build.published"]
          and all(e["_assertion_present"] for e in mine), [e["event_type"] for e in mine])
    check("audit: release.loaded written at start", any(e["event_type"] == "release.loaded" for e in events))
    check("audit: no password, text or vector in any event",
          not any(word in json.dumps(events) for word in ("password", " holds ")), "")

    # Files of the slot and the credential (tokens.md, 6).
    path = f"/run/ifp/slots/slot-{slot_no:02d}/assignment.json"
    info = os.stat(path)
    assignment = json.load(open(path, encoding="utf-8"))
    slot = [s for s in slots if s["slot_no"] == slot_no][0]
    check("assignment file: mode 0440, owner 10001, generation of the registry, the build",
          stat.S_IMODE(info.st_mode) == 0o440 and info.st_uid == 10001 and assignment["generation"] == slot["generation"]
          and assignment["build_id"] == build_id and assignment["state"] == "assigned", (oct(info.st_mode), assignment["generation"]))
    creds = json.load(open(f"/run/ifp/build-creds/{build_id}.json", encoding="utf-8"))
    check("credential file: present for the live build", creds["db"]["user"] == "r_" + build_id[2:])

    # The slice question through the slot, as the query API would ask it.
    gen = generated.load("/app/generated", "/app/agents")
    template = gen.templates["risk"]["factor_exposure_changes"]
    query = fill(template, {"portfolio": "PRT-EU-M001"},
                 {"_build_id": build_id, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"})
    signer = AssertionSigner("query-api", "eu", load_private_key("assertion", "/k/query"))
    slot_client = ServiceClient(f"ontop-slot-{slot_no:02d}", f"http://ontop-slot-{slot_no:02d}:8000", signer=signer)
    answer = await slot_client.request("POST", "/v1/sparql", bearer=token,
                                       json={"query": query, "build_id": build_id, "timeout_seconds": 20})
    rows = answer.json()["results"]["bindings"] if answer.status_code == 200 else []
    order = [(r["factor"]["value"].rsplit("/", 1)[-1], r["weekly_change"]["value"]) for r in rows]
    print("  slice rows:", order, flush=True)
    check("slice: 200 from the slot, 8 rows", answer.status_code == 200 and len(rows) == 8, answer.status_code)
    check("slice: MOMENTUM -0.12 first by size", bool(order) and order[0][0] == "FAC-MOMENTUM"
          and float(order[0][1]) == -0.12, order[:1])
    check("slice: ordered by size of the change",
          [abs(float(c)) for _, c in order] == sorted((abs(float(c)) for _, c in order), reverse=True), order)
    check("slice: no marker of another wall", "WALLMARK-MEU002-" not in answer.text and "WALLMARK-RLEU01-" not in answer.text)
    await slot_client.aclose()

    # EP2 barrier 3: no row of another wall in any table (independent count as build_verifier).
    with psycopg.connect(**SERVING, user="build_verifier", password=os.environ["IFP_PW_BUILD_VERIFIER"]) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT c.relname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n"
            " ON n.oid = c.relnamespace WHERE n.nspname = %s AND a.attname = 'walls' AND c.relkind = 'r'", (build_id,))]
        outside = sum(conn.execute(f'SELECT count(*) FROM "{build_id}"."{t}" WHERE NOT (walls <@ %s::text[])',
                                   ("{M-EU-001}",)).fetchone()[0] for t in tables)
        rows_total = sum(conn.execute(f'SELECT count(*) FROM "{build_id}"."{t}"').fetchone()[0] for t in tables)
        check("barrier: no row with a wall outside M-EU-001 in any table", outside == 0 and rows_total > 0,
              (outside, rows_total))
        us = sum(conn.execute(f"SELECT count(*) FROM \"{build_id}\".\"{t}\" WHERE residency = 'US'").fetchone()[0]
                 for t in tables)
        check("barrier: no row resident in the US in the EU build", us == 0, us)
        chunks = conn.execute(f'SELECT count(*), min(vector_dims(embedding)) FROM "{build_id}".chunk').fetchone()
        check("chunks: embedded, 384 numbers", chunks[0] > 0 and chunks[1] == 384, chunks)
        withheld = conn.execute(f'SELECT items_outside_view FROM "{build_id}".withheld_count').fetchone()[0]
        check("withheld count: items outside the view counted", withheld > 0, withheld)
        schemas = [r[0] for r in conn.execute("SELECT nspname FROM pg_namespace WHERE nspname ~ '^b_[0-9a-f]{32}$'")]
        check("clean-up: the failed builds left no schema", schemas == [build_id], schemas)
    # EP2 barrier 8: after the lock, builder cannot change the build.
    with psycopg.connect(**SERVING, user="builder", password=os.environ["IFP_PW_BUILDER"], autocommit=True) as conn:
        try:
            conn.execute(f'INSERT INTO "{build_id}".n_portfolio (id, walls, residency, valid_from, known_at, source)'
                         " VALUES ('X', '{M-EU-001}', 'EU', '2026-12-18', now(), 'internal.mandates')")
            check("barrier: builder cannot insert into a locked build", False)
        except psycopg.errors.InsufficientPrivilege:
            check("barrier: builder cannot insert into a locked build", True)
        try:
            conn.execute(f'DROP TABLE "{build_id}".chunk')
            check("barrier: builder cannot drop a table of a locked build", False)
        except psycopg.errors.InsufficientPrivilege:
            check("barrier: builder cannot drop a table of a locked build", True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"{len(FAILURES)} failed" if FAILURES else "ALL PASSED", flush=True)
    sys.exit(1 if FAILURES else 0)
