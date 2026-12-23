"""Cases delivered by later branches. Each is written now and marked as an expected failure
(strict): when it starts to pass, the mark must go.

PRT-11  feedback: rating and category stored, a comment field rejected   branch 32 feat/portal-history-and-reopen
PRT-23  steward and oversight calls passed to ask-service like any other  branch 31 feat/steward-route-and-oversight
PRT-16, PRT-17, PRT-22 are L4 cases of the running platform (branch 35 feat/proof-barrier-and-contract-tests);
they are written in portal/api/checks/slice_check.py and reported there as expected failures.
"""

import pytest


@pytest.mark.xfail(strict=True, reason="branch 32 feat/portal-history-and-reopen builds feedback (PRT-11)")
def test_prt11_feedback_is_stored_as_rating_and_category_and_a_comment_is_rejected(browser, ask):
    from feedback.models import Feedback

    browser.sign_in()
    made = browser.send("POST", "/api/v1/turns", browser.turn_body()).json()
    path = f"/api/v1/turns/{made['turn_id']}/feedback"
    with_comment = browser.send("PUT", path, {"rating": -1, "category": "stale", "comment": "free text"})
    assert with_comment.status_code == 422
    response = browser.send("PUT", path, {"rating": -1, "category": "stale"})
    assert response.status_code == 200 and response.json()["category"] == "stale"
    row = Feedback.objects.get()
    assert (row.rating, row.category) == (-1, "stale")
    assert any(c["path"] == f"/v1/turns/{made['turn_id']}/feedback" for c in ask.calls())


def test_prt11_today_the_comment_field_is_already_refused(browser):
    browser.sign_in()
    path = "/api/v1/turns/trn_" + "a" * 32 + "/feedback"
    assert browser.send("PUT", path, {"rating": -1, "category": "stale", "comment": "x"}).status_code == 422
    assert browser.send("PUT", path, {"rating": 1, "category": "wrong"}).status_code == 422
    answer = browser.send("PUT", path, {"rating": -1, "category": "stale"})
    assert answer.status_code == 501 and answer.json()["error"]["code"] == "not_implemented"


@pytest.mark.xfail(strict=True, reason="branch 31 feat/steward-route-and-oversight builds the relay (PRT-23)")
def test_prt23_steward_and_oversight_calls_are_passed_to_ask_service(browser, ask):
    browser.sign_in()
    ask.answers[("GET", "/v1/steward/glossary")] = (200, {"items": [], "next_cursor": None})
    ask.answers[("POST", "/v1/oversight/approvals")] = (201, {"approval_id": "apr_" + "1" * 32})
    assert browser.get("/api/v1/steward/glossary?limit=5").status_code == 200
    assert browser.send("POST", "/api/v1/oversight/approvals", {"kind": "restriction"}).status_code == 201
    calls = [c for c in ask.calls() if c["path"].startswith(("/v1/steward", "/v1/oversight"))]
    assert [c["query"] for c in calls][0] == {"limit": "5"}


@pytest.mark.parametrize("path", ["/api/v1/steward/a/../b", "/api/v1/steward/a%zz", "/api/v1/steward/" + "a" * 201,
                                  "/api/v1/oversight/a b"])
def test_prt23_today_a_relay_path_outside_the_allowed_set_is_404(browser, path):
    browser.sign_in()
    assert browser.get(path).status_code == 404


def test_prt23_today_the_relay_answers_501(browser):
    browser.sign_in()
    response = browser.get("/api/v1/steward/glossary/ifp:Issuer")
    assert response.status_code == 501 and response.json()["error"]["code"] == "not_implemented"
    assert browser.send("PUT", "/api/v1/steward/glossary", {}).status_code == 405
