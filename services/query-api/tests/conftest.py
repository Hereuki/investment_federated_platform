"""Shared fixtures of the unit tests (level L1: no network but the loopback).

The skeleton fixtures (ENV_OF_MODE, set_env, start) start the instances that are still stubs.
The systems instance has its own fixtures in tests/test_systems.py.
The agents instance is built from its parts (app.startup.build_runtime, app.api.create_agents_app)
with:
- a key folder as keys-init writes it, new for every test: an assertion key for every caller
  the tests use, the session key of session-service, the envelope keys of the four query
  instances, and the own folder of query-api (assertion.key, envelope.key); and the keys of
  the other cell, which this cell does not hold;
- the generated files of the image (/app/generated);
- the REAL policy engine: the opa binary of the platform's image with the generated bundle,
  started once on 127.0.0.1;
- stand-ins, each at least as strict as the real service where it matters here:
  session-service (GET /v1/sessions/{sid}/state), audit-service (the event rules of
  api/audit-service.md 4.4 and 6: who writes what with which credential, pairs, ids a closed
  event may add), registry-api (assertion, caller, exact body of 5.2), an Ontop slot (assertion
  with the slot's identity, session token with ontop-slot, the slot's assignment and build id;
  it records every query it receives) and the build's own tables (identity row, source stamps,
  withheld count).
"""

from __future__ import annotations

import importlib
import json
import os
import re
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
from ifp_common.assertion import AssertionSigner, ReplayCache, verify_assertion  # noqa: E402
from ifp_common.audit import build_event  # noqa: E402
from ifp_common.envelope import canonical_json  # noqa: E402
from ifp_common.errors import IfpError  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402
from ifp_common.session import verify_session_token  # noqa: E402
from ifp_common.walls import WallScopes  # noqa: E402

GENERATED = "/app/generated"
MCP_PROTOCOL = "2026-07-28"

# ------------------------------------------------------------------ the skeleton modes

_SHARED = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "SESSION_URL": "http://session-service-eu:8000",
    "OPA_URL": "http://opa-eu:8181",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
}

ENV_OF_MODE = {
    "agents": {
        **_SHARED,
        "IFP_SERVICE": "query-api",
        "QUERY_API_MODE": "agents",
        "CATALOG_URL": "http://catalog-api-eu:8000",
        "EMBEDDING_URL": "http://embedding-eu:8000",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "LIVE_DB_HOST": "live-db-eu",
        "LIVE_DB_NAME": "live",
        "IFP_PW_LIVE_READER": "demo-eu-live-reader",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
        "XREGION_URL": "http://xregion-broker:8000",
        # Branch 47 on integration: Research is switched (topology.md 9.1 and 9.8). Optional: a
        # contract without its setting is on ontop (api/query-api.md 3).
        "QUERY_ENGINE_RESEARCH": "neo4j",
        "QUERY_ENGINE_RISK": "neo4j",  # branch 49: Risk switched
        "QUERY_ENGINE_CLIENT": "neo4j",  # branch 50: Client switched
        "QUERY_ENGINE_TRADING": "neo4j",  # branch 51: Trading switched
        "QUERY_ENGINE_OPS": "neo4j",  # branch 52: Ops switched
    },
    "steward": {
        **_SHARED,
        "IFP_SERVICE": "steward-query",
        "QUERY_API_MODE": "steward",
        # Branch 53: the steward route on the Neo4j steward copies (topology.md 9.1, 9.8); the two
        # Ontop steward endpoints left the default start.
        "STEWARD_ENGINE": "neo4j",
        "STEWARD_NEO4J_URLS": "http://neo4j-steward-a-eu:8000,http://neo4j-steward-b-eu:8000",
        "STEWARD_ALLWALLS_NEO4J_URLS": "http://neo4j-steward-allwalls-a-eu:8000,http://neo4j-steward-allwalls-b-eu:8000",
    },
    "systems": {
        **_SHARED,
        "IFP_SERVICE": "systems-query",
        "QUERY_API_MODE": "systems",
        "CATALOG_URL": "http://catalog-api-eu:8000",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
        # Branch 52: the sample system's contract (and Ops, set on every query API instance).
        "QUERY_ENGINE_OPS": "neo4j",
        "QUERY_ENGINE_SYS_SAMPLE_DASHBOARD": "neo4j",
    },
    "xregion": {
        **_SHARED,
        "IFP_SERVICE": "xregion-query",
        "QUERY_API_MODE": "xregion",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
        # Branch 49: xregion-query runs holding_totals over the Risk builds (delivery plan, 49).
        "QUERY_ENGINE_RISK": "neo4j",
    },
}

MODES = list(ENV_OF_MODE)
STUB_MODES = ["xregion"]  # systems: tests/test_systems.py (33); steward: tests/test_steward.py (31)

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


def _clear_env(monkeypatch) -> None:
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)


