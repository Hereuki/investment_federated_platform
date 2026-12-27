"""The life of a turn after POST /v1/turns returned (api/ask-service.md, section 6).

    work.task = asyncio.create_task(run_turn(rt, work))

Steps: view for an earlier date (fixed time pair), view, history (follow-ups), run opened at
the gateway, agent started and watched, answer of record, evidence check, filed, session
closed, released. A step that fails ends the turn with a status, an `error` event with the
code, and `done`; the run is closed at the gateway and the session is closed.

Rules kept here:
- the answer text is put in the stream only after audit-service has filed it (step 10);
- what the agent sends is never passed on: its stream is reduced to operation names of the
  contract and two known stage words; the answer, the evidence and the outcome come from the
  gateway (GET /v1/runs/{run_id}/answer);
- every envelope is checked before it is filed or shown; an item that fails is dropped and
  counted;
- nothing of a question, an answer or a fact is written to the database or a log.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import time

from ifp_common import clock
from ifp_common.envelope import verify_envelope
from ifp_common.errors import IfpError
from ifp_common.ids import new_id
from ifp_common.logging import log_event

from app.clients import error_code_of, json_of
from app.messages import message, no_approved_query_message
from app.runtime import Runtime, Work
from app.views import ENGINE_OF_BACKEND, parse_ts, receipt, stamps_of

RENEW_BELOW_SECONDS = 60
MAX_STREAM_LINE = 16 * 1024
MAX_STREAM_EVENTS = 10_000
STAGES_WRITING = ("calling_model", "writing_answer")
AGENT_EVENTS = ("status", "tool", "error", "done")
_MARKER = re.compile(r"\[(\d{1,4})\]")
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# The platform operations' one-line summaries (api/query-api.md, section 6): the compiled
# contracts list their names only.
PLATFORM_SUMMARIES = {
    "semantic_search": "Search the build's text chunks by meaning.",
    "series_at": "Points of a series, as the build holds them.",
    "latest_value": "The latest tick value, labelled live.",
    "request_build": "Ask for a build for an earlier date.",
    "catalog_lookup": "Facts about data products.",
    "query_plan": "Build a checked read-only query of this view when no other operation answers the question.",
}
# The query API's own refusal codes that end a run without evidence as a refusal (5.4).
REFUSED_CODES_OF_REGISTRY = ("queue_cap_reached", "no_free_slot", "row_cap_exceeded", "time_pair_not_allowed")


class Ending(Exception):
    """The turn ends without an answer: status, code, and the error event's extras."""

    def __init__(self, status: str, code: str, *, audit_ref: str | None = None, can_build: bool = False,
                 text: str | None = None):
        super().__init__(code)
        self.status = status
        self.code = code if _CODE.fullmatch(code or "") else "run_failed"
        self.audit_ref = audit_ref
        self.can_build = can_build
        self.text = text  # the error event's message when it is not the code's fixed sentence


def _now() -> datetime.datetime:
    return clock.now()


async def status(work: Work, code: str, detail: dict | None = None) -> None:
    await work.stream.put("status", code=code, detail=detail)


# ------------------------------------------------------------------ the session


async def close_session(rt: Runtime, work: Work, reason: str) -> None:
    """POST /v1/sessions/{sid}/close (assertion only). Logged on failure; the session expires
    by itself."""
    try:
        response = await rt.neighbours.session.call("POST", f"/v1/sessions/{work.sid}/close",
                                                    json={"reason": reason}, wait=rt.neighbours.background_wait)
        if response.status_code != 200:
            log_event("session_not_closed", "error", ids={"session_id": work.sid, "turn_id": work.turn_id},
                      status=response.status_code, code=error_code_of(response))
    except IfpError:
        log_event("session_not_closed", "error", ids={"session_id": work.sid, "turn_id": work.turn_id},
                  why="unreachable")


