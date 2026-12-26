"""Branch 44 (drawing 07) at level L1: Publish to a Neo4j slot (api/projection-builder.md,
sections 6a and 7; docs/test-plans/projection-builder.md, BLD-26 to BLD-42).

The export as r_<hex> into the slot's export/ folder (sorted CSV, the export plan), the
membership record, the assignment file (tokens.md 6.1), the wait for load step 7, the export
deleted after step 7 or on failure, and S1n to S8n through POST /v1/run with the platform
templates. The supervisor (branch 42) is the stand-in FakeGraphSlots below, answering as
api/neo4j-supervisor.md says. The L2/L3 forms of these cases need the slot image of branch 42
and are expected to fail until integration/phase-h (TESTPLAN.md).
"""

from __future__ import annotations

import csv
import datetime
import decimal
import hashlib
import io
import json
import pathlib
import re

import httpx
import pytest

from app import graph
from app.clients import Refused, Unavailable

from conftest import run
from fakes import BUILD_ID, NOW, FakeDb, FakeRegistry, Journal, claim, ready

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


# ------------------------------------------------------------------ stand-ins


class GraphRegistry(FakeRegistry):
    """The registry with two pools (registry-api, from branch 44)."""

    def __init__(self, journal, **kw):
        super().__init__(journal, **kw)
        self.graph_reserve = {"pool": "neo4j", "slot_no": 1, "slot_identity": "neo4j-slot-01", "generation": 5}
        self.records = []
        self.graph_slot_rows = [{"pool": "neo4j", "slot_no": 1, "state": "assigned"},
                                {"pool": "neo4j", "slot_no": 2, "state": "idle"}]

    async def reserve_slot(self, build_id, pool="ontop"):
        if pool == "ontop":
            return await super().reserve_slot(build_id)
        self.j.append(("registry.reserve_graph_slot", build_id))
        if isinstance(self.graph_reserve, Exception):
            raise self.graph_reserve
        return dict(self.graph_reserve)

    async def membership(self, build_id, entity_ids, sha256):
        self.j.append(("registry.membership", len(entity_ids)))
        self.records.append((list(entity_ids), sha256))
        return {"build_id": build_id, "count": len(entity_ids), "sha256": sha256}

    async def slots(self, pool="ontop"):
        return list(self.graph_slot_rows if pool == "neo4j" else self.slot_rows)

    async def release(self, slot_no, pool="ontop"):
        self.j.append(("registry.release", slot_no, pool))
        return {"pool": pool, "slot_no": slot_no, "generation": 99}

    async def fail(self, build_id, code, step):
        self.j.append(("registry.fail", code, step))
        return {"build": {}, "slot_no": None, "graph_slot_no": None}


def error(status, code):
    return status, {"error": {"code": code, "message": "x", "audit_ref": None}}


