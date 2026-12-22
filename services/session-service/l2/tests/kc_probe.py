"""Real Keycloak tokens against a real session-service: step 6 of deploy/images/keycloak/tests/l2.sh.

The Keycloak image's L2 run signs demo users in through the EU portal client, exchanges their
tokens for the EU platform and hands them over in the environment (TEST tokens of a
throw-away realm). This script, in the session service's test runner image, asks the session
service with them as ask-service would:

    SES slice check   rob.risk's exchanged token -> a session token for {M-EU-001}
                      gina.global (risk analyst, M-EU-001 only) asks for {M-EU-002} -> refused
                      rob.risk's sign-in token, not exchanged -> keycloak_wrong_audience
                      rob.risk's contexts are those of demo-world.md, section 4
    KCK-10            the exchanged token of a person in 202 groups is accepted (POST /v1/sessions)

    python kc_probe.py        reads ROB, GINA, ROB_SIGNIN, KCK10 (each optional)

Prints one line "ok" or "FAIL" per check; exit code 0 only when every check holds.
"""

from __future__ import annotations

import base64
import json
import os
import sys

import ses

failed = 0


def check(case: str, what: str, condition: bool, detail: str = "") -> None:
    global failed
    if condition:
        print(f"  ok    {case}: {what}")
    else:
        failed += 1
        print(f"  FAIL  {case}: {what} {detail}")


def claims_of(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def code(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


def main() -> int:
    ses.wait_ready(ses.SESSION, 180)
    rob, gina, rob_signin, kck10 = (os.environ.get(name) for name in ("ROB", "GINA", "ROB_SIGNIN", "KCK10"))
    if rob:
        response = ses.open_session(bearer=rob, context="eu-m001", agent="risk")
        check("SES-01", "rob.risk's exchanged token gives a session token", response.status_code == 201,
              response.text[:200])
        if response.status_code == 201:
            raw = claims_of(response.json()["session_token"])
            check("SES-01", "for exactly {M-EU-001} in the EU cell",
                  (raw["wall_scope"], raw["walls"], raw["region"]) == ("eu-m001", ["M-EU-001"], "EU"), str(raw)[:200])
            check("SES-01", "for the Risk agent's container, with the run id",
                  raw["holder"] == "agent-risk-m001" and raw["run"] and raw["exp"] - raw["iat"] == 600)
            check("SES-01", "the person is rob.risk's Keycloak sub", raw["sub"] == "person:" + claims_of(rob)["sub"])
        contexts = ses.call("ask-service", "GET", "/v1/contexts", bearer=rob)
        found = {item["context_id"]: item["agents"] for item in contexts.json().get("items", [])} \
            if contexts.status_code == 200 else None
        check("SES-07", "rob.risk's working contexts are those of demo-world.md",
              found == {"eu-m001": ["risk"], "eu-m002": ["risk"], "eu-public": ["research"]}, str(found))
    if gina:
        response = ses.open_session(bearer=gina, context="eu-m002", agent="risk")
        check("SES-02", "a risk analyst without M-EU-002 asking for {M-EU-002} is refused not_entitled",
              (response.status_code, code(response)) == (403, "not_entitled"), response.text[:200])
        response = ses.open_session(bearer=gina, context="eu-m001", agent="risk")
        check("SES-02", "the same person gets {M-EU-001}", response.status_code == 201, response.text[:200])
    if rob_signin:
        response = ses.open_session(bearer=rob_signin, context="eu-m001", agent="risk")
        check("SES-05", "a sign-in token that was not exchanged is refused keycloak_wrong_audience",
              (response.status_code, code(response)) == (401, "keycloak_wrong_audience"), response.text[:200])
    if kck10:
        header = len("Authorization: Bearer " + kck10)
        response = ses.open_session(bearer=kck10, context="eu-public", agent="research")
        check("KCK-10", f"the session service accepts the exchanged token of a person in 202 groups "
                        f"(an Authorization header of {header} bytes)", response.status_code == 201, response.text[:200])
        if response.status_code == 201:
            size = len(response.json()["session_token"])
            check("SES-20", f"the session token stays small ({size} characters)", size < 2000)
    if not any((rob, gina, rob_signin, kck10)):
        check("SES", "tokens were handed over", False, "none of ROB, GINA, ROB_SIGNIN, KCK10 is set")
    print(f"session service with real Keycloak tokens: {'all checks hold' if failed == 0 else f'{failed} FAIL'}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
