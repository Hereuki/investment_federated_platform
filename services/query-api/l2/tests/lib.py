"""Helpers of the service and stack tests of query-api (../../compose.test.yaml).

The runner holds the whole key volume read-only at /keys. To act as one identity it makes a key
folder of that identity under /tmp/ids/<identity> (own -> /keys/private/<identity>, public ->
/keys/public), the layout every service reads. It acts as:

    ask-service          opens and closes sessions (as ask-service does for a turn)
    agent-<agent>-<slug> calls query-api with a session it holds
    query-api            asks the registry what it answered query-api (QRY-12)
    oversight-service    adds and removes a restriction at the real registry, with an approval
                         token signed with the session key (as session-service issues it)
    wall-tests           an identity no allow-list holds

Also a command line for checks/l2.sh: python -m lib build|slot <projection> <wall_scope>.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
import uuid

import httpx

sys.path.insert(0, "/app/checks")

from ifp_common import _jws, hashes, keys  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

QUERY = "http://query-api-eu:8000"
QUERY_FAKEREG = "http://query-api-fakereg-eu:8000"
QUERY_SQL = "http://query-api-sql-eu:8000"
SESSION = "http://session-service-eu:8000"
REGISTRY = "http://registry-api-eu:8000"
FAKE_REGISTRY = "http://fake-registry-eu:8000"
SCRATCH = "/tmp"
AUDIENCE = {QUERY: "query-api", QUERY_FAKEREG: "query-api", QUERY_SQL: "query-api", SESSION: "session-service", REGISTRY: "registry-api",
            FAKE_REGISTRY: "registry-api"}
PORTAL_SECRET = os.environ.get("IFP_KC_SECRET_PORTAL_EU", "")

# Who may ask for which agent in which scope (docs/contracts/demo-world.md, 4).
PEOPLE = {
    ("research", "eu-public"): "rita.research", ("research", "eu-rl01"): "rita.research",
    ("risk", "eu-m001"): "rob.risk", ("risk", "eu-m002"): "rob.risk",
    ("client", "eu-m001"): "clara.client", ("client", "eu-m002"): "chen.client",
    ("trading", "eu-m001"): "tom.trader", ("ops", "eu-public"): "olga.ops",
}


def identity_dir(identity: str) -> str:
    folder = os.path.join("/tmp/ids", identity)
    if not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
        os.symlink(f"/keys/private/{identity}", os.path.join(folder, "own"))
        os.symlink("/keys/public", os.path.join(folder, "public"))
    return folder


def signer(identity: str) -> AssertionSigner:
    return AssertionSigner(identity, "eu", keys.load_private_key("assertion", identity_dir(identity)))


def keyset() -> KeySet:
    return KeySet.load(identity_dir("wall-tests"), cell="eu")


def call(identity: str | None, base: str, method: str, path: str, *, json_body=None, bearer: str | None = None,
         approval: str | None = None, params: dict | None = None, content: bytes | None = None,
         timeout: float = 60) -> httpx.Response:
    headers = {}
    if identity is not None:
        headers["X-IFP-Assertion"] = signer(identity).make(AUDIENCE[base], method, path)
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    if approval is not None:
        headers["X-IFP-Approval"] = approval
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        if content is not None:
            headers["Content-Type"] = "application/json"
            return client.request(method, base + path, content=content, headers=headers, params=params)
        return client.request(method, base + path, json=json_body, headers=headers, params=params)


# ------------------------------------------------------------------ people and sessions


_person_tokens: dict[str, tuple[float, str]] = {}


def person_token(username: str) -> str:
    """The person's Keycloak token, exchanged for ifp-platform-eu (the slice check's sign-in:
    the authorization code flow with PKCE, as the portal does)."""
    import slice_check

    cached = _person_tokens.get(username)
    if cached and time.time() - cached[0] < 200:
        return cached[1]
    os.environ["OIDC_CLIENT_ID"] = "ifp-portal-eu"
    os.environ["OIDC_CLIENT_SECRET"] = PORTAL_SECRET
    os.environ["PLATFORM_AUDIENCE"] = "ifp-platform-eu"
    token = slice_check.signin(username)
    _person_tokens[username] = (time.time(), token)
    return token


QUESTION = "A question of the query API's stack tests."


def open_session(agent: str = "risk", scope: str = "eu-m001", *, username: str | None = None,
                 time_pair: dict | None = None) -> dict:
    """A session for one turn, as ask-service opens it. Returns the 201 body plus the token."""
    username = username or PEOPLE[(agent, scope)]
    question_key = keys.load_secret("question-hash", identity_dir("ask-service"))
    body = {"context_id": scope, "agent": agent, "time_pair": time_pair or {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16), "question_hash": hashes.question_hash(question_key, QUESTION)}
    response = call("ask-service", SESSION, "POST", "/v1/sessions", json_body=body, bearer=person_token(username))
    assert response.status_code == 201, response.text
    answer = response.json()
    answer["holder"] = answer["session"]["holder"]
    return answer


def close_session(sid: str) -> httpx.Response:
    return call("ask-service", SESSION, "POST", f"/v1/sessions/{sid}/close", json_body={"reason": "answer_filed"})


def ask(session: dict, operation: str = "factor_exposure_changes", body: dict | None = None, *,
        contract: str | None = None, base: str = QUERY, identity: str | None = None) -> httpx.Response:
    contract = contract or session["session"]["contract"]
    return call(identity or session["holder"], base, "POST", f"/v1/{contract}/{operation}",
                json_body={"portfolio": "PRT-EU-M001"} if body is None else body, bearer=session["session_token"])


def mcp_call(session: dict, tool: str, arguments: dict, *, base: str = QUERY, contract: str | None = None):
    """tools/call with the official MCP Python SDK's client, stateless, revision 2026-07-28, as
    the agent runtime calls it (agents/_runtime/app/callees.py): one POST with a fresh
    assertion and the session token. Returns the SDK's CallToolResult."""
    import asyncio

    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    contract = contract or session["session"]["contract"]
    holder, token = session["holder"], session["session_token"]

    class PlatformAuth(httpx2.Auth):
        def auth_flow(self, request):
            path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
            request.headers["X-IFP-Assertion"] = signer(holder).make("query-api", request.method, path)
            request.headers["Authorization"] = "Bearer " + token
            yield request

    async def run():
        http = httpx2.AsyncClient(auth=PlatformAuth(), trust_env=False, timeout=httpx2.Timeout(60))
        async with http, Client(streamable_http_client(f"{base}/mcp/{contract}", http_client=http,
                                                       terminate_on_close=False),
                                mode="2026-07-28", validate_tool_results=False, cache=None,
                                read_timeout_seconds=60) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def mcp_raw(session: dict, method: str, params: dict | None = None, *, contract: str | None = None) -> httpx.Response:
    """One JSON-RPC POST by hand, with the headers and request meta the revision asks for."""
    contract = contract or session["session"]["contract"]
    path = f"/mcp/{contract}"
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "l2", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    headers = {"X-IFP-Assertion": signer(session["holder"]).make("query-api", "POST", path),
               "Authorization": "Bearer " + session["session_token"], "Mcp-Method": method,
               "MCP-Protocol-Version": "2026-07-28", "Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=60, trust_env=False) as client:
        return client.post(QUERY + path, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                               "params": dict(params or {}, _meta=meta)}, headers=headers)


