"""The audit events and logs (contract cases 26 and 28), release.loaded, the health paths, the
settings and the start-up work (sections 3, 6, 9). The L2 half of SES-21 (two starts against
one database) is in l2/tests/test_l2.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import ENV, arun, error_code, session_body

# api/session-service.md, section 6: the ids and the fields of each event type.
EXPECTED = {
    "session.opened": ({"session_id", "actor", "wall_scope", "run_id", "turn_id", "conversation_id", "decision_id"},
                       {"kind", "agent", "contract", "purpose", "holder", "time_mode", "all_walls", "all_walls_basis",
                        "approval_id", "expires_at", "asked_by"}),
    "session.refused": ({"actor", "wall_scope", "decision_id"}, {"kind", "agent", "policy_reasons"}),
    "session.closed": ({"session_id"}, {"closed_by"}),
    "call.refused": (set(), {"caller", "path", "method"}),
    "release.loaded": (set(), {"release", "ontology_version", "compiler_version", "parts", "contract_versions"}),
}


def busy_day(call, parts, monkeypatch):
    """One of everything this branch writes."""
    import app.api

    ok = call("ask-service", "POST", "/v1/sessions", json=session_body(), bearer=parts.realm.token("ria.one"))
    sid = ok.json()["session"]["sid"]
    call("ask-service", "POST", "/v1/sessions", json=session_body("eu-m002"), bearer=parts.realm.token("ria.one"))
    call("ask-service", "POST", "/v1/sessions", json=session_body(), bearer=parts.realm.token("ria.one", aud="x"))
    call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "answer_filed"})
    with monkeypatch.context() as patch:
        patch.setattr(app.api, "entitled", lambda *args: True)
        call("ask-service", "POST", "/v1/sessions", json=session_body("eu-m002"), bearer=parts.realm.token("ria.one"))
    arun(app.api.record_release(parts.runtime))
    return ok


def test_case28_every_event_has_exactly_the_fields_of_section_6(call, parts, monkeypatch):
    busy_day(call, parts, monkeypatch)
    seen = {event["event_type"] for event in parts.audit.events}
    assert seen == set(EXPECTED)
    for event in parts.audit.events:
        ids, fields = EXPECTED[event["event_type"]]
        assert set(event["fields"]) == fields, event["event_type"]
        assert set(event["ids"]) <= ids, event["event_type"]
    refused = parts.audit.of_type("session.refused")
    assert {e["reason_code"] for e in refused} == {"not_entitled", "policy_denied"}
    assert all(e["outcome"] == "refused" for e in refused)
    # session.closed names its session; audit-service finds the opened event by it.
    [closed] = parts.audit.of_type("session.closed")
    [opened] = parts.audit.of_type("session.opened")
    assert closed["ids"]["session_id"] == opened["ids"]["session_id"] and closed["pair_of"] is None


def test_case26_no_event_and_no_log_line_holds_a_token_a_name_or_a_question_hash(call, parts, monkeypatch, capsys):
    body = session_body()
    token = parts.realm.token("ria.one")
    answer = call("ask-service", "POST", "/v1/sessions", json=body, bearer=token).json()
    busy_day(call, parts, monkeypatch)
    secrets_ = [token, answer["session_token"], body["question_hash"], "Ria One", "ria.one"]
    trail = json.dumps(parts.audit.events)
    logs = capsys.readouterr().out
    for secret in secrets_:
        assert secret not in trail
        assert secret not in logs
    assert token[:40] not in logs and answer["session_token"][:40] not in logs


def test_release_loaded_is_retried_until_the_audit_service_takes_it(parts):
    import app.api

    parts.audit.fail = True
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 3:
            parts.audit.fail = False

    arun(app.api.record_release(parts.runtime, sleep=sleep))
    assert pauses == [1.0, 2.0, 4.0]
    assert parts.runtime.released is True
    [event] = parts.audit.of_type("release.loaded")
    with open("/app/generated/release.json", encoding="utf-8") as handle:
        assert event["fields"]["release"] == json.load(handle)["release"]


def test_health_and_ready(call, parts):
    assert call(None, "GET", "/healthz").json() == {"status": "ok", "service": "session-service", "cell": "eu"}
    ready = call(None, "GET", "/readyz")
    checks = ready.json()["checks"]
    assert set(checks) == {"db", "keys", "identity", "policy", "audit"}
    assert checks["db"] and checks["keys"] and checks["identity"] and checks["policy"]
    assert checks["audit"] is False and ready.status_code == 503  # no audit-service in a unit test
    parts.store.up = False
    parts.realm.up = False
    checks = call(None, "GET", "/readyz").json()["checks"]
    assert checks["db"] is False


def test_the_database_away_leaves_the_jwks(call, parts):
    parts.store.up = False
    assert call("ask-service", "GET", "/v1/keycloak/jwks").status_code == 200
    assert error_code(call("query-api", "GET", "/v1/sessions/ses_" + "1" * 32 + "/state")) \
        == "platform_db_unavailable"


def test_an_unknown_path(call):
    assert error_code(call("ask-service", "GET", "/v1/anything")) == "not_found"


# ------------------------------------------------------------------ settings


REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "PLATFORM_DB_HOST", "IFP_PW_SESSION_OWNER", "IFP_PW_SESSION_APP",
            "KEYCLOAK_ISSUER", "KEYCLOAK_INTERNAL_URL", "PLATFORM_AUDIENCE", "OPA_URL", "AUDIT_URL"]


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_the_defaults_of_section_3(env):
    from app.config import load_settings

    settings = load_settings()
    assert (settings.platform_db_port, settings.db_name, settings.session_ttl_seconds, settings.build_test_ttl_seconds,
            settings.approval_max_auth_age_seconds, settings.approval_pending_seconds, settings.approval_use_seconds,
            settings.all_walls_window_seconds, settings.approval_token_ttl_seconds,
            settings.keycloak_jwks_cache_seconds) == (5432, "session", 600, 900, 900, 1800, 600, 1800, 120, 600)


@pytest.mark.parametrize("name,value", [
    ("IFP_SERVICE", "some-other-service"), ("PLATFORM_AUDIENCE", "ifp-platform-us"), ("IFP_CELL", "global"),
    ("SESSION_TTL_SECONDS", "601"), ("BUILD_TEST_TTL_SECONDS", "0"), ("OPA_URL", "opa-eu:8181"),
    ("PLATFORM_DB_PORT", "70000"),
])
def test_a_wrong_setting_is_named(env, monkeypatch, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    if name == "IFP_CELL":
        monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_secrets_are_not_printed(env):
    from app.config import load_settings

    assert env["IFP_PW_SESSION_OWNER"] not in repr(load_settings())


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["AUDIT_URL"]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting AUDIT_URL" in result.stderr
    assert "Traceback" not in result.stderr


# ------------------------------------------------------------------ the start-up work


def test_the_start_stops_plainly_without_keys(env, tmp_path, monkeypatch):
    from app.config import load_settings
    from app.startup import StartProblem, read_keys

    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path))
    with pytest.raises(StartProblem) as stopped:
        read_keys(load_settings())
    assert "keys-init" in str(stopped.value)


def test_the_start_reads_the_generated_files(env, keys):
    from app.config import load_settings
    from app.startup import read_generated, read_keys

    settings = load_settings()
    assert read_keys(settings).find("eu.session-service.session") is not None
    policy, release = read_generated(settings)
    assert policy.registered_systems() == ["sample-dashboard"]
    assert policy.system_clients() == ["sys-sample-dashboard"]
    assert release["release"]


def test_wrong_generated_files_stop_the_start(tmp_path):
    from app.policydata import PolicyDataProblem, load_policy

    with pytest.raises(PolicyDataProblem) as stopped:
        load_policy("eu", str(tmp_path / "data.json"))
    assert "data.json is missing" in str(stopped.value)
    (tmp_path / "data.json").write_text(json.dumps({"ifp": {"wall_scopes": {}, "walls": {}}}))
    with pytest.raises(PolicyDataProblem):
        load_policy("eu", str(tmp_path / "data.json"))
    with open("/app/generated/policy/data.json", encoding="utf-8") as handle:
        data = json.load(handle)
    (tmp_path / "data.json").write_text(json.dumps(data))
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    with pytest.raises(PolicyDataProblem) as stopped:
        load_policy("eu", str(tmp_path / "data.json"), str(contracts))
    assert "differ" in str(stopped.value)


def test_the_release_file_missing_stops_the_start(tmp_path):
    from app.release import ReleaseProblem, load_release

    with pytest.raises(ReleaseProblem) as stopped:
        load_release(str(tmp_path / "release.json"))
    assert "release.json is missing" in str(stopped.value)


def test_the_migration_file_is_named_and_numbered():
    files = sorted(os.listdir("/app/migrations"))
    assert files == ["0001_session.sql"]
    text = open("/app/migrations/0001_session.sql", encoding="utf-8").read()
    for name in ("ses.session", "ses.approval", "GRANT SELECT, INSERT ON ses.session"):
        assert name in text
    assert "DELETE" not in text.split("-- session_app gets no DELETE")[1]


def test_the_environment_of_the_topology(env):
    assert env == ENV
