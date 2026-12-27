"""WEB-32 (branch 56b; drawing 08; docs/contracts/query-plans.md): "List all the issuers" to the
Research agent, which has no approved query that lists issuers. The guided run chooses nothing;
the gateway's fallback lets the model write a query plan; the platform checks it, compiles it in
the slot supervisor and runs it; the answer cites facts marked "plan", and the Facts tab says
"Built for this question, not a reviewed query." with the plan below.

rob.risk (risk-analyst) has the Research agent in "Public (EU)". On the stub route the stub writes
the plan (the question names the class Issuer); on the local model the model writes it.
"""

import pytest

PERSON = "rob.risk"
CONTEXT = "Public (EU)"
NOTICE = "Built for this question, not a reviewed query."


@pytest.mark.web("WEB-32")
def test_web_32_list_all_the_issuers_is_answered_from_a_query_plan(signed_in):
    portal = signed_in(PERSON, "eu").portal
    portal.pick_context(CONTEXT)
    outcome = portal.ask("List all the issuers", agent_label="Research agent", context_label=CONTEXT)
    assert outcome.answered, str(outcome)
    assert portal.markers() > 0, "the answer cites facts"
    panel = portal.tab("Facts")
    panel.get_by_text(NOTICE).wait_for()
    assert panel.locator("details.plan").count() >= 1, "the plan is shown"
    statements = panel.locator("table.facts tbody tr").all_text_contents()
    assert any("(Issuer)" in text for text in statements), statements[:3]
    assert panel.locator("table.facts tbody tr .mark", has_text="plan").count() > 0
