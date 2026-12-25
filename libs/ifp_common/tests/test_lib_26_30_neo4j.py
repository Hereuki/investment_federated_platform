"""The shared library's part of drawing 07 (branch 45):

    LIB-26  decimals.to_scaled / from_scaled: scaled integers, exact at the scale, int64 range
    LIB-27  templates.cypher_parameters: the bound values on a Neo4j slot, the same encoders
    LIB-28  envelope kinds traversal and algorithm
    LIB-29  caps: one source, generated/policy/data.json
    LIB-30  the slot session audience during its rename (ontop-slot and graph-slot)

The ids continue docs/test-plans/shared-library.md (LIB-25 is the last there); branch 41 writes
them into the plan.
"""

import decimal
import json

import pytest

from conftest import KeyVolume, session_claims  # noqa: F401 - fixtures of conftest
from ifp_common import caps, decimals, templates
from ifp_common.envelope import KINDS
from ifp_common.errors import IfpError
from ifp_common.session import SLOT_SESSION_AUDIENCES, sign_session_token, verify_session_token


@pytest.fixture
def issuer(session_volume, be):
    """This process is session-service of the EU cell."""
    be(session_volume, "session-service")
    return session_volume


# ------------------------------------------------------------------ LIB-26 scaled integers


@pytest.mark.parametrize("value,scale,scaled", [
    ("4.5", 1, 45),          # ifp:weightPct 4.5, scale 1 (drawing 07)
    ("4.50", 1, 45),         # trailing zeros are exact
    ("-0.05", 2, -5),
    ("0", 2, 0),
    ("37.40", 2, 3740),
    (5, 2, 500),
    (decimal.Decimal("1E+3"), 1, 10000),
    ("710001.11", 2, 71000111),
])
def test_lib_26_to_scaled_and_back(value, scale, scaled):
    assert decimals.to_scaled(value, scale) == scaled
    assert decimals.from_scaled(scaled, scale) == decimals.fixed(value, scale)


@pytest.mark.parametrize("scaled,scale,text", [(45, 1, "4.5"), (-5, 2, "-0.05"), (0, 2, "0.00"), (-0, 0, "0"),
                                               (3740, 2, "37.40"), (1, 8, "0.00000001")])
def test_lib_26_from_scaled_writes_exactly_the_scale(scaled, scale, text):
    assert decimals.from_scaled(scaled, scale) == text


def test_lib_26_a_value_with_more_decimals_than_its_scale_is_refused():
    # a parameter 4.55 compared with a property of scale 1 would change the comparison if rounded
    with pytest.raises(ValueError):
        decimals.to_scaled("4.55", 1)


@pytest.mark.parametrize("bad", [4.5, True])
def test_lib_26_a_float_or_bool_is_refused(bad):
    with pytest.raises(TypeError):
        decimals.to_scaled(bad, 1)
    with pytest.raises(TypeError):
        decimals.from_scaled(bad, 1)


def test_lib_26_from_scaled_takes_whole_numbers_only():
    for bad in ("45", decimal.Decimal("45"), None):
        with pytest.raises(TypeError):
            decimals.from_scaled(bad, 1)


def test_lib_26_the_int64_range_and_the_scale():
    assert decimals.to_scaled("92233720368547758.07", 2) == 2 ** 63 - 1
    with pytest.raises(ValueError):
        decimals.to_scaled("92233720368547758.08", 2)
    with pytest.raises(ValueError):
        decimals.from_scaled(2 ** 63, 0)
    for scale in (-1, 19, True, "2"):
        with pytest.raises(ValueError):
            decimals.to_scaled("1", scale)
    for bad in ("abc", "", "NaN", "Infinity"):
        with pytest.raises(ValueError):
            decimals.to_scaled(bad, 2)


# ------------------------------------------------------------------ LIB-27 Cypher parameters

TEMPLATE = {
    "parameters": [
        {"name": "fund", "encoder": "entity", "class": "fund"},
        {"name": "min_weight", "encoder": "decimal", "scale": 1, "required": False},
        {"name": "depth", "encoder": "integer", "minimum": 1, "maximum": 3, "required": False},
        {"name": "status", "encoder": "enum", "values": ["active", "closed"], "required": False},
        {"name": "since", "encoder": "date", "required": False},
        {"name": "flag", "encoder": "boolean", "required": False},
    ],
    "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"],
}
PLATFORM = {"_build_id": "b_" + "1" * 32, "_projection": "research", "_wall_scope": "eu-public", "_region": "EU"}


def test_lib_27_the_bound_values_of_a_neo4j_slot():
    bound = templates.cypher_parameters(TEMPLATE, {"fund": "FND-EU-001", "min_weight": "4.5", "depth": 3,
                                                   "status": "active", "since": "2026-12-18", "flag": True}, PLATFORM)
    assert bound == {"fund": "FND-EU-001", "min_weight": 45, "depth": 3, "status": "active", "since": "2026-12-18",
                     "flag": True, **PLATFORM}
    # an optional parameter that is not given is not bound
    assert set(templates.cypher_parameters(TEMPLATE, {"fund": "FND-EU-001"}, PLATFORM)) == {"fund", *PLATFORM}


