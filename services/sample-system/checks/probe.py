"""The systems path probed as a registered system sees it: through the door, with the sample
system's own client credentials and key. Run by services/sample-system/checks/stack_check.sh (and so by
l3.sh) in a throw-away container of the ifp/sample-system image that shares the network
namespace of api-door-<cell> (it calls http://localhost:<port>, as contract-tests does:
api/api-door.md, section 8), with the sample system's own key folder mounted read-only:

    docker run --rm -i --network container:<api-door> ... --entrypoint python ifp/sample-system - [case ...] < probe.py

It reuses the sample system's own code (app.door, app.config) from the image. Cases (all when
none is named):

    round    EDG-13, D2, QRY-25, SES-14: a whole round - token, system session (no-wall scope,
             holder sys-sample-dashboard), both operations, envelopes verified with the key of
             GET /v1/keys/envelope; the expected facts of ops-q1 (2) and ops-q2 (1)
    D1       GET /healthz: 200 ok
    D3       its OpenAPI document; the MCP metadata document (branch 26, merged)
    D4       EDG-14 (paths of people, Keycloak admin, ask-service, the portal): 404, empty body
    D5       other session-service paths through the door: 404, empty body
    D6       EDG-14, S5 (the agents' query API and steward paths with the system's own session):
             404 not_found or 403, never a fact
    D7       QRY-26, SES-15: no assertion; an assertion in the system's name signed with another
             key; the Keycloak token as session token; a request that names a scope; no token
    D8       a body of 2 MiB: 413, empty body
    D9       GET on the token path, POST on the metadata and OpenAPI paths: 405
    JKI-12   the system's public key is published (public/keys.json) and is the half of its
             own key; the session token issued to it names it as holder
    forged   only when SESSION_KEY_FILE names session-service's session key (L3): tokens made
             with the real session key - a walled system session, a system session for an agent
             contract - are refused by systems-query

One line "ok", "FAIL", "xfail" or "XPASS" per check; the last line says "all ok" or how many
failed; exit code 0 only when all counted checks are ok. Nothing it prints is a fact value.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import sys
import time

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import keys as keys_module
from ifp_common.assertion import AssertionSigner

from app.config import load_settings
from app.door import CONTRACT, Door, StepFailed

CASES = ("round", "D1", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "JKI-12", "forged")
failures = 0


def ok(what: str) -> None:
    print(f"ok    {what}", flush=True)


def bad(what: str) -> None:
    global failures
    failures += 1
    print(f"FAIL  {what}", flush=True)


def check(what: str, holds: bool) -> None:
    ok(what) if holds else bad(what)


def xcheck(what: str, holds: bool, until: str) -> None:
    """A case expected to fail until a later branch (strict: a pass is counted as a failure)."""
    global failures
    if holds:
        failures += 1
        print(f"XPASS {what} (expected to fail until {until}; that branch removes the mark)", flush=True)
    else:
        print(f"xfail {what} (until {until})", flush=True)


def code_of(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    error = body.get("error") if isinstance(body, dict) else None
    return error.get("code") if isinstance(error, dict) else None


def has_facts(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and isinstance(body.get("body"), dict) and bool(body["body"].get("facts"))


def payload(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


class Probe:
    def __init__(self):
        self.settings = load_settings()
        self.cell = self.settings.ifp_cell
        self.signer = AssertionSigner.from_env(self.settings.ifp_keys_dir)
        self.door = Door(door_url=self.settings.door_url, cell=self.cell, client_id=self.settings.system_client_id,
                         client_secret=self.settings.system_client_secret.get_secret_value(), signer=self.signer)
        self.http = httpx.Client(base_url=self.settings.door_url.rstrip("/"), timeout=30.0, trust_env=False,
                                 follow_redirects=False)
        self._session: tuple[str, str, dict] | None = None

    def assertion(self, audience: str, method: str, path: str, signer: AssertionSigner | None = None) -> dict:
        return {"X-IFP-Assertion": (signer or self.signer).make(audience, method, path)}

    def keycloak_token(self) -> str:
        async def get() -> str:
            async with self.door._client() as client:
                return await self.door.keycloak_token(client)
        return asyncio.run(get())

    def session(self) -> tuple[str, str, dict]:
        """(Keycloak token, session token, session) of a fresh system session, kept for the probe."""
        if self._session is None:
            async def get():
                async with self.door._client() as client:
                    keycloak = await self.door.keycloak_token(client)
                    token, session = await self.door.system_session(client, keycloak)
                    return keycloak, token, session
            self._session = asyncio.run(get())
        return self._session

    def call(self, method: str, path: str, *, audience: str = "systems-query", bearer: str | None = None,
             signer: AssertionSigner | None = None, sign: bool = True, **kw) -> httpx.Response:
        headers = dict(kw.pop("headers", {}))
        if sign:
            pth = path[len("/session"):] if path.startswith("/session/") else path
            headers.update(self.assertion(audience, method, pth.split("?")[0], signer))
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        return self.http.request(method, path, headers=headers, **kw)

    # ---------------------------------------------------------------- the cases

    def case_round(self) -> None:
        started = time.monotonic()
        try:
            result = asyncio.run(self.door.round())
        except StepFailed as failed:
            bad(f"EDG-13 D2 QRY-25 a whole round through the door: step {failed.step} {failed.code}")
            return
        took = int((time.monotonic() - started) * 1000)
        counts = [len(body["facts"]) for body in result.envelopes]
        check(f"EDG-13 D2 QRY-25 SES-14 token, system session, both operations, envelopes verified ({took} ms)", True)
        check(f"D2 every envelope signed by systems-query for scope {self.cell}-public",
              all(body["signer"] == "systems-query" and body["build"]["wall_scope"] == f"{self.cell}-public"
                  for body in result.envelopes))
        check(f"QRY-25 the expected facts of ops-q1 and ops-q2: {counts} (2 and 1)", counts == [2, 1])

    def case_D1(self) -> None:
        response = self.http.get("/healthz")
        check(f"D1 GET /healthz -> {response.status_code} {response.text!r}",
              response.status_code == 200 and response.text == "ok")

    def case_D3(self) -> None:
        _, token, _ = self.session()
        response = self.call("GET", f"/openapi/{CONTRACT}.json", bearer=token)
        paths = set((response.json() or {}).get("paths", {})) if response.status_code == 200 else set()
        check(f"D3 GET /openapi/{CONTRACT}.json -> {response.status_code}, its two operations",
              paths == {f"/v1/{CONTRACT}/funds_by_domicile", f"/v1/{CONTRACT}/fund_regulation"})
        response = self.call("GET", f"/.well-known/oauth-protected-resource/mcp/{CONTRACT}")
        check(f"D3 GET /.well-known/oauth-protected-resource/mcp/{CONTRACT} -> {response.status_code}",
              response.status_code == 200)

    def case_D4(self) -> None:
        for method, path in (("GET", "/realms/ifp/protocol/openid-connect/auth"), ("GET", "/realms/master/"),
                             ("GET", "/admin/"), ("GET", "/admin/master/console/"), ("GET", "/realms/ifp/account"),
                             ("GET", "/realms/ifp/protocol/openid-connect/certs"), ("GET", "/readyz"),
                             ("GET", "/"), ("GET", "/api/v1/me"), ("POST", "/api/v1/turns"),
                             ("GET", "/session/v1/contexts"), ("GET", "/metrics"), ("GET", "/health/ready")):
            response = self.http.request(method, path, headers=self.assertion("systems-query", method, path))
            check(f"D4 EDG-14 {method} {path} -> {response.status_code}, empty body",
                  response.status_code == 404 and response.content == b"")

    def case_D5(self) -> None:
        keycloak, _, _ = self.session()
        for method, path in (("POST", "/session/v1/sessions"), ("GET", "/session/v1/keys"),
                             ("POST", "/session/v1/steward-sessions"), ("GET", "/session/v1/keycloak/jwks"),
                             ("POST", "/session/v1/build-test-sessions"), ("GET", "/session/healthz")):
            response = self.call(method, path, audience="session-service", bearer=keycloak,
                                 json={} if method == "POST" else None)
            check(f"D5 {method} {path} -> {response.status_code}, empty body (session-service not reached)",
                  response.status_code == 404 and response.content == b"")

    def case_D6(self) -> None:
        _, token, _ = self.session()
        for path, body in (("/v1/risk/fund_holding_weight", {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"}),
                           ("/v1/risk/factor_exposure_changes", {"portfolio": "PRT-EU-M001"}),
                           ("/v1/ops/fund_holdings", {"fund": "FND-EU-0001"}),
                           (f"/v1/{CONTRACT}/fund_holdings", {"fund": "FND-EU-0001"}),
                           (f"/v1/{CONTRACT}/semantic_search", {"text": "funds"}),
                           ("/v1/steward/cypher", {"query": "MATCH (n) RETURN n", "all_walls": False}),
                           ("/v1/_platform/restriction_check", {"envelopes": []}),
                           ("/mcp/risk", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})):
            response = self.call("POST", path, bearer=token, json=body)
            check(f"D6 EDG-14 S5 POST {path} with the system's session -> {response.status_code} {code_of(response)}",
                  response.status_code in (403, 404) and not has_facts(response)
                  and (response.status_code != 404 or code_of(response) == "not_found"))

    def case_D7(self) -> None:
        keycloak, token, _ = self.session()
        path = f"/v1/{CONTRACT}/funds_by_domicile"
        body = {"jurisdiction": "JUR-LU" if self.cell == "eu" else "JUR-US"}
        response = self.call("POST", path, bearer=token, json=body, sign=False)
        check(f"D7 QRY-26 the session token without an assertion -> {response.status_code} {code_of(response)}",
              (response.status_code, code_of(response)) == (401, "assertion_missing") and not has_facts(response))
        other = AssertionSigner(self.signer.identity, self.cell, Ed25519PrivateKey.generate())
        response = self.call("POST", path, bearer=token, json=body, signer=other)
        check(f"D7 QRY-26 an assertion in the system's name signed with another key -> {response.status_code} "
              f"{code_of(response)}", (response.status_code, code_of(response)) == (401, "assertion_invalid"))
        response = self.call("POST", "/session/v1/system-sessions", audience="session-service", bearer=keycloak,
                             json={}, signer=other)
        check(f"D7 S4 a system session asked with another key -> {response.status_code} {code_of(response)}",
              (response.status_code, code_of(response)) == (401, "assertion_invalid"))
        response = self.call("POST", path, bearer=keycloak, json=body)
        check(f"D7 the Keycloak token used as a session token -> {response.status_code} {code_of(response)}",
              response.status_code == 401 and code_of(response) == "session_invalid")
        for asked in ({"wall_scope": f"{self.cell}-m001"}, {"context_id": f"{self.cell}-m001"},
                      {"walls": ["M-EU-001"]}):
            response = self.call("POST", "/session/v1/system-sessions", audience="session-service",
                                 bearer=keycloak, json=asked)
            check(f"SES-15 QRY-26 a system session that names {sorted(asked)[0]} -> {response.status_code} "
                  f"{code_of(response)}", (response.status_code, code_of(response)) == (422, "validation_failed"))
        response = self.call("POST", "/session/v1/system-sessions", audience="session-service", json={})
        check(f"D7 a system session without a Keycloak token -> {response.status_code} {code_of(response)}",
              (response.status_code, code_of(response)) == (401, "unauthenticated"))
        response = self.http.get("/v1/keys/envelope")
        check(f"D7 the envelope key without an assertion -> {response.status_code} {code_of(response)}",
              (response.status_code, code_of(response)) == (401, "assertion_missing"))

    def case_D8(self) -> None:
        _, token, _ = self.session()
        path = f"/v1/{CONTRACT}/funds_by_domicile"
        big = b'{"jurisdiction": "' + b"a" * (2 * 1024 * 1024) + b'"}'
        response = self.call("POST", path, bearer=token, content=big, headers={"Content-Type": "application/json"})
        check(f"D8 a body of 2 MiB -> {response.status_code}, empty body",
              response.status_code == 413 and response.content == b"")

    def case_D9(self) -> None:
        for method, path in (("GET", "/realms/ifp/protocol/openid-connect/token"),
                             ("GET", "/session/v1/system-sessions"),
                             ("POST", f"/.well-known/oauth-protected-resource/mcp/{CONTRACT}"),
                             ("POST", f"/openapi/{CONTRACT}.json")):
            response = self.http.request(method, path)
            check(f"D9 {method} {path} -> {response.status_code}", response.status_code == 405)

    def case_JKI_12(self) -> None:
        public_dir = os.path.join(self.settings.ifp_keys_dir, "public")
        kid = f"{self.cell}.{self.signer.identity}.assertion"
        try:
            keyset = keys_module.KeySet.load(self.settings.ifp_keys_dir, cell=self.cell)
            found = keyset.find(kid)
        except Exception as exc:  # a missing or unreadable public folder
            bad(f"JKI-12 the public key set in {public_dir} cannot be read ({type(exc).__name__})")
            return
        own = keys_module.own_private_key("assertion", self.settings.ifp_keys_dir).public_key()
        raw = serialization.Encoding.Raw, serialization.PublicFormat.Raw
        check(f"JKI-12 {kid} is published and is the public half of the system's own key",
              found is not None and found[1].public_bytes(*raw) == own.public_bytes(*raw))
        _, token, session = self.session()
        claims = payload(token)
        check(f"JKI-12 the session token issued to the system is bound to it: holder {claims.get('holder')}, "
              f"scope {claims.get('wall_scope')}, walls {claims.get('walls')}",
              claims.get("holder") == self.signer.identity and claims.get("wall_scope") == f"{self.cell}-public"
              and claims.get("walls") == [] and claims.get("kind") == "system"
              and session.get("holder") == self.signer.identity)

    def case_forged(self) -> None:
        key_file = os.environ.get("SESSION_KEY_FILE")
        if not key_file:
            print("skip  forged: SESSION_KEY_FILE is not set (L3 only)", flush=True)
            return
        from ifp_common import _jws

        with open(key_file, "rb") as handle:
            session_key = serialization.load_pem_private_key(handle.read(), password=None)
        _, token, _ = self.session()
        base = payload(token)

        def forged(open_sid: bool = False, **changes) -> str:
            # open_sid: keep the sid of the system's real, open session, so that the request
            # passes step 4 of api/query-api.md section 4 (session open) and reaches step 5
            now = int(time.time())
            sid = base["sid"] if open_sid else "ses_" + secrets.token_hex(16)
            claims = dict(base, sid=sid, jti=sid, iat=now, nbf=now, exp=now + 600, **changes)
            return _jws.encode("ifp-session+jwt", f"{self.cell}.session-service.session", claims, session_key)

        path = f"/v1/{CONTRACT}/funds_by_domicile"
        body = {"jurisdiction": "JUR-LU" if self.cell == "eu" else "JUR-US"}
        for scope, walls in ((f"{self.cell}-m001", ["M-EU-001"]), (f"{self.cell}-rl01", ["RL-EU-01"])):
            response = self.call("POST", path, bearer=forged(wall_scope=scope, walls=walls), json=body)
            check(f"QRY-26 a walled system session ({scope}) made with the real session key -> "
                  f"{response.status_code} {code_of(response)}",
                  (response.status_code, code_of(response)) == (401, "session_invalid") and not has_facts(response))
        # A new sid would be refused at step 4 (401 session_closed: session-service knows no such
        # session) before the contract is looked at; with the open sid the systems instance must
        # refuse the agent contract at step 5 (404: it does not serve it).
        response = self.call("POST", "/v1/risk/fund_holding_weight",
                             bearer=forged(open_sid=True, contract="risk", projection="risk",
                                           purpose="risk_oversight"),
                             json={"fund": "FND-GL-0001", "instrument": "INS-GL-0003"})
        check(f"case 27 a system session for an agent contract -> {response.status_code} {code_of(response)}",
              response.status_code in (403, 404) and not has_facts(response))


def main(argv: list[str]) -> int:
    wanted = [name for name in argv if name != "-"] or list(CASES)
    unknown = [name for name in wanted if name not in CASES]
    if unknown:
        print(f"FAIL  unknown case(s): {unknown}; known: {list(CASES)}")
        return 2
    probe = Probe()
    for name in wanted:
        try:
            getattr(probe, "case_" + name.replace("-", "_"))()
        except Exception as exc:  # a case that could not run is a failure, not a stop
            bad(f"{name} could not run: {type(exc).__name__}")
    print(f"systems probe: {'all ok' if failures == 0 else f'{failures} FAIL'}", flush=True)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
