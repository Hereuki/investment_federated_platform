"""The contract compatibility gate: what the compiler must refuse (schema-compiler test plan,
"What it must refuse"; generated-layout.md, section 8). Each case changes one source in a copy
of the repository and expects the compile to fail with the code, the file and the term.

CMP-03, CMP-04, CMP-05, CMP-07 (the refusal half), CMP-08, CMP-09, CMP-19, and the other codes
of section 8.
"""

from __future__ import annotations

import json

import pytest

from compiler.build import generate
from conftest import edit_text, edit_yaml, problems_with, refused


def test_the_real_sources_compile(real):
    assert len(real.files) > 100


# --- CMP-03: a class without a FIBO link -----------------------------------------------------------


def test_cmp03_a_class_without_fibo_link_or_marker(root):
    edit_text(root / "ontology" / "esg" / "classes.ttl",
              "    ifp:noFiboEquivalent true .\n\nifp:Engagement", "    .\n\nifp:Engagement")
    error = refused(root)
    found = problems_with(error, "missing_fibo_link")
    assert len(found) == 1 and "ifp:EsgTopic" in found[0].message
    assert found[0].source == "ontology/esg/classes.ttl" and found[0].line > 1


def test_cmp03_a_class_with_both_link_and_marker(root):
    edit_text(root / "ontology" / "esg" / "classes.ttl", "ifp:domain \"esg\" ;\n    ifp:coreGraph \"esg_stewardship\" ;\n    ifp:noFiboEquivalent true .\n\nifp:Engagement",
              "ifp:domain \"esg\" ;\n    ifp:coreGraph \"esg_stewardship\" ;\n    ifp:noFiboEquivalent true ;\n"
              "    ifp:fiboEquivalent <https://spec.edmcouncil.org/fibo/ontology/FND/Arrangements/Ratings/Rating> .\n\nifp:Engagement")
    assert "ifp:EsgTopic" in problems_with(refused(root), "missing_fibo_link")[0].message


def test_missing_annotation_domain_and_definition(root):
    edit_text(root / "ontology" / "esg" / "classes.ttl", 'ifp:domain "esg" ;\n    ifp:coreGraph "esg_stewardship" ;\n    ifp:noFiboEquivalent true .\n\nifp:Engagement',
              'ifp:domain "risk" ;\n    ifp:coreGraph "esg_stewardship" ;\n    ifp:noFiboEquivalent true .\n\nifp:Engagement')
    assert any("ifp:EsgTopic" in p.message for p in problems_with(refused(root), "missing_annotation"))


# --- CMP-04 and OLG-15: a term the ontology does not have ----------------------------------------


def test_cmp04_a_contract_using_an_unknown_term(root):
    edit_text(root / "agents" / "risk" / "contract.yaml", "ifp:Benchmark, ifp:MacroIndicator",
              "ifp:Benchmark, ifp:MacroIndicator, ifp:Spaceship")
    found = problems_with(refused(root), "unknown_term")
    assert any(p.source == "agents/risk/contract.yaml" and "ifp:Spaceship" in p.message for p in found)


def test_cmp04_a_template_using_an_unknown_term(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "ifp:name ?portfolio_name",
              "ifp:nickName ?portfolio_name")
    found = problems_with(refused(root), "unknown_term")
    assert any(p.source == "agents/risk/templates/portfolio_overview.rq" and "ifp:nickName" in p.message for p in found)


def test_cmp04_a_mapping_using_an_unknown_term(root):
    edit_text(root / "data-products" / "internal" / "holdings" / "mapping.yaml", "weightPct: weight_pct",
              "weightPercent: weight_pct")
    found = problems_with(refused(root), "unknown_term")
    assert any(p.source == "data-products/internal/holdings/mapping.yaml" and "weightPercent" in p.message for p in found)


def test_cmp04_a_projection_using_a_term_outside_its_contract(root):
    edit_yaml(root / "agents" / "risk" / "projection.yaml",
              lambda d: d["nodes"].append({"class": "ifp:Client"}))
    found = problems_with(refused(root), "term_outside_contract")
    assert any(p.source == "agents/risk/projection.yaml" and "ifp:Client" in p.message for p in found)


def test_term_outside_contract_a_narrowed_property(root):
    """4.2: the Risk contract has only the name of a mandate; its objective may not be read."""
    edit_text(root / "agents" / "risk" / "templates" / "holding_totals.rq", "?mandate a ifp:Mandate ;",
              "?mandate a ifp:Mandate ; ifp:objective ?objective ;")
    found = problems_with(refused(root), "term_outside_contract")
    assert any("ifp:objective" in p.message for p in found)


