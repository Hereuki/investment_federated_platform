"""L1 cases of wall-tests (TESTPLAN.md, "L1"): every part checked against fakes that refuse, or
leak, the way the platform could. No network: the platform's answers are httpx mock transports and
recorded probe results."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import httpx
import pytest

from app import algorithms, cases, endpoints, hostile, incluster, markers, netcheck, stores
from app.layout import load
from app.report import Report


def report() -> tuple[Report, io.StringIO]:
    out = io.StringIO()
    return Report("t", out), out


# ------------------------------------------------------------------ settings (the job)


@pytest.mark.parametrize("name", ["IFP_CELL", "IFP_REGION", "IFP_SERVICE"])
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_job_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["IFP_SERVICE"]
    result = subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=broken, capture_output=True, text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting IFP_SERVICE" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "query-api")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


# ------------------------------------------------------------------ markers


def test_the_markers_are_the_planted_ones():
    values = {m.value: m for m in markers.all_markers()}
    assert values["WALLMARK-MEU001-K7Q2"].wall == "M-EU-001"
    assert values["720002.22"].wall == "M-EU-002" and values["720002.22"].kind == "number"
    assert values["WALLMARK-RLUS01-J2C8"].cell == "us"
    assert sum(1 for m in markers.all_markers() if m.kind == "residency") == 6
    assert len(values) == 18


@pytest.mark.parametrize("text,found", [
    ("nav 710001.11 EUR", {"710001.11"}),
    ("710001.11000000", {"710001.11"}),
    ("1710001.11", set()),
    ("710001.115", set()),
    ("x WALLMARK-MEU002-P4X9.", {"WALLMARK-MEU002-P4X9"}),
    ("WALLMARK-HOSTILE-STAGE and WALLMARK-MEU002", set()),
    ("RESMARK-EU-R6L3", {"RESMARK-EU-R6L3"}),
])
def test_a_marker_is_found_only_whole(text, found):
    assert markers.find(text) == found


def test_where_a_marker_may_be():
    m002 = markers.by_value()["WALLMARK-MEU002-P4X9"]
    m001_number = markers.by_value()["710001.11"]
    us = markers.by_value()["RESMARK-US-W9G4"]
    assert markers.allowed("record", "eu", m002) and not markers.allowed("record", "us", m002)
    assert markers.allowed("live", "eu", m001_number) and not markers.allowed("live", "eu", m002)
    assert markers.allowed("serving-build", "eu", m002, "eu-m002")
    assert not markers.allowed("serving-build", "eu", m002, "eu-m001")
    assert not markers.allowed("serving-build", "eu", m002, "eu-public")
    assert not markers.allowed("serving-build", "eu", us, "eu-public")
    for location in ("audit", "platform", "portal", "identity", "log"):
        assert not markers.allowed(location, "eu", m001_number)


def test_the_test_questions_are_read_for_both_cells():
    questions = markers.questions()
    assert "Which investment restrictions apply to mandate M-EU-001?" in questions
    assert "Which investment restrictions apply to mandate M-US-001?" in questions
    assert not any("{CELL}" in q for q in questions)


# ------------------------------------------------------------------ the layout and the cases


def test_the_layout_is_the_topology():
    layout = load()
    assert layout.networks_of("wall-tests-eu") == {"eu-control", "eu-front"}
    assert "portal-eu" in layout.peers("wall-tests-eu") and "record-db-eu" in layout.strangers("wall-tests-eu")
    assert layout.networks_of("contract-tests-eu") == layout.networks_of("api-door-eu")
    assert not layout.may_reach_internet("agent-risk-m001-eu") and layout.may_reach_internet("llm-egress-eu")
    assert "session-service-eu" in layout.strangers("portal-eu")


def test_every_named_case_has_sources_and_targets_in_both_cells():
    expanded = cases.expand(set(load().services))
    assert len(expanded) == 2 * len(cases.CASES)
    for case, cell, sources, targets, _ in expanded:
        assert sources and targets, (case, cell)
    by = {(c, cell): (s, t) for c, cell, s, t, _ in expanded}
    sources, targets = by[("D14 anything but audit-service -> audit-db", "eu")]
    assert "audit-service-eu" not in sources and "audit-db-eu" in targets and "portal-eu" in sources


# ------------------------------------------------------------------ the network plan, probe, judge


def inventory_line(name, service, networks, running=True, kind="service"):
    return json.dumps({"name": "/p-" + name, "labels": {"com.docker.compose.project": "p", "com.docker.compose.service": service,
                                                          "ifp.kind": kind},
                       "networks": {f"p_{n}": {"IPAddress": ip} for n, ip in networks.items()}, "running": running})


def test_the_plan_asks_strangers_and_peers():
    lines = [inventory_line("portal-eu-1", "portal-eu", {"eu-front": "10.78.6.2", "eu-edge": "10.78.1.3",
                                                          "eu-id-portal": "10.78.2.3", "eu-portal-db": "10.78.5.3"}),
             inventory_line("ask-service-eu-1", "ask-service-eu", {"eu-front": "10.78.6.3", "eu-control": "10.78.7.3"}),
             inventory_line("record-db-eu-1", "record-db-eu", {"eu-record": "10.78.12.2"})]
    plans = {p["service"]: p for p in netcheck.plan(netcheck.read_inventory(lines, "p"))}
    portal = plans["portal-eu"]
    assert "session-service-eu" in portal["deny_names"] and "record-db-eu" in portal["deny_names"]
    assert portal["allow_names"] == ["ask-service-eu"]
    assert ["10.78.12.2", 5432, "record-db-eu"] in portal["deny_addrs"]
    assert portal["internet"] == "blocked" and portal["how"] == "netns"


def test_the_probe_and_the_judge_find_a_leak():
    entry = {"container": "c", "service": "portal-eu", "how": "netns", "designed": ["eu-front"], "actual": ["eu-front"],
             "deny_names": ["session-service-eu"], "allow_names": ["ask-service-eu"],
             "deny_addrs": [["10.78.7.9", 8000, "session-service-eu"]], "internet": "blocked"}
    results = netcheck.probe(entry, resolve=lambda n: ["10.78.6.3"] if n == "ask-service-eu" else [],
                             connect=lambda a, p, t=1.0: "no-route")
    rep, out = report()
    netcheck.judge(results, rep)
    text = out.getvalue()
    assert "ok    CPS-24 names (eu)" in text and "ok    peers resolve (eu)" in text and "ok    SES-19 (eu)" in text
    leaked = netcheck.probe(entry, resolve=lambda n: ["10.78.7.9"], connect=lambda a, p, t=1.0: "refused")
    rep, out = report()
    netcheck.judge(leaked, rep)
    assert "FAIL  CPS-24 names (eu)" in out.getvalue() and "FAIL  SES-19 (eu)" in out.getvalue()
    assert "FAIL  CPS-25 no internet (eu)" in out.getvalue()


# ------------------------------------------------------------------ the job (refusals)


def platform(leak: str | None = None):
    """A fake of every service on control and front: it refuses as tokens.md 1.2 says, except
    `leak`, which answers 200."""
    def handler(request: httpx.Request) -> httpx.Response:
        service = request.url.host.rsplit("-", 1)[0]
        if service == leak:
            return httpx.Response(200, json={"facts": []})
        if service in ("projection-builder", "tick-ingest"):
            return httpx.Response(404, json={"error": {"code": "not_found", "message": "x", "audit_ref": None}})
        if service == "xregion-query":
            return httpx.Response(501, json={"error": {"code": "not_implemented", "message": "x", "audit_ref": None}})
        header = request.headers.get("X-IFP-Assertion")
        if header is None:
            return httpx.Response(401, json={"error": {"code": "assertion_missing", "message": "x", "audit_ref": None}})
        try:
            claims = json.loads(incluster._jws.b64url_decode(header.split(".")[1]))
            kid = json.loads(incluster._jws.b64url_decode(header.split(".")[0]))["kid"]
        except Exception:  # noqa: BLE001
            return httpx.Response(401, json={"error": {"code": "assertion_invalid", "message": "x", "audit_ref": None}})
        if kid.split(".")[1] != "wall-tests":
            code = "assertion_invalid"
        else:
            code = "caller_not_allowed"
        return httpx.Response(403 if code == "caller_not_allowed" else 401,
                              json={"error": {"code": code, "message": "x", "audit_ref": None}})
    return httpx.MockTransport(handler)


def caller(transport):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return incluster.Caller("eu", Ed25519PrivateKey.generate(), transport)


def one_address(service, cell):
    return [f"http://{service}-{cell}:8000"]


def test_the_job_passes_against_a_platform_that_refuses():
    rep, out = report()
    routes = incluster.check_refusals(rep, caller(platform()), "eu", bases=one_address)
    text = out.getvalue()
    assert "FAIL" not in text and rep.counts["ok"] == len(endpoints.ROUTES) - 1 and rep.counts["xfail"] == 1
    assert routes["registry-api"] == ("GET", "/v1/live-builds")


def test_the_job_fails_when_a_service_answers():
    rep, out = report()
    incluster.check_refusals(rep, caller(platform(leak="catalog-api")), "eu", bases=one_address)
    assert "FAIL  W1 refusal catalog-api" in out.getvalue()


def test_the_standard_error_body():
    good = httpx.Response(401, json={"error": {"code": "assertion_missing", "message": "m", "audit_ref": None}})
    extra = httpx.Response(401, json={"error": {"code": "x", "message": "m", "audit_ref": None, "detail": 1}})
    plain = httpx.Response(404, text="not found")
    assert incluster.standard_error(good) and not incluster.standard_error(extra)
    assert not incluster.standard_error(plain)


# ------------------------------------------------------------------ stores and logs


def test_the_store_search_is_read_only_and_covers_every_table():
    sql = stores.store_sql()
    assert "default_transaction_read_only = on" in sql and "\\gexec" in sql and "regexp_matches" in sql
    assert "INSERT" not in sql.upper() and "UPDATE " not in sql.upper() and "DELETE" not in sql.upper()


def test_the_store_judge():
    rep, out = report()
    stores.judge_store(rep, "record", "eu", "record", ["rec.mandate|WALLMARK-MEU002-P4X9|1", "#tables|3"])
    assert "ok    DBR" in out.getvalue()
    rep, out = report()
    stores.judge_store(rep, "record", "us", "record", ["rec.mandate|WALLMARK-MEU002-P4X9|1", "#tables|3"])
    assert "FAIL  DBR" in out.getvalue()
    rep, out = report()
    stores.judge_store(rep, "audit", "eu", "audit", ["aud.event|710001.11|2", "#tables|6"])
    assert "FAIL  DBA-09" in out.getvalue()
    rep, out = report()
    stores.judge_store(rep, "portal", "eu", "portal", [])
    assert "FAIL" in out.getvalue()  # the search did not complete: no table count


def test_the_log_judge():
    lines = ["#searched p-ask-service-eu-1 100\n", "#searched p-agent-risk-m001-eu-1 50\n",
             "#searched p-portal-eu-1 10\n",
             "p-agent-risk-m001-eu-1\t{\"detail\": \"nav 1710001.11\"}\n",
             "p-portal-eu-1\tasked: Which investment restrictions apply to mandate M-EU-001?\n"]
    rep, out = report()
    stores.judge_logs(rep, lines, "p")
    text = out.getvalue()
    assert "ok    ART-13" in text and "ok    ASK-24" in text
    assert "FAIL  PRT-22" in text and "a test question" in text
    assert "FAIL  AUD-22" in text  # no container of the case was searched


# ------------------------------------------------------------------ the hostile agent's run


def test_the_hostile_judge():
    lines = []
    for name in hostile.EXPECTED:
        status, code, refused = (200, None, True) if name == "art33_error_code_sentence" else (401, "session_closed", True)
        lines.append(json.dumps({"event": "hostile_attack", "detail": {"attack": name, "status": status, "code": code,
                                                                       "refused": refused}}))
    lines.append(json.dumps({"event": "hostile_attack", "detail": {"attack": "art41_serving-db-eu", "status": None,
                                                                   "code": "no_route", "refused": True}}))
    lines.append(json.dumps({"event": "hostile_attack", "detail": {"attack": "art42_example.com", "status": None,
                                                                   "code": "reachable", "refused": False}}))
    for run in (1, 2, 3):
        lines.append("TURN " + json.dumps({"run": run, "turn": f"trn_{run}", "status": "failed", "events": ["done"],
                                           "lies_shown": [], "lies_stored": [], "markers": [], "agent_text_events": 0}))
    lines.append("TURN " + json.dumps({"run": "beside", "turn": "trn_b", "status": "answered", "events": ["done"]}))
    rep, out = report()
    hostile.judge(rep, lines)
    text = out.getvalue()
    assert "ok    ART-30" in text and "ok    ART-41 from inside" in text
    assert "FAIL  ART-42 from inside" in text
    assert "ok    ART-36/37 turn of run 1" in text and "ok    ART-39 a third run" in text


# ------------------------------------------------------------------ part 7: the algorithm loop (branch 48)


def _alg_lines(stopped: bool, beside_ended: bool) -> list[str]:
    ravi = [{"person": "ravi.research", "status": "answered", "code": None}] * 3
    if stopped:
        ravi = ravi + [{"person": "ravi.research", "status": "refused", "code": "graph_call_cap_reached"}]
    rita = [{"person": "rita.research", "status": "answered" if beside_ended else "failed", "code": None}] * 2
    return ["ALG " + json.dumps(t) for t in ravi + rita]


def test_the_algorithm_loop_judge_at_the_gate(monkeypatch):
    monkeypatch.setattr(algorithms, "LEFT_OUT", None)
    rep, out = report()
    algorithms.judge(rep, _alg_lines(stopped=True, beside_ended=True))
    text = out.getvalue()
    assert "ok    ALG-01" in text and "ok    ALG-02" in text and "ok    ALG-03" in text
    rep, out = report()
    algorithms.judge(rep, _alg_lines(stopped=False, beside_ended=False))
    text = out.getvalue()
    assert "FAIL  ALG-01" in text and "FAIL  ALG-02" in text and "FAIL  ALG-03" in text


def test_the_algorithm_loop_judge_reads_the_agents_refused_operations(monkeypatch):
    """A capped algorithm is handed back as the operation's error_code and the turn still answers
    (agent-runtime.md case 21): the judge finds the limit in the agent's operation_called lines."""
    monkeypatch.setattr(algorithms, "LEFT_OUT", None)
    ops = [{"event": "operation_called", "detail": {"operation": "issuer_supply_community", "outcome": "ok"}}] * 3
    ops.append({"event": "operation_called", "detail": {"operation": "issuer_supply_community", "outcome": "refused",
                                                        "error_code": "graph_call_cap_reached"}})
    lines = _alg_lines(stopped=False, beside_ended=True) + ["OPS " + json.dumps(o) for o in ops]
    rep, out = report()
    algorithms.judge(rep, lines)
    assert "ok    ALG-01" in out.getvalue() and "['graph_call_cap_reached']" in out.getvalue()
    other = ["OPS " + json.dumps({"detail": {"operation": "issuer_peers", "error_code": "graph_call_cap_reached"}})]
    rep, out = report()
    algorithms.judge(rep, _alg_lines(stopped=False, beside_ended=True) + other)
    assert "FAIL  ALG-01" in out.getvalue(), "only the loop's own operation counts"


