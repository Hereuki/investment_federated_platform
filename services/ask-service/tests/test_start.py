"""Start-up, settings, health, release.loaded and the event-stream buffer (contract 5.8, 5.4)."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys

import pytest

from conftest import GENERATED, REQUIRED


# ------------------------------------------------------------------ settings


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_the_image_refuses_another_service_name(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_the_defaults_of_section_3(env):
    from app.config import load_settings

    s = load_settings()
    assert (s.relay_timeout_seconds, s.keycloak_jwks_cache_seconds, s.question_max_chars, s.routing_min_similarity,
            s.history_max_turns, s.turn_timeout_seconds, s.build_poll_seconds, s.build_wait_max_seconds,
            s.event_buffer_seconds, s.max_running_turns_per_person, s.db_name, s.platform_db_port) == \
        (150, 600, 2000, "0.60", 5, 540, 5, 1800, 600, 2, "ask", 5432)
    assert s.min_similarity() == 0.6


@pytest.mark.parametrize("name,value", [("ROUTING_MIN_SIMILARITY", "1.5"), ("ROUTING_MIN_SIMILARITY", "much"),
                                        ("HISTORY_MAX_TURNS", "6"), ("QUESTION_MAX_CHARS", "2001"),
                                        ("AGENT_URL_TEMPLATE", "http://agent-eu:8000"),
                                        ("SESSION_URL", "session-service-eu:8000"), ("IFP_CELL", "global")])
def test_a_wrong_value_stops_the_start(env, monkeypatch, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_secrets_are_not_printed(env):
    from app.config import load_settings

    settings = load_settings()
    assert env["IFP_PW_ASK_OWNER"] not in repr(settings)
    assert env["IFP_PW_ASK_APP"] not in repr(settings)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["XREGION_URL"]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting XREGION_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_a_missing_key_folder_stops_the_start_with_a_clear_message(env, tmp_path):
    broken = dict(os.environ, IFP_KEYS_DIR=str(tmp_path))
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "ask-service cannot start:" in result.stderr
    assert "keys-init" in result.stderr
    assert "Traceback" not in result.stderr


# ------------------------------------------------------------------ the generated files


def test_the_image_holds_the_routing_forms_and_never_the_test_forms():
    held = sorted(os.listdir(GENERATED + "/questions"))
    assert held == ["client.json", "ops.json", "research.json", "risk.json", "trading.json"]
    assert sorted(os.listdir(GENERATED)) == ["contracts", "policy", "questions", "release.json"]
    assert os.listdir(GENERATED + "/policy") == ["data.json"]


def test_the_generated_files_equal_their_release_fingerprints():
    from app.generated import Release

    release = Release.load(GENERATED)
    assert release.files_ok is True
    risk = release.agent("risk")
    assert (risk.display_name, risk.projection, risk.max_age_hours) == ("Risk agent", "risk", 168)
    assert risk.summaries["factor_exposure_changes"].startswith("Factor exposures of one portfolio")
    assert release.scope("eu-m001").label == "Mandate M-EU-001 (EU)"
    assert release.walls["M-EU-001"]["kind"] == "mandate"


def test_a_changed_generated_file_is_reported_not_ready(tmp_path):
    import shutil

    from app.generated import Release

    copy = tmp_path / "generated"
    shutil.copytree(GENERATED, copy)
    with open(copy / "contracts" / "risk.json", "a", encoding="utf-8") as handle:
        handle.write(" ")
    assert Release.load(str(copy)).files_ok is False


def test_a_missing_routing_form_stops_the_start(tmp_path):
    import shutil

    from app.generated import GeneratedProblem, Release

    copy = tmp_path / "generated"
    shutil.copytree(GENERATED, copy)
    os.remove(copy / "questions" / "ops.json")
    with pytest.raises(GeneratedProblem):
        Release.load(str(copy))


# ------------------------------------------------------------------ health, release.loaded


def test_healthz_answers_200(ask):
    response = ask.client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ask-service", "cell": "eu"}


def test_readyz_names_the_checks_of_5_8_and_local_model_for_information(ask):
    response = ask.client.get("/readyz")
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "ready", "checks": {
        "db": True, "keys": True, "generated": True, "identity": True, "session_service": True, "registry": True,
        "query_api": True, "llm_gateway": True, "audit": True, "local_model": True}}


def test_local_model_never_changes_the_status(ask):
    ask.platform.gateway_down = True
    ask.rt.neighbours._local_model = (float("-inf"), True)
    body = ask.client.get("/readyz").json()
    assert body["checks"]["local_model"] is False
    assert body["checks"]["llm_gateway"] is False
    assert body["status"] == "not_ready"  # because of llm_gateway, not of local_model
    ask.platform.gateway_down = False
    ask.rt.neighbours._local_model = (float("-inf"), True)
    ask.platform.route = dict(ask.platform.route)
    body = ask.client.get("/readyz").json()
    assert body["status"] == "ready"


@pytest.mark.parametrize("down,check", [("session_down", "session_service"), ("registry_down", "registry"),
                                        ("query_down", "query_api"), ("audit_down", "audit")])
def test_a_callee_that_is_down_makes_the_service_not_ready(ask, down, check):
    setattr(ask.platform, down, True)
    response = ask.client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"][check] is False


def test_the_database_down_makes_the_service_not_ready(ask):
    ask.rt.store.down = True
    assert ask.client.get("/readyz").json()["checks"]["db"] is False


def test_release_loaded_is_written_at_start(ask):
    import time

    deadline = time.monotonic() + 5
    while not ask.platform.of_type("release.loaded") and time.monotonic() < deadline:
        time.sleep(0.05)
    (event,) = ask.platform.of_type("release.loaded")
    assert set(event["fields"]) == {"release", "ontology_version", "compiler_version", "parts", "contract_versions"}
    assert event["ids"]["actor"] == "service:ask-service"
    assert event["with_session"] is False


def test_an_unknown_path_answers_404(ask):
    response = ask.call("GET", "/v1/anything")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_the_request_id_is_returned(ask):
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert ask.client.get("/healthz", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


# ------------------------------------------------------------------ the event buffer (5.4)


def test_events_are_numbered_and_nothing_follows_done():
    from app.events import TurnEvents

    async def run():
        stream = TurnEvents("trn_" + "a" * 32)
        await stream.put("status", code="checking_access", detail=None)
        await stream.put("done", status="failed", receipt_ref=None, evidence_state=None)
        await stream.put("text", text="too late")
        return stream

    stream = asyncio.run(run())
    assert [e["seq"] for e in stream.events] == [1, 2]
    assert [e["data"]["seq"] for e in stream.events] == [1, 2]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e["data"]["at"]) for e in stream.events)
    assert stream.kinds() == ["status", "done"]


def test_a_keep_alive_comment_is_sent_while_nothing_happens():
    from app.events import TurnEvents, sse

    async def run():
        stream = TurnEvents("trn_" + "b" * 32)
        chunks = []

        async def read():
            async for chunk in sse(stream, 0, keep_alive=0.05):
                chunks.append(chunk)

        reader = asyncio.create_task(read())
        await asyncio.sleep(0.2)
        await stream.put("done", status="failed", receipt_ref=None, evidence_state=None)
        await asyncio.wait_for(reader, 2)
        return chunks

    chunks = asyncio.run(run())
    assert chunks[0] == b"retry: 2000\n\n"
    assert b": keep-alive\n\n" in chunks
    assert chunks[-1].startswith(b"id: 1\nevent: done\ndata: {")


def test_a_finished_turns_events_are_dropped_after_the_buffer_time(monkeypatch):
    from app import events

    clock = [1000.0]
    monkeypatch.setattr(events, "_monotonic", lambda: clock[0])

    async def run():
        hub = events.EventHub(buffer_seconds=600)
        stream = hub.open("trn_" + "c" * 32)
        await stream.put("done", status="answered", receipt_ref=None, evidence_state=None)
        clock[0] += 599
        kept = hub.get(stream.turn_id) is not None
        clock[0] += 2
        return kept, hub.get(stream.turn_id)

    kept, gone = asyncio.run(run())
    assert kept is True and gone is None
