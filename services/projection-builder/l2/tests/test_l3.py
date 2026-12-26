"""Level L3: the builder container drives builds through the real queue, registry, session service,
policy engine and Neo4j slots (BLD-15, 16, 17, 23; the slice check of branch 16; contract case 22).
The steps are ordered by checks/l2.sh; each marker is one step."""

from __future__ import annotations

import datetime
import json
import os
import stat
import time

import httpx
import psycopg
import pytest

from ifp_common.assertion import AssertionSigner
from ifp_common.questions import fill_cell, matches
from ifp_common.templates import bind

from app import store
from lib import (GEN, MARKERS, SETTINGS, audit_events, bindings, build_test_session, close_session, live_build,
                 markers_in, registry, run_template, serving, slot_status, wait)


def platform(build: dict) -> dict:
    return {"_build_id": build["build_id"], "_projection": build["projection"], "_wall_scope": build["wall_scope"],
            "_region": build["region"]}


def slice_entry() -> dict:
    entry = [q for q in GEN.tests["risk"]["questions"] if q["id"] == "risk-slice"][0]
    return fill_cell(entry, "eu")


def ask(build: dict, operation: str, parameters: dict, token: str) -> httpx.Response:
    template = GEN.templates[("risk", operation)]
    return run_template(build["slot_no"], token, build["build_id"], f"risk/{operation}", bind(template, parameters))


def queue_rebuild(projection: str = "risk", wall_scope: str = "eu-m001") -> str:
    response = registry("POST", "/v1/build-requests", json={
        "projection": projection, "wall_scope": wall_scope, "kind": "standing", "time_mode": "latest",
        "as_of": None, "known_at": None, "requested_by": "service:projection-builder", "reason": "manual",
        "only_if_no_live_build": False, "rebuild_if_older_than_seconds": None})
    assert response.status_code in (200, 201), response.text
    return response.json()["request_id"]


def request_state(request_id: str) -> dict:
    return registry("GET", f"/v1/build-requests/{request_id}").json()


def finished(request_id: str):
    state = request_state(request_id)
    return state if state["status"] in ("done", "failed", "refused") else None


# ------------------------------------------------------------------ the slice check and BLD-15


@pytest.mark.l3
def test_first_builds_status_file():
    status = json.loads(open("/status/first-builds.json", encoding="utf-8").read())
    assert status["complete"] is True and status["summary"]["total"] == 8
    risk = [b for b in status["builds"] if (b["agent"], b["scope"]) == ("risk", "m001")][0]
    assert risk["state"] == "live", status


@pytest.mark.l3
def test_slice_the_risk_m001_build_is_live_on_a_slot():
    build = live_build()
    assert build and build["status"] == "live" and build["slot_no"] is not None
    assert build["walls"] == ["M-EU-001"] and build["region"] == "EU" and build["synthetic"] is True
    status = slot_status(build["slot_no"])
    assert status["state"] == "ready" and status["build_id"] == build["build_id"]
    path = f"/run/ifp/slots/neo4j-slot-{build['slot_no']:02d}/assignment.json"
    document = json.loads(open(path, encoding="utf-8").read())   # BLD-15: whole, never half-written
    assert document["generation"] == status["generation"] and document["build_id"] == build["build_id"]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o440 and os.stat(path).st_uid == 10001
    assert not os.path.exists(path + ".tmp")
    creds = f"/run/ifp/build-creds/{build['build_id']}.json"
    assert stat.S_IMODE(os.stat(creds).st_mode) == 0o440


@pytest.mark.l3
def test_slice_a_probe_through_the_supervisor_returns_the_expected_rows():
    build = live_build()
    token, sid = build_test_session()
    try:
        entry = slice_entry()
        response = ask(build, "factor_exposure_changes", entry["expect"]["parameters"], token)
        assert response.status_code == 200, response.text
        template = GEN.templates[("risk", "factor_exposure_changes")]
        rows = bindings(template, response)
        assert matches(entry, rows, template) == []
        assert len(rows) == 8
        node = run_template(build["slot_no"], token, build["build_id"], "_platform/build_node", {})
        assert node.status_code == 200 and node.json()["rows"][0][0] == build["build_id"], node.text
    finally:
        close_session(sid)


