"""The platform operation request_build: ask for a build for an earlier date (api/query-api.md 6.4).

Callers: the agent that holds the session, or ask-service (the "build one" flow of a turn). The
session's own time pair does not matter: the build is asked for the token's projection and
wall scope and the pair given in the body.

    1-5  credentials, session kind, session open, contract and operation   (api.py, as for every path)
    6    query.opened, the body as an encrypted payload
    7    parameters: the input schema of the OpenAPI document; then the two rules of 6.4:
         known_at is not in the future, as_of is not after the date of known_at  -> 422
    11   policy: opa, ifp/query/allow, kind platform, no build
         POST /v1/build-requests at registry-api (api/registry-api.md 5.6): kind requested,
         time_mode fixed, requested_by = the token's sub (person:<Keycloak sub>). The registry
         keeps the queue, applies the two early refusals (429 queue_cap_reached, 503 no_free_slot,
         passed on as they are) and returns the open or live request of the same pair again, so
         calling again is how a caller follows the request.
         build.requested (with the session token) when the registry made a new request; the
         registry writes that event only for requests by a service
    16   query.closed
    Answer: 202 while the build is not live, 200 once it is; a plain status document, not an
    envelope.

Steps 9, 10 and 12 to 15 do not apply: no build is read.
"""

from __future__ import annotations

import datetime
import re
import time

from fastapi import Request
from fastapi.responses import JSONResponse

from ifp_common.assertion import Caller
from ifp_common.clock import now
from ifp_common.deps import bearer_token
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from app import clients, shaping

OPERATION = "request_build"
REQUEST_STATUSES = ("queued", "claimed", "done", "failed", "refused")
_REQUEST_ID = re.compile(r"^req_[0-9a-f]{32}$")
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,60}$")

CAP_MESSAGE = "You have asked for as many views for earlier dates as one person may ask for in a day."
NO_SLOT_MESSAGE = "All places for views on request are in use. Try again later."
INTERNAL_MESSAGE = "An internal error occurred."

# The registry's refusals that are passed on as they are (6.4, "Errors").
PASSED_ON = {(429, "queue_cap_reached"): CAP_MESSAGE, (503, "no_free_slot"): NO_SLOT_MESSAGE}


