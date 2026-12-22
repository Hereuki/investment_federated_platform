"""CMP-01, CMP-02, CMP-20, CMP-21: the committed generated/ is what the sources give, the
output is deterministic, the release fingerprint is stable, and the image needs nothing else.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import shutil

import pytest

from compiler import build
from compiler.build import committed_files, compare, generate, write
from conftest import HERE, ROOT, SOURCE_FOLDERS, doc


def test_cmp01_the_committed_generated_folder_is_what_the_sources_give(real):
    """CMP-01 (fix H1): compile the real inputs and compare with the committed generated/."""
    assert compare(real.files, ROOT / "generated") == []


def test_cmp01_check_command_exits_0(real, capsys):
    from compiler.__main__ import main

    assert main(["check", "--root", str(ROOT)]) == 0
    assert "is current" in capsys.readouterr().out


def test_cmp01_a_changed_generated_file_is_reported(tmp_path, capsys):
    """The check bites: a hand edit, a missing file and an extra file are each reported."""
    from compiler.__main__ import main

    for name in SOURCE_FOLDERS:
        if (ROOT / name).is_dir():
            shutil.copytree(ROOT / name, tmp_path / name)
    shutil.copytree(ROOT / "generated", tmp_path / "generated")
    (tmp_path / "generated" / "contracts" / "risk.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "generated" / "mcp" / "ops.tools.json").unlink()
    (tmp_path / "generated" / "checks" / "stray.json").write_text("{}\n", encoding="utf-8")
    assert main(["check", "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    for path in ("contracts/risk.json", "mcp/ops.tools.json", "checks/stray.json"):
        assert f"differs: generated/{path}" in out


def test_cmp02_two_compiles_give_the_same_bytes(real):
    """CMP-02: compile twice."""
    assert generate(ROOT).files == real.files


def test_cmp02_folder_order_does_not_matter(real, monkeypatch):
    """CMP-02: compile with every folder listing in the opposite order."""
    original = pathlib.Path.iterdir
    original_rglob = pathlib.Path.rglob

    def reversed_iterdir(self):
        return iter(sorted(original(self), key=lambda p: p.name, reverse=True))

    def reversed_rglob(self, pattern, **kwargs):
        return iter(sorted(original_rglob(self, pattern, **kwargs), key=str, reverse=True))

    monkeypatch.setattr(pathlib.Path, "iterdir", reversed_iterdir)
    monkeypatch.setattr(pathlib.Path, "rglob", reversed_rglob)
    assert generate(ROOT).files == real.files


def test_cmp02_a_copy_in_another_folder_gives_the_same_bytes(real, tmp_path):
    """CMP-02: the output does not depend on where the repository is."""
    copy = tmp_path / "elsewhere" / "repo"
    for name in SOURCE_FOLDERS:
        if (ROOT / name).is_dir():
            shutil.copytree(ROOT / name, copy / name)
    shutil.copytree(ROOT / "generated" / "db" / "record", copy / "generated" / "db" / "record")
    assert generate(copy).files == real.files


def test_cmp02_generated_files_are_written_in_the_fixed_form(real):
    """7.1: sorted keys, two spaces, LF, a final newline, no timestamps, no host path."""
    for path, data in real.files.items():
        assert data.endswith(b"\n") and b"\r" not in data, path
        if path.endswith(".json"):
            assert json.dumps(json.loads(data), indent=2, sort_keys=True, ensure_ascii=False).encode() + b"\n" == data, path
        text = data.decode("utf-8")
        assert "/src/" not in text and "C:\\" not in text and "/tmp/" not in text, path


def test_cmp02_build_then_check_round_trip(tmp_path, real):
    """'build' writes exactly what 'check' compares, and removes what is no longer generated."""
    out = tmp_path / "generated"
    (out / "contracts").mkdir(parents=True)
    (out / "contracts" / "gone.json").write_text("{}\n", encoding="utf-8")
    (out / "README.md").write_text("kept\n", encoding="utf-8")
    removed = write(real.files, out)
    assert removed == ["contracts/gone.json"]
    assert committed_files(out) == real.files
    assert (out / "README.md").is_file()


def test_cmp20_the_fingerprint_is_stable_and_complete(real):
    """CMP-20 (fix E2): stable for the same inputs; it names every generated file."""
    release = doc(real, "release.json")
    assert release == doc(generate(ROOT), "release.json")
    assert set(release["files"]) == set(real.files) - {"release.json"}
    for path, digest in release["files"].items():
        assert digest == "sha256:" + hashlib.sha256(real.files[path]).hexdigest(), path
    parts = release["parts"]
    assert set(parts) == {"ontology", "contracts", "mappings", "templates", "policy", "checks", "record_migrations"}
    expected = "sha256:" + hashlib.sha256("".join(f"{k} {parts[k]}\n" for k in sorted(parts)).encode()).hexdigest()
    assert release["release"] == expected
    assert release["ontology_version"] == "1.0.0" and release["compiler_version"] == "1.0.0"


def test_cmp20_every_generated_file_lies_in_one_part(real):
    for path in real.files:
        if path in ("release.json", build.MANIFEST_PATH):
            continue
        owners = [name for name, prefixes in build.PARTS.items() if path.startswith(prefixes)]
        assert len(owners) == 1, path


def test_cmp20_a_change_of_one_source_changes_the_release(real, root):
    from conftest import edit_text

    edit_text(root / "agents" / "risk" / "templates" / "fund_holding_weight.yaml",
              "summary: Weight of one instrument", "summary: The weight of one instrument")
    changed = doc(generate(root), "release.json")
    assert changed["release"] != doc(real, "release.json")["release"]
    assert changed["parts"]["templates"] != doc(real, "release.json")["parts"]["templates"]
    assert changed["parts"]["mappings"] == doc(real, "release.json")["parts"]["mappings"]


def test_cmp20_the_bundle_revision_is_the_policy_part(real):
    """api/opa-policy.md, 10: the bundle's revision is the policy part of release.json."""
    manifest = json.loads(real.files["policy/bundle/.manifest"])
    assert manifest == {"revision": doc(real, "release.json")["parts"]["policy"], "roots": ["ifp", "system"]}


