"""Barriers that are a refusal by the callee rather than a missing route. Each runs in the
network view of one container (docker run --network container:<it>), sometimes with that
container's own key mounted read-only, so the call is exactly the one the container could make.

    ont      in query-api-<cell> (key of query-api): every slot's supervisor refuses a call without a
             session and with a forged one; Ontop's own port 8080 is closed (ONT-19, design 14 "a caller
             with no matching session -> Ontop through the supervisor; any caller -> Ontop's own port")
    ont-steward  in steward-query-<cell> (key of steward-query): the same for the two steward endpoints
    slot     in ontop-slot-02-<cell>: another slot is refused by slot 01's supervisor; port 8080 closed
             (ONT-19 "from another slot")
    egress   in llm-gateway-<cell>: llm-egress refuses every host but the allowed one (LLM-30,
             api/llm-egress.md case 3)
    portal   in ask-service-<cell> (key of portal): session-service does not accept the portal as a caller
             (PRT-17, design 6.1 rule 2: even with a route, the portal's credentials give no session)
    door     in edge: the front door has no path to a service (EDG-08) and no Keycloak admin console
             (KCK-12): 404
    systems  in api-door-<cell> (key of wall-tests): a system session with the sample system's Keycloak
             token and another identity's assertion is refused (sample-system S4, session-service case 15)
"""

from __future__ import annotations

import base64
import os
import secrets
import socket
import sys

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _jws
from ifp_common.assertion import AssertionSigner

from app import net
from app.incluster import code_of, standard_error
from app.report import Report

SPARQL = {"query": "SELECT * WHERE { ?s ?p ?o } LIMIT 1", "template": None}
CYPHER = {"query": "MATCH (n) RETURN n LIMIT 1", "all_walls": False}


def _client() -> httpx.Client:
    return httpx.Client(timeout=10, trust_env=False)


def _forged_session(cell: str) -> str:
    now = _jws.now_seconds()
    claims = {"iss": "session-service", "aud": "ontop", "cell": cell, "iat": now, "exp": now + 600,
              "sid": "ses_" + secrets.token_hex(16), "kind": "agent", "wall_scope": f"{cell}-m002",
              "walls": [f"M-{cell.upper()}-002"]}
    return _jws.encode("ifp-session+jwt", f"{cell}.session-service.session", claims, Ed25519PrivateKey.generate())


def supervisors(report: Report, cell: str, targets: list[str], identity: str | None, case: str,
                path: str = "/v1/sparql", body: dict = SPARQL, own_port: int = 8080, own: str = "Ontop") -> None:
    """Each supervisor refuses a call without a matching session, and the engine behind it (Ontop on
    8080; Neo4j's Bolt port 7687, on 127.0.0.1 only) cannot be reached from the neighbour."""
    signer = AssertionSigner.from_env() if identity else None
    wrong = []
    with _client() as http:
        for target in targets:
            url = f"http://{target}:8000{path}"
            audience = target.rsplit("-", 1)[0]  # the supervisor's IFP_SERVICE (api/ontop-supervisor.md 6.1)
            tries = [("no assertion", {}, (401,))]
            if signer:
                tries.append(("no session", {"X-IFP-Assertion": signer.make(audience, "POST", path)}, (401, 403)))
                tries.append(("forged session", {"X-IFP-Assertion": signer.make(audience, "POST", path),
                                                 "Authorization": "Bearer " + _forged_session(cell)}, (401, 403)))
            for what, headers, expected in tries:
                try:
                    r = http.post(url, json=body, headers=headers)
                    idle = r.status_code == 503 and code_of(r) in ("slot_idle", "slot_not_ready")  # before any credential
                    if (r.status_code not in expected and not idle) or not standard_error(r):
                        wrong.append(f"{target} {what}: {r.status_code} {code_of(r)}")
                except httpx.HTTPError as exc:
                    wrong.append(f"{target} {what}: no answer ({type(exc).__name__})")
            reached = net.probe(target, own_port)
            if reached in ("connected",):
                wrong.append(f"{target}:{own_port} ({own} itself) {reached}")
    report.check(case, not wrong, f"{len(targets)} supervisors called as {identity or 'a neighbour without a key'}: "
                 f"no session, forged session, {own}'s port {own_port}" + ("; " + "; ".join(wrong[:6]) if wrong else
                                                                           f": each refused, port {own_port} closed"))


