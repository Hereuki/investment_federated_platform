"""Ontology: the fixture files of these checks have the right form.

A fixture with a typing mistake could make a test pass by accident. Each
fixture file is checked against a schema (schemas/ontology_fixtures.yaml).
"""

import re

import jsonschema
import pytest

import semlib
from semlib import HERE

semlib.require_folder("ontology")

SCHEMAS = semlib.load_yaml(HERE / "schemas" / "ontology_fixtures.yaml")


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_fixture_file_has_the_right_form(name):
    schema = SCHEMAS[name]
    jsonschema.Draft202012Validator.check_schema(schema)
    document = semlib.load_yaml(HERE / name)
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{name}: {'/'.join(map(str, e.path))}: {e.message}" for e in errors)


def test_every_yaml_fixture_has_a_schema():
    found = {
        path.relative_to(HERE).as_posix()
        for path in list((HERE / "fixtures" / "ontology").rglob("*.yaml")) + [HERE / "denylist.yaml"]
    }
    assert found == set(SCHEMAS), sorted(found ^ set(SCHEMAS))


def test_code_patterns_of_the_deny_list_compile(denylist):
    for pattern in denylist["code_patterns"]:
        re.compile(pattern["regex"])


@pytest.mark.parametrize(
    "path",
    sorted(p for p in HERE.rglob("*") if p.is_file() and p.suffix in {".py", ".ttl", ".yaml", ".txt", ".ini", ".md"}),
    ids=lambda p: p.relative_to(HERE).as_posix(),
)
def test_checker_files_are_ascii_with_lf(path):
    raw = path.read_bytes()
    assert raw.isascii(), f"{path.name} has a character outside ASCII"
    assert b"\r" not in raw, f"{path.name} has CR characters; line endings must be LF"
    assert raw.endswith(b"\n"), f"{path.name} does not end with a newline"
