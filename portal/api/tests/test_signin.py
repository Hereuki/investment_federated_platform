"""Sign-in, the web session, cookies, CSRF, refresh and sign-out (docs/contracts/api/portal.md, 5).

Test plan cases (docs/test-plans/portal-backend.md): PRT-01 to PRT-05, PRT-13, PRT-14, PRT-19,
PRT-20, PRT-24; contract cases P1, P2, P8, P9, P20 to P27, B1, B8.
"""

import datetime
import json
import subprocess
import sys
import time
import urllib.parse

import pytest

from fakes import JWT_SHAPE, sub_of

SESSION, CSRF, LOGIN = "ifp_eu_session", "ifp_eu_csrf", "ifp_eu_login"


def set_cookie_header(response, name: str) -> str:
    return response.cookies[name].output(header="").strip()


def session_row():
    from accounts.models import WebSession

    rows = list(WebSession.objects.all())
    assert len(rows) == 1, rows
    return rows[0]


# ---------------------------------------------------------------- PRT-01 sign-in (P1)


def test_prt01_login_sends_the_browser_to_keycloak_with_pkce_and_a_sealed_login_cookie(browser):
    response = browser.get("/api/v1/auth/login?next=/ask")
    assert response.status_code == 302
    location = urllib.parse.urlsplit(response["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == \
        "http://localhost:8082/realms/ifp/protocol/openid-connect/auth"
    names = [name for name, _ in urllib.parse.parse_qsl(location.query)]
    assert names == ["response_type", "client_id", "redirect_uri", "scope", "state", "nonce", "code_challenge",
                     "code_challenge_method"]
    query = dict(urllib.parse.parse_qsl(location.query))
    assert query["client_id"] == "ifp-portal-eu" and query["response_type"] == "code" and query["scope"] == "openid"
    assert query["redirect_uri"] == "http://localhost:8080/api/v1/auth/callback"
    assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
    assert "prompt" not in query
    cookie = set_cookie_header(response, LOGIN)
    for part in ("HttpOnly", "SameSite=Lax", "Path=/api/v1/auth", "Max-Age=600"):
        assert part in cookie
    assert "Domain" not in cookie and "Secure" not in cookie
    value = response.cookies[LOGIN].value
    assert query["state"] not in value and query["nonce"] not in value  # sealed, not readable


def test_prt01_fresh_asks_keycloak_for_the_password_again(browser):
    browser.sign_in()
    again = browser.get("/api/v1/auth/login?fresh=1&next=/steward")
    assert again.status_code == 302 and "prompt=login" in again["Location"]


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_prt25_lang_is_sent_to_keycloak_as_ui_locales(browser, lang):
    """Branch 56a (web.md 4.4): the sign-in page of Keycloak in the language of the portal."""
    response = browser.get(f"/api/v1/auth/login?next=/ask&lang={lang}")
    assert response.status_code == 302
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(response["Location"]).query))
    assert query["ui_locales"] == lang


@pytest.mark.parametrize("lang", ["de", "fr-CA", "fr&x=1", ""])
def test_prt25_any_other_lang_is_ignored(browser, lang):
    response = browser.get("/api/v1/auth/login?next=/ask&lang=" + urllib.parse.quote(lang))
    assert response.status_code == 302
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(response["Location"]).query))
    assert "ui_locales" not in query and "x" not in query


def test_prt01_a_signed_in_browser_goes_straight_to_next(browser):
    browser.sign_in()
    response = browser.get("/api/v1/auth/login?next=/history")
    assert response.status_code == 302 and response["Location"] == "/history"


