"""Compiled templates (7.5): CMP-06, CMP-07 (the insertion half), CMP-67 and OLG-14.

Every team template is a .cypher and a .yaml file (an algorithm template the .yaml only); the
compiler writes the :Build match into every compiled text itself (fix D1).
"""

from __future__ import annotations

import json

import pytest

from compiler.templates import CYPHER_BUILD, IDENTITY_PROBE, PLATFORM_SLOTS
from conftest import ROOT, doc

CONTRACTS = ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard")
PROVENANCE = ("AS _prov_source", "AS _prov_valid_from", "AS _prov_valid_to", "AS _prov_known_at")


def all_compiled(real):
    return {path: json.loads(data) for path, data in real.files.items()
            if path.startswith("templates/") and not path.startswith("templates/_platform/")}


def lookups(real):
    """The compiled look-ups (kind graph): one Cypher text each; traversals and algorithms are
    tested in tests/test_cypher*.py."""
    return {path: template for path, template in all_compiled(real).items() if template["kind"] == "graph"}


def texts_of(template) -> list:
    """Every compiled Cypher text of a template: the look-up, the traversal step, the algorithm's."""
    if template["cypher"]:
        return [template["cypher"]]
    if template["traversal"]:
        return [template["traversal"]["step"]]
    return [text for key, text in sorted(template["algorithm"].items())
            if key in ("count", "project", "stream") and text]


def test_every_operation_of_every_contract_has_a_compiled_template(real):
    for contract in CONTRACTS:
        document = doc(real, f"contracts/{contract}.json")
        for operation in document["operations"]:
            assert f"templates/{contract}/{operation['name']}.json" in real.files


def test_one_engine_and_no_sparql_member(real):
    """From branch 54 every compiled template runs on Neo4j only: no sparql, no translated_sql."""
    for path, template in all_compiled(real).items():
        assert template["engines"] == ["neo4j"], path
        assert "sparql" not in template and "translated_sql" not in template, path
    assert not any(path.startswith("ontop/") for path in real.files)


def test_cmp06_every_template_carries_the_identity_check_in_the_exact_form(real):
    """CMP-06 (fix D1): every compiled text begins with the compiler's :Build match, filled from the
    four platform slots."""
    templates = all_compiled(real)
    assert len(templates) >= 25
    for path, template in templates.items():
        assert template["identity_check"] is True, path
        assert template["platform_slots"] == PLATFORM_SLOTS, path
        for text in texts_of(template):
            assert text.startswith(CYPHER_BUILD), path
            assert text.count(":Build {") == 1, path


def test_cmp06_the_identity_probe(real):
    """The probe keeps its SQL form only (generated-layout.md 7.5): the query API runs it on the
    build's staging schema; the :Build match inside every compiled text takes the place of the ASK."""
    probe = doc(real, "templates/_platform/identity_probe.json")
    assert probe == IDENTITY_PROBE
    assert set(probe) == {"operation", "platform_slots", "sql"} and probe["platform_slots"] == PLATFORM_SLOTS
    assert probe["sql"] == "SELECT build_id, projection, wall_scope, region FROM build_identity"


def test_cmp67_the_platform_neo4j_templates(real):
    """CMP-67: the five platform templates of generated-layout.md 7.5 are generated, in the form the
    slot supervisor loads (kind graph, engines neo4j, deny false) and the builder's S1n to S8n read.
    Also CMP-57: each holds the :Build match and only write_probe holds a write clause (the team
    checker leaves templates/_platform/ out: the team template tests of this file and test_cypher.py)."""
    from compiler.templates import PLATFORM_NEO4J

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
def test_every_compiled_lookup_ends_with_its_limit(real, contract):
    """The compiler adds LIMIT <limit + 1> after the final ORDER BY, so the query API can set truncated."""
    for path, template in lookups(real).items():
        if not path.startswith(f"templates/{contract}/"):
            continue
        text = template["cypher"]
        assert "$_p_" not in text and "{{" not in text, path
        assert text.endswith(f" LIMIT {template['result']['limit'] + 1}"), path


def test_the_provenance_columns(real):
    for path, template in lookups(real).items():
        text = template["cypher"]
        if template["aggregate"]:
            assert "_prov_" not in text, path
            assert template["result"]["subject"]["var"] is None and template["result"]["subject"]["class"] is None
            continue
        returned = text.rsplit("\nRETURN ", 1)[1]
        assert all(column in returned for column in PROVENANCE), path
        subject = template["result"]["subject"]
        assert subject["var"] and subject["class"].startswith("ifp:"), path
        for column in template["result"]["columns"]:
            if column["type"] == "decimal":
                assert isinstance(column["scale"], int), (path, column)


def test_the_slice_template(real):
    template = doc(real, "templates/risk/factor_exposure_changes.json")
    assert template["parameters"] == [{"class": "portfolio", "encoder": "entity", "name": "portfolio", "required": True}]
    assert {c["name"]: c.get("scale") for c in template["result"]["columns"]}["weekly_change"] == 2
    assert "exposure.source AS _prov_source" in template["cypher"]
    assert template["source_sha256"].startswith("sha256:") and len(template["source_sha256"]) == 71


def test_a_link_template_gets_provenance_on_the_link(real):
    template = doc(real, "templates/research/issuer_suppliers.json")
    assert "link.source AS _prov_source" in template["cypher"]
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
    """CMP-07: no team template writes :Build; every compiled one has exactly the compiler's."""
    paths = sorted(ROOT.glob("agents/*/templates/*.cypher"))
    assert paths and not sorted(ROOT.glob("agents/*/templates/*.rq"))
    for path in paths:
        code = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("//")]
        assert ":Build" not in "\n".join(code), path
    for path, template in lookups(real).items():
        assert template["cypher"].count(":Build") == 1, path


def test_olg14_the_build_identity_term_is_used_by_the_compiler(real):
    """OLG-14: ifp:Build has its node in the label map, its four values are the export's
    build_identity, and every compiled template matches it."""
    label_map = doc(real, "graph/label_map.json")
    assert "Build" in json.dumps(label_map)
    for contract in CONTRACTS:
        for path, template in all_compiled(real).items():
            if path.startswith(f"templates/{contract}/"):
                assert all(text.startswith(CYPHER_BUILD) for text in texts_of(template)), path
