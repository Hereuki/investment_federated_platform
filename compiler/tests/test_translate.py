"""The reserved fall-back translated_sql (generated-layout.md 7.5; api/ontop-supervisor.md 10.2;
decision D14): the markers, the stored SQL made of Ontop's reformulated text, the read-back rule,
the refusals. The texts under fixtures/translate/ are what Ontop 5.5.0 in development mode
answered for four committed templates (with this compiler's markers). That the stored SQL gives
the same rows as Ontop's SPARQL on a filled build is the L2 case (compiler/l2,
test_translated_sql.py)."""

from __future__ import annotations

import json
import re

import pytest

from compiler import translate as T
from compiler.build import committed_files

from conftest import FIXTURES, ROOT

TEXTS = FIXTURES / "translate"
CASES = [("risk", "fund_holding_weight"), ("client", "stewardship_engagements"), ("research", "issuer_peers"),
         ("risk", "holding_totals")]


def committed(contract: str, operation: str) -> dict:
    return json.loads((ROOT / "generated" / "templates" / contract / f"{operation}.json").read_text("utf-8"))


def text(contract: str, operation: str) -> str:
    return (TEXTS / f"{contract}.{operation}.txt").read_text("utf-8")


def positional(sql: str) -> str:
    """As the query API binds it (services/query-api/app/clients.py, _positional)."""
    return re.sub(r"\$[0-9]+", "%s", sql.replace("%", "%%"))


# ------------------------------------------------------------------ markers


def test_markers_fill_every_slot_by_its_encoder():
    query, markers = T.marked_query(committed("risk", "fund_holding_weight"))
    assert "{{" not in query
    assert markers == {"ZZIFPP0ZZ": "_build_id", "ZZIFPP1ZZ": "_projection", "ZZIFPP2ZZ": "_wall_scope",
                       "ZZIFPP3ZZ": "_region", "ZZIFPM4ZZ": "fund", "ZZIFPM5ZZ": "instrument"}
    assert 'ifp:buildId "ZZIFPP0ZZ"' in query
    assert "<https://ifp.example/id/fund/ZZIFPM4ZZ>" in query
    query, markers = T.marked_query(committed("client", "stewardship_engagements"))
    assert '"ZZIFPM4ZZ"' in query and markers["ZZIFPM4ZZ"] == "status"  # an enum


@pytest.mark.parametrize("encoder", ["integer", "decimal", "date", "dateTime", "boolean"])
def test_an_encoder_whose_value_cannot_be_told_apart_is_refused(encoder):
    template = {"sparql": "SELECT ?x WHERE { ?x ifp:n {{n}} }", "parameters": [{"name": "n", "encoder": encoder}]}
    with pytest.raises(T.Untranslatable, match="cannot carry a marker"):
        T.marked_query(template)


# ------------------------------------------------------------------ the stored SQL


@pytest.mark.parametrize(("contract", "operation"), CASES)
def test_the_committed_member_is_what_ontops_text_gives(contract, operation):
    template = committed(contract, operation)
    _, markers = T.marked_query(template)
    member = T.stored_sql(template, text(contract, operation), markers, "5.5.0")
    assert member == template["translated_sql"]


@pytest.mark.parametrize(("contract", "operation"), CASES)
def test_the_shape_of_the_member(contract, operation):
    template = committed(contract, operation)
    member = template["translated_sql"]
    assert sorted(member) == ["columns", "ontop_version", "parameters", "sql"]
    assert member["ontop_version"] == "5.5.0"
    # one $n per occurrence, numbered in the order they stand, each named in `parameters`
    numbers = [int(n) for n in re.findall(r"\$([0-9]+)", member["sql"])]
    assert numbers == list(range(1, len(member["parameters"]) + 1))
    assert positional(member["sql"]).count("%s") == len(member["parameters"])
    # the columns are the SPARQL variables, in the SELECT order of the template
    select = re.search(r"^SELECT (.*)$", template["sparql"], re.M).group(1)
    projected = [v for v in re.findall(r"(?:^|\s|AS )\?([A-Za-z_][A-Za-z0-9_]*)", select)]
    assert member["columns"] == [v for v in projected if v in member["columns"]]
    for name in member["columns"]:
        assert f'AS "{name}"' in member["sql"]
    # unqualified tables: the reader's search_path picks the build
    assert T.SCHEMA not in member["sql"] and "ZZIFP" not in member["sql"]
    # the build-identity check stays: every platform slot is bound, the build id several times
    assert {"_build_id", "_projection", "_wall_scope", "_region"} <= set(member["parameters"])
    assert 'FROM "build_identity"' in member["sql"]
    # every parameter of the template is bound (a value is never pasted)
    assert {p["name"] for p in template["parameters"]} <= set(member["parameters"])


