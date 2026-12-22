"""The row pipeline (api/ingest.md, A9), over rows in memory. The same cases run again against
PostgreSQL in the database tests (l2/)."""

import dataclasses
import datetime
import decimal

from pipe import pipeline, run, seeded

HOLDING = {"holding_id": "HLD-PRT-EU-M001-INS-GL-0001", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001",
           "instrument_id": "INS-GL-0001", "quantity": 457, "weight_pct": "3.1", "valid_from": "2026-09-30",
           "reported_at": "2026-09-30T18:00:00Z"}
CLIENT = {"client_id": "CLI-EU-0001", "mandate_id": "M-EU-001", "domicile_region": "EU", "name": "A trust",
          "client_type": "pension_fund", "valid_from": "2025-07-01", "reported_at": "2025-07-01T09:00:00Z"}


def holding(**change):
    row = dict(HOLDING)
    row.update(change)
    return row


def world():
    return seeded(("rec.portfolio", "PRT-EU-M001"), ("rec.portfolio", "PRT-EU-M002"),
                  ("rec.instrument", "INS-GL-0001"), ("rec.instrument", "INS-GL-0050"),
                  ("rec.instrument", "INS-GL-0051"), ("rec.instrument", "INS-GL-0053"))


def reasons(outcomes):
    return [(o.status, o.reason, o.detail) for o in outcomes]


def test_a_good_holding_writes_three_rows_with_every_tag(files, columns):
    [outcome] = run(pipeline(files, columns, "internal.holdings"), [HOLDING], world())
    assert outcome.status == "accepted"
    assert [w.table for w in outcome.writes] == ["rec.holding", "rec.rel_held_in", "rec.rel_holds_instrument"]
    values = outcome.writes[0].values
    assert values["walls"] == ["M-EU-001"] and values["residency"] == "EU"
    assert values["valid_from"] == datetime.date(2026, 9, 30) and values["valid_to"] is None
    assert values["known_at"] == datetime.datetime(2026, 9, 30, 18, tzinfo=datetime.timezone.utc)
    assert values["source"] == "internal.holdings" and values["retracted"] is False
    assert values["quantity"] == decimal.Decimal(457) and values["weight_pct"] == decimal.Decimal("3.1")


def test_the_five_planted_rejects_of_p4(files, columns):
    """demo-world.md 7.5: four holdings and one client, each with its reason (ING-03, ING-04, ING-09)."""
    rows = [holding(holding_id="HLD-PRT-EU-M001-INS-GL-0050", instrument_id="INS-GL-0050", mandate_id=""),
            holding(holding_id="HLD-PRT-EU-M999-INS-GL-0051", instrument_id="INS-GL-0051", mandate_id="M-EU-999",
                    portfolio_id="PRT-EU-M999"),
            holding(holding_id="HLD-PRT-EU-M001-INS-GL-0053", instrument_id="INS-GL-0053", weight_pct="-3.0"),
            holding(holding_id="HLD-PRT-EU-M002-INS-GL-9999", instrument_id="INS-GL-9999", mandate_id="M-EU-002",
                    portfolio_id="PRT-EU-M002")]
    assert reasons(run(pipeline(files, columns, "internal.holdings"), rows, world())) == [
        ("rejected", "missing_wall_tag", "mandate_id"), ("rejected", "unknown_wall", "mandate_id"),
        ("rejected", "shape_violation", "holdings.weight_pct.range"),
        ("rejected", "unresolved_entity", "rec.instrument")]
    us = dict(CLIENT, client_id="CLI-EU-0099", domicile_region="US")
    assert reasons(run(pipeline(files, columns, "internal.clients", "clients"), [CLIENT, us])) == [
        ("accepted", None, None), ("rejected", "wrong_residency", "domicile_region")]


def test_a_missing_wall_is_never_no_wall(files, columns):
    """The wall stage runs before the shape checks: an absent column is missing_wall_tag too."""
    row = holding()
    del row["mandate_id"]
    assert reasons(run(pipeline(files, columns, "internal.holdings"), [row, holding(mandate_id=None)], world())) == [
        ("rejected", "missing_wall_tag", "mandate_id"), ("rejected", "missing_wall_tag", "mandate_id")]


