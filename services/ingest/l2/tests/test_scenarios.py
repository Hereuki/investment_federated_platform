"""Fixture files, loaded by the image's code in this process against the scratch record server and
the real catalog (step "scenario" of checks/l2.sh): ING-02, ING-05 to ING-08, ING-10, ING-13,
ING-15, and contract cases 10, 14, 17, 18, 20, 22, 23 of api/ingest.md."""

import json
import os

import pytest

import rec

pytestmark = pytest.mark.scenario

EXPOSURES = ("derived.factor_exposures", "exposures.jsonl")
FUND_HOLDINGS = ("reference.fund_holdings", "holdings.jsonl")
RESTATED = "HLD-PRT-FND-GL-0001-INS-GL-0003"


@pytest.fixture(autouse=True)
def fresh():
    rec.reset_scratch()
    rec.reset_catalog()
    rec.audit_reset()
    yield
    rec.audit_mode("ok")


def scratch(query, params=(), role="record_owner"):
    return rec.sql(query, params, role=role, host=rec.SCRATCH)


def count(query, params=()):
    return next(iter(scratch(query, params)[0].values()))


def quarantine(product):
    return scratch("SELECT reason_code, reason_detail, source_row FROM quarantine.rejected_record"
                   " WHERE product_id = %s ORDER BY source_row", (product,))


def plan_path(root, product):
    return os.path.join(root, "ingest", f"{product}.plan.json")


def catalog_products():
    return {r["product_id"]: r for r in rec.catalog_sql("SELECT product_id, wall_rule, walls FROM cat.data_product")}


EXPOSURE_WORLD = rec.BASE + ["reference.risk_factors", "internal.holdings"]


def test_ing02_a_product_without_a_wall_rule_is_refused_before_any_row():
    root = rec.copy_generated(lambda r: rec.edit_json(plan_path(r, "internal.holdings"), lambda d: d.pop("walls")))
    assert rec.ingest(rec.make_landing(rec.BASE + ["internal.holdings"]), generated=root) == 2
    assert count("SELECT count(*) FROM pg_tables WHERE schemaname IN ('rec', 'ctl')") == 0
    assert catalog_products() == {}
    assert rec.audit_events("ingest.batch.opened") == []


def test_ing05_a_derived_product_weaker_than_its_inputs_is_refused():
    """ING-05: factor exposures with the rule "no wall" over holdings behind M-EU-001."""
    def weaken(root):
        rec.edit_json(plan_path(root, "derived.factor_exposures"), lambda d: d.update(walls={"kind": "none"}))
    root = rec.copy_generated(weaken)
    landing = rec.make_landing(EXPOSURE_WORLD + ["derived.factor_exposures"])
    assert rec.ingest(landing, generated=root) == 0
    lines = len(rec.landing_file(*EXPOSURES))
    rows = quarantine("derived.factor_exposures")
    assert len(rows) == lines == 32
    assert {(r["reason_code"], r["reason_detail"]) for r in rows} == {("weaker_wall_rule", "internal.holdings")}
    assert count("SELECT count(*) FROM rec.factor_exposure") == 0
    assert count("SELECT count(*) FROM rec.rel_exposure_of") == 0
    assert "derived.factor_exposures" not in catalog_products(), "the catalog refused it too"
    assert count("SELECT count(*) FROM rec.holding") == 40, "the inputs are loaded"


def test_ing06_the_same_product_behind_the_mandate_walls_is_accepted():
    """ING-06: rule "walls of the mandate": each row carries its mandate's wall."""
    assert rec.ingest(rec.make_landing(EXPOSURE_WORLD + ["derived.factor_exposures"])) == 0
    rows = scratch("SELECT e.id, e.walls, r.dst_id FROM rec.factor_exposure e JOIN rec.rel_exposure_of r"
                   " ON r.src_id = e.id AND r.valid_from = e.valid_from AND r.known_at = e.known_at")
    assert len(rows) == 32
    for row in rows:
        assert row["walls"] == ["M-EU-00" + row["dst_id"][-1]], row
    assert catalog_products()["derived.factor_exposures"]["walls"] == ["M-EU-001", "M-EU-002"]


def test_ing07_a_derived_row_from_two_mandates_carries_both_walls():
    """ING-07: a fixture product with a rows rule; one row declared from two mandates."""
    def rows_rule(root):
        rec.edit_json(plan_path(root, "derived.factor_exposures"),
                      lambda d: d.update(walls={"kind": "rows", "column": "wall_set"}))
    root = rec.copy_generated(rows_rule)
    lines = rec.landing_file(*EXPOSURES)
    for line in lines:
        line["wall_set"] = [line["mandate_id"]]
    both = dict(lines[0], exposure_id="FEX-PRT-EU-M001-M002-FAC-VALUE", wall_set=["M-EU-002", "M-EU-001"])
    landing = rec.make_landing(EXPOSURE_WORLD, {EXPOSURES: lines + [both]})
    assert rec.ingest(landing, generated=root) == 0
    assert scratch("SELECT walls FROM rec.factor_exposure WHERE id = %s", (both["exposure_id"],)) == [
        {"walls": ["M-EU-001", "M-EU-002"]}]
    assert count("SELECT count(*) FROM rec.factor_exposure WHERE cardinality(walls) = 1") == 32
    assert catalog_products()["derived.factor_exposures"]["wall_rule"] == {"kind": "rows", "column": "wall_set"}


