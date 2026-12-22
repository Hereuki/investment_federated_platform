"""What the L2 tests of ifp/ontop share: database connections, the hand-made fixture builds, the
keys of keys-init, assignments as the builder writes them, and calls to the supervisors.

Every value here is a TEST value of a throw-away Compose project (deploy/images/ontop/compose.test.yaml).
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import secrets
import time

import httpx
import psycopg
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from ifp_common import _jws
from ifp_common.assertion import AssertionSigner

GENERATED = pathlib.Path(os.environ.get("L2_GENERATED", "/app/generated"))
KEYS = pathlib.Path("/k")
SLOTS = pathlib.Path("/run/ifp/slots")
SERVING = os.environ.get("SERVING_DB_HOST", "serving-db-eu")
RECORD = os.environ.get("RECORD_DB_HOST", "record-db-eu")
CELL, REGION = "eu", "EU"

BUILD_A = "b_" + "a" * 32          # Risk, eu-m001: the slice build
BUILD_B = "b_" + "b" * 32          # Risk, eu-m002: the "other" build
PORTFOLIO_A, PORTFOLIO_B = "PRT-EU-M001", "PRT-EU-M002"
MARKER_B = "M-EU-002 marker portfolio"
KNOWN = datetime.datetime(2026, 12, 18, 18, tzinfo=datetime.timezone.utc)
VALID_FROM = datetime.date(2026, 12, 1)
PAD_HOLDINGS = 200                 # rows that make a cross product slow enough for ONT-16

# One fixture build per contract for CMP-16: (contract, projection, build id). Risk reuses build A.
CMP16 = [
    ("research", "research", "b_" + "c1" * 16),
    ("risk", "risk", BUILD_A),
    ("client", "client", "b_" + "c3" * 16),
    ("trading", "trading", "b_" + "c4" * 16),
    ("ops", "ops", "b_" + "c5" * 16),
    ("sys-sample-dashboard", "ops", "b_" + "c6" * 16),
]


def reader(build_id: str) -> str:
    return "r_" + build_id[2:]


def reader_password(build_id: str) -> str:
    """The test password of a build's reader (the builder makes a random one)."""
    return "l2-reader-" + build_id[2:26]


def connect(host: str, dbname: str, user: str, password: str, **kw):
    return psycopg.connect(host=host, dbname=dbname, user=user, password=password, connect_timeout=10, **kw)


def serving(user: str, password: str | None = None):
    password = password or os.environ[f"IFP_PW_{user.upper()}"]
    return connect(SERVING, "serving", user, password, autocommit=True)


def as_reader(build_id: str):
    return serving(reader(build_id), reader_password(build_id))


def record(user: str):
    return connect(RECORD, "record", user, os.environ[f"IFP_PW_{user.upper()}"], autocommit=True)


# ------------------------------------------------------------------ keys and tokens


def _private(identity: str, name: str = "assertion"):
    return load_pem_private_key((KEYS / identity / f"{name}.key").read_bytes(), password=None)


def assertion(caller: str, audience: str, method: str = "POST", path: str = "/v1/sparql") -> str:
    return AssertionSigner(caller, CELL, _private(caller)).make(audience, method, path)


def session(kind: str = "build_test", **override) -> str:
    """A session token signed with the session key of keys-init (tokens.md, 3.1)."""
    now = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    claims = {
        "iss": "session-service", "cell": CELL, "region": REGION, "aud": ["ontop-slot"],
        "sid": sid, "jti": sid, "kind": kind, "sub": "service:projection-builder", "sub_type": "service",
        "roles": [], "agent": None, "projection": "risk", "contract": "risk", "holder": None,
        "wall_scope": "eu-m001", "walls": ["M-EU-001"], "all_walls": False, "purpose": "build_test",
        "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": "00000000-0000-4000-8000-000000000000", "iat": now, "nbf": now, "exp": now + 600,
    }
    if kind == "agent":
        claims.update(sub="person:l2-risk-analyst", sub_type="person", roles=["risk-analyst"], agent="risk",
                      holder="agent-risk-m001", purpose="risk_oversight",
                      aud=["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"])
    if kind == "steward":
        claims.update(sub="person:l2-steward", sub_type="person", roles=["data-steward"], projection=None,
                      contract="steward", wall_scope="eu-public", walls=[], purpose="stewardship",
                      aud=["steward-query", "ontop-steward", "catalog-api", "audit-service"])
        claims["flags"] = dict(claims["flags"], steward=True)
    flags = override.pop("flags", None)
    claims.update(override)
    if flags:
        claims["flags"] = dict(claims["flags"], **flags)
    return _jws.encode("ifp-session+jwt", f"{CELL}.session-service.session", claims,
                       _private("session-service", "session"))


def all_walls_session() -> str:
    now = int(time.time())
    return session("steward", wall_scope="eu-all", walls=[], all_walls=True,
                   aud=["steward-query", "ontop-steward", "ontop-steward-allwalls", "catalog-api", "audit-service"],
                   flags={"all_walls_basis": "approval", "approval_id": "apr_" + secrets.token_hex(16),
                          "all_walls_exp": now + 600})


