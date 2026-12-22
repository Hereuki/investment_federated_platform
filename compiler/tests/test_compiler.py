"""Unit cases of the schema compiler, on the sources copied to /src by the image build."""

import json
import pathlib
import shutil

import pytest

from compiler.build import generate
from compiler.model import CompileError

SRC = pathlib.Path("/src")


@pytest.fixture(scope="module")
def files():
    return generate(SRC)


def doc(files, path):
    return json.loads(files[path])


def test_regenerating_gives_the_same_bytes(files):
    assert generate(SRC) == files


def test_every_generated_json_is_sorted_with_a_final_newline(files):
    for path, data in files.items():
        assert data.endswith(b"\n") and b"\r" not in data, path
        if path.endswith(".json"):
            assert json.dumps(json.loads(data), indent=2, sort_keys=True).encode() + b"\n" == data, path


def test_the_slice_template_carries_the_identity_check_and_provenance(files):
    t = doc(files, "templates/risk/factor_exposure_changes.json")
    assert t["identity_check"] is True and t["platform_slots"] == ["_build_id", "_projection", "_wall_scope", "_region"]
    for slot in ("{{_build_id}}", "{{_projection}}", "{{_wall_scope}}", "{{_region}}", "{{portfolio}}"):
        assert slot in t["sparql"]
    assert "?_p_" not in t["sparql"] and t["sparql"].endswith("LIMIT 101")
    assert "?exposure ifp:recSource ?_prov_source" in t["sparql"]
    assert t["parameters"] == [{"class": "portfolio", "encoder": "entity", "name": "portfolio", "required": True}]
    assert {c["name"]: c.get("scale") for c in t["result"]["columns"]}["weekly_change"] == 2


def test_a_total_gets_no_provenance(files):
    t = doc(files, "templates/risk/holding_totals.json")
    assert "_prov_" not in t["sparql"] and "{{_build_id}}" in t["sparql"]
    assert t["result"]["subject"]["var"] is None


def test_the_risk_mapping_holds_only_contract_terms(files):
    obda = files["ontop/risk/mapping.obda"].decode()
    assert '"__BUILD_SCHEMA__"."n_factor_exposure"' in obda and "ifp:weeklyChange {weekly_change}" in obda
    assert "id:link/held_in/{src_id}/{dst_id} a ifp:Link" in obda
    assert "objective" not in obda          # terms.properties narrows ifp:Mandate to its name
    assert "ifp:Client" not in obda


def test_the_builder_plan_lists_its_sources_and_no_stream(files):
    plan = doc(files, "builder/risk.plan.json")
    assert "derived.factor_exposures" in plan["sources"] and "market.factor_returns" in plan["sources"]
    assert "market.ticks" not in plan["sources"]
    mandate = next(n for n in plan["nodes"] if n["class"] == "ifp:Mandate")
    assert mandate["columns"] == [{"name": "name", "type": "text"}]


def test_record_tables_exist_for_every_class(files):
    rec = files["db/record/0002_rec_tables.sql"].decode()
    for table in ("rec.holding", "rec.factor_exposure", "rec.rel_held_in", "rec.rel_sensitive_to"):
        assert f"CREATE TABLE {table} (" in rec
    assert "walls        text[]      NOT NULL CHECK" in rec and "DEFAULT '{}'" not in rec


def test_release_names_every_file(files):
    release = doc(files, "release.json")
    assert set(release["files"]) == (set(files) - {"release.json"}) | {
        p for p in release["files"] if p.startswith("policy/")}
    assert release["release"].startswith("sha256:") and release["contract_versions"]["risk"] == "1.0.0"


def _copy(tmp_path):
    root = tmp_path / "src"
    shutil.copytree(SRC, root)
    return root


def test_a_template_outside_its_contract_does_not_compile(tmp_path):
    root = _copy(tmp_path)
    rq = root / "agents/risk/templates/portfolio_overview.rq"
    rq.write_text(rq.read_text().replace("a ifp:Portfolio", "a ifp:Client", 1))
    with pytest.raises(CompileError, match="term_outside_contract"):
        generate(root)


def test_a_derived_product_weaker_than_its_inputs_does_not_compile(tmp_path):
    root = _copy(tmp_path)
    product = root / "data-products/derived/factor_exposures/product.yaml"
    product.write_text(product.read_text().replace(
        "walls: { kind: column, column: mandate_id, wall_key: mandate }", "walls: { kind: none }"))
    with pytest.raises(CompileError, match="weaker_wall_rule"):
        generate(root)