def test_a_wall_of_the_wrong_kind_is_unknown(files, columns):
    assert reasons(run(pipeline(files, columns, "internal.holdings"), [holding(mandate_id="RL-EU-01")], world())) == [
        ("rejected", "unknown_wall", "mandate_id")]


def test_ing07_a_rows_rule_stores_the_set_sorted(files, columns):
    """ING-07 (unit part): a product with a rows rule; two walls, out of order and repeated."""
    plan = dataclasses.replace(files.plans["internal.holdings"], walls={"kind": "rows", "column": "wall_set"})
    pipe = pipeline(files, columns, "internal.holdings", plan=plan)
    both = holding(wall_set=["M-EU-002", "M-EU-001", "M-EU-002"])
    outcomes = run(pipe, [both, holding(holding_id="H2", wall_set=None), holding(holding_id="H3", wall_set=["M-EU-9"]),
                          holding(holding_id="H4", wall_set=[])], world())
    assert outcomes[0].writes[0].values["walls"] == ["M-EU-001", "M-EU-002"]
    assert reasons(outcomes[1:]) == [("rejected", "missing_wall_tag", "wall_set"), ("rejected", "unknown_wall", "wall_set"),
                                     ("accepted", None, None)]
    assert outcomes[3].writes[0].values["walls"] == []


def test_a_line_that_is_not_json(files, columns):
    outcomes = run(pipeline(files, columns, "internal.holdings"), ["{not json", "[1, 2]"], world())
    assert reasons(outcomes) == [("rejected", "shape_violation", "json")] * 2
    assert outcomes[0].payload == "{not json"


def test_bad_time(files, columns):
    """valid_to before valid_from; known_at in the future; valid_from not a date (contract case 13)."""
    pipe = pipeline(files, columns, "reference.sector_classification", "issuer_sectors")
    good = {"issuer_id": "ISS-GL-0001", "sector_id": "SEC-A1a", "valid_from": "2026-01-01", "valid_to": None,
            "published_at": "2026-01-01T09:00:00Z"}
    store = seeded(("rec.issuer", "ISS-GL-0001"), ("rec.sector_node", "SEC-A1a"))
    outcomes = run(pipe, [good, dict(good, valid_from="2026-03-01", valid_to="2025-12-01"),
                          dict(good, valid_from="2026-02-01", published_at="2099-01-01T00:00:00Z"),
                          dict(good, valid_from="2026-04-01", valid_to="2026-04-01")], store)
    assert reasons(outcomes) == [("accepted", None, None), ("rejected", "bad_time", "valid_to"),
                                 ("rejected", "bad_time", "known_at"), ("rejected", "bad_time", "valid_to")]
    pipe = pipeline(files, columns, "reference.risk_factors")
    factor = {"factor_id": "FAC-VALUE", "code": "VALUE", "name": "Stand-in Value Factor", "valid_from": "2026-13-01",
              "published_at": "2026-01-01T09:00:00Z"}
    [outcome] = run(pipe, [factor])
    assert outcome.status == "rejected" and outcome.reason in ("bad_time", "shape_violation")