class FakeGraphSlots:
    """A Neo4j slot supervisor in slot mode that loads what the builder wrote (checking the
    export manifest's SHA-256) and answers the platform templates honestly; `answers` replaces
    single answers."""

    def __init__(self, journal, settings, *, state="ready", answers=None, others=error(403, "slot_assignment_mismatch")):
        self.j = journal
        self.settings = settings
        self.state = state
        self.answers = dict(answers or {})
        self.others = others
        self.loaded = None

    def _load(self, slot_no, doc):
        """The supervisor's export check (neo4j-supervisor's assignment.check_export): the
        manifest `_manifest.json` hashes to `export.manifest_sha256`, its entries' `name` are
        exactly the other files of export/, and each file hashes to its entry's `sha256`."""
        folder = graph.export_folder(self.settings, slot_no)
        raw = (folder / "_manifest.json").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == doc["export"]["manifest_sha256"]
        manifest = json.loads(raw)
        listed = {f["name"]: f["sha256"] for f in manifest["files"]}
        assert set(listed) == {p.name for p in folder.iterdir() if p.name != "_manifest.json"}
        for name, digest in listed.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
        self.loaded = {"manifest": manifest,
                       "files": {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}}

    async def status(self, slot_no):
        doc = graph.read_assignment(self.settings, slot_no) or {}
        self.j.append(("graph.status", slot_no))
        if doc.get("state") == "assigned" and self.loaded is None:
            self._load(slot_no, doc)
        return {"mode": "slot", "state": self.state, "load_step": 7 if self.state == "ready" else 1,
                "reason": None if self.state == "ready" else "load_failed",
                "generation": doc.get("generation"), "build_id": doc.get("build_id")}

    def _honest(self, template_id, doc):
        if template_id == graph.T_COUNTS:
            rows = [[("label" if e["kind"] == "nodes" else "type"), e.get("label") or e.get("type"), e["rows"]]
                    for e in self.loaded["manifest"]["files"]]
            return 200, {"columns": ["kind", "name", "n"], "rows": rows}
        if template_id in (graph.T_WALLS, graph.T_RESIDENCY):
            return 200, {"columns": ["n"], "rows": [[0]]}
        if template_id == graph.T_BUILD_NODE:
            build = list(csv.reader(io.StringIO(self.loaded["files"]["nodes_Build.csv"])))
            return 200, {"columns": build[0][:4] + ["asOf", "knownAt"], "rows": [build[1]]}
        if template_id == graph.T_WRITE:
            return 200, {"write_refused": True}
        return error(404, "template_not_found")

    async def run(self, slot_no, token, template_id, parameters, build_id, timeout):
        self.j.append(("graph.run", slot_no, template_id))
        doc = graph.read_assignment(self.settings, slot_no) or {}
        if doc.get("state") != "assigned":
            status, body = self.others
        elif build_id != doc.get("build_id"):
            status, body = error(409, "build_identity_mismatch")
        elif template_id in self.answers:
            status, body = self.answers[template_id]
        else:
            status, body = self._honest(template_id, doc)
        return httpx.Response(status, json=body)

    async def send_text(self, slot_no, token, build_id, text):
        self.j.append(("graph.send_text", slot_no))
        status, body = self.answers.get("_text", error(422, "cypher_not_accepted"))
        return httpx.Response(status, json=body)

    async def aclose(self):
        pass


class GraphDb(FakeDb):
    """FakeDb with the export read as the build's reader."""

    def __init__(self, journal, *, export_down=False, change=None, **kw):
        super().__init__(journal, **kw)
        self.export_down = export_down
        self.change = change  # a test hook: changes the rows after the staging checks

    def export_rows(self, settings, tables, ctx, password):
        self.j.append(("db.export_rows", ctx.build_id, password == self.password, tuple(sorted(tables))))
        if self.export_down:
            from app import store

            raise store.DatabaseDown("serving_db")
        data = self.written.data
        out = {}
        for table, columns in tables.items():
            source = data.nodes.get(table) if table.startswith("n_") else data.edges.get(table)
            out[table] = [{c: dict(r, weight=r.get("weight", 1.0)).get(c) for c in columns}
                          for _, r in sorted((source or {}).items())]
        if self.change:
            self.change(out)
        identity = {"build_id": ctx.build_id, "projection": ctx.projection, "wall_scope": ctx.wall_scope,
                    "region": ctx.region, "as_of": ctx.as_of, "known_at": ctx.known_at, "cutoff": ctx.cutoff,
                    "manifest_sha256": "f" * 64}
        return out, identity


@pytest.fixture
def gsettings(env, tmp_path, monkeypatch):
    from app.config import load_settings

    for n in (1, 2):
        (tmp_path / "slots" / f"neo4j-slot-{n:02d}").mkdir(parents=True)
    monkeypatch.setenv("GRAPH_SLOT_URL_TEMPLATE", "http://neo4j-slot-{nn}-eu:8000")
    return load_settings()


def graph_worker(settings, gen, engine, *, c=None, **parts):
    journal = Journal()
    base = c or claim()
    registry = parts.pop("registry", None) or GraphRegistry(journal, claims=[
        dict(base, engine=engine, state=dict(base["state"], engine=engine))])
    registry.j = journal
    slots = parts.pop("graph_slots", None) or FakeGraphSlots(journal, settings)
    slots.j = journal
    db = parts.pop("db", None) or GraphDb(journal)
    db.j = journal
    return ready(settings, gen, base, journal, registry=registry, db=db, graph_slots=slots, **parts)


def publish(w):
    run(w.handle(w.registry.claims.pop(0)))
    return w.journal