async def open_session(rt: Runtime, *, person_token: str, context_id: str, agent: str, time_pair: dict,
                       conversation_id: str | None, turn_id: str | None, run_id: str | None,
                       question_hash: str | None, wait: float) -> tuple[str, dict]:
    """POST /v1/sessions (api/session-service.md 5.3). Returns (token, session). Refusals of
    session-service are passed on; no answer: 503 session_service_unavailable."""
    body = {"context_id": context_id, "agent": agent, "time_pair": time_pair, "conversation_id": conversation_id,
            "turn_id": turn_id, "run_id": run_id, "question_hash": question_hash}
    try:
        response = await rt.neighbours.session.call("POST", "/v1/sessions", json=body, bearer=person_token,
                                                    wait=wait)
    except IfpError:
        raise IfpError(503, "session_service_unavailable", message("session_service_unavailable")) from None
    if response.status_code == 201:
        answer = json_of(response) or {}
        token, session = answer.get("session_token"), answer.get("session")
        if isinstance(token, str) and isinstance(session, dict) and isinstance(session.get("sid"), str):
            return token, session
        raise IfpError(503, "session_service_unavailable", message("session_service_unavailable"))
    if response.status_code >= 500 and error_code_of(response) is None:
        raise IfpError(503, "session_service_unavailable", message("session_service_unavailable"))
    rt.neighbours.session.pass_on(response)
    raise IfpError(503, "session_service_unavailable", message("session_service_unavailable"))


async def ensure_session(rt: Runtime, work: Work) -> None:
    """Before a step: a session with less than 60 seconds left is closed (turn_failed) and a new
    one is opened with the same conversation and turn ids, question hash and a new run id."""
    left = (work.expires_at - _now()).total_seconds()
    if left >= RENEW_BELOW_SECONDS:
        return
    await close_session(rt, work, "turn_failed")
    run_id = new_id("run")
    try:
        token, session = await open_session(
            rt, person_token=work.person_token, context_id=work.scope.id, agent=work.agent,
            time_pair=work.time, conversation_id=work.conversation_id, turn_id=work.turn_id, run_id=run_id,
            question_hash=work.question_hash, wait=rt.neighbours.background_wait)
    except IfpError as error:
        raise Ending("refused" if error.status in (401, 403) else "failed", error.code) from None
    work.session_token, work.sid, work.run_id = token, session["sid"], run_id
    work.expires_at = parse_ts(session.get("expires_at")) or (_now() + datetime.timedelta(seconds=600))
    await rt.store.update_turn(work.turn_id, session_id=work.sid, run_id=work.run_id)


# ------------------------------------------------------------------ steps 2 and 3: the view


async def resolve(rt: Runtime, work: Work) -> dict | None:
    """POST /v1/builds/resolve; None for 404 no_live_build."""
    body = {"projection": work.contract.projection, "wall_scope": work.scope.id, "time_pair": work.time}
    try:
        response = await rt.neighbours.registry.call("POST", "/v1/builds/resolve", json=body,
                                                     wait=rt.neighbours.background_wait)
    except IfpError:
        raise Ending("failed", "registry_api_unavailable") from None
    if response.status_code == 404:
        return None
    answer = json_of(response)
    if response.status_code != 200 or not answer or not isinstance(answer.get("build"), dict):
        raise Ending("failed", "registry_api_unavailable")
    return answer


