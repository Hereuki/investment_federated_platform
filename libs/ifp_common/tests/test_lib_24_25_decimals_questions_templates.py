"""LIB-24 (decimals.fixed), LIB-25 (questions.matches), and templates.encode.

docs/test-plans/shared-library.md; tokens.md, 8.11 and 8.12; generated-layout.md, 4.4 and 4.5.
"""

import decimal

import pytest

from ifp_common import decimals, questions, templates

# ------------------------------------------------------------------ LIB-24 decimals.fixed


@pytest.mark.parametrize("value,scale,expected", [
    ("4.50", 1, "4.5"),
    ("37.40000000000000000000", 2, "37.40"),
    ("0.125", 2, "0.13"),
    ("-0.125", 2, "-0.13"),
    ("-0.001", 2, "0.00"),
    ("5", 0, "5"),
    (5, 2, "5.00"),
    (decimal.Decimal("1E+3"), 1, "1000.0"),
    ("710001.11", 2, "710001.11"),
    ("0.005", 2, "0.01"),
    ("-0", 0, "0"),
])
def test_lib_24_fixed(value, scale, expected):
    assert decimals.fixed(value, scale) == expected


def test_lib_24_a_float_is_refused():
    with pytest.raises(TypeError):
        decimals.fixed(4.5, 1)
    with pytest.raises(TypeError):
        decimals.fixed(True, 0)


@pytest.mark.parametrize("value", ["abc", "", "NaN", "Infinity"])
def test_lib_24_not_a_number_is_refused(value):
    with pytest.raises(ValueError):
        decimals.fixed(value, 2)


# ------------------------------------------------------------------ LIB-25 questions.matches

TEMPLATE = {
    "result": {"columns": [
        {"name": "fund", "var": "fund", "type": "entity"},
        {"name": "weight_pct", "var": "weight_pct", "type": "decimal", "scale": 1},
        {"name": "measured_at", "var": "measured_at", "type": "dateTime"},
        {"name": "objective", "var": "objective", "type": "string"},
        {"name": "count", "var": "count", "type": "integer"},
    ]},
}


def binding(kind, value):
    return {"type": kind, "value": value}


ROW = {
    "fund": binding("uri", "https://ifp.example/id/fund/FND-GL-0001"),
    "weight_pct": binding("literal", "4.50"),
    "measured_at": binding("literal", "2026-12-18T06:00:00+00:00"),
    "objective": binding("literal", "Growth. WALLMARK-MEU001-K7Q2 kept."),
    "count": binding("literal", "3"),
    "_prov_source": binding("literal", "reference.fund_holdings"),
    "_prov_valid_from": binding("literal", "2026-09-30"),
    "_prov_known_at": binding("literal", "2026-09-30T18:00:00+00:00"),
}


def entry(**expect):
    return {"id": "t-1", "expect": expect}


def test_lib_25_a_matching_row_passes():
    fact = {"values": {"fund": "FND-GL-0001", "weight_pct": "4.5", "measured_at": "2026-12-18T06:00:00Z",
                       "count": 3},
            "contains": {"objective": "WALLMARK-MEU001-K7Q2"},
            "provenance": {"data_product": "reference.fund_holdings", "valid_from": "2026-09-30",
                           "known_at": "2026-09-30T18:00:00Z"}}
    assert questions.matches(entry(facts=[fact], fact_count=1), [ROW], TEMPLATE) == []


@pytest.mark.parametrize("fact", [
    {"values": {"fund": "FND-GL-0002"}},
    {"values": {"weight_pct": "4.6"}},
    {"values": {"measured_at": "2026-12-18T06:00:01Z"}},
    {"values": {"count": 4}},
    {"contains": {"objective": "WALLMARK-MEU002"}},
    {"provenance": {"valid_from": "2026-09-29"}},
    {"provenance": {"data_product": "internal.holdings"}},
])
def test_lib_25_each_wrong_value_gives_one_failure_without_a_value(fact):
    failures = questions.matches(entry(facts=[fact]), [ROW], TEMPLATE)
    assert failures == ["fact 1: no row"]
    text = " ".join(failures)
    for value in ("FND", "4.6", "WALLMARK", "2026", "internal"):
        assert value not in text


def test_lib_25_fact_count_and_must_not_contain():
    failures = questions.matches(entry(facts=[], fact_count=2, must_not_contain=["nothing", "WALLMARK-MEU001-"]),
                                 [ROW], TEMPLATE)
    assert failures == ["fact_count", "must_not_contain 2"]


def test_lib_25_no_rows_and_count_zero_passes():
    assert questions.matches(entry(facts=[], fact_count=0, must_not_contain=["X"]), [], TEMPLATE) == []


def test_holds_here_and_fill_cell():
    item = {"cells": ["eu"], "scopes": ["m001"], "expect": {"parameters": {"p": "PRT-{CELL}-M001"}, "x": "{cell}"}}
    assert questions.holds_here(item, "eu", "m001")
    assert not questions.holds_here(item, "us", "m001")
    assert not questions.holds_here(item, "eu", "m002")
    assert questions.holds_here({"scopes": ["m001"]}, "us", "m001")  # no cells: both cells
    filled = questions.fill_cell(item, "eu")
    assert filled["expect"] == {"parameters": {"p": "PRT-EU-M001"}, "x": "eu"}


# ------------------------------------------------------------------ templates.encode


@pytest.mark.parametrize("encoder,value", [
    ("integer", 3), ("decimal", "4.5"), ("date", "2026-06-30"), ("dateTime", "2026-07-15T23:59:59Z"),
    ("boolean", True), ("string", 'say "hi"\t\\'),
])
def test_encoders_accept_and_return_the_value(encoder, value):
    """An encoder checks the value and gives it back unchanged: nothing is written into a text."""
    assert templates.encode({"name": "p", "encoder": encoder}, value) == value


def test_entity_and_enum_encoders():
    assert templates.encode({"name": "f", "encoder": "entity", "class": "fund"}, "FND-GL-0001") == "FND-GL-0001"
    for value in ("FND> } DROP", "x" * 65):
        with pytest.raises(ValueError):
            templates.encode({"name": "f", "encoder": "entity", "class": "fund"}, value)
    enum = {"name": "s", "encoder": "enum", "values": ["open", "closed"]}
    assert templates.encode(enum, "open") == "open"
    with pytest.raises(ValueError):
        templates.encode(enum, "pending")


@pytest.mark.parametrize("encoder,value", [
    ("integer", "3"), ("integer", True), ("decimal", 4.5), ("decimal", "1e3"), ("date", "2026-02-30"),
    ("dateTime", "2026-07-15T23:59:59+01:00"), ("boolean", "true"), ("string", "a\x01b"), ("string", "a\nb"),
])
def test_encoders_refuse(encoder, value):
    with pytest.raises(ValueError):
        templates.encode({"name": "p", "encoder": encoder}, value)
