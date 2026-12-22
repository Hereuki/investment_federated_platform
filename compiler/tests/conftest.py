"""Shared fixtures of the compiler's tests.

ROOT is the repository as the image holds it (the source folders and the committed generated/).
A case that changes a source copies the source folders to a temporary folder first.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil

import pytest
import yaml

from compiler.build import generate
from compiler.common import CompileError

ROOT = pathlib.Path(os.environ.get("IFP_REPO_ROOT", "/src")).resolve()
HERE = pathlib.Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
SOURCE_FOLDERS = ("ontology", "data-products", "agents", "systems", "policy")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "generator.py", "_lib", "Dockerfile", "team")


@pytest.fixture(scope="session")
def real():
    """What the repository's sources compile to."""
    return generate(ROOT)


@pytest.fixture()
def root(tmp_path) -> pathlib.Path:
    """A copy of the source folders and of the released migrations, to change one thing in."""
    for name in SOURCE_FOLDERS:
        if (ROOT / name).is_dir():
            shutil.copytree(ROOT / name, tmp_path / name, ignore=IGNORE)
    if (ROOT / "generated" / "db" / "record").is_dir():
        shutil.copytree(ROOT / "generated" / "db" / "record", tmp_path / "generated" / "db" / "record")
    return tmp_path


def doc(result, path: str):
    return json.loads(result.files[path])


def edit_yaml(path: pathlib.Path, change) -> None:
    """Load a YAML file, let change() alter it, write it back."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8")


def edit_text(path: pathlib.Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} is not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def refused(root: pathlib.Path) -> CompileError:
    """The compile of root fails; returns the error."""
    with pytest.raises(CompileError) as caught:
        generate(root)
    return caught.value


def problems_with(error: CompileError, code: str) -> list:
    return [p for p in error.problems if p.code == code]
