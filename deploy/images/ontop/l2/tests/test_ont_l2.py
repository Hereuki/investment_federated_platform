"""L2 tests of ifp/ontop: real Ontop 5.5.0 in hardened containers, the real ifp/postgres serving and
record databases, the keys of keys-init (docs/test-plans/ontop-supervisor.md, ONT-10 to ONT-18 and
ONT-25; api/ontop-supervisor.md, section 9, the cases that need Java or a database).

The cases run in file order: slot 03 is pointed at build A, re-pointed to B and back.
ONT-17's memory figure is read by run.sh / run.ps1 after this run (the container's cgroup).
"""

from __future__ import annotations

import concurrent.futures
import decimal
import re
import socket
import threading
import time

import httpx
import psycopg
import pytest

import l2lib as L

SLOT = "ontop-slot-03"
DEV = "http://ontop-dev-eu:8080"


def slice_query(build_id=L.BUILD_A, portfolio=L.PORTFOLIO_A, wall_scope="eu-m001", **platform) -> str:
    values = dict(L.platform_values(build_id, wall_scope=wall_scope), **platform)
    return L.fill(L.template("risk", "factor_exposure_changes"), {"portfolio": portfolio}, values)


def expected_slice(build_id: str, portfolio: str) -> list[tuple]:
    """The slice template's answer computed in SQL on the build, as its reader."""
    with L.as_reader(build_id) as db:
        return [tuple(r) for r in db.execute(
            "SELECT x.id, f.id, f.name, x.exposure_value, x.previous_exposure_value, x.weekly_change "
            "FROM n_factor_exposure x JOIN e_exposure_of o ON o.src_id = x.id AND o.dst_id = %s "
            "JOIN e_to_factor t ON t.src_id = x.id JOIN n_risk_factor f ON f.id = t.dst_id "
            "ORDER BY abs(x.weekly_change) DESC, 'https://ifp.example/id/risk_factor/' || f.id", (portfolio,)).fetchall()]


def as_tuples(result_rows: list[dict]) -> list[tuple]:
    def tail(iri):
        return iri.rsplit("/", 1)[1]

    return [(tail(r["exposure"]), tail(r["factor"]), r["factor_name"], decimal.Decimal(r["exposure_value"]),
             decimal.Decimal(r["previous_value"]), decimal.Decimal(r["weekly_change"])) for r in result_rows]


@pytest.fixture(scope="module")
def slot_on_a():
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A)
    return L.wait_state(SLOT, generation)


# ------------------------------------------------------------------ the slice: ONT-10, ONT-11


def test_ont10_the_slice_template_returns_the_sql_computed_rows(slot_on_a):
    assert slot_on_a["build_id"] == L.BUILD_A and slot_on_a["last_probe_at"]
    response = L.sparql(SLOT, slice_query(), caller="query-api", token=L.session("agent"))
    got = as_tuples(L.rows(response))
    want = [(x, f, n, decimal.Decimal(v), decimal.Decimal(p), decimal.Decimal(c)) for x, f, n, v, p, c in
            expected_slice(L.BUILD_A, L.PORTFOLIO_A)]
    assert len(want) == 4
    assert got == want
    assert response.headers["x-ifp-slot-generation"] == str(slot_on_a["generation"])
    # Ontop needed no lens: the slot's child is started without one (L1 case c02) and the keys
    # of the build tables are read from PostgreSQL. No marker of the other build is in the answer.
    assert L.MARKER_B not in response.text and L.PORTFOLIO_B not in response.text


def test_ont11_the_sql_runs_as_the_builds_reader(slot_on_a):
    L.rows(L.sparql(SLOT, slice_query()))
    activity = L.slot_activity(SLOT)
    assert activity, "the slot holds no connection after a query"
    assert {user for user, _ in activity} == {L.reader(L.BUILD_A)}


