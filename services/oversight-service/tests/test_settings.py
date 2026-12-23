"""Settings and start-up of oversight-service (api/oversight-service.md, sections 2, 3, 5.12)."""

import os
import subprocess
import sys

import pytest

from conftest import ENV, KeyVolume, fresh_app_modules

REQUIRED = list(ENV)


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, name, monkeypatch):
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
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_the_defaults_of_section_3(env):
    from app.config import load_settings

    settings = load_settings()
    assert (settings.keycloak_jwks_cache_seconds, settings.execute_attempts, settings.role_gate) == (600, 3, "on")


@pytest.mark.parametrize("name,value", [("EXECUTE_ATTEMPTS", "0"), ("ROLE_GATE", "maybe"),
                                        ("KEYCLOAK_JWKS_CACHE_SECONDS", "x"), ("SESSION_URL", "session-service")])
def test_a_wrong_setting_is_named(env, monkeypatch, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_without_its_keys_the_service_does_not_start(env):
    fresh_app_modules()
    from app.config import load_settings
    from app.startup import build_runtime

    with pytest.raises(SystemExit) as stopped:
        build_runtime(load_settings())
    assert "cannot start" in str(stopped.value) and "keys-init" in str(stopped.value)


def test_without_the_envelope_key_of_steward_query_the_service_does_not_start(env, tmp_path):
    KeyVolume(str(tmp_path / "keys"), without=("eu.steward-query.envelope",))
    fresh_app_modules()
    from app.config import load_settings
    from app.startup import build_runtime

    with pytest.raises(SystemExit) as stopped:
        build_runtime(load_settings())
    assert "envelope key of steward-query" in str(stopped.value)


def test_with_its_keys_and_files_the_service_starts(env, tmp_path):
    KeyVolume(str(tmp_path / "keys"))
    fresh_app_modules()
    from app.config import load_settings
    from app.startup import build_runtime

    rt = build_runtime(load_settings())
    assert sorted(rt.generated.contracts) == sorted(name[:-5] for name in os.listdir("/app/generated/contracts"))
    assert rt.generated.role_flag(["compliance-officer"], "oversight") is True
    assert rt.generated.role_flag(["data-steward"], "oversight") is False


def test_the_image_holds_the_generated_files_of_section_2():
    for path in ("/app/generated/policy/data.json", "/app/generated/release.json", "/app/generated/contracts"):
        assert os.path.exists(path), path
    assert not os.path.exists("/app/generated/templates")  # nothing it does not use
