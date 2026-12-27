"""A whole session of rob.risk, then what the browser kept and called.

The walk (once for this file): sign in, pick "Mandate M-EU-001 (EU)", ask, ask a follow-up in the
same conversation (W5), give feedback (WEB-19), pin and find it in the Library, unpin (W7), open
History and the conversation again, read Help (WEB-22), sign out.

- WEB-17: one HttpOnly session cookie for the cell and the CSRF cookie, nothing else of ours; no
  token in any response the browser received; nothing in localStorage (but the language key
  `ifp-lang`, en or fr), sessionStorage or
  IndexedDB; no question text in any address (WB5).
- WEB-18: every request went to the page's own origin (or to 8082 during sign-in); every
  changing request to /api/ carried the CSRF header named by GET /api/v1/me with the cookie's value.
- WEB-19: "Not helpful" offers four reasons and no text box; "Out of date" is sent and thanked.
- WEB-22: Help explains as-of and known-at, verified, withheld, live, which model answered, and
  that walls in a view of an earlier date are today's.
"""

from urllib.parse import unquote, urlsplit

import pytest

from app.portal import JWT_SHAPE
from app.windows import new_window

PERSON = "rob.risk"
CONTEXT = "Mandate M-EU-001 (EU)"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
FOLLOW_UP = "And which of these factor exposures moved least this week in mandate M-EU-001?"


@pytest.fixture(scope="module")
def walk(browser, settings, world):
    window = new_window(browser, settings, "eu")
    portal, page = window.portal, window.portal.page
    out = {"window": window}
    try:
        portal.sign_in(world.person(PERSON))
        portal.pick_context(CONTEXT)
        first = portal.ask(QUESTION, context_label=CONTEXT)
        out["first"] = first
        conversation = page.url

        # W5: the follow-up, in the same conversation. The first answer's view is still on the
        # page until the new turn replaces it: wait until it is gone before reading the outcome.
        follow = page.get_by_role("form", name="Follow-up question")
        follow.get_by_role("textbox").fill(FOLLOW_UP)
        old = page.get_by_role("group", name="Feedback").last.element_handle()
        follow.get_by_role("button", name="Send").click()
        page.get_by_text(FOLLOW_UP).first.wait_for()
        page.wait_for_function("(element) => !element.isConnected", arg=old, timeout=60_000)
        out["follow_up"] = portal.wait_for_turn()
        out["same_conversation"] = page.url == conversation

        # WEB-19: feedback
        feedback = page.get_by_role("group", name="Feedback").last
        feedback.get_by_role("button", name="Not helpful").click()
        out["reasons"] = feedback.get_by_role("button").all_text_contents()
        out["text_fields"] = feedback.locator("textarea, input[type='text'], input:not([type])").count()
        feedback.get_by_role("button", name="Out of date").click()
        feedback.get_by_text("Thank you for your feedback.").wait_for()
        out["thanked"] = True

        # W7: pin, Library, unpin
        title = portal.title()
        page.get_by_role("button", name="Pin").last.click()
        page.get_by_role("button", name="Unpin").last.wait_for()
        page.get_by_role("link", name="Library").click()
        page.get_by_role("heading", name="Library").wait_for()
        item = page.locator(".library-item", has_text=title).first
        item.wait_for()
        item.get_by_role("button", name="Unpin").click()

        # History, the conversation again
        page.get_by_role("link", name="History").click()
        page.get_by_role("heading", name="History").wait_for()
        path = conversation[len(portal.origin):]
        page.locator(f'a[href="{path}"]').first.click()
        page.wait_for_url(conversation)
        out["reopened"] = portal.wait_for_turn(timeout_ms=60_000)

        # WEB-22: Help
        page.get_by_role("link", name="Help").click()
        page.get_by_role("heading", name="How to read an answer").wait_for()
        out["help"] = page.locator(".help").text_content() or ""

        out["storage"] = page.evaluate(
            """async () => [Object.keys(localStorage).filter((k) => k !== 'ifp-lang').length, sessionStorage.length,
                (indexedDB.databases ? (await indexedDB.databases()).length : 0)]"""
        )
        # web.md 4.2 rule 2 (branch 56a): the one key allowed is the language, "en" or "fr"
        out["lang_key"] = page.evaluate("() => localStorage.getItem('ifp-lang')")
        out["cookies"] = [c for c in window.context.cookies() if c["name"].startswith("ifp_")]
        out["me"] = portal.me()
        portal.sign_out()
        out["after"] = portal.me()
        yield out
    finally:
        window.context.close()


