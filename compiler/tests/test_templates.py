"""Compiled templates (7.5): CMP-06, CMP-07 (the insertion half), and OLG-14."""

from __future__ import annotations

import json

import pytest
from rdflib.plugins.sparql.parser import parseQuery

from compiler import sparql
from compiler.build import generate
from compiler.templates import IDENTITY_LINE, IDENTITY_PROBE, PLATFORM_SLOTS
from conftest import ROOT, doc, edit_text
from fill import PLATFORM, fill, sample_parameters

CONTRACTS = ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard")


def compiled(real):
    """The compiled templates with a SPARQL form (until branch 54); the Cypher forms: tests/test_cypher*.py."""
    return {path: template for path, template in all_compiled(real).items() if template.get("sparql")}


def all_compiled(real):
    return {path: json.loads(data) for path, data in real.files.items()
            if path.startswith("templates/") and not path.startswith("templates/_platform/")}


def test_every_operation_of_every_contract_has_a_compiled_template(real):
    for contract in CONTRACTS:
        document = doc(real, f"contracts/{contract}.json")
        for operation in document["operations"]:
            assert f"templates/{contract}/{operation['name']}.json" in real.files


def test_cmp06_every_template_carries_the_identity_check_in_the_exact_form(real):
    """CMP-06 (fix D1): once, in the outermost WHERE group, filled from the four platform slots."""
    templates = compiled(real)
    assert len(templates) >= 25
    for path, template in templates.items():
        text = template["sparql"]
        assert template["identity_check"] is True, path
        assert template["platform_slots"] == PLATFORM_SLOTS, path
        assert text.count(IDENTITY_LINE) == 1, path
        lines = text.split("\n")
        where = next(i for i, line in enumerate(lines) if line.startswith(("WHERE {", "ASK {")))
        assert lines[where + 1] == "  " + IDENTITY_LINE, path


def test_cmp06_the_identity_probe(real):
    probe = doc(real, "templates/_platform/identity_probe.json")
    assert probe == IDENTITY_PROBE
    assert IDENTITY_LINE in probe["sparql"] and probe["platform_slots"] == PLATFORM_SLOTS
    parseQuery(fill({"parameters": [], "sparql": probe["sparql"]}, {}, PLATFORM))


def test_cmp67_the_platform_neo4j_templates(real):
    """CMP-67: the five platform templates of generated-layout.md 7.5 are generated, in the form the
    slot supervisor loads (kind graph, engines neo4j, deny false) and the builder's S1n to S8n read."""
    from compiler.templates import CYPHER_BUILD, PLATFORM_NEO4J

    names = {"build_node", "publish_counts", "publish_walls", "publish_residency", "write_probe"}
    assert set(PLATFORM_NEO4J) == names
    for name in names:
        template = doc(real, f"templates/_platform/{name}.json")
        assert template == PLATFORM_NEO4J[name], name
        assert (template["contract"], template["operation"], template["kind"], template["engines"]) == \
            ("_platform", name, "graph", ["neo4j"]), name
        assert template["deny"] is False and template["platform_slots"] == PLATFORM_SLOTS, name
        text = template["cypher"]
        for part in text.split("\nUNION ALL\n"):
            assert part.startswith(CYPHER_BUILD + "\n"), name                 # every part holds the :Build match
        assert ("CREATE" in text) == (name == "write_probe"), name          # the only write clause
        assert {p["name"] for p in template["cypher_parameters"]} == \
            {"publish_walls": {"walls"}, "publish_residency": {"region"}}.get(name, set()), name
    build_node = doc(real, "templates/_platform/build_node.json")["cypher"]
    assert build_node.endswith("RETURN _b.buildId AS buildId, _b.projection AS projection, _b.wallScope AS wallScope, "
                               "_b.region AS region, _b.asOf AS asOf, _b.knownAt AS knownAt")
    counts = doc(real, "templates/_platform/publish_counts.json")["cypher"]
    assert "'label' AS kind, name, count(*) AS n" in counts and "'type' AS kind, type(r) AS name" in counts
    assert "NOT n:Build" not in counts                                     # the one :Build node is counted
    for name in ("publish_walls", "publish_residency"):
        # the aggregate in its own WITH: Neo4j 5 refuses `nodes + count(r)` (found at L2, ONT-43)
        assert doc(real, f"templates/_platform/{name}.json")["cypher"].endswith(
            "WITH nodes, count(r) AS relationships\nRETURN nodes + relationships AS outside")


