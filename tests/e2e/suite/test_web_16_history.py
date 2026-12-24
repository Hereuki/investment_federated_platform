"""WEB-16: History. An answer reopens from History; after a restriction on one of its cited facts it
reopens as "This answer relied on information that has since been restricted. Ask again."

rob.risk asks in "Mandate M-EU-002 (EU)". The restriction is made as the platform requires: by
two compliance officers in their own browsers (carl.compliance asks on the Restrictions screen,
cora.compliance approves on Approval requests), and lifted again the same way at the end, so the
platform is left as found (the restriction holds for a few seconds; it is in the trail).
"""

import re

import pytest

from app.portal import CONVERSATION_URL

PERSON = "rob.risk"
CONTEXT = "Mandate M-EU-002 (EU)"
ENTITY_CLASSES = {"ifp:Issuer", "ifp:Instrument", "ifp:Fund", "ifp:Portfolio", "ifp:Mandate", "ifp:Client",
                  "ifp:ClientContact", "ifp:DealEvent", "ifp:Engagement", "ifp:Holding", "ifp:FactorExposure", "ifp:Person"}
RESTRICTED = "This answer relied on information that has since been restricted. Ask again."


def cited_subject(portal, turn_id: str) -> dict | None:
    """The subject of a verified cited fact of the turn, read as the page reads the turn."""
    read = portal.api("GET", f"/api/v1/turns/{turn_id}")
    turn = (read["body"] or {}).get("turn") or {}
    cited = {c["fact_id"] for c in (turn.get("answer") or {}).get("citations", []) if c.get("verified", True)}
    for item in turn.get("evidence") or []:
        for fact in item["envelope"].get("facts") or []:
            subject = fact.get("subject") or {}
            if fact["fact_id"] in cited and subject.get("id") and subject.get("class") in ENTITY_CLASSES:
                return {"class": subject["class"], "id": subject["id"]}
    return None


def ask_to_add(carl, subject) -> None:
    page = carl.page
    page.goto(f"{carl.origin}/oversight/restrictions")
    form = page.get_by_role("form", name="Add a restriction")
    form.get_by_label("Class", exact=True).select_option(subject["class"])
    form.get_by_label("Id", exact=True).fill(subject["id"])
    form.get_by_role("button", name="Ask to add").click()
    form.get_by_text("Request sent. A second compliance officer must approve it on Approval requests.").wait_for()


def approve(cora, what: str, kind: str) -> str:
    page = cora.page
    page.goto(f"{cora.origin}/oversight/approvals")
    row = page.get_by_role("table", name="Open requests").locator("tr", has_text=what).filter(has_text=kind).first
    row.get_by_role("button", name="Approve").click()
    decided = page.get_by_role("table", name="Decided requests").locator("tr", has_text=what).filter(has_text=kind).first
    decided.wait_for()
    return decided.text_content() or ""


def active_restriction(carl, subject) -> str | None:
    listed = carl.api("GET", "/api/v1/oversight/restrictions?state=active")
    for r in (listed["body"] or {}).get("items", []):
        if any(e["class"] == subject["class"] and e["id"] == subject["id"] for e in r.get("entities", [])):
            return r["restriction_id"]
    return None


def lift(carl, cora, subject) -> None:
    restriction_id = active_restriction(carl, subject)
    if restriction_id is None:
        return
    page = carl.page
    page.goto(f"{carl.origin}/oversight/restrictions")
    row = page.get_by_role("table", name="Restrictions").locator("tr", has_text=f"{subject['class']} {subject['id']}").first
    row.get_by_role("button", name="Lift").click()
    row.get_by_role("button", name="Ask to lift").click()
    page.get_by_text("Request to lift sent.").wait_for()
    approve(cora, restriction_id, "Lift a restriction")
    assert active_restriction(carl, subject) is None, "the restriction is lifted"


@pytest.mark.web("WEB-16")
def test_web_16_reopen_from_history_then_after_a_restriction(signed_in):
    rob_window = signed_in(PERSON, "eu")
    rob = rob_window.portal
    rob.pick_context(CONTEXT)
    question = next(q for q in rob.suggestions() if "other cell" not in q)
    outcome = rob.ask(question, context_label=CONTEXT)
    assert outcome.answered, str(outcome)
    conversation = rob.page.url
    conversation_path = conversation[len(rob.origin):]
    turn_id = rob_window.seen.turn_ids()[-1]

    # first half: History lists it, opening it reopens the answer (a fresh read)
    rob.page.get_by_role("link", name="History").click()
    rob.page.get_by_role("heading", name="History").wait_for()
    item = rob.page.locator(".history-item", has=rob.page.locator(f'a[href="{conversation_path}"]'))
    item.wait_for()
    assert "1 question" in (item.text_content() or ""), item.text_content()
    item.locator(f'a[href="{conversation_path}"]').click()
    rob.page.wait_for_url(conversation)
    reopened = rob.wait_for_turn(timeout_ms=60_000)
    assert reopened.answered and rob.markers() > 0, str(reopened)

    # second half: two compliance officers restrict a cited fact's subject
    subject = cited_subject(rob, turn_id)
    assert subject is not None, "the answer cites a fact with a subject"
    carl = signed_in("carl.compliance", "eu").portal
    cora = signed_in("cora.compliance", "eu").portal
    try:
        ask_to_add(carl, subject)
        result = approve(cora, f"{subject['class']} {subject['id']}", "Add a restriction")
        assert "Done" in result or active_restriction(carl, subject), result
        rob.page.goto(conversation)
        rob.page.get_by_text(RESTRICTED).wait_for(timeout=60_000)
        assert rob.page.locator(".answer-text").count() == 0, "no answer text of the restricted turn"
        assert rob.page.get_by_role("group", name="Feedback").count() == 0, "nothing to rate"
        assert CONVERSATION_URL.search(rob.page.url)
    finally:
        lift(carl, cora, subject)
    rob.page.reload()
    assert rob.wait_for_turn(timeout_ms=60_000).answered, "after the lift the answer reopens again"
    assert re.search(r"evt_[0-9a-f]{32}", rob.receipt())
