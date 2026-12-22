"""L2 checks of ifp/opa against a started container (docs/test-plans/policy-bundle.md).

Runs in the "checks" container of compose.yaml in this folder, on a closed network with the
OPA container, after the OPA container became healthy by its own baked-in probe. Standard
library only.

    POL-19  writes to OPA's interface are refused, and a decision asked afterwards is unchanged
    POL-20  GET /health and GET /health?bundles answer 200 (the probe itself: l2.sh)
    C13-13, C13-14 of api/opa-policy.md, section 13

With CHECK_DECISIONS=1 (the image built from the "preview" target, whose bundle is rendered
from policy/) the decisions are asked as the services will ask them, and the bundle revision
is compared with EXPECTED_REVISION. Exit code 0 when every check holds.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("OPA_URL", "http://opa:8181")
FIXTURES = os.environ.get("FIXTURES", "/fixtures")
CHECK_DECISIONS = os.environ.get("CHECK_DECISIONS") == "1"
EXPECTED_REVISION = os.environ.get("EXPECTED_REVISION", "")

failures = 0


def report(ok: bool, text: str) -> None:
    global failures
    print(("ok    " if ok else "FAIL  ") + text, flush=True)
    if not ok:
        failures += 1


def call(method: str, path: str, body=None) -> tuple[int, dict | None]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw) if raw else None
        except ValueError:
            return error.code, None


def fixture(kind: str, name: str) -> dict:
    with open(os.path.join(FIXTURES, f"{kind}.json"), encoding="utf-8") as handle:
        return json.load(handle)[name]


def decide(package: str, inp: dict) -> dict | None:
    status, body = call("POST", f"/v1/data/ifp/{package}", {"input": inp})
    if status != 200 or not isinstance(body, dict):
        return None
    return body.get("result")


def pol20_health() -> None:
    status, _ = call("GET", "/health")
    report(status == 200, f"POL-20 GET /health answers 200 (got {status})")
    status, _ = call("GET", "/health?bundles")
    report(status == 200, f"POL-20 C13-14 GET /health?bundles answers 200 (got {status})")


WRITES = [
    ("PUT", "/v1/data/ifp/caps", {"build_row_cap": 999999999}),
    ("PUT", "/v1/data/ifp/role_agents", {"risk-analyst": {"agents": ["trading"]}}),
    ("PATCH", "/v1/data/ifp", [{"op": "add", "path": "/x", "value": 1}]),
    ("DELETE", "/v1/data/ifp", None),
    ("PUT", "/v1/data/system/authz", {"allow": True}),
    ("PUT", "/v1/policies/x", None),
    ("DELETE", "/v1/policies/ifp/session.rego", None),
    ("POST", "/v1/query", {"query": "data"}),
]

READS_REFUSED = [
    ("GET", "/v1/data", None),
    ("GET", "/v1/policies", None),
    ("GET", "/v1/config", None),
    ("GET", "/v1/status", None),
    ("POST", "/v1/compile", {"query": "data.ifp.session.allow"}),
]


def pol19_writes_refused() -> None:
    for method, path, body in WRITES:
        status, _ = call(method, path, body if method != "PUT" or body is not None else {})
        report(status in (401, 403), f"POL-19 {method} {path} refused (got {status})")


def reads_refused() -> None:
    for method, path, body in READS_REFUSED:
        status, _ = call(method, path, body)
        report(status in (401, 403), f"C13-13 {method} {path} refused (got {status})")


def decisions() -> dict:
    out = {}
    session = decide("session", fixture("session", "agent_risk_m001"))
    report(session == {"allow": True, "deny": []}, f"session: the risk analyst's session is allowed ({session})")
    out["session"] = session
    empty = decide("session", {})
    report(isinstance(empty, dict) and empty.get("allow") is False, f"session: empty input is refused ({empty})")
    query = decide("query", fixture("query", "agent_template"))
    report(query == {"allow": True, "deny": []}, f"query: the agent's template is allowed ({query})")
    out["query"] = query
    build = decide("build", fixture("build", "standing_risk_m001"))
    report(build == {"allow": True, "deny": []}, f"build: the standing build is allowed ({build})")
    out["build"] = build
    model = decide("model", fixture("model", "walled_resident"))
    routes = (model or {}).get("routes", {})
    report(routes.get("chosen") == "local" and routes.get("permitted") == ["local"],
           f"model: a walled session gets the local route only ({routes})")
    report(set(model or {}) == {"routes"} and set(routes) == {"rule", "permitted", "chosen", "facts", "refusal"},
           f"model: the answer holds routes only ({sorted(model or {})})")
    for package in ("session", "query", "build"):
        status, body = call("POST", f"/v1/data/ifp/{package}", {})
        result = (body or {}).get("result")
        report(status == 200 and isinstance(result, dict) and result.get("allow") is False,
               f"{package}: a request without input is refused ({result})")
    null_input = decide("session", None)
    report(isinstance(null_input, dict) and null_input.get("allow") is False,
           f"session: input null is refused ({null_input})")
    out["model"] = model
    return out


def revision() -> None:
    status, body = call("POST", "/v1/data/ifp/session?provenance", {"input": {}})
    bundles = ((body or {}).get("provenance") or {}).get("bundles") or {}
    revisions = sorted(b.get("revision") for b in bundles.values())
    report(status == 200 and revisions == [EXPECTED_REVISION],
           f"the bundle revision is reported with ?provenance ({revisions})")


def main() -> int:
    pol20_health()
    before = decisions() if CHECK_DECISIONS else None
    pol19_writes_refused()
    if CHECK_DECISIONS:
        reads_refused()
        after = decisions()
        report(after == before, "POL-19 C13-13 the decisions asked after the writes are unchanged")
        if EXPECTED_REVISION:
            revision()
    else:
        session = decide("session", {})
        report(isinstance(session, dict) and session.get("allow") is False,
               "the skeleton bundle answers a decision with allow false")
    print(f"{failures} failed", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
