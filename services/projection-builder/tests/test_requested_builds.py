"""Builds on request for an earlier time pair (branch 27; api/projection-builder.md 5 and 10; fix
E4 of docs/design/reviews.md): the parts a unit test can hold. BLD-18 and BLD-19 in small; the
cut-off rule of fix E4 (the requested known-at bounds what a build may see for the sources that
state when a row became available; the others are left out and named; the build's start only
records when the data was read); structural tests only; contract cases 23 and 32.

BLD-18 and BLD-19 on the real queue, registry, policy engine and slots: l2/tests/test_l3.py,
step 6 of checks/l2.sh (written, not run in branch 27: integration).
"""

from __future__ import annotations

import copy
import datetime

import pytest

from app import files, graph, store
from app.cli import _expire
from app.clients import Refused
from conftest import run
from fakes import BUILD_ID, FakeCatalog, FakeDb, FakeOpa, FakeRegistry, Journal, claim, ready, worker

UTC = datetime.timezone.utc
START = datetime.datetime(2026, 12, 23, 9, 0, 0, tzinfo=UTC)
FIXED = {"kind": "requested", "time_mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
         "free_slots": 2}


class CapturingDb(FakeDb):
    """FakeDb that keeps the build context the selection was made with."""

    def select(self, settings, plan, ctx, **kw):
        self.ctx = copy.deepcopy(ctx)
        return super().select(settings, plan, ctx, **kw)


def handle(w, c):
    run(w.handle(c))
    return w.journal


# ------------------------------------------------------------------ fix E4: the cut-off rule