@pytest.mark.l3
def test_slice_bld_02_no_marker_of_m_eu_002_in_the_live_build():
    build = live_build()
    assert markers_in(build["build_id"], MARKERS["M-EU-002"] + MARKERS["RL-EU-01"]) == []
    with serving("build_verifier") as db:
        texts = [r[0] for r in db.execute(f'SELECT text FROM "{build["build_id"]}".chunk').fetchall()]
    assert texts and not any(m in t for t in texts for m in MARKERS["M-EU-002"] + MARKERS["RL-EU-01"])


@pytest.mark.l3
def test_bld_15_tests_ran_through_the_supervisor_with_a_build_scoped_session():
    build = live_build()
    events = audit_events()
    mine = [e for e in events if e["ids"].get("build_id") == build["build_id"]]
    kinds = [e["event_type"] for e in mine]
    assert kinds.index("build.started") < kinds.index("build.published")
    published = [e for e in mine if e["event_type"] == "build.published"][0]["fields"]
    assert published["publish_tests_mode"] == "full" and published["publish_tests_failed"] == 0
    assert published["publish_tests_passed"] >= 8 + 5
    assert any(e["service"] == "projection-builder" and e["event_type"] == "release.loaded" for e in events)
    sessions = [e for e in events if e["service"] == "session-service" and e["event_type"] == "session.opened"]
    assert sessions, "the build-test sessions were opened by session-service"
    with serving("build_verifier") as db:
        identity = db.execute(f'SELECT manifest_sha256, synthetic FROM "{build["build_id"]}".build_identity').fetchone()
        withheld = db.execute(f'SELECT items_outside_view FROM "{build["build_id"]}".withheld_count').fetchone()[0]
    assert identity == (build["manifest_sha256"], True) and withheld == build["items_outside_view"] > 0


@pytest.mark.l3
def test_other_builds_are_live_or_reported_failed():
    status = json.loads(open("/status/first-builds.json", encoding="utf-8").read())
    for item in status["builds"]:
        assert item["state"] in ("live", "failed"), item
        if item["state"] == "failed":
            assert item["failure_code"]


@pytest.mark.l3
@pytest.mark.xfail(reason="DBS-17 is an L4 case: it passes in the barrier suite on the full platform (tests/wall/check.sh "
                          "part 4, every live build of both cells); the slim L3 cell may hold fewer than two builds",
                   strict=False)
def test_dbs_17_every_reader_is_refused_on_every_other_build():
    builds = [b for b in store.list_builds(SETTINGS) if b["locked"]]
    creds = {b["build_id"]: json.loads(open(f"/run/ifp/build-creds/{b['build_id']}.json").read())
             for b in builds if os.path.exists(f"/run/ifp/build-creds/{b['build_id']}.json")}
    assert len(creds) >= 2
    for build_id, c in creds.items():
        with serving(c["db"]["user"], c["db"]["password"]) as db:
            for other in creds:
                if other == build_id:
                    continue
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    db.execute(f'SELECT 1 FROM "{other}".build_identity')


@pytest.mark.l3
@pytest.mark.xfail(reason="DBS-18 is an L4 case: it passes in the barrier suite on the full platform (tests/wall/check.sh "
                          "part 4, every build schema of both cells)", strict=False)
def test_dbs_18_no_marker_outside_the_scope_of_any_build():
    for b in store.list_builds(SETTINGS):
        with serving("build_verifier") as db:
            scope = db.execute(f'SELECT wall_scope FROM "{b["build_id"]}".build_identity').fetchone()[0]
        walls = set(GEN.scope(scope)["walls"])
        foreign = [m for wall, ms in MARKERS.items() if wall not in walls for m in ms]
        assert markers_in(b["build_id"], foreign) == []


def as_query_api(method: str, path: str, body: dict) -> httpx.Response:
    """A call to the registry with the assertion of query-api (its key from the key volume)."""
    import asyncio

    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    from ifp_common.http import ServiceClient

    async def go():
        private = load_pem_private_key(open("/keys/private/query-api/assertion.key", "rb").read(), password=None)
        client = ServiceClient("registry-api", "http://registry-api-eu:8000", timeout=30,
                               signer=AssertionSigner("query-api", "eu", private))
        try:
            return await client.request(method, path, json=body)
        finally:
            await client.aclose()
    return asyncio.run(go())


P1_EARLY = {"as_of": "2026-06-30", "known_at": "2026-06-30T23:59:59Z"}   # demo-world.md 7.2: what was known then


