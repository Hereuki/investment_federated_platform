"""Unit cases of ingest-batch: settings, the row pipeline, the load order and the product checks.
The database cases run in compose.test.yaml (TESTPLAN.md)."""

import datetime as dt
import os
import subprocess
import sys

import pytest

from app import rows
from app.generated import Generated, PlanError, object_order, product_order
from app.load import product_check
from app.rows import Reject

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'RECORD_DB_HOST', 'RECORD_DB_NAME', 'IFP_PW_RECORD_OWNER',
            'IFP_PW_INGEST_WRITER', 'CATALOG_URL', 'AUDIT_URL', 'LANDING_DIRS']
WALLS = {"M-EU-001": "mandate", "M-EU-002": "mandate", "RL-EU-01": "restricted_list"}
STARTED = dt.datetime(2026, 12, 21, 9, 0, tzinfo=dt.timezone.utc)
HOLDINGS_WALLS = {"kind": "column", "column": "mandate_id", "wall_key": "mandate"}


@pytest.fixture(scope="module")
def gen():
    return Generated.load("/app/generated", "eu")


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["LANDING_DIRS"]
    result = subprocess.run([sys.executable, "-m", "app.cli", "run"], cwd="/app", env=broken,
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting LANDING_DIRS" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "welcome")
    with pytest.raises(SystemExit):
        load_settings()


# ---- the barriers of the row pipeline (P4 cases of demo-world.md, 7.5)

@pytest.mark.parametrize("row, code", [
    ({"mandate_id": ""}, "missing_wall_tag"),
    ({}, "missing_wall_tag"),
    ({"mandate_id": "M-EU-999"}, "unknown_wall"),
    ({"mandate_id": "M-US-001"}, "unknown_wall"),
    ({"mandate_id": "RL-EU-01"}, "unknown_wall"),      # registered, but not a mandate
])
def test_the_wall_tag_has_no_default(row, code):
    with pytest.raises(Reject) as refused:
        rows.wall_tag(HOLDINGS_WALLS, row, WALLS)
    assert refused.value.code == code


def test_the_wall_tag_of_a_good_row():
    assert rows.wall_tag(HOLDINGS_WALLS, {"mandate_id": "M-EU-001"}, WALLS) == ["M-EU-001"]
    assert rows.wall_tag({"kind": "none"}, {}, WALLS) == []


def test_a_row_resident_in_the_other_region_is_refused():
    rule = {"kind": "column", "column": "domicile_region"}
    assert rows.residency_tag(rule, {"domicile_region": "EU"}, "EU") == "EU"
    with pytest.raises(Reject) as refused:
        rows.residency_tag(rule, {"domicile_region": "US"}, "EU")
    assert refused.value.code == "wrong_residency"


def _check(gen, cid):
    return next(c for c in gen.checks["internal.holdings"] if c["id"] == cid)


@pytest.mark.parametrize("cid, value, ok", [
    ("holdings.weight_pct.range", "-3.0", False),
    ("holdings.weight_pct.range", "3.1", True),
    ("holdings.weight_pct.scale", "3.15", False),
    ("holdings.weight_pct.scale", "3", True),
    ("holdings.quantity.type", 457, True),
    ("holdings.quantity.type", 4.5, False),
    ("holdings.quantity.type", "lots", False),
])
def test_shape_checks_of_holdings(gen, cid, value, ok):
    column = cid.split(".")[1]
    assert rows.check_passes(_check(gen, cid), {column: value}, STARTED, set()) is ok


def test_a_known_at_in_the_future_is_bad_time():
    time = {"valid_from": "valid_from", "valid_to": None, "known_at": "reported_at"}
    row = {"valid_from": "2026-12-18", "reported_at": "2099-01-01T00:00:00Z"}
    with pytest.raises(Reject) as refused:
        rows.time_tags(time, row, True, STARTED, STARTED)
    assert refused.value.code == "bad_time"


def test_expand_leaves_out_an_empty_end():
    assert rows.expand("EOD-{instrument_id}", {"instrument_id": "INS-GL-0001"}) == "EOD-INS-GL-0001"
    assert rows.expand("{x}", {"x": ""}) is None
    assert rows.expand("pct", {}) == "pct"


# ---- the generated files

def test_the_load_order_puts_what_a_product_points_at_first(gen):
    order = product_order(gen.plans)
    for before, after in [("reference.security_master", "internal.holdings"),
                          ("internal.mandates", "internal.holdings"),
                          ("reference.risk_factors", "derived.factor_exposures"),
                          ("internal.mandates", "derived.factor_exposures"),
                          ("internal.clients", "internal.mandates")]:
        assert order.index(before) < order.index(after)
    assert object_order(gen.plans["internal.mandates"]) == ["mandates", "restriction_sectors", "restrictions"] or \
        object_order(gen.plans["internal.mandates"]).index("mandates") < \
        object_order(gen.plans["internal.mandates"]).index("restrictions")


def test_a_cycle_in_the_plans_is_a_defect():
    a = {"product": "a", "lineage_inputs": ["b"], "objects": {}}
    b = {"product": "b", "lineage_inputs": ["a"], "objects": {}}
    with pytest.raises(PlanError):
        product_order({"a": a, "b": b})


def test_the_walls_of_this_cell_only(gen):
    assert set(gen.walls) == {"M-EU-001", "M-EU-002", "RL-EU-01"}


def test_a_derived_product_weaker_than_its_input_is_refused(gen):
    plan = dict(gen.plans["derived.factor_exposures"], walls={"kind": "none"})
    assert product_check(plan, gen.plans, None) == ("weaker_wall_rule", "internal.holdings")
    assert product_check(gen.plans["derived.factor_exposures"], gen.plans, None) is None


def test_an_internal_product_behind_no_wall_needs_an_approval(gen):
    plan = gen.plans["internal.engagements"]
    entry = next(e for e in gen.catalog["products"] if e["product"] == "internal.engagements")
    assert product_check(plan, gen.plans, entry) is None
    assert product_check(plan, gen.plans, dict(entry, public_approved_by=None)) == \
        ("missing_wall_tag", "public_approved_by")
