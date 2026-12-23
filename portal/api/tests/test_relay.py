"""The pass-through to ask-service, the event stream and the conversation index
(docs/contracts/api/portal.md, 6 to 9).

Test plan cases (docs/test-plans/portal-backend.md): PRT-06 to PRT-10, PRT-12; contract cases
P3 to P7, P28 to P30, P32, P35, P36, B2 to B5, B7.
"""

import asyncio
import json
import re

import jwt
import pytest

from fakes import ANSWER_MARKER, FACT_VALUE, QUESTION_MARKER, sub_of

TURNS = "/api/v1/turns"


def stream(browser, path: str, headers: dict | None = None, stop=None):
    """GET an event stream through the portal with the browser's cookies; returns (response, bytes).
    Django's AsyncClient always sends the host name "testserver"; it is allowed for this call."""
    from django.conf import settings
    from django.test import AsyncClient, override_settings

    async def run():
        client = AsyncClient(enforce_csrf_checks=True, raise_request_exception=False)
        client.cookies = browser.client.cookies
        response = await client.get(path, headers=headers or None)
        if not getattr(response, "streaming", False):
            return response, response.content
        received = b""
        content = response.streaming_content
        async for chunk in content:
            received += chunk
            if stop is not None and stop(received):
                break
        await content.aclose()
        return response, received

    with override_settings(ALLOWED_HOSTS=[*settings.ALLOWED_HOSTS, "testserver"]):
        return asyncio.run(run())


def parse(raw: bytes) -> list[tuple[int | None, str, dict]]:
    out = []
    for block in raw.decode().split("\n\n"):
        fields = {}
        for line in block.split("\n"):
            if line and not line.startswith(":") and ": " in line:
                key, value = line.split(": ", 1)
                fields[key] = value
        if "event" in fields:
            out.append((int(fields["id"]) if "id" in fields else None, fields["event"], json.loads(fields["data"])))
    return out


def created_turn(browser, **changes) -> dict:
    response = browser.send("POST", TURNS, browser.turn_body(**changes))
    assert response.status_code == 201, response.content
    return response.json()


def assertion_of(call: dict) -> dict:
    return jwt.decode(call["headers"]["x-ifp-assertion"], options={"verify_signature": False})


def person_token_of(call: dict) -> dict:
    return jwt.decode(call["headers"]["authorization"][7:], options={"verify_signature": False})


# ---------------------------------------------------------------- PRT-06 start a turn (P4)


def test_prt06_a_turn_goes_upstream_unchanged_with_the_assertion_and_the_exchanged_token(browser, ask):
    browser.sign_in()
    body = browser.turn_body()
    raw = json.dumps(body, indent=1).encode()  # odd spacing: it must arrive byte for byte
    response = browser.send("POST", TURNS, raw=raw)
    assert response.status_code == 201
    calls = ask.calls("/v1/turns")
    assert len(calls) == 1
    call = calls[0]
    assert call["method"] == "POST" and call["body"] == raw
    claims = assertion_of(call)
    assert (claims["iss"], claims["aud"], claims["cell"], claims["mth"], claims["pth"]) == (
        "portal", "ask-service", "eu", "POST", "/v1/turns")
    token = person_token_of(call)
    assert token["aud"] == "ifp-platform-eu" and token["azp"] == "ifp-portal-eu" and token["sub"] == sub_of("rob.risk")
    assert call["headers"]["x-ifp-request-id"] == response["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", call["headers"]["x-ifp-request-id"])
    made = response.json()
    assert made["title"] == f"Risk agent - Mandate M-EU-001 (EU) - {title_date()}"
    assert made["events_url"] == f"/api/v1/turns/{made['turn_id']}/events"
    assert made["route"]["agent"] == "risk" and made["status"] == "running"


def title_date() -> str:
    from ifp_common import clock

    from conversations.index import MONTHS

    now = clock.now()
    return f"{now.day} {MONTHS[now.month - 1]} {now.year}"


