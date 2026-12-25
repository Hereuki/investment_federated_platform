"""L1 of the parity harness (tests/parity/parity.py): PAR-01 to PAR-04 of tests/parity/TESTPLAN.md.

The harness must find every difference that "no tolerance" forbids and nothing else: a decimal
written differently, another order, a fact more or less, another provenance; communities are
compared as partitions; the expected answers of the test questions are those of the builder's
test form (generated/questions/<agent>.tests.json). The stack run of every contract is done on
integration/phase-h (expected to fail until then: it needs the Neo4j slots of 42 and 44 and the
Cypher templates of 43 and the switch branches); query-api's L1 runs this harness on a fixture
Cypher version of the slice template (services/query-api/tests/test_neo4j.py, case 1).
"""

from __future__ import annotations

import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import parity  # noqa: E402

TEST_DATA = os.environ.get("PARITY_TEST_DATA", "/opt/test-data")


def fact(number, values, statement="s", subject=None, provenance=None):
    return {"fact_id": f"env_{'a' * 32}:{number}", "statement": statement,
            "subject": subject or {"class": "ifp:FactorExposure", "id": f"FEX-{number}", "label": "x"},
            "values": values,
            "provenance": provenance or {"data_product": "derived.factor_exposures", "owner": "risk-data",
                                         "valid_from": "2026-12-18", "valid_to": None,
                                         "known_at": "2026-12-18T18:00:00Z", "quality_score": "1.000",
                                         "freshness_ok": True, "synthetic": True},
            "live": False, "marks": []}


def envelope(facts, **body):
    out = {"completion": None, "engine": {"name": "ontop", "version": "5.5.0", "gds": None, "slot": "ontop-slot-03",
                                          "seed": None},
           "envelope_id": "env_" + "a" * 32, "kind": "graph", "issued_at": "2026-12-25T10:00:00Z",
           "audit_ref": "evt_" + "b" * 32, "session_id": "ses_" + "c" * 32, "run_id": None,
           "operation": {"contract": "risk", "name": "portfolio_factor_exposures", "template_version": "1.0.0",
                         "surface": "rest"},
           "build": {"build_id": "b_" + "1" * 32}, "time_pair": {"mode": "latest"},
           "versions": {"contract": "1", "mapping": "sha256:" + "a" * 64},
           "withheld": {"items_outside_view": 117, "standing_restriction_notice": False}, "truncated": False,
           "origin": None, "facts": facts}
    out.update(body)
    return {"body": out, "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope", "value": "x"}}


ONTOP = envelope([fact(1, {"factor": "FAC-VALUE", "exposure_value": "0.42"}),
                  fact(2, {"factor": "FAC-MOMENTUM", "exposure_value": "-0.31"})])


def neo4j_copy():
    other = copy.deepcopy(ONTOP)
    other["body"]["envelope_id"] = "env_" + "d" * 32
    other["body"]["issued_at"] = "2026-12-25T10:00:01Z"
    other["body"]["audit_ref"] = "evt_" + "e" * 32
    other["body"]["engine"] = {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-03",
                               "seed": 42}
    other["body"]["versions"] = dict(other["body"]["versions"], mapping="sha256:" + "f" * 64)
    other["sig"]["value"] = "y"
    for item in other["body"]["facts"]:
        item["fact_id"] = item["fact_id"].replace("a" * 32, "d" * 32)
    return other


def test_par_01_two_answers_that_differ_only_in_the_fields_not_compared_are_equal():
    """envelope_id, issued_at, audit_ref, the fact ids' prefix, engine, versions.mapping."""
    assert parity.compare_envelopes(ONTOP, neo4j_copy()) == []


@pytest.mark.parametrize("change,expected", [
    (lambda b: b["facts"][0]["values"].update(exposure_value="0.420"), "fact 1: values.exposure_value"),
    (lambda b: b["facts"].reverse(), "fact 1: values.exposure_value"),                 # ORDER BY counts
    (lambda b: b["facts"].pop(), "fact_count: 2 against 1"),
    (lambda b: b["facts"][1]["provenance"].update(known_at="2026-12-18T18:00:01Z"), "fact 2: provenance.known_at"),
    (lambda b: b["facts"][1]["provenance"].update(walls=["M-EU-001"]), "fact 2: provenance.walls missing on one engine"),
    (lambda b: b["facts"][1].update(marks=["derived"]), "fact 2: marks"),
    (lambda b: b.update(completion={"state": "complete", "reason": None, "steps_reached": 1}), "envelope: completion"),
    (lambda b: b["versions"].update(contract="2"), "envelope: versions"),
    (lambda b: b["facts"][0].update(statement="t"), "fact 1: statement"),
    (lambda b: b["facts"][0]["subject"].update(id="FEX-9"), "fact 1: subject"),
    (lambda b: b.update(truncated=True), "envelope: truncated"),
    (lambda b: b["withheld"].update(items_outside_view=116), "envelope: withheld"),
    (lambda b: b["build"].update(manifest_ref="sha256:" + "9" * 64), "envelope: build"),
    (lambda b: b["operation"].update(template_version="1.0.1"), "envelope: operation"),
    (lambda b: b["facts"][0]["values"].update(exposure_value=0.42), "fact 1: values.exposure_value"),
])
def test_par_01_every_difference_no_tolerance_forbids_is_found(change, expected):
    other = neo4j_copy()
    change(other["body"])
    differences = parity.compare_envelopes(ONTOP, other)
    assert expected in differences


def test_par_01_a_difference_names_the_fact_and_field_never_a_value():
    other = neo4j_copy()
    other["body"]["facts"][0]["values"]["exposure_value"] = "SECRET-0.99"
    text = json.dumps(parity.compare_envelopes(ONTOP, other))
    assert "SECRET" not in text and "0.42" not in text