def test_entity_addresses_are_rebuilt_in_sql():
    member = committed("risk", "fund_holding_weight")["translated_sql"]["sql"]
    assert "('https://ifp.example/id/fund/' || $1) AS \"fund\"" in member
    assert "('https://ifp.example/id/holding/' || REPLACE(" in member
    assert "CAST(q.\"weight_pct1m35\" AS text) AS \"weight_pct\"" in member
    assert "TO_CHAR(q.\"valid_from40m32\", 'YYYY-MM-DD') AS \"_prov_valid_from\"" in member
    peers = committed("research", "issuer_peers")["translated_sql"]["sql"]
    assert "('https://ifp.example/id/link/peer_of/' || REPLACE(" in peers  # a constant value inside a template


def test_an_enum_value_bound_back_as_a_literal_column():
    member = committed("client", "stewardship_engagements")["translated_sql"]
    assert '$1 AS "engagement_status"' in member["sql"] and member["parameters"][0] == "status"


def test_a_marker_inside_a_larger_text_is_refused():
    template = committed("risk", "fund_holding_weight")
    _, markers = T.marked_query(template)
    broken = text("risk", "fund_holding_weight").replace("'ZZIFPM4ZZ' = v1.\"id\"", "v1.\"id\" LIKE '%ZZIFPM4ZZ%'")
    with pytest.raises(T.Untranslatable, match="larger SQL text"):
        T.stored_sql(template, broken, markers, "5.5.0")


def test_a_plan_that_is_not_one_native_query_is_refused():
    template = committed("risk", "fund_holding_weight")
    _, markers = T.marked_query(template)
    lines = text("risk", "fund_holding_weight").split("\n")
    with pytest.raises(T.Untranslatable, match="one CONSTRUCT over one NATIVE"):
        T.stored_sql(template, "\n".join(lines[:2] + ["   UNION [x]"] + lines[2:]), markers, "5.5.0")


def test_a_term_the_sql_cannot_compute_is_refused():
    template = committed("risk", "fund_holding_weight")
    _, markers = T.marked_query(template)
    weird = text("risk", "fund_holding_weight").replace("NUMERICToTEXT(weight_pct1m35)", "GEOMETRYToTEXT(weight_pct1m35)")
    with pytest.raises(T.Untranslatable, match="GEOMETRYToTEXT"):
        T.stored_sql(template, weird, markers, "5.5.0")


def test_sql_without_the_build_id_is_refused():
    template = committed("risk", "fund_holding_weight")
    _, markers = T.marked_query(template)
    without = text("risk", "fund_holding_weight").replace("'ZZIFPP0ZZ' = ", "'x' = ")
    with pytest.raises(T.Untranslatable, match="build id"):
        T.stored_sql(template, without, markers, "5.5.0")


def test_a_dollar_digit_in_the_native_sql_is_refused():
    template = committed("risk", "fund_holding_weight")
    _, markers = T.marked_query(template)
    dollar = text("risk", "fund_holding_weight").replace("v1.\"name\" IS NOT NULL", "v1.\"name\" <> '$1'")
    with pytest.raises(T.Untranslatable, match="dollar"):
        T.stored_sql(template, dollar, markers, "5.5.0")


