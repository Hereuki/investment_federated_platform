"""Signed envelopes (tokens.md, sections 4 and 8.9).

An envelope is one result of a query API instance with its provenance, signed. It is the
only form in which data may reach a model or a person.

    canonical_json(obj)              the bytes that are signed (section 4.1)
    sha256_ref(data)                 "sha256:" + hex, for references to files and manifests
    sign_envelope(body)              query API instances only
    verify_envelope(envelope, keyset, signer=..., session_id=..., run_id=...)

Wire form: {"body": {...}, "sig": {"alg": "EdDSA", "kid": "<cell>.<signer>.envelope",
"value": "<base64url signature over canonical_json(body)>"}}.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

from cryptography.exceptions import InvalidSignature

from ifp_common import _b64, ids, keys
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet

SIGNERS = ("query-api", "steward-query", "systems-query", "xregion-query")
# traversal and algorithm: the answers of the two new operation kinds of drawing 07 (Neo4j).
KINDS = ("graph", "search", "series", "live", "catalog", "aggregate", "traversal", "algorithm")
MAX_DEPTH = 64

_BODY_FIELDS_BEFORE_45 = frozenset({
    "envelope_id", "kind", "cell", "region", "signer", "issued_at", "session_id", "run_id",
    "audit_ref", "operation", "build", "time_pair", "versions", "facts", "withheld", "truncated",
    "origin",
})
_FACT_FIELDS_BEFORE_45 = frozenset({"fact_id", "statement", "subject", "values", "provenance", "live"})
# From branch 45 (tokens.md 4.3, 4.4): the body gains `completion` and `engine`, a fact `marks`.
# An envelope stored before has none of them and stays valid: a reader treats a missing
# `completion` and `engine` as null and a missing `marks` as [] (see completion_of, engine_of,
# marks_of); the signature covers the body as stored.
_BODY_FIELDS = _BODY_FIELDS_BEFORE_45 | {"completion", "engine"}
_FACT_FIELDS = _FACT_FIELDS_BEFORE_45 | {"marks"}
# "plan": a fact of a query plan (docs/contracts/query-plans.md 7; branch 56b).
MARKS = ("derived", "model-derived", "plan")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

INVALID_MESSAGE = "A result could not be verified."
FOREIGN_MESSAGE = "A result belongs to another session."


class _Unset:
    """Marks "do not check this". None cannot mark it: a run id may truly be null."""

    def __repr__(self) -> str:
        return "<not checked>"


NOT_CHECKED = _Unset()


def _check_canonical(obj: object, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise ValueError("canonical JSON: nested too deep")
    if obj is None or isinstance(obj, (bool, str)):
        return
    if isinstance(obj, int):
        return
    if isinstance(obj, float):
        raise TypeError("canonical JSON has no floating-point numbers; write a decimal as text")
    if isinstance(obj, list):
        for item in obj:
            _check_canonical(item, depth + 1)
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise TypeError("canonical JSON: an object key is text")
            _check_canonical(value, depth + 1)
        return
    raise TypeError(
        "canonical JSON holds only text, whole numbers, true/false, null, lists and objects; "
        f"got {type(obj).__name__}"
    )


def canonical_json(obj: object) -> bytes:
    """The canonical form of tokens.md, section 4.1: UTF-8, object keys sorted by Unicode
    code point, no white space, non-ASCII characters as themselves. TypeError on a float or
    on anything else that is not text, a whole number, true/false, null, a list or an object.
    """
    _check_canonical(obj)
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("canonical JSON: a text is not valid Unicode") from exc


def sha256_ref(data: bytes) -> str:
    """ "sha256:" + 64 hex characters. For files, manifests and release parts - never for
    content a person wrote: that is hashed with a key (ifp_common.hashes)."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("sha256_ref takes bytes")
    return "sha256:" + hashlib.sha256(bytes(data)).hexdigest()


def _bad_shape(body: object) -> str | None:
    """Why `body` is not an envelope body (tokens.md, 4.3 and 4.4), or None if it is one.
    Only the fields a reader relies on are checked in detail."""
    if not isinstance(body, dict):
        return "the body is not an object"
    if set(body) not in (_BODY_FIELDS, _BODY_FIELDS_BEFORE_45):
        return "the body does not have exactly the fields of tokens.md, 4.3"
    new_form = set(body) == _BODY_FIELDS
    if new_form:
        for name in ("completion", "engine"):
            if not (body[name] is None or isinstance(body[name], dict)):
                return f"{name} is an object or null"
    if not ids.is_id(body["envelope_id"], "env"):
        return "envelope_id is env_ + 32 hex"
    if body["kind"] not in KINDS:
        return "kind is not known"
    if body["cell"] not in keys.CELLS or body["signer"] not in SIGNERS:
        return "cell or signer is not known"
    if not isinstance(body["region"], str):
        return "region is text"
    if not (isinstance(body["issued_at"], str) and _TIMESTAMP.fullmatch(body["issued_at"])):
        return "issued_at is a timestamp"
    if not ids.is_id(body["session_id"], "ses"):
        return "session_id is ses_ + 32 hex"
    if not (body["run_id"] is None or ids.is_id(body["run_id"], "run")):
        return "run_id is null or run_ + 32 hex"
    if not ids.is_id(body["audit_ref"], "evt"):
        return "audit_ref is evt_ + 32 hex"
    for name in ("operation", "time_pair", "versions", "withheld"):
        if not isinstance(body[name], dict):
            return f"{name} is an object"
    for name in ("build", "origin"):
        if not (body[name] is None or isinstance(body[name], dict)):
            return f"{name} is an object or null"
    if not isinstance(body["truncated"], bool):
        return "truncated is true or false"
    facts = body["facts"]
    if not isinstance(facts, list):
        return "facts is a list"
    for number, fact in enumerate(facts, start=1):
        if not isinstance(fact, dict) or set(fact) != (_FACT_FIELDS if new_form else _FACT_FIELDS_BEFORE_45):
            return "a fact does not have exactly the fields of tokens.md, 4.4"
        if new_form and (not isinstance(fact["marks"], list) or not all(m in MARKS for m in fact["marks"])):
            return "a fact's marks are a list of derived, model-derived and plan"
        if fact["fact_id"] != f"{body['envelope_id']}:{number}":
            return "fact ids are <envelope_id>:<n>, counted from 1"
        if not isinstance(fact["statement"], str) or not isinstance(fact["live"], bool):
            return "a fact has a statement and a live mark"
        for name in ("subject", "values", "provenance"):
            if not isinstance(fact[name], dict):
                return f"a fact's {name} is an object"
    try:
        canonical_json(body)  # also refuses a text that is not valid Unicode (a lone surrogate)
    except (TypeError, ValueError) as exc:
        return str(exc)
    return None


