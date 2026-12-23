"""Level L3, branch 27: the "build one" flow through the REAL ask-service on the slim cell
(ask-service case 18, ARK-08 at L3). rob.risk asks the restated fund holding (risk-q2) for an
earlier time pair that has no view:

    1  build_if_missing false: refused, no_build_for_time_pair, can_build true
    2  the same question with build_if_missing true: build_requested, build_progress up to live,
       then answered from the temporary build: the earlier figure of case P1 (demo-world.md 7.2:
       as-of 2026-06-30, known-at 2026-06-30, what was known then), the envelope's time pair is
       the fixed pair, the risk build leaves no source out
    3  the temporary build is expired again (as the builder's command `expire` does), so the two
       spare slots of the cell are idle for the next suite

Written in branch 27; first run at integration (checks/l3.sh, step 3).
"""

from __future__ import annotations

import httpx
import pytest

import slice_check as sc
from test_slim import as_

REGISTRY_URL = "http://registry-api-eu:8000"
QUESTION = "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?"  # risk-q2
PAIR = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-06-30T23:59:59Z"}       # P1, first pair


def body(build_if_missing: bool) -> dict:
    return {"question": QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "risk", "time": PAIR,
            "shown_model_routes": ["local"], "build_if_missing": build_if_missing, "cross_region": None}


def turn(person: str, build_if_missing: bool):
    created = sc.ask("POST", "/v1/turns", person, body(build_if_missing))
    assert created.status_code == 201, created.text
    events, raw = sc.follow(person, created.json()["turn_id"])
    assert events and events[-1][1] == "done", raw[-500:]
    return created.json(), events


def as_builder(method: str, path: str) -> httpx.Response:
    return as_("projection-builder", "registry-api", method, REGISTRY_URL, path, body={} if method == "POST" else None)


@pytest.fixture(scope="module")
def person() -> str:
    return sc.signin("rob.risk")


def test_case18_ark08_an_earlier_date_without_a_view_is_refused_with_build_one_offered(person):
    _, events = turn(person, False)
    error = next(data for _, kind, data in events if kind == "error")
    assert (error["code"], error["can_build"]) == ("no_build_for_time_pair", True)
    assert events[-1][2]["status"] == "refused"


def test_case18_ark08_build_one_then_the_answer_from_the_temporary_build(person):
    _, events = turn(person, True)
    statuses = [data for _, kind, data in events if kind == "status"]
    codes = [data["code"] for data in statuses]
    assert "build_requested" in codes, codes
    progress = [data["detail"]["state"] for data in statuses if data["code"] == "build_progress"]
    assert progress and progress[-1] == "live" and set(progress) <= {"queued", "building", "testing", "live"}
    assert codes.index("build_requested") < codes.index("reading_view")
    done = events[-1][2]
    assert done["status"] == "answered", done
    evidence = [data["envelope"] for _, kind, data in events if kind == "evidence" and data["verified"]]
    assert evidence, "no verified envelope"
    envelope = evidence[0]
    assert envelope["time_pair"] == PAIR
    assert [fact["values"]["weight_pct"] for fact in envelope["facts"]] == ["4.0"]   # P1, what was known then
    withheld = next(data for _, kind, data in events if kind == "withheld")
    assert withheld["sources_left_out"] == []                                       # risk: every source states it
    build_id = envelope["build"]["build_id"]
    build = as_builder("GET", f"/v1/builds/{build_id}").json()
    assert build["kind"] == "requested" and build["manifest"]["publish_tests"]["mode"] == "structural"
    # the slot is given back: the registry ends its life, the builder retires it in its next round
    assert as_builder("POST", f"/v1/builds/{build_id}/expire").status_code == 200
    import time

    deadline = time.monotonic() + 120
    while as_builder("GET", f"/v1/builds/{build_id}").json()["status"] != "retired":
        assert time.monotonic() < deadline, "the expired build was not retired"
        time.sleep(2)