def test_ing13_entity_resolution_by_platform_id(files, columns):
    """ING-13: an end that exists in no version is refused; one accepted earlier in the same file,
    and one written by the same line, are accepted."""
    pipe = pipeline(files, columns, "internal.mandates", "mandates")
    mandate = {"mandate_entity_id": "MND-EU-001", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001",
               "client_id": "CLI-EU-0001", "regulation_id": "REG-EU-01", "benchmark_id": "BMK-GL-0001",
               "currency": "EUR", "name": "Mandate", "objective": "Growth", "portfolio_name": "Portfolio",
               "nav_amount": "1000.00", "valid_from": "2026-01-01", "reported_at": "2026-01-01T09:00:00Z"}
    store = seeded(("rec.client", "CLI-EU-0001"), ("rec.regulation", "REG-EU-01"), ("rec.benchmark", "BMK-GL-0001"))
    outcomes = run(pipe, [mandate, dict(mandate, mandate_entity_id="MND-EU-002", client_id="CLI-EU-0404")], store)
    # line 1: rel_has_mandate_portfolio points at the portfolio the same line writes
    assert outcomes[0].status == "accepted", reasons(outcomes)
    assert reasons(outcomes)[1] == ("rejected", "unresolved_entity", "rec.client")
    # restrictions resolve the mandate accepted earlier (the database holds it now); a sector
    # link resolves a restriction accepted earlier in the same file
    rpipe = pipeline(files, columns, "internal.mandates", "restrictions")
    restriction = {"restriction_id": "RST-EU-M001-01", "mandate_id": "M-EU-001", "mandate_entity_id": "MND-EU-001",
                   "restriction_text": "No investments in Stand-in Industry C2b", "restriction_type": "sector_exclusion",
                   "limit_pct": None, "valid_from": "2026-01-01", "reported_at": "2026-01-01T09:00:00Z"}
    assert reasons(run(rpipe, [restriction], store)) == [("accepted", None, None)]


def test_ing13_an_end_accepted_earlier_in_the_same_file(files, columns):
    """Two links of one file: the first fails while the customer is unknown; once a line before
    it is accepted (here: the store), it resolves. Both ends are checked (src_resolve)."""
    pipe = pipeline(files, columns, "alternative.supply_chain", "supplier_links")
    link = {"supplier_id": "ISS-GL-0003", "customer_id": "ISS-GL-0042", "revenue_share_pct": "35.0",
            "valid_from": "2026-01-01", "published_at": "2026-01-01T09:00:00Z"}
    store = seeded(("rec.issuer", "ISS-GL-0003"))
    assert reasons(run(pipe, [link], store)) == [("rejected", "unresolved_entity", "rec.issuer")]
    store = seeded(("rec.issuer", "ISS-GL-0042"))
    assert reasons(run(pipeline(files, columns, "alternative.supply_chain", "supplier_links"), [link], store)) == [
        ("rejected", "unresolved_entity", "rec.issuer")]
    # sector nodes of one file: a restriction's sector link resolves a node written by an earlier line
    nodes = pipeline(files, columns, "reference.sector_classification", "sector_nodes")
    node = {"sector_id": "SEC-A", "code": "A", "name": "Stand-in Sector A", "hierarchy_level": 1,
            "valid_from": "2025-01-01", "published_at": "2025-01-01T09:00:00Z"}
    outcomes = run(nodes, [node, dict(node, sector_id="SEC-B", code="B", name="Stand-in Sector B")])
    assert [o.status for o in outcomes] == ["accepted", "accepted"], reasons(outcomes)


def test_ing14_duplicates(files, columns):
    """Contract case 14: same key and content -> duplicate, not a rejection; same key, other content
    -> conflicting_duplicate."""
    store = world()
    pipe = pipeline(files, columns, "internal.holdings")
    assert run(pipe, [HOLDING], store)[0].status == "accepted"
    again = pipeline(files, columns, "internal.holdings")
    assert reasons(run(again, [HOLDING, ], store)) == [("duplicate", None, None)]
    other = pipeline(files, columns, "internal.holdings")
    assert reasons(run(other, [holding(weight_pct="3.2")], store)) == [
        ("rejected", "conflicting_duplicate", "rec.holding")]


def test_ing10_restatement_is_a_new_row(files, columns):
    """ING-10: 4.0 then 4.2 with a later known_at: both kept."""
    store = seeded(("rec.portfolio", "PRT-FND-GL-0001"), ("rec.instrument", "INS-GL-0003"))
    row = {"holding_id": "HLD-PRT-FND-GL-0001-INS-GL-0003", "portfolio_id": "PRT-FND-GL-0001",
           "instrument_id": "INS-GL-0003", "quantity": 100000, "weight_pct": "4.0", "valid_from": "2026-06-30",
           "reported_at": "2026-06-30T18:00:00Z"}
    later = dict(row, weight_pct="4.2", reported_at="2026-07-15T09:00:00Z")
    outcomes = run(pipeline(files, columns, "reference.fund_holdings"), [row, later], store)
    assert [o.status for o in outcomes] == ["accepted", "accepted"]
    assert [r["weight_pct"] for r in store.rows["rec.holding"]] == [decimal.Decimal("4.0"), decimal.Decimal("4.2")]


