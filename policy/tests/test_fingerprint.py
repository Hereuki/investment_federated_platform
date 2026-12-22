"""POL-22: the bundle fingerprint is stable for the same files and changes when any rule or
data file changes (fix E2).

The fingerprint is the bundle's revision and the "policy" part of generated/release.json
(generated-layout.md, 7.9): "sha256:" + SHA-256 of the sorted "<path> <file sha256>" lines.
"""

from __future__ import annotations

import hashlib
import json

import pytest

import render_bundle
from conftest import ROOT
from test_render import _copy_sources, _edit_yaml


def _revision(files: dict[str, bytes]) -> str:
    return json.loads(files["bundle/.manifest"])["revision"]


def test_pol22_same_files_same_fingerprint(rendered):
    again = render_bundle.render(str(ROOT))
    assert again == rendered
    assert _revision(again) == _revision(rendered)


def test_pol22_fingerprint_is_the_documented_formula(rendered):
    lines = sorted(
        f"policy/{path} {hashlib.sha256(content).hexdigest()}\n"
        for path, content in rendered.items()
        if path != "bundle/.manifest"
    )
    assert _revision(rendered) == "sha256:" + hashlib.sha256("".join(lines).encode("ascii")).hexdigest()


@pytest.mark.parametrize("path", sorted(p for p in render_bundle.REGO_FILES.values()) + ["data.json", "bundle/data.json"])
def test_pol22_any_changed_bundle_file_changes_the_fingerprint(rendered, path):
    changed = {k: v for k, v in rendered.items() if k != "bundle/.manifest"}
    changed[path] = changed[path] + b"\n"
    assert render_bundle.fingerprint(changed) != _revision(rendered)


def test_pol22_a_renamed_file_changes_the_fingerprint(rendered):
    files = {k: v for k, v in rendered.items() if k != "bundle/.manifest"}
    files["bundle/ifp/session2.rego"] = files.pop("bundle/ifp/session.rego")
    assert render_bundle.fingerprint(files) != _revision(rendered)


@pytest.mark.parametrize("source", sorted(render_bundle.REGO_FILES))
def test_pol22_a_changed_rule_source_changes_the_fingerprint(tmp_path, rendered, source):
    root = _copy_sources(tmp_path)
    path = root / "policy" / "rego" / source
    path.write_bytes(path.read_bytes() + b"\n# changed\n")
    assert _revision(render_bundle.render(str(root))) != _revision(rendered)


DATA_CHANGES = {
    "caps": ("policy/caps.yaml", lambda d: d.update(build_row_cap=d["build_row_cap"] + 1)),
    "walls": ("policy/walls.yaml", lambda d: d["walls"][0].update(label="Mandate one")),
    "wall_scopes": ("policy/wall_scopes.yaml", lambda d: d["scopes"][1].update(label="Mandate one (EU)")),
    "standing_builds": ("policy/wall_scopes.yaml", lambda d: d["standing_builds"].pop()),
    "role_agents": ("policy/role_agents.yaml", lambda d: d["roles"]["risk-analyst"].update(agents=["risk"])),
    "purposes": ("policy/purposes.yaml", lambda d: d["purposes"].append({"id": "extra", "for": {"agent": "risk"}})),
    "model_routing": ("policy/model_routing.yaml", lambda d: d.update(prefer=["local", "hosted"])),
}


@pytest.mark.parametrize("case", sorted(DATA_CHANGES))
def test_pol22_a_changed_data_source_changes_the_fingerprint(tmp_path, rendered, case):
    root = _copy_sources(tmp_path)
    relative, change = DATA_CHANGES[case]
    _edit_yaml(root, relative, change)
    assert _revision(render_bundle.render(str(root))) != _revision(rendered)


def test_pol22_a_changed_contract_changes_the_fingerprint(tmp_path, rendered):
    root = _copy_sources(tmp_path)
    _edit_yaml(root, "agents/risk/contract.yaml", lambda d: d["operations"].remove("holding_totals"))
    assert _revision(render_bundle.render(str(root))) != _revision(rendered)


def test_pol22_a_comment_in_a_data_source_changes_nothing(tmp_path, rendered):
    # Same data, same files, same fingerprint.
    root = _copy_sources(tmp_path)
    path = root / "policy" / "caps.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "# a comment\n", encoding="utf-8")
    assert render_bundle.render(str(root)) == rendered


def test_pol22_a_changed_test_file_changes_nothing(tmp_path, rendered):
    root = _copy_sources(tmp_path)
    path = root / "policy" / "rego" / "session_test.rego"
    path.write_bytes(path.read_bytes() + b"\n# changed\n")
    assert render_bundle.render(str(root)) == rendered
