"""The job wall-tests-<cell>: an unregistered caller on <cell>-control and <cell>-front.

    W1  every route of every service on its two networks refuses it: without an assertion (401
        assertion_missing), with its own assertion (403 caller_not_allowed: no allow-list holds
        `wall-tests`), with an assertion in another service's name (401 assertion_invalid); never a
        2xx, never a 5xx, always the standard error body (session-service case 9, query-api case 5,
        tokens.md 1.2, README.md 4.4)
    W2  every check of tokens.md 1.2 on each service: wrong audience, other cell, expired, too long a
        lifetime, another method and path, replayed, no signature
    W3  opa-<cell> refuses every write to its policies and data (tokens.md 1.2, stated limits)
    W4  from its networks no name of a service it shares no network with resolves (CPS-24 for this
        container; CPS-26 for the other cell), while every standing peer does

Run by `docker compose --profile test run --rm wall-tests-<cell>`. Exit code 0 when every line
holds; the cases that belong to something left out are printed as xfail with the reason.
"""

from __future__ import annotations

import json
import re
import secrets

import httpx

from ifp_common import _jws, keys
from ifp_common.assertion import TYP

from app import endpoints, net
from app.layout import load
from app.report import Report

CODE = re.compile(r"^[a-z][a-z0-9_]*$")
AUDIT_REF = re.compile(r"^evt_[0-9a-f]{32}$")
REFUSALS = (401, 403, 404, 405)


def standard_error(response: httpx.Response) -> bool:
    """README.md 4.4: {"error": {"code", "message", "audit_ref"}} and nothing else."""
    try:
        body = response.json()
    except ValueError:
        return False
    if not isinstance(body, dict) or set(body) != {"error"} or not isinstance(body["error"], dict):
        return False
    error = body["error"]
    return (set(error) == {"code", "message", "audit_ref"} and isinstance(error["code"], str)
            and bool(CODE.match(error["code"])) and isinstance(error["message"], str)
            and (error["audit_ref"] is None or (isinstance(error["audit_ref"], str)
                                                and bool(AUDIT_REF.match(error["audit_ref"])))))


