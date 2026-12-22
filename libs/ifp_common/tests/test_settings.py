from typing import Literal

import pydantic
import pytest

from ifp_common import settings
from ifp_common.settings import BaseSettings, SettingsError


class Example(BaseSettings):
    audit_url: str
    slot_count: int
    mode: Literal["a", "b"] = "a"
    ifp_pw_example_app: pydantic.SecretStr | None = None


def test_load_reads_upper_snake_into_lower_snake(monkeypatch):
    monkeypatch.setenv("AUDIT_URL", "http://audit-service-eu:8000")
    monkeypatch.setenv("SLOT_COUNT", "10")
    loaded = settings.load(Example)
    assert loaded.ifp_cell == "eu"
    assert loaded.ifp_region == "EU"
    assert loaded.ifp_service == "unit-test"
    assert loaded.ifp_keys_dir == "/run/ifp/keys"
    assert loaded.ifp_log_level == "info"
    assert loaded.audit_url == "http://audit-service-eu:8000"
    assert loaded.slot_count == 10
    assert loaded.mode == "a"


def test_global_services_use_cell_global(monkeypatch):
    monkeypatch.setenv("IFP_CELL", "global")
    monkeypatch.setenv("IFP_REGION", "GLOBAL")
    assert settings.load(BaseSettings).ifp_cell == "global"


@pytest.mark.parametrize("name", ["IFP_CELL", "IFP_REGION", "IFP_SERVICE"])
def test_the_three_common_variables_are_required(monkeypatch, capsys, name):
    monkeypatch.delenv(name)
    with pytest.raises(SettingsError) as stopped:
        settings.load(BaseSettings)
    assert name in stopped.value.message
    assert "missing required setting" in stopped.value.message


def test_missing_variables_are_all_named_at_once(capsys):
    with pytest.raises(SettingsError) as stopped:
        settings.load(Example)
    assert "AUDIT_URL" in stopped.value.message
    assert "SLOT_COUNT" in stopped.value.message


def test_settings_error_stops_the_process():
    # SystemExit with a text: Python prints the text on stderr and exits with code 1.
    assert issubclass(SettingsError, SystemExit)
    assert SettingsError("plain message").code == "plain message"


def test_an_empty_value_counts_as_not_set(monkeypatch, capsys):
    monkeypatch.setenv("AUDIT_URL", "   ")
    monkeypatch.setenv("SLOT_COUNT", "10")
    with pytest.raises(SettingsError) as stopped:
        settings.load(Example)
    assert "AUDIT_URL" in stopped.value.message


def test_a_wrong_kind_of_value_is_named_but_never_shown(monkeypatch, capsys):
    monkeypatch.setenv("AUDIT_URL", "http://audit-service-eu:8000")
    monkeypatch.setenv("SLOT_COUNT", "secret-looking-value")
    with pytest.raises(SettingsError) as stopped:
        settings.load(Example)
    assert "SLOT_COUNT" in stopped.value.message
    assert "secret-looking-value" not in stopped.value.message
    assert "secret-looking-value" not in capsys.readouterr().out


def test_a_value_outside_the_allowed_list_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("AUDIT_URL", "http://audit-service-eu:8000")
    monkeypatch.setenv("SLOT_COUNT", "10")
    monkeypatch.setenv("MODE", "c")
    with pytest.raises(SettingsError) as stopped:
        settings.load(Example)
    assert "MODE" in stopped.value.message


@pytest.mark.parametrize(
    "name,value",
    [
        ("IFP_CELL", "mars"),
        ("IFP_REGION", "US"),  # does not match cell eu
        ("IFP_SERVICE", "Not A Name"),
        ("IFP_LOG_LEVEL", "loud"),
    ],
)
def test_common_variables_are_checked(monkeypatch, capsys, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as stopped:
        settings.load(BaseSettings)
    assert name in stopped.value.message


def test_a_failed_load_writes_one_json_log_line(log_lines):
    with pytest.raises(SettingsError):
        settings.load(Example)
    lines = log_lines()
    assert len(lines) == 1
    assert lines[0]["event"] == "settings_invalid"
    assert lines[0]["level"] == "error"
    assert lines[0]["detail"]["missing"] == ["AUDIT_URL", "SLOT_COUNT"]


def test_secrets_are_not_printed(monkeypatch):
    monkeypatch.setenv("AUDIT_URL", "http://audit-service-eu:8000")
    monkeypatch.setenv("SLOT_COUNT", "10")
    monkeypatch.setenv("IFP_PW_EXAMPLE_APP", "demo-eu-example-app")
    loaded = settings.load(Example)
    assert "demo-eu-example-app" not in repr(loaded)
    assert "demo-eu-example-app" not in str(loaded)
    assert loaded.ifp_pw_example_app.get_secret_value() == "demo-eu-example-app"


def test_settings_cannot_be_changed_after_loading():
    loaded = settings.load(BaseSettings)
    with pytest.raises(pydantic.ValidationError):
        loaded.ifp_cell = "us"


def test_db_password_reads_ifp_pw_role(monkeypatch):
    monkeypatch.setenv("IFP_PW_SESSION_APP", "demo-eu-session-app")
    assert settings.db_password("session_app") == "demo-eu-session-app"


def test_db_password_missing_stops_the_process(capsys):
    with pytest.raises(SettingsError) as stopped:
        settings.db_password("session_app")
    assert "IFP_PW_SESSION_APP" in stopped.value.message


def test_db_password_refuses_a_bad_role_name():
    with pytest.raises(ValueError):
        settings.db_password("session-app; drop")
