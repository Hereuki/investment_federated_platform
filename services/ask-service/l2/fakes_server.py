"""The neighbours of ask-service for the database tests (level L2): the stand-ins of
tests/neighbours.py behind a port, under the host names of the cell (network aliases), with the
real key volume of keys-init:

    /keys/public            the cell's public keys (assertions of ask-service and portal checked)
    /keys-ses/own           session-service's session key (real session tokens are signed)
    /keys-qry/own           query-api's envelope key (real envelopes are signed)
    /keys-gw/own            llm-gateway's question-hash key (the question is compared with qh)

The realm key of the stand-in Keycloak is made at start; the runner asks for tokens at
POST /_test/token. Paths under /_test/ change the stand-ins' behaviour (the test runner only).

Started with: python -m ifp_common.serve fakes_server:app
Nothing here is part of the platform.
"""

from __future__ import annotations

import json
import sys

import httpx
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, "/app/tests")

from ifp_common import keys  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402
from ifp_common.walls import WallScopes  # noqa: E402

import neighbours  # noqa: E402

REALM_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SCOPES = WallScopes.load("/app/generated/policy/data.json")


def fresh() -> neighbours.FakePlatform:
    fake_keys = neighbours.FakeKeys(
        keyset=KeySet.load("/keys", cell="eu"),
        session_key=keys.load_private_key("session", "/keys-ses"),
        envelope_key=keys.load_private_key("envelope", "/keys-qry"),
        question_key=keys.load_secret("question-hash", "/keys-gw"),
        realm_key=REALM_KEY)
    platform = neighbours.FakePlatform(fake_keys, scopes=SCOPES)
    platform.add_build("eu-m001", "risk")
    platform.add_build("eu-m002", "risk")
    return platform


state = {"platform": fresh()}
SETTABLE = {"agent_mode", "answer_mode", "session_refusal", "audit_fail", "registry_down", "gateway_down",
            "embedding_down", "restricted", "erased", "query_down", "session_down", "audit_down", "runs_down"}


def _json(body, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


async def control(request: httpx.Request) -> httpx.Response:
    platform = state["platform"]
    path = request.url.path
    body = json.loads(request.content or b"null")
    if path == "/_test/reset":
        state["platform"] = fresh()
        return _json({"ok": True})
    if path == "/_test/set":
        for name, value in body.items():
            if name not in SETTABLE:
                return _json({"unknown": name}, 400)
            if name == "session_refusal" and value is not None:
                value = tuple(value)
            if name in ("audit_fail", "restricted", "erased"):
                value = set(value)
            setattr(platform, name, value)
        return _json({"ok": True})
    if path == "/_test/token":
        return _json({"token": platform.keycloak_token(body.get("who", "rob"), exp_in=int(body.get("exp_in", 300)))})
    if path == "/_test/events":
        return _json(platform.events)
    if path == "/_test/sessions":
        return _json({sid: held["closed"] for sid, held in platform.sessions.items()})
    if path == "/_test/runs":
        return _json({run_id: {"status": run.status, "close_reason": run.close_reason, "history": len(run.history)}
                      for run_id, run in platform.runs.items()})
    if path == "/_test/agent":
        return _json({"runs": platform.agent_runs, "cancelled": platform.agent_cancelled})
    return _json({"unknown": path}, 404)


def platform_proxy():
    class Proxy:
        async def handle(self, request):
            return await state["platform"].handle(request)

    return Proxy()


app = neighbours.asgi_app(platform_proxy(), control)
