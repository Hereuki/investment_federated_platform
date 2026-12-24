"""WEB-11: "change" on the agent chip. The turn is answered by the chosen agent if policy allows,
otherwise the person reads one plain refusal.

The chip lists the agents of the person's job role that have a view in the chosen context
(GET /api/v1/contexts). rob.risk (risk-analyst: Risk agent, Research agent) has the Risk agent in
"Mandate M-EU-001 (EU)" and the Research agent in "Public (EU)". An agent the screen does not
offer, sent anyway (the request rewritten on its way out, as a hand-made request would be), is
refused by the platform.
"""

import json
import re

import pytest

PERSON = "rob.risk"


def _first_suggestion(portal):
    return next(q for q in portal.suggestions() if "other cell" not in q)


@pytest.mark.web("WEB-11")
def test_web_11_a_chosen_agent_answers(signed_in):
    portal = signed_in(PERSON, "eu").portal
    for context, agent in (("Mandate M-EU-001 (EU)", "Risk agent"), ("Public (EU)", "Research agent")):
        portal.pick_context(context)
        names = portal.agent_names()
        assert agent in names, f"{context}: the chip offers {names}"
        outcome = portal.ask(_first_suggestion(portal), agent_label=agent, context_label=context)
        assert outcome.answered, f"{context} with the {agent}: {outcome}"
        assert portal.title().startswith(f"{agent} - {context} - "), portal.title()
        assert portal.markers() > 0


@pytest.mark.web("WEB-11")
def test_web_11_an_agent_policy_does_not_allow_is_refused_in_one_sentence(signed_in):
    window = signed_in(PERSON, "eu")
    portal = window.portal
    context = "Mandate M-EU-001 (EU)"
    portal.pick_context(context)
    assert "Research agent" not in portal.agent_names(), "the screen does not offer it here"
    question = _first_suggestion(portal)
    sent = []

    def other_agent(route):
        if route.request.method != "POST":
            return route.continue_()
        body = {**route.request.post_data_json, "agent": "research"}
        sent.append(body)
        return route.continue_(post_data=json.dumps(body))

    portal.page.route("**/api/v1/turns", other_agent)
    try:
        outcome = portal.ask(question, context_label=context)
    finally:
        portal.page.unroute("**/api/v1/turns")
    assert sent and sent[-1]["agent"] == "research"
    assert not outcome.answered, "the Research agent has no view of M-EU-001"
    assert outcome.code in {"policy_denied", "no_agent_for_context", "not_entitled"}, str(outcome)
    assert outcome.sentence and re.fullmatch(r"[A-Z][^\n]+\.", outcome.sentence.strip()), outcome.sentence
    assert portal.page.locator(".answer-text").count() == 0, "no answer is drawn"
