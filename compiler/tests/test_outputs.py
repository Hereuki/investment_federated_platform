"""The other generated files: OLG-15, the Ontop mappings and lenses (the offline part of CMP-16 and
CMP-17), the builder and ingest plans, the compiled contracts and questions, the catalog lists,
the taxonomy lists and the policy data.
"""

from __future__ import annotations

import json
import re

import yaml
from rdflib import Graph

from compiler import ontology
from compiler.build import validate
from compiler.common import Problems, snake
from conftest import ROOT, doc

AGENTS = ("research", "risk", "client", "trading", "ops")
CONTRACTS = AGENTS + ("sys-sample-dashboard",)


def test_olg15_every_term_used_anywhere_exists(real):
    """OLG-15: run through the compiler. The real sources validate (no unknown_term), and every
    ifp: term of every compiled template and mapping is a term of the ontology or a platform term."""
    validate(ROOT)
    onto = ontology.load(ROOT, Problems(ROOT))
    known = set(onto.classes) | set(onto.relations) | set(onto.properties) | set(onto.attribute_names())
    known |= {"Build", "buildId", "buildProjection", "buildWallScope", "buildRegion", "recSource", "recValidFrom",
              "recValidTo", "recKnownAt", "Link", "linkRelation", "linkFrom", "linkTo", "weight"}
    for path, data in real.files.items():
        if path.startswith(("templates/", "ontop/")) and not path.endswith("lenses.json"):
            text = (json.loads(data).get("sparql") or "") if path.endswith(".json") else data.decode()
            for term in re.findall(r"\bifp:([A-Za-z][A-Za-z0-9]*)", text):
                assert term in known, (path, term)


def test_every_template_term_is_mapped_for_its_contract(real):
    """What a template reads, its contract's mapping provides (CMP-16, without Ontop)."""
    for contract in CONTRACTS:
        mapping = real.files[f"ontop/{contract}/mapping.obda"].decode()
        for path in (p for p in real.files if p.startswith(f"templates/{contract}/")):
            text = doc(real, path).get("sparql") or ""  # a Cypher-only template has no SPARQL form
            for term in set(re.findall(r"\bifp:([A-Za-z][A-Za-z0-9]*)", text)):
                assert f"ifp:{term} " in mapping, (path, term)


def test_mappings_read_only_the_contracts_columns(real):
    """4.2: the Risk mapping holds a mandate's name only; the Client mapping its objective too."""
    risk = real.files["ontop/risk/mapping.obda"].decode()
    client = real.files["ontop/client/mapping.obda"].decode()
    assert "ifp:objective" not in risk and "ifp:objective" in client
    assert 'SELECT id, name, source, valid_from, known_at FROM "__BUILD_SCHEMA__"."n_mandate"' in risk
    assert "e_supplies_to_link_revenue_share_pct" in real.files["ontop/research/mapping.obda"].decode()
    for contract in CONTRACTS:
        text = real.files[f"ontop/{contract}/mapping.obda"].decode()
        assert text.startswith("[PrefixDeclaration]\nifp:    https://ifp.example/ontology#\n")
        assert "reach_" not in text and '"chunk"' not in text and "tick_slice" not in text
        Graph().parse(data=real.files[f"ontop/{contract}/ontology.ttl"].decode(), format="turtle")
    assert real.files["ontop/sys-sample-dashboard/mapping.obda"] == real.files["ontop/ops/mapping.obda"]