def test_prt01_the_callback_makes_a_server_side_session_and_one_cookie_named_for_the_cell(browser, keycloak):
    done = browser.sign_in(next_path="/ask")
    assert done["Location"] == "/ask"
    row = session_row()
    assert row.user_sub == sub_of("rob.risk") and row.username == "rob.risk" and row.display_name == "Rob Risk"
    assert row.job_roles == ["risk-analyst"]
    cookie = set_cookie_header(done, SESSION)
    for part in ("HttpOnly", "SameSite=Lax", "Path=/api", "Max-Age=28800"):
        assert part in cookie
    assert "Domain" not in cookie and "Secure" not in cookie
    value = done.cookies[SESSION].value
    assert len(value) == 43 and JWT_SHAPE.search(value) is None
    import hashlib

    assert row.session_key == hashlib.sha256(value.encode()).hexdigest() and row.session_key != value
    csrf = set_cookie_header(done, CSRF)
    assert "HttpOnly" not in csrf and "SameSite=Lax" in csrf and "Path=/" in csrf and "Max-Age=28800" in csrf
    assert done.cookies[LOGIN]["max-age"] == 0  # the sign-in in progress is gone
    session_cookies = [name for name in done.cookies if name.endswith("_session")]
    assert session_cookies == [SESSION]
    assert (row.expires_at - row.created_at) == datetime.timedelta(seconds=28800)


def test_prt01_every_sign_in_makes_a_new_session_key_and_deletes_the_old_session(browser, keycloak):
    browser.sign_in()
    first = session_row().session_key
    start = browser.get("/api/v1/auth/login?fresh=1&next=/ask")  # a fresh sign-in of the same browser
    back = urllib.parse.urlsplit(keycloak.authorize(start["Location"]))
    assert browser.get(back.path + "?" + back.query)["Location"] == "/ask"
    assert session_row().session_key != first  # one row: the old one is gone


# ---------------------------------------------------------------- PRT-02 stored tokens (B8)


def test_prt02_the_token_columns_hold_no_readable_token(browser, keycloak):
    from accounts import crypto

    browser.sign_in()
    row = session_row()
    stored = [bytes(row.access_token_enc), bytes(row.refresh_token_enc)]
    for blob in stored:
        assert b"eyJ" not in blob and JWT_SHAPE.search(blob.decode("latin-1")) is None
        assert all(token.encode() not in blob for token in keycloak.issued)
    access = crypto.open_token(row.access_token_enc, row.session_key, "access_token_enc")
    assert access in keycloak.issued  # it is the real token, encrypted
    # bound to its row and column: moved elsewhere it does not decrypt
    assert crypto.open_token(row.access_token_enc, row.session_key, "refresh_token_enc") is None
    assert crypto.open_token(row.access_token_enc, "0" * 64, "access_token_enc") is None
    assert row.access_token_enc[:12] != row.refresh_token_enc[:12]  # a fresh nonce each
    for value in (row.session_key, row.user_sub, row.username, row.display_name, json.dumps(row.job_roles)):
        assert JWT_SHAPE.search(value or "") is None


# ---------------------------------------------------------------- PRT-03 no token to the browser (B1)


def all_text(response) -> str:
    parts = [f"{key}: {value}" for key, value in response.items()]
    parts += [morsel.output() for morsel in response.cookies.values()]
    if getattr(response, "streaming", False):
        parts.append("<stream>")
    else:
        parts.append(response.content.decode("utf-8", "replace"))
    return "\n".join(parts)


def test_prt03_no_token_reaches_the_browser_in_any_body_header_cookie_or_address(browser, keycloak, ask):
    browser.sign_in()
    browser.get("/api/v1/me")
    browser.get("/api/v1/contexts")
    created = browser.send("POST", "/api/v1/turns", browser.turn_body())
    turn_id = created.json()["turn_id"]
    browser.get(f"/api/v1/turns/{turn_id}")
    browser.get("/api/v1/conversations")
    browser.send("POST", f"/api/v1/turns/{turn_id}/cancel")
    browser.get("/api/v1/auth/login?fresh=1")
    browser.send("POST", "/api/v1/auth/logout")
    assert len(keycloak.issued) >= 6  # sign-in, refresh token, ID token, exchanged tokens
    for response in browser.responses:
        text = all_text(response)
        assert JWT_SHAPE.search(text) is None, text[:200]
        for token in keycloak.issued:
            assert token not in text


# ---------------------------------------------------------------- PRT-04 CSRF (P21)


@pytest.mark.parametrize("how", ["none", "wrong", "foreign origin"])
def test_prt04_a_changing_request_without_the_right_csrf_token_is_refused(browser, ask, how):
    browser.sign_in()
    headers = {"none": {}, "wrong": {"X-CSRFToken": "x" * 32},
               "foreign origin": {"X-CSRFToken": browser.csrf, "Origin": "http://evil.example"}}[how]
    response = browser.send("POST", "/api/v1/turns", browser.turn_body(), csrf=False, **headers)
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "csrf_failed", "message": response.json()["error"]["message"],
                                         "audit_ref": None}}
    assert ask.calls() == []