async def build_for_date(rt: Runtime, work: Work) -> None:
    """Step 2: a fixed time pair with no live view. Refused, or asked for and waited for."""
    if not work.build_if_missing:
        raise Ending("refused", "no_build_for_time_pair", can_build=True)
    await ensure_session(rt, work)
    path = f"/v1/{work.contract.contract}/request_build"
    params = {"as_of": work.time["as_of"], "known_at": work.time["known_at"]}
    try:
        response = await rt.neighbours.query.call("POST", path, json=params, bearer=work.session_token,
                                                  wait=rt.neighbours.background_wait, final_codes=("no_free_slot",))
    except IfpError:
        raise Ending("failed", "query_api_unavailable") from None
    answer = json_of(response) or {}
    code = error_code_of(response)
    if response.status_code not in (200, 202) or not isinstance(answer.get("request_id"), str):
        if code in ("queue_cap_reached", "no_free_slot", "policy_denied", "not_entitled"):
            raise Ending("refused", code)
        if response.status_code >= 500 or code is None:
            raise Ending("failed", "query_api_unavailable")
        raise Ending("refused", code)
    request_id = answer["request_id"]
    await status(work, "build_requested", {"request_id": request_id})
    deadline = time.monotonic() + rt.settings.build_wait_max_seconds
    shown = None
    while True:
        try:
            # 5.7: a caller that acts for a session names its wall scope (the registry answers
            # 422 without it, and 404 for a request of another scope).
            polled = await rt.neighbours.registry.call("GET", f"/v1/build-requests/{request_id}",
                                                       params={"wall_scope": work.scope.id},
                                                       wait=rt.neighbours.background_wait)
            state = json_of(polled) if polled.status_code == 200 else None
        except IfpError:
            state = None
        if state is None:
            raise Ending("failed", "registry_api_unavailable")
        request_status = state.get("status")
        progress = {"queued": "queued", "done": "live"}.get(request_status)
        if request_status == "claimed":
            progress = "testing" if state.get("build_status") == "testing" else "building"
        if progress is not None and progress != shown:
            shown = progress
            await status(work, "build_progress", {"state": progress})
        if request_status == "done":
            return
        if request_status == "refused":
            raise Ending("refused", state.get("refusal_code") or "time_pair_not_allowed")
        if request_status == "failed":
            raise Ending("refused", "build_failed")
        if time.monotonic() >= deadline:
            raise Ending("refused", "build_not_ready")
        await asyncio.sleep(rt.settings.build_poll_seconds)
        await ensure_session(rt, work)


async def view(rt: Runtime, work: Work) -> dict:
    """Steps 2 and 3: the build the turn answers from, its stamps and its withheld facts."""
    await ensure_session(rt, work)
    resolved = await resolve(rt, work)
    if resolved is None and work.time.get("mode") == "fixed":
        await build_for_date(rt, work)
        resolved = await resolve(rt, work)
    if resolved is None:
        if work.time.get("mode") == "fixed":
            raise Ending("refused", "no_build_for_time_pair", can_build=True)
        raise Ending("refused", "build_unavailable")
    build = resolved["build"]
    stamps = stamps_of(build)
    published = parse_ts(build.get("published_at"))
    if stamps is None or published is None:
        raise Ending("failed", "registry_api_unavailable")
    if work.time.get("mode") == "latest":
        age = (_now() - published).total_seconds()
        if age > work.contract.max_age_hours * 3600:
            raise Ending("refused", "build_too_stale")
    await status(work, "reading_view", {"built_at": build.get("published_at")})
    return {"stamps": stamps, "build": build,
            "standing_restriction_notice": resolved.get("standing_restriction_notice") is True,
            "items_outside_view": build.get("items_outside_view") if isinstance(build.get("items_outside_view"), int)
            else 0,
            "sources_left_out": [item for item in build.get("sources_left_out") or [] if isinstance(item, str)]
            if work.time.get("mode") == "fixed" else []}


# ------------------------------------------------------------------ step 5: history


async def restricted_facts(rt: Runtime, token: str, envelopes: list[dict]) -> tuple[set[str], bool]:
    """POST /v1/_platform/restriction_check (api/query-api.md 5.5): the fact ids that may no
    longer be shown, and today's standing restriction notice. Raises
    IfpError(503, query_api_unavailable) without a clear answer."""
    if not envelopes:
        return set(), False
    unavailable = IfpError(503, "query_api_unavailable", message("query_api_unavailable"))
    try:
        response = await rt.neighbours.query.call("POST", "/v1/_platform/restriction_check",
                                                  json={"envelopes": envelopes[:50]}, bearer=token)
    except IfpError:
        raise unavailable from None
    answer = json_of(response)
    if response.status_code != 200 or not answer or not isinstance(answer.get("restricted_fact_ids"), list):
        if response.status_code < 500 and error_code_of(response) is not None:
            rt.neighbours.query.pass_on(response)
        raise unavailable
    return ({item for item in answer["restricted_fact_ids"] if isinstance(item, str)},
            answer.get("standing_restriction_notice") is True)


def signed_bodies(rt: Runtime, envelopes: list) -> list[dict] | None:
    """The bodies of stored envelopes whose signature still holds (query-api's key of this
    cell); None if any fails."""
    bodies = []
    for envelope in envelopes:
        try:
            bodies.append(verify_envelope(envelope, rt.keyset, signer="query-api"))
        except IfpError:
            return None
    return bodies


