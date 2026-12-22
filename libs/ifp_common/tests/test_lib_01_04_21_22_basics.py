"""Test plan cases LIB-01 to LIB-04, LIB-21 and LIB-22 (docs/test-plans/shared-library.md).

The older test files (test_settings, test_logging, test_errors_health_app) cover the same
parts in more detail; the tests here carry the case ids.
"""

import importlib.metadata
import os
import re
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from ifp_common import settings
from ifp_common.app import create_app
from ifp_common.errors import IfpError
from ifp_common.logging import CONTENT_FIELDS, log_event
from ifp_common.settings import BaseSettings

# ---------------------------------------------------------------- LIB-01 settings


def test_lib_01_a_missing_required_setting_stops_the_start_and_names_the_variable():
    code = (
        "from ifp_common import settings\n"
        "class S(settings.BaseSettings):\n"
        "    audit_url: str\n"
        "settings.load(S)\n"
    )
    env = {"PATH": os.environ["PATH"], "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "query-api"}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0
    assert "AUDIT_URL" in done.stderr
    assert "Traceback" not in done.stderr  # a plain message, not a stack trace


def test_lib_01_every_missing_common_variable_is_named(monkeypatch):
    for name in ("IFP_CELL", "IFP_REGION", "IFP_SERVICE"):
        monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        settings.load(BaseSettings)
    assert stopped.value.code not in (0, None)
    for name in ("IFP_CELL", "IFP_REGION", "IFP_SERVICE"):
        assert name in str(stopped.value)


# ---------------------------------------------------------------- LIB-02, LIB-03 logs


def test_lib_02_an_event_with_ids_is_one_line_of_json_with_the_fixed_fields(capsys, log_lines):
    log_event("query.closed", ids={"session_id": "ses_" + "a" * 32, "run_id": "run_" + "b" * 32}, status=200, ms=41)
    out = capsys.readouterr().out
    assert out.endswith("\n") and out.count("\n") == 1
    import json

    line = json.loads(out)
    assert list(line) == ["time", "service", "cell", "level", "event", "ids", "detail"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", line["time"])
    assert (line["service"], line["cell"], line["level"], line["event"]) == ("unit-test", "eu", "info", "query.closed")
    assert line["ids"] == {"session_id": "ses_" + "a" * 32, "run_id": "run_" + "b" * 32}
    assert line["detail"] == {"status": 200, "ms": 41}


@pytest.mark.parametrize("name", ["question", "answer", "prompt", "facts"])
def test_lib_03_a_content_field_is_dropped_and_a_warning_is_logged(name, capsys, log_lines):
    log_event("turn.done", **{name: "What is the weight of Cobalt?", "status": 200})
    out = capsys.readouterr().out
    assert "Cobalt" not in out  # the value is nowhere, not even in the warning
    import json

    lines = [json.loads(line) for line in out.splitlines()]
    warning = [line for line in lines if line["event"] == "log_field_dropped"]
    kept = [line for line in lines if line["event"] == "turn.done"]
    assert len(warning) == 1 and warning[0]["level"] == "warning"
    assert warning[0]["detail"] == {"fields": [name], "in_event": "turn.done"}
    assert len(kept) == 1 and kept[0]["detail"] == {"status": 200}


def test_lib_03_content_names_are_dropped_from_ids_too_and_whatever_their_case(capsys):
    log_event("x", ids={"Question": "why?", "session_id": "ses_" + "a" * 32}, Token="eyJ...", PROMPT=["a", {"b": 1}])
    out = capsys.readouterr().out
    assert "why?" not in out and "eyJ" not in out
    import json

    lines = [json.loads(line) for line in out.splitlines()]
    assert lines[0]["event"] == "log_field_dropped"
    assert lines[0]["detail"]["fields"] == ["PROMPT", "Question", "Token"]
    assert lines[1]["ids"] == {"session_id": "ses_" + "a" * 32} and lines[1]["detail"] == {}


def test_lib_03_the_warning_is_written_even_when_the_line_itself_is_below_the_level(log_lines):
    log_event("x", "debug", answer="42")
    lines = log_lines()
    assert [line["event"] for line in lines] == ["log_field_dropped"]


def test_lib_03_the_names_of_the_plan_are_in_the_list():
    assert {"question", "answer", "prompt", "facts"} <= CONTENT_FIELDS


# ---------------------------------------------------------------- LIB-04 errors

STANDARD_ERRORS = [
    (401, "assertion_missing"), (401, "assertion_invalid"), (401, "assertion_expired"),
    (401, "assertion_wrong_audience"), (401, "assertion_replayed"), (403, "wrong_cell"),
    (403, "caller_not_allowed"), (401, "session_missing"), (401, "session_invalid"),
    (401, "session_expired"), (401, "session_closed"), (403, "session_wrong_audience"),
    (403, "session_holder_mismatch"), (403, "not_entitled"), (403, "policy_denied"),
    (404, "not_found"), (405, "method_not_allowed"), (422, "validation_failed"),
    (500, "internal_error"), (503, "policy_unavailable"), (503, "audit_unavailable"),
    (503, "session_state_unavailable"), (503, "identity_unavailable"), (503, "registry_api_unavailable"),
]


@pytest.mark.parametrize("status,code", STANDARD_ERRORS)
def test_lib_04_each_standard_error_has_the_one_body_and_its_status(status, code):
    app = create_app(settings.load(BaseSettings))
    audit_ref = "evt_" + "5" * 32

    @app.get("/v1/refuse")
    async def refuse():
        raise IfpError(status, code, "A plain sentence.", audit_ref)

    response = TestClient(app).get("/v1/refuse")
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": "A plain sentence.", "audit_ref": audit_ref}}


def test_lib_04_audit_ref_is_null_when_no_event_was_written():
    assert IfpError(403, "policy_denied", "No.").body() == {
        "error": {"code": "policy_denied", "message": "No.", "audit_ref": None}
    }


# ---------------------------------------------------------------- LIB-21 health


def test_lib_21_healthz_stays_200_and_readyz_turns_503_when_a_dependency_is_unreachable():
    reachable = {"audit_db": True}

    async def audit_db() -> bool:
        if not reachable["audit_db"]:
            raise ConnectionError("no route to host")
        return True

    client = TestClient(create_app(settings.load(BaseSettings), ready_checks={"audit_db": audit_db}))
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/readyz").json() == {"status": "ready", "checks": {"audit_db": True}}

    reachable["audit_db"] = False
    assert client.get("/healthz").status_code == 200
    assert client.get("/healthz").json() == {"status": "ok", "service": "unit-test", "cell": "eu"}
    answer = client.get("/readyz")
    assert answer.status_code == 503
    assert answer.json() == {"status": "not_ready", "checks": {"audit_db": False}}


def test_lib_21_an_informational_check_is_reported_but_never_changes_the_status():
    async def yes() -> bool:
        return True

    async def no() -> bool:
        return False

    app = create_app(
        settings.load(BaseSettings),
        ready_checks={"session_service": yes, "local_model": no},
        informational=frozenset({"local_model"}),
    )
    answer = TestClient(app).get("/readyz")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ready", "checks": {"session_service": True, "local_model": False}}

    with pytest.raises(ValueError):
        create_app(settings.load(BaseSettings), ready_checks={"a": yes}, informational=frozenset({"b"}))


# ---------------------------------------------------------------- LIB-22 the base image

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)==([0-9][A-Za-z0-9_.!+-]*)$")


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins(path: str) -> dict[str, str]:
    pins = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = _PIN.match(line)
            assert match, f"{path}: not an exact pin: {line}"
            pins[_normal(match.group(1))] = match.group(2)
    return pins


def test_lib_22_the_image_runs_as_user_and_group_10001():
    assert os.getuid() == 10001
    assert os.getgid() == 10001
    assert os.getgroups() in ([], [10001])


def test_lib_22_the_package_is_importable_with_every_module():
    import ifp_common
    from ifp_common import (  # noqa: F401
        app, assertion, audit, clock, deps, envelope, errors, hashes, health, http, ids, keys,
        logging, migrate, release, request_id, session, settings, stub, walls,
    )

    assert ifp_common.__version__ == importlib.metadata.version("ifp-common")


def test_lib_22_every_dependency_is_pinned_and_installed_at_its_pinned_version():
    run_time = _pins("/opt/ifp/requirements.txt")
    test_only = _pins("/opt/ifp/requirements-test.txt")
    assert not set(run_time) & set(test_only)
    pinned = {**run_time, **test_only}
    for name, version in pinned.items():
        assert importlib.metadata.version(name) == version, name
    installed = {_normal(dist.metadata["Name"]) for dist in importlib.metadata.distributions()}
    assert installed - set(pinned) <= {"pip", "ifp-common"}, "a package is installed that no list pins"


def test_lib_22_jobs_can_use_tokens_and_keys_without_loading_the_web_framework():
    code = (
        "import sys\n"
        "import ifp_common.assertion, ifp_common.session, ifp_common.envelope, ifp_common.keys\n"
        "import ifp_common.walls, ifp_common.hashes, ifp_common.migrate\n"
        "loaded = [m for m in ('fastapi', 'starlette', 'pydantic', 'httpx', 'psycopg', 'jwt') if m in sys.modules]\n"
        "print(','.join(loaded))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ""