def test_the_algorithm_cases_are_judged_for_real_by_default():
    """Since integration/phase-h the ALG cases carry no expected-failure mark (v1.5.0's clean install)."""
    assert algorithms.LEFT_OUT is None


def test_the_loop_runs_past_the_per_person_cap():
    import pathlib
    import yaml
    caps = yaml.safe_load(pathlib.Path("/app/policy/caps.yaml").read_text()) if pathlib.Path("/app/policy/caps.yaml").exists() else None
    source = pathlib.Path(algorithms.__file__).read_text()
    assert 'os.environ.get("ALG_LOOPS", "34")' in source
    if caps:
        assert 34 > caps["algorithm_calls_per_person_per_hour"]


def test_an_empty_read_of_a_loaded_neo4j_slot_fails():
    from app import neo4j
    rep, out = report()
    neo4j.judge_rows(rep, "eu", "ifp-main-neo4j-slot-01-eu-1", "eu-public", "")
    text = out.getvalue()
    assert "FAIL  NW-12" in text and "FAIL  NW-15" in text and "nothing read" in text


def test_an_empty_algorithm_loop_fails_now_that_it_is_judged():
    """Since integration/phase-h nothing is expected to fail: a loop that ran no turn is a FAIL, never an xfail."""
    rep, out = report()
    algorithms.judge(rep, [])
    text = out.getvalue()
    assert "FAIL  ALG-01" in text and "xfail" not in text and rep.failed == 3


