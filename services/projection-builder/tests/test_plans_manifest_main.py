"""BLD-14 (a spec with SQL or a broken shape is refused before any read), BLD-11 at unit level
(the synthetic stamp), the files of section 6 (case 21), and the start of the service."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import subprocess
import sys

import pytest

from app import files, generated, manifest
from app.generated import PlanError, check_plan
from conftest import fresh_main

# ------------------------------------------------------------------ BLD-14


def test_every_shipped_plan_passes(gen):
    assert sorted(gen.plans) == ["client", "ops", "research", "risk", "trading"]
    for plan in gen.plans.values():
        check_plan(plan)


def broken(path, value):
    def apply(plan):
        target = plan
        for key in path[:-1]:
            target = target[key]
        if value is KeyError:
            del target[path[-1]]
        else:
            target[path[-1]] = value
    return apply


@pytest.mark.parametrize("change,code", [
    (broken(["nodes", 0, "record_table"], "rec.portfolio; DROP TABLE rec.holding"), "sql_fragment"),
    (broken(["nodes", 0, "columns", 0, "name"], "name) --"), "sql_fragment"),
    (broken(["edges", 0, "weight", "value"], "1.0); DELETE FROM x"), "sql_fragment"),
    (broken(["chunks", 0, "text"], "select * from rec.holding "), "sql_fragment"),
    (broken(["nodes", 0, "record_table"], "rec.Portfolio"), "plan_identifier"),
    (broken(["nodes", 0, "build_table"], "portfolio"), "plan_identifier"),
    (broken(["nodes", 0, "columns", 0, "type"], "money"), "plan_type"),
    (broken(["edges", 1, "weight", "column"], "not_a_column"), "plan_weight"),
    (broken(["chains", 0, "depth"], 4), "plan_number"),
    (broken(["chains", 1, "depth"], 5), "plan_number"),
    (broken(["chains", 0, "steps", 1, "reverse"], True), "chain_rule"),
    (broken(["chunks", 0, "text"], "{heldIn.nonsense} holds"), "chunk_rule"),
    (broken(["series", 0, "kind"], "trade_price"), "stream_source_in_plan"),
    (broken(["sources"], ["internal.holdings", "market.ticks"]), "stream_source_in_plan"),
    (broken(["row_cap"], 60000), "plan_number"),
    (broken(["extraction"], KeyError), "plan_shape"),
    (broken(["nodes", 0, "colour"], "red"), "plan_shape"),
    (broken(["derived_edges", 0, "algorithm"], "louvain"), "plan_algorithm"),
])
def test_bld_14_a_bad_spec_is_refused(gen, change, code):
    plan = copy.deepcopy(gen.plans["risk"])
    change(plan)
    with pytest.raises(PlanError) as refused:
        check_plan(plan)
    assert refused.value.code == code


def test_bld_14_a_bad_plan_stops_the_start_before_any_read(env, tmp_path, monkeypatch):
    folder = tmp_path / "generated"
    shutil.copytree("/app/generated", folder)
    plan = json.loads((folder / "builder" / "risk.plan.json").read_text())
    plan["nodes"][0]["record_table"] = "rec.portfolio; DROP TABLE rec.holding"
    (folder / "builder" / "risk.plan.json").write_text(json.dumps(plan))
    monkeypatch.setenv("IFP_GENERATED_DIR", str(folder))
    with pytest.raises(PlanError):
        generated.load()
    result = subprocess.run([sys.executable, "-c", "import app.main"], capture_output=True, text=True,
                            env=dict(os.environ), cwd="/app")
    assert result.returncode != 0
    assert "the generated files are not usable (sql_fragment)" in result.stderr
    assert "Traceback" not in result.stderr


# ------------------------------------------------------------------ BLD-11: the synthetic stamp


def stamp(product, synthetic):
    return {"data_product": product, "owner": "o", "quality_score": None, "freshness_target_seconds": 60,
            "last_loaded_at": None, "freshness_ok": False, "synthetic": synthetic, "records_availability": True}


def test_bld_11_all_synthetic_then_one_not():
    rows = manifest.stamp_rows([stamp("a.x", True), stamp("b.y", True)])
    assert manifest.synthetic_stamp(rows) is True
    rows = manifest.stamp_rows([stamp("a.x", True), stamp("b.y", False)])
    assert manifest.synthetic_stamp(rows) is False
    rows = manifest.stamp_rows([stamp("a.x", True), dict(stamp("b.y", True), synthetic=None)])
    assert manifest.synthetic_stamp(rows) is False   # never guessed
    assert manifest.synthetic_stamp([]) is False


def test_case_31_a_source_without_score_or_load():
    rows = manifest.stamp_rows([stamp("a.x", True)])
    assert rows[0]["quality_score"] is None and rows[0]["last_loaded_at"] is None and rows[0]["freshness_ok"] is False


def test_manifest_hash_is_over_canonical_json():
    doc = {"b": 1, "a": [True, None, "x"]}
    assert manifest.sha256_of(doc) == manifest.sha256_of(json.loads(json.dumps(doc)))
    assert len(manifest.sha256_of(doc)) == 64
    with pytest.raises(TypeError):
        manifest.sha256_of({"a": 1.5})


def test_resident_stamp():
    assert manifest.resident_stamp([{"residency": "GLOBAL"}, {"residency": "EU"}]) is True
    assert manifest.resident_stamp([{"residency": "GLOBAL"}]) is False


# ------------------------------------------------------------------ case 21: the files


def test_case_21_files_appear_only_by_rename(settings):
    calls = []
    real = os.replace

    def watch(src, dst):
        calls.append((os.path.basename(src), os.path.basename(dst), stat.S_IMODE(os.stat(src).st_mode)))
        return real(src, dst)

    os.replace = watch
    try:
        files.write_idle(settings, 4, 12)
        files.write_credentials(settings, "b_" + "e" * 32, 4, "p" * 43)
    finally:
        os.replace = real
    assert calls == [("assignment.json.tmp", "assignment.json", 0o440),
                     ("b_" + "e" * 32 + ".json.tmp", "b_" + "e" * 32 + ".json", 0o440)]
    assert files.read_assignment(settings, 4) == {"version": 1, "generation": 12, "slot_no": 4, "state": "idle"}
    # a second write replaces the read-only file (the folder is writable)
    files.write_idle(settings, 4, 13)
    assert files.read_assignment(settings, 4)["generation"] == 13


def test_assignment_meets_the_supervisor_checks(settings):
    doc = files.assignment(settings, slot_no=3, generation=17, build_id="b_" + "a" * 32, projection="risk",
                           contract="risk", wall_scope="eu-m001", region="EU", password="u" * 43)
    assert doc["db"] == {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": "b_" + "a" * 32,
                         "user": "r_" + "a" * 32, "password": "u" * 43}
    assert doc["mapping"] == "risk" and doc["version"] == 1 and doc["slot_no"] == 3
    import re

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", doc["assigned_at"])


def test_password_form():
    from app.worker import new_password

    import re

    for _ in range(20):
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", new_password())


# ------------------------------------------------------------------ the service


def test_health_and_readiness(env):
    from fastapi.testclient import TestClient

    main = fresh_main()
    main.app.router.lifespan_context = main._base_lifespan  # no worker in a unit test
    with TestClient(main.app) as client:
        assert client.get("/healthz").json() == {"status": "ok", "service": "projection-builder", "cell": "eu"}
        ready = client.get("/readyz")
        assert ready.status_code == 503
        assert set(ready.json()["checks"]) == {"record_db", "serving_db", "registry", "audit", "catalog",
                                               "embedding", "opa"}
        assert client.get("/v1/anything").status_code == 404


@pytest.mark.parametrize("name", ["RECORD_DB_HOST", "IFP_PW_BUILDER", "REGISTRY_URL", "SLOT_URL_TEMPLATE"])
def test_a_missing_setting_stops_the_start(env, monkeypatch, name):
    monkeypatch.delenv(name)
    result = subprocess.run([sys.executable, "-c", "import app.main"], capture_output=True, text=True,
                            env=dict(os.environ), cwd="/app")
    assert result.returncode != 0 and name in result.stderr and "Traceback" not in result.stderr
    assert "demo-eu-builder" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    monkeypatch.setenv("IFP_SERVICE", "query-api")
    result = subprocess.run([sys.executable, "-c", "import app.main"], capture_output=True, text=True,
                            env=dict(os.environ), cwd="/app")
    assert result.returncode != 0 and "IFP_SERVICE" in result.stderr


def test_settings_defaults(settings):
    assert settings.builder_poll_seconds == 2 and settings.builder_slot_ready_timeout_seconds == 180
    assert settings.slot_drain_seconds == 30 and settings.builder_embed_batch == 32
    assert settings.builder_max_attempts == 3 and str(settings.ifp_demo_date) == "2026-12-18"
    assert "demo-eu-builder" not in repr(settings)
