"""The stub backend (api/llm-gateway.md, 7.1) and the citation numbering (5.2)."""

import re

from app import stub


def _body(envelope_id, statements):
    return {"operation": {"name": "factor_exposure_changes"},
            "facts": [{"fact_id": f"{envelope_id}:{n}", "statement": s} for n, s in enumerate(statements, 1)]}


def test_the_stub_writes_only_the_statements_with_their_references():
    request, refs = stub.prompt("rules", "Which factor exposures moved most?",
                                [_body("env_a", ["Momentum changed by -0.12.", "Size changed by 0.08."])], [], 12)
    text = stub.answer(request)
    assert text == "Momentum changed by -0.12. [F1] Size changed by 0.08. [F2]"
    answer = stub.renumber(text, refs)
    assert answer["text"] == "Momentum changed by -0.12. [1] Size changed by 0.08. [2]"
    assert answer["citations"] == [{"marker": 1, "fact_id": "env_a:1"}, {"marker": 2, "fact_id": "env_a:2"}]
    assert answer["unresolved_citations"] == 0


def test_the_stub_never_invents_a_number():
    request, _ = stub.prompt("rules", "What is 2 + 40?", [_body("env_b", ["Value changed by 0.05."])], [], 12)
    numbers = set(re.findall(r"-?\d+\.\d+", stub.answer(request)))
    assert numbers <= {"0.05"}


def test_nothing_found_without_facts():
    request, refs = stub.prompt("rules", "q", [], [{"error_code": "validation_failed"}], 12)
    assert stub.answer(request) == stub.NOTHING_FOUND


def test_only_the_first_facts_of_an_envelope_are_shown_and_the_rest_counted():
    request, refs = stub.prompt("rules", "q", [_body("env_c", [f"S{n}." for n in range(40)])], [], 12)
    shown = request["messages"][1]["content"]
    assert len(shown["facts"]) == 12 and shown["more_facts_not_shown"] == 28 and len(refs) == 12


def test_an_unknown_reference_is_removed_and_counted():
    answer = stub.renumber("A [F1] B [F999]", {"F1": "env_d:1"})
    assert answer["text"] == "A [1] B" and answer["unresolved_citations"] == 1
