"""WEB-20, WEB-21 (and W15, W28): the steward and oversight areas, two people.

WEB-20: stella.steward (data steward) opens the query console. Behind no wall, a query over
mandates gives no walled row; "All walls" without an approved request asks for a second person and
Run stays disabled; the platform refuses the same query sent anyway (all_walls_not_approved).
She requests all-walls access on "My requests" (pending), carl.compliance approves it on Approval
requests (a second person), then her console shows a countdown and her all-walls query returns the
rows behind walls. She cancels the window at the end, so nothing stays open.

WEB-21: carl.compliance alone asks to add a restriction: the screen says a second person must
decide and offers him no "Approve" on his own request; the platform refuses his own approval
sent anyway (same_person). He cancels the request at the end: nothing was restricted.

W28: rob.risk opens /oversight/approvals by its address: the platform's refusal, no data.
"""

import re

import pytest

WALLED_QUERY = ("PREFIX ifp: <https://ifp.example/ontology#>\n"
                "SELECT ?m ?o WHERE { ?m a ifp:Mandate ; ifp:objective ?o } LIMIT 50")
SECOND_PERSON = "A second person must decide; you cannot decide your own request."
# An id no issuer has: the request is never approved, so nothing is restricted.
NOT_AN_ISSUER = "ISS-E2E-NEVER-APPROVED"


def run_console(portal, all_walls: bool):
    page = portal.page
    page.goto(f"{portal.origin}/steward/console")
    page.get_by_role("heading", name="Query console").wait_for()
    page.get_by_label("Query", exact=True).fill(WALLED_QUERY)
    box = page.get_by_role("checkbox", name="All walls")
    if all_walls:
        box.check()
    return page


@pytest.mark.web("WEB-20")
def test_web_20_all_walls_needs_a_second_person(signed_in):
    stella = signed_in("stella.steward", "eu").portal
    page = stella.page
    page.get_by_role("navigation", name="Menu").get_by_role("link", name="Steward").wait_for()
    assert page.get_by_role("link", name="Oversight").count() == 0, "a data steward has no Oversight area"

    # behind no wall
    run_console(stella, all_walls=False)
    page.get_by_role("button", name="Run").click()
    answer = page.locator(".console-answer")
    answer.wait_for()
    assert "behind no wall only" in (answer.text_content() or "")
    assert "WALLMARK" not in (page.content()), "no walled value behind no wall"

    # all walls, no approval
    run_console(stella, all_walls=True)
    assert "a second person" in (page.locator(".second-person").text_content() or "")
    assert page.get_by_role("button", name="Run").is_disabled()
    bypass = stella.api("POST", "/api/v1/steward/console/queries", {
        "operation": "sparql", "parameters": {"query": WALLED_QUERY, "limit": 200}, "all_walls": True, "approval_id": None})
    assert bypass["status"] == 403 and bypass["body"]["error"]["code"] == "all_walls_not_approved", bypass

    # the request, then carl approves
    page.goto(f"{stella.origin}/steward/approvals")
    page.get_by_text("A compliance officer must approve each request. An approval lasts 30 minutes.").wait_for()
    page.get_by_role("button", name="Request all-walls access").click()
    page.get_by_role("button", name="Send the request").click()
    pending = page.get_by_role("table", name="My requests").locator("tr", has_text="Waiting for a second person").first
    pending.wait_for()
    mine = stella.api("GET", "/api/v1/oversight/approvals?kind=all_walls_session")
    approval = max((a for a in mine["body"]["items"] if a["status"] == "pending"), key=lambda a: a["requested_at"])
    approval_id = approval["approval_id"]
    try:
        carl = signed_in("carl.compliance", "eu").portal
        carl.page.goto(f"{carl.origin}/oversight/approvals")
        rows = carl.page.get_by_role("table", name="Open requests").locator("tr", has_text="All-walls access")
        rows.first.wait_for()
        # The open request of Stella: the one asked just now (its time is shown; the id is not).
        carl_items = carl.api("GET", "/api/v1/oversight/approvals?limit=200")["body"]["items"]
        open_ids = [a["approval_id"] for a in carl_items if a["status"] == "pending" and a["kind"] == "all_walls_session"]
        assert approval_id in open_ids
        row = rows.nth(open_ids.index(approval_id)) if len(open_ids) == rows.count() else rows.first
        row.get_by_role("button", name="Approve").click()
        carl.page.get_by_role("table", name="Decided requests").get_by_text("Not needed").first.wait_for()

        # with the approval
        page.goto(f"{stella.origin}/steward/approvals")
        approved = page.get_by_role("table", name="My requests").locator("tr", has_text="Approved").first
        approved.wait_for()
        assert re.search(r"Time left: \d+:\d\d", approved.text_content() or ""), approved.text_content()
        run_console(stella, all_walls=True)
        page.get_by_label("Approved request").wait_for()
        assert re.search(r"Time left: \d+:\d\d", page.locator(".all-walls .countdown").text_content() or "")
        sent = []
        page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/console/queries") else None)
        page.get_by_role("button", name="Run").click()
        answer = page.locator(".console-answer")
        answer.wait_for()
        assert "all walls (approval)" in (answer.text_content() or ""), answer.text_content()
        assert "WALLMARK-MEU001" in (answer.text_content() or ""), "rows behind walls are shown"
        assert sent and sent[-1]["approval_id"] == approval_id, "the approval id is sent"
    finally:
        stella.api("POST", f"/api/v1/oversight/approvals/{approval_id}/cancel")
    after = stella.api("GET", "/api/v1/oversight/approvals?kind=all_walls_session")["body"]["items"]
    assert next(a for a in after if a["approval_id"] == approval_id)["status"] == "cancelled"


