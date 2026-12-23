"""The steward and oversight relay (docs/contracts/api/portal.md, 7.7; test case PRT-23, branch 31):
passed to ask-service like any other call, path for path, with the portal's assertion and the
person's exchanged token; the answer unchanged; nothing stored; the portal holds no approval state.
"""

import json

import jwt
import pytest


def upstream(ask, prefix=("/v1/steward", "/v1/oversight")):
    return [c for c in ask.calls() if c["path"].startswith(prefix)]


def test_prt23_steward_and_oversight_calls_are_passed_to_ask_service(browser, ask):
    browser.sign_in()
    ask.answers[("GET", "/v1/steward/glossary")] = (200, {"items": [], "next_cursor": None})
    ask.answers[("POST", "/v1/oversight/approvals")] = (201, {"approval_id": "apr_" + "1" * 32})
    assert browser.get("/api/v1/steward/glossary?limit=5").status_code == 200
    assert browser.send("POST", "/api/v1/oversight/approvals", {"kind": "restriction"}).status_code == 201
    calls = upstream(ask)
    assert [c["query"] for c in calls][0] == {"limit": "5"}
    assert [c["path"] for c in calls] == ["/v1/steward/glossary", "/v1/oversight/approvals"]


def test_prt23_the_credentials_are_the_assertion_and_the_exchanged_token(browser, ask):
    browser.sign_in("carl.compliance")
    ask.answers[("GET", "/v1/oversight/approvals")] = (200, {"items": [], "next_cursor": None})
    browser.get("/api/v1/oversight/approvals", X_Custom="from-the-browser", Authorization="Bearer browser")
    (call,) = upstream(ask)
    assertion = jwt.decode(call["headers"]["x-ifp-assertion"], options={"verify_signature": False})
    assert (assertion["iss"], assertion["aud"], assertion["pth"]) == ("portal", "ask-service", "/v1/oversight/approvals")
    person = jwt.decode(call["headers"]["authorization"][7:], options={"verify_signature": False})
    assert person["aud"] == "ifp-platform-eu" and person["preferred_username"] == "carl.compliance"
    assert "x-custom" not in call["headers"]


