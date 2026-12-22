"""What the tests share: a keys folder in the layout keys-init writes, a store in memory with
the interface of app/store.py, a stand-in for audit-anchor, and the makers of the
credentials the callers of audit-service send.

Nothing here is used by the service.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import json
import os
import secrets
import threading
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

CELL = "eu"
REGION = "EU"

QUERY_INSTANCES = ("query-api", "steward-query", "systems-query", "xregion-query")
CALLERS = ("ask-service", "session-service", *QUERY_INSTANCES, "llm-gateway", "oversight-service",
           "registry-api", "catalog-api", "projection-builder", "ingest-batch", "tick-ingest")
OUTSIDER = "portal"  # has a key pair, is not on the list of audit-service

# The wall scopes the test sessions use, in the form of generated/policy/data.json.
POLICY_DATA = {"ifp": {
    "walls": {"m001": {"cell": "eu"}, "m002": {"cell": "eu"}},
    "wall_scopes": {
        "eu-public": {"cell": "eu", "slug": "public", "region": "EU", "walls": []},
        "eu-m001": {"cell": "eu", "slug": "m001", "region": "EU", "walls": ["m001"]},
        "eu-m002": {"cell": "eu", "slug": "m002", "region": "EU", "walls": ["m002"]},
        "eu-all": {"cell": "eu", "slug": "all", "region": "EU"},
    },
}}
WALLS_OF_SCOPE = {"eu-public": [], "eu-m001": ["m001"], "eu-m002": ["m002"], "eu-all": []}

ALICE = "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"   # person A
BOB = "person:1b2c3d4e-0000-4000-8000-00000000000b"     # person B
STELLA = "person:5e11a000-0000-4000-8000-0000000000aa"  # a data steward
CARL = "person:ca710000-0000-4000-8000-0000000000cc"    # the compliance function
CONTACT = "data_subject:ClientContact/CCT-EU-0001"      # person C, named by a fact

QUESTION = "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?"
ANSWER = "Cobalt Semiconductors has a weight of 4.5% in the Aurora Global Equity Fund [1]."
MARKER = "MARKER-7f3a-CCT-EU-0001-private-note"


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


# ------------------------------------------------------------------ keys


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def write_key_layout(root: str, cell: str = CELL) -> None:
    """<root>/private/<identity>/... and <root>/public/..., as keys-init writes them."""
    entries = []

    def pair(identity: str, use: str) -> None:
        key = Ed25519PrivateKey.generate()
        _write(os.path.join(root, "private", identity, f"{use}.key"), key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), 0o400)
        _write(os.path.join(root, "public", use, f"{identity}.pub"), key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo), 0o444)
        entries.append({"kid": f"{cell}.{identity}.{use}", "use": use, "identity": identity,
                        "file": f"{use}/{identity}.pub"})

    for identity in (*CALLERS, "audit-service", OUTSIDER):
        pair(identity, "assertion")
    pair("session-service", "session")
    for identity in QUERY_INSTANCES:
        pair(identity, "envelope")
    for name in ("chain", "content-hash", "payload-master"):
        text = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=") + b"\n"
        _write(os.path.join(root, "private", "audit-service", f"{name}.key"), text, 0o400)
    index = {"cell": cell, "keys": sorted(entries, key=lambda entry: entry["kid"])}
    _write(os.path.join(root, "public", "keys.json"), json.dumps(index).encode("utf-8"), 0o444)


def service_keys_dir(root: str, folder: str, identity: str = "audit-service") -> str:
    """A folder with own/ and public/ as a container of `identity` sees them."""
    os.makedirs(folder, exist_ok=True)
    os.symlink(os.path.join(root, "private", identity), os.path.join(folder, "own"))
    os.symlink(os.path.join(root, "public"), os.path.join(folder, "public"))
    return folder


def private_key(root: str, identity: str, use: str) -> Ed25519PrivateKey:
    with open(os.path.join(root, "private", identity, f"{use}.key"), "rb") as handle:
        return serialization.load_pem_private_key(handle.read(), password=None)


# ------------------------------------------------------------------ credentials


class Credentials:
    """Signs what the callers of audit-service send, with the keys of a key layout."""

    def __init__(self, root: str, cell: str = CELL):
        self.root = root
        self.cell = cell
        self._signers: dict = {}

    def assertion(self, identity: str, method: str, path: str, audience: str = "audit-service",
                  cell: str | None = None) -> str:
        from ifp_common.assertion import AssertionSigner

        key_cell = cell or self.cell
        if (identity, key_cell) not in self._signers:
            self._signers[(identity, key_cell)] = AssertionSigner(
                identity, key_cell, private_key(self.root, identity, "assertion"))
        return self._signers[(identity, key_cell)].make(audience, method, path)

    def session_claims(self, *, sub: str = ALICE, wall_scope: str = "eu-m001", kind: str = "agent",
                       audience=("audit-service", "query-api"), oversight: bool = False, turn: bool = True,
                       lifetime: int = 300, age: int = 0, **changes) -> dict:
        now = int(time.time()) - age
        sid = new_id("ses")
        all_walls = wall_scope == f"{self.cell}-all"
        claims = {
            "iss": "session-service", "cell": self.cell, "region": REGION, "aud": list(audience),
            "sid": sid, "jti": sid, "kind": kind, "sub": sub, "sub_type": "person", "roles": ["analyst"],
            "agent": "risk" if kind == "agent" else None, "projection": None, "contract": "risk",
            "holder": "agent-risk-m001" if kind == "agent" else None,
            "wall_scope": wall_scope, "walls": WALLS_OF_SCOPE.get(wall_scope, []), "all_walls": all_walls,
            "purpose": "answer_question",
            "run": new_id("run") if turn else None, "cnv": new_id("cnv") if turn else None,
            "trn": new_id("trn") if turn else None, "qh": None, "tp": {"mode": "latest"},
            "flags": {"steward": kind == "steward", "oversight": oversight, "aggregate_only": False,
                      "all_walls_basis": "compliance_role" if all_walls else None, "approval_id": None,
                      "all_walls_exp": now + lifetime if all_walls else None},
            "pdi": "pdi-test-1", "iat": now, "nbf": now, "exp": now + lifetime,
        }
        claims.update(changes)
        return claims

    def sign_session(self, claims: dict, *, signer: str = "session-service", typ: str | None = None) -> str:
        from ifp_common import _jws
        from ifp_common.session import SESSION_TYP

        key = private_key(self.root, signer, "session" if signer == "session-service" else "assertion")
        return _jws.encode(typ or SESSION_TYP, f"{claims.get('cell', self.cell)}.session-service.session", claims, key)

    def session(self, **kw) -> tuple[str, dict]:
        claims = self.session_claims(**kw)
        return self.sign_session(claims), claims

    def approval(self, subject_id: str, **changes) -> tuple[str, dict]:
        from ifp_common import _jws
        from ifp_common.session import APPROVAL_TYP

        now = int(time.time())
        apr = new_id("apr")
        claims = {"iss": "session-service", "cell": self.cell, "aud": "audit-service", "apr": apr, "jti": apr,
                  "kind": "erasure", "requested_by": STELLA, "approved_by": CARL,
                  "target": {"subject_id": subject_id}, "reason_code": "data_subject_request",
                  "iat": now, "exp": now + 100}
        claims.update(changes)
        if "apr" in changes and "jti" not in changes:
            claims["jti"] = claims["apr"]
        token = _jws.encode(APPROVAL_TYP, f"{self.cell}.session-service.session", claims,
                            private_key(self.root, "session-service", "session"))
        return token, claims

    def envelope(self, session: dict, opened_ref: str, *, signer: str = "query-api", statements=(ANSWER,),
                 key_of: str | None = None, **changes) -> dict:
        """A signed envelope (tokens.md, 4.5) of this session with one fact per statement."""
        from ifp_common.envelope import canonical_json

        envelope_id = new_id("env")
        body = {
            "envelope_id": envelope_id, "kind": "graph", "cell": self.cell, "region": REGION, "signer": signer,
            "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "session_id": session["sid"],
            "run_id": session["run"], "audit_ref": opened_ref,
            "operation": {"contract": "risk", "name": "fund_holding_weight"}, "build": None,
            "time_pair": {"mode": "latest"}, "versions": {"template": "1.0.0"},
            "facts": [{"fact_id": f"{envelope_id}:{number}", "statement": statement,
                       "subject": {"class": "ClientContact", "id": "CCT-EU-0001"},
                       "values": {"weight": "0.045", "note": MARKER}, "provenance": {"source": "test"},
                       "live": False} for number, statement in enumerate(statements, start=1)],
            "withheld": {}, "truncated": False, "origin": None,
        }
        body.update(changes)
        key = private_key(self.root, key_of or signer, "envelope")
        value = base64.urlsafe_b64encode(key.sign(canonical_json(body))).rstrip(b"=").decode("ascii")
        return {"body": body, "sig": {"alg": "EdDSA", "kid": f"{self.cell}.{signer}.envelope", "value": value}}


# ------------------------------------------------------------------ a store in memory


class MemoryStore:
    """The interface of app.store.PostgresStore on lists. It keeps the rules the database
    keeps: one transaction at a time, roll back on failure, seq = last + 1."""

    def __init__(self):
        self.events: list[dict] = []
        self.payload_rows: dict[str, dict] = {}
        self.share_rows: list[dict] = []
        self.key_rows: dict[str, dict] = {}
        self.anchor_rows: dict[int, dict] = {}
        self.down = False
        self.writes = 0
        self._lock = threading.RLock()
        self._writing: int | None = None       # the thread that is inside a write transaction
        self.scrubs: list[int] = []            # per scrub: how many events were committed then
        self.scrub_results: list[dict] = []    # what the next scrubs answer; after that: clean

    def _state(self):
        return (self.events, self.payload_rows, self.share_rows, self.key_rows, self.anchor_rows)

    def _check_up(self):
        if self.down:
            from app.store import unavailable

            raise unavailable()

    @contextlib.contextmanager
    def write(self):
        with self._lock:
            self._check_up()
            saved = copy.deepcopy(self._state())
            self._writing = threading.get_ident()
            try:
                yield MemoryTx(self)
                self.writes += 1
            except BaseException:
                self.events, self.payload_rows, self.share_rows, self.key_rows, self.anchor_rows = saved
                raise
            finally:
                self._writing = None

    @contextlib.contextmanager
    def read(self):
        with self._lock:
            self._check_up()
            yield MemoryTx(self)

    def scrub_subject_keys(self):
        """As PostgresStore.scrub_subject_keys: only outside a transaction (VACUUM)."""
        if self._writing == threading.get_ident():
            raise AssertionError("VACUUM cannot run inside a transaction block")
        with self._lock:
            self.scrubs.append(len(self.events))
        if self.scrub_results:
            return dict(self.scrub_results.pop(0))
        return {"table": "clean", "wal": "clean", "dead_left": 0}

    def close(self):
        pass


class MemoryTx:
    def __init__(self, store: MemoryStore):
        self.s = store

    def tail(self):
        if not self.s.events:
            return 0, bytes(32)
        last = max(self.s.events, key=lambda row: row["seq"])
        return last["seq"], bytes(last["hash"])

    def event(self, event_id):
        return next((row for row in self.s.events if row["event_id"] == event_id), None)

    def event_by_seq(self, seq):
        return next((row for row in self.s.events if row["seq"] == seq), None)

    def events(self, first, last):
        return sorted((row for row in self.s.events if first <= row["seq"] <= last), key=lambda row: row["seq"])

    def events_by_ids(self, event_ids):
        return {row["event_id"]: row for row in self.s.events if row["event_id"] in set(event_ids)}

    def events_by_seqs(self, seqs):
        return {row["seq"]: row for row in self.s.events if row["seq"] in set(seqs)}

    def _first(self, test):
        return next((row for row in self.events(1, 10**12) if test(row)), None)

    def session_opened(self, session_id):
        return self._first(lambda row: row["event_type"] == "session.opened" and row["session_id"] == session_id)

    def closed_events_of(self, opened_ids):
        wanted = set(opened_ids)
        return {row["pair_of"]: row["event_id"] for row in self.s.events if row["pair_of"] in wanted}

    def answer_filed_for_turn(self, turn_id):
        return self._first(lambda row: row["event_type"] == "answer.filed" and row["turn_id"] == turn_id)

    def query_closed_for_envelope(self, envelope_id):
        return [row for row in self.events(1, 10**12)
                if row["event_type"] == "query.closed" and row["fields"].get("envelope_id") == envelope_id]

    def erasures_of(self, subject_ids):
        wanted = set(subject_ids)
        return [{"seq": row["seq"], "event_id": row["event_id"], "subject_id": row["fields"].get("subject_id"),
                 "approval_id": row["fields"].get("approval_id")}
                for row in self.events(1, 10**12)
                if row["event_type"] == "erasure.done" and row["fields"].get("subject_id") in wanted]

    def first_real_event_after(self, seq):
        return self._first(lambda row: row["seq"] > seq and row["event_type"] != "anchor.written")

    @staticmethod
    def _visible(row, view):
        scope_ok = row["wall_scope"] is None or row["wall_scope"] in (view.public_scope, view.wall_scope) \
            or view.all_walls
        return scope_ok and (view.oversight or not row["event_type"].startswith(("restriction.", "approval.")))

    def related_events(self, row, view, limit):
        column = "turn_id" if row["turn_id"] is not None else "session_id" if row["session_id"] is not None else None
        if column is None:
            return []
        return [other["event_id"] for other in self.events(1, 10**12)
                if other[column] == row[column] and other["event_id"] != row["event_id"]
                and self._visible(other, view)][:limit]

    def search_events(self, filters, view, after_seq, limit):
        def matches(row):
            for name, value in filters.items():
                if name == "from":
                    if row["event_time"] < value:
                        return False
                elif name == "to":
                    if row["event_time"] > value:
                        return False
                elif row[name] != value:
                    return False
            return True

        return [row for row in self.events(after_seq + 1, 10**12) if self._visible(row, view) and matches(row)][:limit]

    def insert_event(self, row):
        last_seq, last_hash = self.tail()
        if row["seq"] != last_seq + 1 or bytes(row["prev_hash"]) != last_hash:
            raise AssertionError("ifp:chain_link")
        if self.event(row["event_id"]) is not None:
            raise AssertionError("event_id is unique")
        stored = dict(row)
        stored["fields"] = json.loads(json.dumps(row["fields"]))  # as jsonb gives it back
        stored["payload_refs"] = json.loads(json.dumps(row["payload_refs"]))
        self.s.events.append(stored)

    def payload_heads(self, payload_ids):
        return [{key: row[key] for key in ("payload_id", "event_id", "kind", "content_hmac", "byte_length")}
                for row in self.payloads(payload_ids)]

    def payloads(self, payload_ids):
        return [self.s.payload_rows[payload_id] for payload_id in payload_ids if payload_id in self.s.payload_rows]

    def shares_of(self, payload_ids):
        wanted = set(payload_ids)
        return sorted((row for row in self.s.share_rows if row["payload_id"] in wanted),
                      key=lambda row: (row["payload_id"], row["subject_id"]))

    def insert_payload(self, row):
        self.s.payload_rows[row["payload_id"]] = dict(row)

    def insert_share(self, row):
        self.s.share_rows.append(dict(row))

    def count_payloads_of_subject(self, subject_id):
        return sum(1 for row in self.s.share_rows if row["subject_id"] == subject_id)

    def subject_key(self, subject_id):
        return self.s.key_rows.get(subject_id)

    def subject_keys(self, subject_ids):
        return {subject: self.s.key_rows[subject] for subject in subject_ids if subject in self.s.key_rows}

    def insert_subject_key(self, row):
        if row["subject_id"] in self.s.key_rows:
            raise AssertionError("subject_id is unique")
        self.s.key_rows[row["subject_id"]] = dict(row)

    def destroy_subject_key(self, subject_id, destroyed_at, approval_id):
        self.s.key_rows[subject_id].update(wrapped_key=None, nonce=None, destroyed_at=destroyed_at,
                                           destroy_approval_id=approval_id)

    def any_destroyed_key(self):
        return any(row["wrapped_key"] is None for row in self.s.key_rows.values())

    def approval_used(self, approval_id):
        return any(row["destroy_approval_id"] == approval_id for row in self.s.key_rows.values())

    def anchor(self, seq):
        return self.s.anchor_rows.get(seq)

    def anchors(self, first, last):
        return [self.s.anchor_rows[seq] for seq in sorted(self.s.anchor_rows) if first <= seq <= last]

    def last_anchor(self):
        return self.s.anchor_rows[max(self.s.anchor_rows)] if self.s.anchor_rows else None

    def first_anchor_at_or_after(self, seq):
        later = [found for found in sorted(self.s.anchor_rows) if found >= seq]
        return self.s.anchor_rows[later[0]] if later else None

    def nearest_anchor_at_or_before(self, seq):
        earlier = [found for found in sorted(self.s.anchor_rows) if found <= seq]
        return self.s.anchor_rows[earlier[-1]] if earlier else None

    def insert_anchor(self, row):
        if row["seq"] in self.s.anchor_rows:
            raise AssertionError("seq is unique")
        self.s.anchor_rows[row["seq"]] = dict(row)


# ------------------------------------------------------------------ a stand-in for audit-anchor


class FakeKeeper:
    """app.anchoring.Keeper without the network, with the rules of audit-anchor (section 9)."""

    def __init__(self):
        self.kept: list[dict] = []
        self.down = False
        self.fail_after_append = False  # the answer is lost after the line was kept

    def _check_up(self):
        if self.down:
            from app.anchoring import keeper_unavailable

            raise keeper_unavailable()

    async def lines(self, from_seq: int = 1):
        self._check_up()
        return [dict(line) for line in self.kept if line["seq"] >= from_seq]

    async def append(self, seq, hash_hex, anchored_at):
        self._check_up()
        last = self.kept[-1] if self.kept else None
        if last is not None and seq == last["seq"]:
            return ("ok", dict(last)) if hash_hex == last["hash"] else ("conflict", None)
        if last is not None and seq < last["seq"]:
            return "out_of_order", None
        self.kept.append({"seq": seq, "hash": hash_hex, "anchored_at": anchored_at})
        if self.fail_after_append:
            from app.anchoring import keeper_unavailable

            raise keeper_unavailable()
        return "ok", dict(self.kept[-1])

    async def aclose(self):
        pass