@pytest.mark.parametrize("method, path", [("PUT", "/api/v1/contexts/last"), ("PATCH", "/api/v1/conversations/x"),
                                          ("POST", "/api/v1/auth/logout"), ("DELETE", "/api/v1/library/pins/x")])
def test_prt04_every_changing_method_needs_the_csrf_header(browser, method, path):
    browser.sign_in()
    assert browser.send(method, path, {}, csrf=False).status_code == 403


def test_prt04_the_right_token_and_the_portals_own_origin_pass(browser, ask):
    browser.sign_in()
    response = browser.send("POST", "/api/v1/turns", browser.turn_body(), Origin="http://localhost:8080")
    assert response.status_code == 201


def test_me_always_sets_the_csrf_cookie_signed_in_or_not(client):
    response = client.get("/api/v1/me")
    assert response.status_code == 200 and CSRF in response.cookies
    body = response.json()
    assert body["signed_in"] is False and body["user"] is None and body["session"] is None
    assert body["areas"] == {"steward": False, "oversight": False}
    assert body["csrf"] == {"cookie": CSRF, "header": "X-CSRFToken"} and body["sign_in_url"] == "/api/v1/auth/login"
    assert body["cells"] == [{"cell": "eu", "region": "EU", "url": "http://localhost:8080", "current": True},
                             {"cell": "us", "region": "US", "url": "http://localhost:8081", "current": False}]


def test_me_signed_in_shows_the_display_copy(browser):
    browser.sign_in()
    body = browser.get("/api/v1/me").json()
    assert body["signed_in"] is True and body["cell"] == "eu" and body["region"] == "EU"
    assert body["user"] == {"sub": sub_of("rob.risk"), "username": "rob.risk", "display_name": "Rob Risk",
                            "job_roles": ["risk-analyst"]}
    assert set(body["session"]) == {"auth_time", "idle_expires_at", "expires_at"}
    assert body["areas"] == {"steward": False, "oversight": False}


def test_me_areas_are_a_hint_from_the_job_roles(browser):
    browser.sign_in("carl.compliance")
    assert browser.get("/api/v1/me").json()["areas"] == {"steward": True, "oversight": True}


# ---------------------------------------------------------------- PRT-05 no session (P20)


DATA_PATHS = [("GET", "/api/v1/contexts"), ("GET", "/api/v1/contexts/eu-m001/suggestions"),
              ("GET", "/api/v1/turns/trn_" + "a" * 32), ("GET", "/api/v1/turns/trn_" + "a" * 32 + "/events"),
              ("GET", "/api/v1/conversations"), ("GET", "/api/v1/library/pins"), ("GET", "/api/v1/steward/glossary"),
              ("POST", "/api/v1/turns"), ("GET", "/api/openapi.json")]