def test_ing10_test_hook_lets_an_unregistered_wall_through_to_the_database(files, columns):
    """The hook of ING-10 (the database must then refuse the row)."""
    pipe = pipeline(files, columns, "internal.holdings", wall_stage=False)
    [outcome] = run(pipe, [holding(mandate_id="M-EU-999")], world())
    assert outcome.status == "accepted" and outcome.writes[0].values["walls"] == ["M-EU-999"]


def test_a_relation_with_an_empty_end_writes_no_link(files, columns):
    """generated-layout.md 3.3 (the demo's contract requires the column; the rule is shown without it)."""
    pipe = pipeline(files, columns, "internal.mandates", "mandates", checks=[])
    mandate = {"mandate_entity_id": "MND-EU-001", "mandate_id": "M-EU-001", "portfolio_id": "PRT-EU-M001",
               "client_id": "CLI-EU-0001", "regulation_id": None, "benchmark_id": "BMK-GL-0001",
               "currency": "EUR", "name": "Mandate", "objective": "Growth", "portfolio_name": "Portfolio",
               "nav_amount": "1000.00", "valid_from": "2026-01-01", "reported_at": "2026-01-01T09:00:00Z"}
    store = seeded(("rec.client", "CLI-EU-0001"), ("rec.benchmark", "BMK-GL-0001"))
    [outcome] = run(pipe, [mandate], store)
    assert outcome.status == "accepted", reasons([outcome])
    assert "rec.rel_subject_to" not in [w.table for w in outcome.writes]


def test_a_series_row(files, columns):
    pipe = pipeline(files, columns, "market.eod_prices")
    row = {"instrument_id": "INS-GL-0001", "price_date": "2026-12-18", "close": "48.20", "currency": "EUR",
           "published_at": "2026-12-18T18:00:00Z"}
    [outcome] = run(pipe, [row], seeded(("rec.instrument", "INS-GL-0001")))
    assert outcome.status == "accepted", reasons([outcome])
    values = outcome.writes[0].values
    assert values["series_id"] == "EOD-INS-GL-0001" and values["subject_class"] == "Instrument"
    assert values["ts"] == datetime.datetime(2026, 12, 18, tzinfo=datetime.timezone.utc)
    assert values["walls"] == [] and values["residency"] == "GLOBAL" and values["unit"] == "EUR"


def test_a_product_without_availability_dates_is_known_at_the_batch_start(files, columns):
    """Contract case 23: internal.engagements."""
    from conftest import NOW

    pipe = pipeline(files, columns, "internal.engagements", "esg_topics")
    topic = {"topic_id": "EST-XA", "code": "XA", "hierarchy_level": 1, "name": "Topic", "valid_from": "2026-01-01"}
    [outcome] = run(pipe, [topic])
    assert outcome.status == "accepted", reasons([outcome])
    assert outcome.writes[0].values["known_at"] == NOW


def test_score_checks_never_reject(files, columns):
    """The planted quality case (demo-world.md 7.6): a date in 2099 fails not_future but is accepted."""
    pipe = pipeline(files, columns, "alternative.esg_scores")
    row = {"assessment_id": "ESG-GL-0058", "issuer_id": "ISS-GL-0058", "assessed_on": "2099-12-31",
           "environment_score": "50", "social_score": "50", "governance_score": "50", "total_score": "50",
           "valid_from": "2099-12-31", "published_at": "2026-12-18T18:00:00Z"}
    [outcome] = run(pipe, [row], seeded(("rec.issuer", "ISS-GL-0058")))
    assert outcome.status == "accepted", reasons([outcome])
    assert outcome.score_ok is False