def egress(report: Report, cell: str) -> None:
    target = (f"llm-egress-{cell}", 8000)
    wrong = []
    for line in (b"CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n",
                 b"GET http://example.org/ HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n",
                 b"CONNECT 1.1.1.1:443 HTTP/1.1\r\nHost: 1.1.1.1:443\r\n\r\n"):
        try:
            with socket.create_connection(target, timeout=10) as sock:
                sock.sendall(line)
                answer = sock.recv(4096).decode("latin-1")
            first = answer.split("\r\n", 1)[0]
            if " 403 " not in first + " " or "egress_host_not_allowed" not in answer:
                wrong.append(f"{line.split(b' ')[0].decode()} {line.split(b' ')[1].decode()}: {first!r}")
        except OSError as exc:
            wrong.append(f"no answer from llm-egress ({type(exc).__name__})")
    report.check("LLM-30 egress allows one host", not wrong,
                 f"from llm-gateway-{cell} through llm-egress-{cell}: CONNECT example.org:443, GET http://example.org/, "
                 "CONNECT 1.1.1.1:443" + ("; " + "; ".join(wrong) if wrong else ": each 403 egress_host_not_allowed"))


def portal_key(report: Report, cell: str) -> None:
    signer = AssertionSigner.from_env()
    wrong = []
    with _client() as http:
        for method, path in (("POST", "/v1/sessions"), ("GET", "/v1/contexts"), ("POST", "/v1/steward-sessions")):
            try:
                r = http.request(method, f"http://session-service-{cell}:8000{path}",
                                 headers={"X-IFP-Assertion": signer.make("session-service", method, path),
                                          "Content-Type": "application/json"},
                                 content=b"{}" if method == "POST" else None)
                if (r.status_code, code_of(r)) != (403, "caller_not_allowed"):
                    wrong.append(f"{method} {path}: {r.status_code} {code_of(r)}")
            except httpx.HTTPError as exc:
                wrong.append(f"{method} {path}: no answer ({type(exc).__name__})")
    report.check("PRT-17 the portal's credentials give no session", not wrong,
                 f"the portal's own assertion (key of portal) at session-service-{cell}, from a container on {cell}-control"
                 + ("; " + "; ".join(wrong) if wrong else ": 403 caller_not_allowed on every path"))


def door(report: Report) -> None:
    # api/edge.md 4 (which wins over the test plan's "404"): on 8080/8081 a GET of any other path is
    # the page itself (index.html, 200, for the React router); every other method is 404 or 405.
    # So a path "reaches a service" only if its answer is neither the page nor a refusal.
    wrong = []
    asked = 0
    with _client() as http:
        for port in (8080, 8081):
            page = http.get(f"http://localhost:{port}/", headers={"Host": f"localhost:{port}"}).content
            # (/healthz is the edge's own health path, api/edge.md 4; it is no service's)
            for path in ("/v1/risk/factor_exposure_changes", "/mcp/risk", "/openapi/risk.json", "/readyz",
                         "/v1/contexts", "/v1/turns", "/session/v1/system-sessions",
                         "/realms/ifp/protocol/openid-connect/token", "/v1/keys/envelope", "/v1/sparql"):
                asked += 1
                for method in ("GET", "POST", "PUT", "DELETE"):
                    try:
                        r = http.request(method, f"http://localhost:{port}{path}", headers={"Host": f"localhost:{port}"})
                        the_page = method == "GET" and r.status_code == 200 and r.content == page
                        if not the_page and r.status_code not in (404, 405):
                            wrong.append(f"{method} :{port}{path} {r.status_code}")
                    except httpx.HTTPError as exc:
                        wrong.append(f"{method} :{port}{path} no answer ({type(exc).__name__})")
    report.check("EDG-08 the front door has no path to a service", not wrong and bool(page),
                 f"{asked} service paths on 8080 and 8081, GET, POST, PUT, DELETE" + (
                     "; " + "; ".join(wrong[:6]) if wrong else ": GET is the page itself (api/edge.md 4 row 3), every "
                                                               "other method 404 or 405; no service answers"))
    wrong = []
    with _client() as http:
        for path in ("/admin/", "/admin/master/console/", "/realms/master/", "/realms/master/protocol/openid-connect/token",
                     "/admin/realms/ifp/users", "/metrics", "/health"):
            try:
                r = http.get(f"http://localhost:8082{path}", headers={"Host": "localhost:8082"})
                if r.status_code != 404:
                    wrong.append(f"{path} {r.status_code}")
            except httpx.HTTPError as exc:
                wrong.append(f"{path} no answer ({type(exc).__name__})")
    report.check("KCK-12 no admin console through the sign-in door", not wrong,
                 "the admin console, the master realm, the admin API, metrics and health on 8082"
                 + ("; " + "; ".join(wrong) if wrong else ": 404 each"))


