"""Shared helpers of the data-product checks (test_dataproducts_*.py).

What is here:

  products()        every data product with its three YAML files, read with a
                    full YAML reader
  packs()           the landing files, written twice by the runner the jobs
                    will call (python -m seedlib), each scope into its own folder
  rows()            the lines of one landing file as dictionaries
  product_problems  the rules of a product.yaml (wall rule, residency, owner,
                    synthetic flag, lineage, approval)
  build_graph       landing rows -> RDF, through the product's mapping.yaml
  shape_violations  that RDF checked against the shapes of the ontology
  simulate_ingest   the row pipeline of ingestion, stage by stage, without a
                    database (docs/contracts/api/ingest.md, A9)
  select            the point-in-time selection rule
                    (docs/contracts/data-model.md, 2.8)

Nothing here needs a network or a database.
"""

from __future__ import annotations

import atexit
import datetime
import decimal
import functools
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from pyshacl import validate
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SH, XSD

import semlib
from semlib import HERE, ID, IFP, ROOT

DATA_PRODUCTS = ROOT / "data-products"
LIB = DATA_PRODUCTS / "_lib"
FIXTURES = HERE / "fixtures" / "data-products"

FAMILIES = ("market", "reference", "alternative", "internal", "derived")
PRODUCT_FILES = ("contract.odcs.yaml", "mapping.yaml", "product.yaml", "generator.py")
SERIES_KINDS = ("eod_close", "factor_return", "macro_value", "trade_price", "mandate_mark")
WALL_KINDS = {"none": 0, "constant": 1, "column": 2, "rows": 3}
MANIFEST = "_manifest.json"

SEED = 20261221
CELLS = {"eu": "EU", "us": "US"}
SCOPES = ("global", "eu", "us")
SCOPE_ARGS = {
    "global": ("--scope", "global"),
    "eu": ("--scope", "cell", "--cell", "eu", "--region", "EU"),
    "us": ("--scope", "cell", "--cell", "us", "--region", "US"),
}

# The moment the pretended ingestion runs: after the demo date.
INGEST_NOW = "2026-12-21T00:00:00Z"

PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")


# --- The source files ---------------------------------------------------------


@functools.lru_cache(maxsize=None)
def world() -> dict:
    """What the contract fixes: fixtures/data-products/demo_world.yaml."""
    return semlib.load_yaml(FIXTURES / "demo_world.yaml")


def product_folders() -> list[pathlib.Path]:
    out = []
    for family in FAMILIES:
        family_dir = DATA_PRODUCTS / family
        if family_dir.is_dir():
            out.extend(sorted(path for path in family_dir.iterdir() if path.is_dir()))
    return out


def _load(path: pathlib.Path):
    return semlib.load_yaml(path) if path.is_file() else None


@functools.lru_cache(maxsize=None)
def products() -> dict[str, dict]:
    """Product id -> its folder and its three YAML files (None when a file is missing)."""
    out = {}
    for folder in product_folders():
        ident = f"{folder.parent.name}.{folder.name}"
        out[ident] = {
            "id": ident,
            "family": folder.parent.name,
            "folder": folder,
            "contract": _load(folder / "contract.odcs.yaml"),
            "mapping": _load(folder / "mapping.yaml"),
            "product": _load(folder / "product.yaml"),
        }
    return dict(sorted(out.items()))


def product_ids() -> list[str]:
    return list(products())


def batch_ids() -> list[str]:
    return [ident for ident, item in products().items() if item["product"]["ingest"]["mode"] == "batch"]


def scopes_of(ident: str) -> tuple[str, ...]:
    """The scopes whose pack holds the product: global, or both cells."""
    kind = products()[ident]["product"]["residency"]["kind"]
    return ("global",) if kind == "global" else ("eu", "us")


def objects(ident: str) -> dict[str, dict]:
    """Schema object name -> the object of the contract, in the contract's order."""
    return {item["name"]: item for item in products()[ident]["contract"]["schema"]}


def columns(ident: str, object_name: str) -> list[str]:
    return [prop["name"] for prop in objects(ident)[object_name]["properties"]]