@pytest.mark.web("WEB-19")
def test_web_19_feedback_has_reasons_and_no_text_box(walk):
    assert walk["first"].answered, str(walk["first"])
    assert walk["follow_up"].answered and walk["same_conversation"], "W5: the follow-up is answered in the same conversation"
    for reason in ("Wrong", "Out of date", "A source is missing", "I should not be able to see this"):
        assert reason in walk["reasons"], walk["reasons"]
    assert walk["text_fields"] == 0, "no text box exists for feedback"
    assert walk["thanked"]
    puts = [r for r in walk["window"].seen.requests if r["method"] == "PUT" and r["url"].endswith("/feedback")]
    assert puts and '"category":"stale"' in (puts[-1]["post_data"] or "").replace(" ", ""), puts[-1:] or "no PUT"


@pytest.mark.web("WEB-22")
def test_web_22_help_explains_how_to_read_an_answer(walk):
    for part in ("True as of", "As known on", "Verified", "Withheld", "Live", "Which model answered, and where",
                 "Walls and restrictions in a view of an earlier date are today's."):
        assert part in walk["help"], part


@pytest.mark.web("WEB-17")
def test_web_17_cookies_storage_and_no_token(walk, settings):
    cookies = {c["name"]: c for c in walk["cookies"]}
    assert set(cookies) == {"ifp_eu_session", "ifp_eu_csrf"}, sorted(cookies)
    assert cookies["ifp_eu_session"]["httpOnly"] is True
    assert cookies["ifp_eu_csrf"]["httpOnly"] is False, "the CSRF cookie is read by the page"
    assert walk["storage"] == [0, 0, 0], f"localStorage (but ifp-lang), sessionStorage, IndexedDB: {walk['storage']}"
    assert walk["lang_key"] in (None, "en", "fr"), walk["lang_key"]
    seen = walk["window"].seen
    assert len(seen.bodies) > 10, f"{len(seen.bodies)} bodies read"
    tokens = [url for url, text in seen.bodies if JWT_SHAPE.search(text)]
    assert tokens == [], f"a signed token in: {tokens[:3]}"
    for r in seen.requests:
        assert QUESTION not in unquote(r["url"]) and FOLLOW_UP not in unquote(r["url"]), r["url"]
    assert walk["after"]["signed_in"] is False, "signed out"


@pytest.mark.web("WEB-18")
def test_web_18_same_origin_and_csrf_on_changing_requests(walk, settings):
    seen = walk["window"].seen
    portal = f"{settings.e2e_eu_url}/"
    signin = f"{settings.e2e_signin_url}/"
    foreign = [r["url"] for r in seen.requests if not r["url"].startswith((portal, signin))]
    assert foreign == [], foreign[:3]
    csrf = walk["me"]["csrf"]
    changing = [r for r in seen.requests if r["method"] in {"POST", "PUT", "PATCH", "DELETE"}
                and urlsplit(r["url"]).path.startswith("/api/")]
    assert len(changing) >= 5, f"{len(changing)} changing requests"
    header = csrf["header"].lower()
    missing = [f"{r['method']} {urlsplit(r['url']).path}" for r in changing if not r["headers"].get(header)]
    assert missing == [], f"without the {csrf['header']} header: {missing}"
    value = next((c["value"] for c in walk["cookies"] if c["name"] == csrf["cookie"]), None)
    wrong = [f"{r['method']} {urlsplit(r['url']).path}" for r in changing if unquote(r["headers"][header]) != unquote(value or "")]
    assert wrong == [], f"the header is not the cookie's value: {wrong}"