async def history(rt: Runtime, work: Work) -> list[dict]:
    """Up to HISTORY_MAX_TURNS earlier answered turns, rebuilt from the audit store under
    today's rules. A turn that cannot be fetched, whose signature fails, or that cites a fact
    restricted since, is left out. This step never fails the turn."""
    if work.seq <= 1 or rt.settings.history_max_turns < 1:
        return []
    try:
        earlier = await rt.store.answered_before(work.conversation_id, work.seq, rt.settings.history_max_turns)
    except IfpError:
        return []
    out = []
    for row in earlier:
        try:
            response = await rt.neighbours.audit.call("GET", f"/v1/answers/{row['answer_ref']}",
                                                      params={"purpose": "history"}, bearer=work.session_token)
            stored = json_of(response) if response.status_code == 200 else None
            if not stored or stored.get("outcome") != "ok":
                continue
            envelopes = stored.get("envelopes") or []
            bodies = signed_bodies(rt, envelopes)
            if bodies is None:
                continue
            cited = {c.get("fact_id") for c in (stored.get("answer") or {}).get("citations") or []}
            restricted, _ = await restricted_facts(rt, work.session_token, envelopes)
            if cited & restricted:
                continue
            question = (stored.get("question") or {}).get("text")
            answer = (stored.get("answer") or {}).get("text")
            if not isinstance(question, str) or not question or not isinstance(answer, str):
                continue
            out.append({"seq": row["seq"], "question": question, "answer": answer, "envelopes": envelopes})
        except IfpError:
            continue
    return out


# ------------------------------------------------------------------ step 6: the run


async def open_run(rt: Runtime, work: Work, stamps: dict, earlier: list[dict]) -> dict:
    if not work.shown:
        raise Ending("refused", "no_model_permitted")
    await ensure_session(rt, work)
    body = {"question": work.question, "history": earlier, "build": stamps, "accept_model_routes": work.shown}
    # Branch 56b: the three closest operations of the agent, for the gateway's fallback (names only).
    try:
        candidates = await rt.router.candidates(work.agent, work.scope.slug, work.question)
    except Exception:  # noqa: BLE001 - no candidate is no fault: the fallback offers query_plan alone
        candidates = []
    if candidates:
        body["candidates"] = candidates
    try:
        response = await rt.neighbours.gateway.call("POST", "/v1/runs", json=body, bearer=work.session_token,
                                                    wait=rt.neighbours.background_wait)
    except IfpError:
        raise Ending("failed", "llm_gateway_unavailable") from None
    answer = json_of(response) or {}
    if response.status_code == 201 and answer.get("plan_mode") in ("guided", "model"):
        work.run_opened = True
        work.plan_mode = answer["plan_mode"]
        return answer
    code = error_code_of(response)
    if code == "no_model_permitted":
        raise Ending("refused", "no_model_permitted")
    if code == "model_route_not_accepted":
        raise Ending("refused", "model_route_not_shown")
    if code == "transcript_too_large":
        raise Ending("failed", "transcript_too_large")
    if response.status_code == 503 and code is None:
        raise Ending("failed", "llm_gateway_unavailable")
    raise Ending("failed", "run_failed")


async def close_run(rt: Runtime, work: Work, reason: str) -> None:
    try:
        response = await rt.neighbours.gateway.call("POST", f"/v1/runs/{work.run_id}/close", json={"reason": reason},
                                                    bearer=work.session_token, wait=rt.neighbours.background_wait)
        if response.status_code != 200:
            log_event("run_not_closed", "warning", ids={"run_id": work.run_id, "turn_id": work.turn_id},
                      status=response.status_code, code=error_code_of(response))
    except IfpError:
        log_event("run_not_closed", "warning", ids={"run_id": work.run_id, "turn_id": work.turn_id}, why="unreachable")


# ------------------------------------------------------------------ step 7: the agent


