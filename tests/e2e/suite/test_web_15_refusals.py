"""WEB-15: refusals, one plain sentence each with the reason, never a blank screen or an empty
answer.

- Not entitled: the request's context id is rewritten on its way out to one rob.risk does not
  hold (eu-rl01). Run here.
- View too stale, feed not running, not recorded: each needs a part of the healthy platform to be
  old, missing or out of reach (a view past its agent's age limit; the live price database
  stopped; the audit service out of ask-service's reach while the answer is filed). A browser
  cannot cause them, so tests/e2e/checks/web15_refusals.sh causes each on a platform nobody else
  uses, names it in WEB15_CAUSED and runs its case here, then puts the platform back (branch
  37). In any other run they are skipped with that reason.
- No model permitted cannot be caused on this build at all (the local route is always permitted
  and available; with opa stopped the turn ends policy_unavailable earlier): skipped with that
  reason. Their sentences,
  references and actions are also proven at L1 (portal/web src/screens/history.test.tsx, "the
  refusals of WEB-15", against the platform's own error bodies).
"""

import json
import os

import pytest

PERSON = "rob.risk"
CONTEXT = "Public (EU)"
NOT_HELD = "eu-rl01"


@pytest.mark.web("WEB-15")
def test_web_15_not_entitled_forced_context_id(signed_in, world):
    assert NOT_HELD not in {c.context_id for c in world.person(PERSON).contexts}
    portal = signed_in(PERSON, "eu").portal
    portal.pick_context(CONTEXT)
    question = next(q for q in portal.suggestions() if "other cell" not in q)

    def forced(route):
        if route.request.method != "POST":
            return route.continue_()
        return route.continue_(post_data=json.dumps({**route.request.post_data_json, "context_id": NOT_HELD}))

    portal.page.route("**/api/v1/turns", forced)
    outcome = portal.ask(question, retry=False)
    portal.page.unroute("**/api/v1/turns")
    assert not outcome.answered
    assert outcome.code == "not_entitled", str(outcome)
    assert outcome.sentence == "You are not entitled to work in this context.", outcome.sentence
    page = portal.page
    assert page.url == f"{portal.origin}/ask", "the question stays; no answer opens"
    assert page.get_by_role("button", name="Choose another context").count() == 1
    assert page.locator(".answer-text").count() == 0 and page.get_by_text("Evidence verified").count() == 0
    assert portal.question_box().input_value() == question


# The four refusals that need a part of the platform old, missing or stopped. A browser cannot
# cause them, so the operator does it (tests/e2e/checks/web15_refusals.sh, on a platform nobody
# else uses) and names the case in WEB15_CAUSED; then the case asks and reads the refusal. Without
# that the case is skipped with its reason (their L1 part: portal/web history.test.tsx).
CAUSED = {case for case in os.environ.get("WEB15_CAUSED", "").split(",") if case}
LIVE_QUESTION = "What is the latest price of Northwind Energy SE?"
CASES = {
    # case: (person, context, question or None for the agent's first suggestion, code, sentence, how it is caused)
    "view_too_stale": ("rob.risk", "Mandate M-EU-001 (EU)", None, "build_too_stale",
                       "The view is too old for this agent. It is rebuilt on the next refresh.",
                       "needs a view older than its agent accepts (the refresh stopped, the view's publication moved "
                       "back 8 days)"),
    "no_model_permitted": ("rob.risk", "Mandate M-EU-001 (EU)", None, "no_model_permitted",
                           "No language model is permitted for this data in this cell, or the permitted one is not "
                           "running.",
                           "cannot be caused on this build: the local route is always available (llm-gateway "
                           "available.local) and every rule of the routing table permits it; stopping opa-<cell> "
                           "gives policy_unavailable instead (measured in branch 37). The refusal itself: POL-14, "
                           "the gateway's L1 tests and history.test.tsx"),
    "feed_not_running": ("tom.trader", "Mandate M-EU-001 (EU)", LIVE_QUESTION, "live_db_unavailable",
                         "The live price feed cannot be read right now.",
                         "needs the live price database of the cell stopped (live_db_unavailable)"),
    "not_recorded": ("rob.risk", "Mandate M-EU-001 (EU)", None, "answer_not_recorded",
                     "The answer could not be recorded, so it is not shown. Ask again.",
                     "needs the audit service out of ask-service's reach while the answer is filed (ask-service "
                     "taken off <cell>-control while the model writes; answer_not_recorded)"),
}


@pytest.mark.web("WEB-15")
@pytest.mark.parametrize("case", sorted(CASES))
def test_web_15_refusals_that_need_a_stopped_part(case, signed_in):
    person, context, question, code, sentence, how = CASES[case]
    if case not in CAUSED:
        pytest.skip(f"{case}: {how}; caused only by tests/e2e/checks/web15_refusals.sh (WEB15_CAUSED), on a "
                    "platform nobody else uses; L1: history.test.tsx (WEB-15)")
    portal = signed_in(person, "eu").portal
    portal.pick_context(context)
    asked = question or next(q for q in portal.suggestions() if "other cell" not in q)
    outcome = portal.ask(asked, context_label=context, retry=False)
    assert not outcome.answered, f"{case}: {outcome}"
    assert outcome.code == code, f"{case}: {outcome}"
    assert outcome.sentence == sentence, outcome.sentence
    page = portal.page
    assert page.locator(".answer-text").count() == 0 and page.get_by_text("Evidence verified").count() == 0, \
        "a refusal, never an answer or a blank screen"
