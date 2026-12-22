"""Unit cases of the agents mode at demo depth: encoders, fill, decimals, facts, restrictions.
The route and its barriers run in compose.test.yaml (itest/test_slice.py)."""

import json
from decimal import Decimal

import pytest

from ifp_common.errors import IfpError

from app import shaping

TEMPLATE = json.load(open("/app/generated/templates/risk/factor_exposure_changes.json", encoding="utf-8"))
PROBE = json.load(open("/app/generated/templates/_platform/identity_probe.json", encoding="utf-8"))
PLATFORM = shaping.platform_values("b_" + "1" * 32, "risk", "eu-m001", "EU")
ID = "https://ifp.example/id/"


@pytest.mark.parametrize("value,scale,written", [
    ("4.50", 1, "4.5"), ("-0.120000", 2, "-0.12"), ("0.000", 2, "0.00"), ("-0.001", 2, "0.00"),
    ("0.125", 2, "0.13"), ("-0.125", 2, "-0.13"), ("37.40000000000000000000", 2, "37.40"), ("5", 2, "5.00"),
    (Decimal("0.0900"), 3, "0.090"),
])
def test_decimals_have_the_fixed_scale(value, scale, written):
    assert shaping.fixed(value, scale) == written


def test_a_float_is_never_written():
    with pytest.raises(TypeError):
        shaping.fixed(0.12, 2)


def test_a_datetime_is_written_in_utc_with_z():
    assert shaping.utc_timestamp("2026-12-18T06:00:00+00:00") == "2026-12-18T06:00:00Z"
    assert shaping.utc_timestamp("2026-12-18T07:00:00.000+01:00") == "2026-12-18T06:00:00Z"


def test_the_slice_template_is_filled_with_typed_values_only():
    encoded = shaping.encode_parameters(TEMPLATE, {"portfolio": "PRT-EU-M001"})
    query = shaping.fill(TEMPLATE, encoded, PLATFORM)
    assert "{{" not in query
    assert f"<{ID}portfolio/PRT-EU-M001> a ifp:Portfolio" in query
    assert 'ifp:buildWallScope "eu-m001"' in query and 'ifp:buildRegion "EU"' in query
    assert query.endswith("LIMIT 101")
    assert "{{" not in shaping.fill(PROBE, {}, PLATFORM)


@pytest.mark.parametrize("body", [
    {}, None, [], {"portfolio": None}, {"portfolio": 7}, {"portfolio": Decimal("1.5")},
    {"portfolio": "PRT-EU-M001", "wall_scope": "eu-m002"}, {"portfolio": "PRT-EU-M001", "region": "US"},
    {"portfolio": "PRT-EU-M001> } ; ?x ?y ?z"}, {"portfolio": 'PRT"EU'}, {"portfolio": "PRT EU"},
    {"portfolio": "PRT-EU-M001\nSELECT"}, {"portfolio": "x" * 65},
])
def test_a_refused_value_builds_no_query(body):
    with pytest.raises(IfpError) as refused:
        shaping.encode_parameters(TEMPLATE, body)
    assert (refused.value.status, refused.value.code) == (422, "validation_failed")


@pytest.mark.parametrize("encoder,value,text", [
    ("string", 'a "b"\tc\\', '"a \\"b\\"\\tc\\\\"'), ("integer", 3, '"3"^^xsd:integer'),
    ("decimal", "-0.12", '"-0.12"^^xsd:decimal'), ("date", "2026-12-18", '"2026-12-18"^^xsd:date'),
    ("boolean", True, "true"),
])
def test_the_other_encoders(encoder, value, text):
    assert shaping.encode({"name": "p", "encoder": encoder}, value) == text


def _row(factor, name, now, before, change):
    lit = lambda v, t="decimal": {"type": "literal", "datatype": f"http://www.w3.org/2001/XMLSchema#{t}", "value": v}
    return {
        "exposure": {"type": "uri", "value": f"{ID}factor_exposure/FEX-PRT-EU-M001-{factor}"},
        "portfolio": {"type": "uri", "value": f"{ID}portfolio/PRT-EU-M001"},
        "portfolio_name": {"type": "literal", "value": "Mandate M-EU-001 portfolio"},
        "factor": {"type": "uri", "value": f"{ID}risk_factor/{factor}"},
        "factor_name": {"type": "literal", "value": name},
        "exposure_value": lit(now), "previous_value": lit(before), "weekly_change": lit(change),
        "_prov_source": {"type": "literal", "value": "derived.factor_exposures"},
        "_prov_valid_from": lit("2026-12-18", "date"),
        "_prov_known_at": lit("2026-12-18T06:00:00+00:00", "dateTime"),
    }


STAMPS = {"derived.factor_exposures": {"owner": "risk-data", "quality_score": "1.000", "freshness_ok": True,
                                       "synthetic": True}}
ROWS = [_row("FAC-MOMENTUM", "Stand-in Momentum Factor", "-0.31000000", "-0.19000000", "-0.12000000"),
        _row("FAC-TERM", "Stand-in Term Factor", "-0.02", "-0.02", "0.00000000")]


def test_facts_follow_the_template_in_the_order_of_the_rows():
    facts, truncated = shaping.shape_facts(TEMPLATE, ROWS, "env_" + "a" * 32, STAMPS, True)
    assert truncated is False and [f["fact_id"] for f in facts] == ["env_" + "a" * 32 + ":1", "env_" + "a" * 32 + ":2"]
    first = facts[0]
    assert first["values"] == {"portfolio": "PRT-EU-M001", "factor": "FAC-MOMENTUM",
                               "factor_name": "Stand-in Momentum Factor", "exposure_value": "-0.31",
                               "previous_value": "-0.19", "weekly_change": "-0.12"}
    assert first["statement"] == ("The exposure of Mandate M-EU-001 portfolio to the factor Stand-in Momentum Factor "
                                  "changed by -0.12 over the week, from -0.19 to -0.31.")
    assert first["subject"] == {"class": "ifp:FactorExposure", "id": "FEX-PRT-EU-M001-FAC-MOMENTUM",
                                "label": "Mandate M-EU-001 portfolio / Stand-in Momentum Factor"}
    assert first["provenance"] == {"data_product": "derived.factor_exposures", "owner": "risk-data",
                                   "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T06:00:00Z",
                                   "quality_score": "1.000", "freshness_ok": True, "synthetic": True}
    assert first["live"] is False and facts[1]["values"]["weekly_change"] == "0.00"


def test_rows_beyond_the_limit_set_truncated():
    template = {**TEMPLATE, "result": {**TEMPLATE["result"], "limit": 1}}
    facts, truncated = shaping.shape_facts(template, ROWS, "env_" + "a" * 32, STAMPS, True)
    assert len(facts) == 1 and truncated is True


def test_a_restricted_entity_removes_its_facts_and_leaves_no_count():
    facts, _ = shaping.shape_facts(TEMPLATE, ROWS, "env_" + "a" * 32, STAMPS, True)
    kept = shaping.without_restricted(TEMPLATE, facts, [{"class": "ifp:RiskFactor", "id": "FAC-MOMENTUM"}])
    assert [f["values"]["factor"] for f in kept] == ["FAC-TERM"] and kept[0]["fact_id"].endswith(":1")


def test_the_generated_files_are_loaded():
    from app.agents import load_generated

    generated = load_generated()
    assert ("risk", "factor_exposure_changes") in generated["templates"]
    assert generated["contracts"]["risk"]["projection"] == "risk"