def test_par_02_communities_are_compared_as_partitions():
    a = [{"values": {"issuer": "ISS-1", "community": "ISS-1"}}, {"values": {"issuer": "ISS-2", "community": "ISS-1"}},
         {"values": {"issuer": "ISS-3", "community": "ISS-3"}}]
    relabelled = [{"values": {"issuer": "ISS-3", "community": "7"}}, {"values": {"issuer": "ISS-2", "community": "4"}},
                  {"values": {"issuer": "ISS-1", "community": "4"}}]
    assert parity.same_partition(a, relabelled, "issuer", "community") == []
    moved = [{"values": {"issuer": "ISS-1", "community": "A"}}, {"values": {"issuer": "ISS-2", "community": "B"}},
             {"values": {"issuer": "ISS-3", "community": "B"}}]
    assert parity.same_partition(a, moved, "issuer", "community") == ["partition: other groups"]
    merged = [{"values": {"issuer": i, "community": "A"}} for i in ("ISS-1", "ISS-2", "ISS-3")]
    assert parity.same_partition(a, merged, "issuer", "community") == ["partition: 2 against 1 communities"]


def _risk_q1():
    form = json.load(open(os.path.join(TEST_DATA, "questions", "risk.tests.json"), encoding="utf-8"))
    entry = next(q for q in form["questions"] if q["id"] == "risk-q1")
    template = json.load(open(os.path.join(TEST_DATA, "templates", "risk", "portfolio_factor_exposures.json"),
                              encoding="utf-8"))
    from ifp_common.questions import fill_cell

    return fill_cell(entry, "eu"), template


@pytest.mark.parametrize("scaled,scale", [(0, 0), (7, 0), (45, 1), (-5, 1), (3740, 2), (-12, 2), (1, 8),
                                          (-(2 ** 63), 2), (2 ** 63 - 1, 8)])
def test_par_03_decimal_restoration_gives_the_text_of_fixed(scaled, scale):
    import decimal

    from ifp_common.decimals import fixed, from_scaled, to_scaled

    restored = fixed(from_scaled(scaled, scale), scale)
    assert restored == fixed(decimal.Decimal(scaled).scaleb(-scale), scale)
    assert to_scaled(restored, scale) == scaled


def test_par_03_outside_the_int64_range_is_refused():
    from ifp_common.decimals import from_scaled, to_scaled

    with pytest.raises(ValueError):
        from_scaled(2 ** 63, 0)
    with pytest.raises(ValueError):
        to_scaled("92233720368547758.08", 2)


def test_par_04_the_harness_refuses_two_envelopes_of_different_builds(tmp_path, capsys):
    other = neo4j_copy()
    other["body"]["build"] = {"build_id": "b_" + "2" * 32}
    with pytest.raises(parity.DifferentBuilds):
        parity.compare_envelopes(ONTOP, other)
    first, second = tmp_path / "ontop.json", tmp_path / "neo4j.json"
    first.write_text(json.dumps(ONTOP))
    second.write_text(json.dumps(other))
    assert parity.main([str(first), str(second)]) == 1
    assert "refused" in capsys.readouterr().out
    second.write_text(json.dumps(neo4j_copy()))
    assert parity.main([str(first), str(second)]) == 0


def test_both_engines_against_the_sql_computed_expected_answer():
    """risk-q1 of the builder's test form: the eight exposures of PRT-EU-M001."""
    entry, template = _risk_q1()
    exposures = [("FAC-VALUE", "0.42"), ("FAC-MOMENTUM", "-0.31"), ("FAC-SIZE", "0.18"), ("FAC-GROWTH", "0.09"),
                 ("FAC-QUALITY", "0.07"), ("FAC-LOWVOL", "-0.05"), ("FAC-CARRY", "0.03"), ("FAC-TERM", "-0.02")]
    facts = [fact(n, {"portfolio": "PRT-EU-M001", "factor": f, "exposure_value": v})
             for n, (f, v) in enumerate(exposures, start=1)]
    answer = envelope(facts)
    assert parity.compare_with_expected(answer, entry, template) == []
    wrong = copy.deepcopy(answer)
    wrong["body"]["facts"][0]["values"]["exposure_value"] = "0.41"
    assert parity.compare_with_expected(wrong, entry, template) == ["fact 1: no row"]


def test_run_contract_reports_per_operation():
    entry, template = _risk_q1()
    calls = []

    def ask(engine, operation, parameters):
        calls.append((engine, operation, parameters))
        return ONTOP if engine == "ontop" else neo4j_copy()

    cases = [parity.Case("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}, template),
             parity.Case("issuer_communities", {"algorithm": "wcc"}, template, both_engines=False)]
    report = parity.run_contract("risk", cases, ask)
    assert report.equal and report.lines() == ["risk/issuer_communities #2: equal",
                                               "risk/portfolio_factor_exposures #1: equal"]
    assert [c[0] for c in calls] == ["neo4j", "ontop", "neo4j"]   # an algorithm runs on Neo4j only

    def ask_wrong(engine, operation, parameters):
        other = neo4j_copy()
        other["body"]["facts"][1]["values"]["exposure_value"] = "-0.310"
        return ONTOP if engine == "ontop" else other

    report = parity.run_contract("risk", cases[:1], ask_wrong)
    assert not report.equal and "fact 2: values.exposure_value" in report.lines()[0]


@pytest.mark.xfail(strict=True, reason="expected to fail until integration/phase-h: the stack run needs the Neo4j "
                                       "slots (42, 44), the Cypher templates (43 and the switch branches)")
def test_the_stack_run_of_every_contract():
    stack = os.environ.get("PARITY_STACK")
    assert stack, "PARITY_STACK names the two query API instances of one cell (integration/phase-h)"