def test_ing08_an_internal_product_behind_no_wall_needs_a_named_approval():
    """ING-08, without public_approved_by: every row refused (missing_wall_tag)."""
    def no_approval(root):
        def change(data):
            for entry in data["products"]:
                if entry["product"] == "internal.engagements":
                    entry["public_approved_by"] = None
        rec.edit_json(os.path.join(root, "catalog", "products.json"), change)
    root = rec.copy_generated(no_approval)
    assert rec.ingest(rec.make_landing(rec.BASE + ["internal.engagements"]), generated=root) == 0
    rows = quarantine("internal.engagements")
    assert len(rows) == 27 and {(r["reason_code"], r["reason_detail"]) for r in rows} == {
        ("missing_wall_tag", "public_approved_by")}
    assert count("SELECT count(*) FROM rec.engagement") + count("SELECT count(*) FROM rec.esg_topic") == 0
    assert "internal.engagements" not in catalog_products()


def test_ing08_with_the_approval_it_is_accepted_and_known_at_is_the_batch_start():
    """ING-08, with public_approved_by; contract case 23: no availability dates, so known_at is
    the moment the batch started."""
    assert rec.ingest(rec.make_landing(rec.BASE + ["internal.engagements"])) == 0
    assert quarantine("internal.engagements") == []
    assert count("SELECT count(*) FROM rec.engagement") == 6
    mismatched = count("SELECT count(*) FROM rec.esg_topic t JOIN ctl.ingest_batch b USING (batch_id)"
                       " WHERE t.known_at <> b.started_at")
    assert mismatched == 0 and count("SELECT count(*) FROM rec.esg_topic") == 12
    assert catalog_products()["internal.engagements"]["walls"] == []


def test_ing10_a_restatement_appends_and_leaves_the_first_row_unchanged():
    """ING-10: 4.0, then the same file with 4.2 known later: two rows, the first as it was."""
    restated = [r for r in rec.landing_file(*FUND_HOLDINGS) if r["holding_id"] == RESTATED]
    world = ["reference.issuers", "reference.security_master", "reference.funds"]
    first = rec.make_landing(world, {FUND_HOLDINGS: restated[:1]})
    assert rec.ingest(first) == 0
    before = scratch("SELECT row_id, weight_pct, recorded_at, batch_id FROM rec.holding WHERE id = %s", (RESTATED,))
    assert [str(r["weight_pct"]) for r in before] == ["4.0"]
    second = rec.make_landing(world, {FUND_HOLDINGS: restated[:2]})
    assert rec.ingest(second) == 0
    after = scratch("SELECT row_id, weight_pct, recorded_at, batch_id FROM rec.holding WHERE id = %s ORDER BY row_id",
                    (RESTATED,))
    assert [str(r["weight_pct"]) for r in after] == ["4.0", "4.2"]
    assert after[0] == before[0]
    assert quarantine("reference.fund_holdings") == []


def test_contract_case_14_same_key_other_content_is_a_conflicting_duplicate():
    restated = [r for r in rec.landing_file(*FUND_HOLDINGS) if r["holding_id"] == RESTATED]
    world = ["reference.issuers", "reference.security_master", "reference.funds"]
    assert rec.ingest(rec.make_landing(world, {FUND_HOLDINGS: restated[:1]})) == 0
    # a later file: the same key with other content (the same content again is ING-10's duplicate)
    changed = dict(restated[0], weight_pct="4.1")
    assert rec.ingest(rec.make_landing(world, {FUND_HOLDINGS: [changed]})) == 0
    rows = quarantine("reference.fund_holdings")
    assert [(r["reason_code"], r["reason_detail"], r["source_row"]) for r in rows] == [
        ("conflicting_duplicate", "rec.holding", 1)]
    assert count("SELECT count(*) FROM rec.holding WHERE id = %s", (RESTATED,)) == 1
    # within one file the same key twice is the unique check of the data contract
    assert rec.ingest(rec.make_landing(world, {FUND_HOLDINGS: [restated[0], changed]})) == 0
    assert [(r["reason_code"], r["reason_detail"], r["source_row"]) for r in quarantine("reference.fund_holdings")][-1] == (
        "shape_violation", "holdings.primary_key.unique", 2)


