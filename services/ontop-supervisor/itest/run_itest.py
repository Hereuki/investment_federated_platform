"""Integration test of the Ontop slot (ONT-10 and the barriers on the slice path).

Runs in services/ontop-supervisor/compose.test.yaml against a real slot (real Ontop 5.5.0)
and a PostgreSQL with hand-made fixture builds. It writes the slot's assignment file as the
builder would, signs as query-api (assertion) and as session-service (session token), and
compares the rows of the real slice template with the same answer computed in SQL.
Exit code 0: every check passed.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import sys
import time
from decimal import Decimal

import httpx
import psycopg

from ifp_common.assertion import HEADER, AssertionSigner
from ifp_common.keys import load_private_key
from ifp_common.session import sign_session_token

SLOT = "http://ontop-slot-03-eu:8000"
SLOT_FILE = "/run/ifp/slots/slot-03/assignment.json"
B1 = "b_" + "1" * 32
B2 = "b_" + "2" * 32
PORTFOLIO = "PRT-EU-M001"
ID = "https://ifp.example/id/"
FAILURES: list[str] = []

QUERY_API = AssertionSigner("query-api", "eu", load_private_key("assertion", "/k/query"))
AGENT = AssertionSigner("agent-risk-m001", "eu", load_private_key("assertion", "/k/agent"))


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"), flush=True)
    if not ok:
        FAILURES.append(name)


def session(**changes) -> str:
    now = int(time.time())
    claims = {
        "aud": ["query-api", "ontop-slot"], "sid": "ses_" + secrets.token_hex(16), "kind": "agent",
        "sub": "person:p-itest", "sub_type": "person", "roles": ["risk_analyst"], "agent": "risk",
        "projection": "risk", "contract": "risk", "holder": "agent-risk-m001", "wall_scope": "eu-m001",
        "region": "EU", "purpose": "risk_review", "run": None, "cnv": None, "trn": None, "qh": None,
        "tp": {"mode": "latest"}, "pdi": "pdi-itest",
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "iat": now, "nbf": now, "exp": now + 600,
    }
    claims.update(changes)
    return sign_session_token(claims)


def assign(generation: int, build: str, state: str = "assigned") -> None:
    document = {"version": 1, "generation": generation, "slot_no": 3, "state": state}
    if state == "assigned":
        document.update({
            "build_id": build, "projection": "risk", "contract": "risk", "wall_scope": "eu-m001",
            "region": "EU", "mapping": "fixture-risk", "assigned_at": "2026-12-22T08:00:00Z",
            "db": {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": build,
                   "user": "r_" + build[2:], "password": f"test-reader-{build[2:10]}-password"},
        })
    with open(SLOT_FILE + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    os.replace(SLOT_FILE + ".tmp", SLOT_FILE)


def status() -> dict:
    headers = {HEADER: QUERY_API.make("ontop-slot-03", "GET", "/v1/status")}
    return httpx.get(SLOT + "/v1/status", headers=headers, timeout=10).json()


def wait_state(generation: int, states: tuple[str, ...], seconds: int = 240) -> dict:
    deadline = time.time() + seconds
    snap: dict = {}
    while time.time() < deadline:
        try:
            snap = status()
            if snap.get("generation") == generation and snap.get("state") in states:
                return snap
        except httpx.HTTPError:
            pass
        time.sleep(1)
    return snap


def post(query: str, build: str = B1, signer: AssertionSigner | None = QUERY_API, token: str | None = "default"):
    headers = {}
    if signer is not None:
        headers[HEADER] = signer.make("ontop-slot-03", "POST", "/v1/sparql")
    if token == "default":
        token = session()
    if token:
        headers["Authorization"] = "Bearer " + token
    return httpx.post(SLOT + "/v1/sparql", json={"query": query, "build_id": build, "timeout_seconds": 20},
                      headers=headers, timeout=30)


def code(response) -> tuple:
    try:
        return response.status_code, response.json()["error"]["code"]
    except Exception:
        return response.status_code, None


def compiled_slice_query(build: str) -> str:
    """The real template, compiled by hand as generated-layout.md 7.5 says: parameter filled,
    build-identity check and provenance pattern inserted, LIMIT limit + 1."""
    with open("/opt/ifp/itest/factor_exposure_changes.rq", encoding="utf-8") as handle:
        text = "\n".join(line for line in handle.read().splitlines() if not line.startswith("#"))
    text = text.replace("?_p_portfolio", f"<{ID}portfolio/{PORTFOLIO}>")
    text = text.replace("PREFIX ifp: <https://ifp.example/ontology#>",
                        "PREFIX ifp: <https://ifp.example/ontology#>\nPREFIX xsd: <http://www.w3.org/2001/XMLSchema#>")
    text = re.sub(r"(SELECT [^\n]*)", r"\1 ?_prov_source ?_prov_valid_from ?_prov_valid_to ?_prov_known_at", text, count=1)
    identity = (f'  ?_build a ifp:Build ; ifp:buildId "{build}" ; ifp:buildProjection "risk" ; '
                f'ifp:buildWallScope "eu-m001" ; ifp:buildRegion "EU" .\n')
    text = text.replace("WHERE {\n", "WHERE {\n" + identity, 1)
    provenance = ("  ?exposure ifp:recSource ?_prov_source ; ifp:recValidFrom ?_prov_valid_from ; "
                  "ifp:recKnownAt ?_prov_known_at .\n  OPTIONAL { ?exposure ifp:recValidTo ?_prov_valid_to }\n")
    head, tail = text.split("\n}\nORDER BY", 1)
    return head + "\n" + provenance + "}\nORDER BY" + tail.rstrip() + "\nLIMIT 101\n"


def expected_rows() -> list[tuple]:
    """The same answer, computed in SQL as the build's reader."""
    with psycopg.connect(host="serving-db-eu", dbname="serving", user="r_" + B1[2:],
                         password=f"test-reader-{B1[2:10]}-password") as conn:
        rows = conn.execute("""
            SELECT fe.id, p.id, f.id, fe.exposure_value, fe.previous_exposure_value, fe.weekly_change,
                   fe.source, fe.valid_to
            FROM n_factor_exposure fe
            JOIN e_exposure_of eo ON eo.src_id = fe.id JOIN n_portfolio p ON p.id = eo.dst_id
            JOIN e_to_factor tf ON tf.src_id = fe.id JOIN n_risk_factor f ON f.id = tf.dst_id
            WHERE p.id = %s AND fe.previous_exposure_value IS NOT NULL AND fe.weekly_change IS NOT NULL
            ORDER BY abs(fe.weekly_change) DESC, f.id""", (PORTFOLIO,)).fetchall()
    return [(r[0], r[1], r[2], Decimal(r[3]), Decimal(r[4]), Decimal(r[5]), r[6],
             r[7].isoformat() if r[7] else None) for r in rows]


