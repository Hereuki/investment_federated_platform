"""L2: the portal image on its own database, with the real Keycloak and a strict stand-in of
ask-service. Test plan cases: DBO-01, DBO-04 to DBO-07, PRT-01 to PRT-06, PRT-08 to PRT-10,
PRT-12 to PRT-14, PRT-19 to PRT-21, PRT-24; branch 32: PRT-07, PRT-11 and the library (DBO-02, DBO-03 and the migration half of PRT-21 are
steps of checks/l2.sh).
"""

import hashlib
import json
import os
import re

import psycopg
import pytest

from browser import JWT_SHAPE, Browser, parse_events
from conftest import db, query, received, turn_body

SESSION, CSRF = "ifp_eu_session", "ifp_eu_csrf"
TABLES = {
    "accounts_websession": {"session_key", "user_sub", "display_name", "username", "job_roles", "access_token_enc",
                            "refresh_token_enc", "access_expires_at", "auth_time", "created_at", "last_seen_at",
                            "expires_at"},
    "contexts_lastcontext": {"user_sub", "context_id", "updated_at"},
    "conversations_conversation": {"conversation_id", "owner_sub", "context_id", "agent", "title", "time_mode",
                                   "as_of", "known_at", "created_at", "last_turn_at", "archived"},
    "conversations_turnpointer": {"turn_id", "conversation_id", "seq", "status", "receipt_ref", "created_at"},
    "feedback_feedback": {"id", "turn_id", "owner_sub", "rating", "category", "created_at"},
    "library_pin": {"id", "owner_sub", "turn_id", "created_at"},
}


def signed_in(username="rob.risk") -> Browser:
    browser = Browser()
    result = browser.sign_in(username)
    assert result["landed"] == "/ask", result
    return browser


def session_rows(user: str | None = None):
    sql = "SELECT session_key, user_sub, username, access_token_enc, refresh_token_enc, access_expires_at FROM accounts_websession"
    if user:
        return query(sql + " WHERE username = %s", (user,))
    return query(sql)


def key_of(browser: Browser) -> str:
    return hashlib.sha256(browser.cookie(SESSION).encode()).hexdigest()


# ---------------------------------------------------------------- the database (DBO)