# --- CMP-05: removing a property a template uses ---------------------------------------------------


def test_cmp05_removing_a_property_names_every_contract_and_template(root):
    """ifp:navAmount is read by risk/portfolio_overview and client/mandate_portfolio."""
    edit_text(root / "ontology" / "clients" / "shapes.ttl",
              "    sh:property [ sh:path ifp:navAmount ;          sh:datatype xsd:decimal ; sh:maxCount 1 ;\n"
              "                  sh:minInclusive 0 ] ;\n", "")
    error = refused(root)
    sources = {p.source for p in error.problems}
    assert "agents/risk/templates/portfolio_overview.rq" in sources
    assert "agents/client/templates/mandate_portfolio.rq" in sources
    # missing_scale: a decimal column bound to the removed property has no scale left (the Cypher form)
    assert all(p.code in ("term_outside_contract", "unknown_term", "unknown_column", "breaking_ontology_change",
                          "missing_scale")
               for p in error.problems), error


# --- CMP-07: a hand-written identity check; CMP-08: an untyped blank; CMP-09: SQL in a spec ---------


def test_cmp07_a_hand_written_identity_check_fails(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "WHERE {",
              'WHERE {\n  ?b a ifp:Build ; ifp:buildId "b_0" .')
    found = problems_with(refused(root), "forbidden_sparql")
    assert any("ifp:Build" in p.message and p.source.endswith("portfolio_overview.rq") for p in found)


def test_cmp07_a_hand_written_provenance_pattern_fails(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "WHERE {",
              "WHERE {\n  ?_p_portfolio ifp:recSource ?src .")
    assert any("ifp:recSource" in p.message for p in problems_with(refused(root), "forbidden_sparql"))


def test_cmp08_a_blank_without_a_declared_type(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "?_p_portfolio a ifp:Portfolio",
              "?_p_portfolio a ifp:Portfolio ; ifp:currency ?_p_currency")
    found = problems_with(refused(root), "parameter_mismatch")
    assert any("?_p_currency" in p.message for p in found)