def column(ident: str, object_name: str, name: str) -> dict:
    for prop in objects(ident)[object_name]["properties"]:
        if prop["name"] == name:
            return prop
    raise KeyError(f"{ident}/{object_name} has no column {name}")


def primary_key(ident: str, object_name: str) -> list[str]:
    keyed = [prop for prop in objects(ident)[object_name]["properties"] if prop.get("primaryKey")]
    return [prop["name"] for prop in sorted(keyed, key=lambda prop: prop["primaryKeyPosition"])]


def file_name(ident: str, object_name: str) -> str:
    return f"{object_name}.jsonl"


def placeholders(template: str) -> list[str]:
    return PLACEHOLDER_RE.findall(template)


def fill(template: str, row: dict) -> str:
    return PLACEHOLDER_RE.sub(lambda match: str(row[match.group(1)]), template)


def custom_property(contract: dict, name: str):
    for item in contract.get("customProperties") or []:
        if item.get("property") == name:
            return item.get("value")
    return None


def sla_seconds(contract: dict, name: str) -> int | None:
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "mo": 2678400}
    for item in contract.get("slaProperties") or []:
        if item.get("property") == name:
            return int(item["value"]) * units[item["unit"]]
    return None


# --- The rules of product.yaml -------------------------------------------------


def strength(rule: dict) -> int:
    """The strength class of a wall rule (docs/contracts/generated-layout.md, 3.4)."""
    return WALL_KINDS[rule["kind"]]


def covers(rule: dict, input_rule: dict) -> bool:
    """True when a derived product's wall rule is not weaker than the rule of one input."""
    mine, theirs = strength(rule), strength(input_rule)
    if theirs == 0:
        return True
    if theirs == 1:
        if mine == 1:
            return set(input_rule.get("walls") or []) <= set(rule.get("walls") or [])
        return mine in (2, 3)
    if theirs == 2:
        if mine == 2:
            return rule.get("wall_key") == input_rule.get("wall_key")
        return mine == 3
    return mine == 3


def product_problems(document: dict, registered: dict[str, dict]) -> list[str]:
    """What is wrong with one product.yaml. Returns codes; an empty list means it may be registered.

    `registered` maps the id of every registered product to its product.yaml.
    """
    problems = []
    walls = document.get("walls")
    if not isinstance(walls, dict) or walls.get("kind") not in WALL_KINDS:
        problems.append("no_wall_rule")
    elif walls["kind"] == "column" and (not walls.get("column") or walls.get("wall_key") not in ("mandate", "restricted_list")):
        problems.append("no_wall_rule")
    elif walls["kind"] == "rows" and not walls.get("column"):
        problems.append("no_wall_rule")
    elif walls["kind"] == "constant" and not walls.get("walls"):
        problems.append("no_wall_rule")
    residency = document.get("residency")
    if not isinstance(residency, dict) or residency.get("kind") not in ("global", "cell", "column"):
        problems.append("no_residency")
    elif residency["kind"] == "column" and not residency.get("column"):
        problems.append("no_residency")
    if not isinstance(document.get("owner"), str) or not document["owner"].strip():
        problems.append("no_owner")
    if not isinstance(document.get("synthetic"), bool):
        problems.append("no_synthetic_flag")
    lineage = document.get("lineage")
    inputs = lineage.get("inputs") if isinstance(lineage, dict) else None
    if document.get("family") == "derived" and not inputs:
        problems.append("derived_without_inputs")
    for name in inputs or []:
        if name not in registered:
            problems.append("unknown_input")
        elif "no_wall_rule" not in problems and not covers(walls, registered[name]["walls"]):
            problems.append("weaker_wall_rule")
    if (
        document.get("family") == "internal"
        and isinstance(walls, dict)
        and walls.get("kind") == "none"
        and not (isinstance(document.get("public_approved_by"), str) and document["public_approved_by"].strip())
    ):
        problems.append("missing_public_approval")
    return sorted(set(problems))


# --- Running the generators -----------------------------------------------------


