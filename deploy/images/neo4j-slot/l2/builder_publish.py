"""The builder's own publish tests S1n to S8n against the real slot (api/projection-builder.md 7,
"The Neo4j form"; ONT-87). Runs in the container `builder-publish` of compose.l2.yaml, built from
the projection-builder image with this file and l2lib.py added, after the slot tests have freed
the slot.

It loads fixture build A (generation 5) as the builder writes it, then calls the builder's code
unchanged - app.worker.Worker.graph_tests with app.clients.GraphSlots - against the slot, whose
release holds the compiled `_platform/` templates of generated/. Expected: no failed test. Then
the doctored build B (generation 6: one node with a wall outside its walls, one with another
residency): exactly S1n and S2n fail. Then the slot is freed again (generation 7).

The only stand-ins are the registry (no other Neo4j slot, so S5n has nothing to ask) and the
builder's signing key, taken from the L2 keys job. Every key and password is a TEST value.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import sys
import time
import types

sys.path.insert(0, "/opt/ifp/l2")
sys.path.insert(0, "/app")

import l2lib  # noqa: E402
from app.clients import GraphSlots  # noqa: E402
from app.worker import Worker  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.http import ServiceClient  # noqa: E402

SLOTS = "/run/ifp/slots"
SLOT_NO = 3
URL = f"http://{l2lib.SLOT_HOST}:8000"
CRED = l2lib.Credentials("/keys")
LOAD_WAIT_SECONDS = 420


class NoOtherSlots:
    async def slots(self, pool):
        return []


def graph_slots() -> GraphSlots:
    slots = GraphSlots(URL)
    signer = AssertionSigner("projection-builder", l2lib.CELL, CRED._key("projection-builder", "assertion"))
    slots._clients[SLOT_NO] = ServiceClient(GraphSlots.name(SLOT_NO), URL, signer=signer, timeout=60)
    return slots


async def wait(slots: GraphSlots, generation: int, state: str) -> None:
    deadline, last = time.time() + LOAD_WAIT_SECONDS, None
    while time.time() < deadline:
        try:
            last = await slots.status(SLOT_NO)
        except Exception as exc:  # noqa: BLE001 - not answering yet
            last = type(exc).__name__
        if isinstance(last, dict) and last.get("generation") == generation and last.get("state") == state:
            return
        if isinstance(last, dict) and last.get("state") in ("failed", "assignment_invalid"):
            raise AssertionError(f"the slot did not load: {last}")
        await asyncio.sleep(2)
    raise AssertionError(f"not {state} in {LOAD_WAIT_SECONDS} s: {last}")


async def publish_tests(slots: GraphSlots, build: str, generation: int, password: str) -> list[str]:
    data = l2lib.write_build(SLOTS, build, generation, password)
    started = time.time()
    await wait(slots, generation, "ready")
    print(f"{build}: loaded in {time.time() - started:.1f} s", flush=True)
    with open(os.path.join(SLOTS, l2lib.SLOT, "export", "_manifest.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    ctx = types.SimpleNamespace(
        build_id=build, projection="risk", wall_scope=data["scope"], walls=[data["wall"]], region="EU",
        as_of=datetime.date.fromisoformat(l2lib.AS_OF),
        known_at=datetime.datetime.fromisoformat(l2lib.KNOWN_AT.replace("Z", "+00:00")))
    token = CRED.session(kind="build_test", wall_scope=data["scope"], walls=[data["wall"]])
    worker = Worker.__new__(Worker)          # only what graph_tests uses: the slot client and the registry
    worker.graph, worker.registry = slots, NoOtherSlots()
    return await Worker.graph_tests(worker, ctx, SLOT_NO, token, manifest)


async def main() -> int:
    slots = graph_slots()
    code = 0
    for build, generation, password, expected in ((l2lib.BUILD_A, 5, l2lib.PASSWORD_A, []),
                                                  (l2lib.BUILD_B, 6, l2lib.PASSWORD_B, ["S1n", "S2n"])):
        failed = await publish_tests(slots, build, generation, password)
        verdict = "passed" if failed == expected else "FAILED"
        print(f"ONT-87 {build}: S1n to S8n failed {failed}, expected {expected}: {verdict}", flush=True)
        code |= failed != expected
    l2lib.write_assignment(os.path.join(SLOTS, l2lib.SLOT),
                           {"version": 2, "engine": "neo4j", "generation": 7, "slot_no": SLOT_NO, "state": "idle"})
    await wait(slots, 7, "idle")
    await slots.aclose()
    print(f"ONT-87: {'passed' if code == 0 else 'FAILED'}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
