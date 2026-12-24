"""Branch 32 (feat/portal-history-and-reopen): feedback, the library, follow-ups and reopening
through the portal (docs/contracts/api/portal.md, 7.4 to 7.6; fix B4).

PRT-11   feedback: rating and category stored, a comment field rejected
P7       follow-up, read a turn, feedback, pin, unpin (each as section 7 says)
P31      feedback with rating 1 and category wrong; with a comment field: 422
P32      a pin of another person: 404
ACL-12   (L1 part) "I should not see this": passed to ask-service, which raises the incident;
         the portal keeps a rating and a category only, no text
ACL-13   (L1 part) the title of a Client agent conversation: generated from the agent's name,
         the context's label and the date; nothing a person typed, no client name
"""

from __future__ import annotations

import json

import pytest

from fakes import ANSWER_MARKER, QUESTION_MARKER, sub_of
from test_relay import assertion_of, created_turn, person_token_of, table_dump, title_date

TURNS = "/api/v1/turns"
PINS = "/api/v1/library/pins"


def feedback_path(turn_id: str) -> str:
    return f"{TURNS}/{turn_id}/feedback"


# ---------------------------------------------------------------- PRT-11, P31 feedback


def test_prt11_feedback_is_stored_as_rating_and_category_and_a_comment_is_rejected(browser, ask):
    from feedback.models import Feedback

    browser.sign_in()
    made = created_turn(browser)
    path = feedback_path(made["turn_id"])
    with_comment = browser.send("PUT", path, {"rating": -1, "category": "stale", "comment": "free text"})
    assert with_comment.status_code == 422 and with_comment.json()["error"]["code"] == "validation_failed"
    assert not any(c["path"].endswith("/feedback") for c in ask.calls())  # refused before the platform
    response = browser.send("PUT", path, {"rating": -1, "category": "stale"})
    assert response.status_code == 200
    assert response.json() == {"turn_id": made["turn_id"], "rating": -1, "category": "stale",
                               "created_at": "2026-12-21T09:20:05Z"}
    row = Feedback.objects.get()
    assert (row.turn_id, row.owner_sub, row.rating, row.category) == (made["turn_id"], sub_of("rob.risk"), -1, "stale")
    sent = [c for c in ask.calls() if c["path"] == f"/v1/turns/{made['turn_id']}/feedback"]
    assert len(sent) == 1 and sent[0]["method"] == "POST"
    assert json.loads(sent[0]["body"]) == {"rating": -1, "category": "stale"}


