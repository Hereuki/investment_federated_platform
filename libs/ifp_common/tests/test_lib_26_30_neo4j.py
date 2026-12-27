"""The shared library's part of drawing 07 (branch 45):

    LIB-26  decimals.to_scaled / from_scaled: scaled integers, exact at the scale, int64 range
    LIB-27  templates.bind and templates.restore: the bound values on a Neo4j slot, the rows back
    LIB-28  envelope: kinds traversal and algorithm; completion, engine, marks (both forms valid)
    LIB-29  caps: one source, generated/policy/data.json
    LIB-30  the slot session audience graph-slot, and the window of the former name ontop-slot

The ids continue docs/test-plans/shared-library.md (LIB-25 is the last there); branch 41 writes
them into the plan (proposed ids: branch 41 added none for the library).
"""

import decimal
import json

import pytest

from conftest import KeyVolume, session_claims  # noqa: F401 - fixtures of conftest
from ifp_common import caps, decimals, templates
from ifp_common.envelope import KINDS
from ifp_common.errors import IfpError
from ifp_common.session import (FORMER_SLOT_AUDIENCE_WINDOW_SECONDS, SLOT_SESSION_AUDIENCE, SLOT_SESSION_AUDIENCES,
                                sign_session_token, slot_audience_check, verify_session_token)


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
    assert decimals.fixed(decimals.from_scaled(scaled, scale), scale) == decimals.fixed(value, scale)


@pytest.mark.parametrize("scaled,scale,text", [(45, 1, "4.5"), (-5, 2, "-0.05"), (0, 2, "0.00"), (-0, 0, "0"),
                                               (3740, 2, "37.40"), (1, 8, "0.00000001")])
def test_lib_26_from_scaled_writes_exactly_the_scale(scaled, scale, text):
    restored = decimals.from_scaled(scaled, scale)
    assert isinstance(restored, decimal.Decimal) and decimals.fixed(restored, scale) == text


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


# ------------------------------------------------------------------ LIB-27 bind and restore

TEMPLATE = {
    "parameters": [
        {"name": "fund", "encoder": "entity", "class": "fund"},
        {"name": "min_weight", "encoder": "decimal", "required": False},
        {"name": "depth", "encoder": "integer", "minimum": 1, "maximum": 3, "required": False},
        {"name": "status", "encoder": "enum", "values": ["active", "closed"], "required": False},
        {"name": "since", "encoder": "date", "required": False},
        {"name": "flag", "encoder": "boolean", "required": False},
    ],
    "cypher_parameters": [{"name": "fund", "encoder": "entity", "scale": None},
                          {"name": "min_weight", "encoder": "decimal", "scale": 1}],
    "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"],
    "result": {"columns": [{"name": "fund", "var": "fund", "type": "entity"},
                           {"name": "weight_pct", "var": "weight_pct", "type": "decimal", "scale": 1},
                           {"name": "total", "var": "total", "type": "decimal", "scale": 2},
                           {"name": "measured_at", "var": "measured_at", "type": "dateTime"}]},
}


def test_lib_27_the_bound_values_of_a_neo4j_slot():
    bound = templates.bind(TEMPLATE, {"fund": "FND-EU-001", "min_weight": "4.5", "depth": 3,
                                      "status": "active", "since": "2026-12-18", "flag": True})
    # only the declared parameters: the supervisor binds the platform values and $deny itself
    assert bound == {"fund": "FND-EU-001", "min_weight": 45, "depth": 3, "status": "active", "since": "2026-12-18",
                     "flag": True}
    assert templates.bind(TEMPLATE, {"fund": "FND-EU-001"}) == {"fund": "FND-EU-001"}
    assert templates.bind(TEMPLATE, {"fund": "F", "min_weight": "3.0"})["min_weight"] == 30


@pytest.mark.parametrize("name,value", [
    ("fund", "FND EU 001"), ("fund", 'x"}) MATCH (n) DETACH DELETE n //'), ("min_weight", "4.55"),
    ("min_weight", 4.5), ("min_weight", "922337203685477580.8"), ("depth", 4), ("depth", "3"),
    ("status", "deleted"), ("since", "2026-02-30"), ("flag", "true"),
])
def test_lib_27_a_value_any_encoder_refuses_is_refused(name, value):
    parameters = {"fund": "FND-EU-001", name: value}
    with pytest.raises(ValueError):
        templates.bind(TEMPLATE, parameters)


def test_lib_27_unknown_missing_and_reserved_names():
    with pytest.raises(ValueError):
        templates.bind(TEMPLATE, {"fund": "FND-EU-001", "deny": ["X"]})
    with pytest.raises(ValueError):
        templates.bind(TEMPLATE, {"fund": "FND-EU-001", "_build_id": "b_x"})
    with pytest.raises(ValueError):
        templates.bind(TEMPLATE, {})
    for reserved in ("deny", "_frontier"):
        with pytest.raises(ValueError):
            templates.bind(dict(TEMPLATE, parameters=[{"name": reserved, "encoder": "string"}]), {reserved: "x"})
    no_scale = {"parameters": [{"name": "w", "encoder": "decimal"}], "cypher_parameters": []}
    with pytest.raises(ValueError):
        templates.bind(no_scale, {"w": "4.5"})


