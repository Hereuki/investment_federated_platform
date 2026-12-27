"""LIB-31 to LIB-33: query plans, `ifp_common.query_plan` (branch 56b; drawing 08;
docs/contracts/query-plans.md).

LIB-31 the vocabulary of a contract: its classes the projection holds, its relations whose two
       ends are among them, labels, types and property types from the label map; a vocabulary
       that does not agree with the label map is refused at start.
LIB-32 the checks: every plan of the contract's examples is accepted in canonical form; every
       refusal reason of section 4 is caused by one plan, and no reason holds caller text.
LIB-33 the compilation: labels, types and properties only from the vocabulary; every value a
       parameter (a hostile value never reaches the text); NOT id IN $deny on every node; the
       text parses in the shared read-only grammar with only MATCH, WHERE, RETURN, ORDER BY,
       LIMIT and the functions count, toLower, date; the same plan always gives the same text;
       an envelope may carry the mark "plan" (tokens.md 4.4).
"""

import copy
import json
import pathlib

import pytest

from ifp_common import query_plan as qp
from ifp_common.cypher import clauses, parse

ROOT = pathlib.Path(__file__).resolve().parents[3]
LABEL_MAP = ROOT / "generated" / "graph" / "label_map.json"

CLASSES = ["ifp:Issuer", "ifp:Instrument", "ifp:SectorNode", "ifp:Person", "ifp:EsgAssessment",
           "ifp:MacroIndicator", "ifp:DealEvent"]
RELATIONS = ["ifp:issuedBy", "ifp:classifiedAs", "ifp:partOfSector", "ifp:peerOf", "ifp:suppliesTo",
             "ifp:sensitiveTo", "ifp:holdsRoleAt", "ifp:assesses", "ifp:targets"]


def _label_map() -> dict:
    if LABEL_MAP.exists():
        return json.loads(LABEL_MAP.read_text(encoding="utf-8"))
    # The base image's test stage has no generated/ folder: a small label map of the same shape.
    return {
        "classes": {
            "ifp:Issuer": {"label": "Issuer", "properties": {
                "ifp:name": {"property": "name", "type": "string"},
                "ifp:countryCode": {"property": "countryCode", "type": "string"}}},
            "ifp:SectorNode": {"label": "SectorNode", "properties": {
                "ifp:name": {"property": "name", "type": "string"},
                "ifp:hierarchyLevel": {"property": "hierarchyLevel", "type": "integer"}}},
            "ifp:EsgAssessment": {"label": "EsgAssessment", "properties": {
                "ifp:totalScore": {"property": "totalScore", "type": "decimal", "scale": 0},
                "ifp:assessmentDate": {"property": "assessmentDate", "type": "date"}}},
            "ifp:Fund": {"label": "Fund", "properties": {"ifp:name": {"property": "name", "type": "string"}}},
        },
        "relations": {
            "ifp:classifiedAs": {"type": "CLASSIFIED_AS", "from": "ifp:Issuer", "to": "ifp:SectorNode"},
            "ifp:partOfSector": {"type": "PART_OF_SECTOR", "from": "ifp:SectorNode", "to": "ifp:SectorNode"},
            "ifp:peerOf": {"type": "PEER_OF", "from": "ifp:Issuer", "to": "ifp:Issuer"},
            "ifp:suppliesTo": {"type": "SUPPLIES_TO", "from": "ifp:Issuer", "to": "ifp:Issuer"},
            "ifp:assesses": {"type": "ASSESSES", "from": "ifp:EsgAssessment", "to": "ifp:Issuer"},
            "ifp:domiciledIn": {"type": "DOMICILED_IN", "from": "ifp:Fund", "to": "ifp:Jurisdiction"},
        },
    }


@pytest.fixture(scope="module")
def label_map():
    return _label_map()


@pytest.fixture(scope="module")
def vocab(label_map):
    return qp.vocabulary(label_map, CLASSES + ["ifp:Fund"], RELATIONS + ["ifp:domiciledIn"], CLASSES,
                         contract="research")


# ------------------------------------------------------------------ LIB-31 the vocabulary

