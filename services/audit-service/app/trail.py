"""The audit trail of one cell: appending, receipts, release, look-up, erasure.

docs/contracts/api/audit-service.md, sections 4 and 5. Everything here is plain synchronous
code on a "store" (app/store.py: PostgreSQL). The HTTP layer (app/api.py) checks credentials
and the shape of a request, then calls one method here; the command line (app/cli.py) and
the anchoring task (app/anchoring.py) use the same object.

One rule shapes this file: every check that depends on what the trail already holds is made
inside the same transaction that appends, after the chain lock is taken. Two writers
therefore cannot both pass a check that only one of them may pass (close a pair twice, file
two answers for one turn, use an approval twice), and the chain cannot fork.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from ifp_common import clock, hashes, walls
from ifp_common import ids as ifp_ids
from ifp_common.envelope import canonical_json, verify_envelope
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from app import crypto, eventtypes, validation, verify
from app.servicekeys import ServiceKeys
from app.validation import AnswerIn, EventIn, PayloadIn

IDENTITY = "audit-service"
OWN_ACTOR = "service:" + IDENTITY
TAIL_EVENTS = 1000
RELATED_LIMIT = 100

NOT_FOUND_MESSAGE = "Nothing was found at this address."
IDS_CONFLICT_MESSAGE = "The identifiers of the event do not agree with its session or its opened event."
PAIR_NOT_FOUND_MESSAGE = "The opened event of this closed event was not found."
PAIR_CLOSED_MESSAGE = "The opened event has been closed before."
QUESTION_REF_MESSAGE = "The question of this answer was not found."
ANSWER_FILED_MESSAGE = "An answer has already been filed for this turn."
ENVELOPE_INVALID_MESSAGE = "A result could not be verified."
ENVELOPE_UNKNOWN_MESSAGE = "A result was not recorded in this trail."
CITATION_MESSAGE = "A citation points at a fact that is in none of the results."
ERASED_MESSAGE = "This content has been erased."
STEWARD_MESSAGE = "This path needs a steward session."
OVERSIGHT_MESSAGE = "This event can be looked up only by the compliance function."
APPROVAL_USED_MESSAGE = "This approval has been used before."
ALREADY_ERASED_MESSAGE = "The key of this subject has already been destroyed."
DAMAGED_MESSAGE = "An internal error occurred."


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


@dataclass(frozen=True)
class Visibility:
    """What a steward session may look up (5.5)."""

    public_scope: str
    wall_scope: str
    all_walls: bool
    oversight: bool

    @classmethod
    def of(cls, session: SessionClaims) -> "Visibility":
        return cls(f"{session.cell}-public", session.wall_scope, session.all_walls is True,
                   session.flags.get("oversight") is True)

    def sees_scope(self, wall_scope: str | None) -> bool:
        return wall_scope is None or wall_scope in (self.public_scope, self.wall_scope) or self.all_walls

    def sees_type(self, event_type: str) -> bool:
        return self.oversight or not eventtypes.needs_oversight(event_type)


def session_ids(session: SessionClaims) -> dict:
    """The identifiers a session token gives to an event (5.1)."""
    return {
        "actor": session.sub, "session_id": session.sid, "run_id": session.run, "turn_id": session.trn,
        "conversation_id": session.cnv, "wall_scope": session.wall_scope,
    }


def require_steward(session: SessionClaims) -> None:
    if session.kind != "steward" or session.flags.get("steward") is not True:
        raise IfpError(403, "steward_session_required", STEWARD_MESSAGE)


def _ref_of(row: dict | None, kind: str) -> dict | None:
    if row is None:
        return None
    return next((ref for ref in row["payload_refs"] if ref.get("kind") == kind), None)


class Trail:
    def __init__(self, store, keys: ServiceKeys, settings, *, wall_scopes=None):
        """`wall_scopes`: the registered wall scopes; None means the policy data of the image."""
        self.store = store
        self.keys = keys
        self.settings = settings
        self.cell = settings.ifp_cell
        self._wall_scopes = wall_scopes
        # True while the server may still hold a destroyed key in its own files (scrub()).
        self.scrub_due = False

    def _is_scope_of_this_cell(self, wall_scope: str) -> bool:
        """True if the policy data registers this wall scope for this cell. Policy data that
        cannot be read registers nothing: a check that cannot be made refuses."""
        try:
            scopes = self._wall_scopes if self._wall_scopes is not None else walls.default_scopes()
            return scopes.get(wall_scope).cell == self.cell
        except (walls.UnknownWallScope, IfpError):
            return False

    # ------------------------------------------------------------------ appending

    def _open_subject_key(self, row: dict) -> bytes:
        try:
            return crypto.open_subject_key(
                self.keys.payload_master, row["subject_id"],
                crypto.Wrapped(bytes(row["wrapped_key"]), bytes(row["nonce"])))
        except crypto.Unreadable:
            log_event("subject_key_damaged", "error")
            raise IfpError(500, "internal_error", DAMAGED_MESSAGE) from None

    def _subject_key_for_write(self, tx, subject_id: str, now) -> bytes | None:
        """The key of a subject, made on first use. None for a subject erased earlier."""
        row = tx.subject_key(subject_id)
        if row is None:
            key, wrapped = crypto.new_subject_key(self.keys.payload_master, subject_id)
            tx.insert_subject_key({
                "subject_id": subject_id, "wrapped_key": wrapped.data, "nonce": wrapped.nonce,
                "created_at": now, "destroyed_at": None, "destroy_approval_id": None,
            })
            return key
        if row["wrapped_key"] is None:
            return None
        return self._open_subject_key(row)

    def _append(self, tx, *, event_type: str, service: str, ids: dict, outcome: str = "ok",
                reason_code: str | None = None, pair_of: str | None = None, fields: dict | None = None,
                payloads: tuple[PayloadIn, ...] = ()) -> dict:
        """Append one event with its payloads and shares. The caller holds the chain lock
        (store.write()). seq is the previous seq plus one; the hash covers the hash before."""
        last_seq, prev_hash = tx.tail()
        now = clock.now().replace(microsecond=0)
        event_id = ifp_ids.new_id("evt")
        actor = ids.get("actor")
        refs = []
        for payload in payloads:
            payload_id = ifp_ids.new_id("pay")
            own = [actor] if validation.is_person_or_system(actor) else []
            subjects = list(dict.fromkeys(own + list(payload.subjects)))
            subject_keys = {subject: self._subject_key_for_write(tx, subject, now) for subject in subjects}
            sealed = crypto.seal_payload(payload_id, payload.data, subject_keys)
            digest = crypto.content_hmac(self.keys.content_hash, payload.data)
            tx.insert_payload({
                "payload_id": payload_id, "event_id": event_id, "kind": payload.kind,
                "ciphertext": sealed.ciphertext, "nonce": sealed.nonce, "content_hmac": digest,
                "byte_length": len(payload.data), "created_at": now,
            })
            for subject, wrapped in sealed.shares.items():
                tx.insert_share({"payload_id": payload_id, "subject_id": subject,
                                 "wrapped_share": wrapped.data, "nonce": wrapped.nonce})
            refs.append({"payload_id": payload_id, "kind": payload.kind, "content_hmac": digest})
        row = {
            "seq": last_seq + 1, "event_id": event_id, "event_time": now, "event_type": event_type,
            "service": service, "outcome": outcome, "reason_code": reason_code, "pair_of": pair_of,
            "fields": dict(fields or {}), "payload_refs": refs,
        }
        for key in eventtypes.ID_KEYS:
            row[key] = ids.get(key)
        row["prev_hash"] = bytes(prev_hash)
        row["hash"] = bytes.fromhex(hashes.chain_hash(self.keys.chain, row["prev_hash"], verify.chain_event(row)))
        tx.insert_event(row)
        return row

    @staticmethod
    def _event_receipt(row: dict) -> dict:
        return {"event_id": row["event_id"], "seq": row["seq"], "event_time": clock.ts(row["event_time"]),
                "payload_refs": row["payload_refs"]}

    def own_event(self, event_type: str, *, fields: dict | None = None, outcome: str = "ok",
                  reason_code: str | None = None) -> dict:
        """An event audit-service writes in its own name (release.loaded, call.refused)."""
        with self.store.write() as tx:
            row = self._append(tx, event_type=event_type, service=IDENTITY, ids={"actor": OWN_ACTOR},
                               outcome=outcome, reason_code=reason_code, fields=fields)
        return self._event_receipt(row)

    # ------------------------------------------------------------------ POST /v1/events

    def _find_opened(self, tx, caller: str, event: EventIn) -> dict:
        """Check 7: the opened event exists, has the matching type, was written by this caller."""
        wanted = eventtypes.OPENED_OF[event.event_type]
        if event.pair_of is not None:
            opened = tx.event(event.pair_of)
        else:  # session.closed that names its session
            opened = tx.session_opened(event.ids["session_id"])
        if opened is None or opened["event_type"] != wanted or opened["service"] != caller:
            raise IfpError(422, "pair_not_found", PAIR_NOT_FOUND_MESSAGE)
        return opened

    @staticmethod
    def _ids_of_closed(opened: dict, given: dict) -> dict:
        """The ids of a closed event: copied from the opened event (4.4). A given id must be
        equal; build_id, operation and decision_id may fill a value the opened event lacked."""
        ids = {key: opened.get(key) for key in eventtypes.ID_KEYS}
        for key, value in given.items():
            if ids[key] is None and key in eventtypes.MAY_BE_ADDED_ON_CLOSE:
                ids[key] = value
            elif ids[key] != value:
                raise IfpError(422, "ids_conflict", IDS_CONFLICT_MESSAGE)
        return ids

    def _ids_of_event(self, caller: str, given: dict, session: SessionClaims | None,
                      event_type: str | None = None) -> dict:
        """The ids of any other event: from the session token when one was sent, else from
        `ids`; the actor defaults to the calling service (5.1).

        Without a session token nothing vouches for what the caller names, so two things are
        checked here: a service can name no other service as the actor (422 ids_conflict),
        and a wall scope must be one the policy data registers for this cell
        (422 validation_failed)."""
        if session is None:
            ids = dict(given)
            own = "service:" + caller
            if (ids.setdefault("actor", own) != own and ids["actor"].startswith("service:")
                    and ids["actor"] not in eventtypes.SERVICE_ACTORS.get((caller, event_type), ())):
                raise IfpError(422, "ids_conflict", IDS_CONFLICT_MESSAGE)
            if ids.get("wall_scope") is not None and not self._is_scope_of_this_cell(ids["wall_scope"]):
                raise validation.invalid()
            return ids
        ids = session_ids(session)
        for key, value in given.items():
            if key in ids:
                if ids[key] != value:
                    raise IfpError(422, "ids_conflict", IDS_CONFLICT_MESSAGE)
            else:
                ids[key] = value
        return ids

    def write_event(self, caller: str, event: EventIn, session: SessionClaims | None) -> dict:
        """Checks 6 to 11 of POST /v1/events; returns the 201 body."""
        with self.store.write() as tx:
            pair_of = None
            if event.event_type in eventtypes.OPENED_OF:
                opened = self._find_opened(tx, caller, event)                      # 7
                ids = self._ids_of_closed(opened, event.ids)                       # 6
                if tx.closed_events_of([opened["event_id"]]):                      # 8
                    raise IfpError(409, "pair_already_closed", PAIR_CLOSED_MESSAGE)
                pair_of = opened["event_id"]
            else:
                ids = self._ids_of_event(caller, event.ids, session, event.event_type)   # 6
            validation.check_fields(event.fields, self.settings.audit_max_fields_bytes)   # 9
            validation.check_payload_limits(                                         # 10
                event.payloads, ids.get("actor"), max_count=self.settings.audit_max_payloads_per_event,
                max_bytes=self.settings.audit_max_payload_bytes)
            row = self._append(tx, event_type=event.event_type, service=caller, ids=ids, outcome=event.outcome,
                               reason_code=event.reason_code, pair_of=pair_of, fields=event.fields,
                               payloads=event.payloads)                              # 11
        return self._event_receipt(row)

    # ------------------------------------------------------------------ POST /v1/answers

    @staticmethod
    def _envelope_record(tx, envelope_id: str, session_id: str) -> dict | None:
        """The payload reference under which this session's query.closed event recorded the
        envelope with this id: the first such event in chain order. Filing and release both
        use this one rule, so the envelope released is the envelope that was checked."""
        for event in tx.query_closed_for_envelope(envelope_id):
            if event["session_id"] == session_id:
                ref = _ref_of(event, "envelope")
                if ref is not None:
                    return ref
        return None

    def _receipt(self, tx, row: dict) -> dict:
        anchor = tx.first_anchor_at_or_after(row["seq"])
        answer_ref = _ref_of(row, "answer")
        return {
            "answer_ref": row["event_id"],
            "question_ref": row["fields"].get("question_ref"),
            "seq": row["seq"],
            "event_time": clock.ts(row["event_time"]),
            "chain_hash": bytes(row["hash"]).hex(),
            "answer_hmac": answer_ref["content_hmac"] if answer_ref else None,
            "envelope_ids": list(row["fields"].get("envelope_ids") or []),
            "anchored": anchor is not None,
            "anchor_seq": anchor["seq"] if anchor is not None else None,
            "queries": [self._query_of(tx, envelope_id, row["session_id"])
                        for envelope_id in row["fields"].get("envelope_ids") or []],
        }

    # The receipt's "how was this computed" (api/audit-service.md 5.2, from branch 45): from the
    # fields of the query.closed event that recorded each envelope; no payload is read.
    RECEIPT_QUERY_FIELDS = ("engine", "engine_version", "gds_version", "slot_identity", "seed", "caps",
                            "steps_reached", "completion_state")

    @classmethod
    def _query_of(cls, tx, envelope_id: str, session_id: str) -> dict:
        closed = next((event for event in tx.query_closed_for_envelope(envelope_id)
                       if event["session_id"] == session_id), None)
        fields = (closed or {}).get("fields") or {}
        operation = (closed or {}).get("operation")
        if operation is None and closed is not None and closed.get("pair_of"):
            opened = tx.event(closed["pair_of"])
            operation = (opened or {}).get("operation")
        entry = {"envelope_id": envelope_id, "operation": operation, "kind": fields.get("kind")}
        entry.update({name: fields.get(name) for name in cls.RECEIPT_QUERY_FIELDS})  # null before branch 45
        return entry

    def file_answer(self, session: SessionClaims, answer: AnswerIn) -> dict:
        """POST /v1/answers: writes answer.filed and returns the receipt."""
        with self.store.write() as tx:
            question = tx.event(answer.question_ref)
            if (session.trn is None or question is None or question["event_type"] != "question.received"
                    or question["turn_id"] != session.trn):
                raise IfpError(422, "question_ref_invalid", QUESTION_REF_MESSAGE)
            if tx.answer_filed_for_turn(session.trn) is not None:
                raise IfpError(409, "answer_already_filed", ANSWER_FILED_MESSAGE)

            bodies: dict[str, dict] = {}
            for envelope in answer.envelopes:
                try:
                    body = verify_envelope(envelope, self.keys.keyset, session_id=session.sid, run_id=session.run)
                except IfpError:
                    # A bad signature, an unknown key, another cell, another session or run.
                    raise IfpError(422, "envelope_invalid", ENVELOPE_INVALID_MESSAGE) from None
                if body["envelope_id"] in bodies:
                    raise IfpError(422, "envelope_invalid", ENVELOPE_INVALID_MESSAGE)
                bodies[body["envelope_id"]] = body

            recorded: list[str] = []
            for envelope in answer.envelopes:
                ref = self._envelope_record(tx, envelope["body"]["envelope_id"], session.sid)
                digest = crypto.content_hmac(self.keys.content_hash, canonical_json(envelope))
                if ref is None or not hashes.same(ref.get("content_hmac"), digest):
                    raise IfpError(422, "envelope_unknown", ENVELOPE_UNKNOWN_MESSAGE)
                recorded.append(ref["payload_id"])
            subjects = [share["subject_id"] for share in tx.shares_of(recorded)] if recorded else []

            facts = {fact["fact_id"] for body in bodies.values() for fact in body["facts"]}
            if any(citation["fact_id"] not in facts for citation in answer.answer["citations"]):
                raise IfpError(422, "citation_unknown", CITATION_MESSAGE)

            validation.check_fields(answer.fields, self.settings.audit_max_fields_bytes)
            payload = PayloadIn("answer", answer.answer_bytes, tuple(dict.fromkeys(subjects)))
            ids = session_ids(session)
            validation.check_payload_limits((payload,), ids["actor"], max_count=1,
                                            max_bytes=self.settings.audit_max_payload_bytes)
            fields = dict(answer.fields)
            fields["envelope_ids"] = list(bodies)
            fields["question_ref"] = answer.question_ref
            row = self._append(tx, event_type="answer.filed", service=IDENTITY, ids=ids, outcome=answer.outcome,
                               reason_code=answer.reason_code, fields=fields, payloads=(payload,))
            return self._receipt(tx, row)

    # ------------------------------------------------------------------ receipts and release

    @staticmethod
    def _owned_answer(tx, session: SessionClaims, answer_ref: str) -> dict:
        """The answer.filed event, if it is this session's to see. Checks 2 to 4 of 5.4: not
        an answer, another owner and another wall scope all read as "no such answer"."""
        row = tx.event(answer_ref) if ifp_ids.is_id(answer_ref, "evt") else None
        if row is None or row["event_type"] != "answer.filed":
            raise not_found()
        if not hashes.same(str(row["actor"]), session.sub):                 # owner
            raise not_found()
        if not hashes.same(str(row["wall_scope"]), session.wall_scope):     # wall scope
            raise not_found()
        return row

    def receipt(self, session: SessionClaims, answer_ref: str) -> dict:
        """GET /v1/receipts/{answer_ref}: no payload is read, no event is written."""
        with self.store.read() as tx:
            return self._receipt(tx, self._owned_answer(tx, session, answer_ref))

    def _open_payloads(self, tx, payload_ids: list[str]) -> dict[str, bytes]:
        """The clear bytes of some payloads. 410 payload_erased if a subject key any of them
        needs is gone; nothing is decrypted in that case."""
        payloads = {row["payload_id"]: row for row in tx.payloads(payload_ids)}
        if set(payloads) != set(payload_ids):
            log_event("payload_missing", "error", missing=len(set(payload_ids) - set(payloads)))
            raise IfpError(500, "internal_error", DAMAGED_MESSAGE)
        shares: dict[str, dict[str, crypto.Wrapped]] = {payload_id: {} for payload_id in payload_ids}
        for share in tx.shares_of(payload_ids):
            shares[share["payload_id"]][share["subject_id"]] = crypto.Wrapped(
                bytes(share["wrapped_share"]), bytes(share["nonce"]))
        subjects = sorted({subject for per_payload in shares.values() for subject in per_payload})
        key_rows = tx.subject_keys(subjects)
        erased = any(key_rows.get(subject) is None or key_rows[subject]["wrapped_key"] is None
                     for subject in subjects)
        erased = erased or any(len(wrapped.data) == 0 for per in shares.values() for wrapped in per.values())
        if erased:
            raise IfpError(410, "payload_erased", ERASED_MESSAGE)
        keys = {subject: self._open_subject_key(key_rows[subject]) for subject in subjects}
        out = {}
        for payload_id in payload_ids:
            row = payloads[payload_id]
            try:
                data = crypto.open_payload(payload_id, bytes(row["ciphertext"]), bytes(row["nonce"]),
                                           shares[payload_id], keys)
            except crypto.Unreadable:
                log_event("payload_damaged", "error", ids={"payload_id": payload_id})
                raise IfpError(500, "internal_error", DAMAGED_MESSAGE) from None
            if not hashes.same(crypto.content_hmac(self.keys.content_hash, data), row["content_hmac"]):
                log_event("payload_mismatch", "error", ids={"payload_id": payload_id})
                raise IfpError(500, "internal_error", DAMAGED_MESSAGE)
            out[payload_id] = data
        return out

    def release(self, session: SessionClaims, answer_ref: str, purpose: str) -> dict:
        """GET /v1/answers/{answer_ref}: owner and wall scope are checked here, whatever the
        caller says; answer.reopened is appended before anything is returned."""
        with self.store.write() as tx:
            row = self._owned_answer(tx, session, answer_ref)                # checks 2, 3, 4
            answer_id = _ref_of(row, "answer")["payload_id"]
            question_ref = _ref_of(tx.event(row["fields"]["question_ref"]), "question")
            question_id = question_ref["payload_id"] if question_ref else None
            envelope_ids: list[str] = []
            for envelope_id in row["fields"].get("envelope_ids") or []:
                ref = self._envelope_record(tx, envelope_id, row["session_id"])
                if ref is None:
                    log_event("envelope_record_missing", "error", ids={"event_id": row["event_id"]})
                    raise IfpError(500, "internal_error", DAMAGED_MESSAGE)
                envelope_ids.append(ref["payload_id"])
            wanted = [answer_id] + ([question_id] if question_id else []) + envelope_ids
            clear = self._open_payloads(tx, wanted)                           # check 5
            reopened = self._append(                                          # check 6
                tx, event_type="answer.reopened", service=IDENTITY, ids=session_ids(session),
                fields={"answer_ref": row["event_id"], "purpose": purpose, "stage": "released"})
            fields = {key: value for key, value in row["fields"].items()
                      if key not in ("envelope_ids", "question_ref")}
            return {
                "receipt": self._receipt(tx, row),
                "turn_id": row["turn_id"],
                "conversation_id": row["conversation_id"],
                "wall_scope": row["wall_scope"],
                "filed_at": clock.ts(row["event_time"]),
                "question": {"text": clear[question_id].decode("utf-8") if question_id else ""},
                "answer": json.loads(clear[answer_id].decode("utf-8")),
                "envelopes": [json.loads(clear[payload_id].decode("utf-8")) for payload_id in envelope_ids],
                "outcome": row["outcome"],
                "fields": fields,
                "audit_ref": reopened["event_id"],
            }

    # ------------------------------------------------------------------ look-up (stewards)

    @staticmethod
    def _payload_summaries(tx, rows: list[dict]) -> dict[str, dict]:
        """Per payload id: kind, length and whether it can still be read. Never content."""
        payload_ids = [ref["payload_id"] for row in rows for ref in row["payload_refs"]]
        if not payload_ids:
            return {}
        shares: dict[str, list[dict]] = {}
        for share in tx.shares_of(payload_ids):
            shares.setdefault(share["payload_id"], []).append(share)
        subjects = sorted({share["subject_id"] for per_payload in shares.values() for share in per_payload})
        key_rows = tx.subject_keys(subjects)
        out: dict[str, dict] = {}
        for payload in tx.payload_heads(payload_ids):
            own = shares.get(payload["payload_id"], [])
            readable = bool(own) and all(
                len(bytes(share["wrapped_share"])) > 0 and key_rows.get(share["subject_id"]) is not None
                and key_rows[share["subject_id"]]["wrapped_key"] is not None for share in own)
            out[payload["payload_id"]] = {"payload_id": payload["payload_id"], "kind": payload["kind"],
                                          "byte_length": payload["byte_length"], "readable": readable}
        return out

    @staticmethod
    def _public(row: dict, closed_by: str | None, summaries: dict[str, dict], related: list[str] | None = None) -> dict:
        """One event as a steward sees it, in the order of the contract's example."""
        out = {"event_id": row["event_id"], "seq": row["seq"], "event_time": clock.ts(row["event_time"]),
               "event_type": row["event_type"], "service": row["service"]}
        for key in eventtypes.ID_KEYS:
            out[key] = row[key]
        out.update({"outcome": row["outcome"], "reason_code": row["reason_code"], "pair_of": row["pair_of"],
                    "closed_by": closed_by})
        if related is not None:
            out["related_events"] = related
        out["fields"] = row["fields"]
        out["payloads"] = [summaries[ref["payload_id"]] for ref in row["payload_refs"]
                           if ref["payload_id"] in summaries]
        out["hash"] = bytes(row["hash"]).hex()
        return out

    def _chain_verified(self, tx, row: dict) -> bool:
        """True if the hashes recompute from the nearest anchor before this event (or from
        the start) up to it."""
        anchor = tx.nearest_anchor_at_or_before(row["seq"])
        first = anchor["seq"] if anchor is not None else 1
        rows = tx.events(first, row["seq"])
        if len(rows) != row["seq"] - first + 1:
            return False
        if anchor is not None and not hashes.same(bytes(rows[0]["hash"]), bytes(anchor["hash"])):
            return False
        expected_prev = hashes.ZERO_HASH if first == 1 else None
        return next(verify.chain_findings(rows, self.keys.chain, first, expected_prev), None) is None

    def lookup(self, session: SessionClaims, event_id: str) -> dict:
        """GET /v1/events/{event_id}."""
        require_steward(session)
        view = Visibility.of(session)
        with self.store.read() as tx:
            row = tx.event(event_id) if ifp_ids.is_id(event_id, "evt") else None
            if row is None or not view.sees_scope(row["wall_scope"]):
                raise not_found()
            if not view.sees_type(row["event_type"]):
                raise IfpError(403, "oversight_session_required", OVERSIGHT_MESSAGE)
            closed = tx.closed_events_of([row["event_id"]]).get(row["event_id"])
            related = tx.related_events(row, view, RELATED_LIMIT)
            out = self._public(row, closed, self._payload_summaries(tx, [row]), related)
            out["anchored"] = tx.first_anchor_at_or_after(row["seq"]) is not None
            out["chain_verified"] = self._chain_verified(tx, row)
        log_event("event_lookup", ids={"event_id": row["event_id"], "session_id": session.sid})
        return out

    def search(self, session: SessionClaims, filters: dict, limit: int, after_seq: int) -> dict:
        """GET /v1/events."""
        require_steward(session)
        view = Visibility.of(session)
        with self.store.read() as tx:
            rows = tx.search_events(filters, view, after_seq, limit + 1)
            more = len(rows) > limit
            rows = rows[:limit]
            closed = tx.closed_events_of([row["event_id"] for row in rows]) if rows else {}
            summaries = self._payload_summaries(tx, rows)
            last = tx.last_anchor()
            anchored_seq = last["seq"] if last is not None else 0
            items = []
            for row in rows:
                item = self._public(row, closed.get(row["event_id"]), summaries)
                item["anchored"] = row["seq"] <= anchored_seq
                items.append(item)
        log_event("event_search", ids={"session_id": session.sid}, returned=len(items))
        return {"items": items, "next_cursor": str(rows[-1]["seq"]) if more and rows else None}

    # ------------------------------------------------------------------ erasure

    def erase(self, session: SessionClaims, approval: dict, subject_id: str) -> dict:
        """POST /v1/erasures, after the credentials and the approval token were checked.
        One transaction: the key columns go, the event erasure.done comes. No event, hash or
        ciphertext is changed."""
        with self.store.write() as tx:
            if tx.approval_used(approval["apr"]):
                raise IfpError(409, "approval_already_used", APPROVAL_USED_MESSAGE)
            row = tx.subject_key(subject_id)
            if row is not None and row["wrapped_key"] is None:
                raise IfpError(409, "already_erased", ALREADY_ERASED_MESSAGE)
            now = clock.now().replace(microsecond=0)
            if row is None:
                # Never seen before: a row in the destroyed state, so that later payloads
                # about this subject are unreadable too.
                tx.insert_subject_key({"subject_id": subject_id, "wrapped_key": None, "nonce": None,
                                       "created_at": now, "destroyed_at": now,
                                       "destroy_approval_id": approval["apr"]})
            else:
                tx.destroy_subject_key(subject_id, now, approval["apr"])
            affected = tx.count_payloads_of_subject(subject_id)
            event = self._append(
                tx, event_type="erasure.done", service=IDENTITY, ids=session_ids(session),
                fields={"subject_id": subject_id, "approval_id": approval["apr"],
                        "requested_by": approval["requested_by"], "approved_by": approval["approved_by"],
                        "reason_code": approval["reason_code"], "payloads_affected": affected})
        # The erasure is committed. Now the old row version is removed from the server's own
        # files; if that cannot be done at once it is tried again (app/service.py).
        scrub = self.scrub()
        log_event("erasure_done", ids={"event_id": event["event_id"]}, payloads_affected=affected,
                  table=scrub["table"], wal=scrub["wal"])
        return {"subject_id": subject_id, "destroyed_at": clock.ts(now), "payloads_affected": affected,
                "audit_ref": event["event_id"]}

    def scrub(self) -> dict:
        """Removes what the database server still keeps of destroyed keys in its own files
        (store.scrub_subject_keys). Sets scrub_due when it has to be tried again. Never raises."""
        self.scrub_due = True
        try:
            result = self.store.scrub_subject_keys()
        except Exception as error:  # noqa: BLE001 - the erasure itself is committed and stays
            log_event("erasure_scrub_failed", "warning", step="call", exception=type(error).__name__)
            return {"table": "failed", "wal": "skipped", "dead_left": None}
        # "not_permitted" and "kept" do not change by trying again: they are reported, once.
        self.scrub_due = result["table"] in ("pending", "busy", "failed") or result["wal"] == "failed"
        clean = result["table"] == "clean" and result["wal"] == "clean"
        log_event("erasure_scrub", "info" if clean else "warning", table=result["table"], wal=result["wal"],
                  dead_left=result["dead_left"])
        return result

    def destroyed_keys_exist(self) -> bool:
        with self.store.read() as tx:
            return tx.any_destroyed_key()

    # ------------------------------------------------------------------ anchoring support

    def anchor_state(self) -> dict:
        """What the anchoring task needs to decide: the head, the newest anchor, and whether
        an event other than anchor.written has been appended since."""
        with self.store.read() as tx:
            head_seq, head_hash = tx.tail()
            last = tx.last_anchor()
            anchored_seq = last["seq"] if last is not None else 0
            pending = tx.first_real_event_after(anchored_seq)
            return {
                "head_seq": head_seq, "head_hash": bytes(head_hash).hex(),
                "anchored_seq": anchored_seq,
                "anchored_at": last["anchored_at"] if last is not None else None,
                "pending": pending is not None,
                "pending_since": pending["event_time"] if pending is not None else None,
            }

    def record_anchor(self, seq: int, hash_hex: str, anchored_at, ack: str) -> str:
        """Steps 2 and 3 of 4.5 in one transaction: the row in aud.anchor and the event
        anchor.written. Returns "recorded", "known" (the row was there already) or "mismatch"
        (the trail does not hold this hash at this seq: nothing is written)."""
        with self.store.write() as tx:
            if tx.anchor(seq) is not None:
                return "known"
            event = tx.event_by_seq(seq)
            if event is None or not hashes.same(bytes(event["hash"]).hex(), hash_hex):
                return "mismatch"
            tx.insert_anchor({"seq": seq, "hash": bytes.fromhex(hash_hex), "anchored_at": anchored_at, "ack": ack})
            self._append(tx, event_type="anchor.written", service=IDENTITY, ids={"actor": OWN_ACTOR},
                         fields={"anchored_seq": seq, "anchored_hash": hash_hex,
                                 "ack_sha256": hashlib.sha256(ack.encode("utf-8")).hexdigest()})
        return "recorded"

    # ------------------------------------------------------------------ start-up, health, verify

    def verify_tail(self) -> bool:
        """Step 3 of the start: verify the last 1,000 events of the chain."""
        with self.store.read() as tx:
            head_seq, _ = tx.tail()
            if head_seq == 0:
                return True
            first = max(1, head_seq - TAIL_EVENTS + 1)
            rows = tx.events(first, head_seq)
            walk = verify.ChainWalk(self.keys.chain, first, hashes.ZERO_HASH if first == 1 else None)
            findings = list(walk.feed(rows)) + list(walk.finish(head_seq))
        for finding in findings[:5]:
            log_event("chain_tail_broken", "error", finding=finding["finding"], seq=finding.get("seq"))
        return not findings

    def ping(self) -> bool:
        with self.store.read() as tx:
            tx.tail()
        return True

    def verify_all(self, *, from_seq=None, to_seq=None, deep=False, keeper=None) -> tuple[list[dict], dict]:
        with self.store.read() as tx:
            return verify.verify_trail(tx, self.keys, self.settings, from_seq=from_seq, to_seq=to_seq,
                                       deep=deep, keeper=keeper)

    def hash_at(self, seq: object) -> str | None:
        """The hash of the event at this position, as hex; None when there is no such event."""
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            return None
        with self.store.read() as tx:
            row = tx.event_by_seq(seq)
        return None if row is None else bytes(row["hash"]).hex()

    def head(self) -> dict:
        with self.store.read() as tx:
            seq, head_hash = tx.tail()
            last = tx.last_anchor()
        return {
            "seq": seq, "hash": bytes(head_hash).hex() if seq else None,
            "anchor": None if last is None else {"seq": last["seq"], "hash": bytes(last["hash"]).hex(),
                                                 "anchored_at": clock.ts(last["anchored_at"])},
        }