def run_seedlib(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run the entry point of the jobs: python -m seedlib, with data-products/_lib on the path."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("SEED_") and key not in ("IFP_CELL", "IFP_REGION")
    }
    environment["PYTHONPATH"] = str(LIB)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", "seedlib", *args],
        env=environment,
        cwd=tempfile.gettempdir(),
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def new_folder(prefix: str = "ifp-dataproducts-") -> pathlib.Path:
    """A fresh folder outside the repository, removed when the tests end."""
    folder = pathlib.Path(tempfile.mkdtemp(prefix=prefix))
    atexit.register(shutil.rmtree, folder, True)
    return folder


def write_pack(scope: str, out_dir: pathlib.Path, seed: int = SEED, env: dict | None = None) -> subprocess.CompletedProcess:
    return run_seedlib(*SCOPE_ARGS[scope], "--seed", str(seed), "--out", str(out_dir), env=env)


@functools.lru_cache(maxsize=None)
def packs() -> dict[str, dict[str, pathlib.Path]]:
    """Two full runs with the demo seed: {"first": {scope: folder}, "second": {scope: folder}}."""
    root = new_folder()
    out: dict[str, dict[str, pathlib.Path]] = {}
    for run in ("first", "second"):
        out[run] = {}
        for scope in SCOPES:
            target = root / run / scope
            # Python orders sets and dictionaries of texts by a hash that changes
            # with this setting. Two values show that no file depends on it.
            result = write_pack(scope, target, env={"PYTHONHASHSEED": "0" if run == "first" else "4242"})
            if result.returncode != 0:
                raise AssertionError(
                    f"python -m seedlib for scope {scope} ended with code {result.returncode}:\n"
                    f"{result.stdout}\n{result.stderr}"
                )
            out[run][scope] = target
    return out


def pack(scope: str) -> pathlib.Path:
    return packs()["first"][scope]


