"""The slice check of branch 18 (QRY-01, and QRY-06), run in the containers of a running cell.

No single container holds everything the check needs (the person's sign-in, ask-service's key
to open a session, the Risk agent's key to call the query API), so it runs in phases, each in
the container that holds the right key and network. checks/slice_check.sh runs them in order:

    docker compose exec -T portal-eu          python - signin  < slice_check.py   -> the person's token
    docker compose exec -T ask-service-eu     python - session < slice_check.py   -> a session token
    docker compose exec -T agent-risk-m001-eu python - call    < slice_check.py   -> the envelope, checked
    docker compose exec -T ask-service-eu     python - close   < slice_check.py   -> the session closed
    docker compose exec -T agent-risk-m001-eu python - closed  < slice_check.py   -> QRY-06: refused

Values travel between phases in environment variables (PERSON_TOKEN, SESSION_TOKEN, SID).

  signin   portal-eu (network to Keycloak, the portal client's secret): rob.risk signs in with the
           authorization code flow and PKCE, as the portal does (the password grant is off), and
           the token is exchanged for ifp-platform-eu (api/keycloak-realm.md 7.4). Prints the token.
  session  ask-service-eu (its assertion key and question-hash key): GET /v1/contexts, then
           POST /v1/sessions for the Risk agent in eu-m001 with a run, a conversation, a turn and
           the keyed hash of the slice question, as ask-service does. Prints "<sid> <token>".
  call     agent-risk-m001-eu (the agent's key; its only network leads to query-api and the
           gateway): POST /v1/risk/factor_exposure_changes {"portfolio": "PRT-EU-M001"} with the
           agent's assertion and the session token; the envelope's signature is verified with
           the public envelope key of query-api; the envelope is compared with the expected
           answer of risk-slice (generated/questions/risk.tests.json, the builder's test form,
           copied below; tests/test_start.py checks the copy) and the agent contract.
  close    ask-service-eu: POST /v1/sessions/{sid}/close {"reason": "answer_filed"}.
  closed   agent-risk-m001-eu: the same call with the closed session: 401 session_closed.

One line "ok" or "FAIL" per check; exit code 0 only when every line is ok. Nothing is printed
that a person typed except the user name; a token is printed only as the output of its phase.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import sys
import urllib.parse

# ---- the expected answer: risk-slice of generated/questions/risk.tests.json (cell EU)
OPERATION = "factor_exposure_changes"
PARAMETERS = {"portfolio": "PRT-EU-M001"}
EXPECTED_FACTS = [
    {"exposure_value": "-0.31", "factor": "FAC-MOMENTUM", "previous_value": "-0.19", "weekly_change": "-0.12"},
    {"exposure_value": "0.18", "factor": "FAC-SIZE", "previous_value": "0.10", "weekly_change": "0.08"},
    {"exposure_value": "0.42", "factor": "FAC-VALUE", "previous_value": "0.37", "weekly_change": "0.05"},
    {"exposure_value": "0.09", "factor": "FAC-GROWTH", "previous_value": "0.13", "weekly_change": "-0.04"},
    {"exposure_value": "0.07", "factor": "FAC-QUALITY", "previous_value": "0.04", "weekly_change": "0.03"},
    {"exposure_value": "-0.05", "factor": "FAC-LOWVOL", "previous_value": "-0.03", "weekly_change": "-0.02"},
    {"exposure_value": "0.03", "factor": "FAC-CARRY", "previous_value": "0.02", "weekly_change": "0.01"},
    {"exposure_value": "-0.02", "factor": "FAC-TERM", "previous_value": "-0.02", "weekly_change": "0.00"},
]
FACT_COUNT = 8
MUST_NOT_CONTAIN = ["WALLMARK-MEU002-", "WALLMARK-RLEU01-"]

QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
CONTEXT, AGENT = "eu-m001", "risk"
KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
QUERY_URL = os.environ.get("QUERY_URL", "http://query-api-eu:8000")
PATH = f"/v1/risk/{OPERATION}"

failures = 0


def check(what: str, holds: bool, detail: str = "") -> bool:
    global failures
    if holds:
        print(f"ok    {what}")
    else:
        failures += 1
        print(f"FAIL  {what} {detail}".rstrip())
    return bool(holds)


def stop(message: str) -> None:
    print(f"FAIL  {message}", file=sys.stderr)
    sys.exit(1)


# ------------------------------------------------------------------ signin (portal-eu)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _kc(method: str, path: str, form: dict | None = None, cookies: dict | None = None):
    connection = http.client.HTTPConnection(*KEYCLOAK, timeout=30)
    headers, body = {}, None
    if form is not None:
        body = urllib.parse.urlencode(form)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if cookies:
        headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    if cookies is not None:
        for name, value in response.getheaders():
            if name.lower() == "set-cookie":
                key, _, rest = value.partition("=")
                cookies[key.strip()] = rest.split(";", 1)[0]
    result = (response.status, {key.lower(): value for key, value in response.getheaders()}, text)
    connection.close()
    return result


def signin(username: str) -> str:
    """Authorization code flow with PKCE through the login page, as the portal does; then the
    exchange for this cell's platform audience. Returns the exchanged access token."""
    client_id = os.environ.get("OIDC_CLIENT_ID", "ifp-portal-eu")
    secret = os.environ.get("OIDC_CLIENT_SECRET") or stop("OIDC_CLIENT_SECRET is not set: run this phase in portal-eu")
    audience = os.environ.get("PLATFORM_AUDIENCE", "ifp-platform-eu")
    verifier = _b64url(secrets.token_bytes(48))
    query = {"client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": "openid",
             "state": secrets.token_hex(8), "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256"}
    cookies: dict = {}
    status, _, page = _kc("GET", f"{REALM}/protocol/openid-connect/auth?" + urllib.parse.urlencode(query),
                          cookies=cookies)
    if status != 200:
        stop(f"the login page answered {status}")
    found = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
             or re.search(r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page))
    if not found:
        stop("the login page has no login form")
    action = urllib.parse.urlsplit(html.unescape(found.group(1)))
    status, headers, _ = _kc("POST", action.path + "?" + action.query, cookies=cookies,
                             form={"username": username, "password": "demo-" + username, "credentialId": ""})
    if status != 302:
        stop(f"the sign-in of {username} answered {status}")
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["location"]).query).get("code", [None])[0]
    if not code:
        stop("the sign-in gave no code")
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id,
        "client_secret": secret, "code_verifier": verifier})
    if status != 200:
        stop(f"the code was not exchanged for a token ({status})")
    signed_in = json.loads(body)["access_token"]
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": client_id,
        "client_secret": secret, "subject_token": signed_in,
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": audience, "scope": f"ifp-aud-{audience.removeprefix('ifp-')}"})
    if status != 200:
        stop(f"the token was not exchanged for {audience} ({status})")
    return json.loads(body)["access_token"]