@pytest.fixture
def set_env(monkeypatch):
    """Returns a function that sets exactly the environment of one mode."""

    def apply(mode: str) -> dict:
        _clear_env(monkeypatch)
        for name, value in ENV_OF_MODE[mode].items():
            monkeypatch.setenv(name, value)
        return dict(ENV_OF_MODE[mode])

    return apply


def _fresh_app_modules() -> None:
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def start(set_env):
    """Returns a function that starts the stub application in one of the stub modes."""
    from fastapi.testclient import TestClient

    opened = []

    def apply(mode: str) -> TestClient:
        set_env(mode)
        _fresh_app_modules()
        main = importlib.import_module("app.main")
        client = TestClient(main.app)
        client.__enter__()
        opened.append(client)
        return client

    yield apply
    for client in opened:
        client.__exit__(None, None, None)


# ------------------------------------------------------------------ keys

IDENTITIES = (
    "portal", "ask-service", "session-service", "query-api", "steward-query", "systems-query", "xregion-query",
    "llm-gateway", "audit-service", "oversight-service", "registry-api", "wall-tests", "sys-sample-dashboard",
    "agent-research-public", "agent-research-rl01", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
    "agent-client-m002", "agent-trading-m001", "agent-ops-public",
)
ENVELOPE_SIGNERS = ("query-api", "steward-query", "systems-query", "xregion-query")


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
    """A key folder of one cell: own/ of query-api and public/, as keys-init writes them."""

    def __init__(self, folder: str, cell: str = "eu"):
        self.folder = folder
        self.cell = cell
        self.assertion_keys = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        self.envelope_keys = {signer: Ed25519PrivateKey.generate() for signer in ENVELOPE_SIGNERS}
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
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["query-api"]), 0o400)
        _write(os.path.join(folder, "own", "envelope.key"), _private_pem(self.envelope_keys["query-api"]), 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "query-api",
                  cell: str | None = None, key: Ed25519PrivateKey | None = None, lifetime: int | None = None) -> str:
        signer = AssertionSigner(identity, cell or self.cell, key or self.assertion_keys[identity])
        return signer.make(audience, method, path)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell=self.cell)


# ------------------------------------------------------------------ session tokens

SCOPES = WallScopes.load(os.path.join(GENERATED, "policy", "data.json"))
CONTRACTS = {name[:-5]: json.load(open(os.path.join(GENERATED, "contracts", name)))
             for name in os.listdir(os.path.join(GENERATED, "contracts")) if name.endswith(".json")}


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(16)}"