def pack_files(folder: pathlib.Path) -> dict[str, bytes]:
    """Every file under a pack folder: relative path -> content."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


@functools.lru_cache(maxsize=None)
def raw_lines(scope: str, ident: str, name: str) -> tuple[str, ...]:
    text = (pack(scope) / ident / name).read_bytes().decode("utf-8")
    lines = text.split("\n")
    assert lines[-1] == "", f"{scope}/{ident}/{name} does not end with a newline"
    return tuple(lines[:-1])


@functools.lru_cache(maxsize=None)
def rows(scope: str, ident: str, object_name: str) -> tuple[dict, ...]:
    """The lines of one landing file. A JSON number with a fraction becomes a Decimal."""
    return tuple(
        json.loads(line, parse_float=decimal.Decimal)
        for line in raw_lines(scope, ident, file_name(ident, object_name))
    )


def manifest(scope: str, ident: str) -> dict:
    return json.loads((pack(scope) / ident / MANIFEST).read_text(encoding="utf-8"))


def all_rows(scope: str):
    """Every line of a pack: (product id, object name, line number from 1, row)."""
    for ident in batch_ids():
        if scope not in scopes_of(ident):
            continue
        for object_name in objects(ident):
            for number, row in enumerate(rows(scope, ident, object_name), start=1):
                yield ident, object_name, number, row


def all_text(scope: str) -> str:
    """Every landing file of a pack as one text (the manifests are left out)."""
    parts = []
    for ident in batch_ids():
        if scope in scopes_of(ident):
            for object_name in objects(ident):
                parts.extend(raw_lines(scope, ident, file_name(ident, object_name)))
    return "\n".join(parts)


def region_text(text: str, cell: str) -> str:
    """Put the region and the other region of a cell into a text of the fixture."""
    region = CELLS[cell]
    other = "US" if region == "EU" else "EU"
    return text.replace("<R>", region).replace("<O>", other)


# --- The ticks generator --------------------------------------------------------


@functools.lru_cache(maxsize=None)
def generator_module(ident: str):
    """Import one generator.py from its file, the way the runner does."""
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    path = products()[ident]["folder"] / "generator.py"
    spec = importlib.util.spec_from_file_location("dataproducts_generator_" + ident.replace(".", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def seedlib():
    """The helper package of the generators, imported from data-products/_lib.

    The two modules the package does not import by itself are imported here,
    so that seedlib.miniyaml and seedlib.runner are there whichever test runs
    first.
    """
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    import seedlib as package  # noqa: PLC0415 - the path is set just above

    importlib.import_module("seedlib.miniyaml")
    importlib.import_module("seedlib.runner")
    return package


# --- Landing rows -> RDF ----------------------------------------------------------


def term(curie: str) -> URIRef:
    """ifp:Holding -> the address of the term."""
    prefix, _, name = curie.partition(":")
    if prefix != "ifp" or not name:
        raise ValueError(f"{curie!r} is not written as ifp:<Name>")
    return IFP[name]


def entity_iri(class_curie: str, ident: str) -> URIRef:
    return ID[f"{semlib.snake(term(class_curie)[len(str(IFP)):])}/{ident}"]


def literal(prop: URIRef, value) -> Literal:
    datatype = semlib.terms_graph().value(prop, RDFS.range)
    if datatype in (None, XSD.string):
        return Literal(str(value))
    if datatype == XSD.boolean:
        return Literal(bool(value))
    return Literal(str(value), datatype=datatype)


def closed(mapping_object: dict, row: dict, on: str) -> bool:
    """True when the row stopped being true on or before a date."""
    name = mapping_object["time"].get("valid_to")
    return bool(name) and row.get(name) not in (None, "") and str(row[name]) <= on


def _filled(template: str, row: dict) -> bool:
    """True when every source column of an id template has a value."""
    return all(row.get(name) not in (None, "") for name in placeholders(template))


def links(mapping_object: dict, row: dict) -> list[dict]:
    """The relations of a mapping object that one row writes.

    A relation whose `from` or `to` id is built from a null or empty source
    column writes no link; that is not an error
    (docs/contracts/generated-layout.md, 3.3).
    """
    return [
        relation
        for relation in mapping_object.get("relations") or []
        if _filled(relation["from"]["id"], row) and _filled(relation["to"]["id"], row)
    ]


def build_graph(lines) -> tuple[Graph, dict]:
    """Turn landing rows into RDF through the mapping of their product.

    `lines` yields (product id, object name, line number, row). Returns the
    graph and, for every entity written, the line it came from.

    A second row for an entity that is already there (a later version, or a
    restatement) gets an address of its own, so that every row is checked on
    its own. The other end of a relation gets the class the mapping names;
    whether that entity exists is the business of entity resolution, not of
    the shapes.
    """
    graph = Graph()
    where: dict[URIRef, tuple] = {}
    for ident, object_name, number, row in lines:
        mapping_object = products()[ident]["mapping"]["objects"][object_name]
        renamed: dict[URIRef, URIRef] = {}
        for entity in mapping_object.get("entities") or []:
            subject = entity_iri(entity["class"], fill(entity["id"], row))
            if subject in where:
                version = URIRef(f"{subject}~{ident}~{object_name}~{number}")
                renamed[subject] = version
                subject = version
            where[subject] = (ident, object_name, number)
            graph.add((subject, RDF.type, term(entity["class"])))
            for name, source in (entity.get("properties") or {}).items():
                if row.get(source) is not None:
                    graph.add((subject, IFP[name], literal(IFP[name], row[source])))
        for relation in links(mapping_object, row):
            start = entity_iri(relation["from"]["class"], fill(relation["from"]["id"], row))
            start = renamed.get(start, start)
            end = entity_iri(relation["to"]["class"], fill(relation["to"]["id"], row))
            graph.add((start, term(relation["relation"]), end))
            graph.add((start, RDF.type, term(relation["from"]["class"])))
            graph.add((end, RDF.type, term(relation["to"]["class"])))
    return graph, where


def shape_violations(graph: Graph) -> dict[URIRef, list[str]]:
    """Check a graph against every shape of the ontology. Entity -> what it breaks."""
    conforms, report, _ = validate(
        graph,
        shacl_graph=semlib.all_shapes_graph(),
        inference="none",
        abort_on_first=False,
        meta_shacl=False,
        advanced=False,
    )
    found: dict[URIRef, list[str]] = {}
    for result in report.subjects(RDF.type, SH.ValidationResult):
        focus = report.value(result, SH.focusNode)
        path = report.value(result, SH.resultPath)
        component = report.value(result, SH.sourceConstraintComponent)
        found.setdefault(focus, []).append(f"{semlib.curie(path)} {semlib.curie(component)}")
    assert conforms == (not found)
    return {focus: sorted(messages) for focus, messages in found.items()}


# --- The row pipeline of ingestion, without a database ---------------------------


def _type_problem(prop: dict, value) -> str | None:
    """The contract's own checks on one value: required and datatype."""
    if value is None:
        return "required" if prop.get("required") else None
    kind = prop["logicalType"]
    good = {
        "string": lambda: isinstance(value, str),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda: (isinstance(value, int) and not isinstance(value, bool))
        or (isinstance(value, str) and bool(DECIMAL_RE.match(value))),
        "boolean": lambda: isinstance(value, bool),
        "date": lambda: isinstance(value, str) and _is_date(value),
        "timestamp": lambda: isinstance(value, str) and _is_stamp(value),
        "array": lambda: isinstance(value, list) and all(isinstance(item, str) for item in value),
    }[kind]()
    return None if good else "datatype"