@pytest.mark.parametrize("method, path", DATA_PATHS)
@pytest.mark.parametrize("cookie", [None, "unknown", "malformed"])
def test_prt05_no_cookie_or_an_unknown_one_is_401_and_nothing_is_passed_on(browser, ask, method, path, cookie):
    browser.get("/api/v1/me")  # the CSRF cookie, so that only the session is missing
    if cookie == "unknown":
        browser.client.cookies[SESSION] = "A" * 43
    elif cookie == "malformed":
        browser.client.cookies[SESSION] = "not a session"
    response = browser.send(method, path, {}) if method == "POST" else browser.get(path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert ask.calls() == []


# ---------------------------------------------------------------- PRT-14 ended sessions (P20)


@pytest.mark.parametrize("what", ["idle 31 minutes", "8 hours old"])
def test_prt14_an_ended_session_is_deleted_and_answered_401(browser, ask, what):
    from ifp_common import clock

    from accounts.models import WebSession

    browser.sign_in()
    row = session_row()
    if what == "idle 31 minutes":
        later = row.last_seen_at + datetime.timedelta(minutes=31)
    else:
        later = row.created_at + datetime.timedelta(hours=8)
        # used every few minutes all day: never idle
        WebSession.objects.update(last_seen_at=later - datetime.timedelta(minutes=5))
    clock.freeze(later)
    response = browser.get("/api/v1/contexts")
    assert response.status_code == 401 and response.json()["error"]["code"] == "unauthenticated"
    assert response.cookies[SESSION]["max-age"] == 0  # the cookie is cleared
    assert WebSession.objects.count() == 0 and ask.calls() == []
    assert browser.get("/api/v1/me").json()["signed_in"] is False


def test_prt14_a_session_in_use_lives_on_and_last_seen_is_written_at_most_once_a_minute(browser, ask):
    from ifp_common import clock

    browser.sign_in()
    start = session_row().last_seen_at
    clock.freeze(start + datetime.timedelta(seconds=30))
    assert browser.get("/api/v1/conversations").status_code == 200
    assert session_row().last_seen_at == start
    clock.freeze(start + datetime.timedelta(minutes=29))
    assert browser.get("/api/v1/conversations").status_code == 200
    assert session_row().last_seen_at == start + datetime.timedelta(minutes=29)
    clock.freeze(start + datetime.timedelta(minutes=58))  # 29 minutes after the last use
    assert browser.get("/api/v1/conversations").status_code == 200


# ---------------------------------------------------------------- PRT-13 refresh (P8, P26, P27)


def test_prt13_an_access_token_about_to_end_is_refreshed_once_then_exchanged(browser, keycloak, ask):
    from accounts import sessions
    from accounts.models import WebSession

    browser.sign_in()
    before, refresh_before = sessions.stored_tokens(session_row())
    WebSession.objects.update(access_expires_at=session_row().access_expires_at.replace(year=2000))
    keycloak.requests.clear()
    assert browser.get("/api/v1/contexts").status_code == 200
    grants = [form.get("grant_type") for path, form in keycloak.requests if path.endswith("/token")]
    assert grants == ["refresh_token", "urn:ietf:params:oauth:grant-type:token-exchange"]
    after, refresh_after = sessions.stored_tokens(session_row())
    assert after != before and refresh_after != refresh_before
    exchanged = [form for path, form in keycloak.requests if form.get("grant_type", "").endswith("token-exchange")]
    assert exchanged[0]["subject_token"] == after  # the new token was exchanged
    keycloak.requests.clear()
    assert browser.get("/api/v1/contexts").status_code == 200  # 5 minutes left: no refresh
    assert [f.get("grant_type") for p, f in keycloak.requests if p.endswith("/token")] == [
        "urn:ietf:params:oauth:grant-type:token-exchange"]


def test_prt13_when_the_refresh_is_refused_the_session_ends_and_the_person_signs_in_again(browser, keycloak, ask):
    from accounts.models import WebSession

    browser.sign_in()
    WebSession.objects.update(access_expires_at=session_row().access_expires_at.replace(year=2000))
    keycloak.fail["refresh"] = (400, "invalid_grant")
    response = browser.get("/api/v1/contexts")
    assert response.status_code == 401 and response.json()["error"]["code"] == "unauthenticated"
    assert response.cookies[SESSION]["max-age"] == 0
    assert WebSession.objects.count() == 0 and ask.calls() == []
    assert browser.get("/api/v1/me").json()["signed_in"] is False


def test_prt13_an_exchange_refused_with_invalid_grant_ends_the_session(browser, keycloak, ask):
    from accounts.models import WebSession

    browser.sign_in()
    keycloak.fail["exchange"] = (400, "invalid_grant")
    assert browser.get("/api/v1/contexts").status_code == 401
    assert WebSession.objects.count() == 0


@pytest.mark.parametrize("grant", ["refresh", "exchange"])
@pytest.mark.parametrize("failure", ["down", (503, "temporarily_unavailable"), (401, "unauthorized_client"),
                                     (401, "invalid_client")])
def test_p27_keycloak_away_or_refusing_the_client_is_503_and_the_session_is_kept(browser, keycloak, ask, capsys,
                                                                                grant, failure):
    from accounts.models import WebSession

    browser.sign_in()
    WebSession.objects.update(access_expires_at=session_row().access_expires_at.replace(year=2000))
    keycloak.fail[grant] = failure
    capsys.readouterr()
    response = browser.get("/api/v1/contexts")
    assert response.status_code == 503 and response.json()["error"]["code"] == "identity_unavailable"
    assert WebSession.objects.count() == 1 and ask.calls() == []
    out = capsys.readouterr().out
    if failure in ((401, "unauthorized_client"), (401, "invalid_client")):
        assert '"oidc_client_refused"' in out
    assert "demo-portal-eu-secret" not in out


def test_p27_with_keycloak_away_me_and_the_index_still_work(browser, keycloak):
    browser.sign_in()
    keycloak.fail.update({"refresh": "down", "exchange": "down", "certs": "down"})
    assert browser.get("/api/v1/me").json()["signed_in"] is True
    assert browser.get("/api/v1/conversations").status_code == 200


# ---------------------------------------------------------------- callback refusals (P22 to P25)


def start_login(browser, next_path="/ask"):
    browser.get("/api/v1/me")
    return browser.get("/api/v1/auth/login?next=" + next_path)


def callback_of(browser, keycloak, start, username="rob.risk", change=None):
    url = keycloak.authorize(start["Location"], username)
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    if change:
        query.update(change)
        query = {k: v for k, v in query.items() if v is not None}
    return browser.get(parts.path + "?" + urllib.parse.urlencode(query))


def no_session():
    from accounts.models import WebSession

    return WebSession.objects.count() == 0


@pytest.mark.parametrize("how", ["wrong state", "no login cookie", "old login cookie", "no state"])
def test_p22_a_callback_that_does_not_match_the_sign_in_in_progress_is_sign_in_expired(browser, keycloak, how):
    start = start_login(browser)
    if how == "no login cookie":
        del browser.client.cookies[LOGIN]
    if how == "old login cookie":
        import time as time_module

        real = time_module.time
        try:
            time_module.time = lambda: real() + 601
            response = callback_of(browser, keycloak, start)
        finally:
            time_module.time = real
    else:
        change = {"wrong state": {"state": "x" * 43}, "no state": {"state": None}}.get(how)
        response = callback_of(browser, keycloak, start, change=change)
    assert response.status_code == 302 and response["Location"] == "/signin?error=sign_in_expired"
    assert no_session() and SESSION not in response.cookies


def test_p23_keycloak_refusing_the_code_is_sign_in_failed(browser, keycloak):
    start = start_login(browser)
    response = callback_of(browser, keycloak, start, change={"code": "not-a-code"})
    assert response["Location"] == "/signin?error=sign_in_failed" and no_session()


def test_p23_an_error_from_keycloak_is_sign_in_failed(browser, keycloak):
    start = start_login(browser)
    response = callback_of(browser, keycloak, start, change={"error": "access_denied", "code": None})
    assert response["Location"] == "/signin?error=sign_in_failed" and no_session()


@pytest.mark.parametrize("claim", ["nonce", "aud", "iss", "signature", "expired"])
def test_p23_an_id_token_failing_a_check_is_sign_in_failed(browser, keycloak, claim):
    original = keycloak._code

    def tampered(client, form):
        response = original(client, form)
        body = response.json()
        import jwt as pyjwt

        claims = pyjwt.decode(body["id_token"], options={"verify_signature": False})
        if claim == "signature":
            from cryptography.hazmat.primitives.asymmetric import rsa

            other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            body["id_token"] = pyjwt.encode(claims, other, algorithm="RS256", headers={"kid": keycloak.kid})
        else:
            claims.update({"nonce": {"nonce": "other"}, "aud": {"aud": "ifp-portal-us"},
                           "iss": {"iss": "http://evil.example/realms/ifp"},
                           "expired": {"exp": int(time.time()) - 60}}[claim])
            body["id_token"] = keycloak.sign(claims)
        import httpx

        return httpx.Response(200, json=body)

    keycloak._code = tampered
    start = start_login(browser)
    response = callback_of(browser, keycloak, start)
    assert response["Location"] == "/signin?error=sign_in_failed" and no_session()


@pytest.mark.parametrize("error", ["unauthorized_client", "invalid_client"])
def test_p24_keycloak_refusing_the_client_is_sign_in_not_configured(browser, keycloak, error):
    keycloak.fail["code"] = (401, error)
    start = start_login(browser)
    response = callback_of(browser, keycloak, start)
    assert response["Location"] == "/signin?error=sign_in_not_configured" and no_session()


def test_keycloak_unreachable_at_the_callback_is_identity_unavailable(browser, keycloak):
    keycloak.fail["code"] = "down"
    start = start_login(browser)
    response = callback_of(browser, keycloak, start)
    assert response["Location"] == "/signin?error=identity_unavailable" and no_session()


@pytest.mark.parametrize("next_path", ["//evil.example", "https://evil.example", "/\\evil", "evil", "/ok\nx"])
def test_p25_next_must_be_a_path_of_this_site(browser, keycloak, next_path):
    browser.get("/api/v1/me")
    start = browser.get("/api/v1/auth/login?next=" + urllib.parse.quote(next_path, safe=""))
    response = callback_of(browser, keycloak, start)
    assert response.status_code == 302 and response["Location"] == "/"


# ---------------------------------------------------------------- PRT-24 sign-out (P9)


def test_prt24_sign_out_deletes_the_session_clears_the_cookie_and_ends_the_keycloak_session(browser, keycloak, ask):
    from accounts import sessions

    browser.sign_in()
    _, refresh_token = sessions.stored_tokens(session_row())
    response = browser.send("POST", "/api/v1/auth/logout")
    assert response.status_code == 200 and response.json() == {"signed_out": True, "redirect_to": "/signin"}
    assert response.cookies[SESSION]["max-age"] == 0 and "Path=/api" in set_cookie_header(response, SESSION)
    assert no_session()
    assert keycloak.logged_out == [refresh_token]
    logout_calls = [path for path, _ in keycloak.requests if path.endswith("/logout")]
    assert logout_calls == ["/realms/ifp/protocol/openid-connect/logout"]
    assert browser.get("/api/v1/contexts").status_code == 401
    assert keycloak.sessions == {}  # signed out at Keycloak: a refresh would now be refused


def test_prt24_sign_out_without_a_session_answers_200(browser):
    browser.get("/api/v1/me")
    response = browser.send("POST", "/api/v1/auth/logout")
    assert response.status_code == 200 and response.json()["signed_out"] is True


def test_prt24_a_failing_keycloak_logout_does_not_fail_the_sign_out(browser, keycloak, capsys):
    browser.sign_in()

    def broken(request):
        raise __import__("httpx").ConnectError("down")

    from platform_client import keycloak as client

    client.set_transport(__import__("httpx").MockTransport(broken))
    response = browser.send("POST", "/api/v1/auth/logout")
    assert response.status_code == 200 and no_session()
    assert '"keycloak_logout_failed"' in capsys.readouterr().out


# ---------------------------------------------------------------- PRT-19, PRT-20


def test_prt19_there_is_no_admin_site(client):
    for path in ("/admin/", "/admin/login/", "/api/admin/"):
        assert client.get(path).status_code == 404


US_CHECK = """
import os, sys, json
os.environ.update(json.loads(sys.argv[1]))
import django
django.setup()
from django.test import Client
client = Client(headers={"host": "localhost:8081"})
client.cookies["ifp_eu_session"] = sys.argv[2]
eu = client.get("/api/v1/contexts")
me = client.get("/api/v1/me").json()
print(json.dumps({"contexts": eu.status_code, "me": me["signed_in"], "cell": me["cell"]}))
"""


def test_prt20_the_eu_cookie_is_not_a_session_at_the_us_portal(browser, portal_env):
    done = browser.sign_in()
    value = done.cookies[SESSION].value
    us = {"IFP_CELL": "us", "IFP_REGION": "US", "PORTAL_PUBLIC_URL": "http://localhost:8081",
          "OIDC_CLIENT_ID": "ifp-portal-us", "OIDC_CLIENT_SECRET": "demo-portal-us-secret",
          "PLATFORM_AUDIENCE": "ifp-platform-us", "SESSION_COOKIE_NAME": "ifp_us_session",
          "CSRF_COOKIE_NAME": "ifp_us_csrf", "ASK_URL": "http://ask-service-us:8000", "IFP_LOG_LEVEL": "error"}
    result = subprocess.run([sys.executable, "-c", US_CHECK, json.dumps(us), value], cwd="/app", env=portal_env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
    answer = json.loads(result.stdout.strip().splitlines()[-1])
    assert answer == {"contexts": 401, "me": False, "cell": "us"}
