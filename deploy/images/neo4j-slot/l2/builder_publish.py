"""The builder's own publish tests S1n to S8n against the real slot (api/projection-builder.md 7,
"The Neo4j form"; ONT-87). Runs in the container `builder-publish` of compose.l2.yaml, built from
the projection-builder image with this file and l2lib.py added, after the slot tests have freed
the slot.

It loads fixture build A (generation 5) as the builder writes it, then calls the builder's code
unchanged - app.worker.Worker.graph_tests with app.clients.GraphSlots - against the slot, whose
release holds the compiled `_platform/` templates of generated/. Expected: no failed test. Then
the doctored build B (generation 6: one node with a wall outside its walls, one with another
residency): exactly S1n and S2n fail. Then the slot is freed again (generation 7).

BLD-40 (branch 54): on build A the builder's question tests (app.worker.Worker.question_failures,
unchanged) run through the real slot with a small test form written for the fixture (the real
forms expect the demo world, which this fixture is not): a look-up of a fund's holdings with its
decimal weights, a stepwise traversal (sent with `deny` []), an algorithm (the same), and one
question whose expected answer is wrong. Expected: exactly the wrong one fails. The builder's side
of each hand-written L2 template gets the members a compiled template has (`parameters`,
`result`); the slot runs its own baked copy by id.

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
TEMPLATES = "/opt/ifp/l2/templates/risk"
SLOT_NO = 3
URL = f"http://{l2lib.SLOT_HOST}:8000"
CRED = l2lib.Credentials("/keys")
LOAD_WAIT_SECONDS = 420


class NoOtherSlots:
    async def slots(self):
        return []


def slot_client() -> GraphSlots:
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


def l2_template(operation: str, parameters: list[dict], columns: list[dict]) -> dict:
    with open(os.path.join(TEMPLATES, operation + ".json"), encoding="utf-8") as handle:
        template = json.load(handle)
    return dict(template, parameters=parameters, result={"columns": columns, "limit": 100})


def question_form(fixture: dict) -> tuple[dict, list[dict]]:
    """The builder-side templates and the test form of the fixture build A (BLD-40)."""
    entity = lambda name, cls: {"name": name, "encoder": "entity", "class": cls, "required": True}  # noqa: E731
    templates = {
        ("risk", "l2_fund_holdings"): l2_template("l2_fund_holdings", [entity("fund", "fund")], [
            {"name": "holding", "var": "holding", "type": "entity"},
            {"name": "instrument_name", "var": "instrument_name", "type": "string"},
            {"name": "weight_pct", "var": "weight_pct", "type": "decimal", "scale": 2}]),
        ("risk", "l2_supply_reach"): l2_template("l2_supply_reach", [entity("issuer", "issuer")], [
            {"name": "node", "var": "node", "type": "entity"}]),
        ("risk", "l2_wcc"): l2_template("l2_wcc", [], []),
    }
    fund, other = fixture["funds"][0], fixture["funds"][1]
    holdings = [{"values": {"holding": h, "instrument_name": name, "weight_pct": f"{weight / 100:.2f}"}}
                for h, name, weight in fixture["expected_holdings"][fund]]
    issuers = fixture["issuers"]
    tests = [
        {"id": "l2-holdings", "expect": {"operation": "l2_fund_holdings", "parameters": {"fund": fund},
                                         "facts": holdings, "fact_count": len(holdings),
                                         "must_not_contain": ["FND-B-"]}},
        {"id": "l2-reach", "expect": {"operation": "l2_supply_reach", "parameters": {"issuer": issuers[0]},
                                      "facts": [{"values": {"node": i}} for i in issuers[1:6]], "fact_count": 5,
                                      "must_not_contain": []}},
        {"id": "l2-wcc", "expect": {"operation": "l2_wcc", "parameters": {}, "facts": [], "must_not_contain": []}},
        {"id": "l2-wrong", "expect": {"operation": "l2_fund_holdings", "parameters": {"fund": other},
                                      "facts": holdings[:1], "must_not_contain": []}},   # fund 1's holding
    ]
    return templates, tests


class NoServingDbLock:
    """The builder's algorithm lock (app/algolock.py) without a serving database: this project has
    none, so the lock is not taken here. Its taking, waiting and release are proven at L1
    (services/projection-builder/tests/test_worker.py, BLD-40). It records that the algorithm
    question asked for it and that the supervisor confirmed the end before it was released."""

    def __init__(self):
        self.calls = []
        self.clock = time.monotonic

    async def acquire(self, build_id, reader, password):
        self.calls.append("acquire")
        lock = self

        class Held:
            async def release(self, *, confirmed, hold_until):
                lock.calls.append(f"release confirmed={confirmed}")

        return Held()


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
    worker = Worker.__new__(Worker)          # only what the tests use: the slot client, the registry, gen
    worker.graph, worker.registry = slots, NoOtherSlots()
    failed = await Worker.graph_tests(worker, ctx, SLOT_NO, token, manifest)
    if build == l2lib.BUILD_A:
        templates, tests = question_form(l2lib.fixture(build))
        worker.gen = types.SimpleNamespace(templates=templates, policy={"caps": {"graph_budget_seconds": 20}},
                                           contract_of=lambda projection: "risk")
        worker.algolock = NoServingDbLock()   # this project has no serving-db; the lock is proven at L1
        questions = await Worker.question_failures(worker, ctx, SLOT_NO, token, tests)
        lock_ok = worker.algolock.calls == ["acquire", "release confirmed=True"]
        print(f"BLD-40 {build}: the algorithm question asked for the cell lock and released it after the "
              f"confirmed end: {'passed' if lock_ok else 'FAILED ' + str(worker.algolock.calls)}", flush=True)
        if not lock_ok:
            questions = questions + ["lock"]
        verdict = "passed" if questions == ["l2-wrong"] else "FAILED"
        print(f"BLD-40 {build}: question tests failed {questions}, expected ['l2-wrong']: {verdict}", flush=True)
        if questions != ["l2-wrong"]:
            failed = failed + ["BLD-40"]
    return failed


async def main() -> int:
    slots = slot_client()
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