def got_rows(result: dict) -> list[tuple]:
    out = []
    for b in result["results"]["bindings"]:
        out.append((
            b["exposure"]["value"].removeprefix(ID + "factor_exposure/"),
            b["portfolio"]["value"].removeprefix(ID + "portfolio/"),
            b["factor"]["value"].removeprefix(ID + "risk_factor/"),
            Decimal(b["exposure_value"]["value"]), Decimal(b["previous_value"]["value"]),
            Decimal(b["weekly_change"]["value"]), b["_prov_source"]["value"],
            b["_prov_valid_to"]["value"] if "_prov_valid_to" in b else None,
        ))
    return out


def main() -> int:
    # 1: idle slot
    snap = wait_state(0, ("idle",), 120)
    check("idle slot reports idle, generation 0", snap.get("state") == "idle", snap)
    check("idle slot /readyz 200", httpx.get(SLOT + "/readyz", timeout=10).status_code == 200)
    query = compiled_slice_query(B1)
    check("query on an idle slot: 503 slot_idle", code(post(query)) == (503, "slot_idle"))

    # 2: assign the fixture build; the supervisor starts Ontop and proves the build
    assign(1, B1)
    snap = wait_state(1, ("ready", "failed", "assignment_invalid"))
    check("assigned build becomes ready", snap.get("state") == "ready" and snap.get("build_id") == B1, snap)

    # 3: ONT-10 - the slice template returns the expected rows
    response = post(query)
    check("slice template: 200", response.status_code == 200, response.text[:300])
    if response.status_code == 200:
        check("slice template: X-IFP-Slot-Generation 1", response.headers.get("x-ifp-slot-generation") == "1")
        got, want = got_rows(response.json()), expected_rows()
        check("ONT-10 rows equal the SQL answer, in order", got == want, {"got": got, "want": want})
        check("ONT-10 three rows (no row without an earlier value, no other portfolio)", len(got) == 3, len(got))

    # 4: barriers on the slice path; Ontop is not reached
    check("no assertion: 401 assertion_missing", code(post(query, signer=None)) == (401, "assertion_missing"))
    check("agent container as caller: 403 caller_not_allowed", code(post(query, signer=AGENT)) == (403, "caller_not_allowed"))
    check("no session: 401 session_missing", code(post(query, token=None)) == (401, "session_missing"))
    check("session of another wall scope: 403 slot_assignment_mismatch",
          code(post(query, token=session(wall_scope="eu-m002"))) == (403, "slot_assignment_mismatch"))
    check("another build id: 409 build_identity_mismatch", code(post(query, build=B2)) == (409, "build_identity_mismatch"))
    check("CONSTRUCT: 422 sparql_rejected",
          code(post("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }")) == (422, "sparql_rejected"))
    try:
        with socket.create_connection(("ontop-slot-03-eu", 8080), timeout=3):
            reachable = True
    except OSError:
        reachable = False
    check("Ontop's port 8080 is not reachable from another container", not reachable)

    # 5: a build whose identity row names another wall scope is never served
    assign(2, B2)
    snap = wait_state(2, ("failed", "ready"))
    check("identity probe refuses a build of another wall scope",
          snap.get("state") == "failed" and snap.get("reason") == "identity_probe_failed", snap)
    check("failed slot /readyz 503", httpx.get(SLOT + "/readyz", timeout=10).status_code == 503)
    check("query on the failed slot: 503 slot_not_ready", code(post(query, build=B2)) == (503, "slot_not_ready"))

    # 6: re-point back, then free the slot
    assign(3, B1)
    snap = wait_state(3, ("ready",))
    check("re-pointed to the fixture build: ready", snap.get("state") == "ready", snap)
    check("served again after re-pointing", post(query).status_code == 200)
    assign(4, "", state="idle")
    snap = wait_state(4, ("idle",), 60)
    check("idle assignment: idle", snap.get("state") == "idle", snap)

    print(f"{'FAILED: ' + str(len(FAILURES)) if FAILURES else 'ALL PASSED'}", flush=True)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