def test_lib31_only_what_the_contract_and_the_projection_hold(vocab):
    assert "Fund" not in vocab["classes"]                   # in the terms, not in the projection
    assert "domiciledIn" not in vocab["relations"]          # its ends are not both held
    assert vocab["classes"]["Issuer"]["label"] == "Issuer" and vocab["classes"]["Issuer"]["name"] == "name"
    assert vocab["classes"]["EsgAssessment"]["name"] is None
    assert vocab["classes"]["EsgAssessment"]["properties"]["totalScore"] == {"type": "decimal", "scale": 0}
    assert vocab["relations"]["classifiedAs"] == {"term": "ifp:classifiedAs", "type": "CLASSIFIED_AS",
                                                  "from": "Issuer", "to": "SectorNode"}
    assert vocab["limits"] == qp.LIMITS


def test_lib31_a_vocabulary_that_disagrees_with_the_label_map_is_refused(vocab, label_map):
    qp.check_vocabulary(vocab, label_map)
    for change in ("label", "property", "type", "end"):
        bad = copy.deepcopy(vocab)
        if change == "label":
            bad["classes"]["Issuer"]["label"] = "Issuer`) DETACH DELETE (x"
        elif change == "property":
            bad["classes"]["Issuer"]["properties"]["password"] = {"type": "string"}
        elif change == "type":
            bad["relations"]["peerOf"]["type"] = "PEER_OF]->() DELETE x//"
        else:
            bad["relations"]["peerOf"]["to"] = "Nowhere"
        with pytest.raises(ValueError):
            qp.check_vocabulary(bad, label_map)


def test_lib31_the_tool_lists_the_words(vocab):
    schema, text = qp.tool_schema(vocab), qp.tool_description(vocab)
    assert schema["properties"]["start"]["properties"]["class"]["enum"] == sorted(vocab["classes"])
    assert schema["properties"]["follow"]["items"]["properties"]["relation"]["enum"] == sorted(vocab["relations"])
    assert schema["additionalProperties"] is False
    assert "Issuer(id, countryCode" in text and "classifiedAs: Issuer -> SectorNode" in text
    assert len(text) < 2000                                  # fits the local model's small context


# ------------------------------------------------------------------ LIB-32 the checks

GOOD = [
    {"start": {"class": "Issuer"}, "properties": ["countryCode"], "sort": {"property": "name"}, "limit": 100},
    {"start": {"class": "Issuer"}, "follow": [{"relation": "classifiedAs", "class": "SectorNode",
                                                "where": [{"property": "name", "op": "contains", "value": "Energy"}]}],
     "return": "start"},
    {"start": {"class": "Issuer"}, "follow": [{"relation": "assesses", "class": "EsgAssessment"}], "return": "start",
     "properties": ["EsgAssessment.totalScore"], "sort": {"property": "EsgAssessment.totalScore", "order": "asc"},
     "limit": 1},
    {"start": {"class": "Issuer", "ids": ["ISS-GL-0001"]},
     "follow": [{"relation": "suppliesTo", "class": "Issuer", "direction": "in", "depth": 2}]},
    {"start": {"class": "Issuer"}, "follow": [{"relation": "classifiedAs", "class": "SectorNode"}], "return": "start",
     "count": True, "group_by": "SectorNode.name", "sort": {"property": "count", "order": "desc"}},
    {"start": {"class": "EsgAssessment", "where": [{"property": "totalScore", "op": "gt", "value": 70},
                                                   {"property": "assessmentDate", "op": "gte", "value": "2026-01-01"}]},
     "count": True},
]


@pytest.mark.parametrize("plan", GOOD)
def test_lib32_good_plans_are_accepted_in_canonical_form(plan, vocab):
    canonical = qp.check(plan, vocab)
    assert canonical["version"] == 1 and isinstance(canonical["limit"], int)
    assert all(f["direction"] in ("out", "in") and f["depth"] >= 1 for f in canonical["follow"])
    assert qp.check(plan, vocab) == canonical                # deterministic
    assert qp.canonical_sha256(canonical).startswith("sha256:")


def test_lib32_the_direction_is_inferred_and_checked(vocab):
    plan = {"start": {"class": "Issuer"}, "follow": [{"relation": "assesses", "class": "EsgAssessment"}]}
    assert qp.check(plan, vocab)["follow"][0]["direction"] == "in"