def test_e4_a_requested_build_sees_rows_known_by_the_requested_known_at_and_records_its_start(settings, gen):
    from ifp_common import clock

    j = Journal()
    db = CapturingDb(j)
    w = ready(settings, gen, claim(**FIXED), journal=j, db=db,
              catalog=FakeCatalog(j, availability={"reference.funds": False}))
    clock.freeze(START)  # after the stand-ins, which freeze their own moment
    handle(w, claim(**FIXED))
    ctx = db.ctx
    assert ctx.time_mode == "fixed" and ctx.as_of == datetime.date(2026, 6, 30)
    assert ctx.known_at == datetime.datetime(2026, 7, 15, 23, 59, 59, tzinfo=UTC)   # the bound of every read
    assert ctx.cutoff == START                                                     # when the data was read
    assert "reference.funds" not in ctx.sources                                    # left out, not read
    assert set(ctx.sources) | {"reference.funds"} == set(gen.plans["risk"]["sources"])
    manifest = w.registry.published
    assert manifest["sources_left_out"] == ["reference.funds"]
    assert manifest["time_pair"] == {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    assert manifest["data_cutoff"] == "2026-12-23T09:00:00Z"


def test_e4_a_standing_build_is_cut_at_its_start_and_reads_every_source(settings, gen):
    from ifp_common import clock

    j = Journal()
    db = CapturingDb(j)
    w = ready(settings, gen, journal=j, db=db, catalog=FakeCatalog(j, availability={"reference.funds": False}))
    clock.freeze(START)
    handle(w, claim())
    assert db.ctx.known_at == db.ctx.cutoff == START
    assert db.ctx.as_of == datetime.date(2026, 12, 18)                             # IFP_DEMO_DATE
    assert sorted(db.ctx.sources) == sorted(gen.plans["risk"]["sources"])
    assert w.registry.published["sources_left_out"] == []


def test_e4_every_read_is_bounded_by_the_requested_known_at_and_never_by_the_cutoff():
    """The three statements of step 1: a row is seen when it was known by :known_at and stored
    by :cutoff; :cutoff never stands where :known_at must (it would widen what an earlier
    build may see)."""
    for name in ("_PIT", "_OVERLAP", "_SERIES"):
        text = getattr(store, name)
        assert "known_at <= %(known_at)s" in text, name
        assert "recorded_at <= %(cutoff)s" in text, name
        assert "known_at <= %(cutoff)s" not in text.replace("recorded_at <= %(cutoff)s", ""), name
        assert "source = ANY(%(sources)s)" in text, name


class _Cursor:
    def __init__(self, calls):
        self.calls = calls
        self.description = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self.calls.append(params)

    def fetchall(self):
        return []

    def fetchone(self):
        return (0,)


class _Connection:
    def __init__(self):
        self.calls = []
        self.isolation_level = None
        self.read_only = None

    def transaction(self):
        return _Cursor(self.calls)

    def cursor(self):
        return _Cursor(self.calls)

    def close(self):
        pass


def test_e4_the_selection_passes_the_requested_known_at_and_the_start_to_every_statement(settings, gen, monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(store, "connect_record", lambda s: connection)
    ctx = store.Ctx(build_id=BUILD_ID, request_id="req_" + "1" * 32, projection="risk", wall_scope="eu-m001",
                    walls=["M-EU-001"], region="EU", kind="requested", time_mode="fixed",
                    as_of=datetime.date(2026, 6, 30), known_at=datetime.datetime(2026, 6, 30, 23, 59, 59, tzinfo=UTC),
                    cutoff=START, sources=["reference.fund_holdings"])
    store.select(settings, gen.plans["risk"], ctx)
    reads = [p for p in connection.calls if isinstance(p, dict)]
    assert reads and all(p["known_at"] == ctx.known_at and p["cutoff"] == START and p["as_of"] == ctx.as_of
                         and p["sources"] == ["reference.fund_holdings"] for p in reads)
    counted = connection.calls[-1]                                   # ctl.count_outside_scope
    assert counted[2:] == (ctx.as_of, ctx.known_at, START)


# ------------------------------------------------------------------ BLD-18, BLD-19 in small


def test_bld_18_a_requested_build_runs_structural_tests_only_and_goes_live_with_an_expiry(settings, gen):
    j = Journal()
    w = ready(settings, gen, claim(**FIXED), journal=j)
    handle(w, claim(**FIXED))
    names = j.names()
    assert names.index("db.lock") < names.index("registry.reserve_slot") < names.index("registry.publish")
    assert w.registry.published["publish_tests"] == {"mode": "structural", "passed": 6 + len(graph.NEO4J_TESTS),
                                                     "failed": 0}
    assert "graph.run" in names                                       # S1n to S8n through the slot
    assert "db.structural" in names
    published = [e for e in w.audit.events if e[0] == "build.published"]
    assert published and published[0][1]["fields"]["publish_tests_mode"] == "structural"
    assert published[0][1]["fields"]["sources_left_out"] == []
    assert w.opa.inputs[0]["request"]["kind"] == "requested"
    assert w.opa.inputs[0]["state"] == {"free_slots": 2, "requested_today": 0}


@pytest.mark.parametrize("code", ["no_free_slot", "queue_cap_reached", "time_pair_not_allowed"])
def test_bld_19_the_policy_refuses_a_requested_build_and_nothing_is_made(settings, gen, code):
    j = Journal()
    w = worker(settings, gen, j, opa=FakeOpa(j, allow=False, deny=[code]))
    handle(w, claim(**dict(FIXED, free_slots=1)))
    assert ("registry.refuse", code) in j
    assert not any(n in j.names() for n in ("db.create_schema", "db.select", "registry.reserve_slot"))
    refused = [e for e in w.audit.events if e[0] == "build.failed"]
    assert refused and refused[0][1]["outcome"] == "refused" and refused[0][1]["reason_code"] == code


def test_bld_19_no_slot_at_reserve_time_fails_the_requested_build_and_drops_it(settings, gen):
    j = Journal()
    w = worker(settings, gen, j, registry=FakeRegistry(j, reserve=Refused("registry-api", 409, "no_free_slot")))
    handle(w, claim(**FIXED))
    assert ("registry.fail", "no_free_slot", "publish") in j
    assert ("db.drop", BUILD_ID) in j and "registry.publish" not in j.names()


# ------------------------------------------------------------------ cases 23 and 32: expiry


def test_case_23_an_expired_requested_build_is_emptied_dropped_and_retired(settings, gen):
    j = Journal()
    expired = {"build_id": BUILD_ID, "status": "live", "kind": "requested", "slot_no": 9, "projection": "risk",
               "wall_scope": "eu-m001"}
    w = worker(settings, gen, j, registry=FakeRegistry(j, due=[expired]))
    files.write_credentials(settings, BUILD_ID, 9, "x" * 43)
    run(w.housekeeping())
    names = j.names()
    assert ("registry.release", 9) in j and ("db.drop", BUILD_ID) in j and ("registry.retire", BUILD_ID) in j
    assert names.index("registry.release") < names.index("registry.retire")
    assert files.read_credentials(settings, BUILD_ID) is None
    assert graph.read_assignment(settings, 9)["state"] == "idle"
    retired = [e for e in w.audit.events if e[0] == "build.retired"]
    assert [e[1]["fields"]["reason"] for e in retired] == ["expired"]


def test_case_32_expire_ends_a_requested_build_and_its_slot_is_idle_when_the_command_returns(settings, gen):
    j = Journal()
    expired = {"build_id": BUILD_ID, "status": "live", "kind": "requested", "slot_no": 10, "projection": "risk",
               "wall_scope": "eu-m001"}
    w = worker(settings, gen, j, registry=FakeRegistry(j, due=[expired]))
    assert run(_expire(w, BUILD_ID)) == 0
    names = j.names()
    assert names.index("registry.expire") < names.index("registry.release") < names.index("registry.retire")
    assert graph.read_assignment(settings, 10)["state"] == "idle"


def test_case_32_expire_of_a_build_that_is_not_a_live_requested_build_is_exit_code_1(settings, gen):
    class Refusing(FakeRegistry):
        async def expire(self, build_id):
            self.j.append(("registry.expire", build_id))
            raise Refused("registry-api", 409, "build_state_conflict")

    j = Journal()
    w = worker(settings, gen, j, registry=Refusing(j))
    assert run(_expire(w, BUILD_ID)) == 1
    assert "registry.retire" not in j.names()
