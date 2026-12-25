"""Agents, phase H: the Cypher form of the templates and the parity expectations.

The switch branches (delivery-plan.md, phase H, the switch procedure, step 1) rewrite each
template of an agent as parameterised Cypher, agents/<agent>/templates/<operation>.cypher,
beside the .rq (kept until branch 54). Branches 49 to 52 do it for Risk (with holding_totals as
xregion-query runs it), Client, Trading, Ops and, through the Ops templates, the sample system's
contract sys-sample-dashboard. This module checks, at L1:

- every operation of a switched agent has its .cypher, and only operations of the contract;
- each .cypher meets the rules of cypherlib.lint (the rules of drawing 07 and generated-layout.md
  4.4 that the text shows), and the rules refuse the hostile forms below, one case each;
- the scaled-integer rule (a decimal is value x 10^scale; a literal is scaled with the property
  it is compared with);
- the parity expectations, tests/parity/expected/<contract>.yaml, are what the generated demo
  data give (tests/parity/make_expected.py), cover every operation of the contract's test
  questions in every cell and scope, and hold each decimal in both forms, consistently;
- the property graph of a build, as tests/parity/l2/ loads it into Neo4j.

What runs elsewhere: the compiler's own Cypher checker on these files (branch 43, expected to
fail here until integration/phase-h); the .cypher on Neo4j against the expectations (L2,
`sh tests/parity/l2/l2.sh`); both engines on the real builds (the parity suite of branch 45, at
integration/phase-h).
"""

from __future__ import annotations

import importlib.util
import sys

import pytest

import agentlib
import cypherlib
import semlib

semlib.require_folder("agents")

PARITY = semlib.ROOT / "tests" / "parity"
# The agents switched so far: those with a .cypher file (branches 47 to 52 add them), and the
# contracts with parity expectations (49 to 52: risk, client, trading, ops, sys-sample-dashboard).
SWITCHED = tuple(agent for agent in agentlib.AGENTS if cypherlib.cypher_names(agent))
CONTRACTS = tuple(sorted(path.stem for path in (PARITY / "expected").glob("*.yaml")))
TEMPLATES = [(agent, operation) for agent in agentlib.AGENTS for operation in cypherlib.cypher_names(agent)]
# The lint is the look-up rules and the parity with the .rq: a traversal's Cypher has no .rq to
# keep the meaning of (layout 4.4, "Three kinds"); the compiler's traversal_rule and deny filter
# check it.
LOOKUPS = [(agent, operation) for agent, operation in TEMPLATES
           if agentlib.template_kind(agent, operation) not in agentlib.NEO4J_ONLY_KINDS]