class Tokens:
    """Mints session tokens as session-service does."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys

    def claims(self, *, scope: str = "eu-m001", agent: str = "risk", kind: str = "agent", **changes) -> dict:
        wall_scope = SCOPES.get(scope)
        now = int(time.time())
        sid = new_id("ses")
        claims = {
            "iss": "session-service", "cell": "eu", "region": "EU",
            "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
            "sid": sid, "jti": sid, "kind": kind, "sub": "person:" + str(uuid.uuid4()), "sub_type": "person",
            "roles": ["risk-analyst"], "agent": agent, "projection": agent, "contract": agent,
            "holder": f"agent-{agent}-{wall_scope.slug}", "wall_scope": scope, "walls": wall_scope.token_walls(),
            "all_walls": False, "purpose": CONTRACTS[agent]["purpose"], "run": new_id("run"), "cnv": new_id("cnv"),
            "trn": new_id("trn"), "qh": None, "tp": {"mode": "latest"},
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


# ------------------------------------------------------------------ the build of the slice

BUILD_ID = "b_" + "1" * 32
OTHER_BUILD_ID = "b_" + "2" * 32
MANIFEST = "ab" * 32

# The eight factor exposures of PRT-EU-M001 (demo-world.md 7.3), as Ontop returns them: in the
# order of the template (largest change first), decimals in the forms Ontop may write.
SLICE_ROWS = [
    ("MOMENTUM", "Momentum", "-0.3100", "-0.19", "-0.12"),
    ("SIZE", "Size", "0.18", "0.10", "0.08"),
    ("VALUE", "Value", "0.42", "0.37", "0.05"),
    ("GROWTH", "Growth", "0.09", "0.13", "-0.04"),
    ("QUALITY", "Quality", "0.07", "0.04", "0.03"),
    ("LOWVOL", "Low volatility", "-0.05", "-0.03", "-0.02"),
    ("CARRY", "Carry", "0.03", "0.02", "0.01"),
    ("TERM", "Term", "-0.02", "-0.02", "0.000"),
]
ID = "https://ifp.example/id/"
DEC = "http://www.w3.org/2001/XMLSchema#decimal"


def literal(value: str, datatype: str | None = None) -> dict:
    out = {"type": "literal", "value": value}
    if datatype:
        out["datatype"] = datatype
    return out


def slice_bindings(portfolio: str = "PRT-EU-M001") -> list[dict]:
    rows = []
    for code, name, value, previous, change in SLICE_ROWS:
        rows.append({
            "exposure": {"type": "uri", "value": f"{ID}factor_exposure/FEX-{portfolio}-FAC-{code}"},
            "portfolio": {"type": "uri", "value": f"{ID}portfolio/{portfolio}"},
            "portfolio_name": literal("Mandate M-EU-001 portfolio"),
            "factor": {"type": "uri", "value": f"{ID}risk_factor/FAC-{code}"},
            "factor_name": literal(name),
            "exposure_value": literal(value, DEC),
            "previous_value": literal(previous, DEC),
            "weekly_change": literal(change, DEC),
            "_prov_source": literal("derived.factor_exposures"),
            "_prov_valid_from": literal("2026-12-18", "http://www.w3.org/2001/XMLSchema#date"),
            "_prov_known_at": literal("2026-12-18T18:00:00+00:00", "http://www.w3.org/2001/XMLSchema#dateTime"),
        })
    return rows


def a_build(build_id: str = BUILD_ID, *, scope: str = "eu-m001", projection: str = "risk", slot_no: int | None = 3,
            mode: str = "latest", published_at: str | None = None, **changes) -> dict:
    build = {
        "build_id": build_id, "projection": projection, "wall_scope": scope,
        "walls": SCOPES.get(scope).token_walls(), "region": "EU", "kind": "standing" if mode == "latest" else "requested",
        "time_mode": mode, "as_of": "2026-12-18", "known_at": "2026-12-18T20:00:00Z", "cutoff": "2026-12-18T20:00:00Z",
        "status": "live", "slot_no": slot_no, "slot_identity": None if slot_no is None else f"ontop-slot-{slot_no:02d}",
        "manifest_sha256": MANIFEST, "synthetic": True, "resident": True, "items_outside_view": 117,
        "sources_left_out": [], "request_id": new_id("req"), "created_at": "2026-12-22T08:00:00Z",
        "published_at": published_at or clock.ts(clock.now()), "live_at": "2026-12-22T08:01:00Z",
        "retired_at": None, "expires_at": None, "failure_code": None,
    }
    build.update(changes)
    return build


class FakeRegistry:
    """POST /v1/builds/resolve and GET /v1/restrictions of registry-api, as strict as the real
    one on what this service sends: the assertion (audience registry-api, this cell, method and
    path, one use), the caller query-api, and exactly the three fields of 5.2."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        self.builds: dict[tuple, dict] = {("risk", "eu-m001", "latest"): a_build()}
        self.restricted: list[dict] = []
        self.last_change: str | None = None
        self.notice = False
        self.down = False
        self.status: int | None = None  # answer this status to every call
        self.calls: list[dict] = []
        # branch 45: the membership record's answer per build (POST /v1/builds/restricted-membership)
        self.membership: dict[str, bool | None] = {}  # a build not listed: false
        self.membership_asked: list[list[str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("registry-api is stopped")
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience="registry-api", cell="eu", replay=self.replay)
        assert caller.identity == "query-api"
        self.calls.append({"method": request.method, "path": request.url.path})
        if self.status is not None:
            return httpx.Response(self.status, json={"error": {"code": "registry_api_unavailable",
                                                               "message": "x", "audit_ref": None}})
        if request.url.path == "/v1/restrictions":
            assert request.url.params.get("state") == "active"
            items = [{"restriction_id": new_id("rst"), "entities": self.restricted, "reason_code": "inside_information",
                      "added_at": self.last_change, "added_by": "a", "add_approved_by": "b", "removed_at": None,
                      "removed_by": None, "remove_approved_by": None}] if self.restricted else []
            return httpx.Response(200, json={"items": items, "next_cursor": None,
                                             "last_restriction_change_at": self.last_change})
        if request.url.path == "/v1/builds/restricted-membership":
            # drawing 07: yes or no per build, nothing of the build; exactly {"build_ids": [...]}
            assert request.method == "POST"
            body = json.loads(request.content)
            assert set(body) == {"build_ids"} and body["build_ids"] == sorted(set(body["build_ids"])), body
            assert 1 <= len(body["build_ids"]) <= 50
            self.membership_asked.append(body["build_ids"])
            return httpx.Response(200, json={"items": [
                {"build_id": build_id, "holds_restricted_entity": self.membership.get(build_id, False)}
                for build_id in body["build_ids"]]})
        assert request.url.path == "/v1/builds/resolve" and request.method == "POST"
        body = json.loads(request.content)
        assert set(body) == {"projection", "wall_scope", "time_pair"}, body
        self.calls[-1]["body"] = body
        build = self.builds.get((body["projection"], body["wall_scope"], body["time_pair"]["mode"]))
        if build is None or (body["time_pair"]["mode"] == "fixed" and (
                build["as_of"] != body["time_pair"]["as_of"] or build["known_at"] != body["time_pair"]["known_at"])):
            return httpx.Response(404, json={"error": {"code": "no_live_build", "message": "x", "audit_ref": None}})
        return httpx.Response(200, json={"build": build, "standing_restriction_notice": self.notice,
                                         "last_restriction_change_at": self.last_change,
                                         "restricted_entities": list(self.restricted)})


class FakeSlot:
    """POST /v1/sparql of an Ontop slot (api/ontop-supervisor.md 6.1), with the admission checks
    the query API must pass: assertion addressed to this slot, caller query-api, session token
    with ontop-slot and the holder, projection / wall scope / region of the assignment, the
    body's build id. Records every query that reaches it."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        # slot identity -> assignment
        self.assignments = {"ontop-slot-03": {"build_id": BUILD_ID, "projection": "risk", "wall_scope": "eu-m001",
                                              "region": "EU"}}
        self.bindings = slice_bindings()
        self.ask = True
        self.queries: list[str] = []
        self.answer: tuple[int, str] | None = None  # (status, code) to refuse with
        self.delay = 0.0

    def handler(self, request: httpx.Request) -> httpx.Response:
        match = re.fullmatch(r"ontop-slot-(\d{2})-eu", request.url.host)
        assert match, request.url.host
        identity = f"ontop-slot-{match.group(1)}"
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience=identity, cell="eu", replay=self.replay)
        assert caller.identity == "query-api"
        token = request.headers["Authorization"].split(" ", 1)[1]
        claims = verify_session_token(token, "ontop-slot", self.keys.keyset(), caller, cell="eu")
        body = json.loads(request.content)
        assert set(body) <= {"query", "build_id", "timeout_seconds"}
        assignment = self.assignments.get(identity)
        if self.answer is not None:
            status, code = self.answer
            return httpx.Response(status, json={"error": {"code": code, "message": "x", "audit_ref": None}})
        if assignment is None:
            return httpx.Response(503, json={"error": {"code": "slot_idle", "message": "x", "audit_ref": None}})
        if (claims.projection, claims.wall_scope, claims.region) != (
                assignment["projection"], assignment["wall_scope"], assignment["region"]):
            return httpx.Response(403, json={"error": {"code": "slot_assignment_mismatch", "message": "x",
                                                       "audit_ref": None}})
        if body["build_id"] != assignment["build_id"]:
            return httpx.Response(409, json={"error": {"code": "build_identity_mismatch", "message": "x",
                                                       "audit_ref": None}})
        self.queries.append(body["query"])
        if self.delay:
            time.sleep(self.delay)
        if "\nASK " in body["query"] or body["query"].split("\n")[-1].startswith("ASK"):
            holds = self.ask and f'ifp:buildId "{assignment["build_id"]}"' in body["query"]
            return httpx.Response(200, json={"head": {}, "boolean": holds},
                                  headers={"X-IFP-Slot-Generation": "17"})
        return httpx.Response(200, json={"head": {"vars": []}, "results": {"bindings": self.bindings}},
                              headers={"X-IFP-Slot-Generation": "17"})


def a_chunk(profile: str, cls: str, subject_id: str, refs: list[str], text: str, similarity: str,
            source: str = "reference.issuers") -> dict:
    import datetime

    return {"chunk_id": f"{profile}:{cls}/{subject_id}", "subject_class": cls, "subject_id": subject_id,
            "refs": sorted(refs), "profile": profile, "text": text, "source": source,
            "valid_from": datetime.date(2026, 12, 18),
            "known_at": datetime.datetime(2026, 12, 18, 18, 0, tzinfo=datetime.timezone.utc),
            "similarity": similarity}


def risk_chunks() -> list[dict]:
    """Chunks of the slice build (eu-m001, profiles of the Risk spec): a holding chunk whose text
    names the mandate and the issuer and instrument of the restriction case (P5), the
    instrument's own chunk, and two others."""
    return [
        a_chunk("holding_summary", "holding", "HLD-PRT-EU-M001-INS-GL-0042",
                ["holding/HLD-PRT-EU-M001-INS-GL-0042", "instrument/INS-GL-0042", "issuer/ISS-GL-0042",
                 "mandate/MND-EU-001", "portfolio/PRT-EU-M001"],
                "Mandate M-EU-001 portfolio holds Halcyon Robotics AG shares: weight 2.1 percent.", "0.8312",
                source="internal.holdings"),
        a_chunk("instrument_profile", "instrument", "INS-GL-0042", ["instrument/INS-GL-0042", "issuer/ISS-GL-0042"],
                "Halcyon Robotics AG ordinary share, industrial robots, Germany.", "0.9104",
                source="reference.security_master"),
        a_chunk("instrument_profile", "instrument", "INS-GL-0007", ["instrument/INS-GL-0007", "issuer/ISS-GL-0007"],
                "Brightwater Utilities plc bond, water and power utility, United Kingdom.", "0.4115",
                source="reference.security_master"),
        a_chunk("portfolio_summary", "portfolio", "PRT-EU-M001", ["mandate/MND-EU-001", "portfolio/PRT-EU-M001"],
                "Mandate M-EU-001 portfolio: 80 holdings, global equities.", "0.2988", source="internal.holdings"),
    ]


def eod_ticks() -> list[dict]:
    """The end-of-day closes of INS-GL-0001 the slice build holds (demo-world.md: 48.20 EUR on
    2026-12-18), as numeric(20,8) values."""
    import datetime
    import decimal

    out = []
    for day, value in ((16, "47.95000000"), (17, "48.10000000"), (18, "48.20000000")):
        out.append({"series_id": "EOD-INS-GL-0001", "subject_class": "Instrument", "subject_id": "INS-GL-0001",
                    "kind": "eod_close", "ts": datetime.datetime(2026, 12, day, 17, 30, tzinfo=datetime.timezone.utc),
                    "value": decimal.Decimal(value), "unit": "EUR",
                    "known_at": datetime.datetime(2026, 12, day, 18, 0, tzinfo=datetime.timezone.utc),
                    "source": "market.eod_prices"})
    return out


class FakeBuildDb:
    """The build's own tables, read as the build's reader: the identity row, the source stamps
    and the withheld count. `refuse` makes the database refuse the reader."""

    def __init__(self):
        self.identity = {BUILD_ID: [(BUILD_ID, "risk", "eu-m001", "EU")],
                         OTHER_BUILD_ID: [(OTHER_BUILD_ID, "risk", "eu-m002", "EU")]}
        self.stamps = {"derived.factor_exposures": {"owner": "risk-data", "quality_score": "1.000",
                                                    "freshness_ok": True, "synthetic": True}}
        self.withheld = 117
        self.refuse = False
        self.reads: list[str] = []
        self.translated: list[dict] = []
        self.translated_rows: list[dict] = []
        self.chunks: dict[str, list[dict]] = {BUILD_ID: risk_chunks()}
        self.ticks: dict[str, list[dict]] = {BUILD_ID: eod_ticks()}
        self.searches: list[dict] = []
        self.series_reads: list[dict] = []

    async def read(self, creds: dict, probe_sql: str):
        from app.clients import BuildFacts, build_unavailable

        assert probe_sql == "SELECT build_id, projection, wall_scope, region FROM build_identity"
        assert creds["db"]["user"] == "r_" + creds["build_id"][2:]
        if self.refuse:
            raise build_unavailable()
        self.reads.append(creds["build_id"])
        return BuildFacts(identity=list(self.identity.get(creds["build_id"], [])), stamps=dict(self.stamps),
                          items_outside_view=self.withheld)

    async def run_translated(self, creds, translated, values):
        """The reserved fall-back: the stored SQL bound with `values`. Records what was bound and
        answers `translated_rows` (rows as the stored SQL's columns would give them)."""
        from app.clients import build_unavailable

        if self.refuse:
            raise build_unavailable()
        params = [values[name] for name in translated["parameters"]]
        self.translated.append({"build_id": creds["build_id"], "sql": translated["sql"], "params": params})
        if params.count(creds["build_id"]) == 0:
            return []  # a wrong build id bound: the identity join gives no row
        return [dict(row) for row in self.translated_rows]

    def _holds(self, creds: dict, identity: tuple) -> bool:
        assert creds["db"]["user"] == "r_" + creds["build_id"][2:]
        return list(self.identity.get(creds["build_id"], [])) == [tuple(identity)]

    async def search(self, creds, identity, vector, *, profile, subject_classes, restricted, limit):
        """semantic_search on the build's chunk table, as SEARCH_SQL does it: the identity
        check, the filters, chunks with a restricted reference left out before the limit, the
        nearest first (`similarity` of each chunk stands for the distance to any vector)."""
        from app.clients import build_unavailable

        if self.refuse:
            raise build_unavailable()
        assert len(vector) == 384
        self.searches.append({"build_id": creds["build_id"], "profile": profile, "classes": subject_classes,
                              "restricted": sorted(restricted), "limit": limit})
        if not self._holds(creds, identity):
            return []
        rows = [dict(c) for c in self.chunks.get(creds["build_id"], [])
                if (profile is None or c["profile"] == profile)
                and (subject_classes is None or c["subject_class"] in subject_classes)
                and not any(ref.split("/", 1)[1] in restricted for ref in c["refs"])]
        rows.sort(key=lambda c: (-float(c["similarity"]), c["chunk_id"]))
        return rows[:limit]

    async def series(self, creds, identity, series, *, date_from, date_to, limit):
        from app.clients import build_unavailable

        if self.refuse:
            raise build_unavailable()
        self.series_reads.append({"build_id": creds["build_id"], "series": series, "limit": limit})
        if not self._holds(creds, identity):
            return []
        rows = [dict(t) for t in self.ticks.get(creds["build_id"], []) if t["series_id"] == series
                and (date_from is None or t["ts"].date().isoformat() >= date_from)
                and (date_to is None or t["ts"].date().isoformat() <= date_to)]
        rows.sort(key=lambda t: t["ts"], reverse=True)
        return rows[:limit]


class FakeEmbedding:
    """POST /embed of the embedding server (api/embedding.md 4.1): exactly the request this
    service must send (one non-empty text, normalize and truncate true), one vector of 384
    numbers back. `answers` is a list of statuses (or "short" for a vector of 383 numbers) to
    give before the normal answer; `down` refuses the connection."""

    def __init__(self):
        self.calls: list[dict] = []
        self.answers: list = []
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("embedding is stopped")
        assert request.method == "POST" and request.url.path == "/embed"
        assert "X-IFP-Assertion" not in request.headers and "Authorization" not in request.headers
        body = json.loads(request.content)
        assert set(body) == {"inputs", "normalize", "truncate"} and body["normalize"] is True and body["truncate"] is True
        assert isinstance(body["inputs"], list) and len(body["inputs"]) == 1 and body["inputs"][0]
        self.calls.append(body)
        if self.answers:
            answer = self.answers.pop(0)
            if answer == "short":
                return httpx.Response(200, json=[[0.05] * 383])
            return httpx.Response(answer, text="busy" if answer == 429 else "no")
        return httpx.Response(200, json=[[round(1 / 384 ** 0.5, 6)] * 384])


def a_product(product_id: str, family: str, owner: str, walls: list[str], *, score=None, target=None,
              loaded="2026-12-22T08:13:02Z", target_seconds=86400, fresh=True, synthetic=True) -> dict:
    return {
        "product_id": product_id, "family": family, "name": product_id.split(".")[-1].replace("_", " ").capitalize(),
        "owner": owner, "owner_name": owner, "contract_version": "1.0.0", "residency": "GLOBAL",
        "synthetic": synthetic, "records_availability": True, "wall_rule": {"kind": "none"}, "walls": walls,
        "core_graphs": [], "lineage_inputs": [], "public_approved_by": None, "registered_at": "2026-12-22T08:10:05Z",
        "quality": None if score is None else {"score": score, "target": target, "below_target": score < target,
                                               "measured_at": "2026-12-22T08:13:02Z", "checks_passed": 57,
                                               "checks_failed": 3},
        "freshness": None if loaded is None else {"target_seconds": target_seconds, "last_loaded_at": loaded,
                                                  "last_known_at": "2026-12-18T18:00:00Z", "freshness_ok": fresh},
    }


class FakeCatalog:
    """The reads of catalog-api that catalog_lookup uses (api/catalog-api.md 5.7-5.9), as strict
    as the real one on what this service sends: the assertion (audience catalog-api, caller
    query-api), the session token (audience catalog-api, checks 1-6), the wall filter (an entry
    is visible when its walls are among the token's walls), 404 for what is unknown or hidden."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        self.products = {p["product_id"]: p for p in (
            a_product("alternative.esg_scores", "alternative", "alternative-data", [], score="0.950", target="0.980",
                      target_seconds=604800),
            a_product("reference.issuers", "reference", "reference-data", [], score="1.000", target="0.980",
                      target_seconds=604800),
            a_product("internal.holdings", "internal", "internal-data", ["M-EU-001", "M-EU-002"], score="0.900",
                      target="0.980"),
            a_product("market.factor_returns", "market", "market-data", [], score="1.000", target="0.980",
                      loaded=None),
            a_product("market.eod_prices", "market", "market-data", [], score="1.000", target="0.980", fresh=False),
        )}
        self.lineage = {"derived.factor_exposures": ["internal.holdings", "internal.mandates", "market.factor_returns",
                                                     "reference.security_master"]}
        self.terms = {"ifp:Issuer": {"term": "ifp:Issuer", "kind": "class", "label": "Issuer",
                                     "definition": "An organisation that issues securities.", "domain": "reference",
                                     "fibo_iri": "https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/"
                                                 "FinancialInstruments/Issuer"}}
        self.down = False
        self.status: int | None = None
        self.calls: list[dict] = []

    def _visible(self, product: dict, walls: list[str]) -> bool:
        return set(product["walls"]) <= set(walls)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("catalog-api is stopped")
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience="catalog-api", cell="eu", replay=self.replay)
        assert caller.identity == "query-api"
        token = request.headers["Authorization"].split(" ", 1)[1]
        claims = verify_session_token(token, "catalog-api", self.keys.keyset(), caller, cell="eu")
        self.calls.append({"path": request.url.path, "params": dict(request.url.params)})
        if self.status is not None:
            return httpx.Response(self.status, json={"error": {"code": "catalog_api_unavailable", "message": "x",
                                                               "audit_ref": None}})
        walls = claims.walls
        path = request.url.path
        missing = httpx.Response(404, json={"error": {"code": "not_found", "message": "x", "audit_ref": None}})
        if path == "/v1/products":
            items = [p for p in sorted(self.products.values(), key=lambda p: p["product_id"]) if self._visible(p, walls)]
            if request.url.params.get("below_quality_target") == "true":
                items = [p for p in items if p["quality"] and p["quality"]["below_target"]]
            if request.url.params.get("stale") == "true":
                items = [p for p in items if not (p["freshness"] and p["freshness"]["freshness_ok"])]
            return httpx.Response(200, json={"items": items, "next_cursor": None})
        if path.startswith("/v1/glossary/"):
            term = self.terms.get(path[len("/v1/glossary/"):])
            return httpx.Response(200, json=term) if term else missing
        parts = path.split("/")
        if len(parts) >= 4 and parts[1:3] == ["v1", "products"]:
            product = self.products.get(parts[3])
            if path.endswith("/lineage"):
                inputs = self.lineage.get(parts[3])
                if inputs is None:
                    return missing
                visible = [i for i in inputs if i not in self.products or self._visible(self.products[i], walls)]
                return httpx.Response(200, json={"product_id": parts[3], "downstream": [], "builds": [],
                                                 "upstream": [{"product_id": i, "depth": 1} for i in visible]})
            if product is None or not self._visible(product, walls):
                return missing
            return httpx.Response(200, json=dict(product, contract={}))
        return missing


class FakeSessionService:
    """GET /v1/sessions/{sid}/state. Sessions are open unless a test closes them."""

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


class FakeAudit:
    """Stands in for ifp_common.audit.AuditClient, with the rules of audit-service that concern
    this service (api/audit-service.md 4.4 and 6; services/audit-service/app/eventtypes.py):
    query.opened needs the session token, query.closed, call.refused and release.loaded the
    assertion only; a closed event names an opened event of the matching type that is not
    closed yet; a closed event may add only build_id, operation and decision_id; without a
    session token the actor is the calling service (a service may name no other). Every event
    is built with the shared library's build_event, so what the real client refuses is refused
    here too. `fail` makes every event fail; `fail_types` only those types."""

    WITH_SESSION = ("query.opened",)
    ASSERTION_ONLY = ("query.closed", "call.refused", "release.loaded")
    MAY_ADD_ON_CLOSE = {"build_id", "operation", "decision_id"}

    def __init__(self):
        self.events: list[dict] = []
        self.fail = False
        self.fail_types: set[str] = set()

    async def event(self, event_type: str, *, session_token: str | None = None, **kw) -> str:
        body = build_event(event_type, **kw)
        if event_type in self.WITH_SESSION:
            assert session_token is not None, f"{event_type} needs the session token"
        else:
            assert event_type in self.ASSERTION_ONLY, event_type
            assert session_token is None, f"{event_type} needs the assertion only"
            assert body["ids"].get("actor") in (None, "service:query-api"), "a service names only itself"
        if event_type == "query.closed":
            opened = [e for e in self.events if e["event_id"] == body["pair_of"]]
            assert opened and opened[0]["event_type"] == "query.opened", "pair_not_found"
            assert not [e for e in self.events if e.get("pair_of") == body["pair_of"]], "pair_already_closed"
            assert set(body["ids"]) <= self.MAY_ADD_ON_CLOSE, body["ids"]
            assert not (body["ids"].get("operation") not in (None, opened[0]["ids"].get("operation")))
        if self.fail or event_type in self.fail_types:
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written, so nothing may be done.")
        event_id = new_id("evt")
        self.events.append(dict(body, event_id=event_id, with_session=session_token is not None))
        return event_id

    async def opened(self, event_type: str, **kw) -> str:
        assert event_type.endswith(".opened")
        return await self.event(event_type, **kw)

    async def closed(self, opened_ref: str, event_type: str, **kw) -> str:
        assert event_type.endswith(".closed")
        return await self.event(event_type, pair_of=opened_ref, **kw)

    async def release_loaded(self, release: dict) -> str:
        fields = {name: release[name] for name in
                  ("release", "ontology_version", "compiler_version", "parts", "contract_versions")}
        return await self.event("release.loaded", fields=fields)

    async def aclose(self) -> None:
        pass

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]

    def types(self) -> list[str]:
        return [event["event_type"] for event in self.events]


# ------------------------------------------------------------------ the real policy engine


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


# ------------------------------------------------------------------ the agents instance


@pytest.fixture
def agents_env(monkeypatch, tmp_path):
    """Exactly the environment of the topology for query-api-eu, with the key folder and the
    credential folder of this test."""
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["agents"].items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("BUILD_CREDS_DIR", str(tmp_path / "build-creds"))
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    yield
    clock.unfreeze()


def write_creds(folder: str, build_id: str) -> None:
    _write(os.path.join(folder, build_id + ".json"), json.dumps({
        "version": 1, "build_id": build_id, "slot_no": 3,
        "db": {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": build_id,
               "user": "r_" + build_id[2:], "password": "throw-away"}}).encode(), 0o440)


class Instance:
    """The agents instance with its stand-ins. Every request carries a fresh assertion."""

    def __init__(self, client, rt, keys, audit, sessions, registry, slot, build_db, embedding=None, catalog=None):
        self.client = client
        self.rt = rt
        self.keys = keys
        self.audit = audit
        self.sessions = sessions
        self.registry = registry
        self.slot = slot
        self.build_db = build_db
        self.embedding = embedding
        self.catalog = catalog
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

    def session(self, **kw) -> tuple[str, dict]:
        return self.tokens.session(**kw)

    def ask(self, operation: str = "factor_exposure_changes", body: dict | None = None, *, contract: str = "risk",
            token: str | None = None, claims: dict | None = None, identity: str | None = None):
        if token is None:
            token, claims = self.session()
        if body is None:
            body = {"portfolio": "PRT-EU-M001"}
        return self(identity or claims["holder"], "POST", f"/v1/{contract}/{operation}", json=body, bearer=token)

    def mcp(self, method: str, params: dict | None = None, *, contract: str = "risk", token: str | None = None,
            claims: dict | None = None, identity: str | None = None, headers: dict | None = None, message_id=1):
        """One JSON-RPC request on POST /mcp/<contract>, as the official client sends it for
        revision 2026-07-28: the request meta in params._meta, the headers Mcp-Method (and
        Mcp-Name for tools/call) and MCP-Protocol-Version."""
        if token is None:
            token, claims = self.session()
        meta = {"io.modelcontextprotocol/protocolVersion": MCP_PROTOCOL,
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
                "io.modelcontextprotocol/clientCapabilities": {}}
        message = {"jsonrpc": "2.0", "id": message_id, "method": method, "params": dict(params or {}, _meta=meta)}
        all_headers = {"Mcp-Method": method, "MCP-Protocol-Version": MCP_PROTOCOL,
                       "Accept": "application/json, text/event-stream"}
        if method == "tools/call":
            all_headers["Mcp-Name"] = str((params or {}).get("name"))
        all_headers.update(headers or {})
        return self(identity or claims["holder"], "POST", f"/mcp/{contract}", json=message, bearer=token,
                    headers={k: v for k, v in all_headers.items() if v is not None})

    def call_tool(self, name: str, arguments: dict, **kw):
        return self.mcp("tools/call", {"name": name, "arguments": arguments}, **kw)


@pytest.fixture
def instance(agents_env, tmp_path, real_opa, monkeypatch):
    """The agents instance as app.startup builds it, with the stand-ins and the real opa.

    The Ontop path: its stand-ins are an Ontop slot (FakeSlot) and the builds of Risk, Client,
    Trading and Ops. Since branches 49 to 52 the topology puts them on Neo4j (agents_env), so this
    world sets their QUERY_ENGINE_<CONTRACT> to ontop to keep testing the Ontop engine, which stays
    in the code (and serves any contract set back to ontop) until branch 54. Risk on Neo4j is tested by
    test_neo4j.py (Neo4jWorld)."""
    from fastapi.testclient import TestClient

    from ifp_common.http import ServiceClient

    monkeypatch.setenv("QUERY_ENGINE_RISK", "ontop")
    monkeypatch.setenv("QUERY_ENGINE_CLIENT", "ontop")
    monkeypatch.setenv("QUERY_ENGINE_TRADING", "ontop")
    monkeypatch.setenv("QUERY_ENGINE_OPS", "ontop")

    keys = KeyVolume(str(tmp_path / "keys"))
    creds = str(tmp_path / "build-creds")
    os.makedirs(creds, exist_ok=True)
    write_creds(creds, BUILD_ID)
    write_creds(creds, OTHER_BUILD_ID)
    _fresh_app_modules()
    from app import clients
    from app.api import create_agents_app
    from app.config import load_settings
    from app.startup import build_runtime

    settings = load_settings()
    rt = build_runtime(settings)
    audit, sessions, registry, slot, build_db = FakeAudit(), FakeSessionService(), FakeRegistry(keys), FakeSlot(keys), FakeBuildDb()
    rt.audit = audit
    rt.session_client = ServiceClient("session-service", settings.session_url,
                                      transport=httpx.MockTransport(sessions.handler))
    rt.registry = clients.Registry(settings.registry_url, client=ServiceClient(
        "registry-api", settings.registry_url, transport=httpx.MockTransport(registry.handler)))
    rt.policy = clients.Policy(real_opa)
    rt.slots = clients.Slots(settings.slot_url_template, transport=httpx.MockTransport(slot.handler))
    rt.build_db = build_db
    embedding, catalog = FakeEmbedding(), FakeCatalog(keys)

    async def no_wait(seconds):
        return None

    rt.embedding = clients.Embedding(settings.embedding_url, transport=httpx.MockTransport(embedding.handler),
                                     sleep=no_wait)
    rt.catalog = clients.Catalog(settings.catalog_url, client=ServiceClient(
        "catalog-api", settings.catalog_url, transport=httpx.MockTransport(catalog.handler)))

    async def live_ok() -> bool:
        return True

    rt.live_check = live_ok
    app = create_agents_app(rt, start_tasks=False)
    with TestClient(app) as client:
        yield Instance(client, rt, keys, audit, sessions, registry, slot, build_db, embedding, catalog)
