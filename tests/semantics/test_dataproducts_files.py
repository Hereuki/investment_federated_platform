"""Data products: the folder, its files and what a generator may import.

docs/contracts/generated-layout.md, sections 3.1 and 3.5, and the repository
rules (LF, ASCII, nothing from a licensed scheme, nothing that names a place
on somebody's machine).
"""

import ast
import inspect
import re
import sys

import jsonschema
import pytest

import dplib
import semlib
from dplib import DATA_PRODUCTS, FAMILIES, LIB, PRODUCT_FILES
from semlib import HERE

semlib.require_folder("data-products")

WORLD = dplib.world()
SOURCE_FILES = sorted(
    path for path in DATA_PRODUCTS.rglob("*") if path.is_file() and "__pycache__" not in path.parts
)
PYTHON_FILES = [path for path in SOURCE_FILES if path.suffix == ".py"]
GENERATORS = [folder / "generator.py" for folder in dplib.product_folders()]
FIXTURE_SCHEMAS = semlib.load_yaml(HERE / "schemas" / "dataproducts_fixtures.yaml")
SEEDLIB_FILES = sorted((LIB / "seedlib").glob("*.py"))


def ids(paths):
    return [path.relative_to(DATA_PRODUCTS).as_posix() for path in paths]


def imported_modules(path) -> set[str]:
    """The top-level names of every module a Python file imports; "." for a relative import."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add("." if node.level else node.module.split(".")[0])
    return found


def test_layout_is_the_contract_layout():
    """data-products/<family>/<product>/ with exactly the four files of section 3.1."""
    top = sorted(path.name for path in DATA_PRODUCTS.iterdir() if path.name != "__pycache__")
    assert top == sorted([".gitattributes", "README.md", "TESTPLAN.md", "_lib", *FAMILIES]), top
    for folder in dplib.product_folders():
        found = sorted(path.name for path in folder.iterdir() if path.name != "__pycache__")
        assert found == sorted(PRODUCT_FILES), f"{semlib.rel(folder)}: {found}"
        assert re.fullmatch(r"[a-z][a-z0-9_]*", folder.name), folder.name
    for family in FAMILIES:
        stray = [path.name for path in (DATA_PRODUCTS / family).iterdir() if path.is_file()]
        assert not stray, f"{family}/ holds files outside a product folder: {stray}"


def test_the_products_are_the_products_of_the_demo_world():
    """The 21 products of docs/contracts/demo-world.md, section 6, each in the folder of its family."""
    assert dplib.product_ids() == sorted(WORLD["products"])
    assert len(dplib.product_ids()) == 21
    for ident, expected in WORLD["products"].items():
        assert dplib.products()[ident]["family"] == expected["family"], ident


def test_the_helper_package_is_where_the_contract_puts_it():
    """Section 3.5: the helper package seedlib in data-products/_lib/."""
    assert sorted(path.name for path in LIB.iterdir() if path.name != "__pycache__") == ["seedlib"]
    assert (LIB / "seedlib" / "__init__.py").is_file()
    assert (LIB / "seedlib" / "__main__.py").is_file(), "python -m seedlib needs __main__.py"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=ids(SOURCE_FILES))
def test_source_file_is_ascii_with_lf(path):
    raw = path.read_bytes()
    assert raw.isascii(), f"{path.name} has a character outside ASCII"
    assert b"\r" not in raw, f"{path.name} has CR characters; line endings must be LF"
    assert raw.endswith(b"\n"), f"{path.name} does not end with a newline"
    assert b"\t" not in raw, f"{path.name} has a tab character"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=ids(SOURCE_FILES))
def test_source_file_names_no_machine_person_or_licensed_scheme(path, denylist):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z]:[\\/](Users|home)\b|/home/[a-z]|/Users/[A-Za-z]|\\\\Users\\\\", text), (
        f"{path.name} names a folder on somebody's machine"
    )
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text), f"{path.name} holds an e-mail address"
    found = semlib.scan_denylist(text, denylist)
    assert not found, f"{path.name}: {found}"


@pytest.mark.parametrize("path", GENERATORS, ids=ids(GENERATORS))
def test_generator_imports_only_the_standard_library_and_seedlib(path):
    """Section 3.5. sys.stdlib_module_names is Python's own list of its standard library."""
    allowed = set(sys.stdlib_module_names) | {"seedlib"}
    assert imported_modules(path) <= allowed, sorted(imported_modules(path) - allowed)