def _operations_found(agent: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in (agentlib.agent_dir(agent) / "templates").iterdir():
        if path.is_file():
            found.setdefault(path.stem, set()).add(path.suffix)
    return found


def _make_expected():
    spec = importlib.util.spec_from_file_location("make_expected", PARITY / "make_expected.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("make_expected", module)
    spec.loader.exec_module(module)
    return module


def _lint(agent: str, operation: str, cypher: str) -> list:
    return cypherlib.lint(operation, cypher, agentlib.template_text(agent, operation),
                          agentlib.template_spec(agent, operation), agentlib.contract(agent))


# --- The files -------------------------------------------------------------------------------


@pytest.mark.parametrize("agent", SWITCHED)
def test_every_operation_of_a_switched_agent_has_its_cypher_form(agent):
    # An algorithm template is the .yaml alone: the compiler writes its Cypher (layout 4.4).
    operations = [operation for operation in agentlib.contract(agent)["operations"]
                  if agentlib.template_kind(agent, operation) != "algorithm"]
    assert cypherlib.cypher_names(agent) == sorted(operations)


@pytest.mark.parametrize("agent", agentlib.AGENTS)
def test_a_cypher_file_belongs_to_an_operation_of_the_contract(agent):
    assert set(cypherlib.cypher_names(agent)) <= set(agentlib.contract(agent)["operations"])


@pytest.mark.parametrize("contract", [c for c in CONTRACTS if c.startswith("sys-")])
def test_a_system_with_expectations_calls_only_switched_operations(contract):
    source = cypherlib.contract_source(contract)
    assert set(source["operations"]) <= set(cypherlib.cypher_names(source["agent"]))


# --- The rules -------------------------------------------------------------------------------


@pytest.mark.parametrize(("agent", "operation"), LOOKUPS, ids=[f"{a}/{o}" for a, o in LOOKUPS])
def test_cypher_template_meets_the_rules(agent, operation):
    findings = _lint(agent, operation, cypherlib.cypher_text(agent, operation))
    assert not findings, "\n".join(f"{f.code}: {f.message}" for f in findings)


# The bases of the hostile cases, written here so that the cases do not move with the templates:
# the Cypher forms of factor_exposure_changes and holding_totals (Risk) and instrument_listing
# (Trading), each of which meets the rules (test_the_bases_meet_the_rules).
SLICE = """MATCH (portfolio:Portfolio {id: $portfolio})<-[:EXPOSURE_OF]-(exposure:FactorExposure)-[:TO_FACTOR]->(factor:RiskFactor)
WHERE portfolio.name IS NOT NULL
  AND exposure.exposureValue IS NOT NULL
  AND exposure.previousExposureValue IS NOT NULL
  AND exposure.weeklyChange IS NOT NULL
  AND factor.name IS NOT NULL
RETURN exposure.id AS exposure, portfolio.id AS portfolio, portfolio.name AS portfolio_name,
       factor.id AS factor, factor.name AS factor_name, exposure.exposureValue AS exposure_value,
       exposure.previousExposureValue AS previous_value, exposure.weeklyChange AS weekly_change
ORDER BY abs(weekly_change) DESC, factor
"""
TOTALS = """MATCH (mandate:Mandate)-[:HAS_MANDATE_PORTFOLIO]->(portfolio)<-[:HELD_IN]-(holding:Holding)
WHERE holding.weightPct IS NOT NULL
WITH CASE WHEN holding.weightPct >= 3.0 THEN 'large' ELSE 'other' END AS weight_band, holding
RETURN weight_band, count(holding) AS holding_count, count(holding) AS group_size
ORDER BY weight_band
"""
LISTING = """MATCH (instrument:Instrument {id: $instrument})-[link:LISTED_ON]->(venue:Venue)
WHERE instrument.name IS NOT NULL
  AND venue.name IS NOT NULL
RETURN instrument.id AS instrument, instrument.name AS instrument_name, instrument.currency AS currency,
       venue.id AS venue, venue.name AS venue_name
ORDER BY venue
"""
BASES = [("risk", "factor_exposure_changes", SLICE), ("risk", "holding_totals", TOTALS),
         ("trading", "instrument_listing", LISTING)]


@pytest.mark.parametrize(("agent", "operation", "text"), BASES, ids=[base[1] for base in BASES])
def test_the_bases_meet_the_rules(agent, operation, text):
    assert not _lint(agent, operation, text)

# (name, agent, operation, the hostile text, the finding code it must give)
HOSTILE = [
    # Clauses (generated-layout.md 4.4, the closed allow-list; section 8 codes).
    ("limit", "risk", "factor_exposure_changes", SLICE + "LIMIT 5\n", "limit_in_template"),
    ("native_projection", "risk", "factor_exposure_changes",
     "CALL gds.graph.project('g', 'Portfolio', 'EXPOSURE_OF')\n" + SLICE, "procedure_not_allowed"),
    ("project_cypher", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "gds.graph.project.cypher('a', 'b') AS factor_name"),
     "procedure_not_allowed"),
    ("graph_list", "risk", "factor_exposure_changes", "CALL gds.graph.list()\n" + SLICE, "procedure_not_allowed"),
    ("call_subquery", "risk", "factor_exposure_changes", SLICE.replace("RETURN", "CALL { MATCH (x:Holding) RETURN x }\nRETURN"),
     "clause_not_allowed"),
    ("create", "risk", "factor_exposure_changes", SLICE.replace("RETURN", "CREATE (x:Holding)\nRETURN"),
     "clause_not_allowed"),
    ("insert", "risk", "factor_exposure_changes", SLICE.replace("RETURN", "INSERT (x:Holding)\nRETURN"),
     "clause_not_allowed"),
    ("set", "risk", "factor_exposure_changes", SLICE.replace("RETURN", "SET exposure.weeklyChange = 0\nRETURN"),
     "clause_not_allowed"),
    ("detach_delete", "risk", "factor_exposure_changes", SLICE.replace("RETURN", "DETACH DELETE exposure\nRETURN"),
     "clause_not_allowed"),
    ("foreach", "risk", "factor_exposure_changes",
     SLICE.replace("RETURN", "FOREACH (x IN [1] | REMOVE exposure.id)\nRETURN"), "clause_not_allowed"),
    ("union", "risk", "factor_exposure_changes", SLICE + "UNION\n" + SLICE, "clause_not_allowed"),
    ("use_system", "risk", "factor_exposure_changes", "USE system\n" + SLICE, "clause_not_allowed"),
    ("show_transactions", "risk", "factor_exposure_changes", "SHOW TRANSACTIONS\n", "clause_not_allowed"),
    ("terminate", "risk", "factor_exposure_changes", "TERMINATE TRANSACTIONS 'neo4j-transaction-1'\n",
     "clause_not_allowed"),
    ("create_user", "risk", "factor_exposure_changes", "CREATE USER x SET PASSWORD 'y'\n", "clause_not_allowed"),
    ("load_csv", "risk", "factor_exposure_changes", "LOAD CSV FROM 'file:///x' AS line\n" + SLICE, "clause_not_allowed"),
    ("explain_prefix", "risk", "factor_exposure_changes", "EXPLAIN " + SLICE, "clause_not_allowed"),
    ("cypher_prefix", "risk", "factor_exposure_changes", "CYPHER 5 " + SLICE, "clause_not_allowed"),
    ("return_star", "risk", "factor_exposure_changes",
     SLICE.replace("ORDER BY abs(weekly_change) DESC, factor", "").replace("RETURN exposure.id", "RETURN *, exposure.id"),
     "clause_not_allowed"),
    ("map_projection", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "factor {.*} AS factor_name"), "clause_not_allowed"),
    ("regular_expression", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE portfolio.name =~ '.*'"), "clause_not_allowed"),
    ("match_alone", "risk", "factor_exposure_changes", "MATCH (n)\n" + SLICE, "clause_not_allowed"),
    ("unlabelled_end", "risk", "factor_exposure_changes",
     SLICE.replace("(factor:RiskFactor)", "(factor)"), "clause_not_allowed"),
    ("untyped_relationship", "risk", "factor_exposure_changes",
     SLICE.replace("<-[:EXPOSURE_OF]-", "<-[]-"), "clause_not_allowed"),
    # Functions and parameters.
    ("as_node", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "gds.util.asNode(0).name AS factor_name"), "compiler_only_function"),
    ("jaccard", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "gds.similarity.jaccard([1], [2]) AS factor_name"),
     "compiler_only_function"),
    ("dbms_function", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "dbms.components() AS factor_name"), "function_not_allowed"),
    ("start_node", "trading", "instrument_listing",
     LISTING.replace("venue.name AS venue_name", "startNode(link).name AS venue_name"), "function_not_allowed"),
    ("properties", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "properties(factor) AS factor_name"), "function_not_allowed"),
    ("keys", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "keys(factor) AS factor_name"), "function_not_allowed"),
    ("internal_id", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "elementId(factor) AS factor_name"), "function_not_allowed"),
    ("range", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE size(range(1, 3)) > 0"), "function_not_allowed"),
    ("rand", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE rand() > 0"), "function_not_allowed"),
    ("date_now", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "date() AS factor_name"), "function_not_allowed"),
    ("deny_in_team_text", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE NOT exposure.id IN $deny"), "compiler_only_function"),
    ("build_id_in_team_text", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE portfolio.name = $_build_id"), "compiler_only_function"),
    ("unknown_parameter", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE portfolio.name = $other"), "parameter_mismatch"),
    # Patterns, labels, properties.
    ("variable_length", "risk", "factor_exposure_changes",
     SLICE.replace("<-[:EXPOSURE_OF]-", "<-[:EXPOSURE_OF*1..3]-"), "pattern_kind"),
    ("shortest_path", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name", "WHERE shortestPath((portfolio)-[:EXPOSURE_OF]-(factor)) IS NOT NULL AND portfolio.name"),
     "pattern_kind"),
    ("build_label", "risk", "factor_exposure_changes", "MATCH (b:Build)\n" + SLICE, "label_not_in_contract"),
    ("walls_property", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE portfolio.walls IS NULL"), "label_not_in_contract"),
    ("fastrp_property", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "factor._fastrp AS factor_name"), "label_not_in_contract"),
    ("label_outside_contract", "risk", "factor_exposure_changes",
     SLICE.replace("(factor:RiskFactor)", "(factor:Client)"), "label_not_in_contract"),
    ("type_outside_contract", "risk", "factor_exposure_changes",
     SLICE.replace("[:TO_FACTOR]", "[:SUPPLIES_TO]"), "label_not_in_contract"),
    ("wrong_direction", "risk", "factor_exposure_changes",
     SLICE.replace("(portfolio:Portfolio {id: $portfolio})<-[:EXPOSURE_OF]-(exposure:FactorExposure)",
                   "(portfolio:Portfolio {id: $portfolio})-[:EXPOSURE_OF]->(exposure:FactorExposure)"), "subject_class"),
    ("map_key_outside_contract", "risk", "factor_exposure_changes",
     SLICE.replace("{id: $portfolio}", "{id: $portfolio, objective: 'x'}"), "term_outside_contract"),
    ("narrowed_property", "risk", "holding_totals",
     TOTALS.replace("WHERE holding.weightPct IS NOT NULL", "WHERE holding.weightPct IS NOT NULL AND mandate.objective IS NOT NULL"),
     "term_outside_contract"),
    # What the restriction rule needs, and the team's parity rules.
    ("missing_column", "risk", "factor_exposure_changes",
     SLICE.replace(", factor.name AS factor_name", ""), "column_type"),
    ("entity_as_name", "risk", "factor_exposure_changes",
     SLICE.replace("factor.id AS factor", "factor.name AS factor"), "column_type"),
    ("provenance_optional", "trading", "instrument_listing",
     LISTING.replace("MATCH (instrument:Instrument {id: $instrument})-[link:LISTED_ON]->(venue:Venue)",
                     "MATCH (instrument:Instrument {id: $instrument})\nOPTIONAL MATCH (instrument)-[link:LISTED_ON]->(venue:Venue)"),
     "column_type"),
    ("no_order_by", "risk", "factor_exposure_changes",
     SLICE.replace("ORDER BY abs(weekly_change) DESC, factor", ""), "clause_not_allowed"),
    ("last_order_key", "risk", "factor_exposure_changes",
     SLICE.replace("ORDER BY abs(weekly_change) DESC, factor", "ORDER BY abs(weekly_change) DESC"), "unordered"),
    ("order_by_property", "risk", "factor_exposure_changes",
     SLICE.replace("ORDER BY abs(weekly_change) DESC, factor", "ORDER BY abs(weekly_change) DESC, factor.name"), "unordered"),
    ("subquery_expression", "risk", "factor_exposure_changes",
     SLICE.replace("WHERE portfolio.name IS NOT NULL", "WHERE EXISTS { MATCH (portfolio)-[:BENCHMARKED_AGAINST]->(:Benchmark) }"),
     "not_checked_here"),
    # Aggregate rules (totals, the cross-region rules carried over).
    ("aggregate_in_lookup", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "count(factor) AS factor_name"), "aggregate_rule"),
    ("total_names_entity", "risk", "holding_totals",
     TOTALS.replace("RETURN weight_band,", "RETURN weight_band, mandate.id AS mandate,"), "aggregate_rule"),
    ("total_without_group_size", "risk", "holding_totals",
     TOTALS.replace(", count(holding) AS group_size", ""), "aggregate_rule"),
    ("total_group_size_not_a_count", "risk", "holding_totals",
     TOTALS.replace("count(holding) AS group_size", "1 AS group_size"), "aggregate_rule"),
    ("enum_outside_values", "risk", "holding_totals", TOTALS.replace("'other'", "'small'"), "column_type"),
    # Decimals as scaled integers.
    ("literal_finer_than_scale", "risk", "holding_totals", TOTALS.replace(">= 3.0", ">= 3.05"), "decimal_expression"),
    ("float_literal_alone", "risk", "holding_totals",
     TOTALS.replace("WHERE holding.weightPct IS NOT NULL", "WHERE holding.weightPct IS NOT NULL AND 1.5 > 1"),
     "decimal_expression"),
    ("average", "risk", "holding_totals",
     TOTALS.replace("count(holding) AS holding_count", "avg(holding.weightPct) AS holding_count"), "function_not_allowed"),
    ("decimal_division", "risk", "holding_totals",
     TOTALS.replace("WHERE holding.weightPct IS NOT NULL", "WHERE holding.weightPct / 2 > 1"), "decimal_expression"),
    ("decimal_to_string", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "toString(exposure.weeklyChange) AS factor_name"), "decimal_expression"),
]


@pytest.mark.parametrize(("name", "agent", "operation", "text", "code"), HOSTILE, ids=[case[0] for case in HOSTILE])
def test_a_hostile_cypher_form_is_refused(name, agent, operation, text, code):
    findings = _lint(agent, operation, text)
    assert code in {finding.code for finding in findings}, (
        f"{name}: expected {code}, found {[(f.code, f.message) for f in findings]}"
    )


# Forms the closed allow-list admits; the lint must not refuse them.
ALLOWED = [
    ("entity_parameter_column", "risk", "factor_exposure_changes",
     SLICE.replace("portfolio.id AS portfolio,", "$portfolio AS portfolio,")),
    ("literal_in_node_map", "risk", "factor_exposure_changes",
     SLICE.replace("(factor:RiskFactor)", "(factor:RiskFactor {name: 'Stand-in Value Factor'})")),
    ("integer_arithmetic", "risk", "holding_totals",
     TOTALS.replace("WHERE holding.weightPct IS NOT NULL", "WHERE holding.weightPct IS NOT NULL AND 4 / 2 = 2")),
    ("common_property", "trading", "instrument_listing",
     LISTING.replace("AND venue.name IS NOT NULL", "AND venue.name IS NOT NULL AND link.validFrom IS NOT NULL")),
    ("allowed_function", "risk", "factor_exposure_changes",
     SLICE.replace("factor.name AS factor_name", "toUpper(coalesce(factor.name, '')) AS factor_name")),
]


@pytest.mark.parametrize(("name", "agent", "operation", "text"), ALLOWED, ids=[case[0] for case in ALLOWED])
def test_a_form_the_allow_list_admits_is_not_refused(name, agent, operation, text):
    findings = _lint(agent, operation, text)
    assert not findings, f"{name}: {[(f.code, f.message) for f in findings]}"


@pytest.mark.parametrize("agent", SWITCHED)
def test_a_switched_contract_states_its_defining_relations(agent):
    """generated-layout.md 4.2 and 7.13: the deny expansion of the contract (traversals and algorithms only)."""
    document = agentlib.contract(agent)
    entries = document.get("defining_relations")
    assert entries, f"agents/{agent}/contract.yaml has no defining_relations"
    assert not agentlib.check_contract(agent, document, _operations_found(agent))


def test_a_defining_relation_outside_the_contract_is_refused():
    document = agentlib.patched(agentlib.contract("ops"), {"defining_relations": [{"relation": "ifp:issuedBy", "deny": "subject"}]})
    findings = agentlib.check_contract("ops", document, {op: {".rq", ".yaml"} for op in document["operations"]})
    assert "deny_expansion_rule" in agentlib.codes(findings)
    document = agentlib.patched(agentlib.contract("ops"), {"defining_relations": [{"relation": "ifp:heldIn", "deny": "both"}]})
    findings = agentlib.check_contract("ops", document, {op: {".rq", ".yaml"} for op in document["operations"]})
    assert "deny_expansion_rule" in agentlib.codes(findings)


def test_a_comment_or_a_text_cannot_hide_or_fake_a_clause():
    """Words inside comments and texts are not read as clauses (and texts are no labels)."""
    text = "// LIMIT 5, CALL dbms.listConfig(), CREATE\n" + TOTALS
    assert not _lint("risk", "holding_totals", text)


@pytest.mark.xfail(strict=False, reason="expected to fail until integration/phase-h: the compiler's Cypher "
                                        "checker (branch 43, generated-layout.md 4.4 of branch 41) checks these files")
def test_the_compilers_checker_accepts_every_cypher_template():
    parser = importlib.import_module("ifp_common.cypher")  # noqa: F841 - the shared parser of branch 43
    raise AssertionError("run the compiler's checker on every .cypher here once branch 43 is merged")

# --- Decimals as scaled integers ---------------------------------------------------------------


@pytest.mark.parametrize(("value", "scale", "number"), [("4.5", 1, 45), ("-0.31", 2, -31), ("0.00", 2, 0),
                                                         ("710001.11", 2, 71000111), ("3.0", 1, 30), ("12", 0, 12)])
def test_a_decimal_is_stored_as_a_scaled_integer_and_restored_exactly(value, scale, number):
    assert cypherlib.scaled(value, scale) == number
    assert cypherlib.restored(number, scale) == agentlib.fixed(value, scale)


def test_a_decimal_finer_than_its_scale_is_refused():
    with pytest.raises(ValueError):
        cypherlib.scaled("4.55", 1)


def test_a_zero_is_restored_without_a_sign():
    assert cypherlib.restored(0, 2) == "0.00" and cypherlib.restored(-0, 1) == "0.0"


def test_the_literal_of_holding_totals_is_scaled_with_weight_pct():
    scaled_text = cypherlib.literal_scaling(TOTALS, {"weightPct": 1})
    assert "holding.weightPct >= 30 THEN" in scaled_text and "3.0" not in cypherlib.strip(scaled_text)


# --- The parity expectations -------------------------------------------------------------------


@pytest.fixture(scope="module")
def make_expected():
    return _make_expected()


@pytest.mark.parametrize("contract", CONTRACTS)
def test_the_parity_expectations_are_what_the_generated_data_give(contract, make_expected):
    path = PARITY / "expected" / f"{contract}.yaml"
    assert path.is_file(), f"{path.name} is missing: python tests/parity/make_expected.py {contract}"
    assert path.read_text(encoding="utf-8") == make_expected.render(contract), (
        f"{path.name} differs from the generated data: python tests/parity/make_expected.py {contract}"
    )


def _expected(contract: str) -> dict:
    return agentlib.load(PARITY / "expected" / f"{contract}.yaml")


@pytest.mark.parametrize("contract", CONTRACTS)
def test_every_operation_of_the_test_questions_has_parity_cases(contract):
    document = _expected(contract)
    source = cypherlib.contract_source(contract)
    asked = set()
    for question in agentlib.questions(source["agent"])["questions"]:
        operation = question["expect"]["operation"]
        if operation not in source["operations"]:
            continue
        for cell in agentlib.question_cells(question):
            for scope in question["scopes"]:
                if not source["scopes"] or scope in source["scopes"]:
                    asked.add((operation, cell, scope, question["id"]))
    found = {(operation, case["cell"], case["scope"], question)
             for operation, entry in document["operations"].items() for case in entry["cases"]
             for question in case["questions"]}
    assert asked == found
    assert set(document["operations"]) == set(source["operations"])
    assert all(entry["cases"] for entry in document["operations"].values()), "an operation without a case"


@pytest.mark.parametrize("contract", CONTRACTS)
def test_each_decimal_is_written_in_both_forms_consistently(contract):
    document = _expected(contract)
    for operation, entry in document["operations"].items():
        spec = agentlib.template_spec(document["agent"], operation)
        var_of = {column["name"]: column["var"] for column in spec["result"]["columns"]}
        for case in entry["cases"]:
            for row in case["rows"]:
                for name, scale in entry["decimals"].items():
                    value, number = row["values"][name], row["slot"].get(var_of[name])
                    if value is None:
                        assert number is None
                        continue
                    assert isinstance(number, int) and not isinstance(number, bool), (operation, name, number)
                    assert cypherlib.restored(number, scale) == value, (operation, name, number, value)


@pytest.mark.parametrize("contract", CONTRACTS)
def test_the_slot_names_are_the_return_names_of_the_cypher(contract):
    document = _expected(contract)
    for operation, entry in document["operations"].items():
        cypher = cypherlib.cypher_text(document["agent"], operation)
        names = [name for _, name in cypherlib.return_items(
            next(body for clause, body in cypherlib.clauses(cypherlib.strip(cypher)) if clause == "RETURN"))]
        for case in entry["cases"]:
            for row in case["rows"]:
                assert list(row["slot"]) == names, (operation, list(row["slot"]), names)


@pytest.mark.skipif("risk" not in CONTRACTS or "ops" not in CONTRACTS, reason="the Risk and Ops expectations come in 49 and 52")
def test_holding_totals_is_also_xregion_querys_and_the_counts_stay_in_their_cell():
    operations = _expected("risk")["operations"]
    assert operations["holding_totals"]["run_by"] == ["query-api", "xregion-query"]
    assert all(entry["run_by"] == ["query-api"] for name, entry in operations.items() if name != "holding_totals")
    ops = _expected("ops")["operations"]
    assert ops["fund_count"]["run_by"] == ops["instrument_count"]["run_by"] == ["query-api"]


@pytest.mark.skipif("sys-sample-dashboard" not in CONTRACTS, reason="the sample system's expectations come in 52")
def test_the_sample_systems_expectations_are_the_ops_rows_of_the_public_scope():
    system, ops = _expected("sys-sample-dashboard"), _expected("ops")
    assert system["agent"] == "ops" and system["projection"] == "ops"
    for operation, entry in system["operations"].items():
        assert entry["run_by"] == ["systems-query"]
        assert all(case["scope"] == "public" for case in entry["cases"])
        assert [case["rows"] for case in entry["cases"]] == [case["rows"] for case in ops["operations"][operation]["cases"]]


# --- The property graph of a build -------------------------------------------------------------


def test_a_build_becomes_a_property_graph_with_scaled_integers():
    import generatedworld

    graph = cypherlib.property_graph(generatedworld.build("risk", "eu", "m001"))
    holdings = graph["nodes"]["Holding"]
    assert holdings and all(isinstance(node["weightPct"], int) for node in holdings if "weightPct" in node)
    ids = [node["id"] for nodes in graph["nodes"].values() for node in nodes]
    assert len(ids) == len(set(ids)), "an id is there twice"
    types = {rel[0] for rel in graph["rels"]}
    assert {"HELD_IN", "HOLDS_INSTRUMENT", "EXPOSURE_OF", "TO_FACTOR", "HAS_MANDATE_PORTFOLIO"} <= types
    assert all(node.get("source") for nodes in graph["nodes"].values() for node in nodes), "a node without provenance"
    assert "Client" not in graph["nodes"], "a class outside the Risk projection"