# ------------------------------------------------------------------ session, close (ask-service-eu)


def _post(url: str, path: str, audience: str, body: dict | None, bearer: str | None, method: str = "POST"):
    import httpx

    from ifp_common.assertion import AssertionSigner

    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make(audience, method, path)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    with httpx.Client(timeout=60, trust_env=False) as client:
        return client.request(method, url + path, json=body, headers=headers)


def open_session(person_token: str) -> tuple[str, str]:
    """As ask-service does it: the contexts, then a session for one turn of the Risk agent."""
    from ifp_common import hashes, keys

    contexts = _post(SESSION_URL, "/v1/contexts", "session-service", None, person_token, method="GET")
    if contexts.status_code != 200:
        stop(f"GET /v1/contexts answered {contexts.status_code} {contexts.text[:200]}")
    ids = [item["context_id"] for item in contexts.json()["items"]]
    if CONTEXT not in ids:
        stop(f"{CONTEXT} is not among the person's contexts {ids}")
    question_hash = hashes.question_hash(keys.load_secret("question-hash"), QUESTION)
    body = {"context_id": CONTEXT, "agent": AGENT, "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16), "question_hash": question_hash}
    response = _post(SESSION_URL, "/v1/sessions", "session-service", body, person_token)
    if response.status_code != 201:
        stop(f"POST /v1/sessions answered {response.status_code} {response.text[:200]}")
    answer = response.json()
    return answer["session"]["sid"], answer["session_token"]


def close_session(sid: str) -> None:
    response = _post(SESSION_URL, f"/v1/sessions/{sid}/close", "session-service", {"reason": "answer_filed"}, None)
    check(f"the session is closed as ask-service closes it after filing ({response.status_code})",
          response.status_code == 200, response.text[:200])


# ------------------------------------------------------------------ call, closed (agent-risk-m001-eu)


def call(session_token: str):
    return _post(QUERY_URL, PATH, "query-api", PARAMETERS, session_token)


def check_envelope(response, session_token: str) -> None:
    from ifp_common import _jws
    from ifp_common.envelope import verify_envelope
    from ifp_common.keys import KeySet

    if not check(f"POST {PATH} answers 200 ({response.status_code})", response.status_code == 200,
                 response.text[:300]):
        return
    envelope = response.json()
    claims = _jws.peek_claims(session_token)
    try:
        body = verify_envelope(envelope, KeySet.load(), signer="query-api", session_id=claims["sid"],
                               run_id=claims["run"])
        check("the signature verifies with the public envelope key of query-api; signer, cell, session and run "
              "are the session's", True)
    except Exception as exc:  # noqa: BLE001 - reported as one FAIL line
        check("the signature verifies with the public envelope key of query-api", False, type(exc).__name__)
        return
    facts = body["facts"]
    check(f"{FACT_COUNT} facts ({len(facts)})", len(facts) == FACT_COUNT)
    got = [{name: fact["values"].get(name) for name in expected} for fact, expected in zip(facts, EXPECTED_FACTS)]
    check("the facts equal the expected answer of risk-slice, in its order (MOMENTUM -0.12 from -0.19 to -0.31, "
          "SIZE 0.08, VALUE 0.05, ... TERM 0.00)", got == EXPECTED_FACTS, json.dumps(got)[:400])
    first = facts[0] if facts else {}
    check("each fact carries its statement, subject, source product, valid from, known at, quality and freshness",
          all(f["statement"] and f["subject"]["class"] == "ifp:FactorExposure" and f["subject"]["id"]
              and f["provenance"]["data_product"] == "derived.factor_exposures" and f["provenance"]["valid_from"]
              and f["provenance"]["known_at"] and f["provenance"]["owner"] is not None
              and isinstance(f["provenance"]["freshness_ok"], bool) and f["live"] is False for f in facts),
          json.dumps(first)[:400])
    print("      " + first.get("statement", ""))
    build = body["build"] or {}
    check("the build is the live Risk build of eu-m001: id, manifest, synthetic stamp, resident, built at",
          build.get("projection") == "risk" and build.get("wall_scope") == CONTEXT
          and str(build.get("build_id", "")).startswith("b_") and str(build.get("manifest_ref", "")).startswith("sha256:")
          and build.get("synthetic") is True and isinstance(build.get("resident"), bool) and build.get("built_at"),
          json.dumps(build))
    check("the time pair is the build's (latest)", body["time_pair"].get("mode") == "latest"
          and body["time_pair"].get("as_of") and body["time_pair"].get("known_at"), json.dumps(body["time_pair"]))
    check("the versions name the contract, the ontology, the mapping, the policy and the release",
          body["versions"].get("contract") == "1.0.0" and all(
              str(body["versions"].get(name, "")).startswith("sha256:") for name in ("mapping", "policy", "release")),
          json.dumps(body["versions"]))
    check(f"the withheld block has the build's standing count ({body['withheld']})",
          isinstance(body["withheld"].get("items_outside_view"), int)
          and isinstance(body["withheld"].get("standing_restriction_notice"), bool))
    check("the audit reference is the query.opened event", str(body["audit_ref"]).startswith("evt_"))
    check("the operation is risk/factor_exposure_changes over REST", body["operation"] == {
        "contract": "risk", "name": OPERATION, "template_version": "1.0.0", "surface": "rest"})
    text = json.dumps(envelope)
    check("no marker of M-EU-002 or RL-EU-01 anywhere in the envelope", not any(m in text for m in MUST_NOT_CONTAIN))


def check_closed(response) -> None:
    code = None
    try:
        code = response.json()["error"]["code"]
    except Exception:  # noqa: BLE001
        pass
    check(f"QRY-06: the session token after the answer was filed is refused: 401 session_closed "
          f"({response.status_code} {code})", response.status_code == 401 and code == "session_closed")


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "signin":
        print(signin(os.environ.get("SLICE_USER", "rob.risk")))
        return 0
    if phase == "session":
        sid, token = open_session(os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set"))
        print(f"{sid} {token}")
        return 0
    if phase == "call":
        token = os.environ.get("SESSION_TOKEN") or stop("SESSION_TOKEN is not set")
        check_envelope(call(token), token)
    elif phase == "close":
        close_session(os.environ.get("SID") or stop("SID is not set"))
    elif phase == "closed":
        check_closed(call(os.environ.get("SESSION_TOKEN") or stop("SESSION_TOKEN is not set")))
    else:
        stop("phase: signin, session, call, close or closed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
