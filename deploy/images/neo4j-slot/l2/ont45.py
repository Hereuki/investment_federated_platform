"""ONT-45 at L2: the slot session audience after the rename (tokens.md 3.2; api/neo4j-supervisor.md 2).

run.sh restarts the freed slot (its supervisor starts again, so its window opens again) and runs
this file in the "test" service right after /readyz answers. On an idle slot the audience check
comes before the "serves a build" check, so an accepted token is answered 503 slot_idle and a
refused one 403 session_wrong_audience; nothing reaches Neo4j either way.

    accepted:  graph-slot (agent, build_test); ontop-slot in a 600 s token issued now
               (exp <= the supervisor's start + 900 s)
    refused:   ontop-slot in a 900 s build_test token issued now, after the start
               (exp > start + 900 s); a token with neither name
"""

from __future__ import annotations

import sys
import time

import httpx

sys.path.insert(0, "/opt/ifp/l2")
import l2lib  # noqa: E402
from l2lib import BUILD_A, SLOT_HOST  # noqa: E402

BASE = f"http://{SLOT_HOST}:8000"
CRED = l2lib.Credentials("/keys")
OLD = ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"]


def wait_readyz(seconds: int = 120) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if httpx.get(BASE + "/readyz", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("ONT-45: the restarted slot did not answer /readyz")


def ask(token: str, caller: str) -> tuple[int, str | None]:
    template = "_platform/publish_counts" if caller == "projection-builder" else "risk/l2_count"
    response = httpx.post(BASE + "/v1/run", json={"template_id": template, "parameters": {}, "build_id": BUILD_A},
                          headers={"X-IFP-Assertion": CRED.assertion(caller),
                                   "Authorization": "Bearer " + token}, timeout=30)
    try:
        return response.status_code, response.json()["error"]["code"]
    except (KeyError, ValueError, TypeError):
        return response.status_code, None


def main() -> int:
    wait_readyz()
    time.sleep(2)                    # now is after the supervisor's own start
    now = int(time.time())
    cases = [
        ("graph-slot, agent", CRED.session(), "query-api", (503, "slot_idle")),
        ("graph-slot, build_test", CRED.session(kind="build_test", aud=["graph-slot"], iat=now, nbf=now, exp=now + 900),
         "projection-builder", (503, "slot_idle")),
        ("ontop-slot, a 600 s agent token issued now (within the window)",
         CRED.session(aud=OLD, iat=now, nbf=now, exp=now + 600), "query-api", (503, "slot_idle")),
        ("ontop-slot, a 900 s build_test token issued after the start (past the window)",
         CRED.session(kind="build_test", aud=["ontop-slot"], iat=now, nbf=now, exp=now + 900),
         "projection-builder", (403, "session_wrong_audience")),
        ("neither name", CRED.session(aud=["query-api", "llm-gateway"]), "query-api", (403, "session_wrong_audience")),
    ]
    failed = 0
    for name, token, caller, want in cases:
        got = ask(token, caller)
        verdict = "ok" if got == want else "FAILED"
        failed += got != want
        print(f"ONT-45 {verdict}: {name}: {got[0]} {got[1]} (want {want[0]} {want[1]})", flush=True)
    print(f"ONT-45: {'passed' if failed == 0 else 'FAILED'}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