def save(name: str, value: dict) -> None:
    with open(os.path.join("/scratch", name + ".json"), "w") as handle:
        json.dump(value, handle)


def load(name: str) -> dict:
    with open(os.path.join("/scratch", name + ".json")) as handle:
        return json.load(handle)


# ------------------------------------------------------------------ registry, restrictions


def resolve(projection: str, wall_scope: str) -> dict:
    response = call("query-api", REGISTRY, "POST", "/v1/builds/resolve",
                    json_body={"projection": projection, "wall_scope": wall_scope, "time_pair": {"mode": "latest"}})
    assert response.status_code == 200, response.text
    return response.json()


def approval_token(kind: str, target: dict, reason_code: str = "inside_information") -> str:
    """An approval token as session-service issues it after two different people agreed
    (tokens.md 5.3), signed with the session key."""
    now = int(time.time())
    apr = "apr_" + secrets.token_hex(16)
    claims = {"iss": "session-service", "cell": "eu", "aud": "registry-api", "apr": apr, "jti": apr, "kind": kind,
              "requested_by": str(uuid.uuid4()), "approved_by": str(uuid.uuid4()), "target": target,
              "reason_code": reason_code, "iat": now, "exp": now + 120}
    key = keys.load_private_key("session", identity_dir("session-service"))
    return _jws.encode("ifp-approval+jwt", "eu.session-service.session", claims, key)


def add_restriction(entities: list[dict]) -> dict:
    approval = approval_token("restriction_add", {"entities": entities})
    response = call("oversight-service", REGISTRY, "POST", "/v1/restrictions",
                    json_body={"entities": entities, "reason_code": "inside_information"}, approval=approval)
    assert response.status_code == 201, response.text
    return response.json()


def remove_restriction(restriction_id: str) -> None:
    approval = approval_token("restriction_remove", {"restriction_id": restriction_id})
    response = call("oversight-service", REGISTRY, "DELETE", f"/v1/restrictions/{restriction_id}", approval=approval)
    assert response.status_code == 200, response.text


# ------------------------------------------------------------------ databases


def audit_rows(sql: str, params=()) -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(host="audit-db-eu", dbname="audit", user="audit_owner",
                         password=os.environ["AUDIT_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        return db.execute(sql, params).fetchall()


def record_rows(sql: str, params=()) -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(host="record-db-eu", dbname="record", user="record_owner",
                         password=os.environ["RECORD_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        return db.execute(sql, params).fetchall()


def wait(predicate, timeout: float = 120, every: float = 2, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} not reached within {timeout} s")
        time.sleep(every)


if __name__ == "__main__":
    command, projection, wall_scope = sys.argv[1:4]
    build = resolve(projection, wall_scope)["build"]
    print(build["build_id"] if command == "build" else f"{build['slot_no']:02d}")
