"""The start of the agents instance: keys, generated files, the engine setting (level L1)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import ENV_OF_MODE, KeyVolume

CHECKS = "/app/checks"


def run_start(env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=env, capture_output=True,
                          text=True, timeout=60)


def base_env(tmp_path) -> dict:
    env = {name: value for name, value in os.environ.items() if name.startswith(("PATH", "HOME", "LANG", "PYTHON"))}
    env.update(ENV_OF_MODE["agents"])
    env["IFP_KEYS_DIR"] = str(tmp_path / "keys")
    env["BUILD_CREDS_DIR"] = str(tmp_path)
    return env


def test_without_its_keys_the_instance_does_not_start(tmp_path):
    result = run_start(base_env(tmp_path))
    assert result.returncode == 1
    assert "query-api cannot start:" in result.stderr and "keys-init" in result.stderr
    assert "Traceback" not in result.stderr


def test_without_its_envelope_key_the_instance_does_not_start(tmp_path):
    keys = KeyVolume(str(tmp_path / "keys"))
    os.remove(os.path.join(keys.folder, "own", "envelope.key"))
    result = run_start(base_env(tmp_path))
    assert result.returncode == 1 and "query-api cannot start:" in result.stderr
    assert "Traceback" not in result.stderr


def test_with_its_keys_and_files_the_instance_starts(tmp_path):
    KeyVolume(str(tmp_path / "keys"))
    result = run_start(base_env(tmp_path))
    assert result.returncode == 0, result.stderr
    prepared = [json.loads(line) for line in result.stdout.splitlines() if '"start_prepared"' in line]
    assert prepared and prepared[0]["detail"]["contracts"] == ["client", "ops", "research", "risk", "trading"]
    assert prepared[0]["detail"]["engine"] == "ontop"


def test_case_35_translated_sql_without_stored_sql_does_not_start(tmp_path):
    """The image's generated files carry the stored SQL of every graph template (branch 26), so
    one template's member is removed in a copy of them; the start reads that copy."""
    import shutil

    KeyVolume(str(tmp_path / "keys"))
    copy = tmp_path / "generated"
    shutil.copytree("/app/generated", copy)
    path = copy / "templates" / "risk" / "fund_holding_weight.json"
    template = json.loads(path.read_text())
    del template["translated_sql"]
    path.write_text(json.dumps(template))
    env = base_env(tmp_path)
    env["QUERY_ENGINE"] = "translated_sql"
    code = ("import app.generated as g; g.GENERATED_DIR = %r; import app.startup as s; "
            "s.read_generated.__defaults__ = (g.GENERATED_DIR,); s.build_runtime.__defaults__ = (g.GENERATED_DIR,); "
            "import app.main" % str(copy))
    result = subprocess.run([sys.executable, "-c", code], cwd="/app", env=env, capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 2, result.stderr
    assert "QUERY_ENGINE is translated_sql" in result.stderr and "Traceback" not in result.stderr
    assert '"template_without_sql"' in result.stdout and "risk/fund_holding_weight" in result.stdout


def test_case_35_translated_sql_with_the_images_files_starts(tmp_path):
    KeyVolume(str(tmp_path / "keys"))
    env = base_env(tmp_path)
    env["QUERY_ENGINE"] = "translated_sql"
    result = run_start(env)
    assert result.returncode == 0, result.stderr
    prepared = [json.loads(line) for line in result.stdout.splitlines() if '"start_prepared"' in line]
    assert prepared and prepared[0]["detail"]["engine"] == "translated_sql"


@pytest.mark.parametrize("name,value", [("QUERY_ENGINE", "sparql"), ("QUERY_TIMEOUT_SECONDS", "0"),
                                        ("BUILD_DB_POOL_MAX", "9")])
def test_a_wrong_optional_setting_is_named(tmp_path, name, value):
    KeyVolume(str(tmp_path / "keys"))
    env = base_env(tmp_path)
    env[name] = value
    result = run_start(env)
    assert result.returncode != 0 and name in result.stderr and "Traceback" not in result.stderr


def test_the_defaults_of_section_3(set_env):
    from app.config import load_settings

    set_env("agents")
    settings = load_settings()
    assert (settings.query_engine, settings.query_timeout_seconds, settings.build_db_pool_max,
            settings.live_fresh_seconds, settings.mcp_allowed_hosts) == ("ontop", 20, 4, 60, "*")


def test_the_image_holds_the_generated_files_of_section_2():
    for path in ("contracts/risk.json", "templates/risk/factor_exposure_changes.json",
                 "templates/_platform/identity_probe.json", "openapi/risk.openapi.json", "mcp/risk.tools.json",
                 "policy/data.json", "release.json", "catalog/glossary.json"):
        assert os.path.isfile(os.path.join("/app/generated", path)), path
    # the expected answers stay with the builder (generated-layout.md 4.5)
    assert not os.path.exists("/app/generated/questions")


def test_the_slice_checks_expected_answer_is_the_builders_test_form():
    """checks/slice_check.py carries the expected answer of risk-slice; it must be the entry of
    generated/questions/risk.tests.json (the test form, which the run-time image does not hold)."""
    sys.path.insert(0, CHECKS)
    import slice_check

    form = json.load(open("/opt/test-data/questions/risk.tests.json"))
    entry = [q for q in form["questions"] if q["id"] == "risk-slice"][0]
    expect = entry["expect"]
    assert slice_check.OPERATION == expect["operation"] == "factor_exposure_changes"
    assert slice_check.PARAMETERS == {"portfolio": expect["parameters"]["portfolio"].replace("{CELL}", "EU")}
    assert slice_check.EXPECTED_FACTS == [fact["values"] for fact in expect["facts"]]
    assert slice_check.FACT_COUNT == expect["fact_count"]
    assert slice_check.MUST_NOT_CONTAIN == [m.replace("{CELL}", "EU") for m in expect["must_not_contain"]]