def test_lib_27_restore_the_rows_of_a_slot():
    columns = ["fund", "weight_pct", "total", "measured_at", "_prov_known_at", "members"]
    rows = [["FND-EU-001", 45, 3740, "2026-12-18T18:00:00+00:00", "2026-12-18T18:00:00Z", ["A", "B"]],
            ["FND-EU-002", -12, 0, None, None, []]]
    assert templates.restore(TEMPLATE, columns, rows) == [
        {"fund": "FND-EU-001", "weight_pct": "4.5", "total": "37.40", "measured_at": "2026-12-18T18:00:00Z",
         "_prov_known_at": "2026-12-18T18:00:00Z", "members": ["A", "B"]},
        {"fund": "FND-EU-002", "weight_pct": "-1.2", "total": "0.00", "measured_at": None, "_prov_known_at": None,
         "members": []}]


@pytest.mark.parametrize("columns,rows", [
    (["weight_pct"], [["4.5"]]), (["weight_pct"], [[4.5]]), (["weight_pct"], [[True]]),
    (["fund"], [["a", "b"]]), (["fund", "fund"], [["a", "b"]]), (["fund"], [{"fund": "a"}]),
])
def test_lib_27_restore_refuses_a_value_that_went_through_another_form(columns, rows):
    with pytest.raises((ValueError, TypeError)):
        templates.restore(TEMPLATE, columns, rows)


# ------------------------------------------------------------------ LIB-28 envelope kinds


def test_lib_28_the_envelope_kinds_of_drawing_07():
    assert {"traversal", "algorithm"} <= set(KINDS)
    assert set(KINDS) >= {"graph", "search", "series", "live", "catalog", "aggregate"}


def _body(**changes):
    body = {"envelope_id": "env_" + "a" * 32, "kind": "graph", "cell": "eu", "region": "EU", "signer": "query-api",
            "issued_at": "2026-12-25T10:00:00Z", "session_id": "ses_" + "b" * 32, "run_id": None,
            "audit_ref": "evt_" + "c" * 32, "operation": {}, "build": None, "time_pair": {}, "versions": {},
            "facts": [{"fact_id": "env_" + "a" * 32 + ":1", "statement": "s", "subject": {}, "values": {},
                       "provenance": {"walls": None}, "live": False, "marks": []}],
            "withheld": {}, "truncated": False, "origin": None, "completion": None,
            "engine": {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-03", "seed": 42}}
    body.update(changes)
    return body


def test_lib_28_both_forms_of_the_body_are_valid_and_nothing_between():
    from ifp_common.envelope import _bad_shape, completion_of, engine_of, marks_of

    assert _bad_shape(_body()) is None
    old = _body()
    del old["completion"], old["engine"], old["facts"][0]["marks"]
    assert _bad_shape(old) is None                                   # stored before branch 45
    assert completion_of(old) is None and engine_of(old) is None and marks_of(old["facts"][0]) == []
    half = _body()
    del half["engine"]
    assert _bad_shape(half) is not None                              # completion without engine
    no_marks = _body()
    del no_marks["facts"][0]["marks"]
    assert _bad_shape(no_marks) is not None                          # a new body's facts carry marks
    assert _bad_shape(_body(completion="complete")) is not None
    bad_marks = _body()
    bad_marks["facts"][0]["marks"] = ["model"]
    assert _bad_shape(bad_marks) is not None
    marked = _body(kind="traversal", completion={"state": "stopped", "reason": "budget", "steps_reached": 3})
    marked["facts"][0]["marks"] = ["derived", "model-derived"]
    assert _bad_shape(marked) is None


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


def test_lib_30_a_the_verifier_takes_either_slot_audience_name_and_hands_the_old_one_to_the_window(issuer, scopes, frozen_now):
    keyset = issuer.keyset()
    assert SLOT_SESSION_AUDIENCES == ("ontop-slot", "graph-slot") and SLOT_SESSION_AUDIENCE == "graph-slot"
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


def test_lib_30_b_the_former_slot_audience_only_within_900_seconds_of_the_supervisor_start(issuer, scopes, frozen_now):
    # tokens.md 3.2: graph-slot always; ontop-slot without graph-slot only if exp <= start + 900.
    keyset = issuer.keyset()
    assert FORMER_SLOT_AUDIENCE_WINDOW_SECONDS == 900
    old = verify_session_token(sign_session_token(session_claims(aud=["query-api", "ontop-slot"]), scopes=scopes),
                               SLOT_SESSION_AUDIENCES, keyset, cell="eu")
    new = verify_session_token(sign_session_token(session_claims(aud=["query-api", "graph-slot"]), scopes=scopes),
                               SLOT_SESSION_AUDIENCES, keyset, cell="eu")
    slot_audience_check(old, old.exp - 900)          # exp = start + 900: accepted
    slot_audience_check(old, old.exp - 600)
    with pytest.raises(IfpError) as refused:
        slot_audience_check(old, old.exp - 901)      # exp = start + 901: refused
    assert (refused.value.status, refused.value.code) == (403, "session_wrong_audience")
    for start in (new.exp - 901, 0):
        slot_audience_check(new, start)              # graph-slot is never held to the window
    none = type("C", (), {"aud": ["query-api"], "exp": old.exp})()
    with pytest.raises(IfpError):
        slot_audience_check(none, old.exp)