@pytest.mark.parametrize("name,value", [
    ("fund", "FND EU 001"), ("fund", 'x"}) MATCH (n) DETACH DELETE n //'), ("min_weight", "4.55"),
    ("min_weight", 4.5), ("depth", 4), ("depth", "3"), ("status", "deleted"), ("since", "2026-02-30"),
    ("flag", "true"),
])
def test_lib_27_a_value_any_encoder_refuses_is_refused(name, value):
    parameters = {"fund": "FND-EU-001", name: value}
    with pytest.raises(ValueError):
        templates.cypher_parameters(TEMPLATE, parameters, PLATFORM)


def test_lib_27_unknown_missing_and_reserved_names():
    with pytest.raises(ValueError):
        templates.cypher_parameters(TEMPLATE, {"fund": "FND-EU-001", "deny": ["X"]}, PLATFORM)
    with pytest.raises(ValueError):
        templates.cypher_parameters(TEMPLATE, {}, PLATFORM)
    reserved = dict(TEMPLATE, parameters=[{"name": "deny", "encoder": "string"}])
    with pytest.raises(ValueError):
        templates.cypher_parameters(reserved, {"deny": "x"}, PLATFORM)
    with pytest.raises(ValueError):
        templates.cypher_parameters(TEMPLATE, {"fund": "FND-EU-001"}, dict(PLATFORM, _build_id=""))
    no_scale = dict(TEMPLATE, parameters=[{"name": "w", "encoder": "decimal"}])
    with pytest.raises(ValueError):
        templates.cypher_parameters(no_scale, {"w": "4.5"}, PLATFORM)


# ------------------------------------------------------------------ LIB-28 envelope kinds


def test_lib_28_the_envelope_kinds_of_drawing_07():
    assert {"traversal", "algorithm"} <= set(KINDS)
    assert set(KINDS) >= {"graph", "search", "series", "live", "catalog", "aggregate"}


# ------------------------------------------------------------------ LIB-29 caps


def test_lib_29_caps_from_the_policy_data(tmp_path):
    path = tmp_path / "data.json"
    path.write_text(json.dumps({"ifp": {"caps": {"local_facts_per_envelope": 12, "operation_budget_seconds": 20}}}))
    assert caps.load_caps(["local_facts_per_envelope"], str(path)) == {"local_facts_per_envelope": 12}
    assert caps.caps_from_policy_data({"caps": {"a": 1}}, ["a"]) == {"a": 1}  # without the top key


@pytest.mark.parametrize("content", [
    {"ifp": {"caps": {}}}, {"ifp": {"caps": {"local_facts_per_envelope": 0}}},
    {"ifp": {"caps": {"local_facts_per_envelope": True}}}, {"ifp": {"caps": {"local_facts_per_envelope": "12"}}},
    {"ifp": {}}, [],
])
def test_lib_29_a_missing_or_wrong_cap_stops_the_start(tmp_path, content):
    path = tmp_path / "data.json"
    path.write_text(json.dumps(content))
    with pytest.raises(caps.CapsProblem) as problem:
        caps.load_caps(["local_facts_per_envelope"], str(path))
    assert "local_facts_per_envelope" in str(problem.value) or "no caps" in str(problem.value)


def test_lib_29_a_missing_or_broken_file(tmp_path):
    with pytest.raises(caps.CapsProblem):
        caps.load_caps(["a"], str(tmp_path / "absent.json"))
    (tmp_path / "broken.json").write_text("{")
    with pytest.raises(caps.CapsProblem):
        caps.load_caps(["a"], str(tmp_path / "broken.json"))


# ------------------------------------------------------------------ LIB-30 the slot session audience


def test_lib_30_a_slot_accepts_either_session_audience_during_the_rename(issuer, scopes, frozen_now):
    keyset = issuer.keyset()
    assert SLOT_SESSION_AUDIENCES == ("ontop-slot", "graph-slot")
    for audiences in (["query-api", "ontop-slot"], ["query-api", "graph-slot"], ["graph-slot", "ontop-slot"]):
        token = sign_session_token(session_claims(aud=audiences), scopes=scopes)
        assert verify_session_token(token, SLOT_SESSION_AUDIENCES, keyset, cell="eu").sid
    token = sign_session_token(session_claims(aud=["query-api", "llm-gateway"]), scopes=scopes)
    with pytest.raises(IfpError) as refused:
        verify_session_token(token, SLOT_SESSION_AUDIENCES, keyset, cell="eu")
    assert refused.value.code == "session_wrong_audience"
    # one name still means exactly that name; an empty or broken list accepts nothing
    graph_only = sign_session_token(session_claims(aud=["graph-slot"]), scopes=scopes)
    with pytest.raises(IfpError):
        verify_session_token(graph_only, "ontop-slot", keyset, cell="eu")
    for broken in ((), ("",), [], None):
        with pytest.raises(IfpError):
            verify_session_token(graph_only, broken, keyset, cell="eu")