def _summary(rt: Runtime, work: Work, operation: object) -> str | None:
    if not isinstance(operation, str):
        return None
    found = work.contract.summaries.get(operation)
    if found is None:
        return None
    return found or PLATFORM_SUMMARIES.get(operation, "")


async def watch(rt: Runtime, work: Work, response, route: str) -> bool:
    """Read the agent's stream as hints. Returns True when it ended with a `done` event.
    Only `tool` events that name an operation of the contract (as calling_operation) and the
    first stage calling_model or writing_answer (as writing_answer) are passed on."""
    writing_shown = False
    event, data_lines, count = None, [], 0
    async for line in response.aiter_lines():
        if len(line) > MAX_STREAM_LINE:
            continue
        if line == "":
            if event in AGENT_EVENTS and data_lines:
                count += 1
                if count > MAX_STREAM_EVENTS:
                    return False
                try:
                    data = json.loads("\n".join(data_lines))
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    if event == "tool":
                        summary = _summary(rt, work, data.get("operation"))
                        if summary is not None:
                            await status(work, "calling_operation",
                                         {"operation": data["operation"], "summary": summary})
                    elif event == "status" and data.get("stage") in STAGES_WRITING and not writing_shown:
                        writing_shown = True
                        await status(work, "writing_answer", {"route": route})
                    elif event == "done":
                        return True
            event, data_lines = None, []
            continue
        if line.startswith(":"):
            continue
        name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if name == "event":
            event = value
        elif name == "data":
            data_lines.append(value)
    return False


async def run_agent(rt: Runtime, work: Work, route: str) -> str:
    """Start the agent container and watch it until it ends or TURN_TIMEOUT_SECONDS passes.
    Returns "done", "ended" (the stream ended without done) or "timeout"."""
    client = rt.neighbours.agent(work.agent, work.scope.slug)
    body = {"run_id": work.run_id, "question": work.question, "plan_mode": work.plan_mode,
            "time_pair": work.time, "cross_region": False}
    deadline = time.monotonic() + rt.settings.turn_timeout_seconds
    start_deadline = time.monotonic() + rt.neighbours.agent_start_wait
    pause = 0.25
    while True:
        try:
            async with client.stream("POST", "/v1/runs", json=body, bearer=work.session_token) as response:
                if response.status_code == 200:
                    work.agent_started = True
                    left = max(deadline - time.monotonic(), 0.001)
                    try:
                        ended = await asyncio.wait_for(watch(rt, work, response, route), timeout=left)
                    except asyncio.TimeoutError:
                        return "timeout"
                    except Exception as exc:  # a stream that breaks: the gateway still has the record
                        log_event("agent_stream_broken", "warning", ids={"run_id": work.run_id},
                                  exception=type(exc).__name__)
                        return "ended"
                    return "done" if ended else "ended"
                await response.aread()
                code = error_code_of(response)
                if response.status_code == 503 and time.monotonic() + pause < start_deadline:
                    pass  # the container is starting: asked again
                elif response.status_code in (429, 503):
                    log_event("agent_refused_start", "warning", ids={"run_id": work.run_id},
                              status=response.status_code, code=code)
                    raise Ending("failed", "agent_unavailable")
                else:
                    log_event("agent_refused_start", "error", ids={"run_id": work.run_id},
                              status=response.status_code, code=code)
                    raise Ending("failed", "run_failed")
        except IfpError:
            if time.monotonic() + pause >= start_deadline:
                raise Ending("failed", "agent_unavailable") from None
        await asyncio.sleep(pause)
        pause = min(pause * 2, 2.0)


async def cancel_agent(rt: Runtime, work: Work) -> None:
    """POST /v1/runs/{run_id}/cancel at the agent: a courtesy, best effort."""
    try:
        await rt.neighbours.agent(work.agent, work.scope.slug).request(
            "POST", f"/v1/runs/{work.run_id}/cancel", bearer=work.session_token)
    except Exception:  # noqa: BLE001 - the run is closed at the gateway anyway
        pass


# ------------------------------------------------------------------ step 8: the answer of record