def test_p4_the_conversation_pointer_and_last_context_are_written(browser, ask):
    from contexts.models import LastContext
    from conversations.models import Conversation, TurnPointer

    browser.sign_in()
    made = created_turn(browser)
    conversation = Conversation.objects.get()
    assert conversation.conversation_id == made["conversation_id"] and conversation.owner_sub == sub_of("rob.risk")
    assert (conversation.context_id, conversation.agent, conversation.time_mode) == ("eu-m001", "risk", "latest")
    pointer = TurnPointer.objects.get()
    assert (pointer.turn_id, pointer.seq, pointer.status, pointer.receipt_ref) == (made["turn_id"], 1, "running", None)
    assert LastContext.objects.get().context_id == "eu-m001"
    follow = created_turn(browser, conversation_id=made["conversation_id"])
    assert follow["title"] == made["title"] and follow["seq"] == 2
    assert Conversation.objects.count() == 1 and TurnPointer.objects.count() == 2


def test_p4_a_fixed_time_pair_is_kept_in_the_index(browser, ask):
    from conversations.models import Conversation

    browser.sign_in()
    created_turn(browser, time={"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"})
    row = Conversation.objects.get()
    assert row.time_mode == "fixed" and row.as_of.isoformat() == "2026-06-30"
    item = browser.get("/api/v1/conversations").json()["items"][0]
    assert item["time"] == {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}


def test_p4_a_failing_pointer_write_still_answers_201(browser, ask, monkeypatch, capsys):
    from conversations import index

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    browser.sign_in()
    monkeypatch.setattr(index, "record_new_turn", broken)
    response = browser.send("POST", TURNS, browser.turn_body())
    assert response.status_code == 201 and response.json()["title"].startswith("Risk agent - Mandate M-EU-001 (EU)")
    assert '"pointer_write_failed"' in capsys.readouterr().out
    # reading the turn repairs the pointer
    monkeypatch.undo()
    turn_id = response.json()["turn_id"]
    from conversations.models import TurnPointer

    assert browser.get(f"{TURNS}/{turn_id}").status_code == 200
    assert TurnPointer.objects.filter(turn_id=turn_id).exists()


# ---------------------------------------------------------------- PRT-09 nothing from the browser is fact


def test_prt09_wall_scope_region_and_agent_are_passed_on_as_given(browser, ask):
    browser.sign_in()
    body = browser.turn_body(context_id="us-m001", agent="trading",
                             cross_region={"cell": "us", "context_id": "us-m002"})
    response = browser.send("POST", TURNS, body)
    assert response.status_code == 201  # the fake platform accepts; the real one decides
    sent = json.loads(ask.calls("/v1/turns")[0]["body"])
    assert sent == body


def test_p_cross_region_adds_the_second_exchange_in_its_own_header(browser, ask, keycloak):
    browser.sign_in()
    browser.send("POST", TURNS, browser.turn_body(cross_region={"cell": "us", "context_id": "us-m001"}))
    headers = ask.calls("/v1/turns")[0]["headers"]
    remote = jwt.decode(headers["x-ifp-remote-authorization"][7:], options={"verify_signature": False})
    assert remote["aud"] == "ifp-platform-us" and remote["azp"] == "ifp-portal-eu"
    exchanges = [form for path, form in keycloak.requests if form.get("grant_type", "").endswith("token-exchange")]
    assert [(f["audience"], f["scope"]) for f in exchanges][-2:] == [
        ("ifp-platform-eu", "ifp-aud-platform-eu"), ("ifp-platform-us", "ifp-aud-platform-us")]


