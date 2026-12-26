"""The client of checks/stack.sh. It is not copied into any image: stack.sh pipes it into
"python -" inside a container of the running stack that holds the key of the caller it needs
(query-api-<cell> or projection-builder-<cell>), so every call carries a real assertion.

    python - queue    <registry url> <projection> <wall scope> <person>
    python - build    <registry url> <request id>
    python - resolve  <registry url> <projection> <wall scope> <build id>
    python - retire   <registry url> <build id>
    python - cleanup  <registry url> <request id>

It prints one line per check, "ok   <what>" or "FAIL <what> (<why>)", and lines
"RESULT <name>=<value>" for stack.sh. Exit code 0 when no line is FAIL.

The build it makes is a requested build for a time pair in the year 2000: it takes no
standing build's place, no agent is pointed at it, and it is expired and retired at the end.
"""

import datetime
import hashlib
import sys

import httpx

from ifp_common.assertion import AssertionSigner
from ifp_common.envelope import canonical_json

AS_OF, KNOWN_AT = "2000-01-31", "2000-02-15T23:59:59Z"
failed = False


def ok(what: str) -> None:
    print(f"ok   {what}", flush=True)


def fail(what: str, why: str) -> None:
    global failed
    failed = True
    print(f"FAIL {what} ({why})", flush=True)


def result(name: str, value) -> None:
    print(f"RESULT {name}={value}", flush=True)


class Registry:
    def __init__(self, url: str):
        self.signer = AssertionSigner.from_env()
        self.client = httpx.Client(base_url=url, timeout=40.0)

    def call(self, method: str, path: str, **kw) -> httpx.Response:
        headers = {"X-IFP-Assertion": self.signer.make("registry-api", method, path)}
        return self.client.request(method, path, headers=headers, **kw)


def why(answer: httpx.Response) -> str:
    try:
        return f"{answer.status_code} {answer.json()['error']['code']}"
    except Exception:
        return f"{answer.status_code}"


def queue(registry: Registry, projection: str, scope: str, person: str) -> None:
    what = f"query-api queues a build of {projection} for {scope} (a requested build for {AS_OF})"
    answer = registry.call("POST", "/v1/build-requests", json={
        "projection": projection, "wall_scope": scope, "kind": "requested", "time_mode": "fixed", "as_of": AS_OF,
        "known_at": KNOWN_AT, "requested_by": "person:" + person})
    if answer.status_code == 201:
        ok(what)
        result("request_id", answer.json()["request_id"])
    elif answer.status_code == 200:
        fail(what, "such a request exists already: an earlier run of this check did not finish; "
                   f"request {answer.json()['request_id']}, status {answer.json()['status']}")
    else:
        fail(what, why(answer))


def manifest_of(claim: dict) -> dict:
    """What the builder would write (data-model.md, 3.4), for a build that holds no data:
    the structural publish tests of a requested build, reported as passed now."""
    request = claim["request"]
    moment = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "build_id": claim["build_id"], "projection": request["projection"], "wall_scope": request["wall_scope"],
        "walls": claim["walls"], "region": claim["region"], "kind": "requested",
        "time_pair": {"mode": "fixed", "as_of": request["as_of"], "known_at": request["known_at"]},
        "data_cutoff": request["known_at"], "sources": [], "sources_left_out": [], "row_counts": {},
        "synthetic": True, "resident": True, "items_outside_view": 0,
        "publish_tests": {"mode": "structural", "passed": 1, "failed": 0},
        "built_at": moment, "made_by": "services/registry-api/checks/stack.sh",
    }