@pytest.mark.parametrize("contract", CONTRACTS)
def test_every_compiled_template_is_a_valid_query_once_filled(real, contract):
    for path, template in compiled(real).items():
        if not path.startswith(f"templates/{contract}/"):
            continue
        text = fill(template, sample_parameters(template), PLATFORM)
        assert "{{" not in text and "?_p_" not in text, path
        query, problems = sparql.parse(text)
        assert query is not None and not problems, (path, problems)
        assert text.endswith(f"LIMIT {template['result']['limit'] + 1}"), path


def test_the_provenance_pattern_and_columns(real):
    for path, template in compiled(real).items():
        text = template["sparql"]
        if template["aggregate"]:
            assert "_prov_" not in text, path
            assert template["result"]["subject"]["var"] is None and template["result"]["subject"]["class"] is None
            continue
        select = next(line for line in text.split("\n") if line.startswith("SELECT"))
        assert select.endswith("?_prov_source ?_prov_valid_from ?_prov_valid_to ?_prov_known_at"), path
        subject = template["result"]["subject"]
        assert subject["var"] and subject["class"].startswith("ifp:"), path
        for column in template["result"]["columns"]:
            if column["type"] == "decimal":
                assert isinstance(column["scale"], int), (path, column)


def test_the_slice_template(real):
    template = doc(real, "templates/risk/factor_exposure_changes.json")
    assert template["parameters"] == [{"class": "portfolio", "encoder": "entity", "name": "portfolio", "required": True}]
    assert {c["name"]: c.get("scale") for c in template["result"]["columns"]}["weekly_change"] == 2
    assert "?exposure ifp:recSource ?_prov_source" in template["sparql"]
    assert template["source_sha256"].startswith("sha256:") and len(template["source_sha256"]) == 71


def test_a_link_node_template_gets_provenance_on_the_link(real):
    template = doc(real, "templates/research/issuer_suppliers.json")
    assert "?link ifp:recSource ?_prov_source" in template["sparql"]
    assert {c["name"]: c.get("scale") for c in template["result"]["columns"]}["revenue_share_pct"] == 1


def test_system_templates_are_the_projections_own(real):
    """A system contract reuses operations of its projection's contract (section 6)."""
    for operation in ("funds_by_domicile", "fund_regulation"):
        mine = doc(real, f"templates/sys-sample-dashboard/{operation}.json")
        ops = doc(real, f"templates/ops/{operation}.json")
        assert mine["contract"] == "sys-sample-dashboard" and ops["contract"] == "ops"
        assert {k: v for k, v in mine.items() if k != "contract"} == {k: v for k, v in ops.items() if k != "contract"}
    assert not any(p.startswith("templates/sys-sample-dashboard/fund_holdings") for p in real.files)


def test_cmp07_a_template_without_an_identity_join_gets_the_compilers(real):
    """CMP-07: no team template writes ifp:Build; every compiled one has exactly the compiler's."""
    for path in sorted(ROOT.glob("agents/*/templates/*.rq")):
        assert "ifp:Build" not in path.read_text(encoding="utf-8"), path
    for template in compiled(real).values():
        assert template["sparql"].count("ifp:Build") == 1


def test_cmp07_an_insertion_cannot_be_dropped(root):
    """A template that gains an extra sub-group still gets one identity check, in the outer group."""
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq",
              "  BIND (?_p_portfolio AS ?portfolio)", "  { ?benchmark ifp:name ?benchmark_name }\n  BIND (?_p_portfolio AS ?portfolio)")
    template = json.loads(generate(root).files["templates/risk/portfolio_overview.json"])
    assert template["sparql"].count(IDENTITY_LINE) == 1
    assert template["sparql"].split("\n")[4] == "  " + IDENTITY_LINE


def test_olg14_the_build_identity_term_is_used_by_the_compiler(real):
    """OLG-14: ifp:Build and its four values are mapped for every contract and joined by every template."""
    for contract in CONTRACTS:
        mapping = real.files[f"ontop/{contract}/mapping.obda"].decode()
        assert "a ifp:Build ; ifp:buildId {build_id}^^xsd:string ; ifp:buildProjection {projection}^^xsd:string ; " \
               "ifp:buildWallScope {wall_scope}^^xsd:string ; ifp:buildRegion {region}^^xsd:string" in mapping
        assert 'FROM "__BUILD_SCHEMA__"."build_identity"' in mapping
        ontology = real.files[f"ontop/{contract}/ontology.ttl"].decode()
        for term in ("ifp:Build a owl:Class", "ifp:buildId a owl:DatatypeProperty", "ifp:buildRegion a owl:DatatypeProperty"):
            assert term in ontology
    assert "ifp:Build" not in real.files["ontop/steward/mapping.obda"].decode()
