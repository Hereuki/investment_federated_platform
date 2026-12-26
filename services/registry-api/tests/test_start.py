"""Settings, policy data, generated files, and the start that stops with a plain sentence."""

import json
import os
import subprocess
import sys

import pytest

from conftest import ENV, POLICY_DATA, RELEASE

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "PLATFORM_DB_HOST", "IFP_PW_REGISTRY_OWNER",
            "IFP_PW_REGISTRY_APP", "AUDIT_URL"]


# ------------------------------------------------------------------ settings


def test_the_settings_of_the_topology_are_read():
    from app.config import load_settings

    settings = load_settings()
    assert settings.platform_db_host == "platform-db-eu"
    assert settings.platform_db_port == 5432
    assert settings.db_name == "registry"
    assert settings.registry_slot_count == 10
    assert settings.audit_url == "http://audit-service-eu:8000"


def test_the_defaults_of_the_contract(monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv("DB_NAME")
    monkeypatch.delenv("REGISTRY_SLOT_COUNT")
    settings = load_settings()
    assert (settings.db_name, settings.registry_slot_count, settings.platform_db_port) == ("registry", 10, 5432)


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(monkeypatch, name):
    from ifp_common.settings import SettingsError

    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SettingsError) as stopped:
        load_settings()
    assert name in stopped.value.message


@pytest.mark.parametrize("name,value", [
    ("IFP_SERVICE", "catalog-api"), ("IFP_CELL", "global"), ("REGISTRY_SLOT_COUNT", "0"),
    ("REGISTRY_SLOT_COUNT", "100"), ("REGISTRY_SLOT_COUNT", "ten"), ("PLATFORM_DB_PORT", "70000"),
    ("AUDIT_URL", "audit-service-eu:8000"),
])
def test_a_wrong_setting_is_refused_and_named(monkeypatch, name, value):
    from ifp_common.settings import SettingsError

    from app.config import load_settings

    monkeypatch.setenv(name, value)
    if name == "IFP_CELL":
        monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SettingsError) as stopped:
        load_settings()
    assert name in stopped.value.message


def test_secrets_are_not_printed():
    from app.config import load_settings

    shown = repr(load_settings()) + str(load_settings())
    assert ENV["IFP_PW_REGISTRY_OWNER"] not in shown and ENV["IFP_PW_REGISTRY_APP"] not in shown


def test_a_missing_setting_stops_the_start_with_a_plain_sentence():
    env = {name: value for name, value in os.environ.items() if name != "PLATFORM_DB_HOST"}
    done = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    assert "PLATFORM_DB_HOST" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_key_folder_that_is_missing_stops_the_start_with_a_plain_sentence(tmp_path):
    env = dict(os.environ, IFP_KEYS_DIR=str(tmp_path / "no-keys"))
    done = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    assert "registry-api cannot start" in done.stderr and "keys-init" in done.stderr
    assert "Traceback" not in done.stderr


# ------------------------------------------------------------------ policy data


def test_the_policy_data_gives_the_scopes_of_this_cell_the_projections_and_the_caps(policy):
    assert policy.scope_ids() == ["eu-all", "eu-m001", "eu-m002", "eu-public", "eu-rl01"]
    assert policy.projections == {"research", "risk", "client", "trading", "ops"}
    assert policy.requested_build_ttl_hours == 24
    assert policy.requested_builds_per_person_per_day == 3
    assert policy.slots_per_cell == 10
    assert policy.build_row_cap == 50000
    assert policy.scope("eu-m001").walls == {"M-EU-001"}
    assert policy.scope("eu-all").all_walls is True


@pytest.mark.parametrize("scope_id", [
    "us-m001",                # the other cell
    "eu-m003",                # not registered
    "eu-m001,eu-m002",        # two scopes in one text
    "eu-m001 eu-m002",
    "EU-M001",
    "",
    None,
    ["eu-m001", "eu-m002"],
])
def test_a_scope_of_the_other_cell_an_unknown_one_and_a_union_are_no_scope(policy, scope_id):
    assert policy.scope(scope_id) is None


def test_the_placeholder_policy_data_of_the_skeleton_is_accepted_and_registers_nothing():
    from app.policy import from_document

    policy = from_document({"ifp": {}}, "eu")
    assert policy.is_empty() and policy.scope_ids() == [] and policy.projections == frozenset()
    assert policy.requested_build_ttl_hours == 24 and policy.requested_builds_per_person_per_day == 3
    assert policy.slots_per_cell is None
    assert policy.build_row_cap == 50000  # the platform cap of data-model.md, 3.3, when the file names none
    assert policy.scope("eu-m001") is None


def test_missing_policy_data_is_a_plain_sentence_with_the_file_name(tmp_path):
    from app.policy import PolicyDataProblem, load_policy

    path = str(tmp_path / "data.json")
    with pytest.raises(PolicyDataProblem) as problem:
        load_policy("eu", path)
    assert path in str(problem.value) and "missing" in str(problem.value)