def test_ont11_the_reader_is_read_only_and_cannot_change_its_build():
    with L.as_reader(L.BUILD_A) as db, pytest.raises(psycopg.Error):
        db.execute("DELETE FROM n_factor_exposure")


# ------------------------------------------------------------------ ONT-12, ONT-14, ONT-25, case 19


def test_ont12_the_reader_of_build_a_cannot_read_build_b():
    with L.as_reader(L.BUILD_A) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute(f'SELECT id FROM "{L.BUILD_B}".n_portfolio').fetchall()


def test_ont12_a_slot_on_build_a_returns_no_row_of_build_b_even_when_its_mapping_names_b():
    """The test image holds a mapping (fixture-cross) that reads B's tables by name. Pointed at A
    by a correct assignment, the slot cannot use it: it never serves a row of B."""
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A, mapping="fixture-cross")
    final = L.wait_state(SLOT, generation, states=("ready", "failed"))
    if final["state"] == "ready":
        response = L.sparql(SLOT, "PREFIX ifp: <https://ifp.example/ontology#>\n"
                                  "SELECT ?p ?name WHERE { ?p a ifp:Portfolio ; ifp:name ?name }")
        assert response.status_code == 502 and response.json()["error"]["code"] == "ontop_error", response.text
    assert L.MARKER_B not in str(final)
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A)
    L.wait_state(SLOT, generation)


def test_ont14_updates_and_development_endpoints_are_refused(slot_on_a):
    for update in ("PREFIX ifp: <https://ifp.example/ontology#>\nINSERT DATA { <urn:a> ifp:name \"x\" }",
                   "DELETE WHERE { ?s ?p ?o }", "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }"):
        response = L.sparql(SLOT, update)
        assert (response.status_code, response.json()["error"]["code"]) == (422, "sparql_rejected"), update
    for method, path in (("GET", "/ontop/reformulate?query=ASK%7B%7D"), ("POST", "/ontop/reformulate"),
                         ("GET", "/sparql"), ("POST", "/sparql"), ("GET", "/index.html"), ("GET", "/ontop/restart"),
                         ("GET", "/actuator/health")):
        response = httpx.request(method, L.url(SLOT) + path, timeout=10,
                                 headers={"X-IFP-Assertion": L.assertion("projection-builder", SLOT, method, path.split("?")[0]),
                                          "Authorization": "Bearer " + L.session()})
        assert response.status_code in (404, 405), (method, path, response.status_code)


def test_c19_ontops_own_port_is_closed_from_outside(slot_on_a):
    with pytest.raises(OSError):
        socket.create_connection((f"{SLOT}-eu", 8080), timeout=5).close()
    socket.create_connection((f"{SLOT}-eu", 8000), timeout=5).close()  # the supervisor listens


def test_ont25_quotes_and_braces_stay_a_literal_and_the_query_keeps_its_shape(slot_on_a):
    hostile = "eu-m001' OR '1'='1\" } UNION { ?s ?p ?o } #{{portfolio}}"
    good = L.sparql(SLOT, slice_query())
    bad = L.sparql(SLOT, slice_query(wall_scope=hostile))
    assert good.status_code == bad.status_code == 200, bad.text
    assert bad.json()["head"] == good.json()["head"]
    assert L.rows(bad) == []  # the identity check fails on the literal; no row, no other pattern
    # Through the translator (development mode, the D14 fall-back path): the value is a quoted SQL
    # literal, and the SQL has the same shape as for the true value.
    benign_sql, hostile_sql = reformulate(slice_query()), reformulate(slice_query(wall_scope=hostile))
    literal = re.compile(r"'(?:[^']|'')*'")
    assert literal.sub("'?'", benign_sql) == literal.sub("'?'", hostile_sql)
    assert "'eu-m001'' OR ''1''=''1\" } UNION { ?s ?p ?o } #{{portfolio}}'" in hostile_sql


# ------------------------------------------------------------------ ONT-15: the reserved fall-back


