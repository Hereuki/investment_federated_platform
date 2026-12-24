"""Settings, start-up and health of tick-ingest (stream.md 6.1, 6.5; TESTPLAN.md, "Start and health")."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest

from conftest import FakeAudit, FakeCatalog, FakeLive, FakeRecord, FakeSource, fresh_app_modules

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'KAFKA_BOOTSTRAP', 'TICK_TOPIC', 'TICK_GROUP_ID', 'RECORD_DB_HOST',
            'RECORD_DB_NAME', 'IFP_PW_TICK_WRITER', 'LIVE_DB_HOST', 'LIVE_DB_NAME', 'IFP_PW_LIVE_OWNER',
            'IFP_PW_LIVE_WRITER', 'AUDIT_URL', 'CATALOG_URL']


# ------------------------------------------------------------------ settings


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken[REQUIRED[-1]]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_the_cell_must_be_eu_or_us(env, monkeypatch):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.setenv("IFP_CELL", "global")
    monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SystemExit):
        load_settings()


def test_the_defaults_are_those_of_the_contract(settings):
    assert (settings.tick_window_seconds, settings.tick_window_max, settings.tick_max_future_seconds,
            settings.tick_freshness_seconds, settings.record_db_port, settings.live_db_port) == (5, 500, 5, 30, 5432, 5432)


def test_secrets_are_not_printed(settings, env):
    for name in ("IFP_PW_TICK_WRITER", "IFP_PW_LIVE_OWNER", "IFP_PW_LIVE_WRITER"):
        assert env[name] not in repr(settings)


# ------------------------------------------------------------------ the generated files


def test_the_generated_files_are_read(generated):
    assert generated.product == "market.ticks"
    assert set(generated.walls) == {"M-EU-001", "M-EU-002", "RL-EU-01"}
    assert {"walls", "value", "ts", "seq"} <= set(generated.required_fields())
    assert {"INS-GL-0001", "INS-GL-0060", "INS-GL-0101", "INS-GL-0130"} <= generated.instruments
    assert "INS-GL-0061" not in generated.instruments and "INS-GL-9999" not in generated.instruments
    assert generated.portfolios == {"PRT-EU-M001", "PRT-EU-M002"}


def test_an_unknown_check_kind_stops_the_start(tmp_path):
    import json
    import shutil

    from app.generated import GeneratedProblem, load

    shutil.copytree("/app/generated", tmp_path / "g")
    path = tmp_path / "g" / "checks" / "market.ticks.checks.json"
    document = json.loads(path.read_text())
    document["checks"].append({"id": "ticks.value.range", "kind": "range", "column": "value", "severity": "reject",
                               "object": "ticks"})
    path.write_text(json.dumps(document))
    with pytest.raises(GeneratedProblem, match="range"):
        load(str(tmp_path / "g"), cell="eu", lib="/app/data-products/_lib")


def test_a_missing_plan_stops_the_start(tmp_path):
    import shutil

    from app.generated import GeneratedProblem, load

    shutil.copytree("/app/generated", tmp_path / "g")
    os.remove(tmp_path / "g" / "ingest" / "market.ticks.plan.json")
    with pytest.raises(GeneratedProblem, match="missing"):
        load(str(tmp_path / "g"), cell="eu", lib="/app/data-products/_lib")


def test_the_us_cell_reads_its_own_walls_and_portfolios():
    from app.generated import load

    files = load("/app/generated", cell="us", lib="/app/data-products/_lib")
    assert set(files.walls) == {"M-US-001", "M-US-002", "RL-US-01"}
    assert files.portfolios == {"PRT-US-M001", "PRT-US-M002"}


# ------------------------------------------------------------------ start-up (stream.md 6.5)


@pytest.fixture
def keyed(env, tmp_path, monkeypatch):
    """An own assertion key, as keys-init writes it."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    own = tmp_path / "keys" / "own"
    own.mkdir(parents=True)
    pem = Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption())
    (own / "assertion.key").write_bytes(pem)
    os.chmod(own / "assertion.key", 0o400)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    fresh_app_modules()
    from app.config import load_settings

    return load_settings()