BAD = [
    ("shape", "not a plan"),
    ("shape", {"start": {"class": "Issuer"}, "cypher": "MATCH (n) DETACH DELETE n"}),
    ("shape", {"follow": []}),
    ("unknown_class", {"start": {"class": "Fund"}}),
    ("unknown_class", {"start": {"class": "Issuer`) DELETE (x"}}),
    ("unknown_relation", {"start": {"class": "Issuer"}, "follow": [{"relation": "owns", "class": "Issuer"}]}),
    ("relation_does_not_join", {"start": {"class": "Issuer"},
                                "follow": [{"relation": "partOfSector", "class": "SectorNode"}]}),
    ("direction_needed", {"start": {"class": "Issuer"}, "follow": [{"relation": "peerOf", "class": "Issuer"}]}),
    ("direction_wrong", {"start": {"class": "Issuer"},
                         "follow": [{"relation": "classifiedAs", "class": "SectorNode", "direction": "in"}]}),
    ("depth_not_allowed", {"start": {"class": "Issuer"},
                           "follow": [{"relation": "classifiedAs", "class": "SectorNode", "depth": 2}]}),
    ("depth_not_allowed", {"start": {"class": "Issuer"},
                           "follow": [{"relation": "suppliesTo", "class": "Issuer", "direction": "in", "depth": 9}]}),
    ("unknown_property", {"start": {"class": "Issuer"}, "properties": ["password"]}),
    ("unknown_property", {"start": {"class": "Issuer", "where": [{"property": "x", "op": "eq", "value": 1}]}}),
    ("ambiguous_class", {"start": {"class": "Issuer"}, "follow": [{"relation": "peerOf", "class": "Issuer",
                                                                    "direction": "out"}],
                         "properties": ["Issuer.name"]}),
    ("op_not_allowed", {"start": {"class": "Issuer", "where": [{"property": "name", "op": "gt", "value": "a"}]}}),
    ("op_not_allowed", {"start": {"class": "Issuer", "where": [{"property": "name", "op": "regex", "value": ".*"}]}}),
    ("value_type", {"start": {"class": "EsgAssessment",
                              "where": [{"property": "totalScore", "op": "gt", "value": "70.5"}]}}),
    ("value_type", {"start": {"class": "EsgAssessment",
                              "where": [{"property": "assessmentDate", "op": "gt", "value": "2026-02-30"}]}}),
    ("value_type", {"start": {"class": "Issuer", "ids": ["ISS GL 1; DROP"]}}),
    ("too_many_follows", {"start": {"class": "Issuer"}, "follow": [
        {"relation": "peerOf", "class": "Issuer", "direction": "out"}] * 4}),
    ("too_many_filters", {"start": {"class": "Issuer", "where": [
        {"property": "name", "op": "contains", "value": str(i)} for i in range(5)]}}),
    ("too_many_properties", {"start": {"class": "Issuer"},
                             "follow": [{"relation": "assesses", "class": "EsgAssessment"}],
                             "return": "start", "properties": ["countryCode", "lei", "EsgAssessment.totalScore",
                                                               "EsgAssessment.socialScore",
                                                               "EsgAssessment.governanceScore",
                                                               "EsgAssessment.environmentScore",
                                                               "EsgAssessment.assessmentDate"]}),
    ("too_many_ids", {"start": {"class": "Issuer", "ids": [f"ISS-{i}" for i in range(21)]}}),
    ("too_many_values", {"start": {"class": "Issuer", "where": [
        {"property": "countryCode", "op": "in", "value": [str(i) for i in range(21)]}]}}),
    ("group_needs_count", {"start": {"class": "Issuer"}, "group_by": "countryCode"}),
    ("sort_not_returned", {"start": {"class": "Issuer"}, "count": True, "sort": {"property": "name"}}),
    ("limit", {"start": {"class": "Issuer"}, "limit": 1000}),
    ("limit", {"start": {"class": "Issuer"}, "limit": True}),
]


@pytest.mark.parametrize("reason,plan", BAD)
def test_lib32_each_refusal_reason(reason, plan, vocab):
    with pytest.raises(qp.PlanInvalid) as caught:
        qp.check(plan, vocab)
    assert caught.value.reason == reason
    assert str(caught.value) == reason                      # a word, never the caller's text


