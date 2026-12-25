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
    # risk-q1-m002-other without `routing` (since branch 25 every Risk entry routes, so the use
    # is taken away here): its question then matches no entry, and no id of it is guessed.
    import dataclasses

    entries = [dict(entry, use=["publish_test"]) if entry["id"] == "risk-q1-m002-other" else entry
               for entry in risk.questions]
    team = dataclasses.replace(risk, questions=entries)
    chosen, _ = choose(team, "What are the largest factor exposures of mandate M-EU-001?", scope="m002")
    assert ("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}) not in chosen
    chosen, _ = choose(risk, "What are the largest factor exposures of mandate M-EU-001?", scope="m002")
    assert chosen == [("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"})]  # with `routing`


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


# Branch 25: routing entries that name a platform operation (generated-layout.md 4.5 allows them
# for `routing`; only `publish_test` is limited to templates). The other four team layers have them.


@pytest.mark.parametrize("agent,surface", [("research", "mcp"), ("client", "rest"), ("trading", "rest"),
                                           ("ops", "mcp")])
def test_every_team_layer_loads_with_its_platform_operation_entries(tmp_path, agent, surface):
    from app.team import load_team

    team = load_team(agent, surface, team_layer(str(tmp_path), agent))
    assert team.agent == agent and team.surface == surface


def test_a_platform_operation_entry_is_chosen_by_the_same_question_only(tmp_path):
    from app.team import load_team

    trading = load_team("trading", "rest", team_layer(str(tmp_path), "trading"))
    chosen, _ = choose(trading, "What is the latest price of Northwind Energy SE?")
    assert chosen == [("latest_value", {"series": "TICK-INS-GL-0001"})]
    chosen, _ = choose(trading, "Where is Northwind Energy SE listed and what was its last close?")
    assert chosen == [("instrument_listing", {"instrument": "INS-GL-0001"}),
                      ("series_at", {"series": "EOD-INS-GL-0001", "limit": 1})]
    # By shared words a platform operation's entry is never scored: no KeyError, no choice of it.
    chosen, _ = choose(trading, "What is the latest price of instrument INS-GL-0001 today?")
    assert all(operation not in ("latest_value", "series_at") for operation, _ in chosen)


def test_a_routing_entry_naming_an_operation_outside_the_contract_is_still_refused(tmp_path):
    import json

    from app.team import TeamProblem, load_team

    folder = team_layer(str(tmp_path), "trading")
    path = f"{folder}/generated/questions/trading.json"
    form = json.load(open(path, encoding="utf-8"))
    form["questions"][0]["expect"]["operation"] = "catalog_lookup"  # not a platform operation of trading
    json.dump(form, open(path, "w", encoding="utf-8"))
    with pytest.raises(TeamProblem):
        load_team("trading", "rest", folder)


# ---------------------------------------------------------------- branch 39: time fixed (layout 4.5)


def _with_fixed_entry(risk):
    """The slice question with a second entry for an earlier date that names another operation."""
    import dataclasses

    [slice_entry] = [e for e in risk.questions if e["id"] == "risk-slice"]
    fixed = dict(slice_entry, id="risk-slice-fixed", time="fixed", use=["routing"],
                 expect={"operation": "portfolio_overview", "parameters": {"portfolio": "PRT-{CELL}-M001"}})
    return dataclasses.replace(risk, questions=[*risk.questions, fixed])


def test_a_fixed_time_pair_takes_the_entry_written_for_it(risk):
    from app.plan import choose as choose_

    team = _with_fixed_entry(risk)
    plan = choose_(team, SLICE_QUESTION, cell="eu", scope="m001", cross_region=False, limit=4, time_mode="fixed")
    assert [(c.operation, c.parameters, c.reason) for c in plan.choices] == [
        ("portfolio_overview", {"portfolio": "PRT-EU-M001"}, "same_question")]


def test_the_latest_time_pair_never_takes_an_entry_for_an_earlier_date(risk):
    from app.plan import choose as choose_

    team = _with_fixed_entry(risk)
    for kwargs in ({"time_mode": "latest"}, {}):  # the default is latest
        plan = choose_(team, SLICE_QUESTION, cell="eu", scope="m001", cross_region=False, limit=4, **kwargs)
        assert [(c.operation, c.parameters) for c in plan.choices] == [
            ("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


def test_a_fixed_time_pair_without_an_entry_for_it_takes_the_latest_entries(risk):
    """No entry of the question is written for an earlier date: all of them are taken, as before."""
    from app.plan import choose as choose_

    plan = choose_(risk, SLICE_QUESTION, cell="eu", scope="m001", cross_region=False, limit=4, time_mode="fixed")
    assert [(c.operation, c.parameters) for c in plan.choices] == [
        ("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


# ---------------------------------------------------------------- branch 39: plain variants (plan item C)


def test_plain_variants_are_the_same_word():
    from app.plan import forms, shared

    assert forms("issuers") == {"issuers", "issuer"} and forms("classes") == {"classes", "classe", "class"}
    assert forms("its") == {"its"} and forms("class") == {"class"} and forms("gross") == {"gross"}
    assert shared({"issuers", "database"}, {"issuer", "profile"}) == 1
    assert shared({"issuer"}, {"issuers"}) == 1 and shared({"funds"}, {"fund"}) == 1
    assert shared({"issue"}, {"issuer"}) == 0  # a different word is not a variant


def test_a_plural_in_the_question_meets_a_singular_in_a_routing_entry(risk):
    """The words of a question are matched with their plain variants: "exposures" and "exposure"
    are one word, so a reworded question still finds its operation by shared words."""
    chosen, _ = choose(risk, "Largest factor exposure of mandate PRT-EU-M001 portfolios")
    assert ("portfolio_factor_exposures", {"portfolio": "PRT-EU-M001"}) in chosen


def test_the_closing_mark_of_a_sentence_does_not_make_another_question(risk):
    from app.plan import normalise

    assert normalise("Count all funds") == normalise("count all funds ?") == normalise("COUNT  all funds.")
    assert normalise("Is it?") != normalise("Is it so?")
    chosen, plan = choose(risk, "which factor exposures moved most this week in mandate m-eu-001")
    assert chosen == [("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]
    assert [c.reason for c in plan.choices] == ["same_question"]
