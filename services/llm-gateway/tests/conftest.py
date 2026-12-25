"""Shared fixtures of the unit tests (level L1: no network but the loopback).

The application is built from its parts (app.api.create_gateway_app) with:
- a key folder as keys-init writes it, made new for every test: an assertion key for every
  caller the tests use, the session key of session-service, the envelope keys of the four
  query instances, and the own folder of llm-gateway (assertion.key, question-hash.key);
  plus key pairs of the other cell, which this cell does not hold;
- the generated files of the image (/app/generated), or a changed copy of them;
- the REAL policy engine: the opa binary of the platform's image with the generated bundle,
  started once on 127.0.0.1 (and a stand-in that cannot be reached, where a test needs one);
- a session-service stand-in (GET /v1/sessions/{sid}/state) and an audit stand-in that
  checks every event with the shared library's own rules, records it, and fails when told to.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifp_common.logging as ifp_logging  # noqa: E402
from ifp_common import _b64, _jws, clock  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.audit import build_event  # noqa: E402
from ifp_common.envelope import canonical_json  # noqa: E402
from ifp_common.errors import IfpError  # noqa: E402
from ifp_common.hashes import question_hash  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402
from ifp_common.walls import WallScopes  # noqa: E402

IMAGE_GENERATED = "/app/generated"
# The caps of branch 45 (policy/caps.yaml). The phase-H branches are written in parallel and
# generated/ is regenerated once, on integration/phase-h; until then the image's policy data
# lacks these caps, and the tests use a copy of the generated files with them added (and the
# release fingerprint of the copied data.json), exactly as the compiler will write them.
BRANCH_45_CAPS = {"local_facts_per_envelope": 12, "local_results_reserve_chars": 3000,
                  "local_prompt_budget_chars": 9000, "agent_guided_max_operations": 4, "graph_budget_seconds": 20,
                  "algorithms_per_cell": 1, "algorithm_lock_wait_seconds": 3, "projection_max_nodes": 17728,
                  "projection_max_relationships": 62520, "graph_calls_per_session": 4,
                  "algorithm_calls_per_person_per_hour": 30}


def generated_lacks_the_caps(folder: str = IMAGE_GENERATED) -> bool:
    try:
        with open(os.path.join(folder, "policy", "data.json"), "rb") as handle:
            caps = json.loads(handle.read())["ifp"]["caps"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return "local_facts_per_envelope" not in caps


def with_caps(source: str, target: str, caps: dict) -> str:
    """A copy of the generated folder `source` at `target` whose policy data holds `caps` (added or
    changed), with the release fingerprint of the new data.json."""
    import hashlib
    import tempfile  # noqa: F401

    shutil.copytree(source, target)
    data_path = os.path.join(target, "policy", "data.json")
    os.chmod(data_path, 0o644)
    data = json.load(open(data_path, "rb"))
    data["ifp"]["caps"].update(caps)
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    with open(data_path, "wb") as handle:
        handle.write(raw)
    release_path = os.path.join(target, "release.json")
    os.chmod(release_path, 0o644)
    release = json.load(open(release_path, "rb"))
    release["files"]["policy/data.json"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    with open(release_path, "w") as handle:
        json.dump(release, handle)
    return target


if generated_lacks_the_caps():
    import tempfile

    GENERATED = with_caps(IMAGE_GENERATED, os.path.join(tempfile.mkdtemp(prefix="gateway-generated-"), "generated"),
                          BRANCH_45_CAPS)
else:
    GENERATED = IMAGE_GENERATED

UNTIL_PHASE_H = pytest.mark.xfail(
    generated_lacks_the_caps(),
    reason="expected to fail until integration/phase-h regenerates generated/ with the caps of branch 45",
    strict=True,
)
SLICE_QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"

# The environment of docs/contracts/topology.yaml (llm-gateway-<cell>, cell eu), with the
# stub as the local route (the merge gate runs both).
ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "llm-gateway",
    "SESSION_URL": "http://session-service-eu:8000",
    "OPA_URL": "http://opa-eu:8181",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "LOCAL_ROUTE": "stub",
    "LOCAL_LLM_URL": "http://local-llm-eu:8000",
    "LOCAL_PLAN_MODE": "guided",
    "HOSTED_PLAN_MODE": "model",
    "HOSTED_BASE_URL": "https://api.anthropic.com",
    "HOSTED_MODEL": "claude-opus-5-5",
    "HOSTED_PROXY_URL": "http://llm-egress-eu:8000",
    "CELL_SYNTHETIC_DEMO": "false",
}
REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "SESSION_URL", "OPA_URL", "AUDIT_URL", "LOCAL_ROUTE",
            "LOCAL_LLM_URL", "LOCAL_PLAN_MODE", "HOSTED_PLAN_MODE", "HOSTED_BASE_URL", "HOSTED_MODEL",
            "HOSTED_PROXY_URL", "CELL_SYNTHETIC_DEMO"]

IDENTITIES = (
    "portal", "ask-service", "session-service", "query-api", "steward-query", "systems-query", "xregion-query",
    "llm-gateway", "audit-service", "oversight-service", "wall-tests",
    "agent-research-public", "agent-research-rl01", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
    "agent-client-m002", "agent-trading-m001", "agent-ops-public",
)
ENVELOPE_SIGNERS = ("query-api", "steward-query", "systems-query", "xregion-query")

_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _public_pem(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class KeyVolume:
    """A key folder of one cell: own/ of llm-gateway and public/, as keys-init writes them."""

    def __init__(self, folder: str, cell: str = "eu"):
        self.folder = folder
        self.cell = cell
        self.assertion_keys = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        self.envelope_keys = {signer: Ed25519PrivateKey.generate() for signer in ENVELOPE_SIGNERS}
        self.question_key = secrets.token_bytes(32)
        index = []
        for identity, key in self.assertion_keys.items():
            _write(os.path.join(folder, "public", "assertion", f"{identity}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"{cell}.{identity}.assertion", "use": "assertion", "identity": identity,
                          "file": f"assertion/{identity}.pub"})
        _write(os.path.join(folder, "public", "session", "session-service.pub"), _public_pem(self.session_key), 0o444)
        index.append({"kid": f"{cell}.session-service.session", "use": "session", "identity": "session-service",
                      "file": "session/session-service.pub"})
        for signer, key in self.envelope_keys.items():
            _write(os.path.join(folder, "public", "envelope", f"{signer}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"{cell}.{signer}.envelope", "use": "envelope", "identity": signer,
                          "file": f"envelope/{signer}.pub"})
        _write(os.path.join(folder, "public", "keys.json"), json.dumps({"cell": cell, "keys": index}).encode(), 0o444)
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["llm-gateway"]), 0o400)
        secret = base64.urlsafe_b64encode(self.question_key).rstrip(b"=") + b"\n"
        _write(os.path.join(folder, "own", "question-hash.key"), secret, 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "llm-gateway",
                  cell: str | None = None) -> str:
        signer = AssertionSigner(identity, cell or self.cell, self.assertion_keys[identity])
        return signer.make(audience, method, path)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell=self.cell)


class FakeAudit:
    """Stands in for ifp_common.audit.AuditClient. Every event is built with the shared
    library's build_event, so an event the real client would refuse is refused here too. It
    also keeps the credential rules of api/audit-service.md, section 6: the opened events of
    the gateway carry the session token, the closed events must not, and a closed event names
    an opened event of the matching type. `fail` makes every event fail; `fail_types` only
    those types; `fail_after` lets that many more events through first."""

    OPENED_OF = {"run.closed": "run.opened", "model.call.closed": "model.call.opened"}
    WITH_SESSION = ("run.opened", "model.call.opened")

    def __init__(self):
        self.events: list[dict] = []
        self.fail = False
        self.fail_types: set[str] = set()
        self.client_closed = False

    async def event(self, event_type: str, *, session_token: str | None = None, **kw) -> str:
        body = build_event(event_type, **kw)  # ValueError on a field or id the real client refuses
        if (event_type in self.WITH_SESSION) != (session_token is not None):
            raise AssertionError(f"{event_type}: wrong credential")
        if event_type in self.OPENED_OF:
            opened = [e for e in self.events if e["event_id"] == body["pair_of"]]
            assert opened and opened[0]["event_type"] == self.OPENED_OF[event_type], event_type
            assert not [e for e in self.events if e.get("pair_of") == body["pair_of"]], "closed twice"
        if self.fail or event_type in self.fail_types:
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written, so nothing may be done.")
        event_id = "evt_" + secrets.token_hex(16)
        self.events.append(dict(body, event_id=event_id, with_session=session_token is not None))
        return event_id

    async def opened(self, event_type: str, **kw) -> str:
        assert event_type.endswith(".opened")
        return await self.event(event_type, **kw)

    async def closed(self, opened_ref: str, event_type: str, **kw) -> str:
        assert event_type.endswith(".closed")
        return await self.event(event_type, pair_of=opened_ref, **kw)

    async def aclose(self) -> None:
        self.client_closed = True

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]

    def types(self) -> list[str]:
        return [event["event_type"] for event in self.events]


class FakeSessionService:
    """GET /v1/sessions/{sid}/state of session-service. Unknown sessions are open unless a
    test closes them; `down` makes it unreachable."""

    def __init__(self):
        self.closed: set[str] = set()
        self.down = False
        self.asked: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("session-service is stopped")
        sid = request.url.path.split("/")[3]
        self.asked.append(sid)
        is_open = sid not in self.closed
        return httpx.Response(200, json={"sid": sid, "open": is_open, "expires_at": "2026-12-22T10:00:00Z",
                                         "closed_at": None if is_open else "2026-12-22T09:00:00Z",
                                         "close_reason": None if is_open else "answer_filed"})

    def client(self):
        from ifp_common.http import ServiceClient

        return ServiceClient("session-service", ENV["SESSION_URL"], transport=httpx.MockTransport(self.handler))


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="session")
def real_opa():
    """The platform's opa with the generated bundle, as opa-<cell> runs it, on the loopback."""
    binary = shutil.which("opa")
    if binary is None:
        pytest.fail("the opa binary is not in this image (the test stage copies it from openpolicyagent/opa)")
    port = _free_port()
    process = subprocess.Popen(
        [binary, "run", "--server", "--addr", f"127.0.0.1:{port}", "--bundle", "/opt/opa/bundle",
         "--authorization=basic", "--set", "decision_logs.console=false"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while True:
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline or process.poll() is not None:
            process.kill()
            pytest.fail("opa did not start")
        time.sleep(0.1)
    yield url
    process.terminate()
    process.wait(10)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """Exactly the environment of the topology, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    yield dict(ENV)
    clock.unfreeze()


@pytest.fixture
def keys(tmp_path, monkeypatch) -> KeyVolume:
    volume = KeyVolume(str(tmp_path / "keys"))
    monkeypatch.setenv("IFP_KEYS_DIR", volume.folder)
    return volume


@pytest.fixture
def other_cell(tmp_path) -> KeyVolume:
    """The keys of the US cell: none of them is held in the EU key set."""
    return KeyVolume(str(tmp_path / "keys-us"), cell="us")


# ------------------------------------------------------------------ tokens and envelopes

SCOPES = WallScopes.load(os.path.join(GENERATED, "policy", "data.json"))
PURPOSES = {agent: json.load(open(os.path.join(GENERATED, "contracts", f"{agent}.json")))["purpose"]
            for agent in ("research", "risk", "client", "trading", "ops")}


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


class Tokens:
    """Mints session tokens as session-service does, and envelopes as query-api does."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys

    def claims(self, *, scope: str = "eu-m001", agent: str = "risk", question: str | None = SLICE_QUESTION,
               kind: str = "agent", **changes) -> dict:
        wall_scope = SCOPES.get(scope)
        now = int(time.time())
        sid = new_id("ses")
        claims = {
            "iss": "session-service", "cell": "eu", "region": "EU",
            "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
            "sid": sid, "jti": sid, "kind": kind, "sub": "person:" + str(uuid.uuid4()), "sub_type": "person",
            "roles": ["risk-analyst"], "agent": agent, "projection": agent, "contract": agent,
            "holder": f"agent-{agent}-{wall_scope.slug}", "wall_scope": scope, "walls": wall_scope.token_walls(),
            "all_walls": False, "purpose": PURPOSES[agent], "run": new_id("run"), "cnv": new_id("cnv"),
            "trn": new_id("trn"),
            "qh": question_hash(self.keys.question_key, question) if question is not None else None,
            "tp": {"mode": "latest"},
            "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                      "approval_id": None, "all_walls_exp": None},
            "pdi": str(uuid.uuid4()), "iat": now, "nbf": now, "exp": now + 600,
        }
        claims.update(changes)
        return claims

    def sign(self, claims: dict, key: Ed25519PrivateKey | None = None) -> str:
        return _jws.encode("ifp-session+jwt", f"{claims['cell']}.session-service.session", claims,
                           key or self.keys.session_key)

    def session(self, **kw) -> tuple[str, dict]:
        claims = self.claims(**kw)
        return self.sign(claims), claims

    def body(self, claims: dict, *, operation: str = "factor_exposure_changes", facts: list[dict] | None = None,
             statements: list[str] | None = None, resident: bool = True, synthetic: bool = True,
             build: object = ..., origin: dict | None = None, kind: str = "graph", contract: str | None = None,
             signer: str = "query-api", cell: str = "eu", session_id: str | None = None,
             run_id: object = ...) -> dict:
        envelope_id = new_id("env")
        if statements is None:
            statements = ["Portfolio PRT-EU-M001 has an exposure of 0.42 to factor Momentum, a change of +0.07 "
                          "over the week."]
        if facts is None:
            facts = []
            for number, statement in enumerate(statements, start=1):
                facts.append({
                    "fact_id": f"{envelope_id}:{number}", "statement": statement,
                    "subject": {"class": "ifp:FactorExposure", "id": f"FXP-{number}", "label": "exposure"},
                    "values": {"portfolio": "PRT-EU-M001", "value": "0.42"},
                    "provenance": {"data_product": "derived.factor_exposures", "owner": "risk-data",
                                   "valid_from": "2026-12-14", "valid_to": None, "known_at": "2026-12-18T18:00:00Z",
                                   "quality_score": "1.000", "freshness_ok": True, "synthetic": True},
                    "live": False})
        if build is ...:
            build = {"build_id": "b_" + secrets.token_hex(16), "manifest_ref": "sha256:" + "a" * 64,
                     "projection": claims["projection"], "wall_scope": claims["wall_scope"], "synthetic": synthetic,
                     "resident": resident, "built_at": "2026-12-21T08:40:11Z"}
        return {
            "envelope_id": envelope_id, "kind": kind, "cell": cell, "region": cell.upper(), "signer": signer,
            "issued_at": "2026-12-22T09:15:02Z", "session_id": session_id or claims["sid"],
            "run_id": claims["run"] if run_id is ... else run_id, "audit_ref": new_id("evt"),
            "operation": {"contract": contract or claims["contract"], "name": operation,
                          "template_version": "1.0.0", "surface": "rest"},
            "build": build,
            "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
            "versions": {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "b" * 64,
                         "policy": "sha256:" + "c" * 64, "release": "sha256:" + "d" * 64},
            "facts": facts,
            "withheld": {"items_outside_view": 3, "standing_restriction_notice": False},
            "truncated": False,
            "origin": origin,
        }

    def seal(self, body: dict, *, key: Ed25519PrivateKey | None = None, kid: str | None = None) -> dict:
        signer = body["signer"]
        key = key or self.keys.envelope_keys[signer]
        return {"body": body, "sig": {"alg": "EdDSA", "kid": kid or f"{body['cell']}.{signer}.envelope",
                                      "value": _b64.encode(key.sign(canonical_json(body)))}}

    def envelope(self, claims: dict, **kw) -> dict:
        return self.seal(self.body(claims, **kw))


# ------------------------------------------------------------------ the application


class Gateway:
    """One application with its stand-ins. Every request carries a fresh assertion."""

    def __init__(self, client, rt, keys: KeyVolume, audit: FakeAudit, sessions: FakeSessionService):
        self.client = client
        self.rt = rt
        self.keys = keys
        self.audit = audit
        self.sessions = sessions
        self.tokens = Tokens(keys)

    def __call__(self, identity: str | None, method: str, path: str, *, json=None, bearer: str | None = None,
                 headers: dict | None = None, content: bytes | None = None):
        all_headers = dict(headers or {})
        if identity is not None:
            all_headers["X-IFP-Assertion"] = self.keys.assertion(identity, method, path.split("?")[0])
        if bearer is not None:
            all_headers["Authorization"] = "Bearer " + bearer
        if content is not None:
            all_headers.setdefault("Content-Type", "application/json")
            return self.client.request(method, path, content=content, headers=all_headers)
        return self.client.request(method, path, json=json, headers=all_headers)

    # -- the run protocol, as ask-service and the agent drive it

    def session(self, **kw) -> tuple[str, dict]:
        return self.tokens.session(**kw)

    def open(self, token: str, claims: dict, *, question: str = SLICE_QUESTION, history: list | None = None,
             build: dict | None = None, accept=("local", "hosted")):
        body = {"question": question, "history": history or [],
                "build": build or {"build_id": "b_" + "1" * 32, "synthetic": True, "resident": True},
                "accept_model_routes": list(accept)}
        return self("ask-service", "POST", "/v1/runs", json=body, bearer=token)

    def step(self, token: str, claims: dict, *, identity: str | None = None, body: dict | None = None):
        return self(identity or claims["holder"], "POST", f"/v1/runs/{claims['run']}/steps",
                    json={} if body is None else body, bearer=token)

    def hand_back(self, token: str, claims: dict, results: list[dict], *, identity: str | None = None):
        return self(identity or claims["holder"], "POST", f"/v1/runs/{claims['run']}/tool-results",
                    json={"results": results}, bearer=token)

    def answer(self, token: str, claims: dict, *, identity: str = "ask-service"):
        return self(identity, "GET", f"/v1/runs/{claims['run']}/answer", bearer=token)

    def close(self, token: str, claims: dict, reason: str = "cancelled"):
        return self("ask-service", "POST", f"/v1/runs/{claims['run']}/close", json={"reason": reason}, bearer=token)

    def preview(self, wall_scope: str, build: dict | None = ..., identity: str = "ask-service"):
        if build is ...:
            build = {"build_id": "b_" + "1" * 32, "synthetic": True, "resident": False}
        return self(identity, "POST", "/v1/route-preview", json={"wall_scope": wall_scope, "build": build})

    def run(self, claims: dict):
        return self.rt.runs[claims["run"]]


@pytest.fixture
def make_gateway(keys, real_opa, monkeypatch):
    """make_gateway(**env) -> Gateway. Environment changes (LOCAL_PLAN_MODE="model",
    ANTHROPIC_API_KEY="k", CELL_SYNTHETIC_DEMO="true", ...) are applied before the settings are
    read. `backends` replaces the backends; `generated` another generated folder; `opa` another
    policy address. Without `backends` they are those of app.main (app.backends.make_backends):
    with ANTHROPIC_API_KEY set, the hosted route is the vendor's SDK (test_hosted.py points it at
    the real fake-anthropic through the real llm-egress, both on the loopback)."""
    from fastapi.testclient import TestClient

    opened = []

    def make(*, backends: dict | None = None, generated: str = GENERATED, opa: str | None = None,
             local_available: bool = True, **changes) -> Gateway:
        for name, value in changes.items():
            monkeypatch.setenv(name, value)
        from app.api import Runtime, create_gateway_app
        from app.backends import make_backends
        from app.config import load_settings
        from app.routing import Router
        from app.startup import prepare

        settings = load_settings()
        prepared = prepare(settings, generated)
        audit, sessions = FakeAudit(), FakeSessionService()
        default = make_backends(settings)  # as app.main: the vendor's SDK when a key is set
        rt = Runtime(settings=settings, release=prepared.release, router=Router(opa or real_opa), audit=audit,
                     session_client=sessions.client(), keyset=prepared.keyset, question_key=prepared.question_key,
                     backends=dict(default, **(backends or {})), local_available=local_available)
        app = create_gateway_app(rt, start_tasks=False)
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return Gateway(client, rt, keys, audit, sessions)

    yield make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def gw(make_gateway) -> Gateway:
    """The gateway as the EU cell runs it with LOCAL_ROUTE=stub, no API key."""
    return make_gateway()


def error_code(response) -> str | None:
    """The code of a standard error body; None for a success."""
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def fresh_main(monkeypatch):
    """Import app.main again (it does the start-up work at import)."""
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]
    return importlib.import_module("app.main")
