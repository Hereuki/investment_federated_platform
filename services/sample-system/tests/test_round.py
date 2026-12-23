"""One round through a fake door (api/sample-system.md, section 4; test S1 of section 7)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from conftest import CONTRACT, error


def run(coro):
    return asyncio.run(coro)


def test_s1_a_round_makes_the_four_calls_in_order_each_with_a_fresh_assertion(system, door):
    result = run(system.round())
    assert result.facts == 3 and len(result.envelopes) == 2 and result.session_id == door.sid
    assert [(call["method"], call["path"]) for call in door.calls] == [
        ("POST", "/realms/ifp/protocol/openid-connect/token"),
        ("POST", "/session/v1/system-sessions"),
        ("POST", f"/v1/{CONTRACT}/funds_by_domicile"),
        ("POST", f"/v1/{CONTRACT}/fund_regulation"),
        ("GET", "/v1/keys/envelope"),
    ]
    signed = door.calls[1:]
    # pth is the path the forwarded service sees; aud the forwarded service.
    assert [(call["audience"], call["pth"]) for call in signed] == [
        ("session-service", "/v1/system-sessions"),
        ("systems-query", f"/v1/{CONTRACT}/funds_by_domicile"),
        ("systems-query", f"/v1/{CONTRACT}/fund_regulation"),
        ("systems-query", "/v1/keys/envelope"),
    ]
    assert len({call["jti"] for call in signed}) == 4
    assert all(body["build"]["wall_scope"] == "eu-public" for body in result.envelopes)


def test_the_envelope_key_is_fetched_once_and_kept(system, door):
    run(system.round())
    run(system.round())
    assert [call["path"] for call in door.calls].count("/v1/keys/envelope") == 1
    # Every round signs in again and gets a new session: no token is kept between rounds.
    assert [call["path"] for call in door.calls].count("/realms/ifp/protocol/openid-connect/token") == 2
    assert [call["path"] for call in door.calls].count("/session/v1/system-sessions") == 2


@pytest.mark.parametrize("path,answer,step,code", [
    ("/realms/ifp/protocol/openid-connect/token",
     httpx.Response(401, json={"error": "unauthorized_client"}), 1, "keycloak_unauthorized_client"),
    ("/realms/ifp/protocol/openid-connect/token", httpx.Response(502), 1, "token_refused_502"),
    ("/realms/ifp/protocol/openid-connect/token", httpx.Response(200, json={}), 1, "token_missing"),
    ("/session/v1/system-sessions", error(403, "system_key_mismatch"), 2, "system_key_mismatch"),
    ("/session/v1/system-sessions", error(503, "policy_unavailable"), 2, "policy_unavailable"),
    ("/session/v1/system-sessions", httpx.Response(404), 2, "session_refused_404"),
    (f"/v1/{CONTRACT}/funds_by_domicile", error(503, "build_unavailable"), 3, "build_unavailable"),
    (f"/v1/{CONTRACT}/fund_regulation", error(404, "not_found"), 4, "not_found"),
    ("/v1/keys/envelope", error(403, "caller_not_allowed"), 5, "caller_not_allowed"),
])
def test_a_failed_step_ends_the_round_with_its_code(system, door, path, answer, step, code):
    from app.door import StepFailed

    door.answer[path] = answer
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (step, code)


def test_the_door_cannot_be_reached(system, door):
    from app.door import StepFailed

    door.down = True
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (1, "door_unreachable")


def test_a_session_that_is_not_the_no_wall_scope_is_not_used(system, door):
    from app.door import StepFailed

    door.scope = "eu-m001"
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (2, "session_not_public")
    assert not [call for call in door.calls if call["path"].startswith("/v1/")]


def test_an_envelope_that_does_not_verify_is_refused(system, door):
    from app.door import StepFailed

    door.tamper = True
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (5, "envelope_invalid")


def test_an_envelope_signed_by_another_key_is_refused(system, door):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from app.door import StepFailed

    run(system.round())                        # the key is fetched and kept
    door.envelope_key = Ed25519PrivateKey.generate()
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (5, "envelope_invalid")


def test_an_envelope_of_a_walled_build_is_refused(system, door, monkeypatch):
    from app.door import StepFailed

    original = door.operation

    def walled(request, name):
        door.scope = "eu-m001"
        try:
            return original(request, name)
        finally:
            door.scope = "eu-public"

    monkeypatch.setattr(door, "operation", walled)
    with pytest.raises(StepFailed) as failed:
        run(system.round())
    assert (failed.value.step, failed.value.code) == (5, "envelope_not_public")


def test_an_answer_that_carries_a_value_as_code_is_not_taken():
    from app.door import error_code

    assert error_code(httpx.Response(403, json={"error": {"code": "Atlas Europe Equity Fund"}}), "x") == "x_403"
    assert error_code(httpx.Response(403, json={"error": {"code": "not_found"}}), "x") == "not_found"
    assert error_code(httpx.Response(500, text="<html>"), "operation_refused") == "operation_refused_500"


def test_the_us_cell_asks_the_us_questions():
    from app.door import PARAMETERS

    assert PARAMETERS["us"] == (("funds_by_domicile", {"jurisdiction": "JUR-US"}),
                                ("fund_regulation", {"fund": "FND-US-0001"}))