@pytest.mark.parametrize("chunk", [1000, 1])
def test_ing13_entity_resolution_by_platform_id(chunk):
    """ING-13: a fixture plan where the sector nodes of one file point at their parent node: a
    parent that exists nowhere is refused; one accepted earlier in the same file, and the node the
    same line writes (src end), are accepted. With chunks of 1000 lines and of 1 line."""
    def self_link(root):
        def change(data):
            data["objects"]["sector_nodes"]["writes"].append({
                "table": "rec.rel_part_of_sector", "src_id": "{sector_id}", "dst_id": "{parent_sector_id}",
                "src_resolve": {"mode": "must_exist", "table": "rec.sector_node"},
                "resolve": {"mode": "must_exist", "table": "rec.sector_node"}})
        rec.edit_json(plan_path(root, "reference.sector_classification"), change)
    root = rec.copy_generated(self_link)
    nodes = {r["sector_id"]: r for r in rec.landing_file("reference.sector_classification", "sector_nodes.jsonl")}
    lines = [dict(nodes["SEC-A"], parent_sector_id=None), dict(nodes["SEC-A1"], parent_sector_id="SEC-A"),
             dict(nodes["SEC-A2"], parent_sector_id="SEC-NOWHERE"), dict(nodes["SEC-A1a"], parent_sector_id="SEC-A1")]
    landing = rec.make_landing([], {("reference.sector_classification", "sector_nodes.jsonl"): lines})
    assert rec.ingest(landing, generated=root, insert_rows=chunk) == 0
    assert [(r["reason_code"], r["reason_detail"], r["source_row"]) for r in quarantine("reference.sector_classification")] == [
        ("unresolved_entity", "rec.sector_node", 3)]
    assert sorted(r["id"] for r in scratch("SELECT id FROM rec.sector_node")) == ["SEC-A", "SEC-A1", "SEC-A1a"]
    assert sorted((r["src_id"], r["dst_id"]) for r in scratch("SELECT src_id, dst_id FROM rec.rel_part_of_sector")) == [
        ("SEC-A1", "SEC-A"), ("SEC-A1a", "SEC-A1")]


def test_contract_case_10_the_database_refuses_an_unregistered_wall_the_code_let_through():
    """The second barrier: the wall stage switched off by the test hook; the trigger refuses the
    row (ifp:unknown_wall), it is quarantined as unknown_wall, the batch goes on."""
    good = [r for r in rec.landing_file("internal.holdings", "holdings.jsonl") if r["mandate_id"] == "M-EU-001"][:3]
    bad = dict(good[0], holding_id="HLD-PRT-EU-M001-INS-GL-7777", mandate_id="M-EU-999")
    landing = rec.make_landing(rec.BASE, {("internal.holdings", "holdings.jsonl"): good[:2] + [bad] + good[2:]})
    assert rec.ingest(landing, wall_stage=False, insert_rows=1000) == 0
    assert [(r["reason_code"], r["reason_detail"], r["source_row"]) for r in quarantine("internal.holdings")] == [
        ("unknown_wall", "ifp:unknown_wall", 3)]
    assert count("SELECT count(*) FROM rec.holding") == 3
    assert count("SELECT count(*) FROM rec.rel_held_in WHERE src_id = %s", (bad["holding_id"],)) == 0


def test_ing15_audit_service_refusing_means_no_row_is_written():
    """ING-15 against the stand-in (contract case 19): no file read, exit 3."""
    rec.audit_mode("unavailable")
    assert rec.ingest(rec.make_landing(rec.BASE)) == 3
    assert count("SELECT count(*) FROM pg_tables WHERE schemaname = 'rec'") == 0
    assert catalog_products() == {}


def test_contract_case_20_catalog_down_nothing_is_loaded():
    assert rec.ingest(rec.make_landing(rec.BASE), catalog_url="http://nowhere.invalid:8000", wait_seconds=2) == 3
    assert count("SELECT count(*) FROM pg_tables WHERE schemaname = 'ctl' AND tablename = 'ingest_batch'") == 0 or \
        count("SELECT count(*) FROM ctl.ingest_batch") == 0


def test_contract_cases_17_18_incomplete_folder_and_changed_file():
    landing = rec.make_landing(rec.BASE + ["reference.risk_factors"])
    with open(os.path.join(landing, "internal.clients", "_manifest.json"), encoding="utf-8") as handle:
        meta = json.load(handle)
    meta["complete"] = False
    with open(os.path.join(landing, "internal.clients", "_manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(meta, handle)
    with open(os.path.join(landing, "reference.risk_factors", "risk_factors.jsonl"), "ab") as handle:
        handle.write(b"\n")
    assert rec.ingest(landing) == 1
    failed = scratch("SELECT product_id, status FROM ctl.ingest_batch WHERE status <> 'done'")
    assert failed == [{"product_id": "reference.risk_factors", "status": "failed"}]
    assert count("SELECT count(*) FROM rec.client") == 0, "the incomplete folder is ignored"
    assert count("SELECT count(*) FROM rec.issuer") == 60, "the other products are loaded"
    closed = [e for e in rec.audit_events("ingest.batch.closed") if e["outcome"] == "error"]
    assert [e["reason_code"] for e in closed] == ["file_hash_mismatch"]