def test_prt23_the_body_goes_on_byte_for_byte(browser, ask):
    browser.sign_in("carl.compliance")
    ask.answers[("POST", "/v1/oversight/restrictions")] = (201, {"status": "pending"})
    raw = json.dumps({"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}], "reason_code": "inside_information"},
                     indent=1).encode()
    assert browser.send("POST", "/api/v1/oversight/restrictions", raw=raw).status_code == 201
    assert upstream(ask)[0]["body"] == raw


def test_prt23_delete_with_its_query_and_a_glossary_term_with_a_colon(browser, ask):
    browser.sign_in("cora.compliance")
    path = "/v1/oversight/restrictions/rst_" + "3" * 32
    ask.answers[("DELETE", path)] = (201, {"kind": "restriction_remove"})
    ask.answers[("GET", "/v1/steward/glossary/ifp:Issuer")] = (200, {"term": "ifp:Issuer"})
    response = browser.send("DELETE", "/api" + path + "?reason_code=correction")
    assert response.status_code == 201 and response.json() == {"kind": "restriction_remove"}
    assert browser.get("/api/v1/steward/glossary/ifp:Issuer").json() == {"term": "ifp:Issuer"}
    calls = upstream(ask)
    assert (calls[0]["method"], calls[0]["query"]) == ("DELETE", {"reason_code": "correction"})
    assert calls[1]["path"] == "/v1/steward/glossary/ifp:Issuer"


def test_prt23_a_repeated_query_parameter_is_kept(browser, ask):
    browser.sign_in("stella.steward")
    ask.answers[("GET", "/v1/steward/builds")] = (200, {"items": [], "next_cursor": None})
    browser.get("/api/v1/steward/builds?status=live&status=building")
    (call,) = upstream(ask)
    assert call["raw_query"] == b"status=live&status=building"


@pytest.mark.parametrize("status,code", [(403, "same_person"), (403, "fresh_sign_in_required"),
                                         (503, "oversight_service_unavailable"), (409, "approval_not_pending")])
def test_prt23_an_error_answer_is_passed_on_unchanged(browser, ask, status, code):
    browser.sign_in("carl.compliance")
    path = "/v1/oversight/approvals/apr_" + "1" * 32 + "/decision"
    body = {"error": {"code": code, "message": "As the platform said it.", "audit_ref": "evt_" + "2" * 32}}
    ask.answers[("POST", path)] = (status, body)
    response = browser.send("POST", "/api" + path, {"decision": "approve"})
    assert response.status_code == status and response.json() == body


def test_prt23_a_changing_call_needs_the_csrf_header(browser, ask):
    browser.sign_in("carl.compliance")
    response = browser.send("POST", "/api/v1/oversight/approvals", {"kind": "erasure"}, csrf=False)
    assert response.status_code == 403 and response.json()["error"]["code"] == "csrf_failed"
    response = browser.send("DELETE", "/api/v1/oversight/restrictions/rst_" + "1" * 32, csrf=False)
    assert response.status_code == 403
    assert upstream(ask) == []


def test_prt23_without_a_web_session_nothing_is_relayed(browser, ask):
    response = browser.get("/api/v1/steward/glossary")
    assert response.status_code == 401 and response.json()["error"]["code"] == "unauthenticated"
    assert upstream(ask) == []


def test_prt23_ask_service_down(browser, ask):
    browser.sign_in("stella.steward")
    ask.down = True
    response = browser.get("/api/v1/steward/contracts")
    assert response.status_code == 503 and response.json()["error"]["code"] == "ask_service_unavailable"


def test_prt23_the_relay_uses_the_relay_time_limit(browser, ask, monkeypatch):
    from platform_client import ask as client

    seen = {}
    original = client.call

    def spy(*args, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        return original(*args, **kwargs)

    monkeypatch.setattr(client, "call", spy)
    browser.sign_in("stella.steward")
    ask.answers[("GET", "/v1/steward/contracts")] = (200, {"items": [], "next_cursor": None})
    browser.get("/api/v1/steward/contracts")
    assert seen["timeout"] == 150


def test_prt23_nothing_of_a_relayed_call_is_stored(browser, ask):
    from django.apps import apps

    browser.sign_in("carl.compliance")
    counts = {model._meta.label: model.objects.count() for model in apps.get_models()
              if model._meta.app_label in ("conversations", "library", "feedback", "contexts")}
    ask.answers[("POST", "/v1/oversight/approvals")] = (201, {"approval_id": "apr_" + "1" * 32})
    browser.send("POST", "/api/v1/oversight/approvals", {"kind": "erasure"})
    after = {model._meta.label: model.objects.count() for model in apps.get_models()
             if model._meta.app_label in ("conversations", "library", "feedback", "contexts")}
    assert after == counts


@pytest.mark.parametrize("path", ["/api/v1/steward/a/../b", "/api/v1/steward/a%zz", "/api/v1/steward/" + "a" * 201,
                                  "/api/v1/oversight/a b"])
def test_prt23_a_relay_path_outside_the_allowed_set_is_404(browser, ask, path):
    browser.sign_in()
    assert browser.get(path).status_code == 404
    assert upstream(ask) == []


def test_prt23_another_method_is_405(browser):
    browser.sign_in()
    assert browser.send("PUT", "/api/v1/steward/glossary", {}).status_code == 405


def test_each_relay_operation_has_its_own_operation_id():
    from portal.api import api

    schema = api.get_openapi_schema()
    ids = [operation["operationId"] for item in schema["paths"].values() for operation in item.values()
           if isinstance(operation, dict) and "operationId" in operation]
    assert len(ids) == len(set(ids))
    for area, module in (("steward", "stewardship"), ("oversight", "oversight")):
        for method in ("get", "post", "delete"):
            assert f"{module}_api_{area}_{method}" in ids