def test_steward_mapping_and_lenses(real):
    """7.3 (CMP-17 without Ontop): one lens per view, keys and non-null columns; the mapping reads the lenses."""
    lenses = doc(real, "ontop/steward/lenses.json")["relations"]
    onto = ontology.load(ROOT, Problems(ROOT))
    assert len(lenses) == len(onto.classes) + len(onto.relations)
    holding = next(lens for lens in lenses if lens["name"] == ['"stwl"', '"holding"'])
    assert holding == {"baseRelation": ['"stw"', '"holding"'], "name": ['"stwl"', '"holding"'], "type": "BasicLens",
                       "columns": {"added": [], "hidden": []},
                       "nonNullConstraints": {"added": ['"id"', '"source"', '"valid_from"', '"known_at"']},
                       "uniqueConstraints": {"added": [{"determinants": ['"id"'], "name": "holding_uq"}]}}
    # Ontop 5.5.0 (JsonBasicLens) reads exactly these fields; "base" is not one of them, and a lens
    # without "baseRelation" or "columns" stops Ontop with a NullPointerException.
    for lens in lenses:
        assert {"name", "baseRelation", "columns", "type"} <= lens.keys() and "base" not in lens
        assert lens["type"] == "BasicLens" and lens["columns"] == {"added": [], "hidden": []}
    relation = next(lens for lens in lenses if lens["name"] == ['"stwl"', '"rel_issued_by"'])
    assert relation["uniqueConstraints"]["added"][0]["determinants"] == ['"src_id"', '"dst_id"']
    mapping = real.files["ontop/steward/mapping.obda"].decode()
    assert 'FROM "stwl"."holding"' in mapping and '"stw".' not in mapping and "ifp:weight {weight}" not in mapping
    views = real.files["db/record/0005_stw_views.sql"].decode()
    for lens in lenses:
        assert f"CREATE VIEW stw.{lens['baseRelation'][1].strip(chr(34))} " in views


def test_builder_plans(real):
    plan = doc(real, "builder/risk.plan.json")
    assert plan["sources"] == sorted(plan["sources"]) and "market.ticks" not in plan["sources"]
    assert {"internal.holdings", "internal.mandates", "reference.fund_holdings", "reference.security_master",
            "derived.factor_exposures", "market.factor_returns"} <= set(plan["sources"])
    mandate = next(n for n in plan["nodes"] if n["class"] == "ifp:Mandate")
    assert mandate["columns"] == [{"name": "name", "type": "text"}]
    holding = next(n for n in plan["nodes"] if n["class"] == "ifp:Holding")
    assert {"name": "weight_pct", "scale": 1, "type": "numeric"} in holding["columns"]
    edge = next(e for e in plan["edges"] if e["relation"] == "ifp:holdsInstrument")
    assert edge["weight"] == {"column": "weight_pct", "kind": "attribute", "scale": "0.01", "table": "n_holding"}
    chain = next(c for c in plan["chains"] if c["name"] == "portfolio_issuer")
    assert chain["steps"] == [{"edge": "e_held_in", "reverse": True}, {"edge": "e_holds_instrument", "reverse": False},
                              {"edge": "e_issued_by", "reverse": False}]
    chunk = next(c for c in plan["chunks"] if c["profile"] == "holding_summary")
    assert chunk["refs"] == [[{"edge": "e_held_in", "reverse": False}], [{"edge": "e_holds_instrument", "reverse": False}],
                             [{"edge": "e_holds_instrument", "reverse": False}, {"edge": "e_issued_by", "reverse": False}]]
    research = doc(real, "builder/research.plan.json")
    supplies = next(e for e in research["edges"] if e["relation"] == "ifp:suppliesTo")
    assert supplies["attributes"] == [{"name": "revenue_share_pct", "scale": 1, "type": "numeric"}]
    for agent in AGENTS:
        plan = doc(real, f"builder/{agent}.plan.json")
        assert all(s["kind"] in ("eod_close", "factor_return", "macro_value") for s in plan["series"])
        assert "market.ticks" not in plan["sources"]


def test_ingest_plans(real):
    plan = doc(real, "ingest/internal.holdings.plan.json")
    assert plan["walls"] == {"column": "mandate_id", "kind": "column", "wall_key": "mandate"}
    assert plan["residency"] == {"kind": "cell"}
    writes = plan["objects"]["holdings"]["writes"]
    assert writes[0] == {"columns": {"quantity": "quantity", "weight_pct": "weight_pct"}, "id": "{holding_id}",
                         "table": "rec.holding"}
    assert {"dst_id": "{portfolio_id}", "resolve": {"mode": "must_exist", "table": "rec.portfolio"},
            "src_id": "{holding_id}", "table": "rec.rel_held_in"} in writes
    ticks = doc(real, "ingest/market.ticks.plan.json")
    assert {w["table"] for w in ticks["objects"]["ticks"]["writes"]} == {"ts.tick"}
    eod = doc(real, "ingest/market.eod_prices.plan.json")
    assert any(w["table"] == "ts.series_value" and w["kind"] == "eod_close"
               for obj in eod["objects"].values() for w in obj["writes"])