def test_start_applies_the_live_migrations_with_the_walls_and_region_then_reads_ctl_wall(keyed):
    from app.startup import prepare

    calls = []

    def owner_step(**kw):
        calls.append(kw)
        return ["0001_latest_value.sql"]

    record = FakeRecord()
    stream = prepare(keyed, owner_step=owner_step, record=record, live=FakeLive(), source_factory=FakeSource)
    assert len(calls) == 1
    assert calls[0]["region"] == "EU" and set(calls[0]["walls"]) == {"M-EU-001", "M-EU-002", "RL-EU-01"}
    assert calls[0]["password"] == "demo-eu-live-owner" and calls[0]["folder"] == "/app/migrations"
    assert stream.walls == record.walls()


def test_start_stops_when_ctl_wall_is_empty(keyed):
    from app.startup import StartProblem, prepare

    with pytest.raises(StartProblem, match="ctl.wall is empty"):
        prepare(keyed, owner_step=lambda **kw: [], record=FakeRecord(walls=()), live=FakeLive(),
                source_factory=FakeSource)


def test_start_stops_when_the_live_db_cannot_be_prepared(keyed):
    from app.startup import StartProblem, prepare

    def owner_step(**kw):
        raise RuntimeError("live-db live-db-eu holds the latest values of region US, not EU")

    with pytest.raises(StartProblem, match="region US") as stopped:
        prepare(keyed, owner_step=owner_step, record=FakeRecord(), live=FakeLive(), source_factory=FakeSource)
    assert "demo-eu-live-owner" not in str(stopped.value)


def test_start_stops_without_the_own_key(env):
    fresh_app_modules()
    from app.config import load_settings
    from app.startup import StartProblem, prepare

    with pytest.raises(StartProblem, match="keys-init"):
        prepare(load_settings(), owner_step=lambda **kw: [], record=FakeRecord(), live=FakeLive(),
                source_factory=FakeSource)


def test_release_loaded_is_written_before_the_first_window(keyed):
    from app.startup import prepare, record_release_then_stream

    source = FakeSource()
    stream = prepare(keyed, owner_step=lambda **kw: [], record=FakeRecord(), live=FakeLive(),
                     source_factory=lambda: source)
    audit = FakeAudit()
    audit.refuse = 2
    stream.audit = audit
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)

    async def no_windows():
        assert audit.released == 1 and source.reads == 0
        raise asyncio.CancelledError

    stream.run_forever = no_windows
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(record_release_then_stream(stream, sleep=sleep))
    assert pauses == [1.0, 2.0] and stream.health.audit is True


# ------------------------------------------------------------------ health (stream.md 2, 6.5)


@pytest.fixture
def app_client(keyed):
    from fastapi.testclient import TestClient

    from app.startup import create, prepare

    stream = prepare(keyed, owner_step=lambda **kw: [], record=FakeRecord(), live=FakeLive(), source_factory=FakeSource)
    stream.audit, stream.catalog = FakeAudit(), FakeCatalog()
    with TestClient(create(keyed, stream, start_tasks=False)) as client:
        yield client, stream


def test_healthz_answers_200(app_client):
    client, _ = app_client
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "tick-ingest", "cell": "eu"}


def test_readyz_names_the_four_checks(app_client):
    client, stream = app_client
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"kafka": True, "record_db": True, "live_db": True,
                                                             "audit": True}}


def test_tin09_readyz_is_not_ready_while_audit_refuses(app_client):
    client, stream = app_client
    stream.health.audit = False
    response = client.get("/readyz")
    assert response.status_code == 503 and response.json()["checks"]["audit"] is False


@pytest.mark.parametrize("part,check", [("record", "record_db"), ("live", "live_db")])
def test_readyz_is_not_ready_while_a_database_is_down(app_client, part, check):
    client, stream = app_client
    getattr(stream, part).down = 1
    response = client.get("/readyz")
    assert response.status_code == 503 and response.json()["checks"][check] is False


def test_readyz_is_not_ready_while_the_broker_is_down(app_client):
    client, stream = app_client
    stream.health.kafka = False
    stream.source.healthy = False
    assert client.get("/readyz").json()["checks"]["kafka"] is False


@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/v1/anything"), ("POST", "/v1/ticks")])
def test_nobody_calls_tick_ingest_every_other_path_is_404(app_client, method, path):
    client, _ = app_client
    response = client.request(method, path)
    assert response.status_code in (404, 405)
    assert response.json()["error"]["code"] in ("not_found", "method_not_allowed")
