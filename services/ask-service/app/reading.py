"""GET /v1/turns/{turn_id}: a turn with its content, after a fresh platform check
(api/ask-service.md, 5.6).

The content is never kept here: for an answered turn it is fetched from the audit store with a
fresh session of the person for the conversation's context, agent and time pair; every
envelope's signature is checked; query-api says which facts are restricted today; ask-service
writes its own answer.reopened event; the session is closed. Any other status opens no session
and returns no content.
"""

from __future__ import annotations

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app.clients import error_code_of, json_of
from app.messages import message, no_approved_query_message
from app.runtime import Runtime
from app.turns import open_session, restricted_facts, signed_bodies
from app.views import receipt, refuse, route_from_stored

CONTENT_PENDING = ("received", "running", "filing")
REFUSAL_STATUSES = ("refused", "failed", "not_recorded", "interrupted", "cancelled")


def _ts(value) -> str | None:
    from ifp_common import clock

    return clock.ts(value) if value is not None else None


def time_pair(row: dict) -> dict:
    if row["time_mode"] == "fixed":
        return {"mode": "fixed", "as_of": row["as_of"].isoformat() if row["as_of"] else None,
                "known_at": _ts(row["known_at"])}
    return {"mode": "latest"}


def skeleton(rt: Runtime, row: dict) -> dict:
    scope = rt.release.scope(row["wall_scope"])
    contract = rt.release.agent(row["agent"])
    status = row["status"]
    refusal = None
    if status in REFUSAL_STATUSES:
        code = row.get("refusal_code") or "run_failed"
        text = no_approved_query_message(contract.description) if code == "no_approved_query" and contract else message(code)
        refusal = {"code": code, "message": text,
                   "audit_ref": row.get("answer_ref") if code in ("model_refused", "no_approved_query") else None}
    return {
        "turn_id": row["turn_id"], "conversation_id": row["conversation_id"], "seq": row["seq"],
        "status": status,
        "content_state": "pending" if status in CONTENT_PENDING else "none",
        "context": {"context_id": row["wall_scope"], "label": scope.label if scope else row["wall_scope"],
                    "region": scope.region if scope else None},
        "route": {"agent": row["agent"], "display_name": contract.display_name if contract else row["agent"],
                  "routed": row["routed"],
                  "reason_code": "chosen" if row["routed"] == "chosen" else row.get("route_reason_code"),
                  "alternatives": [], "model_route": route_from_stored(row.get("model_route"))},
        "time": time_pair(row),
        "question": None, "answer": None, "evidence": [], "withheld": None, "receipt": None,
        "refusal": refusal,
        "created_at": _ts(row.get("created_at")), "finished_at": _ts(row.get("finished_at")),
    }


async def read_turn(rt: Runtime, row: dict, person_token: str) -> dict:
    out = skeleton(rt, row)
    if row["status"] != "answered" or not row.get("answer_ref"):
        return out
    # 2: a fresh session for the conversation's context, agent and time pair. It carries no
    # question, so conversation, turn, run and question hash are all null (session-service 5.3).
    token, session = await open_session(
        rt, person_token=person_token, context_id=row["wall_scope"], agent=row["agent"], time_pair=out["time"],
        conversation_id=None, turn_id=None, run_id=None, question_hash=None, wait=rt.neighbours.request_wait)
    sid = session["sid"]
    try:
        return await _with_session(rt, row, out, token)
    finally:
        # 6: the session is closed (also when a later step refused).
        try:
            response = await rt.neighbours.session.call("POST", f"/v1/sessions/{sid}/close",
                                                        json={"reason": "answer_filed"})
            if response.status_code != 200:
                log_event("session_not_closed", "error", ids={"session_id": sid}, status=response.status_code)
        except IfpError:
            log_event("session_not_closed", "error", ids={"session_id": sid}, why="unreachable")


async def _reopened(rt: Runtime, token: str, answer_ref: str, state: str) -> None:
    """5: ask-service's own answer.reopened event, with what the person is shown."""
    await rt.audit.event("answer.reopened", session_token=token, fields={"answer_ref": answer_ref, "state": state})


async def _with_session(rt: Runtime, row: dict, out: dict, token: str) -> dict:
    answer_ref = row["answer_ref"]
    # 3: the audit service checks owner and wall scope and writes answer.reopened (released).
    try:
        response = await rt.neighbours.audit.call("GET", f"/v1/answers/{answer_ref}", params={"purpose": "reopen"},
                                                  bearer=token)
    except IfpError:
        raise refuse(503, "audit_unavailable") from None
    code = error_code_of(response)
    if response.status_code == 410 and code == "payload_erased":
        await _reopened(rt, token, answer_ref, "erased")
        out["content_state"] = "erased"
        out["receipt"] = None
        return out
    if response.status_code == 404:
        raise refuse(404, "not_found")
    stored = json_of(response)
    if response.status_code != 200 or not stored:
        if response.status_code < 500 and code is not None:
            rt.neighbours.audit.pass_on(response)
        raise refuse(503, "audit_unavailable")
    envelopes = stored.get("envelopes") or []
    bodies = signed_bodies(rt, envelopes)
    if bodies is None:
        # A stored envelope whose signature no longer holds is never shown.
        await _reopened(rt, token, answer_ref, "erased")
        out["content_state"] = "erased"
        return out
    # 4: which facts are restricted today; never shown without this check.
    try:
        restricted, notice = await restricted_facts(rt, token, envelopes)
    except IfpError as error:
        if error.status >= 500:
            raise refuse(503, "query_api_unavailable") from None
        raise
    answer = stored.get("answer") or {}
    citations = [c for c in answer.get("citations") or [] if isinstance(c, dict)]
    cited = {c.get("fact_id") for c in citations}
    state = "restricted_since" if cited & restricted else "shown"
    await _reopened(rt, token, answer_ref, state)
    fields = stored.get("fields") if isinstance(stored.get("fields"), dict) else {}
    out["content_state"] = state
    out["question"] = (stored.get("question") or {}).get("text")
    outside = [body["withheld"].get("items_outside_view") for body in bodies
               if isinstance(body.get("withheld"), dict) and isinstance(body["withheld"].get("items_outside_view"), int)]
    out["withheld"] = {"items_outside_view": max(outside) if outside else 0,
                       "standing_restriction_notice": notice,
                       "sources_left_out": [item for item in fields.get("sources_left_out") or []
                                            if isinstance(item, str)]}
    out["receipt"] = receipt(rt, answer_ref=answer_ref, filed_at=stored.get("filed_at")
                             or (stored.get("receipt") or {}).get("event_time"), fields=fields, envelopes=bodies)
    if state == "shown":
        text = answer.get("text") if isinstance(answer.get("text"), str) else ""
        by_marker = {c.get("marker"): c.get("fact_id") for c in citations}
        from app.turns import markers

        out["answer"] = {"text": text, "citations": [
            {"marker": number, "fact_id": by_marker.get(number), "verified": by_marker.get(number) is not None}
            for number in markers(text)]}
        out["evidence"] = [{"verified": True, "envelope": body} for body in bodies]
    return out
