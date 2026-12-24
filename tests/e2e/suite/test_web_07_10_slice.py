"""WEB-07 to WEB-10: the slice, as a person does it after the one command.

rob.risk opens http://localhost:8080, signs in with the login welcome printed, picks
"Mandate M-EU-001 (EU)", sees the Ask screen before typing, asks the slice question and reads the
cited answer with its receipt; the page is watched for answer text before the receipt.
"""

import re

import pytest

PERSON = "rob.risk"
CONTEXT = "Mandate M-EU-001 (EU)"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"


@pytest.mark.web("WEB-07")
def test_web_07_sign_in_lists_exactly_the_printed_contexts(open_window, world, settings):
    window = open_window("eu")
    page = window.portal.page
    first = page.goto(f"{settings.e2e_eu_url}/")
    assert first.status == 200
    page.get_by_role("link", name="Sign in").wait_for()
    assert page.url.startswith(f"{settings.e2e_eu_url}/signin"), "an unknown visitor lands on the sign-in screen"
    assert page.locator(".cell-badge").text_content() == "EU cell"

    person = world.person(PERSON)
    shown = window.portal.sign_in(person, expect_form=True)
    assert shown
    cards = window.portal.open_picker()
    assert cards == [c.label for c in person.contexts_in("eu")], "the picker lists exactly the printed contexts, in order"
    assert page.locator(".cell-badge").text_content() == "EU cell"
    assert page.locator(".person-name").text_content() == person.display_name


@pytest.mark.web("WEB-08")
def test_web_08_ask_before_typing(signed_in):
    window = signed_in(PERSON, "eu")
    portal = window.portal
    portal.pick_context(CONTEXT)
    page = portal.page
    band = page.get_by_label("Working context").first.text_content()
    assert CONTEXT in band and "EU cell" in band, band
    assert page.get_by_role("combobox", name="Agent").locator("option:checked").text_content() == "Automatic"
    assert page.get_by_role("combobox", name="Time").locator("option:checked").text_content() == "Latest"
    route = page.locator(".model-route").text_content()
    assert re.search(r"(local|stand-in) model, inside the EU cell", route), route
    assert portal.question_box().input_value() == ""


@pytest.mark.web("WEB-09", "WEB-10")
def test_web_09_10_the_slice_question_is_answered_with_citations_and_receipt(signed_in):
    window = signed_in(PERSON, "eu")
    portal = window.portal
    portal.pick_context(CONTEXT)
    outcome = portal.ask(QUESTION, context_label=CONTEXT)
    assert outcome.answered, str(outcome)
    assert "factor" not in portal.page.url, "the address of the answer holds no question text"
    assert portal.banner().startswith("Evidence verified"), portal.banner()

    watch = portal.watch()
    assert len(watch["progress"]) >= 2, f"status lines while the turn ran: {watch['progress']}"
    assert watch["firstProgressAt"] > 0 and watch["answerAt"] > watch["firstProgressAt"], "status lines came first"
    # WEB-10
    assert watch["overlap"] == 0, "no answer text on the page while progress was shown"
    assert watch["answerWithoutReceipt"] == 0, "no answer text on the page before its receipt existed"

    assert portal.markers() > 0, "the answer carries citations"
    rows, verified = portal.fact_rows()
    assert rows > 0 and verified == rows, f"{rows} fact rows, {verified} verified"
    receipt = portal.receipt()
    assert re.search(r"evt_[0-9a-f]{32}", receipt), "the receipt has an audit reference"
    assert re.search(r"Local model .+, ran in the EU cell", receipt), receipt

    # the event stream came through the door unchanged
    stream = [r for r in window.seen.responses if re.search(r"/api/v1/turns/trn_[0-9a-f]{32}/events", r["url"])]
    assert stream and stream[0]["status"] == 200
    assert "text/event-stream" in stream[0]["headers"].get("content-type", "")
    assert not stream[0]["headers"].get("content-encoding")
    assert watch["policy"] == 0, "the browser refused nothing under the content security policy"
