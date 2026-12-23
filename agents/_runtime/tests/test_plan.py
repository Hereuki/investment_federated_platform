"""`guided` mode's choice of operations (app.plan; api/agent-runtime.md, 7; ART-02, ART-03)."""

import os

import pytest

from conftest import SLICE_QUESTION, team_layer


@pytest.fixture
def risk(tmp_path):
    from app.team import load_team

    return load_team("risk", "rest", team_layer(str(tmp_path)))


def choose(team, question, *, cell="eu", scope="m001", cross_region=False, limit=4):
    from app.plan import choose as choose_

    plan = choose_(team, question, cell=cell, scope=scope, cross_region=cross_region, limit=limit)
    return [(choice.operation, choice.parameters) for choice in plan.choices], plan


def test_the_slice_question_gives_its_operation_and_portfolio(risk):
    chosen, _ = choose(risk, SLICE_QUESTION)
    assert chosen == [("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


def test_the_same_question_is_found_whatever_the_spacing_and_case(risk):
    chosen, _ = choose(risk, "  which factor exposures   moved most this week in mandate m-eu-001?  ")
    assert chosen == [("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


def test_the_same_question_in_the_us_cell_gives_the_us_portfolio(risk):
    chosen, _ = choose(risk, SLICE_QUESTION.replace("EU", "US"), cell="us")
    assert chosen == [("factor_exposure_changes", {"portfolio": "PRT-US-M001"})]


def test_an_entry_of_another_scope_is_never_matched(risk):
    chosen, _ = choose(risk, SLICE_QUESTION.replace("001", "002"))
    assert ("factor_exposure_changes", {"portfolio": "PRT-EU-M002"}) not in chosen
    assert chosen == []


def test_an_entry_of_the_other_cell_is_never_matched(risk):
    # risk-q3 exists once per cell; in the EU container the US text matches no entry.
    chosen, _ = choose(risk, "What is the value of the M-US-001 portfolio and what is it measured against?")
    assert all(params.get("portfolio") != "PRT-US-M001" for _, params in chosen)


def test_an_entry_not_for_routing_is_never_matched(risk):
    # risk-q1-m002-other has use [publish_test] only.
    chosen, _ = choose(risk, "What are the largest factor exposures of mandate M-EU-001?", scope="m002")
    assert ("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}) not in chosen


def test_shared_words_with_an_identifier_written_in_the_question(risk):
    chosen, _ = choose(risk, "Show the factor exposures of portfolio PRT-EU-M001, largest first")
    # Operations that share as many words are all taken (ties), each with the written id.
    assert ("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}) in chosen
    assert all(params == {"portfolio": "PRT-EU-M001"} for _, params in chosen)


def test_an_identifier_of_the_wrong_kind_is_not_taken(risk):
    chosen, plan = choose(risk, "Show the factor exposures of mandate M-EU-001, largest first")
    assert chosen == []
    assert ("portfolio_factor_exposures", "portfolio") in plan.lookups


def test_a_question_matching_nothing_chooses_nothing(risk):
    chosen, plan = choose(risk, "What will the weather be like in Paris tomorrow?")
    assert chosen == [] and plan.lookups == []


def test_two_identifiers_fill_two_parameters(risk):
    chosen, _ = choose(risk, "What is the weight of instrument INS-GL-0003 in fund FND-GL-0001?")
    assert chosen == [("fund_holding_weight", {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"})]


def test_cross_region_adds_the_other_form_of_a_chosen_total(risk):
    question = ("How many holdings does this mandate have in each weight band, and how does the same mandate "
                "type in the other cell compare?")
    chosen, _ = choose(risk, question, cross_region=True)
    assert chosen == [("holding_totals", {}), ("holding_totals__other_region", {})]
    chosen, _ = choose(risk, question, cross_region=False)
    assert chosen == [("holding_totals", {})]


def test_cross_region_adds_the_best_total_when_none_was_chosen(risk):
    chosen, _ = choose(risk, SLICE_QUESTION, cross_region=True)
    assert chosen == [("factor_exposure_changes", {"portfolio": "PRT-EU-M001"}), ("holding_totals", {}),
                      ("holding_totals__other_region", {})]


def test_the_limit_counts_everything(risk):
    chosen, _ = choose(risk, SLICE_QUESTION, cross_region=True, limit=2)
    assert len(chosen) == 2


def test_resolve_takes_an_identifier_from_a_search_fact(risk):
    from app.plan import choose as choose_, resolve

    question = "Show the factor exposures of the Aurora mandate portfolio"
    plan = choose_(risk, question, cell="eu", scope="m001", cross_region=False, limit=4)
    assert plan.choices == [] and plan.lookups
    envelope = {"body": {"facts": [{"subject": {"id": "PRT-EU-M001"}, "values": {"refs": "portfolio/PRT-EU-M001"}}]}}
    found = resolve(plan, risk, question, [envelope])
    found = [(c.operation, c.parameters) for c in found]
    assert ("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}) in found
    assert all(params == {"portfolio": "PRT-EU-M001"} for _, params in found)


def test_the_module_reads_no_file_and_keeps_no_state():
    import app.plan as plan

    source = open(plan.__file__, encoding="utf-8").read()
    assert "open(" not in source and "global " not in source
    assert os.path.basename(plan.__file__) == "plan.py"