def test_the_empty_schema_has_the_tables_the_mappings_read():
    plan = json.loads((ROOT / "generated" / "builder" / "risk.plan.json").read_text("utf-8"))
    ddl = T.schema_ddl(plan)
    assert ddl[:2] == ['DROP SCHEMA IF EXISTS "__BUILD_SCHEMA__" CASCADE', 'CREATE SCHEMA "__BUILD_SCHEMA__"']
    mapping = (ROOT / "generated" / "ontop" / "risk" / "mapping.obda").read_text("utf-8")
    read = set(re.findall(r'FROM "__BUILD_SCHEMA__"\."([a-z_]+)"', mapping))
    made = set(re.findall(r'CREATE TABLE "__BUILD_SCHEMA__"\."?([a-z_]+)"?', " ".join(ddl)))
    assert read <= made
    assert '"weight_pct" numeric' in " ".join(ddl)


# ------------------------------------------------------------------ the read-back rule


def test_every_graph_template_of_the_release_carries_its_stored_sql(real):
    templates = T.graph_templates(real.files)
    assert len(templates) == 35  # 28, and branch 39: suppliers of suppliers, three counts of research, three of ops
    assert all(isinstance(t.get("translated_sql"), dict) for t in templates.values())


def test_the_release_has_translated_sql_for_fund_holding_weight(real):
    """7.5: the committed release has translated_sql for at least risk/fund_holding_weight."""
    assert "translated_sql" in json.loads(real.files["templates/risk/fund_holding_weight.json"])
    assert not real.notes


def _files():
    return committed_files(ROOT / "generated")


def test_read_back_keeps_a_member_whose_basis_is_unchanged():
    files = _files()
    kept, notes = T.read_back(files, files)
    assert len(kept) == 35 and notes == []  # 28 until branch 39


def test_read_back_drops_a_member_when_the_template_changed():
    files, path = _files(), "templates/risk/fund_holding_weight.json"
    changed = dict(files)
    template = json.loads(files[path])
    template["sparql"] = template["sparql"].replace("ORDER BY ?holding", "ORDER BY DESC(?holding)")
    changed[path] = json.dumps(template).encode("utf-8")
    kept, notes = T.read_back(changed, files)
    assert path not in kept and len(kept) == 34
    assert notes == [f"generated/{path}: translated_sql dropped, its template, mapping, ontology or build tables "
                     "changed; write it again with build --translate (compiler/README.md)"]


@pytest.mark.parametrize("what", ["ontop/risk/mapping.obda", "ontop/risk/ontology.ttl"])
def test_read_back_drops_the_members_of_a_contract_whose_mapping_or_ontology_changed(what):
    files = _files()
    changed = dict(files, **{what: files[what] + b"\n# changed\n"})
    kept, notes = T.read_back(changed, files)
    assert not any(path.startswith("templates/risk/") for path in kept)
    assert len(notes) == 5 and len(kept) == 30


def test_read_back_drops_when_the_build_tables_change_and_not_for_other_plan_changes():
    files, path = _files(), "builder/risk.plan.json"
    plan = json.loads(files[path])
    plan["chunks"] = []  # no table a mapping reads
    kept, _ = T.read_back(dict(files, **{path: json.dumps(plan).encode("utf-8")}), files)
    assert len(kept) == 35
    plan["nodes"][0]["columns"].append({"name": "extra", "type": "text"})
    kept, notes = T.read_back(dict(files, **{path: json.dumps(plan).encode("utf-8")}), files)
    assert not any(p.startswith("templates/risk/") for p in kept) and len(notes) == 5


def test_a_source_change_drops_the_member_and_check_reports_it(root):
    """A copy of the sources (generated/ holds only the released migrations): nothing to read
    back, so no template carries a member - and that is what check would report as a difference."""
    from compiler.build import generate

    result = generate(root)
    assert all("translated_sql" not in t for t in T.graph_templates(result.files).values())


# ------------------------------------------------------------------ the command line


def test_translate_without_a_translator_writes_nothing(tmp_path, capsys):
    from compiler.__main__ import main

    out = tmp_path / "out"
    assert main(["build", "--translate", "--translator", "http://127.0.0.1:9", "--root", str(ROOT),
                 "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "translation_failed" in err and "cannot be reached" in err
    assert not out.exists()


def test_translate_is_an_option_of_build_only(capsys):
    from compiler.__main__ import main

    assert main(["check", "--translate", "--root", str(ROOT)]) == 2
    assert "build only" in capsys.readouterr().err