def _is_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_stamp(value: str) -> bool:
    if not STAMP_RE.match(value):
        return False
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def tags(ident: str, row: dict, cell: str) -> tuple[str | None, tuple[str, ...] | None, str | None]:
    """Stages 2 and 3 for one row: (reason on failure, the walls, the residency)."""
    rules = products()[ident]["product"]
    registered = world()["walls"][cell]
    walls = rules["walls"]
    if walls["kind"] == "none":
        behind: tuple[str, ...] = ()
    elif walls["kind"] == "constant":
        behind = tuple(sorted(set(walls["walls"])))
        if any(wall not in registered for wall in behind):
            return "unknown_wall", None, None
    elif walls["kind"] == "column":
        value = row.get(walls["column"])
        if value in (None, ""):
            return "missing_wall_tag", None, None
        if registered.get(value) != walls["wall_key"]:
            return "unknown_wall", None, None
        behind = (value,)
    else:
        value = row.get(walls["column"])
        if not isinstance(value, list):
            return "missing_wall_tag", None, None
        if any(wall not in registered for wall in value):
            return "unknown_wall", None, None
        behind = tuple(sorted(set(value)))
    residency = rules["residency"]
    if residency["kind"] == "global":
        region = "GLOBAL"
    elif residency["kind"] == "cell":
        region = CELLS[cell]
    else:
        region = row.get(residency["column"])
        if region not in ("GLOBAL", CELLS[cell]):
            return "wrong_residency", behind, None
    return None, behind, region


def _targets(mapping_object: dict, row: dict) -> list[tuple[str, str]]:
    """The (class, id) pairs of a row that must exist: either end of a relation, and the subject of a series.

    In the order of the mapping, the `from` end of a relation before its `to` end.
    """
    out = []
    for relation in links(mapping_object, row):
        for end in ("from", "to"):
            if relation[end].get("resolve") == "must_exist":
                out.append((relation[end]["class"], fill(relation[end]["id"], row)))
    for series in mapping_object.get("series") or []:
        if series["subject"].get("resolve") == "must_exist":
            out.append((series["subject"]["class"], fill(series["subject"]["id"], row)))
    return out


def _own(mapping_object: dict, row: dict) -> set[tuple[str, str]]:
    """The (class, id) pairs of the entities one row writes itself."""
    return {(entity["class"], fill(entity["id"], row)) for entity in mapping_object.get("entities") or []}


def _writes(ident: str, mapping_object: dict, row: dict) -> list[tuple]:
    """The keys of what one row writes: the duplicate check works on these."""
    time = mapping_object["time"]
    valid_from = row.get(time["valid_from"])
    known_at = row.get(time["known_at"]) if time.get("known_at") else None
    out = []
    for entity in mapping_object.get("entities") or []:
        out.append(("entity", entity["class"], fill(entity["id"], row), valid_from, known_at))
    for relation in links(mapping_object, row):
        out.append(
            (
                "relation",
                relation["relation"],
                fill(relation["from"]["id"], row),
                fill(relation["to"]["id"], row),
                valid_from,
                known_at,
            )
        )
    for series in mapping_object.get("series") or []:
        out.append(("series", fill(series["series_id"], row), row.get(series["ts"]), known_at))
    return out


