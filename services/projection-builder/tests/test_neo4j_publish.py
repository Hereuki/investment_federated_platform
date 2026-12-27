"""Publish to a Neo4j slot at level L1 (api/projection-builder.md, sections 6a and 7;
docs/test-plans/projection-builder.md, BLD-26 to BLD-42). From branch 54 the Neo4j pool is the
only pool.

The export as r_<hex> into the slot's export/ folder (sorted CSV, the export plan), the
membership record, the assignment file (tokens.md 6.1), the wait for load step 7, the export
deleted after step 7 or on failure, and S1n to S8n through POST /v1/run with the platform
templates. The supervisor (branch 42) is the stand-in FakeGraphSlots (tests/fakes.py), answering
as api/neo4j-supervisor.md says.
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
from fakes import BUILD_ID, NOW, FakeDb, FakeGraphSlots, FakeRegistry, Journal, claim, error, ready

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


# ------------------------------------------------------------------ stand-ins (tests/fakes.py)


GraphDb = FakeDb


@pytest.fixture
def gsettings(settings):
    return settings


def graph_worker(settings, gen, *, c=None, **parts):
    journal = Journal()
    base = c or claim()
    registry = parts.pop("registry", None) or FakeRegistry(journal, claims=[base])
    registry.j = journal
    slots = parts.pop("graph_slots", None) or FakeGraphSlots(journal, settings)
    slots.j = journal
    db = parts.pop("db", None) or FakeDb(journal)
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
    # Also DBS-26 (db-serving.md) in its L1 form: the build fails before any CSV file is written.
    def too_big(tables):
        tables["n_holding"][0]["quantity"] = decimal.Decimal("1e30")

    journal = Journal()
    w = graph_worker(gsettings, gen, db=GraphDb(journal, change=too_big))
    publish(w)
    assert ("registry.fail", "decimal_out_of_range", "publish") in w.journal
    assert "registry.membership" not in w.journal.names() and not graph.export_exists(gsettings, 1)
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"


# ------------------------------------------------------------------ the worker (BLD-32, BLD-36)


def test_bld_32_a_build_of_the_neo4j_pool_is_exported_recorded_loaded_tested_and_switched(gsettings, gen):
    w = graph_worker(gsettings, gen)
    names = publish(w).names()
    order = ["db.lock", "registry.reserve_slot", "db.export_rows", "registry.membership", "graph.status",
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
    assert creds["slot_no"] == 1 and "graph_slot_no" not in creds  # the query API still reads staging
    ids, sha = w.registry.records[0]
    assert ids == sorted(set(ids)) and "ISS-GL-0001" in ids and sha == graph.membership_sha256(ids)
    templates = {e[2] for e in w.journal if e[0] == "graph.run"}
    assert set(graph.PLATFORM_TEMPLATES) <= templates
    tests = w.registry.published["publish_tests"]
    questions = w.question_tests(w.context(claim()))
    assert tests["failed"] == 0 and tests["passed"] == 6 + len(graph.NEO4J_TESTS) + len(questions)
    asked = {e[2] for e in w.journal if e[0] == "graph.run"} - set(graph.PLATFORM_TEMPLATES)
    assert asked == {"risk/" + q["expect"]["operation"] for q in questions}   # BLD-40: every question asked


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
    w = graph_worker(gsettings, gen, graph_slots=FakeGraphSlots(journal, gsettings,
                                                                         answers={template: answer}))
    publish(w)
    assert "registry.publish" not in w.journal.names()
    fails = [entry for entry in w.journal if entry[0] == "registry.fail"]
    assert fails == [("registry.fail", "publish_test_failed", "test")]
    assert ("registry.release", 1) in w.journal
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
    w = graph_worker(gsettings, gen, graph_slots=FakeGraphSlots(journal, gsettings, others=others))
    publish(w)
    assert ("registry.publish" in w.journal.names()) is passes


def test_bld_31_s8n_another_build_id_and_a_body_with_cypher_text(gsettings, gen):
    w = graph_worker(gsettings, gen)
    publish(w)
    assert "registry.publish" in w.journal.names()
    assert ("graph.send_text", 1) in w.journal


# ------------------------------------------------------------------ load failures (BLD-33), the pool


@pytest.mark.parametrize("state", ["failed", "assignment_invalid"])
def test_bld_33_a_load_that_fails_is_slot_load_failed_and_deletes_the_export(gsettings, gen, state):
    journal = Journal()
    w = graph_worker(gsettings, gen, graph_slots=FakeGraphSlots(journal, gsettings, state=state))
    publish(w)
    assert ("registry.fail", "slot_load_failed", "publish") in w.journal
    assert not graph.export_exists(gsettings, 1)
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"


def test_bld_33_a_load_that_never_ends_is_slot_not_ready(env, gen, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("BUILDER_SLOT_READY_TIMEOUT_SECONDS", "0")
    settings = load_settings()
    journal = Journal()
    w = graph_worker(settings, gen, graph_slots=FakeGraphSlots(journal, settings, state="loading"))
    publish(w)
    assert ("registry.fail", "slot_not_ready", "publish") in w.journal
    assert not graph.export_exists(settings, 1)


def test_no_neo4j_slot_free_fails_the_build_with_no_free_slot(gsettings, gen):
    journal = Journal()
    registry = FakeRegistry(journal, claims=[dict(claim(), state={"free_slots": 2, "requested_today": 0})],
                            reserve=Refused("registry-api", 409, "no_free_slot"))
    w = graph_worker(gsettings, gen, registry=registry)
    publish(w)
    assert ("registry.fail", "no_free_slot", "publish") in w.journal
    assert "db.export_rows" not in w.journal.names()


def test_bld_34_the_membership_record_is_the_builds_own_ids_and_no_restriction_is_read(gsettings, gen):
    w = graph_worker(gsettings, gen)
    publish(w)
    ids, _ = w.registry.records[0]
    assert "ISS-GL-0001" in ids and ids == sorted(ids)
    for path in APP.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        # (OPA's "deny" in clients.py is the policy decision's list of reasons, not a deny list)
        assert re.search(r"/v1/restrictions|restricted-membership|\"deny\":", text) is None, path.name


def test_bld_39_a_replaced_build_drains_and_frees_its_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen)
    w.registry.replaced = {"build_id": "b_" + "9" * 32, "slot_no": 2}
    publish(w)
    assert 2 in w.drains
    w.drains[2] = 0
    run(w.housekeeping())
    assert ("registry.release", 2) in w.journal
    assert graph.read_assignment(gsettings, 2)["state"] == "idle"


def test_bld_39_retiring_a_build_frees_its_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen)
    run(w.retire({"build_id": BUILD_ID, "wall_scope": "eu-m001", "status": "previous", "slot_no": 2,
                  "projection": "risk"}))
    assert ("registry.release", 2) in w.journal and ("registry.retire", BUILD_ID) in w.journal


def test_contract_57_reconcile_deletes_a_stray_export_and_never_rewrites_a_neo4j_slot(gsettings, gen):
    w = graph_worker(gsettings, gen)
    graph.write_export(gsettings, graph.derive_export_plan(_plan()), 2, _tables(), IDENTITY)
    w.registry.slot_rows = [
        {"slot_no": 1, "state": "assigned", "build_id": BUILD_ID, "generation": 4},
        {"slot_no": 2, "state": "idle", "build_id": None, "generation": 6}]
    w.registry.build_rows = {BUILD_ID: {"build_id": BUILD_ID, "status": "live", "kind": "standing",
                                        "projection": "risk", "wall_scope": "eu-m001", "region": "EU"}}
    done = run(w.reconcile())
    assert not graph.export_exists(gsettings, 2) and 2 in done["exports_removed"]
    assert graph.read_assignment(gsettings, 1)["state"] == "idle"  # written idle, not rewritten for the build
    assert 1 in done["slots_idled"]
    assert ("registry.request_build", "repair", "risk", "eu-m001") in w.journal


def test_bld_42_no_password_no_exported_value_no_membership_id_in_the_logs(gsettings, gen, capsys):
    w = graph_worker(gsettings, gen)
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


def test_the_slot_settings(env, monkeypatch):
    from ifp_common.settings import SettingsError

    from app.config import load_settings

    assert load_settings().slot_url_template == "http://neo4j-slot-{nn}-eu:8000"
    assert not hasattr(load_settings(), "graph_slot_url_template")  # the one pool since branch 54
    monkeypatch.setenv("SLOT_URL_TEMPLATE", "http://neo4j-slot-eu:8000")
    with pytest.raises(SettingsError):
        load_settings()
