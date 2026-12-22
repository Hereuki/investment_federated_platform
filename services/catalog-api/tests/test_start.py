"""Settings, health and the start (api/catalog-api.md, sections 3, 5.12, 6 and 7)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

import pytest

from conftest import error_code

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "PLATFORM_DB_HOST", "IFP_PW_CATALOG_OWNER",
            "IFP_PW_CATALOG_APP", "AUDIT_URL"]


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(name, monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_the_defaults_of_the_contract():
    from app.config import load_settings

    os.environ.pop("DB_NAME")
    settings = load_settings()
    assert (settings.db_name, settings.platform_db_port) == ("catalog", 5432)


@pytest.mark.parametrize("name,value", [("IFP_SERVICE", "registry-api"), ("IFP_CELL", "global"),
                                        ("PLATFORM_DB_PORT", "0"), ("AUDIT_URL", "audit-service-eu:8000")])
def test_a_wrong_setting_stops_the_start(name, value, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    if name == "IFP_CELL":
        monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_secrets_are_not_printed(env):
    from app.config import load_settings

    settings = load_settings()
    assert env["IFP_PW_CATALOG_OWNER"] not in repr(settings)
    assert env["IFP_PW_CATALOG_APP"] not in repr(settings)


def test_a_missing_setting_stops_the_start_with_a_clear_message():
    broken = dict(os.environ)
    del broken["AUDIT_URL"]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting AUDIT_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_a_start_without_keys_stops_with_one_plain_sentence(tmp_path):
    env = {**os.environ, "IFP_KEYS_DIR": str(tmp_path / "nothing")}
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=env, capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 1
    assert "catalog-api cannot start" in result.stderr and "Traceback" not in result.stderr
    assert os.environ["IFP_PW_CATALOG_OWNER"] not in result.stderr + result.stdout


def test_the_image_holds_its_release_fingerprint_and_its_migrations():
    assert os.path.isfile("/app/generated/release.json")
    assert sorted(os.listdir("/app/migrations")) == ["0001_catalog.sql"]
    assert not os.path.exists("/app/generated/policy"), "the image holds release.json only (generated-layout 7.1)"


# ------------------------------------------------------------------ health


def test_healthz_and_readyz(call, parts):
    assert call.client.get("/healthz").json() == {"status": "ok", "service": "catalog-api", "cell": "eu"}
    ready = call.client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "checks": {"platform_db": True, "release_recorded": True}}


def test_contract_21_the_database_down_gives_503_on_every_route(loaded, parts):
    _, _, store, _ = parts
    store.up = False
    for answer in (
        loaded.read("/v1/products"),
        loaded.read("/v1/glossary"),
        loaded.ingest("PUT", "/v1/owners", {"owners": []}),
        loaded.request("projection-builder", "GET", "/v1/source-stamps", params={"products": "reference.issuers"}),
    ):
        assert (answer.status_code, error_code(answer)) == (503, "catalog_api_unavailable")
    ready = loaded.client.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"]["platform_db"] is False


# ------------------------------------------------------------------ release.loaded


def test_contract_22_before_release_loaded_every_v1_route_answers_503(call, parts):
    runtime, audit, store, _ = parts
    runtime.released = False
    assert call.client.get("/healthz").status_code == 200
    ready = call.client.get("/readyz")
    assert ready.status_code == 503
    assert ready.json()["checks"] == {"platform_db": True, "release_recorded": False}
    for answer in (
        call.read("/v1/products"),
        call.ingest("PUT", "/v1/owners", {"owners": []}),
        call.request(None, "GET", "/v1/owners"),
    ):
        assert (answer.status_code, error_code(answer)) == (503, "catalog_api_unavailable")
    assert store.calls == []


def test_release_loaded_is_written_and_tried_again_until_the_audit_service_answers(parts):
    from app.api import record_release

    runtime, audit, _, _ = parts
    runtime.released = False
    audit.fail = True
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 3:
            audit.fail = False

    asyncio.run(record_release(runtime, sleep=sleep))
    assert runtime.released is True
    assert pauses == [1.0, 2.0, 4.0]
    loaded = audit.of_type("release.loaded")
    assert len(loaded) == 1


def test_without_a_release_fingerprint_nothing_is_served(parts, tmp_path, capsys):
    from app.api import record_release

    runtime, audit, _, _ = parts
    runtime.released = False
    runtime.release_path = str(tmp_path / "release.json")
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(record_release(runtime, sleep=sleep))
    assert runtime.released is False and audit.events == []
    assert "release fingerprint" in capsys.readouterr().err


def test_the_application_starts_the_release_task_and_closes_its_parts(parts, keys):
    from fastapi.testclient import TestClient

    from app.api import create_catalog_app
    from ifp_common.keys import KeySet

    runtime, audit, store, _ = parts
    runtime.released = False
    app = create_catalog_app(runtime, keyset=KeySet.load(keys.folder, cell="eu"))
    with TestClient(app) as client:
        for _ in range(200):
            if runtime.released:
                break
            time.sleep(0.01)
        assert runtime.released is True
        assert client.get("/readyz").status_code == 200
    assert audit.of_type("release.loaded") and audit.closed and store.closed


def test_unknown_paths_and_documentation_pages_are_not_served(call):
    for path in ("/", "/docs", "/openapi.json", "/v1", "/v1/nothing"):
        assert call.client.get(path).status_code in (401, 404)