@pytest.mark.parametrize("change", [
    {"question": ""}, {"question": "   "}, {"question": "x" * 2001}, {"agent": "wizard"},
    {"time": {"mode": "fixed"}}, {"time": {"mode": "yesterday"}}, {"shown_model_routes": ["cloud"]},
    {"build_if_missing": "yes"}, {"conversation_id": "cnv_short"}, {"context_id": "EU M001"},
    {"comment": "unknown field"}, {"cross_region": {"cell": "mars", "context_id": "us-m001"}},
])
def test_p30_a_wrong_shape_is_422_and_nothing_is_passed_on(browser, ask, change):
    browser.sign_in()
    response = browser.send("POST", TURNS, browser.turn_body(**change))
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
    assert ask.calls() == []


def test_p30_a_body_that_is_not_json_is_422(browser, ask):
    browser.sign_in()
    assert browser.send("POST", TURNS, raw=b"{not json").status_code == 422


def test_p36_a_body_over_64_kib_is_413(browser, ask):
    browser.sign_in()
    body = browser.turn_body(question="x" * (65 * 1024))
    response = browser.send("POST", TURNS, body)
    assert response.status_code == 413 and response.json()["error"]["code"] == "payload_too_large"
    assert ask.calls() == []


def test_question_of_exactly_the_limit_is_accepted(browser, ask):
    browser.sign_in()
    assert browser.send("POST", TURNS, browser.turn_body(question="q" * 2000)).status_code == 201


# ---------------------------------------------------------------- errors passed on (P28, P29)


@pytest.mark.parametrize("status, code", [(403, "not_entitled"), (409, "model_route_not_shown"),
                                          (503, "audit_unavailable"), (429, "too_many_turns"),
                                          (409, "conversation_pinned"), (403, "policy_denied")])
def test_p29_platform_errors_are_passed_on_unchanged(browser, ask, status, code):
    browser.sign_in()
    body = {"error": {"code": code, "message": "A sentence of the platform.", "audit_ref": "evt_" + "5" * 32}}
    ask.answers[("POST", "/v1/turns")] = (status, body)
    response = browser.send("POST", TURNS, browser.turn_body())
    assert response.status_code == status and response.json() == body
    from conversations.models import Conversation

    assert Conversation.objects.count() == 0


@pytest.mark.parametrize("how", ["down", "slow"])
def test_p28_ask_service_unreachable_or_too_slow_is_503(browser, ask, how):
    browser.sign_in()
    if how == "down":
        ask.down = True
    else:
        ask.slow_seconds = 11
    for response in (browser.get("/api/v1/contexts"), browser.send("POST", TURNS, browser.turn_body())):
        assert response.status_code == 503 and response.json()["error"]["code"] == "ask_service_unavailable"
    response, _ = stream(browser, f"{TURNS}/trn_{'a' * 32}/events")
    assert response.status_code == 503 and json.loads(response.content)["error"]["code"] == "ask_service_unavailable"


def test_keycloak_token_invalid_once_is_refreshed_exchanged_and_repeated_once(browser, ask, keycloak):
    browser.sign_in()
    ask.token_invalid_once = True
    keycloak.requests.clear()
    response = browser.get("/api/v1/contexts")
    assert response.status_code == 200
    grants = [f.get("grant_type") for p, f in keycloak.requests if p.endswith("/token")]
    assert grants == ["urn:ietf:params:oauth:grant-type:token-exchange", "refresh_token",
                      "urn:ietf:params:oauth:grant-type:token-exchange"]
    assert len(ask.calls("/v1/contexts")) == 2


def test_keycloak_token_invalid_twice_is_passed_on(browser, ask):
    browser.sign_in()
    body = {"error": {"code": "keycloak_token_invalid", "message": "x", "audit_ref": None}}
    ask.answers[("GET", "/v1/contexts")] = (401, body)
    response = browser.get("/api/v1/contexts")
    assert response.status_code == 401 and response.json() == body
    assert len(ask.calls("/v1/contexts")) == 2
    assert browser.get("/api/v1/me").json()["signed_in"] is True  # the platform's 401 does not end the web session