def test_cmp08_a_parameter_with_an_unknown_type(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.yaml", "type: entity", "type: anything")
    assert any("anything" in p.message for p in problems_with(refused(root), "parameter_mismatch"))


def test_cmp09_a_projection_spec_with_an_sql_fragment(root):
    edit_yaml(root / "agents" / "risk" / "projection.yaml",
              lambda d: d["chunks"][2].update(text="SELECT name FROM rec.portfolio WHERE id = 1"))
    found = problems_with(refused(root), "sql_in_spec")
    assert found and found[0].source == "agents/risk/projection.yaml"


def test_cmp09_a_mapping_with_code(root):
    edit_text(root / "data-products" / "internal" / "holdings" / "mapping.yaml", 'id: "{holding_id}"',
              'id: "{holding_id}${__import__(\'os\')}"')
    assert problems_with(refused(root), "code_in_spec")


# --- CMP-19: no wall rule; and the other rules of section 3.4 ---------------------------------------


def test_cmp19_a_product_without_a_wall_rule(root):
    edit_yaml(root / "data-products" / "internal" / "holdings" / "product.yaml", lambda d: d.pop("walls"))
    found = problems_with(refused(root), "missing_wall_rule")
    assert found and found[0].source == "data-products/internal/holdings/product.yaml"


def test_cmp19_a_product_without_residency(root):
    edit_yaml(root / "data-products" / "reference" / "issuers" / "product.yaml", lambda d: d.pop("residency"))
    assert problems_with(refused(root), "missing_wall_rule")


def test_weaker_wall_rule(root):
    edit_yaml(root / "data-products" / "derived" / "factor_exposures" / "product.yaml",
              lambda d: d.update(walls={"kind": "none"}))
    found = problems_with(refused(root), "weaker_wall_rule")
    assert any("derived.factor_exposures" in p.message for p in found)


def test_missing_public_approval(root):
    edit_yaml(root / "data-products" / "internal" / "engagements" / "product.yaml",
              lambda d: d.update(walls={"kind": "none"}, public_approved_by=None))
    assert problems_with(refused(root), "missing_public_approval")


# --- The other codes of section 8 -------------------------------------------------------------------


def test_row_cap_too_high(root):
    edit_yaml(root / "agents" / "risk" / "projection.yaml", lambda d: d.update(row_cap=60000))
    assert problems_with(refused(root), "row_cap_too_high")


def test_chain_rule_depth_and_path(root):
    def change(d):
        d["chains"][0]["depth"] = 5
        d["chains"][1]["path"] = ["ifp:heldIn", "ifp:issuedBy"]
    edit_yaml(root / "agents" / "risk" / "projection.yaml", change)
    found = problems_with(refused(root), "chain_rule")
    assert any("portfolio_issuer" in p.message for p in found) and any("portfolio_macro" in p.message for p in found)


def test_chunk_rule(root):
    edit_yaml(root / "agents" / "risk" / "projection.yaml",
              lambda d: d["chunks"][0].update(text="{heldIn.benchmarkedAgainst.name} holds things."))
    assert problems_with(refused(root), "chunk_rule")


def test_stream_source_in_plan(root):
    edit_yaml(root / "agents" / "risk" / "projection.yaml",
              lambda d: d["series"].append({"kind": "trade_price", "subjects": "ifp:Instrument", "window_days": 1}))
    assert problems_with(refused(root), "stream_source_in_plan")


def test_unknown_operation_in_a_system_contract(root):
    edit_yaml(root / "systems" / "sample-dashboard" / "contract.yaml",
              lambda d: d["operations"].append("portfolio_overview"))
    found = problems_with(refused(root), "unknown_operation")
    assert any("portfolio_overview" in p.message for p in found)


def test_unknown_operation_in_a_question(root):
    edit_yaml(root / "agents" / "risk" / "questions.yaml",
              lambda d: d["questions"][0]["expect"].update(operation="no_such_thing"))
    assert problems_with(refused(root), "unknown_operation")


def test_unknown_scope_in_a_question(root):
    edit_yaml(root / "agents" / "risk" / "questions.yaml", lambda d: d["questions"][0].update(scopes=["rl01"]))
    assert problems_with(refused(root), "unknown_scope")


def test_unknown_scope_a_system_with_a_walled_scope(root):
    edit_yaml(root / "systems" / "sample-dashboard" / "registration.yaml", lambda d: d.update(wall_scope="m001"))
    assert problems_with(refused(root), "unknown_scope")


def test_question_rule(root):
    def change(d):
        d["questions"][0]["expect"]["facts"][0].setdefault("contains", {})["exposure_value"] = "0.4"
        d["questions"].append(dict(d["questions"][0]))  # the same id twice in one cell
    edit_yaml(root / "agents" / "risk" / "questions.yaml", change)
    found = problems_with(refused(root), "question_rule")
    assert any("contains" in p.message for p in found) and any("used 2 times" in p.message for p in found)


def test_question_rule_time_fixed_is_a_routing_example_only(root):
    """generated-layout.md 4.5 (branch 39): time fixed is allowed, with use [routing] only; any
    other time is refused."""
    def change(d):
        first = d["questions"][0]
        d["questions"].append(dict(first, id="risk-fixed-publish", time="fixed"))  # publish_test, suggestion
        d["questions"].append(dict(first, id="risk-other-time", time="yesterday"))
    edit_yaml(root / "agents" / "risk" / "questions.yaml", change)
    found = problems_with(refused(root), "question_rule")
    assert any("risk-fixed-publish" in p.message and "use [routing] only" in p.message for p in found)
    assert any("risk-other-time" in p.message and "latest or fixed" in p.message for p in found)


def test_a_routing_entry_with_time_fixed_compiles(root):
    def change(d):
        first = d["questions"][0]
        d["questions"].append(dict(first, id="risk-slice-fixed", time="fixed", use=["routing"]))
    edit_yaml(root / "agents" / "risk" / "questions.yaml", change)
    result = generate(root)
    routing = json.loads(result.files["questions/risk.json"])
    [entry] = [e for e in routing["questions"] if e["id"] == "risk-slice-fixed"]
    assert entry["time"] == "fixed" and entry["use"] == ["routing"]
    tests = json.loads(result.files["questions/risk.tests.json"])
    assert all(e["id"] != "risk-slice-fixed" for e in tests["questions"])


def test_instructions_rule(root):
    (root / "agents" / "ops" / "instructions.md").write_text("x" * 2600, encoding="utf-8")
    assert problems_with(refused(root), "instructions_rule")


def test_aggregate_rule(root):
    edit_text(root / "agents" / "risk" / "templates" / "holding_totals.yaml", "type: integer }\n  statement",
              "type: integer }\n    - { name: mandate, var: mandate, type: entity }\n  statement")
    edit_text(root / "agents" / "risk" / "templates" / "holding_totals.rq", "SELECT ?weight_band",
              "SELECT ?mandate ?weight_band")
    edit_text(root / "agents" / "risk" / "templates" / "holding_totals.rq", "GROUP BY ?weight_band",
              "GROUP BY ?mandate ?weight_band")
    assert problems_with(refused(root), "aggregate_rule")


def test_subject_class(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.yaml", "class: ifp:Portfolio, label",
              "class: ifp:Holding, label")
    assert problems_with(refused(root), "subject_class")


def test_column_type(root):
    """nav_amount is bound to ifp:navAmount, a decimal; declaring it a date is refused."""
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.yaml", "type: decimal", "type: date")
    found = problems_with(refused(root), "column_type")
    assert any("nav_amount" in p.message for p in found)


def test_missing_scale(root):
    edit_text(root / "ontology" / "clients" / "classes.ttl", "ifp:scale 2", "ifp:datatypeNote 2")
    assert problems_with(refused(root), "missing_scale")


def test_missing_scale_of_a_computed_column(root):
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "BIND (?_p_portfolio AS ?portfolio)",
              "BIND (?_p_portfolio AS ?portfolio)\n  BIND (?nav_amount * 2 AS ?double_nav)")
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.rq", "?benchmark ?benchmark_name\n",
              "?benchmark ?benchmark_name ?double_nav\n")
    edit_text(root / "agents" / "risk" / "templates" / "portfolio_overview.yaml", "  statement:",
              "    - { name: double_nav, var: double_nav, type: decimal }\n  statement:")
    assert any("double_nav" in p.message for p in problems_with(refused(root), "missing_scale"))