def load_order(cell: str) -> list[str]:
    """An order in which every product comes after the products it needs.

    A product needs the products that write the entities its rows must find,
    at either end of a relation or as the subject of a series, and the
    products its lineage names as inputs (docs/contracts/api/ingest.md, A7).
    The rows that are planted to fail are not looked at: a target that no
    product creates gives no order.
    """
    creators: dict[tuple[str, str], str] = {}
    lines = [item for scope in ("global", cell) for item in all_rows(scope)]
    for ident, object_name, _, row in lines:
        for entity in products()[ident]["mapping"]["objects"][object_name].get("entities") or []:
            creators.setdefault((entity["class"], fill(entity["id"], row)), ident)
    needs: dict[str, set[str]] = {ident: set() for ident, _, _, _ in lines}
    for ident, object_name, _, row in lines:
        for target in _targets(products()[ident]["mapping"]["objects"][object_name], row):
            creator = creators.get(target)
            if creator and creator != ident:
                needs[ident].add(creator)
    for ident in needs:
        for name in (products()[ident]["product"].get("lineage") or {}).get("inputs") or []:
            if name in needs and name != ident:
                needs[ident].add(name)
    order: list[str] = []
    while needs:
        ready = sorted(ident for ident, wanted in needs.items() if wanted <= set(order))
        assert ready, f"the products need each other in a circle: {needs}"
        order.append(ready[0])
        del needs[ready[0]]
    return order


@functools.lru_cache(maxsize=None)
def simulate_ingest(cell: str, repair: tuple | None = None) -> dict:
    """Put the global pack and one cell's pack through the row pipeline.

    `repair` changes one row before the run: (product, object, line number,
    ((column, value), ...)). A test uses it to mend the one fault of a planted
    bad row and to see the row pass.

    Returns {"order", "accepted", "rejected", "duplicates"}:
      accepted   (product, object, line, row, walls, residency)
      rejected   (product, object, line, row, reason, detail)
    The stages and their order are those of docs/contracts/api/ingest.md, A9.
    Stage 4 runs the contract's own checks (required, datatype, unique within
    the file) and the shapes of the ontology. Stage 6 looks at both ends of a
    relation: an end that must exist is met by an entity accepted before (of
    another product, another file or an earlier line) or written by the same
    line.
    """
    order = load_order(cell)
    rejected = []
    waiting = []
    for ident in order:
        scope = scopes_of(ident)[0] if scopes_of(ident) == ("global",) else cell
        for object_name in objects(ident):
            seen_keys = set()
            key_columns = primary_key(ident, object_name)
            for number, row in enumerate(rows(scope, ident, object_name), start=1):
                if repair and repair[:3] == (ident, object_name, number):
                    row = {**row, **dict(repair[3])}
                reason, behind, region = tags(ident, row, cell)
                detail = None
                if reason is None:
                    for prop in objects(ident)[object_name]["properties"]:
                        problem = _type_problem(prop, row.get(prop["name"]))
                        if problem:
                            reason, detail = "shape_violation", f"{problem}:{prop['name']}"
                            break
                if reason is None and key_columns:
                    key = tuple(row[name] for name in key_columns)
                    if key in seen_keys:
                        reason, detail = "shape_violation", "unique"
                    seen_keys.add(key)
                if reason is None:
                    waiting.append((ident, object_name, number, row, behind, region))
                else:
                    rejected.append((ident, object_name, number, row, reason, detail))

    # A row that stopped being true before the demo date is left out of the
    # shape check: together with the row that replaced it, it would look
    # like two values at once.
    graph, where = build_graph(
        (ident, name, number, row)
        for ident, name, number, row, _, _ in waiting
        if not closed(products()[ident]["mapping"]["objects"][name], row, world()["demo_date"])
    )
    broken: dict[tuple, list[str]] = {}
    for focus, messages in shape_violations(graph).items():
        # An address that no row wrote is the far end of a link to an entity
        # that does not exist. That is the business of entity resolution.
        if focus in where:
            broken.setdefault(where[focus], []).extend(messages)

    known: set[tuple[str, str]] = set()
    written: dict[tuple, dict] = {}
    accepted = []
    duplicates = []
    for ident, object_name, number, row, behind, region in waiting:
        mapping_object = products()[ident]["mapping"]["objects"][object_name]
        time = mapping_object["time"]
        reason = detail = None
        if (ident, object_name, number) in broken:
            reason, detail = "shape_violation", "; ".join(broken[(ident, object_name, number)])
        if reason is None:
            valid_from = row.get(time["valid_from"])
            valid_to = row.get(time["valid_to"]) if time.get("valid_to") else None
            known_at = row.get(time["known_at"]) if time.get("known_at") else None
            series = bool(mapping_object.get("series"))
            if not isinstance(valid_from, str) or not (_is_date(valid_from) or (series and _is_stamp(valid_from))):
                reason, detail = "bad_time", "valid_from"
            elif valid_to is not None and not (_is_date(valid_to) and valid_to > valid_from):
                reason, detail = "bad_time", "valid_to"
            elif known_at is not None and not (_is_stamp(known_at) and known_at <= INGEST_NOW):
                reason, detail = "bad_time", "known_at"
        if reason is None:
            own = _own(mapping_object, row)
            missing = [
                target for target in _targets(mapping_object, row) if target not in known and target not in own
            ]
            if missing:
                reason, detail = "unresolved_entity", f"{missing[0][0]} {missing[0][1]}"
        if reason is None:
            for key in _writes(ident, mapping_object, row):
                if key in written:
                    if written[key] == row:
                        duplicates.append((ident, object_name, number, row))
                    else:
                        reason, detail = "conflicting_duplicate", str(key)
                    break
        if reason is not None:
            rejected.append((ident, object_name, number, row, reason, detail))
            continue
        for key in _writes(ident, mapping_object, row):
            written[key] = row
        for entity in mapping_object.get("entities") or []:
            known.add((entity["class"], fill(entity["id"], row)))
        accepted.append((ident, object_name, number, row, behind, region))
    return {"order": order, "accepted": accepted, "rejected": rejected, "duplicates": duplicates}