# ---------------------------------------------------------------- B7 browser headers never go upstream


def test_b7_platform_headers_from_the_browser_never_go_upstream(browser, ask):
    browser.sign_in()
    sent = {"Authorization": "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0.", "X-IFP-Assertion": "forged",
            "X-IFP-Approval": "forged", "X-IFP-Remote-Authorization": "Bearer forged",
            "X-IFP-Request-Id": "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"}
    browser.send("POST", TURNS, browser.turn_body(), **sent)
    browser.get("/api/v1/contexts", **sent)
    for call in ask.calls():
        headers = call["headers"]
        assert headers["x-ifp-assertion"] != "forged" and "x-ifp-approval" not in headers
        assert "x-ifp-remote-authorization" not in headers
        assert headers["authorization"] != sent["Authorization"]
        assert headers["x-ifp-request-id"] != sent["X-IFP-Request-Id"]
        assert "cookie" not in headers


# ---------------------------------------------------------------- contexts (P3, B5)


def test_p3_contexts_are_passed_through_with_last_used_added(browser, ask):
    browser.sign_in()
    body = browser.get("/api/v1/contexts").json()
    assert [item["context_id"] for item in body["items"]] == ["eu-m001", "eu-m002"]
    assert [item["last_used"] for item in body["items"]] == [False, False]
    call = ask.calls("/v1/contexts")[0]
    assert (assertion_of(call)["mth"], assertion_of(call)["pth"]) == ("GET", "/v1/contexts")
    assert person_token_of(call)["aud"] == "ifp-platform-eu"
    assert browser.send("PUT", "/api/v1/contexts/last", {"context_id": "eu-m002"}).json() == {"context_id": "eu-m002"}
    body = browser.get("/api/v1/contexts").json()
    assert [item["last_used"] for item in body["items"]] == [False, True]
    assert body["items"][1]["agents"][0]["model_route"]["route"] == "local"  # the rest unchanged


def test_b5_a_foreign_last_context_never_appears_in_the_list(browser, ask):
    browser.sign_in()
    assert browser.send("PUT", "/api/v1/contexts/last", {"context_id": "us-m001"}).status_code == 200
    body = browser.get("/api/v1/contexts").json()
    assert "us-m001" not in [item["context_id"] for item in body["items"]]
    assert not any(item["last_used"] for item in body["items"])


@pytest.mark.parametrize("body", [{"context_id": "EU"}, {"context_id": "eu-m001", "x": 1}, {}])
def test_last_context_shape_is_checked(browser, body):
    browser.sign_in()
    assert browser.send("PUT", "/api/v1/contexts/last", body).status_code == 422


def test_no_context_is_an_empty_list_not_an_error(browser, ask):
    browser.sign_in()
    ask.contexts = []
    assert browser.get("/api/v1/contexts").json() == {"items": [], "next_cursor": None}


def test_suggestions_are_passed_through(browser, ask):
    browser.sign_in()
    response = browser.get("/api/v1/contexts/eu-m001/suggestions")
    assert response.status_code == 200 and response.json()["items"][0]["id"] == "risk-q1"
    assert ask.calls()[-1]["path"] == "/v1/contexts/eu-m001/suggestions"
    assert browser.get("/api/v1/contexts/BAD ID/suggestions").status_code == 404


# ---------------------------------------------------------------- PRT-07 every call carries the person's token