def test_attribute_name_clash(root):
    edit_text(root / "ontology" / "instruments" / "classes.ttl", 'ifp:name "sensitivityBeta"', 'ifp:name "revenueSharePct"')
    assert problems_with(refused(root), "attribute_name_clash")


def test_taxonomy_not_stand_in(root):
    edit_text(root / "ontology" / "taxonomies" / "macro-standin.ttl", "ifp:synthetic true", "ifp:synthetic false")
    assert problems_with(refused(root), "taxonomy_not_stand_in")


def test_unsupported_shape(root):
    """A shape that cannot be compiled into a data check (ontology test plan, "must refuse")."""
    edit_text(root / "ontology" / "clients" / "shapes.ttl", "sh:pattern \"^[A-Z]{3}$\" ] ;\n    sh:property [ sh:path ifp:givenBy",
              "sh:pattern \"^[A-Z]{3}$\" ; sh:minLength 3 ] ;\n    sh:property [ sh:path ifp:givenBy")
    assert problems_with(refused(root), "unsupported_shape")


def test_surface_parity_is_checked(monkeypatch, root):
    """surface_parity: an OpenAPI document and a tool list that differ do not compile."""
    from compiler import surface

    original = surface.tool_list

    def broken(document, ops):
        tools = original(document, ops)
        tools["tools"] = tools["tools"][1:]
        return tools

    monkeypatch.setattr(surface, "tool_list", broken)
    assert problems_with(refused(root), "surface_parity")


def test_every_problem_names_file_line_code_and_sentence(root):
    edit_text(root / "agents" / "risk" / "contract.yaml", "ifp:Benchmark, ifp:MacroIndicator",
              "ifp:Benchmark, ifp:MacroIndicator, ifp:Spaceship")
    for problem in refused(root).problems:
        text = str(problem)
        file, line, code, sentence = text.split(":", 3)
        assert file and int(line) >= 1 and code.strip() and sentence.strip()


@pytest.mark.parametrize("folder", ["ontology", "data-products", "agents"])
def test_a_file_that_does_not_parse(root, folder):
    target = {"ontology": root / "ontology" / "risk" / "classes.ttl",
              "data-products": root / "data-products" / "market" / "eod_prices" / "product.yaml",
              "agents": root / "agents" / "ops" / "agent.yaml"}[folder]
    target.write_text(target.read_text(encoding="utf-8") + "\n  : : [ broken\n", encoding="utf-8")
    with pytest.raises(Exception):
        generate(root)