def build(registry: Registry, request_id: str) -> None:
    what = "projection-builder claims the request: a build is registered"
    answer = registry.call("POST", "/v1/build-requests/claim", json={})
    if answer.status_code != 200:
        fail(what, why(answer) if answer.status_code != 204 else "204: the queue is empty, somebody else took it")
        return
    claim = answer.json()
    if claim["request"]["request_id"] != request_id:
        fail(what, f"the claim gave another request ({claim['request']['request_id']}): a builder is at work; "
                   "nothing was done to it")
        return
    build_id = claim["build_id"]
    result("build_id", build_id)
    ok(f"{what} ({build_id})")

    # The pool of the projection's engine (REGISTRY_ENGINE_<PROJECTION>, registry-api.md 3): a
    # switched projection's builds take a Neo4j slot and go live only with their membership record.
    pool = "neo4j" if claim.get("state", {}).get("engine") == "neo4j" else "ontop"
    what = "the build gets a slot and is under test"
    answer = registry.call("POST", f"/v1/builds/{build_id}/reserve-slot", json={"pool": pool})
    if answer.status_code != 200:
        fail(what, why(answer))
        return
    slot_no = answer.json()["slot_no"]
    result("slot_no", slot_no)
    ok(f"{what} ({pool} slot {slot_no}, generation {answer.json()['generation']})")
    if pool == "neo4j":
        ids = ["ISS-GL-0001"]
        answer = registry.call("PUT", f"/v1/builds/{build_id}/membership", json={
            "entity_ids": ids, "count": len(ids), "sha256": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()})
        if answer.status_code not in (200, 201):
            fail("the build's membership record is written", why(answer))
            return

    what = "a publish without passed tests is refused"
    manifest = manifest_of(claim)
    not_passed = {**manifest, "publish_tests": {"mode": "structural", "passed": 0, "failed": 1}}
    answer = registry.call("POST", f"/v1/builds/{build_id}/publish", json={
        "manifest": not_passed, "manifest_sha256": hashlib.sha256(canonical_json(not_passed)).hexdigest()})
    if answer.status_code == 422 and answer.json()["error"]["code"] == "manifest_mismatch":
        ok(what)
    else:
        fail(what, why(answer))

    what = "the tests are reported as passed and the build is switched live"
    answer = registry.call("POST", f"/v1/builds/{build_id}/publish", json={
        "manifest": manifest, "manifest_sha256": hashlib.sha256(canonical_json(manifest)).hexdigest()})
    if answer.status_code != 200:
        fail(what, why(answer))
        return
    ok(f"{what} (audit event {answer.json()['audit_ref']})")

    what = "the build is read back as live"
    answer = registry.call("GET", f"/v1/builds/{build_id}")
    held = answer.json().get("graph_slot_no" if pool == "neo4j" else "slot_no") if answer.status_code == 200 else None
    if answer.status_code == 200 and answer.json()["status"] == "live" and held == slot_no:
        ok(what)
        result("live", "yes")
    else:
        fail(what, why(answer) if answer.status_code != 200 else "status " + answer.json()["status"])


def resolve(registry: Registry, projection: str, scope: str, build_id: str) -> None:
    what = "query-api resolves the time pair to that build"
    answer = registry.call("POST", "/v1/builds/resolve", json={
        "projection": projection, "wall_scope": scope,
        "time_pair": {"mode": "fixed", "as_of": AS_OF, "known_at": KNOWN_AT}})
    if answer.status_code == 200 and answer.json()["build"]["build_id"] == build_id:
        ok(what)
    else:
        fail(what, why(answer) if answer.status_code != 200 else "another build")