def test_prt07_stream_cancel_follow_up_and_read_each_carry_the_persons_token(browser, ask):
    browser.sign_in()
    made = created_turn(browser)
    turn_id = made["turn_id"]
    response, _ = stream(browser, f"{TURNS}/{turn_id}/events")
    follow = created_turn(browser, conversation_id=made["conversation_id"])
    assert browser.send("POST", f"{TURNS}/{follow['turn_id']}/cancel").status_code == 200
    assert browser.get(f"{TURNS}/{turn_id}").status_code == 200
    seen = [(c["method"], c["path"]) for c in ask.calls()]
    assert seen == [("POST", "/v1/turns"), ("GET", f"/v1/turns/{turn_id}/events"), ("POST", "/v1/turns"),
                    ("POST", f"/v1/turns/{follow['turn_id']}/cancel"), ("GET", f"/v1/turns/{turn_id}")]
    for call in ask.calls():
        token = person_token_of(call)
        assert token["aud"] == "ifp-platform-eu" and token["sub"] == sub_of("rob.risk")
        claims = assertion_of(call)
        assert claims["mth"] == call["method"] and claims["pth"] == call["path"]
    tokens = [c["headers"]["authorization"] for c in ask.calls()]
    assert len(set(tokens)) == len(tokens)  # a new exchange for every call, never cached


def test_cancel_is_passed_through_and_updates_the_pointer(browser, ask):
    from conversations.models import TurnPointer

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    response = browser.send("POST", f"{TURNS}/{turn_id}/cancel")
    assert response.json() == {"turn_id": turn_id, "status": "cancelled"}
    assert TurnPointer.objects.get().status == "cancelled"
    again = browser.send("POST", f"{TURNS}/{turn_id}/cancel")
    assert again.status_code == 409 and again.json()["error"]["code"] == "turn_finished"


# ---------------------------------------------------------------- PRT-08 the platform is the barrier (B4, B12)


def test_prt08_another_persons_turn_is_refused_by_the_platform_and_relayed(browser, ask, keycloak, client):
    import fakes

    browser.sign_in("rob.risk")
    turn_id = created_turn(browser)["turn_id"]
    from django.test import Client

    other = fakes.Browser(Client(enforce_csrf_checks=True, raise_request_exception=False,
                                 headers={"host": "localhost:8080"}), keycloak)
    other.sign_in("clara.client")
    ask.requests.clear()
    read = other.get(f"{TURNS}/{turn_id}")
    events, _ = stream(other, f"{TURNS}/{turn_id}/events")
    missing = other.get(f"{TURNS}/trn_{'0' * 32}")
    for response in (read, events, missing):
        assert response.status_code == 404
        assert json.loads(response.content) == {"error": {"code": "not_found", "message": "Refused.",
                                                          "audit_ref": "evt_" + "9" * 32}}
    # the portal passed every one on: the platform answered, not Django
    assert [c["path"] for c in ask.calls()] == [f"/v1/turns/{turn_id}", f"/v1/turns/{turn_id}/events",
                                                f"/v1/turns/trn_{'0' * 32}"]
    assert all(person_token_of(c)["sub"] == sub_of("clara.client") for c in ask.calls())
    cancel = other.send("POST", f"{TURNS}/{turn_id}/cancel")
    assert cancel.status_code == 404


def test_p32_another_persons_conversation_is_404(browser, ask, keycloak):
    import fakes
    from django.test import Client

    browser.sign_in("rob.risk")
    made = created_turn(browser)
    other = fakes.Browser(Client(enforce_csrf_checks=True, raise_request_exception=False,
                                 headers={"host": "localhost:8080"}), keycloak)
    other.sign_in("clara.client")
    path = f"/api/v1/conversations/{made['conversation_id']}"
    assert other.get(path).status_code == 404
    assert other.send("PATCH", path, {"archived": True}).status_code == 404
    assert other.get("/api/v1/conversations").json()["items"] == []
    assert browser.get(path).status_code == 200


# ---------------------------------------------------------------- the event stream (P5, P6, PRT-12, P35)


