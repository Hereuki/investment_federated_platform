"""`guided` mode on the Risk team layer: which operation a question gets (api/agent-runtime.md, 7)."""

from app import plan

contract = plan.load("contracts", "risk")
questions = plan.load("questions", "risk")


def choose(question, cell="eu", scope="eu-m001"):
    return plan.choose(question, questions, contract, cell, scope, 4)


def test_the_slice_question_takes_the_matched_entry_and_its_parameters():
    assert choose("Which factor exposures moved most this week in mandate M-EU-001?") == [
        ("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


def test_a_reworded_question_takes_the_portfolio_from_the_mandate_it_names():
    assert choose("Which factor exposures of mandate M-EU-001 moved most over the last week?") == [
        ("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


def test_entries_of_another_wall_scope_or_cell_are_not_used():
    entries = plan.holding_entries(questions, "eu", "eu-m001")
    assert entries and all("M-EU-002" not in e["question"] for e in entries)
    assert all(e["question"].count("M-US-") == 0 for e in entries)


def test_no_operation_without_a_portfolio():
    assert choose("Which factor exposures moved most this week?") == []


def test_the_routing_form_holds_no_expected_value():
    for entry in questions["questions"]:
        assert set(entry["expect"]) == {"operation", "parameters"}
