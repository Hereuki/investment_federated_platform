"""WEB-13 (and W10, WB8): the two cells in one browser.

gina.global (risk-analyst in EU and US) signs in on http://localhost:8080 and asks a question
there; then opens http://localhost:8081 in another tab of the same browser. The US portal signs
her in without a password (the sign-in service already knows her), as a separate session: its
own cookies, US contexts only, none of the EU history. The EU session still works. Signing out
on 8080 ends the EU session.
"""

import pytest

PERSON = "gina.global"


@pytest.mark.web("WEB-13")
def test_web_13_a_separate_session_per_cell_in_one_browser(signed_in, world, settings):
    person = world.person(PERSON)
    window = signed_in(PERSON, "eu")
    eu = window.portal
    eu_contexts = [c.label for c in person.contexts_in("eu")]
    us_contexts = [c.label for c in person.contexts_in("us")]
    assert eu.open_picker() == eu_contexts

    eu.pick_context(eu_contexts[0])
    question = next(q for q in eu.suggestions() if "other cell" not in q)
    outcome = eu.ask(question, context_label=eu_contexts[0])
    assert outcome.answered, str(outcome)
    eu_title = eu.title()

    us = window.tab("us", settings)
    shown = us.sign_in(person)
    assert not shown, "signed in on 8081 without a password"
    assert us.page.locator(".cell-badge").text_content() == "US cell"
    assert us.open_picker() == us_contexts, "the US page shows the US contexts only"
    us_me = us.me()
    assert us_me["signed_in"] is True and us_me["cell"] == "us"

    us.page.goto(f"{settings.e2e_us_url}/history")
    us.page.get_by_role("heading", name="History").wait_for()
    us.page.get_by_text("Loading your conversations...").wait_for(state="hidden")
    assert us.page.get_by_text(eu_title).count() == 0, "the EU history is not on the US page"

    cookies = {c["name"] for c in window.context.cookies() if c["name"].startswith("ifp_")}
    assert {"ifp_eu_session", "ifp_eu_csrf", "ifp_us_session", "ifp_us_csrf"} <= cookies, cookies

    # The EU session still works, then ends on sign-out; the US portal never saw EU data.
    eu.page.bring_to_front()
    eu_me = eu.me()
    assert eu_me["signed_in"] is True and eu_me["cell"] == "eu"
    eu.page.goto(f"{settings.e2e_eu_url}/history")
    eu.page.get_by_text(eu_title).first.wait_for()
    eu.sign_out()
    assert eu.me()["signed_in"] is False
    us_bodies = [text for url, text in window.seen.bodies if url.startswith(settings.e2e_us_url)]
    assert not any(eu_title in text for text in us_bodies), "data loaded on 8080 never appears on 8081"
