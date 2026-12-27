"""Research's Cypher rewrites of its look-ups (branch 47, phase H: the first switch).

L1, no database. Runs in the image's test stage (docker build -f agents/research/Dockerfile
--target test ...) and, from the repository, with any Python that has pytest and PyYAML:

    python -m pytest agents/research/tests/test_cypher_templates.py

What it checks (agents/research/TESTPLAN.md, RNC-* and RNP-*):

- RNC: every look-up is its .cypher and its .yaml (no .rq is left), and the Cypher keeps the
  rules of drawing 07's checker panel and of generated-layout.md 4.4 as far as the team's text
  shows them: the closed clause list, no LIMIT, no procedure or GDS call, no
  variable-length pattern in a look-up, no :Build and no provenance (the compiler inserts them),
  parameters only and exactly the template's, labels and relationship types from the contract's
  terms through the ontology map, exactly the names its .yaml needs, the subject's class, every
  entity parameter in every row, a unique last ORDER BY key, the aggregate rules.
  The one-level step of a traversal (branch 48) is held to the same rules. This is the team's
  lint, not the checker: branch 43's compiler is the barrier.
- RNP (the data): tests/parity/research/expected.yaml, the parity answers, covers every look-up in every build
  and agrees with the test questions; run on a real slot by tests/parity/research/run_l2.sh (L2).
"""

from __future__ import annotations

import pathlib
import re

import pytest
import yaml

_IMAGE = pathlib.Path("/opt/test-data/source")
SRC = _IMAGE if _IMAGE.is_dir() else pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = SRC / "templates"

LOOKUPS = ["instrument_count", "issuer_count", "issuer_count_by_sector", "issuer_deal_events", "issuer_esg",
           "issuer_instruments", "issuer_macro_sensitivities", "issuer_officers", "issuer_peers", "issuer_profile",
           "issuer_suppliers", "issuer_suppliers_of_suppliers"]
BUILDS = {"eu-public", "eu-rl01", "us-public", "us-rl01"}

# The closed lists of the team's text (drawing 07, "The compiler's Cypher checker").
ALLOWED_WORDS = {"MATCH", "OPTIONAL", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER", "BY", "SKIP", "AS", "AND", "OR",
                 "NOT", "IN", "IS", "NULL", "DISTINCT", "DESC", "ASC", "TRUE", "FALSE", "XOR"}
REFUSED = ["LIMIT", "UNION", "CALL", "USE", "CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "FOREACH",
           "LOAD", "CSV", "SHOW", "TERMINATE", "EXPLAIN", "PROFILE", "CYPHER", "GRANT", "DENY", "REVOKE", "DROP",
           "ALTER", "START", "STOP"]
REFUSED_FUNCTIONS = ["shortestPath", "allShortestPaths", "startNode", "endNode", "properties", "nodes",
                     "relationships", "keys", "labels", "type", "id", "elementId"]
ALLOWED_FUNCTIONS = {"count", "min", "max", "abs"}
TRAVERSAL_SLOTS = {"_frontier", "_visited"}  # the step of a stepwise traversal only (4.4)


