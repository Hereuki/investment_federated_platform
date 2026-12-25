"""One way to drive audit-service in the tests, in two forms.

    UnitHarness   the application in this process, on the store in memory and the stand-in
                  for audit-anchor (the "test" stage of the Dockerfile).
    L2Harness     the real containers of compose.test.yaml: audit-service over HTTP, PostgreSQL,
                  audit-anchor, the keys keys-init made (AUDIT_TEST_TARGET=l2).

A test that takes the fixture `h` runs in both forms. It uses only what a caller of the
service can do, plus the command line (verify, head).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass

import support
from support import ALICE, ANSWER, CARL, CONTACT, QUESTION, Credentials, new_id

USE = object()


@dataclass
class Turn:
    """One question that was asked, answered from one envelope, and filed."""

    token: str
    claims: dict
    question_ref: str
    opened_ref: str
    closed_ref: str
    envelope: dict
    receipt: dict

    @property
    def answer_ref(self) -> str:
        return self.receipt["answer_ref"]


class Harness:
    mode = ""
    creds: Credentials
    open_events: dict

    # ---- the transport: given by the two forms

    def request(self, method: str, path: str, **kw):
        raise NotImplementedError

    def verify(self, *flags: str, grace: int | None = None) -> tuple[int, list[dict], dict]:
        raise NotImplementedError

    def head(self, ask_anchor: bool = False) -> dict:
        raise NotImplementedError

    def anchor(self) -> None:
        """Returns when the newest event that is not anchor.written has its anchor."""
        raise NotImplementedError

    # ---- calls

    def call(self, identity: str, method: str, path: str, *, json=None, session: str | None = None,
             approval: str | None = None, params: dict | None = None, assertion=USE, content=None,
             headers: dict | None = None):
        send = dict(headers or {})
        if assertion is USE:
            send["X-IFP-Assertion"] = self.creds.assertion(identity, method, path)
        elif assertion is not None:
            send["X-IFP-Assertion"] = assertion
        if session is not None:
            send["Authorization"] = "Bearer " + session
        if approval is not None:
            send["X-IFP-Approval"] = approval
        kw = {"headers": send}
        if json is not None:
            kw["json"] = json
        if content is not None:
            kw["content"] = content
        if params is not None:
            kw["params"] = params
        return self.request(method, path, **kw)

    def event(self, identity: str, event_type: str, *, session: str | None = None, assertion=USE, **body):
        response = self.call(identity, "POST", "/v1/events", json={"event_type": event_type, **body},
                             session=session, assertion=assertion)
        if response.status_code == 201:
            # Which opened events are still open (L2Harness closes them when the test ends).
            if event_type.endswith(".opened"):
                self.open_events[response.json()["event_id"]] = (identity, event_type)
            elif isinstance(body.get("pair_of"), str):
                self.open_events.pop(body["pair_of"], None)
        return response

    def close_open_events(self) -> None:
        """Closes what the test left open. The trail the L2 tests write into is one trail
        for the whole run: an opened event without its closed event becomes a finding of
        verify once it is older than AUDIT_OPEN_GRACE_SECONDS, long after its test ended."""
        for event_id, (identity, event_type) in list(self.open_events.items()):
            closed = event_type[:-len("opened")] + "closed"
            self.call(identity, "POST", "/v1/events", json={
                "event_type": closed, "pair_of": event_id, "outcome": "error", "reason_code": "test_ended"})
            self.open_events.pop(event_id, None)

    def stored(self, identity: str, event_type: str, **kw) -> dict:
        response = self.event(identity, event_type, **kw)
        assert response.status_code == 201, response.text
        return response.json()

    @staticmethod
    def code(response) -> tuple[int, str]:
        return response.status_code, response.json()["error"]["code"]

    @staticmethod
    def person() -> str:
        return f"person:{uuid.uuid4()}"

    @staticmethod
    def data_subject() -> str:
        return f"data_subject:ClientContact/CCT-EU-{uuid.uuid4().hex[:8]}"

    # ---- a steward who sees everything, to read events back

    def carl(self) -> str:
        return self.creds.session(sub=CARL, kind="steward", wall_scope="eu-all", oversight=True, turn=False)[0]

    def lookup(self, event_id: str, token: str | None = None):
        return self.call("oversight-service", "GET", f"/v1/events/{event_id}", session=token or self.carl())

    def seen(self, event_id: str) -> dict:
        response = self.lookup(event_id)
        assert response.status_code == 200, response.text
        return response.json()

    def search(self, token: str | None = None, **params):
        return self.call("oversight-service", "GET", "/v1/events", session=token or self.carl(), params=params)

    def found(self, **params) -> list[dict]:
        items, cursor = [], None
        while True:
            response = self.search(**params, **({"cursor": cursor} if cursor else {}))
            assert response.status_code == 200, response.text
            items.extend(response.json()["items"])
            cursor = response.json()["next_cursor"]
            if cursor is None:
                return items

    # ---- one whole turn

    def question(self, token: str, text: str = QUESTION) -> dict:
        return self.stored("ask-service", "question.received", session=token,
                           fields={"agent": "risk", "routed": True, "time_mode": "latest", "seq": 1},
                           payloads=[{"kind": "question", "text": text}])

    def query(self, token: str, claims: dict, *, subjects=(CONTACT,), instance: str = "query-api",
              statements=(ANSWER,), receipt: dict | None = None) -> tuple[str, str, dict]:
        """query.opened, a signed envelope, query.closed. Returns (opened id, closed id, envelope)."""
        opened = self.stored(instance, "query.opened", session=token, ids={"operation": "risk/fund_holding_weight"},
                             fields={"surface": "rest", "caller": "agent-risk-m001", "instance": instance},
                             payloads=[{"kind": "parameters", "json": {"fund": "FND-GL-0001"}}])
        envelope = self.creds.envelope(claims, opened["event_id"], signer=instance, statements=statements)
        closed = self.stored(
            instance, "query.closed", pair_of=opened["event_id"],
            ids={"build_id": "b_" + new_id("x")[2:], "decision_id": str(uuid.uuid4())},
            fields={"envelope_id": envelope["body"]["envelope_id"], "kind": "graph", "fact_count": len(statements),
                    "truncated": False, "template_version": "1.0.0", "duration_ms": 41,
                    "standing_restriction_notice": False, **(receipt or {})},
            payloads=[{"kind": "envelope", "json": envelope, "subjects": list(subjects)}])
        return opened["event_id"], closed["event_id"], envelope

    def answer_body(self, question_ref: str, envelopes: list[dict], text: str = ANSWER, **changes) -> dict:
        body = {
            "question_ref": question_ref,
            "answer": {"text": text, "citations": [
                {"marker": number, "fact_id": envelope["body"]["facts"][0]["fact_id"]}
                for number, envelope in enumerate(envelopes, start=1)]},
            "envelopes": envelopes, "outcome": "ok", "reason_code": None,
            "fields": {"evidence_state": "verified", "envelope_count": len(envelopes), "fact_count": len(envelopes),
                       "citation_count": len(envelopes), "evidence_dropped": 0, "citations_dropped": 0,
                       "model_route": "local", "model": "Qwen3-4B-Q4_K_M",
                       "operations": ["risk/fund_holding_weight"], "gateway_refs": []},
        }
        body.update(changes)
        return body

    def file(self, token: str, body: dict):
        return self.call("ask-service", "POST", "/v1/answers", json=body, session=token)

    def turn(self, *, sub: str = ALICE, wall_scope: str = "eu-m001", subjects=(CONTACT,), question: str = QUESTION,
             answer: str = ANSWER) -> Turn:
        token, claims = self.creds.session(sub=sub, wall_scope=wall_scope)
        asked = self.question(token, question)
        opened, closed, envelope = self.query(token, claims, subjects=subjects, statements=(answer,))
        filed = self.file(token, self.answer_body(asked["event_id"], [envelope], answer))
        assert filed.status_code == 201, filed.text
        return Turn(token, claims, asked["event_id"], opened, closed, envelope, filed.json())

    def release(self, answer_ref: str, token: str | None, **kw):
        return self.call("ask-service", "GET", f"/v1/answers/{answer_ref}", session=token, **kw)

    def erase(self, subject_id: str, *, approval=USE, token: str | None = None, **changes):
        if approval is USE:
            approval = self.creds.approval(subject_id, **changes)[0]
        steward = token or self.creds.session(sub=support.STELLA, kind="steward", wall_scope="eu-m001", turn=False)[0]
        return self.call("oversight-service", "POST", "/v1/erasures", json={"subject_id": subject_id},
                         session=steward, approval=approval)

    def intact(self) -> None:
        code, findings, summary = self.verify()
        assert (code, findings, summary["result"]) == (0, [], "intact"), findings


# ---------------------------------------------------------------------------------- unit


class UnitHarness(Harness):
    mode = "unit"

    def __init__(self, tmp_path, monkeypatch, **settings):
        from fastapi.testclient import TestClient
        from ifp_common.walls import WallScopes

        root = str(tmp_path / "keys")
        support.write_key_layout(root)
        self.creds = Credentials(root)
        self.open_events = {}
        env = {
            "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "audit-service",
            "IFP_KEYS_DIR": support.service_keys_dir(root, str(tmp_path / "own-view")),
            "AUDIT_DB_HOST": "audit-db-eu", "AUDIT_DB_NAME": "audit",
            "IFP_PW_AUDIT_OWNER": "demo-eu-audit-owner", "IFP_PW_AUDIT_WRITER": "demo-eu-audit-writer",
            "ANCHOR_URL": "http://audit-anchor-eu:8000",
            "AUDIT_ANCHOR_EVERY_EVENTS": "100", "AUDIT_ANCHOR_EVERY_SECONDS": "60",
        }
        env.update({name.upper(): str(value) for name, value in settings.items()})
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        from app import cli, service
        from app.config import load_settings
        from app.servicekeys import load_service_keys

        self.cli = cli
        self.settings = load_settings()
        self.keys = load_service_keys(self.settings.ifp_keys_dir)
        self.store = support.MemoryStore()
        self.keeper = support.FakeKeeper()
        self.app = service.build_app(
            self.settings, self.keys, self.store, self.keeper, run_anchoring=False,
            wall_scopes=WallScopes.from_policy_data(support.POLICY_DATA),
            release_path=str(tmp_path / "no-release.json"))
        self.trail = self.app.state.trail
        self.anchorer = self.app.state.anchorer
        self._context = TestClient(self.app)
        self.client = self._context.__enter__()

    def close(self) -> None:
        self._context.__exit__(None, None, None)

    def request(self, method, path, **kw):
        return self.client.request(method, path, **kw)

    def _keeper_lines(self):
        return None if self.keeper.down else [dict(line) for line in self.keeper.kept]

    def verify(self, *flags, grace=None):
        args = argparse.Namespace(from_seq=None, to_seq=None, deep="--deep" in flags)
        for flag in flags:
            if flag.startswith("--from-seq="):
                args.from_seq = int(flag.split("=")[1])
            if flag.startswith("--to-seq="):
                args.to_seq = int(flag.split("=")[1])
        out = io.StringIO()
        normal = self.trail.settings
        if grace is not None:
            self.trail.settings = normal.model_copy(update={"audit_open_grace_seconds": grace})
        try:
            code = self.cli.run_verify(self.trail, self._keeper_lines(), args, out)
        finally:
            self.trail.settings = normal
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        return code, lines[:-1], lines[-1]

    def head(self, ask_anchor=False):
        out = io.StringIO()
        self.cli.run_head(self.trail, self._keeper_lines() if ask_anchor else None, ask_anchor, out)
        return json.loads(out.getvalue())

    def anchor(self):
        self.anchorer.ok = asyncio.run(self.anchorer.anchor_now())
        assert self.anchorer.ok

    def rows(self, event_type: str | None = None) -> list[dict]:
        return [row for row in sorted(self.store.events, key=lambda row: row["seq"])
                if event_type is None or row["event_type"] == event_type]


# ---------------------------------------------------------------------------------- L2


class L2Harness(Harness):
    mode = "l2"

    def __init__(self):
        import httpx

        self.creds = Credentials(os.environ.get("AUDIT_TEST_KEYS", "/keys"))
        self.open_events = {}
        self.url = os.environ.get("AUDIT_TEST_URL", "http://audit-service:8000")
        self.client = httpx.Client(base_url=self.url, timeout=60.0, trust_env=False)
        self._writer = None
        self._super = None

    def close(self) -> None:
        try:
            self.close_open_events()
        finally:
            self.client.close()
        for connection in (self._writer, self._super):
            if connection is not None:
                connection.close()

    def request(self, method, path, **kw):
        return self.client.request(method, path, **kw)

    def other(self, url: str) -> "L2Harness":
        """The same harness against another instance of audit-service."""
        twin = L2Harness()
        twin.open_events = self.open_events  # closed with this harness
        twin.url = url
        twin.client.close()
        import httpx

        twin.client = httpx.Client(base_url=url, timeout=60.0, trust_env=False)
        return twin

    # ---- the command line, as a process of its own

    def cli(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "app.cli", *args], cwd="/app", capture_output=True, text=True,
                              env={**os.environ, **(env or {})}, timeout=300)

    def verify(self, *flags, grace=None):
        done = self.cli("verify", *flags, env=None if grace is None else {"AUDIT_OPEN_GRACE_SECONDS": str(grace)})
        assert done.returncode in (0, 1), done.stderr
        lines = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        return done.returncode, lines[:-1], lines[-1]

    def head(self, ask_anchor=False):
        done = self.cli("head", *(["--ask-anchor"] if ask_anchor else []))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    # ---- the database, directly

    def writer(self):
        """A connection as audit_writer, over the network, as audit-service signs in."""
        import psycopg

        if self._writer is None or self._writer.closed:
            self._writer = psycopg.connect(
                host=os.environ["AUDIT_DB_HOST"], dbname="audit", user="audit_writer",
                password=os.environ["IFP_PW_AUDIT_WRITER"], autocommit=True, connect_timeout=10)
        return self._writer

    def superuser(self):
        """A connection as the superuser, through the local socket of the server (test only:
        the socket folder is shared with this container)."""
        import psycopg

        if self._super is None or self._super.closed:
            self._super = psycopg.connect(host="/var/run/postgresql", dbname="audit", user="postgres",
                                          autocommit=True, connect_timeout=10)
        return self._super

    def sql(self, statement: str, params: tuple = ()) -> list[tuple]:
        return self.writer().execute(statement, params).fetchall()

    def anchor(self, timeout: float = 60.0):
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            waiting = self.sql(
                "SELECT coalesce((SELECT max(seq) FROM aud.event WHERE event_type <> 'anchor.written'), 0) "
                "> coalesce((SELECT max(seq) FROM aud.anchor), 0)")[0][0]
            if not waiting:
                return
            time.sleep(0.5)
        raise AssertionError("the newest event was not anchored in time")