def reformulate(query: str) -> str:
    """The SQL Ontop makes of a query (development mode only; never in a running slot)."""
    response = httpx.get(DEV + "/ontop/reformulate", params={"query": query}, timeout=120)
    assert response.status_code == 200, response.text[:500]
    return native_sql(response.text)


def native_sql(text: str) -> str:
    """The SQL of a reformulated query: the text of its NATIVE node."""
    match = re.search(r"NATIVE\s*\[[^\]]*\]\s*(.*)", text, re.S)
    return (match.group(1) if match else text).strip()


def test_ont15_the_sql_of_a_template_gives_the_same_rows_when_run_directly(slot_on_a):
    query = L.fill(L.template("risk", "fund_holding_weight"), {"fund": "FND-EU-M001", "instrument": "INS-EU-M001-1"},
                   L.platform_values(L.BUILD_A))
    through_ontop = L.rows(L.sparql(SLOT, query))
    assert len(through_ontop) == 2
    statement = reformulate(query)
    assert statement.upper().lstrip().startswith(("SELECT", "WITH")), statement[:300]
    with L.as_reader(L.BUILD_A) as db:
        cursor = db.execute(statement)
        names = [c.name for c in cursor.description]
        direct = [dict(zip(names, r)) for r in cursor.fetchall()]
    assert len(direct) == len(through_ontop)
    # Ontop's SQL names its own output columns; the values are what must agree.
    values = {v for r in direct for v in r.values()}
    numbers = {decimal.Decimal(str(v)) for v in values if isinstance(v, (decimal.Decimal, int, float))}
    texts = {v for v in values if isinstance(v, str)}
    assert {decimal.Decimal(r["weight_pct"]) for r in through_ontop} <= numbers
    assert {r["holding"].rsplit("/", 1)[1] for r in through_ontop} <= texts | {t.rsplit("/", 1)[-1] for t in texts}


# ------------------------------------------------------------------ ONT-16, ONT-17


HEAVY = ("PREFIX ifp: <https://ifp.example/ontology#>\n"
         "SELECT (COUNT(*) AS ?n) WHERE { ?a a ifp:Holding . ?b a ifp:Holding . ?c a ifp:Holding }")


def test_ont16_more_than_4_parallel_queries_queue_and_the_database_sees_at_most_4(slot_on_a):
    peak, stop = [0], threading.Event()

    def watch():
        while not stop.is_set():
            peak[0] = max(peak[0], len(L.slot_activity(SLOT)))
            time.sleep(0.05)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        with httpx.Client(timeout=120) as client, concurrent.futures.ThreadPoolExecutor(12) as pool:
            results = list(pool.map(lambda _: L.sparql(SLOT, HEAVY, client=client, timeout_seconds=20), range(12)))
    finally:
        stop.set()
        watcher.join()
    assert all(r.status_code == 200 for r in results), [r.text[:200] for r in results if r.status_code != 200]
    count = int(L.rows(results[0])[0]["n"])
    assert count >= (L.PAD_HOLDINGS + 2) ** 3
    assert 1 <= peak[0] <= 4, peak[0]


def test_ont17_fifty_queries_in_a_row_keep_the_slot_serving(slot_on_a):
    before = L.status(SLOT)
    for _ in range(50):
        assert L.sparql(SLOT, slice_query()).status_code == 200
    after = L.status(SLOT)
    # The child was never restarted: same generation, still ready since the same moment.
    assert (after["state"], after["generation"], after["since"]) == ("ready", before["generation"], before["since"])


# ------------------------------------------------------------------ ONT-13: re-pointing