def load(path: pathlib.Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def contract() -> dict:
    return load(SRC / "contract.yaml")


def spec(operation: str) -> dict:
    return load(TEMPLATES / f"{operation}.yaml")


def questions() -> list[dict]:
    return load(SRC / "questions.yaml")["questions"]


def expected() -> dict:
    return load(SRC / "parity" / "expected.yaml")


# The one-level steps of the traversals (branch 48), held to the same rules as the look-ups.
TRAVERSALS = sorted(p.stem for p in TEMPLATES.glob("*.cypher") if spec(p.stem).get("kind") == "traversal")


def cypher(operation: str) -> str:
    """The team's text without its comment lines."""
    text = (TEMPLATES / f"{operation}.cypher").read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


def rel_type(curie: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", curie.split(":", 1)[1]).upper()


def returned(text: str) -> dict[str, str]:
    """alias -> expression of the last RETURN."""
    body = text.rsplit("RETURN", 1)[1].split("ORDER BY")[0]
    out = {}
    for item in re.split(r",\s*(?![^()]*\))", body):
        expr, _, alias = item.strip().rpartition(" AS ")
        out[alias.strip()] = expr.strip()
    return out


def order_keys(text: str) -> list[str]:
    tail = text.rsplit("ORDER BY", 1)[1]
    return [k.strip() for k in tail.split(",")]


def bound_nodes(text: str) -> dict[str, str]:
    """node variable -> its label, from every pattern."""
    return {v: label for v, label in re.findall(r"\((\w+):(\w+)", text)}


# ------------------------------------------------------------------ RNC: the look-ups


def test_rnc01_every_lookup_is_its_cypher_and_its_yaml():
    for operation in LOOKUPS:
        for ext in ("cypher", "yaml"):
            assert (TEMPLATES / f"{operation}.{ext}").is_file(), f"{operation}.{ext}"
    assert not list(TEMPLATES.glob("*.rq")), "the SPARQL form went in branch 54"


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc02_only_the_closed_clause_list(operation):
    text = cypher(operation)
    # Relationship types (in brackets) and texts are not words of the language.
    words = set(re.findall(r"\b([A-Z][A-Z]+)\b", re.sub(r"'[^']*'|\[[^\]]*\]", "", text)))
    assert not words & set(REFUSED), words & set(REFUSED)
    assert words <= ALLOWED_WORDS, words - ALLOWED_WORDS
    for name in REFUSED_FUNCTIONS:
        assert not re.search(rf"\b{name}\s*\(", text), name
    functions = set(re.findall(r"\b([a-zA-Z_][\w.]*)\s*\(", text)) - {"MATCH"}
    assert functions <= ALLOWED_FUNCTIONS, functions - ALLOWED_FUNCTIONS
    assert "gds." not in text and "apoc." not in text and "dbms." not in text and "db." not in text


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc03_no_build_match_no_provenance_no_variable_length(operation):
    text = cypher(operation)
    assert ":Build" not in text and "_prov_" not in text and "buildId" not in text
    assert not re.search(r"\[[^\]]*\*[^\]]*\]", text), "a variable-length pattern: unknown depth only in compiled traversals"
    assert "$deny" not in text, "the compiler injects $deny (traversals and algorithms only)"


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc04_parameters_are_exactly_the_templates(operation):
    text, tpl = cypher(operation), spec(operation)
    used = set(re.findall(r"\$(\w+)", text))
    assert used & {"_build_id", "_projection", "_wall_scope", "_region", "deny", "_graph", "_step"} == set()
    if operation in TRAVERSALS:
        # The seed is the first frontier: the step names only $_frontier and $_visited.
        assert used == TRAVERSAL_SLOTS and tpl["traversal"]["seed"] in {p["name"] for p in tpl["parameters"]}
    else:
        assert used == {p["name"] for p in tpl["parameters"]}


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc05_labels_and_types_from_the_contract_terms(operation):
    text, terms = cypher(operation), contract()["terms"]
    labels = {c.split(":", 1)[1] for c in terms["classes"]}
    types = {rel_type(r) for r in terms["relations"]}
    assert set(bound_nodes(text).values()) <= labels
    assert set(re.findall(r"\[\w*:(\w+)\]", text)) <= types


@pytest.mark.parametrize("operation", LOOKUPS)
def test_rnc06_exactly_the_names_its_yaml_needs(operation):
    """The look-up returns the subject, provenance_of, every column and every name of the label and
    the statement, and nothing else (a link is the relationship itself in Neo4j: not returned)."""
    text, result = cypher(operation), spec(operation)["result"]
    wanted = {result["subject"].get("var"), result.get("provenance_of")} | {c["var"] for c in result["columns"]}
    wanted |= set(re.findall(r"\{(\w+)\}", result["statement"] + " " + result["subject"]["label"]))
    wanted -= {None, "link"}
    aliases = set(returned(text))
    assert aliases == wanted, (aliases ^ wanted)


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc07_columns_statement_and_label_are_returned(operation):
    text, tpl = cypher(operation), spec(operation)
    aliases = set(returned(text))
    result = tpl["result"]
    assert {c["var"] for c in result["columns"]} <= aliases
    supervisor = {"_step"} if operation in TRAVERSALS else set()  # the supervisor's column (4.4)
    for template_text in (result["statement"], result["subject"]["label"]):
        assert set(re.findall(r"\{(\w+)\}", template_text)) <= aliases | supervisor


@pytest.mark.parametrize("operation", [o for o in LOOKUPS + TRAVERSALS if not spec(o)["aggregate"]])
def test_rnc08_subject_class_parameters_in_every_row_provenance(operation):
    text, tpl = cypher(operation), spec(operation)
    ret, nodes, result = returned(text), bound_nodes(text), tpl["result"]
    subject = result["subject"]
    node = ret[subject["var"]].removesuffix(".id")
    assert ret[subject["var"]] == f"{node}.id" and nodes[node] == subject["class"].split(":", 1)[1], "subject_class"
    columns = {c["name"]: c for c in result["columns"]}
    if operation in TRAVERSALS:  # the seed comes back in the rows of level 1 (4.4); the next frontier
        assert columns[tpl["traversal"]["frontier_column"]]["type"] == "entity"
        assert tpl["traversal"]["form"] == "stepwise" and "limit" not in result and tpl["node_cap"] >= 1
    for p in tpl["parameters"] if operation not in TRAVERSALS else []:
        if p["type"] == "entity":  # parameter_mismatch: every entity parameter in every row
            assert columns[p["name"]]["type"] == "entity" and ret[p["name"]] == f"{p['name']}.id"
            assert re.search(rf"\({p['name']}:\w+ \{{id: \${p['name']}\}}\)", text)
    var = result["provenance_of"]
    assert re.search(rf"\[{var}:\w+\]", text) or re.search(rf"\({var}[:)]", text), "provenance_of is bound in a pattern"
    for c in result["columns"]:
        if c["type"] == "entity":
            assert ret[c["var"]].endswith(".id"), c


@pytest.mark.parametrize("operation", LOOKUPS + TRAVERSALS)
def test_rnc09_a_unique_last_order_by_key(operation):
    text, tpl = cypher(operation), spec(operation)
    keys = order_keys(text)
    last = keys[-1].removesuffix(" DESC").removesuffix(" ASC")
    result = tpl["result"]
    if tpl["aggregate"]:
        assert last in {c["var"] for c in result["columns"] if c["type"] == "enum"}
    else:
        entity_vars = {c["var"] for c in result["columns"] if c["type"] == "entity"}
        assert last == result["subject"]["var"] or last in entity_vars, last


@pytest.mark.parametrize("operation", [o for o in LOOKUPS if spec(o)["aggregate"]])
def test_rnc10_the_aggregate_rules(operation):
    tpl = spec(operation)
    result = tpl["result"]
    assert any(c["name"] == "group_size" and c["type"] == "integer" for c in result["columns"])
    assert all(p["type"] in ("enum", "boolean") for p in tpl["parameters"])
    assert "provenance_of" not in result and set(result["subject"]) == {"label"}
    for c in result["columns"]:
        if c["type"] == "enum":
            assert c["values"]


@pytest.mark.parametrize("operation", [o for o in LOOKUPS + TRAVERSALS if not spec(o)["aggregate"]])
def test_rnc12_no_aggregate_in_the_final_return(operation):
    final = cypher(operation).rsplit("RETURN", 1)[1].split("ORDER BY")[0]
    assert not re.search(r"\b(count|sum|min|max|collect)\s*\(", final)


def test_rnc11_a_lookup_never_filters_middle_nodes():
    """issuer_suppliers_of_suppliers stays a look-up whose middle node is not filtered (ARS-11)."""
    tpl = spec("issuer_suppliers_of_suppliers")
    assert tpl.get("kind", "graph") == "graph"
    assert "(supplier:Issuer)" in cypher("issuer_suppliers_of_suppliers")


# ------------------------------------------------------------------ RNP: the parity answers


def test_rnp01_expected_covers_every_lookup_in_every_build():
    runs = expected()["lookups"]
    for operation in LOOKUPS:
        assert {r["build"] for r in runs if r["operation"] == operation} == BUILDS, operation
    assert all(not r["truncated"] for r in runs)
    assert set(expected()["scales"]) == set(LOOKUPS)


def test_rnp02_expected_agrees_with_the_test_questions():
    """Every expected fact of a look-up question is among the parity rows of its builds, and a
    question with a fact count has exactly that many rows."""
    runs = expected()["lookups"]
    for q in questions():
        if q["expect"]["operation"] not in LOOKUPS:
            continue
        mine = [r for r in runs if r["question"] == q["id"]]
        assert mine, q["id"]
        for r in mine:
            cell = r["build"].split("-")[0]
            if q.get("cells") and cell not in q["cells"]:
                continue
            for fact in q["expect"].get("facts") or []:
                assert any(fact["values"].items() <= row["values"].items() for row in r["rows"]), (q["id"], fact)
            if "fact_count" in q["expect"]:
                assert len(r["rows"]) == q["expect"]["fact_count"], (q["id"], r["build"])


def test_rnp03_the_counts_have_their_parity_values():
    """'How many issuers do you have in the database ?' is answered with 60 (plan entry 47)."""
    runs = {(r["question"], r["build"]): r for r in expected()["lookups"]}
    for build in BUILDS:
        assert runs[("research-q12", build)]["rows"][0]["values"]["issuer_count"] == "60"
        assert runs[("research-q15", build)]["rows"][0]["values"]["instrument_count"] == "90"