def record_rows(ident: str, object_name: str, lines: int) -> int:
    """How many record rows a number of landing lines becomes: one per entity and per relation.

    True for lines whose link columns are all filled; a test shows that every
    accepted line of the demo data is one (rows_written counts line by line).
    """
    mapping_object = products()[ident]["mapping"]["objects"][object_name]
    per_line = (
        len(mapping_object.get("entities") or [])
        + len(mapping_object.get("relations") or [])
        + (1 if mapping_object.get("series") else 0)
    )
    return per_line * lines


def rows_written(ident: str, object_name: str, row: dict) -> int:
    """How many rows one landing line writes: its entities, its links with both ends, its series point."""
    mapping_object = products()[ident]["mapping"]["objects"][object_name]
    return (
        len(mapping_object.get("entities") or [])
        + len(links(mapping_object, row))
        + (1 if mapping_object.get("series") else 0)
    )


# --- The point-in-time selection rule (docs/contracts/data-model.md, 2.8) ---------


def select(versions: list[dict], as_of: str, known_at: str) -> dict | None:
    """What was true on the as-of date, as known at the known-at moment.

    `versions` are the rows of one entity, each with valid_from, valid_to
    (None = open) and known_at. First: for each valid_from, the latest
    statement received in time. Then: the version in force on the as-of date.
    """
    known: dict[str, dict] = {}
    for row in versions:
        if row["known_at"] <= known_at:
            best = known.get(row["valid_from"])
            if best is None or row["known_at"] > best["known_at"]:
                known[row["valid_from"]] = row
    in_force = [
        row
        for row in known.values()
        if row["valid_from"] <= as_of and (row["valid_to"] is None or row["valid_to"] > as_of)
    ]
    return max(in_force, key=lambda row: row["valid_from"]) if in_force else None
