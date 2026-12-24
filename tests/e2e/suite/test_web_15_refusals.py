"""WEB-15: refusals, one plain sentence each with the reason, never a blank screen or an empty
answer.

- Not entitled: the request's context id is rewritten on its way out to one rob.risk does not
  hold (eu-rl01). Run here.
- View too stale, no model permitted, feed not running, not recorded: each needs a part of the
  healthy platform to be old, missing or stopped (a view past its agent's age limit; no permitted
  model route - the local route is always permitted in this cell; the live price database
  stopped; the audit or record database stopped). A browser cannot cause them and the shared
  platform must not be stopped for them, so they are skipped here with that reason. Their
  sentences, references and actions are proven at L1 (portal/web src/screens/history.test.tsx,
  "the refusals of WEB-15", against the platform's own error bodies).
"""

import json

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


CANNOT_BE_CAUSED = {
    "view_too_stale": "needs a view older than its agent accepts; views are refreshed on the running platform",
    "no_model_permitted": "needs no permitted model route; the local route is always permitted in this cell",
    "feed_not_running": "needs the live price database of the cell stopped (live_db_unavailable)",
    "not_recorded": "needs the audit or record database of the cell stopped (answer_not_recorded)",
}


@pytest.mark.web("WEB-15")
@pytest.mark.parametrize("case", sorted(CANNOT_BE_CAUSED))
def test_web_15_refusals_that_need_a_stopped_part(case):
    pytest.skip(f"{case}: {CANNOT_BE_CAUSED[case]}; not caused on a shared platform; L1: history.test.tsx (WEB-15)")