def test_p5_the_event_stream_is_relayed_byte_for_byte_and_the_pointer_updated_at_done(browser, ask):
    from conversations.models import TurnPointer

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    response, raw = stream(browser, f"{TURNS}/{turn_id}/events")
    assert response.status_code == 200
    assert response["Content-Type"] == "text/event-stream; charset=utf-8"
    assert response["Cache-Control"] == "no-store" and response["X-Accel-Buffering"] == "no"
    assert re.fullmatch(r"[0-9a-f]{32}", response["X-IFP-Request-Id"])
    expected = b"retry: 2000\n\n" + b"".join(e.encode() for e in ask.events_of(ask.turns[turn_id])[:2]) \
        + b": keep-alive\n\n" + b"".join(e.encode() for e in ask.events_of(ask.turns[turn_id])[2:])
    assert raw == expected  # every byte, in order, keep-alive included
    events = parse(raw)
    assert [seq for seq, _, _ in events] == list(range(1, len(events) + 1)) and events[-1][1] == "done"
    pointer = TurnPointer.objects.get(turn_id=turn_id)
    assert pointer.status == "answered" and pointer.receipt_ref == events[-1][2]["receipt_ref"]


def test_p6_resume_with_last_event_id_opens_upstream_after_that_number(browser, ask):
    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    _, raw = stream(browser, f"{TURNS}/{turn_id}/events", headers={"Last-Event-ID": "5"})
    call = ask.calls(f"/v1/turns/{turn_id}/events")[-1]
    assert call["query"] == {"after": "5"} and call["headers"]["last-event-id"] == "5"
    assert [seq for seq, _, _ in parse(raw)][0] == 6
    _, raw = stream(browser, f"{TURNS}/{turn_id}/events?after=7", headers={"Last-Event-ID": "4"})
    assert ask.calls(f"/v1/turns/{turn_id}/events")[-1]["query"] == {"after": "4"}  # the header wins
    _, raw = stream(browser, f"{TURNS}/{turn_id}/events?after=7")
    assert ask.calls(f"/v1/turns/{turn_id}/events")[-1]["query"] == {"after": "7"}


@pytest.mark.parametrize("bad", ["?after=x", "?after=-1", "?other=1", "?after=1234567890"])
def test_a_malformed_resume_point_is_422(browser, ask, bad):
    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    response, _ = stream(browser, f"{TURNS}/{turn_id}/events{bad}")
    assert response.status_code == 422


def test_prt12_a_stream_of_1000_events_dropped_and_resumed_arrives_in_order_and_is_not_stored(browser, ask):
    from django.db import connection

    browser.sign_in()
    ask.event_count = 1000
    turn_id = created_turn(browser)["turn_id"]
    first, raw1 = stream(browser, f"{TURNS}/{turn_id}/events",
                         stop=lambda got: re.search(rb"id: 500\nevent: [a-z]+\ndata: [^\n]*\n\n", got) is not None)
    events1 = parse(raw1)
    last = events1[-1][0]
    assert 500 <= last < 1000
    second, raw2 = stream(browser, f"{TURNS}/{turn_id}/events", headers={"Last-Event-ID": str(last)})
    events2 = parse(raw2)
    seqs = [seq for seq, _, _ in events1] + [seq for seq, _, _ in events2]
    assert seqs == list(range(1, 1001))  # all, in order, none repeated, none missing
    assert events2[-1][1] == "done"
    assert ask.calls(f"/v1/turns/{turn_id}/events")[-1]["query"] == {"after": str(last)}
    dump = table_dump(connection)
    assert "step 499" not in dump and ANSWER_MARKER not in dump and FACT_VALUE not in dump


def test_p35_a_silent_upstream_ends_with_one_stream_interrupted_event_without_id(browser, ask, ifp_settings):
    browser.sign_in()
    ifp_settings(stream_silence_seconds=0.3)
    ask.stream_mode = {"hang_after": 4}
    turn_id = created_turn(browser)["turn_id"]
    response, raw = stream(browser, f"{TURNS}/{turn_id}/events")
    events = parse(raw)
    assert [seq for seq, _, _ in events[:-1]] == [1, 2, 3, 4]
    seq, kind, data = events[-1]
    assert seq is None and kind == "error" and b"\nid:" not in raw.split(b"event: error")[1]
    assert data["code"] == "stream_interrupted" and data["fatal"] is False and data["seq"] is None
    assert data["turn_id"] == turn_id and data["audit_ref"] is None and data["can_build"] is False
    assert ask.streams_closed >= 1


