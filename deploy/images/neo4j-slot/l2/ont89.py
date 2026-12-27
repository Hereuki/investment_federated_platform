"""ONT-89 at L2: a restart of the container keeps the build (CPS-27; api/neo4j-supervisor.md 5,
"A restart of the container"; found by the branch 54 gate).

run.sh runs this file in the "test" service three times around a `docker restart` of the slot,
after the builder's publish tests have freed it (generation 7):

    load    build A as generation 8; ready; the answers and the resume marker read; export/
            deleted as the builder does after step 7 (9n)
    check   (after the restart) ready again with generation 8 and build A, without a new
            generation; the same answers, the same internal ids and FastRP vectors
    free    an idle assignment (generation 9): idle, the marker and the data volume gone

run.sh compares the container log's import_finished lines before and after (no import) and
counts its slot_resumed lines (one).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time

import httpx

sys.path.insert(0, "/opt/ifp/l2")
import l2lib  # noqa: E402
from l2lib import BUILD_A, SLOT_HOST  # noqa: E402

BASE = f"http://{SLOT_HOST}:8000"
SLOTS = "/run/ifp/slots"
DATA = "/slotdata"
SAVED = os.path.join(SLOTS, "ont89.json")        # beside the slot's sub-path, not in it
CRED = l2lib.Credentials("/keys")
GENERATION = 8


def status() -> dict | None:
    try:
        response = httpx.get(BASE + "/v1/status", headers={"X-IFP-Assertion": CRED.assertion(
            "projection-builder", method="GET", path="/v1/status")}, timeout=10)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError:
        return None


def wait_for(state: str, generation: int, seconds: int = 420) -> dict:
    deadline = time.time() + seconds
    last = None
    while time.time() < deadline:
        snap = status()
        if snap is not None:
            now = (snap["state"], snap["reason"], snap["load_step"], snap["generation"])
            if now != last:
                print("ONT-89 status:", json.dumps(dict(zip(("state", "reason", "load_step", "generation"), now))),
                      flush=True)
                last = now
            if snap["state"] == state and snap["generation"] == generation:
                return snap
            if snap["state"] in ("failed", "assignment_invalid"):
                raise SystemExit(f"ONT-89: FAILED, the slot is {snap['state']} ({snap['reason']})")
        time.sleep(0.5)
    raise SystemExit(f"ONT-89: FAILED, not {state} in {seconds} s: {last}")


def run(template: str, parameters: dict | None = None) -> list:
    response = httpx.post(BASE + "/v1/run", json={"template_id": template, "parameters": parameters or {},
                                                  "build_id": BUILD_A},
                          headers={"X-IFP-Assertion": CRED.assertion("query-api"),
                                   "Authorization": "Bearer " + CRED.session()}, timeout=90)
    if response.status_code != 200:
        raise SystemExit(f"ONT-89: FAILED, {template}: {response.status_code} {response.text[:200]}")
    return response.json()["rows"]


def answers() -> dict:
    fixture = l2lib.fixture(BUILD_A)
    holdings = {fund: run("risk/l2_fund_holdings", {"fund": fund}) for fund in fixture["funds"]}
    expected = {fund: [list(r) for r in fixture["expected_holdings"][fund]] for fund in fixture["funds"]}
    if holdings != expected:
        raise SystemExit("ONT-89: FAILED, the holdings are not the fixture's")
    return {"holdings": holdings, "ids": run("risk/l2_ids")}


def marker() -> dict | None:
    try:
        with open(os.path.join(DATA, "resume.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except OSError:
        return None


def load() -> None:
    l2lib.write_build(SLOTS, BUILD_A, GENERATION, l2lib.PASSWORD_A)
    wait_for("ready", GENERATION)
    found = marker()
    if not found or (found.get("generation"), found.get("build_id")) != (GENERATION, BUILD_A):
        raise SystemExit(f"ONT-89: FAILED, the resume marker after step 7: {found}")
    with open(SAVED, "w", encoding="utf-8") as handle:
        json.dump(answers(), handle)
    shutil.rmtree(os.path.join(SLOTS, l2lib.SLOT, "export"))     # the builder's 9n
    print("ONT-89 load: ready, marker written, answers saved, export/ deleted", flush=True)


def check() -> None:
    snap = wait_for("ready", GENERATION)
    if snap["build_id"] != BUILD_A or snap["load_step"] != 7:
        raise SystemExit(f"ONT-89: FAILED, {snap}")
    with open(SAVED, encoding="utf-8") as handle:
        before = json.load(handle)
    after = answers()
    for key in ("holdings", "ids"):
        if after[key] != before[key]:
            raise SystemExit(f"ONT-89: FAILED, the {key} differ after the restart")
    if os.path.exists(os.path.join(SLOTS, l2lib.SLOT, "export")):
        raise SystemExit("ONT-89: FAILED, export/ came back")
    print("ONT-89 check: ready again with generation 8 and build A; same holdings, internal ids and FastRP vectors",
          flush=True)


def free() -> None:
    l2lib.write_assignment(os.path.join(SLOTS, l2lib.SLOT),
                           {"version": 2, "engine": "neo4j", "generation": GENERATION + 1, "slot_no": 3, "state": "idle"})
    wait_for("idle", GENERATION + 1, 120)
    left = sorted(os.listdir(DATA))
    if left:
        raise SystemExit(f"ONT-89: FAILED, the freed data volume holds {left}")
    os.remove(SAVED)
    print("ONT-89 free: idle, the marker and the data volume gone", flush=True)


if __name__ == "__main__":
    {"load": load, "check": check, "free": free}[sys.argv[1]]()
