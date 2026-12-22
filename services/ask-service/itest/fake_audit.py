"""A fake audit-service (api/audit-service.md, 5.1 and 5.2) for the compose test. Events and
answers are kept in memory. It checks the assertion, the session token where one is sent
(audience audit-service, not whether it is open), and on POST /v1/answers the question
reference, the envelopes (signature, session, run) and the citations.

    python -m ifp_common.serve itest.fake_audit:app     (IFP_SERVICE=audit-service)
GET /_events, GET /_answers: what was stored.
"""

from fastapi import Depends, Request

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, keyset_of, require_caller
from ifp_common.envelope import verify_envelope
from ifp_common.errors import IfpError
from ifp_common.ids import new_id
from ifp_common.session import verify_session_token
from ifp_common.settings import BaseSettings


class Settings(BaseSettings):
    pass


app = create_app(ifp_settings.load(Settings))
WRITERS = ("session-service", "ask-service", "llm-gateway", "query-api")
events: list = []
answers: list = []


def _session(request: Request, caller: Caller):
    token, _ = bearer_token(request)
    if not token:
        return None
    return verify_session_token(token, "audit-service", keyset_of(request.app), caller)


def _store(body: dict, caller: Caller, claims) -> dict:
    event_id = new_id("evt")
    ids = dict(body.get("ids") or {})
    if claims is not None:
        ids.update({"actor": claims.sub, "session_id": claims.sid, "run_id": claims.run, "turn_id": claims.trn,
                    "conversation_id": claims.cnv, "wall_scope": claims.wall_scope})
    events.append({**body, "ids": ids, "event_id": event_id, "caller": caller.identity, "with_session": bool(claims)})
    return {"event_id": event_id, "seq": len(events), "event_time": ts(now())}


@app.post("/v1/events", status_code=201)
async def post_event(request: Request, caller: Caller = Depends(require_caller(*WRITERS))):
    body = await request.json()
    stored = _store(body, caller, _session(request, caller))
    return {**stored, "payload_refs": [{"payload_id": new_id("pay"), "kind": p["kind"], "content_hmac": "x" * 43}
                                       for p in body.get("payloads", [])]}


@app.post("/v1/answers", status_code=201)
async def post_answer(request: Request, caller: Caller = Depends(require_caller("ask-service"))):
    claims = _session(request, caller)
    if claims is None:
        raise IfpError(401, "session_missing", "A session token is required.")
    body = await request.json()
    question = next((e for e in events if e["event_id"] == body["question_ref"]), None)
    if question is None or question["event_type"] != "question.received" or question["ids"]["turn_id"] != claims.trn:
        raise IfpError(422, "question_ref_invalid", "Unknown question reference.")
    if any(a["turn_id"] == claims.trn for a in answers):
        raise IfpError(409, "answer_already_filed", "An answer is filed for this turn.")
    facts = set()
    for envelope in body["envelopes"]:
        envelope_body = verify_envelope(envelope, keyset_of(request.app), session_id=claims.sid, run_id=claims.run)
        facts.update(f["fact_id"] for f in envelope_body["facts"])
    if any(c["fact_id"] not in facts for c in body["answer"]["citations"]):
        raise IfpError(422, "citation_unknown", "A citation names no fact of the envelopes.")
    stored = _store({"event_type": "answer.filed", "outcome": body.get("outcome", "ok"),
                     "fields": body.get("fields", {})}, caller, claims)
    answers.append({"answer_ref": stored["event_id"], "turn_id": claims.trn, "answer": body["answer"],
                    "envelope_ids": [e["body"]["envelope_id"] for e in body["envelopes"]],
                    "fields": body.get("fields", {})})
    return {"answer_ref": stored["event_id"], "question_ref": body["question_ref"], "seq": stored["seq"],
            "event_time": stored["event_time"], "chain_hash": "0" * 64, "answer_hmac": "x" * 43,
            "envelope_ids": answers[-1]["envelope_ids"], "anchored": False, "anchor_seq": None}


@app.get("/_events")
async def list_events():
    return events


@app.get("/_answers")
async def list_answers():
    return answers