def test_compiled_contracts(real):
    risk = doc(real, "contracts/risk.json")
    assert risk["agent"] == "risk" and risk["caller"] == {"agent": "risk", "kind": "agent"}
    assert risk["display_name"] == "Risk agent" and risk["max_steps"] == 6
    assert [o["name"] for o in risk["operations"]] == sorted(o["name"] for o in risk["operations"])
    totals = next(o for o in risk["operations"] if o["name"] == "holding_totals")
    assert {k: v for k, v in totals.items() if k != "engines"} == {
        "aggregate": True, "kind": "graph", "name": "holding_totals",
        "summary": "Number of holdings of the mandate portfolio, by weight band."}
    assert "ontop" in totals["engines"] or "neo4j" in totals["engines"]
    assert risk["terms"]["properties"] == {"ifp:Mandate": ["ifp:name"]}
    assert risk["guarantees"] == {"max_build_age_hours": 168, "min_quality_score": "0.900"}
    assert risk["platform_operations"] == sorted(risk["platform_operations"])


def test_questions_routing_form_holds_no_expected_value(real):
    """4.5: the routing form keeps id, question, scopes, cells, time, use and expect.operation and
    parameters; expected values stay in the test form, which the builder alone holds."""
    for agent in AGENTS:
        source = yaml.safe_load((ROOT / "agents" / agent / "questions.yaml").read_text(encoding="utf-8"))
        routing = doc(real, f"questions/{agent}.json")
        tests = doc(real, f"questions/{agent}.tests.json")
        assert routing["agent"] == tests["agent"] == agent
        assert len(routing["questions"]) == len(source["questions"])
        for entry in routing["questions"]:
            assert set(entry) <= {"id", "question", "scopes", "cells", "time", "use", "expect"}
            assert set(entry["expect"]) <= {"operation", "parameters"}
            assert entry["cells"] in (["eu"], ["us"], ["eu", "us"])
        keys = [(q["id"], q["cells"][0]) for q in routing["questions"]]
        assert keys == sorted(keys)
        assert all("publish_test" in q["use"] for q in tests["questions"])
        assert len(tests["questions"]) == sum("publish_test" in q["use"] for q in source["questions"])
        assert "WALLMARK-" not in real.files[f"questions/{agent}.json"].decode()


def test_catalog_lists(real):
    products = doc(real, "catalog/products.json")
    assert len(products["products"]) == 21
    holdings = next(p for p in products["products"] if p["product"] == "internal.holdings")
    assert holdings["wall_rule"] == {"column": "mandate_id", "kind": "column", "wall_key": "mandate"}
    assert holdings["contract"]["id"] == "internal.holdings" and holdings["ingest_mode"] == "batch"
    owners = {o["owner"]: o for o in products["owners"]}
    assert owners["internal-data"] == {"kind": "data-domain", "name": "Internal data", "owner": "internal-data"}
    assert owners["risk-team"]["kind"] == "agent-team" and owners["platform"]["kind"] == "platform"
    glossary = doc(real, "catalog/glossary.json")["terms"]
    terms = {t["term"]: t for t in glossary}
    assert [t["term"] for t in glossary] == sorted(terms)
    assert terms["ifp:revenueSharePct"]["kind"] == "attribute" and terms["ifp:revenueSharePct"]["domain"] == "instruments"
    assert terms["tax:sector-standin/A1"]["kind"] == "concept"
    assert terms["ifp:Mandate"]["fibo_iri"] is None and terms["ifp:Person"]["describes_person"] is True
    assert "ifp:Build" not in terms and "ifp:Link" not in terms
    for entry in glossary:
        assert set(entry) == {"term", "kind", "label", "other_names", "definition", "domain", "fibo_iri",
                              "describes_person"}


def test_taxonomy_lists(real):
    sector = doc(real, "taxonomies/sector-standin.json")
    assert sector["concept_class"] == "ifp:SectorNode" and sector["id_prefix"] == "SEC-" and sector["levels"] == 3
    assert len(sector["concepts"]) == 40
    assert {"broader": "A", "code": "A1", "id": "SEC-A1", "label": "Stand-in Group A1", "level": 2} in sector["concepts"]
    factors = doc(real, "taxonomies/riskfactor-standin.json")
    assert sorted(c["code"] for c in factors["concepts"]) == sorted(
        ["VALUE", "MOMENTUM", "SIZE", "QUALITY", "LOWVOL", "GROWTH", "CARRY", "TERM"])


