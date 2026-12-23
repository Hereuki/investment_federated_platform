"""Helpers of the database tests: the portal's calls to ask-service (its assertion and a person's
token), the stand-ins' test paths, the database.

The runner holds the key volume read-only: it signs as the portal with private/portal.
"""

from __future__ import annotations

import json
import os
import time

import httpx
import psycopg
from psycopg.rows import dict_row

from ifp_common import keys
from ifp_common.assertion import AssertionSigner

ASK = os.environ.get("ASK_URL", "http://ask-service-eu:8000")
TWIN = os.environ.get("ASK_TWIN_URL", "http://ask-service-twin-eu:8000")
FAKES = os.environ.get("FAKES_URL", "http://fakes:8000")
SLICE_QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
_SIGNER = None


def signer() -> AssertionSigner:
    global _SIGNER
    if _SIGNER is None:
        _SIGNER = AssertionSigner("portal", "eu", keys.load_private_key("assertion", "/keys-portal"))
    return _SIGNER


def token(who: str = "rob", exp_in: int = 300) -> str:
    return control("token", {"who": who, "exp_in": exp_in})["token"]


def control(name: str, body=None):
    response = httpx.post(f"{FAKES}/_test/{name}", json=body if body is not None else {}, timeout=10)
    assert response.status_code == 200, response.text
    return response.json()


def call(method: str, path: str, who: str | None = "rob", *, body=None, base: str = ASK, person: str | None = None,
         headers: dict | None = None, timeout: float = 30) -> httpx.Response:
    sent = {"X-IFP-Assertion": signer().make("ask-service", method, path)}
    if person is None and who is not None:
        person = token(who)
    if person is not None:
        sent["Authorization"] = "Bearer " + person
    sent.update(headers or {})
    return httpx.request(method, base + path, json=body, headers=sent, timeout=timeout)


def turn_body(question: str = SLICE_QUESTION, *, context: str = "eu-m001", conversation=None, agent="automatic"):
    return {"question": question, "context_id": context, "conversation_id": conversation, "agent": agent,
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}


def parse_sse(text: str) -> list[tuple[int | None, str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        fields = dict(line.split(": ", 1) for line in lines if ": " in line)
        if "event" in fields:
            out.append((int(fields["id"]) if "id" in fields else None, fields["event"], json.loads(fields["data"])))
    return out


def events(turn_id: str, who: str = "rob", base: str = ASK) -> list:
    response = call("GET", f"/v1/turns/{turn_id}/events", who, base=base, timeout=120)
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def audit_events(event_type: str | None = None) -> list[dict]:
    found = httpx.post(f"{FAKES}/_test/events", json={}, timeout=10).json()
    return [e for e in found if event_type is None or e["event_type"] == event_type]


def sql(query: str, params: tuple = ()) -> list[dict]:
    with psycopg.connect(host=os.environ.get("PLATFORM_DB_HOST", "platform-db-eu"), dbname="ask", user="ask_owner",
                         password=os.environ["IFP_PW_ASK_OWNER"], row_factory=dict_row, connect_timeout=5) as conn:
        return list(conn.execute(query, params).fetchall())


def wait_ready(base: str, seconds: float = 120, path: str = "/readyz") -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(base + path, timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise AssertionError(f"{base} is not ready")