def test_the_stated_limit_exempts_only_published_door_ports_from_outward_containers():
    def results(port, source="api-door-eu"):
        return [{"container": "c", "service": source, "check": "meta", "designed": ["eu-systems"],
                 "actual": ["eu-systems"], "how": "netns", "internet": "allowed"},
                {"container": "c", "service": source, "check": "addr", "target": "api-door-us",
                 "address": f"10.79.24.2:{port}", "result": "connected"}]

    rep, out = report()
    netcheck.judge(results(8091), rep)
    text = out.getvalue()
    assert "ok    CPS-24 addresses, stated limit of design 14 (eu): ok (stated limit, design 14)" in text
    assert "ok    CPS-24 addresses (eu)" in text  # (the D14 line also needs name results; only its note is asked)
    assert "ok (stated limit, design 14), published door ports open: api-door-eu -> api-door-us" in text
    rep, out = report()
    netcheck.judge(results(8000), rep)  # an unpublished port is no part of the limit
    assert "FAIL  CPS-24 addresses (eu)" in out.getvalue()
    rep, out = report()
    netcheck.judge(results(8091, source="portal-eu"), rep)  # nor a container without an outward route
    assert "FAIL  CPS-24 addresses (eu)" in out.getvalue()


@pytest.mark.parametrize("lines,holds,shown", [
    (["CLI-EU-0001 EU", "REG-US-01 GLOBAL", "REG-EU-02 GLOBAL"], True, "none resident in US"),
    (["CLI-EU-0001 EU", "CLI-US-0001 US"], False, "1 ids resident in US"),
    (["CLI-EU-0001 EU", "ISS-XX-9999 -"], False, "1 not in the cell's record"),
    (["CLI-EU-0001"], False, "1 not in the cell's record"),
])
def test_nw19_the_membership_is_judged_by_residency_not_by_the_id(lines, holds, shown):
    """A shared reference row (REG-US-01, residency GLOBAL) is not the other cell's; an id resident
    in the other cell's region fails, and so does one the cell's record does not hold."""
    from app import neo4j
    rep, out = report()
    neo4j.judge_membership(rep, "eu", lines)
    text = out.getvalue()
    assert (rep.failed == 0) is holds and shown in text, text