# ------------------------------------------------------------------ the supervisors


def url(service: str) -> str:
    return f"http://{service}-{CELL}:8000"


def sparql(service: str, query: str, *, caller: str = "projection-builder", token: str | None = None,
           build_id: str | None = BUILD_A, timeout_seconds: int | None = None, identity: str | None = None,
           client: httpx.Client | None = None) -> httpx.Response:
    identity = identity or service
    body = {"query": query}
    if build_id is not None:
        body["build_id"] = build_id
    if timeout_seconds is not None:
        body["timeout_seconds"] = timeout_seconds
    headers = {"X-IFP-Assertion": assertion(caller, identity), "Authorization": f"Bearer {token or session()}"}
    if client is not None:
        return client.post(url(service) + "/v1/sparql", json=body, headers=headers)
    return httpx.post(url(service) + "/v1/sparql", json=body, headers=headers, timeout=60)


def status(service: str, caller: str = "projection-builder") -> dict:
    response = httpx.get(url(service) + "/v1/status", timeout=10,
                         headers={"X-IFP-Assertion": assertion(caller, service, "GET", "/v1/status")})
    response.raise_for_status()
    return response.json()


def assign(slot: str, generation: int, build_id: str | None, *, projection: str = "risk", contract: str = "risk",
           wall_scope: str = "eu-m001", mapping: str | None = None, state: str = "assigned") -> None:
    """Write slot-<nn>/assignment.json as the builder does: a temporary name, then a rename."""
    number = int(slot.rsplit("-", 1)[1])
    folder = SLOTS / f"slot-{number:02d}"
    if state == "idle":
        document = {"version": 1, "generation": generation, "slot_no": number, "state": "idle"}
    else:
        document = {
            "version": 1, "generation": generation, "slot_no": number, "state": "assigned",
            "build_id": build_id, "projection": projection, "contract": contract, "wall_scope": wall_scope,
            "region": REGION, "mapping": mapping or contract,
            "db": {"host": SERVING, "port": 5432, "name": "serving", "schema": build_id,
                   "user": reader(build_id), "password": reader_password(build_id)},
            "assigned_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    temporary = folder / "assignment.json.tmp"
    temporary.write_text(json.dumps(document), encoding="utf-8")
    os.chmod(temporary, 0o440)
    os.replace(temporary, folder / "assignment.json")


def wait_state(service: str, generation: int | None, states=("ready",), timeout: float = 240.0) -> dict:
    """Wait until GET /v1/status says one of `states` for that generation."""
    caller = "steward-query" if service.startswith("ontop-steward") else "projection-builder"
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = status(service, caller)
            if last["state"] in states and (generation is None or last["generation"] == generation):
                return last
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise AssertionError(f"{service} did not reach {states} for generation {generation}: last status {last}")


def next_generation(service: str) -> int:
    return status(service)["generation"] + 1


# ------------------------------------------------------------------ filling a compiled template


ID = "https://ifp.example/id/"
XSD = "http://www.w3.org/2001/XMLSchema#"
SLOT_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def string_literal(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


def fill(template: dict, parameters: dict, platform: dict) -> str:
    """Fills a compiled template with typed literals (generated-layout.md, 4.4). The routine of the
    platform is ifp_common.templates.fill, which branch 18 writes; this follows the same table."""
    by_name = {p["name"]: p for p in template["parameters"]}

    def replace(match):
        name = match.group(1)
        if name in platform:
            return string_literal(platform[name])
        parameter, value = by_name[name], parameters[name]
        kind = parameter["encoder"]
        if kind == "entity":
            return f"<{ID}{parameter['class']}/{value}>"
        if kind in ("string", "enum"):
            return string_literal(value)
        if kind == "boolean":
            return "true" if value else "false"
        return f'"{value}"^^<{XSD}{kind}>'

    return SLOT_RE.sub(replace, template["sparql"])


def template(contract: str, operation: str) -> dict:
    return json.loads((GENERATED / "templates" / contract / f"{operation}.json").read_text(encoding="utf-8"))


def platform_values(build_id: str, projection: str = "risk", wall_scope: str = "eu-m001") -> dict:
    return {"_build_id": build_id, "_projection": projection, "_wall_scope": wall_scope, "_region": REGION}


def rows(response: httpx.Response) -> list[dict]:
    """The bindings of a SPARQL JSON result as {variable: value}."""
    assert response.status_code == 200, response.text
    return [{k: v["value"] for k, v in b.items()} for b in response.json()["results"]["bindings"]]


def slot_activity(application: str) -> list[tuple[str, str]]:
    """(user, state) of every connection the slot holds on serving-db (pg_stat_activity)."""
    with serving("build_verifier") as db:
        return db.execute("SELECT usename, coalesce(state, '') FROM pg_stat_activity WHERE application_name = %s",
                          (application,)).fetchall()