@pytest.mark.parametrize("mode", [{"break_after": 3}, {"close_after": 3}])
def test_a_broken_or_ended_upstream_without_done_is_stream_interrupted(browser, ask, mode):
    browser.sign_in()
    ask.stream_mode = mode
    turn_id = created_turn(browser)["turn_id"]
    _, raw = stream(browser, f"{TURNS}/{turn_id}/events")
    events = parse(raw)
    assert events[-1][1] == "error" and events[-1][2]["code"] == "stream_interrupted"
    from conversations.models import TurnPointer

    assert TurnPointer.objects.get().status == "running"  # nothing learnt, nothing written


def test_the_browser_going_away_closes_the_upstream_stream(browser, ask):
    """The relay generator itself: closed early (as Django does when the browser goes away), it
    closes the upstream stream. The run on the platform is not touched."""
    from ask import stream as stream_module
    from platform_client import ask as ask_client

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    ask.stream_mode = {"hang_after": 3}

    async def run():
        from accounts import tokens
        from asgiref.sync import sync_to_async
        from django.test import RequestFactory

        request = RequestFactory().get("/")
        from accounts.models import WebSession

        request.web_session = await sync_to_async(WebSession.objects.get)()
        bearer = await sync_to_async(tokens.platform_token)(request)
        upstream = await ask_client.open_stream(f"/v1/turns/{turn_id}/events", bearer=bearer, after=None)
        relay = stream_module.relay(upstream, turn_id, sub_of("rob.risk"))
        first = await relay.__anext__()
        await relay.aclose()
        return first

    closed_before = ask.streams_closed
    assert asyncio.run(run()) == b"retry: 2000\n\n"
    assert ask.streams_closed == closed_before + 1
    assert [c["method"] for c in ask.calls() if "cancel" in c["path"]] == []


def test_errors_before_the_stream_are_json(browser, ask):
    browser.sign_in()
    response, body = stream(browser, f"{TURNS}/trn_{'b' * 32}/events")
    assert response.status_code == 404 and json.loads(body)["error"]["code"] == "not_found"
    response, body = stream(browser, f"{TURNS}/not-a-turn/events")
    assert response.status_code == 404


# ---------------------------------------------------------------- reading a turn (B3)


def test_reading_a_turn_wraps_the_platforms_body_and_writes_the_pointer(browser, ask):
    from conversations.models import TurnPointer

    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    body = browser.get(f"{TURNS}/{turn_id}").json()
    assert set(body) == {"turn", "pinned", "feedback"} and body["pinned"] is False and body["feedback"] is None
    assert body["turn"] == ask.stored_turn(ask.turns[turn_id])
    pointer = TurnPointer.objects.get()
    assert pointer.status == "answered" and pointer.receipt_ref == body["turn"]["receipt"]["audit_ref"]


def test_b3_no_platform_answer_is_cached(browser, ask):
    browser.sign_in()
    turn_id = created_turn(browser)["turn_id"]
    assert browser.get(f"{TURNS}/{turn_id}").status_code == 200
    assert browser.get(f"{TURNS}/{turn_id}").status_code == 200
    assert len(ask.calls(f"/v1/turns/{turn_id}")) == 2
    ask.down = True
    response = browser.get(f"{TURNS}/{turn_id}")
    assert response.status_code == 503 and "turn" not in response.json()


# ---------------------------------------------------------------- PRT-10 nothing a person typed is stored (B2)