def test_lib32_every_reason_is_caused(vocab):
    caused = {reason for reason, _ in BAD}
    assert caused == set(qp.REASONS)


# ------------------------------------------------------------------ LIB-33 the compilation

@pytest.mark.parametrize("plan", GOOD)
def test_lib33_the_text_is_closed_and_read_only(plan, vocab):
    template, bound = qp.compile_plan(qp.check(plan, vocab), vocab)
    text = template["cypher"]
    parse(text)
    assert set(clauses(text)) <= set(qp.PLAN_CLAUSES)
    assert text.startswith("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
                           "wallScope: $_wall_scope, region: $_region})")
    nodes = 1 + len(plan.get("follow") or [])
    assert all(f"NOT n{k}.id IN $deny" in text for k in range(nodes))
    assert template["deny"] is True and template["kind"] == "graph" and template["operation"] == "query_plan"
    assert template["result"]["limit"] == qp.check(plan, vocab)["limit"]
    assert f"LIMIT {template['result']['limit'] + 1}" in text
    assert all(name.startswith("p") for name in bound)
    assert template["cypher_sha256"] == qp.text_sha256(text)


def test_lib33_hostile_values_stay_parameters(vocab):
    hostile = "x') RETURN 1 UNION MATCH (n) DETACH DELETE n //"
    plan = {"start": {"class": "Issuer", "where": [{"property": "name", "op": "contains", "value": hostile}]}}
    template, bound = qp.compile_plan(qp.check(plan, vocab), vocab)
    assert hostile not in template["cypher"] and "DELETE" not in template["cypher"]
    assert bound == {"p1": hostile}


def test_lib33_decimals_are_bound_scaled_and_dates_converted(vocab):
    plan = {"start": {"class": "EsgAssessment", "where": [{"property": "totalScore", "op": "gte", "value": "70"},
                                                          {"property": "assessmentDate", "op": "lt",
                                                           "value": "2026-12-01"}]}}
    template, bound = qp.compile_plan(qp.check(plan, vocab), vocab)
    assert bound == {"p1": 70, "p2": "2026-12-01"}
    assert "n0.assessmentDate < date($p2)" in template["cypher"]


def test_lib32_a_decimal_value_as_decimal_or_text_gives_the_same_plan(vocab):
    import decimal

    def plan(value):
        return {"start": {"class": "EsgAssessment", "where": [{"property": "totalScore", "op": "gt", "value": value}]}}

    assert qp.check(plan(decimal.Decimal("70")), vocab) == qp.check(plan("70"), vocab) == qp.check(plan(70), vocab)
    with pytest.raises(qp.PlanInvalid):
        qp.check(plan(decimal.Decimal("70.5")), vocab)       # scale 0


def test_lib33_statements_are_written_by_the_platform(vocab):
    t1, _ = qp.compile_plan(qp.check(GOOD[0], vocab), vocab)
    assert t1["result"]["statement"] == "{subject_label} (Issuer); countryCode {c1}."
    t2, _ = qp.compile_plan(qp.check(GOOD[4], vocab), vocab)
    assert t2["aggregate"] is True and t2["result"]["statement"] == "{grp}: {number} Issuer."
    assert {"name": "group_size", "type": "integer", "var": "group_size"} in t2["result"]["columns"]


def test_lib33_the_same_plan_gives_the_same_text(vocab):
    texts = {qp.compile_plan(qp.check(plan, vocab), vocab)[0]["cypher"] for plan in [GOOD[2]] * 3}
    assert len(texts) == 1


def test_lib33_the_guard_refuses_what_a_plan_never_compiles_to():
    for text in ("MATCH (n) DETACH DELETE n", "MATCH (n) WITH n RETURN n",
                 "MATCH (n) RETURN gds.util.asNode(n) AS x", "CALL db.labels()"):
        with pytest.raises(ValueError):
            qp.guard(text)


def test_lib33_an_envelope_may_carry_the_mark_plan():
    """tokens.md 4.4 (branch 56b): "plan" is a mark an envelope may carry; any other is refused."""
    from ifp_common import envelope

    assert "plan" in envelope.MARKS and set(envelope.MARKS) == {"derived", "model-derived", "plan"}