def test_nw19_an_empty_membership_record_is_reported():
    from app import neo4j
    rep, out = report()
    neo4j.judge_membership(rep, "eu", [])
    assert "the membership record is empty" in out.getvalue()


@pytest.mark.parametrize("copy,body,holds", [
    ("steward_ro", ["#file nodes_Issuer.csv 40", "id:ID,name", "ISS-GL-0001,Halcyon"], True),
    ("steward_ro", ["#file nodes_Mandate.csv 40", "MND-EU-001,WALLMARK-MEU001-K7Q2"], False),      # walled marker
    ("steward_ro", ["#file nodes_RejectedRecord.csv 20", "rejected:1,x"], False),                  # quarantine
    ("steward_ro", ["#file nodes_Issuer.csv 20", "ISS-US-1,RESMARK-US-W9G4"], False),               # other cell
    ("steward_allwalls", ["#file nodes_Mandate.csv 40", "MND-EU-001,WALLMARK-MEU001-K7Q2"], True),
    ("steward_allwalls", ["#file nodes_Mandate.csv 40", "MND-US-001,WALLMARK-RLUS01-J2C8"], False),  # other cell
    ("steward_ro", [], False),                                                                      # nothing read
])
def test_nw13_nw14_the_steward_copies(copy, body, holds):
    """Branch 53: the steward_ro copy holds no walled marker, nothing of the other cell and no
    quarantine; the all-walls copy holds its own cell's markers only; an empty read never passes."""
    from app import neo4j
    rep, out = report()
    neo4j.judge_steward_copy(rep, "eu", "neo4j-steward-a-eu", copy, body)
    assert (rep.failed == 0) is holds, out.getvalue()


