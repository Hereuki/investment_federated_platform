"""L1 of the local model's check runner: the rules that grade the real model's answers (LLC-03,
LLC-04, LLC-06) and the requests it sends, without a model. The figures themselves are measured
in L3 (checks/l3.sh) and L4 (checks/stack_check.sh)."""

from __future__ import annotations

import json
import sys

sys.path.insert(0, "/opt/llc")

import llc_check  # noqa: E402
from llc_check import figures, grade, statement_of, statements_for, risk_questions, thinking_signs  # noqa: E402


def chat(content, reasoning=None):
    message = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    return {"choices": [{"message": message, "finish_reason": "stop"}]}


# ------------------------------------------------------------------ LLC-04: figures and citations


def test_figures_are_normalised_and_references_are_not_figures():
    assert figures("Momentum changed by -0.12 [F1], from -0.19 to -0.31 [F2]; size +0.08, 0.10.") == {
        "-0.12", "-0.19", "-0.31", "0.08", "0.1"}
    assert figures("Portfolio PRT-EU-M001, factor FAC-VALUE, on 2026-12-18.") == set()
    assert figures("It fell by \u22120.12.") == {"-0.12"}


def test_grade_passes_an_answer_whose_figures_are_in_the_facts():
    statements = ["The exposure changed by -0.12 over the week, from -0.19 to -0.31.",
                  "The exposure changed by 0.08 over the week, from 0.10 to 0.18."]
    good = grade("Momentum moved most, by -0.12 to -0.31 [F1]; Size rose by 0.08 [F2].", "Which moved?", statements)
    assert good == {"passed": True, "invented": [], "unknown_refs": [], "citations": 2}
    assert grade("Momentum fell by 0.12 [F1].", "q", statements)["passed"]  # the size of a change


def test_grade_refuses_an_invented_figure_an_unknown_reference_and_no_citation():
    statements = ["The exposure changed by -0.12 over the week, from -0.19 to -0.31."]
    assert grade("Momentum moved by -0.15 [F1].", "q", statements)["invented"] == ["-0.15"]
    assert grade("Momentum moved by -0.12 [F3].", "q", statements)["unknown_refs"] == [3]
    assert not grade("Momentum moved by -0.12.", "q", statements)["passed"]
    assert not grade(None, "q", statements)["passed"]


def test_grade_without_facts_wants_nothing_found_and_no_figure():
    assert grade("Nothing was found in this view.", "q", [])["passed"]
    assert not grade("The exposure is 0.42.", "q", [])["passed"]
    assert not grade("Nothing was found [F1].", "q", [])["passed"]


def test_a_figure_of_the_question_may_be_repeated():
    assert grade("Nothing was found for M-EU-001 in 2026.", "What about 2026?", [])["passed"]


# ------------------------------------------------------------------ LLC-06: signs of thinking


def test_thinking_signs():
    assert thinking_signs(chat("Momentum moved most [F1].")) == []
    assert thinking_signs(chat("x", reasoning="hmm")) == ["reasoning_content"]
    assert "think tag" in thinking_signs(chat("<think>a</think>Momentum"))
    assert "thinking-style start" in thinking_signs(chat("Okay, the user said they want the exposures."))
    assert "'the user ...'" in thinking_signs(chat("Here: the user asks for exposures."))
    assert thinking_signs({}) == ["no message"]


# ------------------------------------------------------------------ test data and requests


def test_statements_come_from_the_template_and_the_expected_values():
    assert statement_of("The exposure of {portfolio_name} to the factor {factor_name} changed by {weekly_change}.",
                        {"portfolio": "PRT-EU-M001", "factor": "FAC-SIZE", "weekly_change": "0.08"}) == \
        "The exposure of PRT-EU-M001 to the factor FAC-SIZE changed by 0.08."
    entry = [e for e in risk_questions() if e["id"] == "risk-slice"][0]
    statements = statements_for(entry)
    assert len(statements) == 8 and "-0.12" in statements[0] and "-0.31" in statements[0]
    assert "{" not in "".join(statements) and "PRT-EU-M001" in statements[0]


def test_every_risk_publish_test_of_the_eu_cell_has_statements_for_its_facts():
    entries = [e for e in risk_questions() if "publish_test" in e["use"]]
    assert len(entries) >= 5
    for entry in entries:
        assert len(statements_for(entry)) == len(entry["expect"].get("facts") or [])
        assert "{CELL}" not in json.dumps(entry)


def test_the_guided_request_is_the_gateways_short_form():
    request = llc_check.guided_request("Q?", "factor_exposure_changes", ["S1.", "S2."])
    assert request["system"].startswith("# Risk agent") and "Answer rules of the platform" in request["system"]
    content = request["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "Q?"}
    assert json.loads(content[1]["text"]) == {"operation": "factor_exposure_changes", "more_facts_not_shown": 0,
                                              "facts": [{"ref": "F1", "statement": "S1."},
                                                        {"ref": "F2", "statement": "S2."}]}
    body = llc_check.chat_body(request)
    assert body["chat_template_kwargs"] == {"enable_thinking": False} and "tools" not in body
    assert "chat_template_kwargs" not in llc_check.chat_body(request, template_switch=False)


def test_the_short_form_shows_twelve_facts_and_counts_the_rest():
    shown = json.loads(llc_check.short_form("op", [f"S{n}." for n in range(1, 41)]))
    assert len(shown["facts"]) == 12 and shown["more_facts_not_shown"] == 28


def test_the_model_mode_request_offers_the_contracts_tools():
    body = llc_check.chat_body(llc_check.model_request("Q?"))
    names = {tool["function"]["name"] for tool in body["tools"]}
    assert "factor_exposure_changes" in names and body["tool_choice"] == "auto"


def test_an_unknown_phase_is_refused(capsys):
    assert llc_check.main(["llc_check.py", "nonsense"]) == 2
    assert "unknown phase" in capsys.readouterr().out