async def answer_of_record(rt: Runtime, work: Work, how: str) -> dict:
    deadline = time.monotonic() + (rt.neighbours.answer_grace if how == "done" else 0.0)
    while True:
        try:
            response = await rt.neighbours.gateway.call("GET", f"/v1/runs/{work.run_id}/answer",
                                                        bearer=work.session_token, wait=rt.neighbours.background_wait)
        except IfpError:
            raise Ending("failed", "llm_gateway_unavailable") from None
        if response.status_code == 200:
            record = json_of(response)
            if record and record.get("run_id") == work.run_id and record.get("status") in (
                    "final", "refused", "failed", "cancelled"):
                return record
            raise Ending("failed", "run_failed")
        if error_code_of(response) == "run_not_finished" and time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            continue
        raise Ending("failed", "run_failed")


# ------------------------------------------------------------------ steps 9 and 10: check and file


def check_evidence(rt: Runtime, work: Work, record: dict) -> dict:
    """Step 9: every envelope signed by this cell's query-api for this session and run; every
    citation pointing at a fact of a checked envelope. What fails is dropped and counted."""
    kept, bodies, seen, dropped = [], [], set(), 0
    for envelope in record.get("envelopes") or []:
        try:
            body = verify_envelope(envelope, rt.keyset, signer="query-api", session_id=work.sid, run_id=work.run_id)
        except IfpError:
            dropped += 1
            continue
        if body["cell"] != rt.settings.ifp_cell or body["envelope_id"] in seen:
            dropped += 1
            continue
        seen.add(body["envelope_id"])
        kept.append(envelope)
        bodies.append(body)
    facts = {fact["fact_id"] for body in bodies for fact in body["facts"]}
    answer = record.get("answer") or {}
    citations, citations_dropped = [], 0
    for citation in answer.get("citations") or []:
        if (isinstance(citation, dict) and isinstance(citation.get("marker"), int)
                and not isinstance(citation.get("marker"), bool) and citation.get("fact_id") in facts):
            citations.append({"marker": citation["marker"], "fact_id": citation["fact_id"]})
        else:
            citations_dropped += 1
    unresolved = answer.get("unresolved_citations") if isinstance(answer.get("unresolved_citations"), int) else 0
    state = "verified" if dropped == 0 and citations_dropped == 0 and unresolved == 0 else "incomplete"
    return {"envelopes": kept, "bodies": bodies, "citations": citations, "evidence_dropped": dropped,
            "citations_dropped": citations_dropped, "evidence_state": state,
            "fact_count": sum(len(body["facts"]) for body in bodies)}


def model_fields(record: dict) -> dict:
    model = record.get("model") or {}
    return {"model_route": model.get("route") if model.get("route") in ("local", "hosted") else None,
            "model": model.get("model"), "engine": ENGINE_OF_BACKEND.get(model.get("backend")),
            "plan_mode": model.get("plan_mode")}


