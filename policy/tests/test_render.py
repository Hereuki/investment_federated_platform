"""The rendered policy data and bundle (generated-layout.md, 7.8; api/opa-policy.md, 10)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

import render_bundle
from conftest import ROOT, load_yaml

BUNDLE_FILES = {
    "data.json",
    "bundle/.manifest",
    "bundle/data.json",
    "bundle/ifp/session.rego",
    "bundle/ifp/query.rego",
    "bundle/ifp/model.rego",
    "bundle/ifp/build.rego",
    "bundle/system/authz.rego",
}


def test_the_bundle_holds_exactly_the_files_of_the_layout(rendered):
    assert set(rendered) == BUNDLE_FILES


def test_no_test_file_goes_into_the_bundle(rendered):
    assert not [path for path in rendered if path.endswith("_test.rego")]


def test_data_json_is_the_same_bytes_in_both_places(rendered):
    assert rendered["data.json"] == rendered["bundle/data.json"]


def test_c13_15_manifest_roots_and_revision(rendered):
    manifest = json.loads(rendered["bundle/.manifest"])
    assert manifest["roots"] == ["ifp", "system"]
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", manifest["revision"])


def test_the_rule_files_are_the_sources_unchanged(rendered):
    for source, target in render_bundle.REGO_FILES.items():
        assert rendered[target] == (ROOT / "policy" / "rego" / source).read_bytes()


def test_every_rule_file_has_its_package(rendered):
    packages = {
        "bundle/ifp/session.rego": "ifp.session",
        "bundle/ifp/query.rego": "ifp.query",
        "bundle/ifp/model.rego": "ifp.model",
        "bundle/ifp/build.rego": "ifp.build",
        "bundle/system/authz.rego": "system.authz",
    }
    for path, package in packages.items():
        assert rendered[path].decode("ascii").splitlines()[0] == f"package {package}"


def test_no_rule_reaches_outside_input_and_data(rendered):
    # api/opa-policy.md, 10: no http.send, no opa.runtime, no environment.
    for path, content in rendered.items():
        if path.endswith(".rego"):
            text = content.decode("ascii")
            for word in ("http.send", "opa.runtime", "net.lookup", "env"):
                assert not re.search(rf"\b{re.escape(word)}\b", text), (path, word)


def test_the_data_holds_every_key_of_the_layout(policy_data):
    assert set(policy_data) == {
        "caps", "contracts", "model_routing", "purposes", "role_agents",
        "standing_builds", "wall_scopes", "walls",
    }


def test_caps_are_the_twenty_numbers_of_caps_yaml(policy_data):
    assert policy_data["caps"] == load_yaml("policy/caps.yaml")
    assert len(policy_data["caps"]) == 21


def test_the_caps_of_drawing_07_have_the_owners_final_values(policy_data):
    """Branch 45: one source for the Neo4j path, the gateway's local route and the runtime."""
    caps = policy_data["caps"]
    assert (caps["graph_budget_seconds"], caps["algorithms_per_cell"], caps["algorithm_lock_wait_seconds"]) == (20, 1, 3)
    assert (caps["local_facts_per_envelope"], caps["local_results_reserve_chars"],
            caps["local_prompt_budget_chars"], caps["agent_guided_max_operations"]) == (12, 3000, 9000, 4)
    assert (caps["projection_max_nodes"], caps["projection_max_relationships"]) == (17728, 62520)
    # proposed values, for the owner (generated-layout.md 5)
    assert (caps["graph_calls_per_session"], caps["algorithm_calls_per_person_per_hour"]) == (4, 30)
    assert caps["query_plan_steps"] == 3      # branch 56b, query plans


def test_every_contract_names_the_kind_of_each_operation(policy_data):
    """From branch 45: operation_kinds, so the policy decides on request.kind (graph for every
    template that names no kind)."""
    for name, contract in policy_data["contracts"].items():
        assert set(contract["operation_kinds"]) == set(contract["operations"]), name
        assert set(contract["operation_kinds"].values()) <= {"graph", "traversal", "algorithm"}


