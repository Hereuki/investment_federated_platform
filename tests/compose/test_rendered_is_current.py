"""The committed Compose files are exactly what the renderer writes today."""

from __future__ import annotations

import importlib.util
import re

from conftest import ROOT, TOPOLOGY, cell_values


def _renderer():
    spec = importlib.util.spec_from_file_location("render_compose", ROOT / "tools" / "render_compose.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _body(text: str) -> str:
    """The file without its leading comment block."""
    lines = text.split("\n")
    first = next(i for i, line in enumerate(lines) if not line.startswith("#"))
    return "\n".join(lines[first:])


def test_committed_files_are_not_stale():
    files = _renderer().render(TOPOLOGY, ROOT)
    assert len(files) == 5
    for rel, text in files.items():
        committed = (ROOT / rel).read_bytes()
        assert committed == text.encode("utf-8"), (
            f"{rel} is stale: render again (deploy/README.md says how)")


def test_check_mode_agrees():
    assert _renderer().main(["--root", str(ROOT), "--check"]) == 0


def test_renderer_writes_every_file_the_contract_names(expected):
    files = expected.conv["compose_files"]
    names = {files["global"], files["cell_template"], *files["cell_rendered"], files["identities"]}
    assert files["identities"] == "deploy/compose/identities.json", (
        "the Dockerfiles of volumes-init and keys-init copy the file from this path")
    assert set(_renderer().render(TOPOLOGY, ROOT)) == names
    assert files["renderer"] == "tools/render_compose.py"
    assert (ROOT / files["renderer"]).is_file()


def test_generated_files_say_so(rendered):
    for path, text in rendered.texts.items():
        assert text.startswith("# Generated, do not edit."), path


def test_cell_files_are_the_template_filled_in(expected, rendered):
    template = _body(rendered.texts[rendered.template_path])
    for cell, settings in expected.cells.items():
        body = template
        for old, new in cell_values(cell, settings).items():
            body = body.replace(old, new)
        path = next(p for p in rendered.paths if p.endswith(f"cell-{cell}.yaml"))
        assert _body(rendered.texts[path]) == body, f"{path} is not the template filled in"


def test_no_placeholder_is_left_in_a_file_compose_reads(rendered):
    for path in rendered.paths:
        for number, line in enumerate(rendered.texts[path].splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            code = line.split("  # ")[0]
            assert not re.search(r"<[A-Za-z_]+>", code), f"{path}:{number}: {line.strip()}"


def test_root_file_names_the_project_and_includes_the_three_files(expected, rendered):
    root = rendered.root
    assert root["name"] == expected.topo["project"] == "ifp"
    assert set(root) == {"name", "include"}, "compose.yaml holds the name and the include, nothing else"
    paths = []
    for item in root["include"]:
        item = item["path"] if isinstance(item, dict) else item
        paths.extend(item if isinstance(item, list) else [item])
    assert paths == rendered.paths


def test_no_name_is_defined_twice(rendered):
    assert rendered.doubles == []