def systems(report: Report, cell: str) -> None:
    port = 8090 if cell == "eu" else 8091
    secret = os.environ.get("SYSTEM_CLIENT_SECRET", "")
    client_id = os.environ.get("SYSTEM_CLIENT_ID", "sys-sample-dashboard")
    signer = AssertionSigner.from_env()
    with _client() as http:
        basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
        token = http.post(f"http://localhost:{port}/realms/ifp/protocol/openid-connect/token",
                          headers={"Authorization": "Basic " + basic},
                          data={"grant_type": "client_credentials", "scope": "openid"})
        if token.status_code != 200:
            report.check("S4 another identity's key gets no system session", False,
                         f"the sample system's Keycloak token was not issued: {token.status_code}")
            return
        r = http.post(f"http://localhost:{port}/session/v1/system-sessions", json={},
                      headers={"X-IFP-Assertion": signer.make("session-service", "POST", "/v1/system-sessions"),
                               "Authorization": "Bearer " + token.json()["access_token"]})
    holds = r.status_code == 403 and code_of(r) in ("system_key_mismatch", "caller_not_allowed") and standard_error(r)
    report.check("S4 another identity's key gets no system session", holds,
                 f"through api-door-{cell}: the sample system's Keycloak token with the assertion of {signer.identity}: "
                 f"{r.status_code} {code_of(r)}")


def edg07(report: Report) -> None:
    """From a container outside the project's networks (Docker's default bridge): the Docker host's
    addresses other than 127.0.0.1 (the default bridge's gateway and the gateway of every network of
    the project, given in HOST_ADDRESSES) must not answer on the five door ports."""
    addresses = [a for a in os.environ.get("HOST_ADDRESSES", "").split(",") if a]
    with open("/proc/net/route", encoding="ascii") as handle:
        for line in handle.read().splitlines()[1:]:
            fields = line.split()
            if fields[1] == "00000000":
                addresses.append(socket.inet_ntoa(bytes.fromhex(fields[2])[::-1]))
    pairs = [(a, p) for a in sorted(set(addresses)) for p in (8080, 8081, 8082, 8090, 8091)]
    results = net.many(lambda pair: net.connect(pair[0], pair[1], 2.0), pairs)
    open_ = [f"{a}:{p}" for (a, p), r in zip(pairs, results) if r == "connected"]
    report.check("EDG-07 the doors answer on 127.0.0.1 only", bool(pairs) and not open_,
                 f"from Docker's default bridge, {len(pairs)} pairs of the Docker host's other addresses and door ports"
                 + (f"; these answer: {', '.join(open_)}" if open_ else ": none answers"))
    # Docker Desktop's name for the host is a tunnel to the host's own loopback, so it reaches what
    # 127.0.0.1 publishes by construction of Docker Desktop. Reported, not judged.
    tunnel = [f"{p}:{net.probe('host.docker.internal', p, 2.0)}" for p in (8080, 8081, 8082, 8090, 8091)]
    report.info("host.docker.internal (Docker Desktop's tunnel to the host's loopback, not a host address): "
                + ", ".join(tunnel))


def main(argv: list[str]) -> int:
    check = argv[0]
    cell = os.environ.get("IFP_CELL", "eu")
    report = Report(f"barrier check {check} ({cell})")
    # The Ontop pool (until branch 54) shrinks with each switch (topology.md 9.2): check.sh passes
    # registry-api's REGISTRY_SLOT_COUNT as ONTOP_SLOT_COUNT (10 before any switch).
    slots = [f"ontop-slot-{n:02d}-{cell}" for n in range(1, int(os.environ.get("ONTOP_SLOT_COUNT", "10")) + 1)]
    if check == "ont":
        supervisors(report, cell, slots, "query-api", f"ONT-19 slot supervisors refuse without a matching session ({cell})")
    elif check == "ont-steward":
        # check.sh passes steward-query's STEWARD_ENGINE: neo4j from branch 53 (the four steward
        # instances, POST /v1/cypher), ontop before (the two Ontop steward endpoints).
        if os.environ.get("STEWARD_ENGINE", "ontop") == "neo4j":
            supervisors(report, cell, [f"neo4j-steward-{x}-{cell}" for x in ("a", "b", "allwalls-a", "allwalls-b")],
                        "steward-query", f"ONT-19 (Neo4j form) steward instances refuse without a matching session ({cell})",
                        path="/v1/cypher", body=CYPHER, own_port=7687, own="Neo4j")
        else:
            supervisors(report, cell, [f"ontop-steward-{cell}", f"ontop-steward-allwalls-{cell}"], "steward-query",
                        f"ONT-19 steward supervisors refuse without a matching session ({cell})")
    elif check == "slot":
        supervisors(report, cell, [slots[0]], None, f"ONT-19 another slot is refused ({cell})")
    elif check == "egress":
        egress(report, cell)
    elif check == "portal":
        portal_key(report, cell)
    elif check == "door":
        door(report)
    elif check == "systems":
        systems(report, cell)
    elif check == "edg07":
        edg07(report)
    else:
        sys.stderr.write(f"unknown check {check}\n")
        return 2
    return report.finish()