def sign_envelope(body: dict) -> dict:
    """Query API instances only. Signs `body` with own/envelope.key and returns the wire form.

    The body must be complete (tokens.md, 4.3), and its "signer" and "cell" must be this
    instance's IFP_SERVICE and IFP_CELL. Raises ValueError (TypeError for a float) otherwise.
    """
    canonical_json(body)  # TypeError on a float, before anything else
    reason = _bad_shape(body)
    if reason is not None:
        raise ValueError(f"an envelope cannot be signed: {reason}")
    service = (os.environ.get("IFP_SERVICE") or "").strip()
    cell = (os.environ.get("IFP_CELL") or "").strip()
    if body["signer"] != service or body["cell"] != cell:
        raise ValueError("an envelope cannot be signed: signer and cell must be this instance's own")
    key = keys.own_private_key("envelope")
    signature = key.sign(canonical_json(body))
    return {
        "body": body,
        "sig": {"alg": "EdDSA", "kid": keys.make_kid(cell, service, "envelope"), "value": _b64.encode(signature)},
    }


def verify_envelope(
    envelope: dict,
    keyset: KeySet,
    *,
    signer: str | None = None,
    session_id: object = NOT_CHECKED,
    run_id: object = NOT_CHECKED,
) -> dict:
    """Check an envelope and return its body.

    Always checked: the wire form, the shape of the body, that the signing key is an envelope
    key of the instance the body names as "signer", that the body's cell is this key set's
    cell, and the signature over canonical_json(body). Failure: 422 envelope_invalid.

    `signer`: the instance that must have signed ("query-api" for the gateway). Failure:
    422 envelope_invalid.
    `session_id`, `run_id`: when given, the body's values must equal them; pass the session
    token's `sid` and `run` (a run of None must then be null in the body too). Failure:
    403 envelope_foreign_session. "Not checked" is the marker NOT_CHECKED, the default, and
    never None: a session id of None matches no envelope, so it refuses.
    """
    invalid = IfpError(422, "envelope_invalid", INVALID_MESSAGE)
    if not isinstance(envelope, dict) or set(envelope) != {"body", "sig"}:
        raise invalid
    body, sig = envelope["body"], envelope["sig"]
    if not isinstance(sig, dict) or set(sig) != {"alg", "kid", "value"} or sig["alg"] != "EdDSA":
        raise invalid
    if _bad_shape(body) is not None:
        raise invalid
    kid = keys.parse_kid(sig["kid"])
    if kid is None or kid[2] != "envelope" or kid[1] != body["signer"]:
        raise invalid
    if kid[0] != keyset.cell or body["cell"] != keyset.cell:
        raise invalid
    if signer is not None and body["signer"] != signer:
        raise invalid
    found = keyset.find(sig["kid"])
    if found is None or found[0].use != "envelope" or found[0].identity != body["signer"]:
        raise invalid
    try:
        signature = _b64.decode(sig["value"])
    except ValueError:
        raise invalid from None
    if len(signature) != 64:
        raise invalid
    try:
        found[1].verify(signature, canonical_json(body))
    except (InvalidSignature, TypeError, ValueError):
        raise invalid from None

    if session_id is not NOT_CHECKED and body["session_id"] != session_id:
        raise IfpError(403, "envelope_foreign_session", FOREIGN_MESSAGE)
    if run_id is not NOT_CHECKED and body["run_id"] != run_id:
        raise IfpError(403, "envelope_foreign_session", FOREIGN_MESSAGE)
    return body


# ------------------------------------------------------------------ reading the fields of branch 45


def completion_of(body: dict):
    """`completion` of a body, null for an envelope stored before branch 45."""
    return body.get("completion")


def engine_of(body: dict):
    """`engine` of a body, null for an envelope stored before branch 45."""
    return body.get("engine")


def marks_of(fact: dict) -> list:
    """`marks` of a fact, [] for an envelope stored before branch 45."""
    marks = fact.get("marks") if isinstance(fact, dict) else None
    return list(marks) if isinstance(marks, list) else []