def ask_for_build(projection: str, wall_scope: str, pair: dict, person: str = "person:l3-test") -> httpx.Response:
    """A person's request as query-api sends it (api/query-api.md 6.4; registry 5.6)."""
    return as_query_api("POST", "/v1/build-requests", {
        "projection": projection, "wall_scope": wall_scope, "kind": "requested", "time_mode": "fixed", **pair,
        "requested_by": person})


def idle_slots() -> set:
    return {s["slot_no"] for s in registry("GET", "/v1/slots").json()["items"] if s["state"] == "idle"}


def expire_and_retire(build_id: str) -> None:
    """Case 23 and 32: what `python -m app.cli expire --build B` asks of the registry; the
    builder retires the build in its next round."""
    assert registry("POST", f"/v1/builds/{build_id}/expire", json={}).status_code == 200
    wait(lambda: registry("GET", f"/v1/builds/{build_id}").json()["status"] == "retired", timeout=120,
         what="the expired build retired")
    assert not os.path.exists(f"/run/ifp/build-creds/{build_id}.json")
    assert not any(b["build_id"] == build_id for b in store.list_builds(SETTINGS))
    retired = [e for e in audit_events() if e["event_type"] == "build.retired" and e["ids"].get("build_id") == build_id]
    assert retired and retired[0]["fields"]["reason"] == "expired"


@pytest.mark.l3
def test_bld_18_requested_build_for_an_earlier_time_pair():
    """A temporary build in a spare slot; the source without an availability date is named as
    left out; only structural tests ran; it lives 24 hours; expired, its slot is idle again."""
    spare = idle_slots()
    assert len(spare) >= 2, "the test needs the two spare slots of the cell"
    response = ask_for_build("client", "eu-m001", P1_EARLY)
    assert response.status_code == 201, response.text
    state = wait(lambda: finished(response.json()["request_id"]), timeout=300, what="the requested build")
    assert state["status"] == "done", state
    build = registry("GET", f"/v1/builds/{state['build_id']}").json()
    assert build["kind"] == "requested" and build["status"] == "live" and build["slot_no"] in spare
    assert (build["as_of"], build["known_at"]) == (P1_EARLY["as_of"], P1_EARLY["known_at"])
    live_at = datetime.datetime.fromisoformat(build["live_at"].replace("Z", "+00:00"))
    expires_at = datetime.datetime.fromisoformat(build["expires_at"].replace("Z", "+00:00"))
    assert expires_at - live_at == datetime.timedelta(hours=24)
    manifest = build["manifest"]
    assert manifest["publish_tests"]["mode"] == "structural" and manifest["publish_tests"]["failed"] == 0
    assert manifest["sources_left_out"] == build["sources_left_out"] == ["internal.engagements"]
    assert manifest["time_pair"] == {"mode": "fixed", **P1_EARLY}
    published = [e for e in audit_events() if e["event_type"] == "build.published"
                 and e["ids"].get("build_id") == state["build_id"]]
    assert published and published[0]["fields"]["sources_left_out"] == ["internal.engagements"]
    assert published[0]["fields"]["publish_tests_mode"] == "structural"
    expire_and_retire(state["build_id"])
    wait(lambda: len(idle_slots()) >= 2, timeout=120, what="two idle slots again")