def test_contracts_are_every_agent_and_system_contract(policy_data):
    names = {path.parent.name for path in (ROOT / "agents").glob("*/contract.yaml")}
    names |= {load_yaml(str(p.relative_to(ROOT)))["contract"] for p in (ROOT / "systems").glob("*/contract.yaml")}
    assert set(policy_data["contracts"]) == names
    assert {"research", "risk", "client", "trading", "ops", "sys-sample-dashboard"} <= names


def test_a_contract_entry_has_the_layout_shape(policy_data):
    risk = policy_data["contracts"]["risk"]
    assert risk == {
        "caller": {"agent": "risk", "kind": "agent"},
        "operation_kinds": {name: "graph" for name in ("factor_exposure_changes", "fund_holding_weight",
                                                        "holding_totals", "portfolio_factor_exposures",
                                                        "portfolio_overview")},
        "operations": ["factor_exposure_changes", "fund_holding_weight", "holding_totals",
                       "portfolio_factor_exposures", "portfolio_overview"],
        "platform_operations": ["catalog_lookup", "query_plan", "request_build", "semantic_search", "series_at"],
        "projection": "risk",
        "purpose": "risk_oversight",
        "surface": "rest",
    }


def test_model_routing_is_the_source_unchanged(policy_data):
    assert policy_data["model_routing"] == load_yaml("policy/model_routing.yaml")


def test_purposes_name_an_agent_or_a_session_kind(policy_data):
    assert policy_data["purposes"]["risk_oversight"] == {"agent": "risk"}
    assert policy_data["purposes"]["stewardship"] == {"session_kind": "steward", "role": "data-steward"}
    assert policy_data["purposes"]["build_verification"] == {"session_kind": "build_test"}
    assert len(policy_data["purposes"]) == 10


def test_role_agents_keep_the_default_agent_first(policy_data):
    assert policy_data["role_agents"]["risk-analyst"] == {"agents": ["risk", "research"]}
    assert policy_data["role_agents"]["compliance-officer"] == {
        "agents": ["ops"], "steward": True, "oversight": True, "all_walls": True,
    }


def test_eu_wall_scopes(policy_data):
    eu = {k: v for k, v in policy_data["wall_scopes"].items() if v["cell"] == "eu"}
    assert eu == {
        "eu-public": {"all_walls": False, "cell": "eu", "label": "Public (EU)", "region": "EU", "slug": "public", "walls": []},
        "eu-m001": {"all_walls": False, "cell": "eu", "label": "Mandate M-EU-001 (EU)", "region": "EU", "slug": "m001", "walls": ["M-EU-001"]},
        "eu-m002": {"all_walls": False, "cell": "eu", "label": "Mandate M-EU-002 (EU)", "region": "EU", "slug": "m002", "walls": ["M-EU-002"]},
        "eu-rl01": {"all_walls": False, "cell": "eu", "label": "Restricted list RL-EU-01 (EU)", "region": "EU", "slug": "rl01", "walls": ["RL-EU-01"]},
        "eu-all": {"all_walls": True, "cell": "eu", "label": "All walls (EU)", "region": "EU", "slug": "all", "walls": ["M-EU-001", "M-EU-002", "RL-EU-01"]},
    }


def test_the_eight_standing_builds(policy_data):
    assert len(policy_data["standing_builds"]) == 8
    assert {"agent": "risk", "scope": "m001"} in policy_data["standing_builds"]


def test_the_shared_library_accepts_the_data(policy_data):
    # ifp_common.walls reads generated/policy/data.json in every service that holds it.
    walls = pytest.importorskip("ifp_common.walls")
    scopes = walls.WallScopes.from_policy_data({"ifp": policy_data})
    assert scopes.walls_of("eu-m001") == frozenset({"M-EU-001"})
    assert scopes.get("eu-all").token_walls() == []
    assert scopes.walls_of_cell("eu") == frozenset({"M-EU-001", "M-EU-002", "RL-EU-01"})
    assert scopes.sees("eu-m001", ["M-EU-001"]) and not scopes.sees("eu-m001", ["M-EU-002"])


# ---------------------------------------------------------------- refusing broken sources


