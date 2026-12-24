"""The rules that need no database (app.rules)."""

from __future__ import annotations

import datetime

import pytest

from app import rules

NONE = {"kind": "none"}
RL = {"kind": "constant", "walls": ["RL-EU-01"]}
RL_AND_M = {"kind": "constant", "walls": ["M-EU-001", "RL-EU-01"]}
MANDATE = {"kind": "column", "column": "mandate_id", "wall_key": "mandate"}
LIST = {"kind": "column", "column": "restricted_list_id", "wall_key": "restricted_list"}
ROWS = {"kind": "rows", "column": "walls"}


@pytest.mark.parametrize("rule,input_rule,allowed", [
    (NONE, NONE, True), (RL, NONE, True), (MANDATE, NONE, True), (ROWS, NONE, True),
    (NONE, RL, False), (RL, RL, True), (RL_AND_M, RL, True), ({"kind": "constant", "walls": ["M-EU-001"]}, RL, False),
    (MANDATE, RL, True), (ROWS, RL, True),
    (NONE, MANDATE, False), (RL, MANDATE, False), (MANDATE, MANDATE, True), (LIST, MANDATE, False), (ROWS, MANDATE, True),
    (NONE, ROWS, False), (RL, ROWS, False), (MANDATE, ROWS, False), (ROWS, ROWS, True),
])
def test_the_strength_classes_of_generated_layout_3_4(rule, input_rule, allowed):
    assert rules.not_weaker(rule, input_rule) is allowed


@pytest.mark.parametrize("text,expected", [
    ("2026-12-21T08:12:44Z", "2026-12-21T08:12:44Z"),
    ("2026-12-21T08:12:44.5Z", "2026-12-21T08:12:44Z"),
    ("2026-12-21T09:12:44+01:00", "2026-12-21T08:12:44Z"),
    ("2026-12-21T08:12:44.123456789Z", "2026-12-21T08:12:44Z"),
])
def test_timestamps(text, expected):
    assert rules.ts(rules.parse_ts(text)) == expected


@pytest.mark.parametrize("text", ["2026-12-21", "2026-12-21T08:12:44", "2026-13-21T08:12:44Z", 1797844500, None,
                                  "2026-12-21 08:12:44Z"])
def test_not_timestamps(text):
    assert rules.parse_ts(text) is None


def test_freshness_ok_is_false_without_a_load_and_true_up_to_the_target():
    now = datetime.datetime(2026, 12, 22, tzinfo=datetime.timezone.utc)
    assert rules.freshness_ok(60, None, now) is False
    assert rules.freshness_ok(60, now - datetime.timedelta(seconds=60), now) is True
    assert rules.freshness_ok(60, now - datetime.timedelta(seconds=61), now) is False


def test_a_page_is_in_code_point_order_whatever_order_the_store_gave():
    # The database orders by its collation (ifp:assesses before ifp:Issuer); the cursor compares
    # code points. Found on the full stack: q=issuer, limit 5 left ifp:Issuer out.
    rows = [{"term": t} for t in ("ifp:assesses", "ifp:classifiedAs", "ifp:Issuer", "ifp:DealEvent", "ifp:peerOf")]
    first = rules.page(rows, lambda row: row["term"], {"limit": "2"})
    assert [row["term"] for row in first["items"]] == ["ifp:DealEvent", "ifp:Issuer"]
    rest = rules.page(rows, lambda row: row["term"], {"limit": "5", "cursor": first["next_cursor"]})
    assert [row["term"] for row in rest["items"]] == ["ifp:assesses", "ifp:classifiedAs", "ifp:peerOf"]
    assert rest["next_cursor"] is None


def test_a_cursor_is_opaque_and_round_trips():
    for value in ("internal.holdings", ["2026-12-21T08:12:44+00:00", "x:COMPLETE"]):
        text = rules.encode_cursor(value)
        assert "=" not in text and rules.decode_cursor(text) == value


def test_the_walls_of_an_event_are_the_union_of_its_products_and_its_facet():
    event = {"inputs": ["landing:internal.holdings/a.jsonl", "build:risk/eu-m001"],
             "outputs": ["product:reference.issuers"], "extra_walls": ["RL-EU-01"]}
    walls_of = {"internal.holdings": ["M-EU-001", "M-EU-002"], "reference.issuers": []}
    assert rules.event_walls(event, walls_of, "eu") == ["M-EU-001", "M-EU-002", "RL-EU-01"]
    with pytest.raises(Exception) as unknown:
        rules.event_walls(event, {"reference.issuers": []}, "eu")
    assert unknown.value.code == "dataset_unknown"


def test_the_lineage_walk_does_not_go_through_a_hidden_product():
    products = {
        "a.x": {"product_id": "a.x", "lineage_inputs": [], "walls": []},
        "b.y": {"product_id": "b.y", "lineage_inputs": ["a.x"], "walls": ["W"]},
        "c.z": {"product_id": "c.z", "lineage_inputs": ["b.y"], "walls": []},
    }
    sees = lambda walls: not walls  # noqa: E731 - a public session
    graph = rules.lineage_graph("a.x", products, 3, sees)
    assert graph["downstream"] == []  # c.z is only reached through the hidden b.y
    everything = rules.lineage_graph("a.x", products, 3, lambda walls: True)
    assert everything["downstream"] == [{"product_id": "b.y", "depth": 1}, {"product_id": "c.z", "depth": 2}]
    shallow = rules.lineage_graph("a.x", products, 1, lambda walls: True)
    assert shallow["downstream"] == [{"product_id": "b.y", "depth": 1}]


def test_every_term_of_the_demo_glossary_fits_the_term_pattern():
    import demo

    assert all(rules.TERM.fullmatch(term["term"]) for term in demo.glossary_body()["terms"])
    assert rules.check_glossary(demo.glossary_body())


def test_every_demo_contract_is_an_odcs_document():
    import demo

    for entry in demo.catalog_list()["products"]:
        assert not rules.odcs_problem(entry["contract"]), entry["product"]