def _parse_ts(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def check_time_pair(parameters: dict, at: datetime.datetime) -> tuple[str, str]:
    """The two rules of 6.4 beyond the input schema: known_at not in the future; as_of not after
    the (UTC) date of known_at. Returns (as_of, known_at) as given. Raises 422 validation_failed."""
    as_of, known_at = parameters["as_of"], parameters["known_at"]
    try:
        moment = _parse_ts(known_at)
        day = datetime.date.fromisoformat(as_of)
    except (TypeError, ValueError):
        raise shaping.validation_failed() from None
    if moment.tzinfo is None or moment > at:
        raise shaping.validation_failed()
    if day > moment.astimezone(datetime.timezone.utc).date():
        raise shaping.validation_failed()
    return as_of, known_at


def requester(session: SessionClaims) -> str:
    """requested_by = person:<the token's sub>. The session token's sub already reads
    person:<Keycloak sub> (tokens.md 3.1); a session of another subject type asks for nothing."""
    if session.sub_type != "person" or not session.sub.startswith("person:"):
        raise IfpError(403, "policy_denied", clients.POLICY_DENIED_MESSAGE)
    return session.sub


def _check_request(row: object) -> dict:
    """The fields of a build request this service relies on (api/registry-api.md 5.6)."""
    if not isinstance(row, dict):
        raise ValueError("request")
    if not (isinstance(row.get("request_id"), str) and _REQUEST_ID.fullmatch(row["request_id"])):
        raise ValueError("request_id")
    if row.get("status") not in REQUEST_STATUSES:
        raise ValueError("status")
    build_id = row.get("build_id")
    if build_id is not None and not (isinstance(build_id, str) and _BUILD_ID.fullmatch(build_id)):
        raise ValueError("build_id")
    for name in ("refusal_code", "failure_code"):
        code = row.get(name)
        if code is not None and not (isinstance(code, str) and _CODE.fullmatch(code)):
            raise ValueError(name)
    if not isinstance(row.get("existing", False), bool):
        raise ValueError("existing")
    return row


async def queue(client, body: dict) -> dict:
    """POST /v1/build-requests at registry-api. Returns the request (5.6). The two early
    refusals are passed on; a refusal of the body is validation_failed; anything else, or no
    answer, is registry_api_unavailable."""
    try:
        response = await clients._starting_retry(lambda: client.request("POST", "/v1/build-requests", json=body))
    except IfpError:
        raise clients.registry_unavailable() from None
    code = clients._error_code(response)
    if (response.status_code, code) in PASSED_ON:
        raise IfpError(response.status_code, code, PASSED_ON[(response.status_code, code)])
    if response.status_code == 422:
        raise shaping.validation_failed()
    if response.status_code not in (200, 201):
        log_event("registry_refused", "error", status=response.status_code, code=code)
        raise clients.registry_unavailable()
    try:
        row = _check_request(response.json())
    except (ValueError, KeyError, TypeError) as exc:
        log_event("registry_answer_invalid", "error", field=str(exc)[:60])
        raise clients.registry_unavailable() from None
    row["_new"] = response.status_code == 201 and row.get("existing") is False
    return row


def answer_of(row: dict, session: SessionClaims, audit_ref: str, as_of: str, known_at: str) -> dict:
    """The status document of 6.4 (the BuildRequest schema of the contract's OpenAPI document).
    The time pair is the one asked for, which the registry's request holds."""
    return {
        "request_id": row["request_id"],
        "status": row["status"],
        "projection": session.projection,
        "wall_scope": session.wall_scope,
        "time_pair": {"mode": "fixed", "as_of": as_of, "known_at": known_at},
        "build_id": row.get("build_id"),
        "refusal_code": row.get("refusal_code") or row.get("failure_code"),
        "audit_ref": audit_ref,
    }


def _closed_fields(started: float) -> dict:
    return {"envelope_id": None, "kind": None, "fact_count": 0, "truncated": False, "template_version": "platform",
            "duration_ms": int((time.monotonic() - started) * 1000), "standing_restriction_notice": False}


def _outcome(error: IfpError) -> str:
    return "error" if error.status >= 500 else "refused"


async def handle(rt, *, request: Request, caller: Caller, session: SessionClaims, contract: str,
                 credentials, ask_policy, parse_body, parameters_payload) -> JSONResponse:
    """POST /v1/<contract>/request_build. `credentials` and `ask_policy` are steps 3/5 and 11 of
    the application (api.py); `parse_body` and `parameters_payload` its body helpers."""
    token, _ = bearer_token(request)
    raw = await request.body()
    body, parsed = parse_body(raw) if len(raw) <= shaping.MAX_BODY_BYTES else (None, False)
    answer = await perform(rt, request=request, caller=caller, session=session, token=token, contract=contract,
                           raw=raw, body=body, parsed=parsed, surface="rest", credentials=credentials,
                           ask_policy=ask_policy, parameters_payload=parameters_payload)
    return JSONResponse(status_code=200 if answer["status"] == "done" else 202, content=answer)


async def perform(rt, *, request: Request, caller: Caller, session: SessionClaims, token: str, contract: str,
                  raw: bytes, body, parsed: bool, surface: str, credentials, ask_policy,
                  parameters_payload) -> dict:
    """Steps 3 to 16 of request_build on either surface (REST: `handle`; MCP: the tool
    request_build, api.py mcp_call). Returns the status document or raises the refusal."""
    started = time.monotonic()
    await credentials(request, caller, session, contract, OPERATION)                         # 3, 5
    generated = rt.generated
    opened = await rt.audit.opened(                                                          # 6
        "query.opened", session_token=token, ids={"operation": f"{contract}/{OPERATION}"},
        fields={"surface": surface, "caller": caller.identity, "instance": "query-api"},
        payloads=[parameters_payload(raw, body, parsed)])
    state: dict = {"decision_id": None, "build_id": None}
    try:
        if not parsed:
            raise shaping.validation_failed()
        parameters = shaping.check_parameters(                                                 # 7
            body, generated.request_schemas[(contract, OPERATION)], generated.components[contract], None)
        as_of, known_at = check_time_pair(parameters, now())
        requested_by = requester(session)
        try:
            state["decision_id"] = await ask_policy(caller, session, contract, OPERATION, "platform", None)  # 11
        except IfpError as error:
            state["decision_id"] = getattr(error, "decision_id", None)
            raise
        row = await queue(rt.registry.client, {
            "projection": session.projection, "wall_scope": session.wall_scope, "kind": "requested",
            "time_mode": "fixed", "as_of": as_of, "known_at": known_at, "requested_by": requested_by})
        state["build_id"] = row.get("build_id")
        if row["_new"]:
            # One event per new request; the registry writes none for a person's request.
            await rt.audit.event("build.requested", session_token=token, fields={
                "request_id": row["request_id"], "projection": session.projection, "time_mode": "fixed"})
        log_event("build_requested", ids={"session_id": session.sid, "build_id": state["build_id"]},
                  request_id=row["request_id"], status=row["status"], new=row["_new"])
        answer = answer_of(row, session, opened, as_of, known_at)
    except Exception as exc:
        error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
        if error is not exc:
            log_event("internal_error", "error", exception=type(exc).__name__)
        try:
            await rt.audit.closed(opened, "query.closed", outcome=_outcome(error), reason_code=error.code,
                                  ids={"decision_id": state["decision_id"]}, fields=_closed_fields(started))
        except IfpError:
            pass  # the refusal stands; the opened event without its pair is found by verify
        error.audit_ref = opened
        raise error from None
    await rt.audit.closed(opened, "query.closed",                                            # 16
                          ids={"build_id": state["build_id"], "decision_id": state["decision_id"]},
                          fields=_closed_fields(started))
    return answer