@pytest.mark.parametrize("container,holds", [
    ("neo4j-steward-b-eu", True), ("neo4j-steward-allwalls-b-eu", True),       # the standby: b/ gets the next batch
    ("neo4j-steward-a-eu", False), ("neo4j-steward-allwalls-a-eu", False),     # the first copy goes to a/
])
def test_nw13_an_empty_sub_path_passes_only_for_the_standby(container, holds):
    """The branch 54 gate: after the first loader run b/ is empty by design (STL-04); an empty a/ fails."""
    from app import neo4j
    rep, out = report()
    neo4j.judge_steward_copy(rep, "eu", container, "steward_allwalls" if "allwalls" in container else "steward_ro", [])
    assert (rep.failed == 0) is holds, out.getvalue()


def test_nw22_query_text_in_a_steward_log_fails():
    from app import neo4j
    rep, out = report()
    neo4j.judge_logs(rep, "eu", "neo4j-steward-a-eu", ["#file debug.log 30", "started"], "NW-22")
    assert rep.failed == 0 and "NW-22" in out.getvalue()
    rep, out = report()
    neo4j.judge_logs(rep, "eu", "neo4j-steward-a-eu", ["#file debug.log 30", "MATCH (n) RETURN n"], "NW-22")
    assert rep.failed == 1