def test_policy_data(real):
    """7.8: the same bytes in two places; every key; the nine caps; the contracts."""
    assert real.files["policy/data.json"] == real.files["policy/bundle/data.json"]
    data = doc(real, "policy/data.json")["ifp"]
    assert set(data) == {"caps", "contracts", "model_routing", "purposes", "role_agents", "standing_builds",
                         "wall_scopes", "walls"}
    # the nine caps and the eleven of drawing 07 (generated-layout.md 5, branch 45)
    assert len(data["caps"]) == 20 and data["caps"]["chain_depth_cap"] == 4
    assert data["caps"]["projection_max_nodes"] == 17728 and data["caps"]["projection_max_relationships"] == 62520
    risk = dict(data["contracts"]["risk"])
    kinds = risk.pop("operation_kinds")  # branch 45: the policy's request.kind per operation
    assert kinds == {name: "graph" for name in risk["operations"]}
    assert risk == {
        "caller": {"agent": "risk", "kind": "agent"},
        "operations": ["factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures",
                       "portfolio_overview"],
        "platform_operations": ["catalog_lookup", "request_build", "semantic_search", "series_at"],
        "projection": "risk", "purpose": "risk_oversight", "surface": "rest"}
    assert data["wall_scopes"]["eu-m001"] == {"all_walls": False, "cell": "eu", "label": "Mandate M-EU-001 (EU)",
                                              "region": "EU", "slug": "m001", "walls": ["M-EU-001"]}
    assert data["wall_scopes"]["eu-all"]["all_walls"] is True
    assert data["wall_scopes"]["eu-all"]["walls"] == ["M-EU-001", "M-EU-002", "RL-EU-01"]
    assert data["walls"]["RL-EU-01"] == {"cell": "eu", "kind": "restricted_list", "label": "Restricted list RL-EU-01"}
    assert data["purposes"]["stewardship"] == {"role": "data-steward", "session_kind": "steward"}
    assert data["role_agents"]["risk-analyst"]["agents"] == ["risk", "research"]
    assert {"agent": "risk", "scope": "m001"} in data["standing_builds"]
    assert data["model_routing"]["prefer"] == ["hosted", "local"] and data["model_routing"]["on_none"] == "refuse"


def test_the_shared_library_reads_the_policy_data(real):
    """ifp_common.walls (branch 03) reads the generated policy data without complaint."""
    from ifp_common.walls import WallScopes

    scopes = WallScopes.from_policy_data(doc(real, "policy/data.json"))
    assert scopes.get("eu-m001").token_walls() == ["M-EU-001"]
    assert scopes.get("eu-all").all_walls and scopes.get("eu-all").token_walls() == []
    assert scopes.get("eu-public").sees([]) and not scopes.get("eu-public").sees(["M-EU-001"])


def test_the_shared_library_reads_the_release(real, tmp_path):
    from ifp_common.release import load_release

    path = tmp_path / "release.json"
    path.write_bytes(real.files["release.json"])
    assert load_release(str(path))["release"].startswith("sha256:")


def test_policy_is_the_policy_branchs_own_render(real):
    """generated/policy/ is what policy/render_bundle.py (branch 07) renders, byte for byte; the
    compiler renders nothing a second time."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("render_bundle", ROOT / "policy" / "render_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rendered = {f"policy/{path}": data for path, data in module.render(str(ROOT)).items()}
    assert rendered == {path: data for path, data in real.files.items() if path.startswith("policy/")}

def test_the_bundle_holds_the_rules(real):
    for path in ("policy/bundle/ifp/session.rego", "policy/bundle/ifp/query.rego", "policy/bundle/ifp/model.rego",
                 "policy/bundle/ifp/build.rego", "policy/bundle/system/authz.rego"):
        assert path in real.files
    assert b"package system.authz" in real.files["policy/bundle/system/authz.rego"]
    assert not any(p.endswith("_test.rego") for p in real.files)


def test_names_follow_section_2_4(real):
    for path in real.files:
        if path.startswith("builder/") and path.endswith(".plan.json"):
            for node in doc(real, path)["nodes"]:
                assert node["build_table"] == "n_" + snake(node["class"][4:])