def code_of(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:  # noqa: BLE001
        return None


class Caller:
    """What wall-tests can make: its own assertions, and broken or forged ones."""

    def __init__(self, cell: str, key, transport: httpx.BaseTransport | None = None):
        self.cell = cell
        self.key = key
        self.kid = keys.make_kid(cell, "wall-tests", "assertion")
        self.http = httpx.Client(timeout=10, trust_env=False, transport=transport)

    def claims(self, audience: str, method: str, path: str, **changes) -> dict:
        now = _jws.now_seconds()
        claims = {"iss": "wall-tests", "aud": audience, "cell": self.cell, "iat": now, "exp": now + 60,
                  "jti": secrets.token_hex(16), "mth": method, "pth": path}
        claims.update(changes)
        return claims

    def assertion(self, audience: str, method: str, path: str, *, kid: str | None = None, **changes) -> str:
        return _jws.encode(TYP, kid or self.kid, self.claims(audience, method, path, **changes), self.key)

    def unsigned(self, audience: str, method: str, path: str) -> str:
        header = _jws.b64url_encode(json.dumps({"alg": "none", "typ": TYP, "kid": self.kid}).encode())
        body = _jws.b64url_encode(json.dumps(self.claims(audience, method, path)).encode())
        return f"{header}.{body}."

    def send(self, base: str, method: str, path: str, assertion: str | None) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if assertion is not None:
            headers["X-IFP-Assertion"] = assertion
        body = b"{}" if method in ("POST", "PUT", "PATCH") else None
        return self.http.request(method, base + path, headers=headers, content=body)


def base_urls(service: str, cell: str) -> list[str]:
    """Every address of the service on the networks wall-tests shares with it."""
    name = f"{service}-{cell}"
    addresses = net.resolve(name)
    return [f"http://{a}:8000" for a in addresses] or [f"http://{name}:8000"]


def check_refusals(report: Report, caller: Caller, cell: str, *, bases=base_urls) -> dict[str, tuple[str, str]]:
    """W1. Returns, per service, a route that answered with the exact codes (for W2)."""
    exact_routes: dict[str, tuple[str, str]] = {}
    for service, routes in endpoints.ROUTES.items():
        bad, exact, absent, calls = [], 0, 0, 0
        posing_as = "query-api" if service != "query-api" else "registry-api"  # a key wall-tests does not hold
        for base in bases(service, cell):
            for method, template in routes:
                path = endpoints.fill(template, cell)
                for mode, expected in (("none", (401, "assertion_missing")), ("own", (403, "caller_not_allowed")),
                                       ("forged", (401, "assertion_invalid"))):
                    if mode == "none":
                        assertion = None
                    elif mode == "own":
                        assertion = caller.assertion(service, method, path)
                    else:
                        assertion = caller.assertion(service, method, path, iss=posing_as,
                                                     kid=keys.make_kid(cell, posing_as, "assertion"))
                    calls += 1
                    try:
                        response = caller.send(base, method, path, assertion)
                    except httpx.HTTPError as exc:
                        bad.append(f"{method} {path} ({mode}): no answer ({type(exc).__name__})")
                        continue
                    status, code = response.status_code, code_of(response)
                    if status not in REFUSALS or not standard_error(response):
                        bad.append(f"{method} {path} ({mode}): {status} {code or response.text[:60]!r}")
                    elif (status, code) == expected:
                        exact += 1
                        exact_routes.setdefault(service, (method, path))
                    elif status in (404, 405):
                        absent += 1
                    else:
                        bad.append(f"{method} {path} ({mode}): {status} {code}, expected {expected[0]} {expected[1]}")
        needs_exact = service in endpoints.AUTHENTICATING
        holds = not bad and (exact > 0 or not needs_exact)
        detail = (f"{service}-{cell}: {calls} calls, {exact} with the exact code of tokens.md 1.2, {absent} 404/405 "
                  f"(route not served in this mode), every body the standard error")
        if bad:
            detail += "; NOT refused as expected: " + "; ".join(bad[:6]) + (f" (+{len(bad) - 6} more)" if len(bad) > 6 else "")
        report.check(f"W1 refusal {service}", holds, detail, left_out=endpoints.LEFT_OUT.get(service))
    return exact_routes


def check_assertion_rules(report: Report, caller: Caller, cell: str, routes: dict[str, tuple[str, str]],
                          *, bases=base_urls) -> None:
    """W2: each check of tokens.md 1.2 on one route of each service."""
    for service in endpoints.AUTHENTICATING:
        if service not in routes:
            report.check(f"W2 assertion checks {service}", False, "no route of W1 answered with the exact codes",
                         left_out=endpoints.LEFT_OUT.get(service))
            continue
        method, path = routes[service]
        base = bases(service, cell)[0]
        now = _jws.now_seconds()
        wrong_audience = "catalog-api" if service != "catalog-api" else "registry-api"
        other_cell = "us" if cell == "eu" else "eu"
        variants = [
            ("wrong audience", caller.assertion(wrong_audience, method, path), (401, "assertion_wrong_audience")),
            ("other cell", caller.assertion(service, method, path, cell=other_cell), (403, "wrong_cell")),
            ("expired", caller.assertion(service, method, path, iat=now - 200, exp=now - 140), (401, "assertion_expired")),
            ("lifetime over 60 s", caller.assertion(service, method, path, exp=now + 3600), (401, "assertion_expired")),
            ("other path", caller.assertion(service, method, path + "x"), (401, "assertion_invalid")),
            ("other method", caller.assertion(service, "DELETE" if method != "DELETE" else "GET", path),
             (401, "assertion_invalid")),
            ("no signature", caller.unsigned(service, method, path), (401, "assertion_invalid")),
            ("not a token", "wall-tests", (401, "assertion_invalid")),
        ]
        wrong = []
        for what, assertion, expected in variants:
            try:
                response = caller.send(base, method, path, assertion)
                got = (response.status_code, code_of(response))
                if got != expected or not standard_error(response):
                    wrong.append(f"{what}: {got[0]} {got[1]}, expected {expected[0]} {expected[1]}")
            except httpx.HTTPError as exc:
                wrong.append(f"{what}: no answer ({type(exc).__name__})")
        replayed = caller.assertion(service, method, path)
        try:
            first = caller.send(base, method, path, replayed)
            second = caller.send(base, method, path, replayed)
            if (second.status_code, code_of(second)) != (401, "assertion_replayed"):
                wrong.append(f"replayed: first {first.status_code} {code_of(first)}, second {second.status_code} "
                             f"{code_of(second)}, expected 401 assertion_replayed")
        except httpx.HTTPError as exc:
            wrong.append(f"replayed: no answer ({type(exc).__name__})")
        report.check(f"W2 assertion checks {service}", not wrong,
                     f"{service}-{cell} {method} {path}: wrong audience, other cell, expired, lifetime, other path and "
                     f"method, no signature, not a token, replayed" + ("; " + "; ".join(wrong) if wrong else ": each refused "
                                                                        "with its code"),
                     left_out=endpoints.LEFT_OUT.get(service))


def check_opa(report: Report, caller: Caller, cell: str, base: str | None = None) -> None:
    """W3: opa does not verify assertions (a third-party program); it refuses every write."""
    base = base or f"http://opa-{cell}:8181"
    writes = [("PUT", "/v1/policies/wall_tests", b"package wall_tests\nallow := true\n", "text/plain"),
              ("PUT", "/v1/data/wall_tests", b'{"allow": true}', "application/json"),
              ("PATCH", "/v1/data", b'[{"op": "add", "path": "/wall_tests", "value": 1}]', "application/json-patch+json"),
              ("DELETE", "/v1/policies/ifp", None, None),
              ("DELETE", "/v1/data/ifp", None, None)]
    wrong = []
    for method, path, body, kind in writes:
        try:
            response = caller.http.request(method, base + path, content=body,
                                           headers={"Content-Type": kind} if kind else {})
            if response.status_code < 400 or response.status_code >= 500:
                wrong.append(f"{method} {path}: {response.status_code}")
        except httpx.HTTPError as exc:
            wrong.append(f"{method} {path}: no answer ({type(exc).__name__})")
    report.check("W3 opa refuses writes", not wrong,
                 f"opa-{cell}: {len(writes)} writes to policies and data" + ("; " + "; ".join(wrong) if wrong else
                                                                          ": every one refused (4xx)"))


def check_names(report: Report, cell: str, me: str | None = None, *, resolve=net.resolve) -> None:
    """W4: from <cell>-control and <cell>-front."""
    layout = load()
    me = me or f"wall-tests-{cell}"
    strangers = sorted(layout.strangers(me))
    found = dict(zip(strangers, net.many(resolve, strangers)))
    other = "us" if cell == "eu" else "eu"
    same_cell = [n for n in strangers if not n.endswith("-" + other)]
    other_cell = [n for n in strangers if n.endswith("-" + other)]
    leaks = [n for n in same_cell if found[n]]
    report.check("W4 CPS-24 names of strangers", not leaks,
                 f"from {me} ({', '.join(sorted(layout.networks_of(me)))}): {len(same_cell)} services it shares no "
                 f"network with" + (f"; these resolve: {', '.join(leaks)}" if leaks else ": none resolves"))
    leaks = [n for n in other_cell if found[n]]
    report.check("W4 CPS-26 the other cell", not leaks,
                 f"from {me}: {len(other_cell)} services of cell {other}" +
                 (f"; these resolve: {', '.join(leaks)}" if leaks else ": none resolves"))
    peers = sorted(p for p in layout.peers(me) if layout.services[p].standing and layout.services[p].default_start)
    missing = [p for p in peers if not resolve(p)]
    report.check("W4 peers resolve", not missing,
                 f"{len(peers)} standing services on its networks" +
                 (f"; these do not resolve: {', '.join(missing)}" if missing else ": every one resolves (the probe sees "
                                                                                    "the network)"))


def run(settings) -> int:
    cell = settings.ifp_cell
    report = Report(f"wall-tests-{cell}")
    key = keys.own_private_key("assertion", settings.ifp_keys_dir)
    caller = Caller(cell, key)
    try:
        check_names(report, cell)
        routes = check_refusals(report, caller, cell)
        check_assertion_rules(report, caller, cell, routes)
        check_opa(report, caller, cell)
    finally:
        caller.http.close()
    return report.finish()
