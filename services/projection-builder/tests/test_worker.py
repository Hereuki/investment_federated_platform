"""The queue worker protocol with stand-ins (api/projection-builder.md, 4 to 9).

Test plan ids: BLD-20 (audit fails, opa says no: no build), BLD-21 (extraction flag), and the
contract cases 11, 12, 13, 14, 15, 18, 19, 19a, 20, 21, 22, 23, 24, 25, 28, 29, 40 at unit level.
"""

from __future__ import annotations

import datetime
import json
import os
import stat

import httpx

import pytest

from ifp_common.templates import bind

from app import files, graph
from app.clients import Refused, Unavailable
from app.worker import BuildFailed, extract
from conftest import run
from fakes import (BUILD_ID, FakeAudit, FakeCatalog, FakeDb, FakeEmbedding, FakeGraphSlots, FakeLockDb, FakeOpa,
                   FakeRegistry, FakeSessions, Journal, claim, ready, worker)


def handle(w, c=None):
    run(w.handle(c or claim()))
    return w.journal


def audit_events(journal):
    return [(e[1], e[2], e[3]) for e in journal if e[0] == "audit"]


# ------------------------------------------------------------------ the happy path


def test_happy_path_order_and_files(settings, gen):
    w = ready(settings, gen)
    j = handle(w)
    names = j.names()
    # policy, then build.started, before any row is read
    assert names.index("opa.build") < j.index_of("audit") < names.index("db.select")
    assert ("audit", "build.started", "ok", None) in j
    order = ["db.create_schema", "db.select", "embedding.embed", "db.write", "db.lock", "registry.reserve_slot",
             "db.export_rows", "registry.membership", "graph.status", "db.structural", "session.open", "graph.run",
             "session.close", "registry.publish"]
    positions = [names.index(n) for n in order]
    assert positions == sorted(positions)
    assert ("audit", "build.published", "ok", None) in j
    assert ("catalog.lineage", "START") in j and ("catalog.lineage", "COMPLETE") in j
    # the files: whole, mode 0440, the registry's generation (case 21)
    doc = graph.read_assignment(settings, 1)
    assert doc["state"] == "assigned" and doc["generation"] == 5 and doc["build_id"] == BUILD_ID
    assert doc["engine"] == "neo4j" and "db" not in doc and len(doc["neo4j"]["password"]) == 43
    path = os.path.join(settings.slots_dir, "neo4j-slot-01", "assignment.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o440
    assert not os.path.exists(path + ".tmp")
    creds = files.read_credentials(settings, BUILD_ID)
    assert creds["slot_no"] == 1 and creds["db"]["user"] == "r_" + BUILD_ID[2:]
    assert creds["db"]["schema"] == BUILD_ID and creds["db"]["password"] == w.db.password
    assert creds["db"]["password"] != doc["neo4j"]["password"]
    assert stat.S_IMODE(os.stat(os.path.join(settings.build_creds_dir, BUILD_ID + ".json")).st_mode) == 0o440


def test_manifest_of_the_happy_path(settings, gen):
    w = ready(settings, gen)
    handle(w)
    manifest = w.registry.published
    written = w.db.written
    assert manifest == written.manifest
    assert manifest["items_outside_view"] == 117 and manifest["synthetic"] is True
    assert manifest["publish_tests"]["mode"] == "full" and manifest["publish_tests"]["failed"] == 0
    # S1 to S6 on staging, S1n to S8n through the slot, and the risk questions for eu / m001
    risk_m001 = [q for q in gen.tests["risk"]["questions"] if "m001" in q["scopes"] and "eu" in q["cells"]]
    assert risk_m001 and manifest["publish_tests"]["passed"] == 6 + len(graph.NEO4J_TESTS) + len(risk_m001)
    assert manifest["time_pair"] == {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z"}
    assert manifest["embedding_model"] == "BAAI/bge-small-en-v1.5" and manifest["embedding_dimensions"] == 384
    assert manifest["walls"] == ["M-EU-001"] and manifest["region"] == "EU" and manifest["kind"] == "standing"
    assert written.identity["manifest_sha256"] == written.manifest_sha256
    assert manifest["row_counts"]["n_holding"] == 1 and manifest["row_counts"]["chunk"] == len(written.chunks)
    for key in ("spec_version", "contract_version", "ontology_version", "mapping_version", "policy_version",
                "release", "sources", "sources_left_out", "data_cutoff", "built_at"):
        assert key in manifest


# ------------------------------------------------------------------ BLD-20: no build without audit or policy


def test_bld_20_audit_down_no_row_is_read_until_it_is_back(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j, audit=FakeAudit(j, down=2))
    handle(w)
    names = j.names()
    first_started = names.index("audit")
    # it waited twice (the request stays claimed; no refusal, no failure), then went on
    assert names.count("sleep") >= 2 and "registry.refuse" not in names and "registry.fail" not in names
    assert names.index("db.select") > first_started
    assert j[first_started][1] == "build.started"


def test_bld_20_audit_never_back_nothing_is_built(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, audit=FakeAudit(j, down=10 ** 6))

    async def stop_after(seconds, counter=[0]):
        counter[0] += 1
        if counter[0] > 5:
            w.stopping = True

    w.sleep = stop_after
    from app.worker import Stopping

    with pytest.raises(Stopping):
        run(w.handle(claim()))
    assert "db.create_schema" not in j.names() and "db.select" not in j.names()


@pytest.mark.parametrize("code", ["queue_cap_reached", "no_free_slot", "time_pair_not_allowed"])
def test_bld_20_policy_says_no(settings, gen, code):
    j = Journal()
    w = worker(settings, gen, j, opa=FakeOpa(j, allow=False, deny=[code]))
    handle(w)
    assert ("registry.refuse", code) in j
    assert ("audit", "build.failed", "refused", code) in j
    assert not any(n.startswith("db.") for n in j.names())
    assert ("audit", "build.started", "ok", None) not in j


def test_policy_without_answer_is_policy_denied_and_input_is_exact(settings, gen):
    j = Journal()
    opa = FakeOpa(j, allow=False, deny=[])
    w = worker(settings, gen, j, opa=opa)
    handle(w)
    assert ("registry.refuse", "policy_denied") in j
    given = opa.inputs[0]
    assert set(given) == {"cell", "region", "caller", "request", "spec", "state"}
    assert given["caller"] == "projection-builder" and given["spec"] == {"row_cap": 20000}
    assert set(given["request"]) == {"request_id", "kind", "projection", "wall_scope", "time_mode", "as_of",
                                     "known_at", "requested_by"}
    assert given["state"] == {"free_slots": 10, "requested_today": 0}


def test_policy_unreachable_waits_request_stays_claimed(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j, opa=FakeOpa(j, down=3))
    handle(w)
    names = j.names()
    assert names.count("opa.build") == 4 and "registry.refuse" not in names
    assert "registry.publish" in names


# ------------------------------------------------------------------ failures and their clean-up


def cleanup_order(j):
    names = j.names()
    return [n for n in names if n in ("registry.fail", "registry.release", "db.drop", "registry.retire")]


# ------------------------------------------------------------------ section 7: the question tests (BLD-40)


def question_calls(w) -> list[tuple]:
    return [(t, deny, timeout) for t, deny, timeout in w.graph.denies if not t.startswith("_platform/")]


def test_bld_40_every_question_runs_through_the_slot_and_the_build_is_published(settings, gen):
    w = ready(settings, gen)
    handle(w)
    assert "registry.publish" in w.journal.names()
    asked = question_calls(w)
    expected = w.question_tests(w.context(claim()))
    assert len(asked) == len(expected) > 0
    assert all(t.startswith("risk/") and deny is None and timeout == 20 for t, deny, timeout in asked)  # look-ups


def test_case_11_a_question_whose_answer_is_wrong_fails_the_publish_with_its_id(settings, gen, capsys):
    j = Journal()
    w = ready(settings, gen, journal=j)
    entry = next(e for e in w.question_tests(w.context(claim())) if e["expect"].get("fact_count"))
    operation = entry["expect"]["operation"]
    key = ("risk/" + operation, json.dumps(bind(gen.templates[("risk", operation)], entry["expect"]["parameters"]),
                                           sort_keys=True))
    status, body = w.graph.questions[key]
    w.graph.questions[key] = (status, dict(body, rows=body["rows"][:-1]))   # one row short of fact_count
    handle(w)
    assert ("registry.fail", "publish_test_failed", "test") in j and "registry.publish" not in j.names()
    assert cleanup_order(j)[-4:] == ["registry.fail", "registry.release", "db.drop", "registry.retire"]
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    failed = [e["detail"]["failed"] for e in logged if e["event"] == "question_tests_failed"]
    assert failed and entry["id"] in failed[0]
    event = [e for e in w.audit.events if e[0] == "build.failed"][0][1]
    assert event["fields"]["publish_tests_failed"] >= 1
    assert "0.42" not in json.dumps(event) and "FAC-" not in json.dumps(event)   # a count, never a value


@pytest.mark.parametrize("status,code", [(404, "template_not_found"), (413, "algorithm_too_large"),
                                         (409, "operation_budget_spent"), (504, "query_timeout"),
                                         (502, "neo4j_error"), (403, "slot_assignment_mismatch")])
def test_bld_40_a_refused_question_fails_the_publish(settings, gen, status, code):
    j = Journal()
    w = ready(settings, gen, journal=j)
    key = next(iter(w.graph.questions))
    w.graph.questions[key] = (status, {"error": {"code": code, "message": "x", "audit_ref": None}})
    handle(w)
    assert ("registry.fail", "publish_test_failed", "test") in j and "registry.publish" not in j.names()


def test_bld_40_a_slot_that_stops_answering_is_tried_again_then_dependency_unavailable(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j)
    for key in w.graph.questions:
        w.graph.questions[key] = (503, {"error": {"code": "slot_not_ready", "message": "x", "audit_ref": None}})
    handle(w)
    assert j.names().count("session.open") == 3
    assert ("registry.fail", "dependency_unavailable", "test") in j


def test_bld_40_a_marker_anywhere_in_the_raw_answer_fails(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j)
    entry = next(e for e in w.question_tests(w.context(claim())) if e["expect"].get("must_not_contain"))
    marker = entry["expect"]["must_not_contain"][0]
    for key, (status, body) in list(w.graph.questions.items()):
        if key[0] == "risk/" + entry["expect"]["operation"]:
            w.graph.questions[key] = (status, dict(body, note=marker))   # outside the rows: the raw text
    handle(w)
    assert ("registry.fail", "publish_test_failed", "test") in j


def test_bld_40_traversals_and_algorithms_send_an_empty_deny_list_and_the_graph_budget(settings, gen):
    from app import store

    class Slot:
        def __init__(self):
            self.calls = []

        async def run(self, slot_no, token, template_id, parameters, build_id, timeout, deny=None):
            self.calls.append((template_id, deny, timeout))
            return httpx.Response(200, json={"columns": [], "rows": []})

    w = worker(settings, gen)
    w.graph = Slot()
    research = [(op, t) for (c, op), t in gen.templates.items() if c == "research"]
    kinds = {t["kind"] for _, t in research}
    assert {"traversal", "algorithm"} <= kinds
    tests = []
    for op, t in research:
        params = {p["name"]: "ISS-GL-0001" for p in t.get("parameters", []) if p.get("encoder") == "entity"}
        if all(p["name"] in params or not p.get("required", True) for p in t.get("parameters", [])):
            tests.append({"id": f"t-{op}", "expect": {"operation": op, "parameters": params, "facts": []}})
    moment = datetime.datetime(2026, 12, 21, tzinfo=datetime.timezone.utc)
    ctx = store.Ctx(build_id=BUILD_ID, request_id="req_" + "0" * 32, projection="research", wall_scope="eu-public",
                    walls=[], region="EU", kind="standing", time_mode="latest", as_of=datetime.date(2026, 12, 18),
                    known_at=moment, cutoff=moment)
    failed = run(w.question_failures(ctx, 1, "token", tests))
    assert failed == []
    for template_id, deny, timeout in w.graph.calls:
        kind = gen.templates[tuple(template_id.split("/"))]["kind"]
        assert (deny, timeout) == (([], 20) if kind in ("traversal", "algorithm") else (None, 20)), template_id
    assert {gen.templates[tuple(t.split("/"))]["kind"] for t, _, _ in w.graph.calls} >= {"traversal", "algorithm"}


# ------------------------------------------------------------------ BLD-40: the cell's algorithm lock (owner, 2026-12-26)


class LockSlot:
    """A slot that journals each run and answers 200 with ended_confirmed true (or `answer`)."""

    def __init__(self, journal, answer=None):
        self.journal = journal
        self.answer = answer

    async def run(self, slot_no, token, template_id, parameters, build_id, timeout, deny=None):
        self.journal.append(("slot.run", template_id, timeout))
        if self.answer is not None:
            return self.answer() if callable(self.answer) else self.answer
        return httpx.Response(200, json={"columns": [], "rows": [], "ended_confirmed": True})


def _research(gen, kind):
    for (contract, operation), template in sorted(gen.templates.items()):
        if contract == "research" and template["kind"] == kind:
            params = {p["name"]: "ISS-GL-0001" for p in template.get("parameters", []) if p.get("encoder") == "entity"}
            if all(p["name"] in params or not p.get("required", True) for p in template.get("parameters", [])):
                return [{"id": f"t-{operation}", "expect": {"operation": operation, "parameters": params, "facts": []}}]
    raise AssertionError(f"no research {kind} template without other parameters")


def _research_ctx():
    from app import store

    moment = datetime.datetime(2026, 12, 21, tzinfo=datetime.timezone.utc)
    return store.Ctx(build_id=BUILD_ID, request_id="req_" + "0" * 32, projection="research", wall_scope="eu-public",
                     walls=[], region="EU", kind="standing", time_mode="latest", as_of=datetime.date(2026, 12, 18),
                     known_at=moment, cutoff=moment)


def test_bld_40_rows_are_cut_to_the_template_limit_before_they_are_judged(settings, gen):
    """The branch 54 gate (research-q22 on the demo data): a compiled query reads limit + 1 rows to see
    a cut; the test judges the `limit` rows a person is given, as the query API cuts them (5.1)."""
    template = gen.templates[("research", "issuer_similar_by_embedding")]
    limit = int(template["result"]["limit"])
    columns = ["node", "similar", "score"]
    rows = [["ISS-GL-0001", "ISS-GL-0002", 990], ["ISS-GL-0001", "ISS-GL-0005", 980]]
    rows += [["ISS-GL-0001", f"ISS-GL-{n:04d}", 900 - n] for n in range(10, 10 + limit - 1)]   # limit + 1 rows
    assert len(rows) == limit + 1
    entry = {"id": "q-cut", "expect": {"operation": "issuer_similar_by_embedding", "parameters": {"node": "ISS-GL-0001"},
                                       "facts": [{"values": {"node": "ISS-GL-0001", "similar": "ISS-GL-0002"}},
                                                 {"values": {"node": "ISS-GL-0001", "similar": "ISS-GL-0005"}}],
                                       "fact_count": limit}}
    j = Journal()
    w = worker(settings, gen, journal=j)
    w.graph = LockSlot(j, answer=lambda: httpx.Response(200, json={"columns": columns, "rows": rows,
                                                                     "ended_confirmed": True}))
    assert run(w.question_failures(_research_ctx(), 1, "token", [entry], reader_password="pw")) == []
    short = dict(entry, expect=dict(entry["expect"], fact_count=limit + 1))   # the extra row is never judged
    assert run(w.question_failures(_research_ctx(), 1, "token", [short], reader_password="pw")) == ["q-cut"]


def test_bld_40_an_algorithm_question_holds_the_cell_lock_from_before_the_call_until_the_confirmed_end(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j)
    w.graph = LockSlot(j)
    assert run(w.question_failures(_research_ctx(), 1, "token", _research(gen, "algorithm"), reader_password="pw")) == []
    names = [e[0] for e in j if e[0].startswith(("lock.", "slot."))]
    assert names == ["lock.connect", "lock.try", "slot.run", "lock.end"], names
    assert ("lock.connect", "r_" + BUILD_ID[2:]) in j            # the build's own reader, no new grant
    assert ("lock.try", "ifp.algorithm.eu") in j                  # the key of api/query-api.md 4.4
    assert ("lock.end", True) in j and not [e for e in j if e[0] == "lock.sleep"]


def test_bld_40_a_busy_lock_is_waited_for_then_taken(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j, lockdb=FakeLockDb(j, busy_polls=3))
    w.graph = LockSlot(j)
    assert run(w.question_failures(_research_ctx(), 1, "token", _research(gen, "algorithm"), reader_password="pw")) == []
    names = [e[0] for e in j if e[0].startswith(("lock.", "slot."))]
    assert names == ["lock.connect", "lock.try", "lock.sleep", "lock.try", "lock.sleep", "lock.try", "lock.sleep",
                     "lock.try", "slot.run", "lock.end"], names


def test_bld_40_a_lock_busy_beyond_the_bound_is_unavailable_and_the_build_is_never_published_without_it(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j, lockdb=FakeLockDb(j, busy_polls=None))
    w.graph = LockSlot(j)
    with pytest.raises(Unavailable) as caught:
        run(w.question_failures(_research_ctx(), 1, "token", _research(gen, "algorithm"), reader_password="pw"))
    assert caught.value.callee == "algorithm_lock"
    assert "slot.run" not in j.names()                            # the algorithm never ran
    assert j[-1] == ("lock.end", False)                            # the transaction was ended
    waited = sum(e[1] for e in j if e[0] == "lock.sleep")
    assert 39 <= waited <= 40                                      # graph_budget_seconds + 5 + 10 + 5
    # the test phase is tried again and then fails dependency_unavailable (run_tests, as for a slot
    # that stops answering: test_bld_40_a_slot_that_stops_answering_...)


def test_bld_40_look_ups_and_traversals_take_no_lock(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j)
    w.graph = LockSlot(j)
    tests = _research(gen, "graph") + _research(gen, "traversal")
    assert run(w.question_failures(_research_ctx(), 1, "token", tests, reader_password="pw")) == []
    assert j.names().count("slot.run") == 2 and not [e for e in j if e[0].startswith("lock.")]


def test_bld_40_without_an_answer_the_lock_is_kept_until_the_slot_limits_have_passed(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j)

    def broken():
        raise Unavailable("neo4j-slot-01")

    w.graph = LockSlot(j, answer=broken)
    with pytest.raises(Unavailable):
        run(w.question_failures(_research_ctx(), 1, "token", _research(gen, "algorithm"), reader_password="pw"))
    names = [e[0] for e in j if e[0].startswith(("lock.", "slot."))]
    assert names == ["lock.connect", "lock.try", "slot.run", "lock.sleep", "lock.end"], names
    assert [e[1] for e in j if e[0] == "lock.sleep"] == [20 + 5 + 10 + 5]


def test_bld_40_a_200_that_does_not_confirm_the_end_keeps_the_lock_until_the_slot_limits(settings, gen):
    j = Journal()
    w = worker(settings, gen, journal=j)
    w.graph = LockSlot(j, answer=httpx.Response(200, json={"columns": [], "rows": []}))
    run(w.question_failures(_research_ctx(), 1, "token", _research(gen, "algorithm"), reader_password="pw"))
    assert [e[1] for e in j if e[0] == "lock.sleep"] == [40] and j.names()[-1] == "lock.end"


def test_record_db_down_after_schema_retried(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j, db=FakeDb(j, select_down=1))
    handle(w)
    names = j.names()
    assert names.count("db.create_schema") == 2 and "registry.publish" in names


def test_case_20_slot_assignment_invalid(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, graph_slots=FakeGraphSlots(j, settings, state="assignment_invalid"))
    handle(w)
    assert ("registry.fail", "slot_load_failed", "publish") in j
    assert ("registry.release", 1) in j
    assert graph.read_assignment(settings, 1) == {"version": 2, "engine": "neo4j", "generation": 99, "slot_no": 1,
                                                  "state": "idle"}
    assert "registry.publish" not in j.names()


def test_no_free_slot(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, registry=FakeRegistry(j, reserve=Refused("registry-api", 409, "no_free_slot")))
    handle(w)
    assert ("registry.fail", "no_free_slot", "publish") in j


def test_structural_failure_is_publish_test_failed(settings, gen):
    j = Journal()
    w = ready(settings, gen, journal=j, db=FakeDb(j, structural=["S1"]))
    handle(w)
    assert ("registry.fail", "publish_test_failed", "test") in j


def test_session_down_at_test_time_tried_again_then_dependency_unavailable(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, sessions=FakeSessions(j, down=100))
    handle(w)
    assert j.names().count("session.open") == 3
    assert ("registry.fail", "dependency_unavailable", "test") in j


# ------------------------------------------------------------------ resume, retire, refresh, reconcile


def test_case_24_resumed_claim_drops_the_half_made_schema(settings, gen):
    j = Journal()
    db = FakeDb(j)
    db.schemas.add(BUILD_ID)
    w = ready(settings, gen, claim(resumed=True), journal=j, db=db)
    handle(w, claim(resumed=True))
    names = j.names()
    assert names.index("db.drop") < names.index("opa.build")
    assert names.count("registry.publish") == 1


def test_resumed_claim_whose_build_reached_its_tests(settings, gen):
    j = Journal()
    reg = FakeRegistry(j, builds={BUILD_ID: {"build_id": BUILD_ID, "status": "testing", "slot_no": 4}})
    w = worker(settings, gen, j, registry=reg)
    handle(w, claim(resumed=True))
    assert ("registry.fail", "internal_error", "test") in j
    assert ("registry.release", 4) in j
    assert ("registry.request_build", "repair", "risk", "eu-m001") in j
    assert "opa.build" not in j.names()


def test_retire_round_reasons(settings, gen):
    j = Journal()
    due = [{"build_id": "b_" + "1" * 32, "status": "failed", "slot_no": None, "projection": "risk", "wall_scope": "eu-m001"},
           {"build_id": "b_" + "2" * 32, "status": "previous", "slot_no": None, "projection": "risk", "wall_scope": "eu-m001"},
           {"build_id": "b_" + "3" * 32, "status": "live", "kind": "requested", "slot_no": 9, "projection": "risk",
            "wall_scope": "eu-m001"}]
    w = worker(settings, gen, j, registry=FakeRegistry(j, due=due))
    files.write_credentials(settings, "b_" + "3" * 32, 9, "x" * 43)
    run(w.housekeeping())
    reasons = [e[1]["fields"]["reason"] for e in w.audit.events if e[0] == "build.retired"]
    assert reasons == ["failed", "replaced", "expired"]
    assert ("registry.release", 9) in j
    assert files.read_credentials(settings, "b_" + "3" * 32) is None
    assert graph.read_assignment(settings, 9)["state"] == "idle"


def test_case_22_replaced_slot_is_emptied_after_the_grace_period(settings, gen):
    j = Journal()
    reg = FakeRegistry(j)
    reg.replaced = {"build_id": "b_" + "9" * 32, "slot_no": 5}
    w = ready(settings, gen, journal=j, registry=reg)
    handle(w)
    assert 5 in w.drains and ("registry.release", 5) not in j
    w.drains[5] = 0  # the grace period has passed
    run(w.housekeeping())
    assert ("registry.release", 5) in j
    assert graph.read_assignment(settings, 5)["state"] == "idle"


def live(build_id, published, cutoff="2026-12-21T08:00:00Z"):
    return {"build_id": build_id, "status": "live", "kind": "standing", "projection": "risk", "wall_scope": "eu-m001",
            "published_at": published, "cutoff": cutoff, "region": "EU", "walls": ["M-EU-001"]}


def test_case_28_refresh_age(settings, gen):
    j = Journal()
    reg = FakeRegistry(j, builds={"b_" + "4" * 32: live("b_" + "4" * 32, "2026-12-17T19:00:00Z")})  # 85.7 h old
    w = worker(settings, gen, j, registry=reg)
    asked = run(w.refresh())
    assert ("risk", "eu-m001", "age") in asked
    body = [b for b in reg.requests if b["wall_scope"] == "eu-m001"][0]
    assert body["only_if_no_live_build"] is True and body["rebuild_if_older_than_seconds"] == 84 * 3600
    assert body["requested_by"] == "service:projection-builder" and body["kind"] == "standing"


def test_case_28_a_young_build_is_left_alone(settings, gen):
    j = Journal()
    reg = FakeRegistry(j, builds={"b_" + "4" * 32: live("b_" + "4" * 32, "2026-12-21T07:40:00Z",
                                                       cutoff="2026-12-21T08:30:00Z")})
    w = worker(settings, gen, j, registry=reg)
    assert ("risk", "eu-m001", "age") not in run(w.refresh())
    assert not [b for b in reg.requests if b["wall_scope"] == "eu-m001"]


def test_case_29_refresh_new_data(settings, gen):
    j = Journal()
    reg = FakeRegistry(j, builds={"b_" + "4" * 32: live("b_" + "4" * 32, "2026-12-21T07:40:00Z",
                                                       cutoff="2026-12-21T07:40:00Z")})
    w = worker(settings, gen, j, registry=reg, catalog=FakeCatalog(j, loaded="2026-12-21T08:13:02Z"))
    asked = run(w.refresh())
    assert ("risk", "eu-m001", "new_data") in asked
    body = [b for b in reg.requests if b["wall_scope"] == "eu-m001"][0]
    assert body["only_if_no_live_build"] is False


def test_refresh_leaves_a_pair_that_was_never_built_to_first_builds(settings, gen):
    j = Journal()
    w = worker(settings, gen, j)
    assert run(w.refresh()) == []


def test_case_25_reconcile(settings, gen):
    j = Journal()
    db = FakeDb(j)
    orphan, kept = "b_" + "5" * 32, "b_" + "6" * 32
    db.schemas.update({orphan, kept})
    reg = FakeRegistry(j, builds={kept: live(kept, "2026-12-21T07:40:00Z")},
                       slots=[{"slot_no": 1, "state": "assigned", "build_id": kept, "generation": 4},
                              {"slot_no": 2, "state": "idle", "build_id": None, "generation": 8}])
    files.write_credentials(settings, kept, 1, "k" * 43)
    files.write_credentials(settings, "b_" + "7" * 32, 2, "s" * 43)  # a stray file
    graph.write_assignment(settings, graph.assignment(
        slot_no=1, generation=4, build_id=kept, projection="risk", contract="risk", wall_scope="eu-m001",
        region="EU", time_pair={"as_of": "2026-12-18", "known_at": "2026-12-21T07:40:00Z"},
        manifest_sha256="0" * 64, password="n" * 43))                  # what slot 1 serves: kept as it is
    graph.write_assignment(settings, graph.assignment(
        slot_no=2, generation=7, build_id=kept, projection="risk", contract="risk", wall_scope="eu-m001",
        region="EU", time_pair={"as_of": "2026-12-18", "known_at": "2026-12-21T07:40:00Z"},
        manifest_sha256="0" * 64, password="n" * 43))                  # stale: slot 2 is idle at generation 8
    w = worker(settings, gen, j, db=db, registry=reg)
    done = run(w.reconcile())
    assert done["dropped"] == [orphan] and done["credentials_removed"] == ["b_" + "7" * 32]
    assert done["slots_idled"] == [2]
    assert graph.read_assignment(settings, 1)["build_id"] == kept
    assert graph.read_assignment(settings, 2) == {"version": 2, "engine": "neo4j", "generation": 8, "slot_no": 2,
                                                  "state": "idle"}
    assert any(e[0] == "build.retired" and e[1]["fields"]["reason"] == "orphan" for e in w.audit.events)


def test_reconcile_unservable_live_build_is_idled_and_rebuilt(settings, gen):
    j = Journal()
    kept = "b_" + "6" * 32
    reg = FakeRegistry(j, builds={kept: live(kept, "2026-12-21T07:40:00Z")},
                       slots=[{"slot_no": 1, "state": "assigned", "build_id": kept, "generation": 4}])
    w = worker(settings, gen, j, registry=reg)
    done = run(w.reconcile())
    assert done["slots_idled"] == [1]
    assert ("registry.request_build", "repair", "risk", "eu-m001") in j


# ------------------------------------------------------------------ requested builds (structural only)


def test_requested_build_is_structural_and_leaves_out_sources(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, catalog=FakeCatalog(j, availability={"reference.funds": False}))
    handle(w, claim(kind="requested", time_mode="fixed", as_of="2026-06-30", known_at="2026-07-15T23:59:59Z"))
    manifest = w.registry.published
    assert manifest["publish_tests"] == {"mode": "structural", "passed": 6 + len(graph.NEO4J_TESTS), "failed": 0}
    assert question_calls(w) == []                                   # no question test for an earlier date
    assert manifest["sources_left_out"] == ["reference.funds"]
    assert manifest["time_pair"] == {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    opened = [e for e in j if e[0] == "session.open"][0]
    assert json.loads(opened[3]) == {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}


# ------------------------------------------------------------------ BLD-21: extraction


class Gateway:
    def __init__(self):
        self.calls = []

    def local_route(self, projection, data):
        self.calls.append(projection)


def test_bld_21_extraction_on_calls_the_local_route(gen):
    plan = dict(gen.plans["risk"], extraction={"enabled": True})
    gateway = Gateway()
    assert extract(plan, None, gateway) is True and gateway.calls == ["risk"]
    with pytest.raises(BuildFailed):
        extract(plan, None, None)


def test_bld_21_shipped_plans_skip_extraction(gen):
    gateway = Gateway()
    for plan in gen.plans.values():
        assert plan["extraction"]["enabled"] is False
        assert extract(plan, None, gateway) is False
    assert gateway.calls == []


# ------------------------------------------------------------------ case 40: image and logs


def test_case_40_image_holds_only_test_forms():
    names = sorted(os.listdir("/app/generated/questions"))
    assert names == [f"{a}.tests.json" for a in ("client", "ops", "research", "risk", "trading")]


def test_case_40_logs_hold_no_expected_value(settings, gen, capsys):
    j = Journal()
    w = ready(settings, gen, journal=j)               # the slot returns the real expected values...
    for key, (status, body) in list(w.graph.questions.items()):
        if body["rows"]:
            w.graph.questions[key] = (status, dict(body, rows=body["rows"][:-1]))   # ...one row short
    handle(w)
    out = capsys.readouterr().out
    assert "publish_test_failed" in out and "question_tests_failed" in out
    for value in ("0.42", "FAC-VALUE", "710001.11", "WALLMARK", "Stand-in World Index", w.db.password):
        assert value not in out


# ------------------------------------------------------------------ the loop survives a defect


def test_a_defect_in_one_request_does_not_end_the_loop(settings, gen, capsys):
    j = Journal()
    reg = FakeRegistry(j, claims=[claim()])
    w = worker(settings, gen, j, registry=reg)

    async def broken(*args, **kw):
        raise TypeError("a defect")

    w.catalog.lineage = broken
    sleeps = []

    async def counting_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 3:
            w.stopping = True

    w.sleep = counting_sleep
    run(w.run())
    assert j.names().count("registry.claim") >= 2       # it claimed again after the defect
    assert '"event": "worker_defect"' in capsys.readouterr().out


def test_registry_away_is_waited_for_with_back_off(settings, gen):
    j = Journal()
    reg = FakeRegistry(j)

    async def away():
        raise Unavailable("registry-api")

    reg.claim = away
    reg.due_for_retire = away
    w = worker(settings, gen, j, registry=reg)
    sleeps = []

    async def counting_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 6:
            w.stopping = True

    w.sleep = counting_sleep
    run(w.run())
    assert sleeps[:6] == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]