def table_dump(connection) -> str:
    out = []
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        for (table,) in cursor.fetchall():
            cursor.execute(f'SELECT * FROM "{table}"')
            for row in cursor.fetchall():
                out.append(" | ".join(str(bytes(v)) if isinstance(v, (bytes, memoryview)) else str(v) for v in row))
    return "\n".join(out)


def test_prt10_after_a_full_turn_no_table_holds_question_answer_or_fact_and_the_title_is_generated(browser, ask, capsys):
    from django.db import connection

    browser.sign_in()
    made = created_turn(browser)
    stream(browser, f"{TURNS}/{made['turn_id']}/events")
    follow = created_turn(browser, conversation_id=made["conversation_id"])
    browser.send("POST", f"{TURNS}/{follow['turn_id']}/cancel")
    browser.get(f"{TURNS}/{made['turn_id']}")
    browser.get("/api/v1/conversations")
    dump = table_dump(connection)
    for marker in (QUESTION_MARKER, "largest factor exposures", ANSWER_MARKER, FACT_VALUE, "Value exposure"):
        assert marker not in dump
    title = browser.get("/api/v1/conversations").json()["items"][0]["title"]
    assert title == f"Risk agent - Mandate M-EU-001 (EU) - {title_date()}"
    logs = capsys.readouterr().out
    for marker in (QUESTION_MARKER, ANSWER_MARKER, FACT_VALUE, "eyJ", "demo-portal-eu-secret"):
        assert marker not in logs


# ---------------------------------------------------------------- the conversation index (7.5)


def test_conversations_list_detail_archive_and_pages(browser, ask):
    browser.sign_in()
    first = created_turn(browser)
    created_turn(browser, conversation_id=first["conversation_id"])
    second = created_turn(browser, context_id="eu-m002")
    items = browser.get("/api/v1/conversations").json()
    assert [i["conversation_id"] for i in items["items"]] == [second["conversation_id"], first["conversation_id"]]
    assert items["items"][1]["turn_count"] == 2 and items["next_cursor"] is None
    assert items["items"][0]["title"] == f"Risk agent - Mandate M-EU-002 (EU) - {title_date()}"
    page = browser.get("/api/v1/conversations?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    rest = browser.get("/api/v1/conversations?limit=1&cursor=" + page["next_cursor"]).json()
    assert [i["conversation_id"] for i in rest["items"]] == [first["conversation_id"]] and rest["next_cursor"] is None
    only = browser.get("/api/v1/conversations?context_id=eu-m002").json()["items"]
    assert [i["conversation_id"] for i in only] == [second["conversation_id"]]
    detail = browser.get(f"/api/v1/conversations/{first['conversation_id']}").json()
    assert [t["seq"] for t in detail["turns"]] == [1, 2] and detail["turns"][0]["pinned"] is False
    assert set(detail["turns"][0]) == {"turn_id", "seq", "status", "receipt_ref", "created_at", "pinned"}
    archived = browser.send("PATCH", f"/api/v1/conversations/{first['conversation_id']}", {"archived": True}).json()
    assert archived["archived"] is True and "turns" not in archived
    assert [i["conversation_id"] for i in browser.get("/api/v1/conversations").json()["items"]] == [
        second["conversation_id"]]
    assert [i["conversation_id"] for i in browser.get("/api/v1/conversations?archived=true").json()["items"]] == [
        first["conversation_id"]]


@pytest.mark.parametrize("query", ["?archived=maybe", "?limit=0", "?limit=201", "?limit=x", "?cursor=%%%"])
def test_conversation_list_queries_are_checked(browser, query):
    browser.sign_in()
    assert browser.get("/api/v1/conversations" + query).status_code == 422


def test_archive_body_is_strict(browser, ask):
    browser.sign_in()
    made = created_turn(browser)
    path = f"/api/v1/conversations/{made['conversation_id']}"
    assert browser.send("PATCH", path, {"archived": "yes"}).status_code == 422
    assert browser.send("PATCH", path, {"archived": True, "title": "mine"}).status_code == 422