def test_cmp20_instructions_and_contract_versions(real):
    release = doc(real, "release.json")
    for agent in ("research", "risk", "client", "trading", "ops"):
        text = (ROOT / "agents" / agent / "instructions.md").read_bytes()
        assert release["instructions"][agent] == "sha256:" + hashlib.sha256(text).hexdigest()
        assert real.files[f"instructions/{agent}.md"] == text
    assert set(release["contract_versions"]) == {"research", "risk", "client", "trading", "ops", "sys-sample-dashboard"}


def test_cmp21_the_image_has_a_test_target_and_needs_nothing_on_the_host():
    """CMP-21 (fix H7): this very test runs inside the test target; the Dockerfile says so."""
    dockerfile = (HERE.parent / "Dockerfile").read_text(encoding="utf-8")
    assert " AS test" in dockerfile and "FROM ifp/python-base" in dockerfile
    assert "--mount=type=bind" not in dockerfile.split(" AS test", 1)[1]
    ignore = (HERE.parent / "Dockerfile.dockerignore").read_text(encoding="utf-8")
    for folder in ("ontology", "data-products", "agents", "systems", "generated", "compiler"):
        assert f"!{folder}/" in ignore
    assert (ROOT / "generated" / "release.json").is_file(), "the committed generated/ is in the image"


@pytest.mark.parametrize("command", ["validate", "build", "check"])
def test_cmp21_commands_exit_codes(command, root, tmp_path, capsys):
    """Section 8: 0 ok; 2 errors with <file>:<line>: <code>: <sentence>."""
    from compiler.__main__ import main
    from conftest import edit_text

    out = tmp_path / "out"
    args = [command, "--root", str(root)] + (["--out", str(out)] if command == "build" else [])
    if command == "check":
        shutil.copytree(ROOT / "generated", root / "generated", dirs_exist_ok=True)
    assert main(args) == 0
    edit_text(root / "agents" / "risk" / "contract.yaml", "ifp:Benchmark, ifp:MacroIndicator",
              "ifp:Benchmark, ifp:Nonesuch, ifp:MacroIndicator")
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "agents/risk/contract.yaml:" in err and ": unknown_term: " in err


def test_explain_names_the_sources(capsys):
    from compiler.__main__ import main

    assert main(["explain", "generated/templates/risk/factor_exposure_changes.json", "--root", str(ROOT)]) == 0
    out = capsys.readouterr().out
    assert "agents/risk/templates/factor_exposure_changes.rq" in out
    assert "agents/risk/templates/factor_exposure_changes.yaml" in out


def test_translate_is_not_available_yet(capsys):
    """7.5 translated_sql needs Ontop in the compiler's test image: expected to fail until branch 14."""
    from compiler.__main__ import main

    assert main(["build", "--translate", "--root", str(ROOT)]) == 2
    assert "branch 14" in capsys.readouterr().err


@pytest.mark.xfail(reason="expected to fail until branch 14 (feat/serving-ontop-supervisor): translated_sql of "
                          "risk/fund_holding_weight needs Ontop in development mode in this image", strict=True)
def test_the_release_has_translated_sql_for_fund_holding_weight(real):
    """7.5: the committed release has translated_sql for at least risk/fund_holding_weight."""
    assert "translated_sql" in doc(real, "templates/risk/fund_holding_weight.json")
