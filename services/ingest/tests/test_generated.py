"""The generated files the image holds, and the rules ingestion takes from them
(api/ingest.md A4, A6, A7; generated-layout.md 3.4, 7.2, 7.6)."""

import json
import os
import shutil

import pytest

from app import generated
from app.generated import GeneratedError, load_order, not_weaker, wall_rule_problem
from conftest import GENERATED


def copy_of(tmp_path):
    target = tmp_path / "generated"
    shutil.copytree(GENERATED, target)
    return target


def edit_plan(root, product, change):
    path = root / "ingest" / f"{product}.plan.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_the_image_holds_every_plan_and_the_walls_of_its_cell(files):
    assert len(files.plans) == 21
    assert files.walls == {"M-EU-001": {"kind": "mandate", "label": "Mandate M-EU-001"},
                           "M-EU-002": {"kind": "mandate", "label": "Mandate M-EU-002"},
                           "RL-EU-01": {"kind": "restricted_list", "label": "Restricted list RL-EU-01"}}
    assert files.plans["market.ticks"].ingest_mode == "stream"
    assert sum(1 for p in files.plans.values() if p.ingest_mode == "batch") == 20
    assert files.class_of_table["rec.instrument"] == "Instrument"
    assert files.class_of_table["rec.risk_factor"] == "RiskFactor"


def test_load_order_puts_inputs_and_resolved_tables_first(files):
    """Contract case 22: internal.holdings after reference.security_master and internal.mandates."""
    order = load_order(files.plans)
    position = {pid: i for i, pid in enumerate(order)}
    assert position["internal.holdings"] > position["reference.security_master"]
    assert position["internal.holdings"] > position["internal.mandates"]
    assert position["internal.mandates"] > position["internal.clients"]
    assert position["derived.factor_exposures"] > max(position[i] for i in files.plans["derived.factor_exposures"].lineage_inputs)
    assert position["market.eod_prices"] > position["reference.security_master"]


def test_objects_of_a_product_are_ordered_too(files):
    assert files.plans["internal.mandates"].object_order() == ["mandates", "restrictions", "restriction_sectors"]
    assert files.plans["internal.engagements"].object_order()[0] == "esg_topics"


def test_ing02_a_plan_without_a_wall_rule_is_refused_before_anything(tmp_path):
    """ING-02 (unit part): no wall rule, no default: the generated files are faulty."""
    root = copy_of(tmp_path)
    edit_plan(root, "internal.holdings", lambda d: d.pop("walls"))
    with pytest.raises(GeneratedError, match="no wall rule"):
        generated.load(str(root), cell="eu")


def test_a_dependency_cycle_is_a_defect(tmp_path):
    root = copy_of(tmp_path)
    edit_plan(root, "reference.issuers", lambda d: d.update(lineage_inputs=["derived.factor_exposures"]))
    edit_plan(root, "derived.factor_exposures", lambda d: d.update(lineage_inputs=d["lineage_inputs"] + ["reference.issuers"]))
    with pytest.raises(GeneratedError, match="cycle"):
        generated.load(str(root), cell="eu")


def test_a_changed_migration_is_a_defect(tmp_path):
    root = copy_of(tmp_path)
    with open(root / "db" / "record" / "0004_quarantine.sql", "a", encoding="utf-8") as handle:
        handle.write("-- changed\n")
    with pytest.raises(GeneratedError, match="0004_quarantine.sql"):
        generated.load(str(root), cell="eu")


@pytest.mark.parametrize("rule, ok", [
    ({"kind": "none"}, True),
    ({"kind": "constant", "walls": ["RL-EU-01"]}, True),
    ({"kind": "column", "column": "mandate_id", "wall_key": "mandate"}, True),
    ({"kind": "rows", "column": "walls"}, True),
    (None, False), ({}, False), ({"kind": "public"}, False), ({"kind": "constant", "walls": []}, False),
    ({"kind": "column", "column": "mandate_id", "wall_key": "desk"}, False),
    ({"kind": "none", "column": "x"}, False),
])
def test_the_four_wall_rules_and_nothing_else(rule, ok):
    assert (wall_rule_problem(rule) is None) is ok


NONE = {"kind": "none"}
CONST = {"kind": "constant", "walls": ["RL-EU-01"]}
COL = {"kind": "column", "column": "mandate_id", "wall_key": "mandate"}
COL_RL = {"kind": "column", "column": "restricted_list_id", "wall_key": "restricted_list"}
ROWS = {"kind": "rows", "column": "walls"}


@pytest.mark.parametrize("rule, input_rule, ok", [
    (NONE, NONE, True), (NONE, COL, False), (NONE, CONST, False), (NONE, ROWS, False),
    (CONST, CONST, True), ({"kind": "constant", "walls": ["M-EU-001"]}, CONST, False),
    (COL, CONST, True), (ROWS, CONST, True),
    (COL, COL, True), (COL_RL, COL, False), (ROWS, COL, True), (CONST, COL, False),
    (ROWS, ROWS, True), (COL, ROWS, False),
])
def test_a_derived_product_may_not_be_weaker_than_its_inputs(rule, input_rule, ok):
    """generated-layout.md 3.4, rule 1 (A6)."""
    assert not_weaker(rule, input_rule) is ok


def test_the_demo_products_pass_their_own_checks(files):
    from app.run import product_problem

    assert {pid: product_problem(plan, files) for pid, plan in files.plans.items() if product_problem(plan, files)} == {}