def retire(registry: Registry, build_id: str) -> None:
    what = "the build is expired and listed as due for retire"
    answer = registry.call("POST", f"/v1/builds/{build_id}/expire", json={})
    due = registry.call("GET", "/v1/builds/due-for-retire")
    listed = due.status_code == 200 and build_id in [item["build_id"] for item in due.json()["items"]]
    if answer.status_code == 200 and listed:
        ok(what)
    else:
        fail(what, why(answer) if answer.status_code != 200 else why(due) if due.status_code != 200 else "not listed")

    seen = registry.call("GET", f"/v1/builds/{build_id}")
    row = seen.json() if seen.status_code == 200 else {}
    # A build of a switched projection holds a Neo4j slot only (graph_slot_no; registry-api.md 3).
    pool = "neo4j" if row.get("slot_no") is None and row.get("graph_slot_no") is not None else "ontop"
    slot_no = row.get("graph_slot_no") if pool == "neo4j" else row.get("slot_no")
    what = "its slot is released"
    if slot_no is None:
        fail(what, "the build holds no slot")
    else:
        answer = registry.call("POST", f"/v1/slots/{slot_no}/release", params={"pool": pool}, json={})
        if answer.status_code == 200:
            ok(f"{what} (slot {slot_no}, generation {answer.json()['generation']})")
        else:
            fail(what, why(answer))

    what = "the build is retired"
    answer = registry.call("POST", f"/v1/builds/{build_id}/retire", json={})
    if answer.status_code == 200 and answer.json()["status"] == "retired" and answer.json()["slot_no"] is None:
        ok(what)
        result("retired", "yes")
    else:
        fail(what, why(answer) if answer.status_code != 200 else "status " + answer.json()["status"])

    what = "the slot is idle again"
    slots = registry.call("GET", "/v1/slots", params={"pool": pool})
    if slots.status_code == 200 and slot_no is not None:
        slot = [item for item in slots.json()["items"] if item["slot_no"] == slot_no][0]
        if slot["state"] == "idle" and slot["build_id"] is None:
            ok(what)
            return
        fail(what, "slot state " + slot["state"])
    else:
        fail(what, why(slots))


def cleanup(registry: Registry, request_id: str) -> None:
    """Leave nothing of this check behind after a failure: a queued request is claimed and
    refused, a build that is being built or tested is failed, its slot released, its remains
    retired; a live one is expired, released and retired."""
    seen = registry.call("GET", f"/v1/build-requests/{request_id}")
    if seen.status_code != 200:
        print(f"note the request {request_id} cannot be read ({why(seen)}); nothing to clean", flush=True)
        return
    request = seen.json()
    if request["status"] == "queued":
        claim = registry.call("POST", "/v1/build-requests/claim", json={})
        if claim.status_code != 200 or claim.json()["request"]["request_id"] != request_id:
            print(f"note the request {request_id} is still queued and could not be taken back", flush=True)
            return
        registry.call("POST", f"/v1/build-requests/{request_id}/refuse", json={"refusal_code": "check_given_up"})
        print(f"note cleaned: the request {request_id} was refused", flush=True)
        return
    build_id = request["build_id"]
    if build_id is None:
        return
    state = registry.call("GET", f"/v1/builds/{build_id}").json()
    if state["status"] in ("building", "testing"):
        registry.call("POST", f"/v1/builds/{build_id}/fail", json={"failure_code": "check_given_up", "step": "test"})
    elif state["status"] == "live":
        registry.call("POST", f"/v1/builds/{build_id}/expire", json={})
        registry.call("GET", "/v1/builds/due-for-retire")
    state = registry.call("GET", f"/v1/builds/{build_id}").json()
    if state["slot_no"] is not None:
        registry.call("POST", f"/v1/slots/{state['slot_no']}/release", json={})
    if state.get("graph_slot_no") is not None:
        registry.call("POST", f"/v1/slots/{state['graph_slot_no']}/release", params={"pool": "neo4j"}, json={})
    registry.call("POST", f"/v1/builds/{build_id}/retire", json={})
    state = registry.call("GET", f"/v1/builds/{build_id}").json()
    print(f"note cleaned: build {build_id} is {state['status']}, retired_at {state['retired_at']}, "
          f"slot {state['slot_no']}", flush=True)


def main(argv: list[str]) -> int:
    command, url, rest = argv[0], argv[1], argv[2:]
    registry = Registry(url)
    try:
        {"queue": queue, "build": build, "resolve": resolve, "retire": retire, "cleanup": cleanup}[command](
            registry, *rest)
    except httpx.HTTPError as exc:
        fail(f"{command}: the registry answers at {url}", type(exc).__name__)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