def test_dbo01_the_portal_roles_and_database_exist_and_no_role_of_another_server():
    roles = {r[0] for r in query("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
    assert roles == {"postgres", "portal_owner", "portal_app"}
    databases = {r[0] for r in query("SELECT datname FROM pg_database")}
    assert databases == {"postgres", "template0", "template1", "portal"}
    owner = query("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'portal'")[0][0]
    assert owner == "portal_owner"
    assert query("SELECT rolsuper FROM pg_roles WHERE rolname IN ('portal_owner', 'portal_app')") == [(False,), (False,)]


def test_dbo04_the_superuser_does_not_sign_in_over_the_network():
    for password in (os.environ["POSTGRES_PASSWORD"], "postgres", ""):
        with pytest.raises(psycopg.OperationalError):
            db("postgres", password=password, dbname="postgres").close()


def test_dbo04_a_service_role_with_a_wrong_password_is_refused():
    with pytest.raises(psycopg.OperationalError):
        db("portal_app", password="wrong").close()


def test_dbo05_the_server_is_postgresql_18():
    assert query("SHOW server_version")[0][0].startswith("18.")


def test_dbo06_the_migrations_made_the_tables_of_the_contract_once():
    tables = {r[0] for r in query("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    assert tables == set(TABLES) | {"django_migrations", "django_content_type"}
    names = query("SELECT app, name, count(*) FROM django_migrations GROUP BY app, name HAVING count(*) > 1")
    assert names == []
    apps = {r[0] for r in query("SELECT DISTINCT app FROM django_migrations")}
    assert apps == {"contenttypes", "accounts", "contexts", "conversations", "feedback", "library"}
    owners = {r[0] for r in query("SELECT tableowner FROM pg_tables WHERE schemaname = 'public'")}
    assert owners == {"portal_owner"}


def test_dbo07_no_column_is_meant_for_free_text():
    columns = query("SELECT table_name, column_name, data_type, character_maximum_length FROM "
                    "information_schema.columns WHERE table_schema = 'public' AND table_name = ANY(%s)",
                    (list(TABLES),))
    found = {}
    for table, column, kind, length in columns:
        found.setdefault(table, set()).add(column)
        assert kind != "text", f"{table}.{column} is free text"
        if kind == "character varying":
            assert length <= 200, f"{table}.{column} varchar({length})"
        assert not re.search(r"question|answer|comment|prompt|note|message|fact", column), f"{table}.{column}"
    assert found == TABLES
    checks = {r[0] for r in query("SELECT conname FROM pg_constraint WHERE contype = 'c'")}
    assert {"feedback_rating_is_plus_or_minus_one", "feedback_category_is_known"} <= checks
    kinds = dict(((t, c), k) for t, c, k, _ in columns)
    assert kinds[("accounts_websession", "access_token_enc")] == "bytea"
    assert kinds[("accounts_websession", "job_roles")] == "jsonb"
    assert kinds[("accounts_websession", "expires_at")] == "timestamp with time zone"


def test_dbo07_portal_app_reads_and_writes_the_tables_but_creates_nothing():
    with db("portal_app") as connection:
        connection.execute("SELECT count(*) FROM accounts_websession")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("CREATE TABLE public.notes (text text)")


# ---------------------------------------------------------------- sign-in (PRT-01, PRT-02)


def test_prt01_sign_in_through_the_real_keycloak_with_pkce_makes_a_server_side_session(ask):
    browser = Browser()
    result = browser.sign_in("rob.risk")
    assert result["password_asked"] is True and result["landed"] == "/ask"
    set_cookies = [raw for url, raw in browser.set_cookies if url.startswith("http://localhost:8080")]
    session = [raw for raw in set_cookies if raw.startswith(SESSION + "=") and "Max-Age=0" not in raw]
    assert len(session) == 1
    for part in ("HttpOnly", "SameSite=Lax", "Path=/api", "Max-Age=28800"):
        assert part in session[0]
    assert "Domain" not in session[0] and "Secure" not in session[0]
    assert not [raw for raw in set_cookies if raw.startswith("ifp_us_")]
    value = browser.cookie(SESSION)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", value)
    rows = query("SELECT username, user_sub FROM accounts_websession WHERE session_key = %s",
                 (hashlib.sha256(value.encode()).hexdigest(),))
    assert len(rows) == 1 and rows[0][0] == "rob.risk"  # the cookie's SHA-256 is the key; the value is not stored
    assert query("SELECT count(*) FROM accounts_websession WHERE session_key = %s", (value,))[0][0] == 0
    login = browser.history[1]
    assert "code_challenge_method=S256" in login.header("Location")


def test_prt02_the_token_columns_hold_no_readable_token():
    signed_in("rob.risk")
    for key, sub, username, access, refresh, _ in session_rows("rob.risk"):
        for blob in (bytes(access), bytes(refresh)):
            assert len(blob) > 28 and b"eyJ" not in blob
            assert JWT_SHAPE.search(blob.decode("latin-1")) is None
    dump = json.dumps([[str(v) for v in row] for row in query("SELECT * FROM accounts_websession")])
    assert JWT_SHAPE.search(dump) is None


# ---------------------------------------------------------------- PRT-03 no token reaches the browser


def test_prt03_no_token_reaches_the_browser(ask):
    browser = signed_in("rob.risk")
    browser.api("GET", "/api/v1/me")
    browser.api("GET", "/api/v1/contexts")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    browser.stream(f"/api/v1/turns/{made['turn_id']}/events")
    browser.api("GET", f"/api/v1/turns/{made['turn_id']}")
    browser.api("GET", "/api/v1/conversations")
    browser.api("POST", "/api/v1/auth/logout")
    assert browser.token_search() == []
    for (name, path), (value, attributes) in browser.cookies.items():
        if name.startswith("ifp_"):
            assert JWT_SHAPE.search(value) is None and len(value) <= 64


# ---------------------------------------------------------------- PRT-04, PRT-05


def test_prt04_csrf(ask):
    browser = signed_in()
    assert browser.api("POST", "/api/v1/turns", turn_body(), csrf=False).status == 403
    wrong = browser.api("POST", "/api/v1/turns", turn_body(), csrf=False, headers={"X-CSRFToken": "x" * 32})
    assert wrong.status == 403 and wrong.json()["error"]["code"] == "csrf_failed"
    foreign = browser.api("POST", "/api/v1/turns", turn_body(), headers={"Origin": "http://evil.example"})
    assert foreign.status == 403
    assert received() == []
    assert browser.api("POST", "/api/v1/turns", turn_body(), headers={"Origin": "http://localhost:8080"}).status == 201


def test_prt05_without_a_session_nothing_is_passed_on(ask):
    browser = Browser()
    browser.get("http://localhost:8080/api/v1/me")
    for method, path in (("GET", "/api/v1/contexts"), ("POST", "/api/v1/turns"),
                         ("GET", "/api/v1/turns/trn_" + "a" * 32 + "/events"), ("GET", "/api/v1/conversations")):
        answer = browser.api(method, path, turn_body() if method == "POST" else None)
        assert answer.status == 401 and answer.json()["error"]["code"] == "unauthenticated"
    browser.cookies[(SESSION, "/api")] = ("A" * 43, {})
    assert browser.api("GET", "/api/v1/contexts").status == 401
    assert received() == []


# ---------------------------------------------------------------- PRT-23 (branch 31)


def test_prt23_steward_and_oversight_calls_pass_like_any_other_and_nothing_is_kept(ask):
    browser = signed_in("rob.risk")
    got = browser.api("GET", "/api/v1/steward/glossary/ifp:Issuer?q=a%20b&limit=5")
    assert got.status == 200, got.text()
    assert got.json()["echo"] == "/v1/steward/glossary/ifp:Issuer" and "limit=5" in got.json()["query"]
    raw = json.dumps({"kind": "erasure", "target": {"subject_id": "person:x"}, "reason_code": "correction"},
                     indent=2).encode()
    assert browser.api("POST", "/api/v1/oversight/approvals", raw).status == 201
    refused = browser.api("POST", "/api/v1/oversight/approvals/apr_" + "1" * 32 + "/decision",
                          json.dumps({"decision": "approve"}).encode())
    assert refused.status == 403 and refused.json()["error"]["code"] == "same_person"
    assert browser.api("DELETE", "/api/v1/oversight/restrictions/rst_" + "1" * 32 + "?reason_code=correction"
                       ).status == 201
    calls = received("/v1/steward") + received("/v1/oversight")
    assert [call["method"] for call in calls] == ["GET", "POST", "POST", "DELETE"]
    posted = [call for call in calls if call["path"] == "/v1/oversight/approvals"][0]
    assert posted["body"].encode() == raw
    assert posted["assertion"] == {"iss": "portal", "aud": "ask-service", "cell": "eu", "mth": "POST",
                                   "pth": "/v1/oversight/approvals"}
    assert posted["person"]["aud"] == "ifp-platform-eu" and posted["other_headers"] == [] and not posted["cookie"]
    # the pattern goes as a parameter: psycopg reads every % of the text as a placeholder
    assert not query("SELECT 1 FROM information_schema.tables WHERE table_name ILIKE %s", ("%approval%",))


# ---------------------------------------------------------------- PRT-06, PRT-09 (and K4)


def test_prt06_a_turn_reaches_ask_service_unchanged_with_the_assertion_and_the_exchanged_token(ask):
    browser = signed_in("rob.risk")
    raw = json.dumps(turn_body(), indent=2).encode()
    answer = browser.api("POST", "/api/v1/turns", raw)
    assert answer.status == 201, answer.text()
    made = answer.json()
    assert made["title"].startswith("Risk agent - Mandate M-EU-001 (EU) - ")
    assert made["events_url"] == f"/api/v1/turns/{made['turn_id']}/events"
    call = received("/v1/turns")[0]
    assert call["body"].encode() == raw  # byte for byte
    assert call["assertion"] == {"iss": "portal", "aud": "ask-service", "cell": "eu", "mth": "POST",
                                 "pth": "/v1/turns"}
    person = call["person"]  # checked by the stand-in against the real Keycloak's keys
    assert person["aud"] == "ifp-platform-eu" and person["azp"] == "ifp-portal-eu" and person["username"] == "rob.risk"
    assert call["request_id"] == answer.header("X-IFP-Request-Id")
    assert call["other_headers"] == [] and call["cookie"] is False


def test_prt09_wall_scope_region_and_agent_are_passed_on_as_given(ask):
    browser = signed_in("rob.risk")
    body = turn_body(context_id="us-m001", agent="trading")
    browser.api("POST", "/api/v1/turns", body)
    assert json.loads(received("/v1/turns")[0]["body"]) == body


# ---------------------------------------------------------------- PRT-08 the platform is the barrier


def test_prt08_another_persons_turn_is_refused_by_ask_service_and_relayed(ask):
    rob = signed_in("rob.risk")
    made = rob.api("POST", "/api/v1/turns", turn_body()).json()
    clara = signed_in("clara.client")
    read = clara.api("GET", f"/api/v1/turns/{made['turn_id']}")
    events, _ = clara.stream(f"/api/v1/turns/{made['turn_id']}/events")
    for answer in (read, events):
        assert answer.status == 404
        error = answer.json()["error"]
        assert error["code"] == "not_found" and error["message"] == "Refused by the stand-in."
    asked = [c for c in received() if c["person"] and c["person"]["username"] == "clara.client"]
    assert [c["path"] for c in asked] == [f"/v1/turns/{made['turn_id']}", f"/v1/turns/{made['turn_id']}/events"]


# ---------------------------------------------------------------- PRT-10 nothing typed is stored


def test_prt10_after_a_full_turn_no_table_holds_question_answer_or_fact(ask):
    browser = signed_in("rob.risk")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    browser.stream(f"/api/v1/turns/{made['turn_id']}/events")
    browser.api("GET", f"/api/v1/turns/{made['turn_id']}")
    dump = []
    for table in TABLES:
        dump += [" | ".join(str(bytes(v)) if isinstance(v, memoryview | bytes) else str(v) for v in row)
                 for row in query(f'SELECT * FROM "{table}"')]
    text = "\n".join(dump)
    for marker in ("QMARK-L2-5150", "largest factor exposures", "AMARK-L2-7731", "0.4242"):
        assert marker not in text
    title = query("SELECT title FROM conversations_conversation WHERE conversation_id = %s", (made["conversation_id"],))
    assert title[0][0] == made["title"] and re.fullmatch(r"Risk agent - Mandate M-EU-001 \(EU\) - \d{1,2} [A-Z][a-z]{2} \d{4}",
                                                          title[0][0])
    pointer = query("SELECT status, receipt_ref FROM conversations_turnpointer WHERE turn_id = %s", (made["turn_id"],))
    assert pointer[0][0] == "answered" and pointer[0][1].startswith("evt_")


# ---------------------------------------------------------------- PRT-12 the event stream through Uvicorn


def test_prt12_1000_events_dropped_and_resumed_arrive_in_order_and_are_not_stored(ask):
    browser = signed_in("rob.risk")
    ask("/_test/config", {"event_count": 1000, "pace_ms": 0})
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    path = f"/api/v1/turns/{made['turn_id']}/events"
    first, _ = browser.stream(path, stop=lambda lines: lines[-1][1] == b"\n" and len(lines) > 3
                              and any(l == b"id: 500\n" for _, l in lines[-4:-2]))
    events1 = parse_events(first.body)
    assert first.status == 200 and first.header("Content-Type") == "text/event-stream; charset=utf-8"
    assert first.header("Cache-Control") == "no-store" and first.header("X-Accel-Buffering") == "no"
    last = events1[-1][0]
    second, _ = browser.stream(path, last_event_id=str(last))
    events2 = parse_events(second.body)
    seqs = [s for s, _, _ in events1] + [s for s, _, _ in events2]
    assert seqs == list(range(1, 1001)) and events2[-1][1] == "done"
    resumed = received(f"/v1/turns/{made['turn_id']}/events")[-1]
    assert resumed["query"] == {"after": str(last)} and resumed["last_event_id"] == str(last)
    assert first.body.startswith(b"retry: 2000\n\n") and b": keep-alive\n\n" in first.body
    text = json.dumps([[str(v) for v in row] for t in TABLES for row in query(f'SELECT * FROM "{t}"')])
    assert "step 499" not in text and "AMARK-L2-7731" not in text


def test_prt12_the_stream_is_relayed_as_it_comes_not_buffered(ask):
    browser = signed_in("rob.risk")
    ask("/_test/config", {"event_count": 20, "pace_ms": 100})
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    answer, lines = browser.stream(f"/api/v1/turns/{made['turn_id']}/events")
    times = [at for at, line in lines if line.startswith(b"id: ")]
    assert len(times) == 20
    assert times[-1] - times[0] >= 1.2, f"all events arrived within {times[-1] - times[0]:.2f} s: buffered"


# ---------------------------------------------------------------- PRT-13 refresh with the real Keycloak


def test_prt13_an_access_token_about_to_end_is_refreshed(ask):
    browser = signed_in("rob.risk")
    key = key_of(browser)
    before = query("SELECT access_token_enc, refresh_token_enc FROM accounts_websession WHERE session_key = %s", (key,))
    query("UPDATE accounts_websession SET access_expires_at = now() + interval '20 seconds' WHERE session_key = %s",
          (key,))
    assert browser.api("GET", "/api/v1/contexts").status == 200
    after = query("SELECT access_token_enc, refresh_token_enc, access_expires_at > now() + interval '200 seconds' "
                  "FROM accounts_websession WHERE session_key = %s", (key,))
    assert bytes(after[0][0]) != bytes(before[0][0]) and after[0][2] is True
    assert [c["person"]["aud"] for c in received("/v1/contexts")] == ["ifp-platform-eu"]


def test_prt13_when_keycloak_refuses_the_refresh_the_person_signs_in_again(ask):
    first = signed_in("rob.risk")
    second = first.keycloak_tab()  # another window: the same Keycloak sign-in, its own portal session
    assert second.sign_in("rob.risk")["password_asked"] is False
    assert second.api("POST", "/api/v1/auth/logout").status == 200  # ends the Keycloak sign-in session
    key = key_of(first)
    query("UPDATE accounts_websession SET access_expires_at = now() - interval '1 second' WHERE session_key = %s",
          (key,))
    answer = first.api("GET", "/api/v1/contexts")
    assert answer.status == 401 and answer.json()["error"]["code"] == "unauthenticated"
    assert any(raw.startswith(SESSION + "=;") or "Max-Age=0" in raw for _, raw in first.set_cookies[-2:])
    assert query("SELECT count(*) FROM accounts_websession WHERE session_key = %s", (key,))[0][0] == 0
    assert first.api("GET", "/api/v1/me").json()["signed_in"] is False
    assert received("/v1/contexts") == []


# ---------------------------------------------------------------- PRT-14 ended sessions


@pytest.mark.parametrize("change", ["last_seen_at = now() - interval '31 minutes'",
                                    "created_at = now() - interval '8 hours', expires_at = now() - interval '1 second'"])
def test_prt14_an_idle_or_too_old_session_ends(ask, change):
    browser = signed_in("rob.risk")
    key = key_of(browser)
    query(f"UPDATE accounts_websession SET {change} WHERE session_key = %s", (key,))
    answer = browser.api("GET", "/api/v1/contexts")
    assert answer.status == 401
    assert query("SELECT count(*) FROM accounts_websession WHERE session_key = %s", (key,))[0][0] == 0
    assert received() == []


# ---------------------------------------------------------------- PRT-19, PRT-20, PRT-21


def test_prt19_there_is_no_admin_site():
    browser = Browser()
    for path in ("/admin/", "/admin/login/", "/api/admin/"):
        assert browser.get("http://localhost:8080" + path).status == 404


def test_prt20_the_eu_cookie_is_no_session_at_the_us_portal(ask):
    browser = signed_in("rob.risk")
    value = browser.cookie(SESSION)
    for name in (SESSION, "ifp_us_session"):
        other = Browser()
        other.cookies[(name, "/api")] = (value, {})
        assert other.api("GET", "/api/v1/contexts", cell="us").status == 401
        assert other.api("GET", "/api/v1/me", cell="us").json()["signed_in"] is False
    assert browser.api("GET", "/api/v1/me", cell="us").json()["cell"] == "us"


def test_prt21_both_portal_containers_serve_the_same_sessions(ask):
    browser = signed_in("rob.risk")
    twin_host, twin_port = os.environ["PORTAL_TWIN"].split(":")
    twin = Browser({("localhost", 8080): (twin_host, int(twin_port)), ("localhost", 8082): ("keycloak", 8080)})
    twin.cookies = dict(browser.cookies)
    assert twin.api("GET", "/api/v1/me").json()["user"]["username"] == "rob.risk"
    assert twin.api("GET", "/api/v1/contexts").status == 200


# ---------------------------------------------------------------- PRT-24 sign-out


def test_prt24_sign_out_deletes_the_session_and_ends_the_keycloak_sign_in(ask):
    browser = signed_in("rob.risk")
    key = key_of(browser)
    answer = browser.api("POST", "/api/v1/auth/logout")
    assert answer.status == 200 and answer.json() == {"signed_out": True, "redirect_to": "/signin"}
    assert browser.cookie(SESSION) is None  # cleared by the answer
    assert query("SELECT count(*) FROM accounts_websession WHERE session_key = %s", (key,))[0][0] == 0
    # Keycloak's sign-in session has ended: signing in again asks for the password
    assert browser.sign_in("rob.risk")["password_asked"] is True


# ---------------------------------------------------------------- the conversation index on PostgreSQL


def test_the_conversation_index_on_postgresql(ask):
    browser = signed_in("rob.risk")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    browser.api("POST", "/api/v1/turns", turn_body(conversation_id=made["conversation_id"]))
    items = browser.api("GET", "/api/v1/conversations").json()["items"]
    assert items[0]["conversation_id"] == made["conversation_id"] and items[0]["turn_count"] == 2
    detail = browser.api("GET", f"/api/v1/conversations/{made['conversation_id']}").json()
    assert [t["seq"] for t in detail["turns"]] == [1, 2]
    archived = browser.api("PATCH", f"/api/v1/conversations/{made['conversation_id']}", {"archived": True})
    assert archived.status == 200 and archived.json()["archived"] is True
    assert browser.api("PUT", "/api/v1/contexts/last", {"context_id": "eu-m002"}).status == 200
    contexts = browser.api("GET", "/api/v1/contexts").json()["items"]
    assert [c["last_used"] for c in contexts] == [False, True]


# ---------------------------------------------------------------- DBO-02 (phases of checks/l2.sh)


@pytest.mark.phase
@pytest.mark.before_db_restart
def test_before_db_restart_sign_in_and_print_the_cookie(ask):
    browser = signed_in("rob.risk")
    print(f"\nCOOKIE {browser.cookie(SESSION)} {browser.csrf()}")


@pytest.mark.phase
@pytest.mark.after_db_restart
def test_after_db_restart_the_session_survived(ask):
    value, csrf = os.environ["SESSION_COOKIE"], os.environ["CSRF_COOKIE"]
    browser = Browser()
    browser.cookies[(SESSION, "/api")] = (value, {})
    browser.cookies[(CSRF, "/")] = (csrf, {})
    assert browser.api("GET", "/api/v1/me").json()["signed_in"] is True
    assert browser.api("POST", "/api/v1/turns", turn_body()).status == 201


# ---------------------------------------------------------------- branch 32: PRT-07, PRT-11, the library


def test_prt07_follow_up_cancel_reopen_and_feedback_each_carry_the_persons_token(ask):
    browser = signed_in("rob.risk")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    follow = browser.api("POST", "/api/v1/turns", turn_body(conversation_id=made["conversation_id"])).json()
    assert browser.api("POST", f"/api/v1/turns/{follow['turn_id']}/cancel").status == 200
    assert browser.api("GET", f"/api/v1/turns/{made['turn_id']}").status == 200
    assert browser.api("PUT", f"/api/v1/turns/{made['turn_id']}/feedback",
                       {"rating": 1, "category": "helpful"}).status == 200
    calls = received()
    assert [c["method"] for c in calls] == ["POST", "POST", "POST", "GET", "POST"]
    for call in calls:
        assert call["person"]["username"] == "rob.risk" and call["person"]["azp"] == "ifp-portal-eu"
        assert call["assertion"]["mth"] == call["method"] and call["assertion"]["pth"] == call["path"]


def test_prt11_feedback_is_a_rating_and_a_category_and_a_comment_is_rejected(ask):
    browser = signed_in("rob.risk")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    path = f"/api/v1/turns/{made['turn_id']}/feedback"
    refused = browser.api("PUT", path, {"rating": -1, "category": "stale", "comment": "QMARK-L2-COMMENT"})
    assert refused.status == 422 and refused.json()["error"]["code"] == "validation_failed"
    assert browser.api("PUT", path, {"rating": -1, "category": "should_not_see"}).status == 200
    assert browser.api("PUT", path, {"rating": -1, "category": "stale"}).status == 200
    # this turn's rows only: an earlier test (PRT-07) left rob.risk's feedback on another turn
    rows = query("SELECT turn_id, rating, category FROM feedback_feedback WHERE turn_id = %s", (made["turn_id"],))
    assert rows == [(made["turn_id"], -1, "stale")]  # one row per person and turn, the newer one
    dump = json.dumps(query("SELECT * FROM feedback_feedback"), default=str)
    assert "QMARK-L2" not in dump
    sent = [c for c in received() if c["path"].endswith("/feedback")]
    assert [json.loads(c["body"]) for c in sent] == [{"rating": -1, "category": "should_not_see"},
                                                     {"rating": -1, "category": "stale"}]


def test_the_library_on_postgresql(ask):
    browser = signed_in("rob.risk")
    made = browser.api("POST", "/api/v1/turns", turn_body()).json()
    pinned = browser.api("PUT", f"/api/v1/library/pins/{made['turn_id']}")
    assert pinned.status == 200 and pinned.json()["pinned"] is True
    items = browser.api("GET", "/api/v1/library/pins").json()["items"]
    assert [(i["turn_id"], i["title"]) for i in items] == [(made["turn_id"], made["title"])]
    other = signed_in("clara.client")
    assert other.api("DELETE", f"/api/v1/library/pins/{made['turn_id']}").status == 404
    assert browser.api("DELETE", f"/api/v1/library/pins/{made['turn_id']}").json()["pinned"] is False
    assert query("SELECT count(*) FROM library_pin") == [(0,)]
    assert not any(c["path"].startswith("/v1/library") for c in received())