@pytest.mark.web("WEB-21")
def test_web_21_one_compliance_officer_cannot_restrict_alone(signed_in):
    carl = signed_in("carl.compliance", "eu").portal
    page = carl.page
    page.goto(f"{carl.origin}/oversight/restrictions")
    assert SECOND_PERSON in (page.locator(".second-person").text_content() or "")
    form = page.get_by_role("form", name="Add a restriction")
    form.get_by_label("Class", exact=True).select_option("ifp:Issuer")
    form.get_by_label("Id", exact=True).fill(NOT_AN_ISSUER)
    form.get_by_role("button", name="Ask to add").click()
    form.get_by_text("Request sent. A second compliance officer must approve it on Approval requests.").wait_for()

    mine = [a for a in carl.api("GET", "/api/v1/oversight/approvals?limit=200")["body"]["items"]
            if a["status"] == "pending" and NOT_AN_ISSUER in str(a.get("target"))]
    assert len(mine) >= 1
    approval_id = max(mine, key=lambda a: a["requested_at"])["approval_id"]
    try:
        page.goto(f"{carl.origin}/oversight/approvals")
        assert SECOND_PERSON in (page.locator(".second-person").text_content() or "")
        row = page.get_by_role("table", name="Open requests").locator("tr", has_text=f"ifp:Issuer {NOT_AN_ISSUER}").first
        row.wait_for()
        assert "(mine)" in (row.text_content() or "")
        assert row.get_by_role("button", name="Approve").count() == 0, "no Approve on his own request"
        assert row.get_by_role("button", name="Cancel").count() == 1
        bypass = carl.api("POST", f"/api/v1/oversight/approvals/{approval_id}/decision", {"decision": "approve"})
        assert bypass["status"] == 403 and bypass["body"]["error"]["code"] == "same_person", bypass
        listed = carl.api("GET", "/api/v1/oversight/restrictions?state=active")["body"]["items"]
        assert not any(e["id"] == NOT_AN_ISSUER for r in listed for e in r["entities"]), "nothing was restricted"
    finally:
        carl.api("POST", f"/api/v1/oversight/approvals/{approval_id}/cancel")


@pytest.mark.web("WEB-20", "W28")
def test_w28_the_oversight_area_by_address_is_refused(signed_in):
    rob = signed_in("rob.risk", "eu").portal
    page = rob.page
    page.get_by_role("navigation", name="Menu").get_by_role("link", name="History").wait_for()
    assert page.get_by_role("link", name="Oversight").count() == 0
    page.goto(f"{rob.origin}/oversight/approvals")
    panel = page.locator(".refusal").first
    panel.wait_for()
    assert panel.get_attribute("data-code") in {"oversight_session_required", "not_entitled", "forbidden"}, panel.get_attribute("data-code")
    assert page.get_by_role("table").count() == 0, "no data"