@pytest.mark.l3
def test_bld_19_requested_build_when_no_slot_is_free():
    """While one requested build is live only one slot is idle: a second request is refused at
    once, "try later" (503 no_free_slot, no row). The live one answers the earlier figure of P1
    through its slot (the cut-off rule of fix E4)."""
    assert len(idle_slots()) >= 2, "the test needs the two spare slots of the cell"
    response = ask_for_build("risk", "eu-m001", P1_EARLY)
    assert response.status_code == 201, response.text
    state = wait(lambda: finished(response.json()["request_id"]), timeout=300, what="the requested build")
    assert state["status"] == "done", state
    build = registry("GET", f"/v1/builds/{state['build_id']}").json()
    assert len(idle_slots()) == 1
    second = ask_for_build("risk", "eu-m001", {"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"})
    assert second.status_code == 503 and second.json()["error"]["code"] == "no_free_slot", second.text
    token, sid = build_test_session("risk", "eu-m001", {"mode": "fixed", **P1_EARLY})
    try:
        answer = ask(build, "fund_holding_weight", {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"}, token)
        assert answer.status_code == 200, answer.text
        rows = bindings(GEN.templates[("risk", "fund_holding_weight")], answer)
        weights = [row["weight_pct"]["value"] for row in rows if "weight_pct" in row]
        assert [float(w) for w in weights] == [4.0]                                   # P1, what was known then
    finally:
        close_session(sid)
    expire_and_retire(state["build_id"])
    wait(lambda: len(idle_slots()) >= 2, timeout=120, what="two idle slots again")


# ------------------------------------------------------------------ BLD-17 and case 22: rebuild a live scope


@pytest.mark.rebuild
def test_bld_17_rebuild_a_live_scope_queries_answered_throughout():
    old = live_build()
    token, sid = build_test_session()
    template = GEN.templates[("risk", "fund_holding_weight")]
    parameters = bind(template, {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"})
    answers, new = [], None
    try:
        request_id = queue_rebuild()
        deadline = time.time() + 300
        while time.time() < deadline:
            answers.append(run_template(old["slot_no"], token, old["build_id"], "risk/fund_holding_weight",
                                        parameters).status_code)
            current = live_build()
            if current and current["build_id"] != old["build_id"]:
                new = current
                break
            time.sleep(0.5)
    finally:
        close_session(sid)
    assert new is not None, "the rebuild did not go live"
    assert answers and set(answers) == {200}, answers          # the old build answered throughout
    assert finished(request_id)["status"] == "done"
    assert new["slot_no"] != old["slot_no"]
    wait(lambda: slot_status(old["slot_no"])["state"] == "idle", timeout=120, what="the old slot drained")
    previous = registry("GET", f"/v1/builds/{old['build_id']}").json()
    assert previous["status"] == "previous"
    assert any(b["build_id"] == old["build_id"] and b["locked"] for b in store.list_builds(SETTINGS))
    assert os.path.exists(f"/run/ifp/build-creds/{old['build_id']}.json")   # kept for a rollback


@pytest.mark.rebuild
def test_case_22_a_third_build_retires_the_oldest_previous():
    first_previous = registry("GET", "/v1/builds", params={"status": "previous", "projection": "risk",
                                                           "wall_scope": "eu-m001"}).json()["items"]
    assert len(first_previous) == 1
    oldest = first_previous[0]["build_id"]
    request_id = queue_rebuild()
    assert wait(lambda: finished(request_id), timeout=300, what="the third build")["status"] == "done"
    wait(lambda: registry("GET", f"/v1/builds/{oldest}").json()["status"] == "retired", timeout=120,
         what="the oldest previous build retired")
    assert not any(b["build_id"] == oldest for b in store.list_builds(SETTINGS))
    assert not os.path.exists(f"/run/ifp/build-creds/{oldest}.json")
    retired = [e for e in audit_events() if e["event_type"] == "build.retired" and e["ids"].get("build_id") == oldest]
    assert retired and retired[0]["fields"]["reason"] == "replaced"


# ------------------------------------------------------------------ BLD-16: a publish test fails


@pytest.mark.wrongtest
def test_bld_16_a_failed_publish_test_keeps_the_old_build_live():
    old = live_build()
    request_id = queue_rebuild()
    state = wait(lambda: finished(request_id), timeout=300, what="the build with a wrong expectation")
    assert state["status"] == "failed" and state["failure_code"] == "publish_test_failed"
    assert live_build()["build_id"] == old["build_id"]
    assert slot_status(old["slot_no"])["state"] == "ready"
    failed_id = state["build_id"]
    wait(lambda: not any(b["build_id"] == failed_id for b in store.list_builds(SETTINGS)), timeout=60,
         what="the failed schema dropped")
    assert not os.path.exists(f"/run/ifp/build-creds/{failed_id}.json")
    failed = [e for e in audit_events() if e["event_type"] == "build.failed" and e["ids"].get("build_id") == failed_id]
    assert failed and failed[0]["outcome"] == "error" and failed[0]["reason_code"] == "publish_test_failed"
    assert failed[0]["fields"]["publish_tests_failed"] >= 1
    assert "9.99" not in json.dumps(failed)


# ------------------------------------------------------------------ BLD-23: stopped in the middle of a build


@pytest.mark.resumed
def test_bld_23_nothing_half_made_is_live_after_a_restart():
    builds = store.list_builds(SETTINGS)
    assert all(b["locked"] for b in builds), builds          # no half-made schema left
    live = registry("GET", "/v1/builds", params={"status": "live", "projection": "risk",
                                                 "wall_scope": "eu-m001"}).json()["items"]
    assert len(live) == 1
    claimed = registry("GET", "/v1/build-requests", params={"status": "claimed"}).json()["items"]
    assert claimed == []
