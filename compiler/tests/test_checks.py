"""Data checks compiled from the SHACL shapes (7.7): CMP-18. The compiled checks are run with the
reference runner on a fixture row set with one bad row; pySHACL, run on the same rows turned
into a graph, finds the same row bad.
"""

from __future__ import annotations

import datetime

import pyshacl
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD

from compiler import datachecks
from conftest import ROOT, doc

IFP = Namespace("https://ifp.example/ontology#")
ID = "https://ifp.example/id/"
STARTED = datetime.datetime(2026, 12, 22, 8, 0, tzinfo=datetime.timezone.utc)

GOOD = [
    {"holding_id": "HLD-1", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001", "instrument_id": "INS-GL-0001",
     "quantity": 457, "weight_pct": "3.1", "valid_from": "2026-09-30", "reported_at": "2026-09-30T18:00:00Z"},
    {"holding_id": "HLD-2", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001", "instrument_id": "INS-GL-0002",
     "quantity": "12", "weight_pct": "0.4", "valid_from": "2026-09-30", "reported_at": "2026-09-30T18:00:00Z"},
]
BAD = {"holding_id": "HLD-3", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001", "instrument_id": "INS-GL-0003",
       "quantity": 5, "weight_pct": "101.0", "valid_from": "2026-09-30", "reported_at": "2026-09-30T18:00:00Z"}


def _graph(rows: list[dict]) -> Graph:
    graph = Graph()
    for row in rows:
        node = URIRef(f"{ID}holding/{row['holding_id']}")
        graph.add((node, RDF.type, IFP.Holding))
        graph.add((node, IFP.quantity, Literal(str(row["quantity"]), datatype=XSD.decimal)))
        graph.add((node, IFP.weightPct, Literal(row["weight_pct"], datatype=XSD.decimal)))
    return graph


def _shapes() -> Graph:
    graph = Graph()
    graph.parse(ROOT / "ontology" / "clients" / "shapes.ttl", format="turtle")
    return graph


def test_cmp18_the_bad_row_is_reported_the_good_ones_pass(real):
    checks = doc(real, "checks/internal.holdings.checks.json")
    result = datachecks.run(checks, "holdings", GOOD + [BAD], STARTED)
    assert result["failed"] == {3: ["holdings.weight_pct.range"]}
    assert result["accepted"] == 2


def test_cmp18_pyshacl_agrees_on_the_same_rows():
    conforms, report, _ = pyshacl.validate(_graph(GOOD + [BAD]), shacl_graph=_shapes(), inference="none")
    assert not conforms
    focus = {str(o) for o in report.objects(None, URIRef("http://www.w3.org/ns/shacl#focusNode"))}
    assert focus == {f"{ID}holding/HLD-3"}
    assert pyshacl.validate(_graph(GOOD), shacl_graph=_shapes(), inference="none")[0]


def test_cmp18_every_kind_of_check(real):
    checks = doc(real, "checks/internal.holdings.checks.json")
    kinds = {c["kind"] for c in checks["checks"]}
    assert {"required", "datatype", "scale", "range", "unique"} <= kinds
    cases = {
        "holdings.weight_pct.scale": dict(GOOD[0], holding_id="X1", weight_pct="3.15"),
        "holdings.quantity.type": dict(GOOD[0], holding_id="X2", quantity=4.5),
        "holdings.holding_id.required": {k: v for k, v in GOOD[0].items() if k != "holding_id"},
        "holdings.primary_key.unique": dict(GOOD[0]),
    }
    for check_id, row in cases.items():
        result = datachecks.run(checks, "holdings", [GOOD[0], row] if check_id.endswith("unique") else [row], STARTED)
        assert any(check_id in reasons for reasons in result["failed"].values()), check_id


def test_cmp18_patterns_lists_and_scores(real):
    checks = doc(real, "checks/internal.mandates.checks.json")
    by_kind = {}
    for check in checks["checks"]:
        by_kind.setdefault(check["kind"], []).append(check)
    assert "pattern" in by_kind and "in" in by_kind
    for product in ("reference.issuers", "internal.holdings", "market.ticks"):
        for check in doc(real, f"checks/{product}.checks.json")["checks"]:
            assert check["severity"] in ("reject", "score")
            assert check["id"].startswith(check["object"] + ".")
    not_future = [c for p in real.files if p.startswith("checks/")
                  for c in doc(real, p)["checks"] if c["kind"] == "not_future"]
    assert all(c["severity"] in ("score", "reject") for c in not_future)


def test_every_shape_rule_of_a_mapped_property_becomes_a_check(real):
    """Each sh:pattern, sh:in, sh:minInclusive and sh:maxInclusive of a mapped property is a check."""
    from compiler import ontology
    from compiler.common import Problems, snake

    onto = ontology.load(ROOT, Problems(ROOT))
    tables = {f"rec.{snake(c)}": c for c in onto.classes}
    for path in sorted(p for p in real.files if p.startswith("ingest/")):
        plan = doc(real, path)
        checks = {c["id"] for c in doc(real, path.replace("ingest/", "checks/").replace(".plan.", ".checks."))["checks"]}
        for obj, item in plan["objects"].items():
            for write in item["writes"]:
                if write["table"] not in tables or "columns" not in write:
                    continue
                shapes = {snake(p.name): p for p in onto.props(tables[write["table"]])}
                for column, source in write["columns"].items():
                    shape = shapes[column]
                    assert f"{obj}.{source}.type" in checks, (path, source)
                    if shape.pattern:
                        assert f"{obj}.{source}.pattern" in checks
                    if shape.values:
                        assert f"{obj}.{source}.in" in checks
                    if shape.min is not None or shape.max is not None:
                        assert f"{obj}.{source}.range" in checks
                    if shape.required:
                        assert f"{obj}.{source}.required" in checks