def _copy_sources(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "policy", root / "policy", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for folder in ("agents", "systems"):
        for path in (ROOT / folder).glob("*/contract.yaml"):
            target = root / folder / path.parent.name / "contract.yaml"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            # Since branch 45 the renderer reads each operation's kind (operation_kinds) from
            # templates/<operation>.yaml next to the contract: those files are sources too.
            for template in (path.parent / "templates").glob("*.yaml"):
                (target.parent / "templates").mkdir(exist_ok=True)
                shutil.copyfile(template, target.parent / "templates" / template.name)
    return root


def _edit_yaml(root: Path, relative: str, change) -> None:
    path = root / relative
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


BROKEN = {
    "wall_of_other_cell": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(walls=["M-US-001"])),
    "unregistered_wall": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(walls=["M-EU-999"])),
    "id_not_cell_slug": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(id="eu-mandate1")),
    "region_of_other_cell": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(region="US")),
    "second_all_walls_scope": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(all_walls=True)),
    "standing_build_unknown_agent": ("policy/wall_scopes.yaml", lambda d: d["standing_builds"].append({"agent": "ghost", "scope": "m001"})),
    "standing_build_on_all": ("policy/wall_scopes.yaml", lambda d: d["standing_builds"].append({"agent": "risk", "scope": "all"})),
    "role_unknown_agent": ("policy/role_agents.yaml", lambda d: d["roles"]["trader"].update(agents=["trading", "ghost"])),
    "role_unknown_flag": ("policy/role_agents.yaml", lambda d: d["roles"]["trader"].update(admin=True)),
    "oversight_without_steward": ("policy/role_agents.yaml", lambda d: d["roles"]["ops-analyst"].update(oversight=True)),
    "purpose_unknown_agent": ("policy/purposes.yaml", lambda d: d["purposes"].append({"id": "x", "for": {"agent": "ghost"}})),
    "purpose_listed_twice": ("policy/purposes.yaml", lambda d: d["purposes"].append(dict(d["purposes"][0]))),
    "contract_purpose_missing": ("policy/purposes.yaml", lambda d: d["purposes"].pop(1)),
    "route_unknown_fact": ("policy/model_routing.yaml", lambda d: d["rules"][0]["when"].update(any_of=["sunny"])),
    "route_unknown": ("policy/model_routing.yaml", lambda d: d["rules"][0].update(permit=["cloud"])),
    "last_rule_not_catch_all": ("policy/model_routing.yaml", lambda d: d["rules"].pop()),
    "cap_missing": ("policy/caps.yaml", lambda d: d.pop("build_row_cap")),
    "cap_not_a_number": ("policy/caps.yaml", lambda d: d.update(build_row_cap="many")),
    "cap_of_the_gateway_missing": ("policy/caps.yaml", lambda d: d.pop("local_facts_per_envelope")),
    "reserve_not_below_budget": ("policy/caps.yaml", lambda d: d.update(local_results_reserve_chars=9000)),
    "wall_unknown_kind": ("policy/walls.yaml", lambda d: d["walls"][0].update(kind="chinese")),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_source_is_refused(tmp_path, case):
    root = _copy_sources(tmp_path)
    relative, change = BROKEN[case]
    _edit_yaml(root, relative, change)
    with pytest.raises(render_bundle.SourceError):
        render_bundle.render(str(root))


def test_the_copied_sources_render_unchanged(tmp_path, rendered):
    assert render_bundle.render(str(_copy_sources(tmp_path))) == rendered


def test_check_mode(tmp_path, rendered):
    root = _copy_sources(tmp_path)
    out = tmp_path / "out"
    assert render_bundle.main(["--root", str(root), "--out", str(out)]) == 0
    assert render_bundle.main(["--root", str(root), "--check", str(out)]) == 0
    (out / "bundle" / "ifp" / "extra.rego").write_text("package ifp.extra\n", encoding="ascii")
    assert render_bundle.main(["--root", str(root), "--check", str(out)]) == 1
    (out / "bundle" / "ifp" / "extra.rego").unlink()
    (out / "data.json").write_bytes(b"{}\n")
    assert render_bundle.main(["--root", str(root), "--check", str(out)]) == 1


def test_a_broken_source_exits_2(tmp_path):
    root = _copy_sources(tmp_path)
    _edit_yaml(root, "policy/caps.yaml", lambda d: d.pop("slots_per_cell"))
    assert render_bundle.main(["--root", str(root), "--out", str(tmp_path / "out")]) == 2
