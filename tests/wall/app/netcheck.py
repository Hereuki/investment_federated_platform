"""The network barriers, seen from inside every container of the running platform.

Three steps, driven by tests/wall/check.sh (the host has Docker, no Python):

1. plan  (no network)  reads the containers of the project (one JSON line each, from docker
         inspect) and writes one probe plan per container: the names it must not resolve (every
         service it shares no network with, by the Compose files rendered from the topology, plus
         the targets of the named cases), the standing peers it must resolve, every address of
         every running container it shares no network with, and whether it may reach the internet.
2. probe (in the container's own network view: docker run --network container:<it>, or for a job
         that has ended a twin attached to the same networks) runs one plan and writes the results.
3. judge (no network)  reads all results and prints one line per case: N0 networks as designed,
         CPS-24 by name and by address, CPS-25, CPS-26, peers, and every named case of app/cases.py.

A container that shares a network namespace sees exactly what the container sees: the same
interfaces, routes and the same embedded DNS.
"""

from __future__ import annotations

import base64
import json
import sys

from app import cases, net
from app.layout import INTERNET_ALLOWED, load
from app.report import Report

INTERNET = [("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)]


def port_of(service: str) -> int:
    if service.endswith("-db") or "-db-" in service:
        return 5432
    if service in ("keycloak", "edge"):
        return 8080
    if service.startswith("opa-"):
        return 8181
    if service.startswith("kafka-"):
        return 9092
    if service == "api-door-eu":
        return 8090
    if service == "api-door-us":
        return 8091
    return 8000


def read_inventory(lines, project: str) -> list[dict]:
    out = []
    prefix = project + "_"
    for line in lines:
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        labels = item.get("labels") or {}
        service = labels.get("com.docker.compose.service")
        if not service or labels.get("com.docker.compose.project") != project:
            continue
        networks = {}
        for full, spec in (item.get("networks") or {}).items():
            name = full[len(prefix):] if full.startswith(prefix) else full
            networks[name] = {"full": full, "ip": (spec or {}).get("IPAddress") or ""}
        out.append({"container": item["name"].lstrip("/"), "service": service, "running": bool(item.get("running")),
                    "kind": labels.get("ifp.kind"), "networks": networks})
    return out


def plan(inventory: list[dict]) -> list[dict]:
    layout = load()
    known = set(layout.services)
    named = cases.expand(known)
    running = [c for c in inventory if c["running"]]
    plans = []
    for item in inventory:
        service = item["service"]
        if service not in layout.services:
            continue
        actual = set(item["networks"]) - {"none", "host", "bridge"}
        if not actual:
            continue  # network_mode none (image builders) or another container's namespace
        if not item["running"] and item["kind"] != "job":
            continue
        deny = set(layout.strangers(service))
        for _, _, sources, targets, _ in named:
            if service in sources:
                deny |= {t for t in targets if t != "internet"}
        deny.discard(service)
        allow = sorted({c["service"] for c in running if c["service"] != service and c["kind"] == "service"
                        and actual & set(c["networks"])})
        addresses = []
        for other in running:
            if other["container"] == item["container"] or actual & set(other["networks"]):
                continue
            for spec in other["networks"].values():
                if spec["ip"]:
                    addresses.append([spec["ip"], port_of(other["service"]), other["service"]])
        plans.append({
            "container": item["container"], "service": service, "how": "netns" if item["running"] else "twin",
            "networks": sorted(spec["full"] for name, spec in item["networks"].items() if name in actual),
            "designed": sorted(layout.networks_of(service)), "actual": sorted(actual),
            "deny_names": sorted(deny), "allow_names": allow, "deny_addrs": addresses,
            "internet": "allowed" if service in INTERNET_ALLOWED else "blocked",
        })
    return plans


def probe(entry: dict, *, resolve=net.resolve, connect=net.connect) -> list[dict]:
    head = {"container": entry["container"], "service": entry["service"]}
    out = [dict(head, check="meta", designed=entry["designed"], actual=entry["actual"], how=entry["how"],
                internet=entry["internet"])]
    names = entry["deny_names"] + entry["allow_names"]
    for name, found in zip(names, net.many(resolve, names)):
        out.append(dict(head, check="name" if name in entry["deny_names"] else "peer", target=name,
                        result="resolves" if found else "no-name", addresses=found))
    addrs = entry["deny_addrs"]
    results = net.many(lambda a: connect(a[0], a[1], 1.0), addrs, workers=64)
    for (address, port, target), result in zip(addrs, results):
        out.append(dict(head, check="addr", target=target, address=f"{address}:{port}", result=result))
    for address, port in INTERNET:
        out.append(dict(head, check="internet", target=f"{address}:{port}", result=connect(address, port, 2.0)))
    return out


def _blocked(result: str) -> bool:
    return result in net.BLOCKED


# The stated limit of design 14 (docs/design/left-out.md): containers with an outward route can open
# the other doors' PUBLISHED ports, because Docker accepts traffic from other bridges to a published
# port. Exactly these pairs are exempt, and each is printed; every other address is still judged.
OUTWARD = ("edge", "api-door-eu", "api-door-us", "llm-egress-eu", "llm-egress-us", "model-fetch")
PUBLISHED = {"edge": (8080, 8081, 8082), "api-door-eu": (8090,), "api-door-us": (8091,)}


def stated_limit(source: str, r: dict) -> bool:
    """A door's published port opened from a container with an outward route (design 14, stated limit)."""
    if r.get("check") != "addr" or source not in OUTWARD or r["target"] not in PUBLISHED or source == r["target"]:
        return False
    return int(str(r["address"]).rsplit(":", 1)[1]) in PUBLISHED[r["target"]]


def judge(results: list[dict], report: Report) -> None:
    layout = load()
    by_container: dict[str, list[dict]] = {}
    for r in results:
        by_container.setdefault(r["service"], []).append(r)
    meta = {s: next((r for r in rs if r["check"] == "meta"), None) for s, rs in by_container.items()}

    # N0: the networks each container really has are those of the topology.
    wrong = [f"{s}: has {m['actual']}, designed {m['designed']}" for s, m in sorted(meta.items())
             if m and sorted(m["actual"]) != sorted(m["designed"])]
    report.check("N0 networks as designed", not wrong,
                 f"{len(meta)} containers: their Docker networks are exactly those of the topology"
                 + ("; " + "; ".join(wrong[:8]) if wrong else ""))

    for cell in ("eu", "us"):
        def mine(service: str) -> bool:
            return service.endswith("-" + cell) or (cell == "eu" and not service.endswith(("-eu", "-us")))

        scope = {s: rs for s, rs in by_container.items() if mine(s)}
        label = f"cell {cell}" + (" and the global services" if cell == "eu" else "")
        names = [(s, r) for s, rs in scope.items() for r in rs if r["check"] == "name"]
        same = [(s, r) for s, r in names if not _other_cell(r["target"], s)]
        other = [(s, r) for s, r in names if _other_cell(r["target"], s)]
        leaks = [f"{s} -> {r['target']}" for s, r in same if r["result"] != "no-name"]
        report.check(f"CPS-24 names ({cell})", not leaks,
                     f"{label}: {len(scope)} containers asked {len(same)} names of services they share no network "
                     f"with" + (f"; these resolve: {', '.join(leaks[:10])}" if leaks else ": none resolves"))
        addrs = [(s, r) for s, rs in scope.items() for r in rs if r["check"] == "addr"]
        limit = sorted({f"{s} -> {r['target']} {r['address']}" for s, r in addrs
                        if not _blocked(r["result"]) and stated_limit(s, r)})
        leaks = [f"{s} -> {r['target']} {r['address']} ({r['result']})" for s, r in addrs
                 if not _blocked(r["result"]) and not stated_limit(s, r)]
        if limit:
            report.check(f"CPS-24 addresses, stated limit of design 14 ({cell})", True,
                         f"ok (stated limit, design 14): {len(limit)} published door ports open from containers with an "
                         f"outward route: {', '.join(limit)}")
        report.check(f"CPS-24 addresses ({cell})", not leaks,
                     f"{label}: {len(addrs)} addresses of containers they share no network with" +
                     (f"; these open: {', '.join(leaks[:10])}" if leaks else ": none can be connected to"))
        leaks = [f"{s} -> {r['target']}" for s, r in other if r["result"] != "no-name"]
        report.check(f"CPS-26 the other cell ({cell})", not leaks,
                     f"{label}: {len(other)} names of the other cell" +
                     (f"; these resolve: {', '.join(leaks[:10])}" if leaks else ": none resolves (only the global "
                                                                                 "services are shared)"))
        inet = [(s, r) for s, rs in scope.items() for r in rs if r["check"] == "internet"]
        must_block = [(s, r) for s, r in inet if meta[s] and meta[s]["internet"] == "blocked"]
        leaks = sorted({f"{s} -> {r['target']} ({r['result']})" for s, r in must_block if not _blocked(r["result"])})
        allowed = sorted({s for s, _ in inet if meta[s] and meta[s]["internet"] == "allowed"})
        report.check(f"CPS-25 no internet ({cell})", not leaks,
                     f"{label}: {len({s for s, _ in must_block})} containers, {len(INTERNET)} internet addresses each"
                     + (f"; these open: {', '.join(leaks[:10])}" if leaks else ": no route from any")
                     + f" (allowed by design and not asked to be blocked: {', '.join(allowed) or 'none running'})")
        peers = [(s, r) for s, rs in scope.items() for r in rs if r["check"] == "peer"]
        missing = [f"{s} -> {r['target']}" for s, r in peers if r["result"] != "resolves"]
        report.check(f"peers resolve ({cell})", not missing,
                     f"{label}: {len(peers)} names of running peers on a shared network" +
                     (f"; these do not resolve: {', '.join(missing[:10])}" if missing else ": every one resolves, so "
                                                                                          "the probes see the networks"))

    # The named cases, each in each cell.
    for case, cell, sources, targets, where in cases.expand(set(layout.services)):
        seen = [s for s in sorted(sources) if s in by_container]
        if not seen:
            report.check(f"{case} ({cell})", False, f"no container of {sorted(sources)[:4]} was probed ({where})")
            continue
        asked, leaks, limit = 0, [], []
        for source in seen:
            for r in by_container[source]:
                if r["check"] == "name" and r["target"] in targets and r["target"] != source:
                    asked += 1
                    if r["result"] != "no-name":
                        leaks.append(f"{source} -> {r['target']} resolves")
                elif r["check"] == "addr" and r["target"] in targets and r["target"] != source:
                    asked += 1
                    if not _blocked(r["result"]) and stated_limit(source, r):
                        limit.append(f"{source} -> {r['target']} {r['address']}")
                    elif not _blocked(r["result"]):
                        leaks.append(f"{source} -> {r['target']} {r['address']} {r['result']}")
                elif r["check"] == "internet" and "internet" in targets and meta[source]["internet"] == "blocked":
                    asked += 1
                    if not _blocked(r["result"]):
                        leaks.append(f"{source} -> internet {r['target']} {r['result']}")
            targets_seen = {r["target"] for r in by_container[source] if r["check"] == "name"}
            unasked = {t for t in targets if t != "internet" and t != source and t not in targets_seen}
            if unasked:
                leaks.append(f"{source} never asked about {sorted(unasked)[:3]}")
        report.check(f"{case} ({cell})", not leaks and asked > 0,  # a case that asked nothing proves nothing
                     f"from {len(seen)} containers, {asked} names, addresses or internet hosts ({where})"
                     + (": " + "; ".join(leaks[:6]) if leaks else ": no route to any")
                     + (f"; ok (stated limit, design 14), published door ports open: {', '.join(limit)}" if limit else ""))


def _other_cell(target: str, source: str) -> bool:
    for cell, other in (("eu", "us"), ("us", "eu")):
        if source.endswith("-" + cell) and target.endswith("-" + other):
            return True
    return False


def main(mode: str, argv: list[str]) -> int:
    if mode == "plan":
        project = argv[0] if argv else "ifp"
        for entry in plan(read_inventory(sys.stdin, project)):
            # one line per container for the shell: "<container> <how> <networks,...> <plan as base64>"
            encoded = base64.b64encode(json.dumps(entry, separators=(",", ":")).encode()).decode()
            sys.stdout.write(f"{entry['container']} {entry['how']} {','.join(entry['networks'])} {encoded}\n")
        return 0
    if mode == "probe":
        text = sys.stdin.read().strip()
        entry = json.loads(text if text.startswith("{") else base64.b64decode(text))
        for result in probe(entry):
            sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
        return 0
    if mode == "judge":
        report = Report("network barriers")
        results = [json.loads(line) for line in sys.stdin if line.strip().startswith("{")]
        judge(results, report)
        return report.finish()
    raise SystemExit(f"unknown mode {mode}")