@pytest.mark.parametrize("path", SEEDLIB_FILES, ids=ids(SEEDLIB_FILES))
def test_seedlib_imports_only_the_standard_library(path):
    allowed = set(sys.stdlib_module_names) | {"."}
    assert imported_modules(path) <= allowed, sorted(imported_modules(path) - allowed)


@pytest.mark.parametrize("path", PYTHON_FILES, ids=ids(PYTHON_FILES))
def test_python_file_reaches_no_network_and_uses_no_hidden_randomness(path):
    """A generator gives the same bytes for the same seed: its numbers come from seedlib.rng only."""
    banned = {"random", "secrets", "uuid", "socket", "urllib", "http", "ssl", "ftplib", "smtplib", "subprocess"}
    assert not imported_modules(path) & banned, sorted(imported_modules(path) & banned)
    text = path.read_text(encoding="utf-8")
    # The built-in hash() of a text changes from run to run.
    assert "os.urandom" not in text and not re.search(r"(?<![A-Za-z0-9_.])hash\(", text), path.name


@pytest.mark.parametrize("ident", dplib.product_ids())
def test_generator_has_the_contract_signature(ident):
    """def generate(cell, region, seed, out_dir) -> None (section 3.5)."""
    module = dplib.generator_module(ident)
    assert module.PRODUCT == ident
    signature = inspect.signature(module.generate)
    assert list(signature.parameters) == ["cell", "region", "seed", "out_dir"]


def test_only_the_tick_generator_reads_the_clock():
    """Event time of a tick is the publishing time. Nothing else may depend on the day it runs."""
    readers = []
    for path in PYTHON_FILES:
        text = path.read_text(encoding="utf-8")
        if re.search(r"\.now\(|\.today\(|time\.time\(|\.utcnow\(|perf_counter|monotonic", text):
            readers.append(path.relative_to(DATA_PRODUCTS).as_posix())
    assert readers == ["market/ticks/generator.py"], readers


def test_git_settings_keep_line_endings():
    lines = (DATA_PRODUCTS / ".gitattributes").read_text(encoding="ascii").splitlines()
    assert [line for line in lines if line and not line.startswith("#")] == ["* text=auto eol=lf"]


# --- The fixture files of these checks ---------------------------------------------------


@pytest.mark.parametrize("name", sorted(FIXTURE_SCHEMAS))
def test_fixture_file_has_the_right_form(name):
    schema = FIXTURE_SCHEMAS[name]
    jsonschema.Draft202012Validator.check_schema(schema)
    document = semlib.load_yaml(HERE / name)
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document), key=lambda e: list(map(str, e.path)))
    assert not errors, "\n".join(f"{name}: {'/'.join(map(str, e.path))}: {e.message}" for e in errors)


def test_every_yaml_fixture_has_a_schema():
    found = {path.relative_to(HERE).as_posix() for path in (HERE / "fixtures" / "data-products").rglob("*.yaml")}
    assert found == set(FIXTURE_SCHEMAS), sorted(found ^ set(FIXTURE_SCHEMAS))


def test_the_fixture_of_the_demo_world_is_consistent_with_itself():
    """Markers, walls and mandates of the fixture name each other correctly."""
    world = WORLD
    for cell, region in world["cells"].items():
        assert sorted(world["markers"][cell]) == sorted(world["walls"][cell])
        for mandate in world["mandates"][cell]:
            marker = world["markers"][cell][mandate["wall"]]
            assert marker["text"] in mandate["objective"] and marker["number"] == mandate["nav_amount"]
            assert f"-{region}-" in mandate["wall"] and world["walls"][cell][mandate["wall"]] == "mandate"
        deal = world["deals"][cell]
        marker = world["markers"][cell][deal["wall"]]
        assert marker["text"] in deal["events"][0]["headline"] and marker["number"] == deal["events"][0]["indicative_value"]
        assert world["walls"][cell][deal["wall"]] == "restricted_list"
    assert sum(world["rows_rejected"].values()) == len(world["rejects"])
    for portfolio in world["mandate_holdings"]["portfolios"].values():
        assert portfolio["large"] + portfolio["other"] == world["mandate_holdings"]["per_portfolio"]