@pytest.mark.parametrize("document", [
    "not json at all",
    json.dumps([]),
    json.dumps({"other": {}}),
    json.dumps({"ifp": {"contracts": {"risk": {}}}}),
    json.dumps({"ifp": {"caps": {"requested_build_ttl_hours": 0}}}),
    json.dumps({"ifp": {"caps": {"requested_builds_per_person_per_day": "3"}}}),
    json.dumps({"ifp": {"caps": {"build_row_cap": 0}}}),
    json.dumps({"ifp": {"caps": {"build_row_cap": 50000.5}}}),
    json.dumps({"ifp": {"wall_scopes": {"eu-m001": {"cell": "us", "region": "US", "slug": "m001", "walls": []}}}}),
    json.dumps({"ifp": {"wall_scopes": {"eu-m001": {"cell": "eu", "region": "EU", "slug": "m001",
                                                     "walls": ["M-US-001"]}},
                        "walls": {"M-US-001": {"cell": "us"}}}}),
])
def test_policy_data_that_contradicts_itself_is_refused(tmp_path, document):
    from app.policy import PolicyDataProblem, load_policy

    path = tmp_path / "data.json"
    path.write_text(document)
    with pytest.raises(PolicyDataProblem) as problem:
        load_policy("eu", str(path))
    assert str(path) in str(problem.value)


def test_a_slot_count_that_differs_from_the_policy_cap_stops_the_start(monkeypatch):
    from app.config import load_settings
    from app.startup import StartProblem, read_policy

    monkeypatch.setenv("REGISTRY_SLOT_COUNT", "9")
    with pytest.raises(StartProblem) as stopped:
        read_policy(load_settings(), POLICY_DATA)
    assert "REGISTRY_SLOT_COUNT" in stopped.value.message and "slots_per_cell" in stopped.value.message


# One pool from branch 54 (api/registry-api.md, section 3): every slot of the cell is inside the cap,
# so REGISTRY_SLOT_COUNT must equal caps.slots_per_cell (10: 8 live + 2 spare).
def test_reg_25a_the_slot_count_of_one_pool_is_the_policy_cap(monkeypatch):
    from app.config import load_settings
    from app.startup import read_policy

    monkeypatch.setenv("REGISTRY_SLOT_COUNT", "10")
    settings = load_settings()
    policy = read_policy(settings, POLICY_DATA)
    assert policy.slots_per_cell == 10 == settings.registry_slot_count


@pytest.mark.parametrize("count", ["2", "8", "11", "12"])
def test_reg_25a_a_slot_count_other_than_the_cap_stops_the_start(monkeypatch, count):
    """The states of the migration (an Ontop pool of 2, the Neo4j pool of 12 at a gate) are gone."""
    from app.config import load_settings
    from app.startup import StartProblem, read_policy

    monkeypatch.setenv("REGISTRY_SLOT_COUNT", count)
    with pytest.raises(StartProblem) as stopped:
        read_policy(load_settings(), POLICY_DATA)
    assert "REGISTRY_SLOT_COUNT" in stopped.value.message and "slots_per_cell" in stopped.value.message


def test_reg_25a_the_settings_of_two_pools_are_gone():
    """REGISTRY_GRAPH_SLOT_COUNT and REGISTRY_ENGINE_<PROJECTION> went in branch 54."""
    from app.config import Settings

    fields = set(Settings.model_fields)
    assert "registry_graph_slot_count" not in fields
    assert not [name for name in fields if name.startswith("registry_engine_")]


def test_the_standing_builds_are_read_with_their_projections(policy):
    assert sorted(policy.standing_projections) == sorted(
        ["research", "research", "risk", "risk", "client", "client", "trading", "ops"])


def test_a_standing_build_of_an_agent_without_a_contract_is_refused(tmp_path):
    from app.policy import PolicyDataProblem, load_policy

    path = tmp_path / "data.json"
    path.write_text(json.dumps({"ifp": {"standing_builds": [{"agent": "ghost", "scope": "public"}]}}))
    with pytest.raises(PolicyDataProblem) as problem:
        load_policy("eu", str(path))
    assert "ghost" in str(problem.value)


def test_the_image_holds_the_policy_data_of_the_repository():
    """generated-layout.md, 7.1: the image copies generated/policy/data.json."""
    from app.policy import load_policy

    load_policy("eu")  # /app/generated/policy/data.json: must be there and be usable


# ------------------------------------------------------------------ release.json (not generated yet)


def test_the_release_fingerprint_is_read_from_a_fixture():
    from app.generated import load_release

    document = load_release(RELEASE)
    assert document["release"].startswith("sha256:") and set(document["parts"]) >= {"policy", "contracts"}


def test_a_missing_release_fingerprint_fails_with_a_sentence_that_names_the_file(tmp_path):
    from app.generated import GeneratedFileProblem, load_release

    path = str(tmp_path / "release.json")
    with pytest.raises(GeneratedFileProblem) as problem:
        load_release(path)
    assert problem.value.missing is True
    assert path in str(problem.value) and "missing" in str(problem.value) and "release.loaded" in str(problem.value)


@pytest.mark.parametrize("content", ["", "{", "[]", json.dumps({"release": "abc"}),
                                      json.dumps({"release": "nothash", "ontology_version": "1", "compiler_version": "1",
                                                  "parts": {}, "contract_versions": {}})])
def test_a_release_fingerprint_that_is_not_one_is_refused(tmp_path, content):
    from app.generated import GeneratedFileProblem, load_release

    path = tmp_path / "release.json"
    path.write_text(content)
    with pytest.raises(GeneratedFileProblem) as problem:
        load_release(str(path))
    assert problem.value.missing is False and str(path) in str(problem.value)