def _text_ok(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:/@+=,#-]{0,200}", value) is not None


async def file_answer(rt: Runtime, work: Work, *, text: str, citations: list[dict], envelopes: list[dict],
                      fields: dict, outcome: str = "ok", reason_code: str | None = None) -> dict:
    """POST /v1/answers at audit-service with the session token (api/audit-service.md 5.2).
    Returns the receipt; raises Ending(not_recorded) when it is not filed."""
    fields = {key: value for key, value in fields.items() if value is None or not isinstance(value, str)
              or _text_ok(value)}
    body = {"question_ref": work.question_ref, "outcome": outcome, "reason_code": reason_code,
            "answer": {"text": text, "citations": citations}, "envelopes": envelopes, "fields": fields}
    try:
        response = await rt.neighbours.audit.call("POST", "/v1/answers", json=body, bearer=work.session_token,
                                                  wait=rt.neighbours.background_wait)
    except IfpError:
        raise Ending("not_recorded", "answer_not_recorded") from None
    answer = json_of(response) or {}
    if response.status_code != 201 or not isinstance(answer.get("answer_ref"), str):
        log_event("answer_not_filed", "error", ids={"turn_id": work.turn_id, "run_id": work.run_id},
                  status=response.status_code, code=error_code_of(response))
        raise Ending("not_recorded", "answer_not_recorded")
    return answer


def markers(text: str) -> list[int]:
    out = []
    for found in _MARKER.finditer(text or ""):
        number = int(found.group(1))
        if number >= 1 and number not in out:
            out.append(number)
    return out


# ------------------------------------------------------------------ the whole turn


async def answered(rt: Runtime, work: Work, record: dict, view_info: dict) -> None:
    await status(work, "filing_answer")
    await rt.store.update_turn(work.turn_id, status="filing")
    checked = check_evidence(rt, work, record)
    text = (record.get("answer") or {}).get("text") or ""
    operations = []
    for body in checked["bodies"]:
        name = f"{body['operation'].get('contract')}/{body['operation'].get('name')}"
        if name not in operations:
            operations.append(name)
    fields = dict(model_fields(record), evidence_state=checked["evidence_state"],
                  envelope_count=len(checked["envelopes"]), fact_count=checked["fact_count"],
                  citation_count=len(checked["citations"]), evidence_dropped=checked["evidence_dropped"],
                  citations_dropped=checked["citations_dropped"], operations=operations,
                  gateway_refs=[ref for ref in record.get("audit_refs") or [] if _text_ok(ref)][:20],
                  agent=work.agent, sources_left_out=[item for item in view_info["sources_left_out"]
                                                      if _text_ok(item)][:50])
    filed = await file_answer(rt, work, text=text, citations=checked["citations"], envelopes=checked["envelopes"],
                              fields=fields)
    answer_ref = filed["answer_ref"]
    await rt.store.update_turn(work.turn_id, status="answered", answer_ref=answer_ref,
                               evidence_state=checked["evidence_state"], finished_at=_now())
    work.phase = "ended"
    await close_session(rt, work, "answer_filed")
    for body in checked["bodies"]:
        await work.stream.put("evidence", verified=True, envelope=body)
    await work.stream.put("text", text=text)
    by_marker = {citation["marker"]: citation["fact_id"] for citation in checked["citations"]}
    for number in markers(text):
        fact_id = by_marker.get(number)
        await work.stream.put("citation", marker=number, fact_id=fact_id, verified=fact_id is not None)
    outside = [body["withheld"].get("items_outside_view") for body in checked["bodies"]
               if isinstance(body.get("withheld"), dict) and isinstance(body["withheld"].get("items_outside_view"), int)]
    notice = view_info["standing_restriction_notice"] or any(
        isinstance(body.get("withheld"), dict) and body["withheld"].get("standing_restriction_notice") is True
        for body in checked["bodies"])
    await work.stream.put("withheld", items_outside_view=max(outside) if outside else view_info["items_outside_view"],
                          standing_restriction_notice=notice, sources_left_out=view_info["sources_left_out"])
    shown = receipt(rt, answer_ref=answer_ref, filed_at=filed.get("event_time"), fields=fields,
                    envelopes=checked["bodies"])
    await work.stream.put("receipt", **shown)
    await work.stream.put("done", status="answered", receipt_ref=answer_ref, evidence_state=checked["evidence_state"])
    log_event("turn_answered", ids={"turn_id": work.turn_id, "run_id": work.run_id, "session_id": work.sid},
              envelopes=len(checked["envelopes"]), dropped=checked["evidence_dropped"] + checked["citations_dropped"],
              evidence_state=checked["evidence_state"])


async def model_declined(rt: Runtime, work: Work, record: dict) -> None:
    """The model declined, or the run looked nothing up (refusal.code no_approved_query, branch
    39): the refusal is filed (outcome refused, reason model_refused or no_approved_query), so the
    person gets a refusal with a receipt reference; no text is released."""
    code = "no_approved_query" if (record.get("refusal") or {}).get("code") == "no_approved_query" else "model_refused"
    fields = dict(model_fields(record), evidence_state=None, envelope_count=0, fact_count=0, citation_count=0,
                  evidence_dropped=0, citations_dropped=0, operations=[],
                  gateway_refs=[ref for ref in record.get("audit_refs") or [] if _text_ok(ref)][:20],
                  agent=work.agent)
    filed = await file_answer(rt, work, text="", citations=[], envelopes=[], fields=fields, outcome="refused",
                              reason_code=code)
    text = no_approved_query_message(work.contract.description) if code == "no_approved_query" else None
    raise Ending("refused", code, audit_ref=filed["answer_ref"], text=text)


async def steps(rt: Runtime, work: Work) -> None:
    view_info = await view(rt, work)
    earlier = await history(rt, work)
    opened = await open_run(rt, work, view_info["stamps"], earlier)
    stored = "hosted" if opened.get("route") == "hosted" else ("stub" if opened.get("backend") == "stub" else "local")
    await rt.store.update_turn(work.turn_id, model_route=stored)
    how = await run_agent(rt, work, opened.get("route") or "local")
    if how == "timeout":
        await cancel_agent(rt, work)
        raise Ending("failed", "run_failed")
    record = await answer_of_record(rt, work, how)
    outcome = record["status"]
    if outcome == "refused":
        await model_declined(rt, work, record)
    if outcome == "failed":
        code = record.get("failure_code") if isinstance(record.get("failure_code"), str) else ""
        if code in ("no_model_permitted", "transcript_too_large") or code.endswith("_unavailable"):
            raise Ending("refused" if code == "no_model_permitted" else "failed", code)
        raise Ending("failed", "run_failed")
    if outcome != "final":
        raise Ending("failed", "run_failed")
    if not record.get("envelopes") and record.get("operation_errors"):
        first = record["operation_errors"][0] if isinstance(record["operation_errors"][0], dict) else {}
        code = first.get("error_code") if isinstance(first.get("error_code"), str) else "operation_failed"
        raise Ending("refused", code if _CODE.fullmatch(code) else "operation_failed")
    await answered(rt, work, record, view_info)


async def end(rt: Runtime, work: Work, ending: Ending, *, cancelled: bool = False) -> None:
    """Every ending that is not `answered`: run closed at the gateway, session closed, row
    updated, `error` and `done` in the stream."""
    work.phase = "ended"
    reason = "cancelled" if cancelled else "turn_failed"
    if work.run_opened:
        await close_run(rt, work, reason)
    await close_session(rt, work, reason)
    values = {"status": ending.status, "refusal_code": ending.code, "finished_at": _now()}
    if ending.code in ("model_refused", "no_approved_query") and ending.audit_ref:
        values["answer_ref"] = ending.audit_ref
    try:
        await rt.store.update_turn(work.turn_id, **values)
    except IfpError:
        log_event("turn_not_updated", "error", ids={"turn_id": work.turn_id}, status=ending.status)
    await work.stream.put("error", code=ending.code, message=ending.text or message(ending.code), audit_ref=ending.audit_ref,
                          fatal=True, can_build=ending.code == "no_build_for_time_pair")
    await work.stream.put("done", status=ending.status, receipt_ref=None, evidence_state=None)
    log_event("turn_ended", "info" if ending.status in ("refused", "cancelled") else "warning",
              ids={"turn_id": work.turn_id, "run_id": work.run_id, "session_id": work.sid},
              status=ending.status, code=ending.code)


async def run_turn(rt: Runtime, work: Work) -> None:
    try:
        try:
            await steps(rt, work)
        except Ending as ending:
            await end(rt, work, ending)
        except asyncio.CancelledError:
            if not work.cancel_requested:
                # The process stops: nothing is done; the next start marks the turn interrupted.
                raise
            if work.agent_started:
                await cancel_agent(rt, work)
            await end(rt, work, Ending("cancelled", "cancelled"), cancelled=True)
        except IfpError as error:
            status_of = "failed" if error.status >= 500 else "refused"
            await end(rt, work, Ending(status_of, error.code))
        except Exception as exc:  # a defect: the turn fails, the person sees run_failed
            log_event("turn_defect", "error", ids={"turn_id": work.turn_id}, exception=type(exc).__name__)
            await end(rt, work, Ending("failed", "run_failed"))
    except Exception as exc:  # the ending itself broke: the stream must still end
        log_event("turn_end_failed", "error", ids={"turn_id": work.turn_id}, exception=type(exc).__name__)
        if not work.stream.done:
            await work.stream.put("done", status="failed", receipt_ref=None, evidence_state=None)
    finally:
        work.phase = "ended"
        work.person_token = work.session_token = ""
        rt.work.pop(work.turn_id, None)