# ------------------------------------------------------------------ the export (BLD-26, BLD-27)


def _plan():
    return {
        "projection": "risk", "version": "1.0.0",
        "nodes": [
            {"build_table": "n_holding", "class": "ifp:Holding",
             "columns": [{"name": "quantity", "type": "numeric", "scale": 2},
                         {"name": "weight_pct", "type": "numeric"}]},
            {"build_table": "n_issuer", "class": "ifp:Issuer",
             "columns": [{"name": "name", "type": "text"}, {"name": "listed", "type": "boolean"},
                         {"name": "founded", "type": "date"}]},
        ],
        "edges": [{"build_table": "e_holds_issuer", "from": "n_holding", "to": "n_issuer", "relation": "ifp:holdsIssuer"}],
        "derived_edges": [{"table": "d_similar", "between": "n_issuer"}], "chains": [{"table": "reach_supply"}],
    }


def _tags(walls=("M-EU-001",), residency="EU"):
    return {"walls": list(walls), "residency": residency, "valid_from": datetime.date(2026, 12, 1), "valid_to": None,
            "known_at": NOW, "source": "internal.holdings"}


def _tables():
    return {
        "n_holding": [dict(_tags(), id="HLD-2", quantity=decimal.Decimal("12.50"), weight_pct=decimal.Decimal("4.5")),
                      dict(_tags(), id="HLD-1", quantity=decimal.Decimal("100"), weight_pct=None)],
        "n_issuer": [dict(_tags((), "GLOBAL"), id="ISS-GL-0001", name='Cobalt "Semi", Inc', listed=True,
                          founded=datetime.date(1999, 1, 2))],
        "e_holds_issuer": [dict(_tags(("M-EU-002", "M-EU-001")), src_id="HLD-2", dst_id="ISS-GL-0001", weight=0.5),
                           dict(_tags(), src_id="HLD-1", dst_id="ISS-GL-0001", weight=1)],
    }


IDENTITY = {"build_id": BUILD_ID, "projection": "risk", "wall_scope": "eu-m001", "region": "EU",
            "as_of": datetime.date(2026, 12, 18), "known_at": NOW, "cutoff": NOW, "manifest_sha256": "f" * 64}


