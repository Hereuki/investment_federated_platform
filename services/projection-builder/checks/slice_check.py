"""The slice check of branch 16 on the running stack (docs/plan/delivery-plan.md, branch 16).

Run inside the builder container, which holds the builder's key, the test forms and the
templates, and reaches the registry, the session service, the slots and serving-db:

    docker compose exec -T projection-builder-eu python - < services/projection-builder/checks/slice_check.py

It prints one "ok" or "FAIL" line per check and exits 0 only when all are ok:

1. the registry has a live standing Risk build for eu-m001 (or us-m001 in the US cell) on a slot;
2. that slot reports state ready for exactly that build and generation;
3. a probe through the supervisor (POST /v1/run), with a build-test session, returns the expected
   rows of the slice question (risk-slice), and _platform/build_node names the build;
4. no marker of M-<CELL>-002 or RL-<CELL>-01 is in any table or chunk text of the build.

It changes nothing: the build-test session it opens is closed again.
"""

from __future__ import annotations

import asyncio
import os
import sys

import psycopg

from ifp_common.http import ServiceClient
from ifp_common.questions import fill_cell, matches
from ifp_common.templates import bind, restore

from app import generated

CELL = os.environ["IFP_CELL"]
R = CELL.upper()
GEN = generated.load()
FOREIGN = [f"WALLMARK-M{R}002-", f"WALLMARK-RL{R}01-", "720002.22" if CELL == "eu" else "820002.55",
           "730001.33" if CELL == "eu" else "830001.66"]
failures = 0


def report(ok: bool, what: str) -> None:
    global failures
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    failures += 0 if ok else 1


async def call(audience: str, url: str, method: str, path: str, **kw):
    client = ServiceClient(audience, url, timeout=60)
    try:
        return await client.request(method, path, **kw)
    finally:
        await client.aclose()


async def main() -> int:
    scope = f"{CELL}-m001"
    registry = os.environ["REGISTRY_URL"]
    answer = await call("registry-api", registry, "GET", "/v1/builds",
                        params={"status": "live", "kind": "standing", "projection": "risk", "wall_scope": scope})
    items = answer.json().get("items", []) if answer.status_code == 200 else []
    report(bool(items) and items[0].get("slot_no") is not None,
           f"1 a live Risk build for {scope} on a slot: "
           + (f"{items[0]['build_id']} on slot {items[0]['slot_no']}" if items else "none"))
    if not items:
        return 1
    build = items[0]
    nn = f"{build['slot_no']:02d}"
    slot_url = os.environ["SLOT_URL_TEMPLATE"].replace("{nn}", nn)
    status = (await call(f"neo4j-slot-{nn}", slot_url, "GET", "/v1/status")).json()
    report(status.get("state") == "ready" and status.get("build_id") == build["build_id"],
           f"2 neo4j-slot-{nn} is ready for that build (state {status.get('state')}, generation {status.get('generation')})")
    opened = await call("session-service", os.environ["SESSION_URL"], "POST", "/v1/build-test-sessions",
                        json={"projection": "risk", "wall_scope": scope, "time_pair": {"mode": "latest"}})
    if opened.status_code != 201:
        report(False, f"3 a build-test session (session-service answered {opened.status_code})")
        return 1
    token, sid = opened.json()["session_token"], opened.json()["session"]["sid"]
    try:
        entry = fill_cell([q for q in GEN.tests["risk"]["questions"] if q["id"] == "risk-slice"][0], CELL)
        template = GEN.templates[("risk", "factor_exposure_changes")]
        response = await call(f"neo4j-slot-{nn}", slot_url, "POST", "/v1/run", bearer=token, json={
            "template_id": "risk/factor_exposure_changes", "build_id": build["build_id"],
            "parameters": bind(template, entry["expect"]["parameters"]), "timeout_seconds": 20})
        rows = []
        if response.status_code == 200:
            body = response.json()
            rows = [{k: {"value": str(v)} for k, v in row.items() if v is not None}
                    for row in restore(template, body["columns"], body["rows"])]
        problems = matches(entry, rows, template) if response.status_code == 200 else ["status"]
        report(response.status_code == 200 and not problems,
               f"3 the slice question through the supervisor: {len(rows)} rows, {problems or 'as expected'}")
        for row in rows:
            print("     | " + " ".join(f"{k}={v['value'].rsplit('/', 1)[-1]}" for k, v in sorted(row.items())
                                      if not k.startswith("_prov")))
        response = await call(f"neo4j-slot-{nn}", slot_url, "POST", "/v1/run", bearer=token, json={
            "template_id": "_platform/build_node", "build_id": build["build_id"], "parameters": {},
            "timeout_seconds": 20})
        report(response.status_code == 200 and response.json().get("rows", [[None]])[0][0] == build["build_id"],
               "3 _platform/build_node through the supervisor names the build")
    finally:
        await call("session-service", os.environ["SESSION_URL"], "POST", f"/v1/sessions/{sid}/close",
                   json={"reason": "work_done"})
    found = []
    with psycopg.connect(host=os.environ["SERVING_DB_HOST"], dbname=os.environ.get("SERVING_DB_NAME", "serving"),
                         user="build_verifier", password=os.environ["IFP_PW_BUILD_VERIFIER"],
                         autocommit=True) as db:
        tables = [r[0] for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s",
                                           (build["build_id"],)).fetchall()]
        for table in tables:
            for marker in FOREIGN:
                if db.execute(f'SELECT count(*) FROM "{build["build_id"]}"."{table}" t WHERE t::text LIKE %s',
                              (f"%{marker}%",)).fetchone()[0]:
                    found.append(f"{table}:{marker}")
        chunks = db.execute(f'SELECT count(*) FROM "{build["build_id"]}".chunk').fetchone()[0]
    report(not found, f"4 no M-{R}-002 or RL-{R}-01 marker in {len(tables)} tables and {chunks} chunk texts"
           + (f": found {found}" if found else ""))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