@pytest.mark.parametrize("body", [
    {"rating": 1, "category": "wrong"},
    {"rating": -1, "category": "helpful"},
    {"rating": 2, "category": "helpful"},
    {"rating": -1, "category": "boring"},
    {"rating": "-1", "category": "stale"},
    {"rating": -1},
    {"rating": -1, "category": "stale", "comment": "x"},
    {"rating": -1, "category": "stale", "text": "x"},
])
def test_p31_any_other_pair_or_field_is_refused_and_nothing_reaches_the_platform(browser, ask, body):
    from feedback.models import Feedback

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    response = browser.send("PUT", feedback_path(turn_id), body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
    assert not Feedback.objects.exists()
    assert not any(c["path"].endswith("/feedback") for c in ask.calls())


def test_feedback_is_one_row_per_person_and_turn_and_the_newer_one_replaces_it(browser, ask):
    from feedback.models import Feedback

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    assert browser.send("PUT", feedback_path(turn_id), {"rating": -1, "category": "stale"}).status_code == 200
    assert browser.send("PUT", feedback_path(turn_id), {"rating": 1, "category": "helpful"}).status_code == 200
    rows = list(Feedback.objects.all())
    assert len(rows) == 1 and (rows[0].rating, rows[0].category) == (1, "helpful")
    read = browser.get(f"{TURNS}/{turn_id}").json()
    assert read["feedback"] == {"rating": 1, "category": "helpful", "created_at": "2026-12-21T09:20:05Z"}


def test_feedback_errors_of_the_platform_are_passed_on_and_nothing_is_stored(browser, ask):
    from feedback.models import Feedback

    browser.sign_in()
    cancelled = created_turn(browser)["turn_id"]
    browser.send("POST", f"{TURNS}/{cancelled}/cancel")
    refused = browser.send("PUT", feedback_path(cancelled), {"rating": -1, "category": "wrong"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "turn_not_answered"
    unknown = "trn_" + "b" * 32
    missing = browser.send("PUT", feedback_path(unknown), {"rating": -1, "category": "wrong"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    not_an_id = browser.send("PUT", feedback_path("trn_x"), {"rating": -1, "category": "wrong"})
    assert not_an_id.status_code == 404
    ask.answers[("POST", f"/v1/turns/{cancelled}/feedback")] = (503, {"error": {
        "code": "audit_unavailable", "message": "The audit record cannot be written.", "audit_ref": None}})
    down = browser.send("PUT", feedback_path(cancelled), {"rating": -1, "category": "wrong"})
    assert down.status_code == 503 and down.json()["error"]["code"] == "audit_unavailable"
    assert not Feedback.objects.exists()


def test_feedback_of_another_persons_turn_is_refused_by_the_platform(browser, ask, client, keycloak):
    import fakes
    from django.test import Client

    browser.sign_in("rob.risk")
    turn_id = created_turn(browser)["turn_id"]
    other = fakes.Browser(Client(enforce_csrf_checks=True, raise_request_exception=False,
                                 headers={"host": "localhost:8080"}), keycloak)
    other.sign_in("clara.client")
    response = other.send("PUT", feedback_path(turn_id), {"rating": -1, "category": "should_not_see"})
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
    assert ask.feedback == []


def test_feedback_needs_the_csrf_header(browser, ask):
    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    response = browser.send("PUT", feedback_path(turn_id), {"rating": 1, "category": "helpful"}, csrf=False)
    assert response.status_code == 403 and response.json()["error"]["code"] == "csrf_failed"


# ---------------------------------------------------------------- ACL-12, ACL-13 (L1 parts)


def test_acl12_should_not_see_goes_to_the_platform_and_only_a_rating_and_a_category_are_kept(browser, ask):
    from django.db import connection

    from feedback.models import Feedback

    browser.sign_in("clara.client")
    turn_id = created_turn(browser)["turn_id"]
    response = browser.send("PUT", feedback_path(turn_id), {"rating": -1, "category": "should_not_see"})
    assert response.status_code == 200
    # the incident is raised by ask-service (feedback.recorded with incident true, api/ask-service.md 5.7)
    assert ask.feedback == [{"turn_id": turn_id, "owner": sub_of("clara.client"), "rating": -1,
                             "category": "should_not_see", "incident": True}]
    columns = {field.name for field in Feedback._meta.get_fields()}
    assert columns == {"id", "turn_id", "owner_sub", "rating", "category", "created_at"}
    dump = table_dump(connection)
    for marker in (QUESTION_MARKER, ANSWER_MARKER):
        assert marker not in dump


def test_acl13_the_title_of_a_client_conversation_is_generated_and_names_no_client(browser, ask):
    from conversations.models import Conversation

    browser.sign_in("clara.client")
    route = {"agent": "client", "display_name": "Client agent", "routed": "automatic", "reason_code": "rule",
             "alternatives": [], "model_route": {"route": "local", "engine": "stub", "rule": "walled-or-resident",
                                                 "hosted_configured": False}}
    ask.answers[("POST", "/v1/turns")] = (201, {
        "turn_id": "trn_" + "c" * 32, "conversation_id": "cnv_" + "c" * 32, "seq": 1, "status": "running",
        "context": {"context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU"},
        "route": route, "time": {"mode": "latest"}})
    question = "Who is the client contact Ingrid Vossberg of mandate M-EU-001?"
    made = browser.send("POST", TURNS, browser.turn_body(question=question)).json()
    expected = f"Client agent - Mandate M-EU-001 (EU) - {title_date()}"
    assert made["title"] == expected
    listed = browser.get("/api/v1/conversations").json()["items"]
    assert [item["title"] for item in listed] == [expected]
    assert Conversation.objects.get().title == expected
    for word in ("Ingrid", "Vossberg", "client contact", "Who is"):
        assert word not in expected


# ---------------------------------------------------------------- P7, P32 the library (7.6)


def test_p7_pin_list_and_unpin(browser, ask):
    from library.models import Pin

    browser.sign_in()
    first = created_turn(browser)
    second = created_turn(browser, context_id="eu-m002")
    assert browser.get(PINS).json() == {"items": [], "next_cursor": None}
    pinned = browser.send("PUT", f"{PINS}/{first['turn_id']}")
    assert pinned.status_code == 200
    body = pinned.json()
    assert body["turn_id"] == first["turn_id"] and body["pinned"] is True and body["pinned_at"].endswith("Z")
    again = browser.send("PUT", f"{PINS}/{first['turn_id']}")
    assert again.status_code == 200 and again.json() == body  # repeating it changes nothing
    assert Pin.objects.count() == 1
    browser.send("PUT", f"{PINS}/{second['turn_id']}")
    items = browser.get(PINS).json()["items"]
    assert [i["turn_id"] for i in items] == [second["turn_id"], first["turn_id"]]  # newest first
    assert items[1] == {"turn_id": first["turn_id"], "conversation_id": first["conversation_id"],
                        "title": first["title"], "context_id": "eu-m001", "agent": "risk",
                        "pinned_at": body["pinned_at"]}
    assert browser.get(f"{TURNS}/{first['turn_id']}").json()["pinned"] is True
    detail = browser.get(f"/api/v1/conversations/{first['conversation_id']}").json()
    assert detail["turns"][0]["pinned"] is True
    unpinned = browser.send("DELETE", f"{PINS}/{first['turn_id']}")
    assert unpinned.status_code == 200
    assert unpinned.json() == {"turn_id": first["turn_id"], "pinned": False, "pinned_at": None}
    assert [i["turn_id"] for i in browser.get(PINS).json()["items"]] == [second["turn_id"]]
    assert browser.get(f"{TURNS}/{first['turn_id']}").json()["pinned"] is False
    assert not any(c["path"].startswith("/v1/library") for c in ask.calls())  # the portal's own index


def test_library_pages(browser, ask):
    import datetime

    from ifp_common import clock

    browser.sign_in()
    turns = [created_turn(browser, context_id=c)["turn_id"] for c in ("eu-m001", "eu-m002", "eu-m001")]
    for turn_id in turns:
        browser.send("PUT", f"{PINS}/{turn_id}")
        clock.freeze(clock.now() + datetime.timedelta(seconds=1))
    first = browser.get(f"{PINS}?limit=2").json()
    assert [i["turn_id"] for i in first["items"]] == [turns[2], turns[1]] and first["next_cursor"]
    rest = browser.get(f"{PINS}?limit=2&cursor={first['next_cursor']}").json()
    assert [i["turn_id"] for i in rest["items"]] == [turns[0]] and rest["next_cursor"] is None
    for bad in ("limit=0", "limit=201", "limit=x", "cursor=%25%25"):
        response = browser.get(f"{PINS}?{bad}")
        assert response.status_code == 422, bad


def test_p32_a_pin_of_a_turn_that_is_not_this_persons_is_not_found(browser, ask, keycloak):
    import fakes
    from django.test import Client

    from library.models import Pin

    browser.sign_in("rob.risk")
    turn_id = created_turn(browser)["turn_id"]
    browser.send("PUT", f"{PINS}/{turn_id}")
    other = fakes.Browser(Client(enforce_csrf_checks=True, raise_request_exception=False,
                                 headers={"host": "localhost:8080"}), keycloak)
    other.sign_in("clara.client")
    for method in ("PUT", "DELETE"):
        response = other.send(method, f"{PINS}/{turn_id}")
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
    assert other.get(PINS).json()["items"] == []
    for unknown in ("trn_" + "d" * 32, "trn_x", "not-a-turn"):
        assert browser.send("PUT", f"{PINS}/{unknown}").status_code == 404
    assert Pin.objects.count() == 1 and Pin.objects.get().owner_sub == sub_of("rob.risk")


def test_pins_need_the_csrf_header_and_take_no_body(browser, ask):
    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    assert browser.send("PUT", f"{PINS}/{turn_id}", csrf=False).status_code == 403
    assert browser.send("DELETE", f"{PINS}/{turn_id}", csrf=False).status_code == 403
    assert browser.send("PUT", f"{PINS}/{turn_id}", {"note": "x"}).status_code == 422


# ---------------------------------------------------------------- P7 follow-up and reopen


def test_p7_a_follow_up_and_a_reopen_go_to_the_platform_with_the_persons_token(browser, ask):
    browser.sign_in()
    made = created_turn(browser)
    follow = created_turn(browser, conversation_id=made["conversation_id"])
    assert follow["conversation_id"] == made["conversation_id"] and follow["seq"] == 2
    assert follow["title"] == made["title"]  # the conversation keeps its generated title
    read = browser.get(f"{TURNS}/{made['turn_id']}")
    assert read.status_code == 200 and read.json()["turn"]["content_state"] == "shown"
    assert browser.send("PUT", feedback_path(made["turn_id"]), {"rating": 1, "category": "helpful"}).status_code == 200
    for call in ask.calls():
        assert person_token_of(call)["sub"] == sub_of("rob.risk")
        claims = assertion_of(call)
        assert claims["mth"] == call["method"] and claims["pth"] == call["path"]
    detail = browser.get(f"/api/v1/conversations/{made['conversation_id']}").json()
    assert [t["seq"] for t in detail["turns"]] == [1, 2]


@pytest.mark.parametrize("state,code", [("restricted_since", None), ("erased", None), (None, "not_entitled")])
def test_a_reopened_turn_is_passed_on_as_the_platform_decides(browser, ask, state, code):
    browser.sign_in()
    made = created_turn(browser)
    path = f"/v1/turns/{made['turn_id']}"
    if code:
        ask.answers[("GET", path)] = (403, {"error": {"code": code, "message": "m", "audit_ref": None}})
        response = browser.get(f"{TURNS}/{made['turn_id']}")
        assert response.status_code == 403 and response.json()["error"]["code"] == code
        # the title stays in the person's list; the content does not open
        assert browser.get("/api/v1/conversations").json()["items"][0]["title"] == made["title"]
        return
    stored = ask.stored_turn(ask.turns[made["turn_id"]])
    stored.update({"content_state": state, "answer": None, "evidence": [],
                   "question": stored["question"] if state == "restricted_since" else None})
    ask.answers[("GET", path)] = (200, stored)
    body = browser.get(f"{TURNS}/{made['turn_id']}").json()
    assert body["turn"]["content_state"] == state and body["turn"]["answer"] is None