def _read(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def test_bld_26_one_sorted_typed_file_per_table_and_the_build_node(settings):
    export = graph.derive_export_plan(_plan())
    manifest = graph.write_export(settings, export, 1, _tables(), IDENTITY)
    folder = graph.export_folder(settings, 1)
    assert sorted(p.name for p in folder.iterdir()) == ["_manifest.json", "nodes_Build.csv", "nodes_Holding.csv",
                                                        "nodes_Issuer.csv", "rels_HOLDS_ISSUER.csv"]
    holding = _read(folder / "nodes_Holding.csv")
    assert holding[0] == ["id:ID", "quantity:long", "weightPct", "walls:string[]", "residency", "validFrom:date",
                          "validTo:date", "knownAt:datetime", "source"]
    assert [row[0] for row in holding[1:]] == ["HLD-1", "HLD-2"]                     # sorted by id
    assert holding[1][1:3] == ["10000", ""] and holding[2][1:3] == ["1250", "4.5"]  # scale 2; no scale: exact text
    assert holding[1][3:] == ["M-EU-001", "EU", "2026-12-01", "", "2026-12-21T08:40:11Z", "internal.holdings"]
    issuer = _read(folder / "nodes_Issuer.csv")
    assert issuer[0][:4] == ["id:ID", "name", "listed:boolean", "founded:date"]
    assert issuer[1][:5] == ["ISS-GL-0001", 'Cobalt "Semi", Inc', "true", "1999-01-02", ""]
    rels = _read(folder / "rels_HOLDS_ISSUER.csv")
    assert rels[0][:3] == [":START_ID", ":END_ID", "weight:double"]
    assert [r[:3] for r in rels[1:]] == [["HLD-1", "ISS-GL-0001", "1.0"], ["HLD-2", "ISS-GL-0001", "0.5"]]
    assert rels[2][3] == "M-EU-001;M-EU-002"
    build = _read(folder / "nodes_Build.csv")
    assert build == [["buildId", "projection", "wallScope", "region", "asOf:date", "knownAt:datetime"],
                     [BUILD_ID, "risk", "eu-m001", "EU", "2026-12-18", "2026-12-21T08:40:11Z"]]
    assert manifest["unscaled"] == ["n_holding.weight_pct"] and manifest["derived_plan"] is True
    assert [(f["name"], f["rows"]) for f in manifest["files"]] == [
        ("nodes_Holding.csv", 2), ("nodes_Issuer.csv", 1), ("rels_HOLDS_ISSUER.csv", 2), ("nodes_Build.csv", 1)]
    assert all((folder / f).stat().st_mode & 0o777 == 0o440 for f in ("nodes_Holding.csv", "_manifest.json"))
    assert not (graph.slot_folder(settings, 1) / "export.tmp").exists()
    # The hand-off the slot supervisor checks (api/neo4j-supervisor.md, section 5): the manifest's
    # bytes hash to manifest_sha256, its entries' `name` are exactly the CSV files, each with its SHA-256.
    raw = (folder / "_manifest.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["manifest_sha256"]
    listed = {f["name"]: f["sha256"] for f in json.loads(raw)["files"]}
    assert set(listed) == {p.name for p in folder.iterdir()} - {"_manifest.json"}
    assert all(hashlib.sha256((folder / n).read_bytes()).hexdigest() == d for n, d in listed.items())


def test_bld_26_d_score_reach_chunk_and_tick_slice_are_never_exported():
    export = graph.derive_export_plan(_plan())
    assert set(graph.tables_of(export)) == {"n_holding", "n_issuer", "e_holds_issuer"}
    for table in ("chunk", "d_similar", "manifest", "reach_supply", "score", "source_stamp", "tick_slice",
                  "withheld_count"):
        assert table in export["not_exported"]


def test_bld_26_the_same_build_exported_twice_gives_the_same_bytes(settings):
    export = graph.derive_export_plan(_plan())
    first = graph.write_export(settings, export, 1, _tables(), IDENTITY)
    shuffled = {k: list(reversed(v)) for k, v in _tables().items()}
    second = graph.write_export(settings, export, 2, shuffled, IDENTITY)
    assert [f["sha256"] for f in first["files"]] == [f["sha256"] for f in second["files"]]
    assert first["manifest_sha256"] == second["manifest_sha256"]


def test_bld_26_the_export_plan_of_the_image_wins_over_the_derived_one(tmp_path):
    folder = tmp_path / "builder"
    folder.mkdir()
    (folder / "risk.export.json").write_text(json.dumps({"projection": "risk", "nodes": [], "relationships": []}))
    assert graph.export_plan(_plan(), str(tmp_path)) == {"projection": "risk", "nodes": [], "relationships": []}
    assert graph.export_plan(_plan(), str(tmp_path / "none"))["derived"] is True


def test_bld_27_a_decimal_beyond_the_64_bit_range_leaves_nothing(settings):
    tables = _tables()
    tables["n_holding"][0]["quantity"] = decimal.Decimal("92233720368547758.08")  # x 100 = 2^63
    with pytest.raises(graph.DecimalOutOfRange):
        graph.write_export(settings, graph.derive_export_plan(_plan()), 1, tables, IDENTITY)
    assert not graph.export_exists(settings, 1)
    assert graph.cell(decimal.Decimal("92233720368547758.07"), {"column": "q", "header": "q:long", "scale": 2}) \
        == str(2 ** 63 - 1)
    with pytest.raises(ValueError):
        graph.cell(decimal.Decimal("1.255"), {"column": "q", "header": "q:long", "scale": 2})


def test_bld_27_the_worker_fails_the_build_with_decimal_out_of_range(gsettings, gen):
    def too_big(tables):
        tables["n_holding"][0]["quantity"] = decimal.Decimal("1e30")

    journal = Journal()
    w = graph_worker(gsettings, gen, "neo4j", db=GraphDb(journal, change=too_big))
    publish(w)
    assert ("registry.fail", "decimal_out_of_range", "publish") in w.journal
    assert "registry.membership" not in w.journal.names() and not graph.export_exists(gsettings, 1)
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"


# ------------------------------------------------------------------ the worker (BLD-32, BLD-36)


def test_bld_32_a_build_of_the_neo4j_pool_is_exported_recorded_loaded_tested_and_switched(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    names = publish(w).names()
    assert "registry.reserve_slot" not in names and "slot.sparql" not in names  # no Ontop slot
    order = ["db.lock", "registry.reserve_graph_slot", "db.export_rows", "registry.membership", "graph.status",
             "graph.run", "registry.publish"]
    positions = [names.index(name) for name in order]
    assert positions == sorted(positions), names
    exported = [e for e in w.journal if e[0] == "db.export_rows"][0]
    assert exported[2] is True  # as r_<hex>, with the reader's password
    assert set(exported[3]) == {t for t in exported[3] if t.startswith(("n_", "e_"))}
    assert w.graph.loaded is not None and "nodes_Build.csv" in w.graph.loaded["files"]
    assert not graph.export_exists(gsettings, 1)  # 9n
    doc = graph.read_assignment(gsettings, 1)
    assert doc["version"] == 2 and doc["engine"] == "neo4j" and "db" not in doc
    assert doc["time_pair"] == {"as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z"}
    assert len(doc["neo4j"]["password"]) == 43 and doc["neo4j"]["password"] != w.db.password
    creds = json.loads((pathlib.Path(gsettings.build_creds_dir) / f"{BUILD_ID}.json").read_text())
    assert creds["slot_no"] is None and creds["graph_slot_no"] == 1  # the query API still reads staging
    ids, sha = w.registry.records[0]
    assert ids == sorted(set(ids)) and "ISS-GL-0001" in ids and sha == graph.membership_sha256(ids)
    templates = {e[2] for e in w.journal if e[0] == "graph.run"}
    assert set(graph.PLATFORM_TEMPLATES) <= templates
    tests = w.registry.published["publish_tests"]
    assert tests["failed"] == 0 and tests["passed"] == 6 + len(graph.NEO4J_TESTS)


def test_bld_36_a_build_of_a_both_projection_goes_to_both_pools(gsettings, gen):
    w = graph_worker(gsettings, gen, "both")
    names = publish(w).names()
    assert names.index("registry.reserve_slot") < names.index("registry.reserve_graph_slot")
    assert "slot.sparql" in names and "graph.run" in names and names.count("registry.publish") == 1
    tests = w.registry.published["publish_tests"]
    assert tests["passed"] == 8 + len(w.question_tests(w.context(claim()))) + len(graph.NEO4J_TESTS)
    creds = json.loads((pathlib.Path(gsettings.build_creds_dir) / f"{BUILD_ID}.json").read_text())
    assert creds["slot_no"] == 3 and creds["graph_slot_no"] == 1


def test_bld_36_a_failure_on_the_neo4j_slot_fails_the_build_in_both_pools(gsettings, gen):
    journal = Journal()
    w = graph_worker(gsettings, gen, "both", graph_slots=FakeGraphSlots(
        journal, gsettings, answers={graph.T_WALLS: (200, {"columns": ["n"], "rows": [[2]]})}))
    publish(w)
    assert ("registry.fail", "publish_test_failed", "test") in w.journal
    assert ("registry.release", 3, "ontop") in w.journal or ("registry.release", 3) in w.journal
    assert ("registry.release", 1, "neo4j") in w.journal


def test_an_ontop_build_never_touches_the_neo4j_pool(gsettings, gen):
    w = graph_worker(gsettings, gen, "ontop")
    names = publish(w).names()
    assert "registry.publish" in names
    assert not any(n.startswith("graph.") or n in ("registry.reserve_graph_slot", "registry.membership")
                   for n in names)


def test_a_claim_with_an_unknown_engine_is_refused():
    from app.worker import engine_of

    assert engine_of({"state": {"engine": "both"}}) == "both"
    assert engine_of({"engine": "neo4j", "state": {}}) == "neo4j"
    assert engine_of({"state": {}}) == "ontop"
    with pytest.raises(ValueError):
        engine_of({"state": {"engine": "graph"}})


# ------------------------------------------------------------------ S1n to S8n (BLD-28 to BLD-31)


@pytest.mark.parametrize("template,answer,failed", [
    (graph.T_WALLS, (200, {"columns": ["n"], "rows": [[2]]}), "S1n"),                       # BLD-28
    (graph.T_RESIDENCY, (200, {"columns": ["n"], "rows": [[1]]}), "S2n"),                   # BLD-29
    (graph.T_COUNTS, (200, {"columns": ["label", "n"], "rows": [["Holding", 999]]}), "S3n"),  # BLD-30
    (graph.T_BUILD_NODE, (200, {"columns": ["buildId", "projection", "wallScope", "region", "asOf", "knownAt"],
                                "rows": [[BUILD_ID, "risk", "eu-m001", "EU", "2026-12-18", "2026-12-20T00:00:00Z"]]}),
     "S4n"),                                                                                  # BLD-30
    (graph.T_WRITE, (200, {"write_refused": False}), "S6n"),                                # BLD-31
    (graph.T_WRITE, error(404, "template_not_found"), "S6n"),
    ("_text", (200, {"rows": []}), "S8n"),
    (graph.T_COUNTS, error(502, "neo4j_error"), "S3n"),                                     # Neo4j broke
])
def test_bld_28_to_31_a_failed_neo4j_test_fails_the_build_and_frees_the_slot(gsettings, gen, template, answer, failed,
                                                                             capsys):
    journal = Journal()
    w = graph_worker(gsettings, gen, "neo4j", graph_slots=FakeGraphSlots(journal, gsettings,
                                                                         answers={template: answer}))
    publish(w)
    assert "registry.publish" not in w.journal.names()
    fails = [entry for entry in w.journal if entry[0] == "registry.fail"]
    assert fails == [("registry.fail", "publish_test_failed", "test")]
    assert ("registry.release", 1, "neo4j") in w.journal
    idle = graph.read_assignment(gsettings, 1)
    assert idle == {"version": 2, "engine": "neo4j", "generation": 99, "slot_no": 1, "state": "idle"}
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [e["detail"]["failed"] for e in logged if e["event"] == "graph_publish_tests_failed"] == [[failed]]


@pytest.mark.parametrize("others,passes", [(error(403, "slot_assignment_mismatch"), True),
                                           (error(503, "slot_idle"), True),
                                           (error(503, "slot_loading"), True), (error(503, "slot_not_ready"), True),
                                           # the same scope's other build (standing beside requested)
                                           (error(409, "build_identity_mismatch"), True),
                                           (error(503, "build_unavailable"), False),
                                           ((200, {"rows": []}), False), (error(404, "not_found"), False)])
def test_bld_31_s5n_the_session_on_another_neo4j_slot(gsettings, gen, others, passes):
    journal = Journal()
    w = graph_worker(gsettings, gen, "neo4j", graph_slots=FakeGraphSlots(journal, gsettings, others=others))
    publish(w)
    assert ("registry.publish" in w.journal.names()) is passes


def test_bld_31_s8n_another_build_id_and_a_body_with_cypher_text(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    publish(w)
    assert "registry.publish" in w.journal.names()
    assert ("graph.send_text", 1) in w.journal


# ------------------------------------------------------------------ load failures (BLD-33), the pool


@pytest.mark.parametrize("state", ["failed", "assignment_invalid"])
def test_bld_33_a_load_that_fails_is_slot_load_failed_and_deletes_the_export(gsettings, gen, state):
    journal = Journal()
    w = graph_worker(gsettings, gen, "neo4j", graph_slots=FakeGraphSlots(journal, gsettings, state=state))
    publish(w)
    assert ("registry.fail", "slot_load_failed", "publish") in w.journal
    assert not graph.export_exists(gsettings, 1)
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"


def test_bld_33_a_load_that_never_ends_is_slot_not_ready(env, tmp_path, gen, monkeypatch):
    from app.config import load_settings

    for n in (1, 2):
        (tmp_path / "slots" / f"neo4j-slot-{n:02d}").mkdir(parents=True)
    monkeypatch.setenv("GRAPH_SLOT_URL_TEMPLATE", "http://neo4j-slot-{nn}-eu:8000")
    monkeypatch.setenv("BUILDER_SLOT_READY_TIMEOUT_SECONDS", "0")
    settings = load_settings()
    journal = Journal()
    w = graph_worker(settings, gen, "neo4j", graph_slots=FakeGraphSlots(journal, settings, state="loading"))
    publish(w)
    assert ("registry.fail", "slot_not_ready", "publish") in w.journal
    assert not graph.export_exists(settings, 1)


def test_no_neo4j_slot_free_fails_the_build_with_no_free_slot(gsettings, gen):
    journal = Journal()
    registry = GraphRegistry(journal, claims=[dict(claim(), engine="neo4j", state={"free_slots": 2, "requested_today": 0,
                                                                                  "engine": "neo4j"})])
    registry.graph_reserve = Refused("registry-api", 409, "no_free_slot")
    w = graph_worker(gsettings, gen, "neo4j", registry=registry)
    publish(w)
    assert ("registry.fail", "no_free_slot", "publish") in w.journal
    assert "db.export_rows" not in w.journal.names()


def test_bld_34_the_membership_record_is_the_builds_own_ids_and_no_restriction_is_read(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    publish(w)
    ids, _ = w.registry.records[0]
    assert "ISS-GL-0001" in ids and ids == sorted(ids)
    for path in APP.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        # (OPA's "deny" in clients.py is the policy decision's list of reasons, not a deny list)
        assert re.search(r"/v1/restrictions|restricted-membership|\"deny\":", text) is None, path.name


def test_bld_39_a_replaced_build_drains_and_frees_its_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    w.registry.replaced = {"build_id": "b_" + "9" * 32, "slot_no": None, "graph_slot_no": 2}
    publish(w)
    assert 2 in w.graph_drains and not w.drains
    w.graph_drains[2] = 0
    run(w.housekeeping())
    assert ("registry.release", 2, "neo4j") in w.journal
    assert graph.read_assignment(gsettings, 2)["state"] == "idle"


def test_bld_39_retiring_a_build_frees_its_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    run(w.retire({"build_id": BUILD_ID, "wall_scope": "eu-m001", "status": "previous", "slot_no": None,
                  "graph_slot_no": 2, "projection": "risk"}))
    assert ("registry.release", 2, "neo4j") in w.journal and ("registry.retire", BUILD_ID) in w.journal


def test_contract_57_reconcile_deletes_a_stray_export_and_never_rewrites_a_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen, "neo4j")
    graph.write_export(gsettings, graph.derive_export_plan(_plan()), 2, _tables(), IDENTITY)
    w.registry.graph_slot_rows = [
        {"pool": "neo4j", "slot_no": 1, "state": "assigned", "build_id": BUILD_ID, "generation": 4},
        {"pool": "neo4j", "slot_no": 2, "state": "idle", "build_id": None, "generation": 6}]
    w.registry.build_rows = {BUILD_ID: {"build_id": BUILD_ID, "status": "live", "kind": "standing",
                                        "projection": "risk", "wall_scope": "eu-m001", "region": "EU"}}
    done = run(w.reconcile())
    assert not graph.export_exists(gsettings, 2) and 2 in done["exports_removed"]
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"  # written idle, not rewritten for the build
    assert 1 in done["graph_slots_idled"]
    assert ("registry.request_build", "repair", "risk", "eu-m001") in w.journal


def test_bld_42_no_password_no_exported_value_no_membership_id_in_the_logs(gsettings, gen, capsys):
    w = graph_worker(gsettings, gen, "neo4j")
    publish(w)
    out = capsys.readouterr().out
    password = graph.read_assignment(gsettings, 1)
    assert "registry.publish" in w.journal.names()
    for secret in (w.db.password, "ISS-GL-0001", "HLD-1", "Cobalt"):
        assert secret not in out
    assert password is not None and password["neo4j"]["password"] not in out
    for _, kw in w.audit.events:
        text = json.dumps(kw, default=str)
        assert "ISS-GL-0001" not in text and password["neo4j"]["password"] not in text


def test_the_graph_settings(env, monkeypatch):
    from ifp_common.settings import SettingsError

    from app.config import load_settings

    assert load_settings().graph_slot_url_template == ""  # a cell without a Neo4j pool
    monkeypatch.setenv("GRAPH_SLOT_URL_TEMPLATE", "http://neo4j-slot-eu:8000")
    with pytest.raises(SettingsError):
        load_settings()


def test_without_a_url_the_neo4j_client_is_unavailable():
    from app.clients import GraphSlots

    with pytest.raises(Unavailable):
        run(GraphSlots("").status(1))