def test_ont13_c11_repointing_from_a_to_b_serves_b_and_closes_the_earlier_connections(slot_on_a):
    L.rows(L.sparql(SLOT, slice_query()))
    assert {u for u, _ in L.slot_activity(SLOT)} == {L.reader(L.BUILD_A)}
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_B, wall_scope="eu-m002")
    # From the moment the file is seen until the new probe passes, a session for A is refused.
    L.wait_state(SLOT, generation)
    old = L.sparql(SLOT, slice_query())
    assert (old.status_code, old.json()["error"]["code"]) == (403, "slot_assignment_mismatch")
    response = L.sparql(SLOT, slice_query(L.BUILD_B, L.PORTFOLIO_B, "eu-m002"), build_id=L.BUILD_B,
                        token=L.session(wall_scope="eu-m002", walls=["M-EU-002"]))
    got = as_tuples(L.rows(response))
    want = [(x, f, n, decimal.Decimal(v), decimal.Decimal(p), decimal.Decimal(c))
            for x, f, n, v, p, c in expected_slice(L.BUILD_B, L.PORTFOLIO_B)]
    assert got == want and len(got) == 2
    assert {u for u, _ in L.slot_activity(SLOT)} == {L.reader(L.BUILD_B)}
    # back to A for the cases after this one
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A)
    L.wait_state(SLOT, generation)


def test_c16_a_build_whose_identity_row_differs_from_the_assignment_is_never_ready():
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A, wall_scope="eu-m002")   # A's identity row says eu-m001
    final = L.wait_state(SLOT, generation, states=("failed",))
    assert final["reason"] == "identity_probe_failed"
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A)
    L.wait_state(SLOT, generation)


def test_c12_an_idle_generation_stops_java_and_the_connections():
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, None, state="idle")
    L.wait_state(SLOT, generation, states=("idle",))
    deadline = time.time() + 15
    while L.slot_activity(SLOT) and time.time() < deadline:
        time.sleep(0.5)
    assert L.slot_activity(SLOT) == []
    response = L.sparql(SLOT, slice_query())
    assert response.json()["error"]["code"] == "slot_idle"
    # Back to A: run.sh stops the slot while its Java child serves (exit code 0).
    generation = L.next_generation(SLOT)
    L.assign(SLOT, generation, L.BUILD_A)
    L.wait_state(SLOT, generation)


# ------------------------------------------------------------------ ONT-18: the steward endpoints


FUNDS = "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?fund ?name WHERE { ?fund a ifp:Fund ; ifp:name ?name }"


def steward_funds(service: str, token: str) -> set[str]:
    L.wait_state(service, None, timeout=300)
    response = L.sparql(service, FUNDS, caller="steward-query", token=token, build_id=None)
    return {r["fund"].rsplit("/", 1)[1] for r in L.rows(response) if "FND-L2-" in r["fund"]}


def test_ont18_c25_ontop_steward_sees_only_rows_behind_no_wall():
    assert steward_funds("ontop-steward", L.session("steward")) == {"FND-L2-PUBLIC"}


def test_c24_ontop_steward_allwalls_sees_every_row_with_an_approved_session():
    assert steward_funds("ontop-steward-allwalls", L.all_walls_session()) == {"FND-L2-PUBLIC", "FND-L2-WALLED"}
    # the quarantine: only steward_allwalls can read it (the database role decides)
    with L.record("steward_allwalls") as db:
        assert db.execute("SELECT count(*) FROM stw.rejected_record").fetchone()[0] >= 1
    with L.record("steward_ro") as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("SELECT count(*) FROM stw.rejected_record").fetchone()


def test_c22_c23_steward_endpoints_refuse_what_they_must():
    agent = L.sparql("ontop-steward", FUNDS, caller="steward-query", build_id=None,
                     token=L.session("agent", aud=["ontop-steward"]))
    assert agent.json()["error"]["code"] == "steward_session_required"
    plain = L.sparql("ontop-steward-allwalls", FUNDS, caller="steward-query", build_id=None,
                     token=L.session("steward", aud=["steward-query", "ontop-steward-allwalls"]))
    assert plain.json()["error"]["code"] == "all_walls_not_approved"
    not_steward_query = L.sparql("ontop-steward", FUNDS, caller="query-api", build_id=None, token=L.session("steward"))
    assert not_steward_query.json()["error"]["code"] == "caller_not_allowed"
