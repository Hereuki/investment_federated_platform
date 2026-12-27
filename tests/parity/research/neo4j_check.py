"""The parity harness of the Research agent, step 2 of 2: the templates on a real slot.

Branches 47 and 48 (phase H). Runs in the runner container of compose.l2.yaml (project
ifp-t47), which shares the network of the slot container (Neo4j listens on 127.0.0.1 only).
run_l2.sh imports one build into the slot, starts it, then calls

    python neo4j_check.py load  --build eu-public    steps 3 and 4 of the load sequence: the
                                                       uniqueness constraints, FastRP written once
    python neo4j_check.py check --build eu-public --run 1
                                                       every look-up of expected.yaml for this
                                                       build (parity, no tolerance), every graph
                                                       case (the networkx answers of export.py),
                                                       with and without the deny case; records the
                                                       Louvain partition and the embedding answers
    python neo4j_check.py same  --build eu-public      the two runs' records are equal (two loads
                                                       of one build give the same answers)

With --source standin the Cypher is the stand-in generator's (standin.py) on the team's
templates; with --source compiled it is the compiler's own output (generated/templates/research,
branch 43), the text the supervisor runs. A difference is printed and the command exits 1.
"""

from __future__ import annotations

import argparse
import decimal
import hashlib
import json
import pathlib
import sys
import time
import uuid
from datetime import timezone

import yaml
from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError, ServiceUnavailable

import standin

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATES = pathlib.Path("/app/templates")
RESULTS = pathlib.Path("/slot/results")
URI, AUTH = "bolt://127.0.0.1:7687", ("neo4j", "t47-throw-away-password")
FASTRP = {"embeddingDimension": 256, "randomSeed": 42, "concurrency": 1, "writeConcurrency": 1,
          "writeProperty": "_fastrp", "iterationWeights": [0.0, 1.0, 1.0]}  # load step 4 (branch 40's settings)
EMBEDDING_PROBES = ["ISS-GL-0001", "ISS-GL-0042", "ISS-GL-0020"]
FAILED: list[str] = []
COMPILED = pathlib.Path("/app/compiled")
SOURCE = {"name": "standin"}


def compiled(operation: str) -> dict:
    return json.loads((COMPILED / f"{operation}.json").read_text(encoding="utf-8"))


def lookup_query(operation: str) -> str:
    if SOURCE["name"] == "compiled":
        return compiled(operation)["cypher"]
    return standin.lookup(text(operation), spec(operation))


def expected() -> dict:
    return yaml.safe_load((HERE / "expected.yaml").read_text(encoding="utf-8"))


def spec(operation: str) -> dict:
    return yaml.safe_load((TEMPLATES / f"{operation}.yaml").read_text(encoding="utf-8"))


def contract() -> dict:
    return yaml.safe_load((TEMPLATES / "contract.yaml").read_text(encoding="utf-8"))


def text(operation: str) -> str:
    return (TEMPLATES / f"{operation}.cypher").read_text(encoding="utf-8")


def driver():
    deadline = time.time() + 180
    while True:
        try:
            d = GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF")
            d.verify_connectivity()
            return d
        except (ServiceUnavailable, Neo4jError, OSError):
            if time.time() > deadline:
                raise
            time.sleep(1)


def run(d, query: str, params: dict) -> list[dict]:
    return [dict(r) for r in d.execute_query(query, params, database_="neo4j").records]


def fixed(value, scale: int) -> str:
    number = decimal.Decimal(str(value)).scaleb(-scale)
    number = number.quantize(decimal.Decimal(1).scaleb(-scale), rounding=decimal.ROUND_HALF_UP)
    return f"{abs(number):f}" if number == 0 else f"{number:f}"


def text_of(value) -> str:
    """A date as YYYY-MM-DD, a dateTime as a UTC string with Z (tokens.md 4.1), the rest as text."""
    if hasattr(value, "to_native") and hasattr(value, "hour"):
        native = value.to_native()
        if native.tzinfo is not None:
            native = native.astimezone(timezone.utc)
        return native.strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(value)


def as_fact(row: dict, template: dict, scales: dict) -> dict:
    """A Cypher row as a fact: the columns of the template (decimals restored from scaled
    integers at their scale), and the provenance of provenance_of (generated-layout.md 4.5)."""
    values = {}
    for column in template["result"]["columns"]:
        v = row.get(column["var"])
        if v is None:
            continue
        if column["type"] == "decimal":
            v = fixed(v, scales[column["name"]])
        values[column["name"]] = text_of(v)
    prov = {}
    for key, column in (("data_product", "_prov_source"), ("valid_from", "_prov_valid_from"),
                        ("valid_to", "_prov_valid_to"), ("known_at", "_prov_known_at")):
        if row.get(column) is not None:
            prov[key] = text_of(row[column])
    return {"values": values, "provenance": prov}


def fail(message: str) -> None:
    FAILED.append(message)
    print("DIFFERS:", message)


# ------------------------------------------------------------------ load (steps 3 and 4)


def cmd_load(build: str) -> None:
    manifest = json.loads(pathlib.Path("/slot/import/manifest.json").read_text())
    with driver() as d:
        for label in manifest["labels"]:
            run(d, f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:`{label}`) REQUIRE n.id IS UNIQUE", {})
        while run(d, "SHOW INDEXES YIELD state WHERE state <> 'ONLINE' RETURN count(*) AS c", {})[0]["c"]:
            time.sleep(0.2)
        labels = [label for label in manifest["labels"] if label != "Build"]
        run(d, "CALL gds.graph.project('load-fastrp', $labels, {ALL: {type: '*', orientation: 'UNDIRECTED'}}) "
               "YIELD nodeCount RETURN nodeCount", {"labels": labels})
        written = run(d, "CALL gds.fastRP.write('load-fastrp', $cfg) YIELD nodePropertiesWritten "
                         "RETURN nodePropertiesWritten", {"cfg": FASTRP})[0]["nodePropertiesWritten"]
        run(d, "CALL gds.graph.drop('load-fastrp') YIELD graphName RETURN graphName", {})
        b = run(d, "MATCH (b:Build) RETURN b.buildId AS id, b.wallScope AS scope", {})
        assert b == [{"id": manifest["build"]["buildId"], "scope": manifest["build"]["wallScope"]}], b
        print(f"loaded {build}: FastRP on {written} nodes, :Build {b[0]['id']}")


# ------------------------------------------------------------------ the checks


def platform(exp: dict, build: str) -> dict:
    b = exp["builds"][build]
    return {"_build_id": b["buildId"], "_projection": b["projection"], "_wall_scope": b["wallScope"],
            "_region": b["region"]}


def check_lookups(d, exp: dict, build: str) -> int:
    n = 0
    for entry in exp["lookups"]:
        if entry["build"] != build:
            continue
        op = entry["operation"]
        tpl = spec(op)
        query = lookup_query(op)
        rows = run(d, query, {**platform(exp, build), **entry["parameters"]})
        limit = int(tpl["result"]["limit"])
        got = [as_fact(r, tpl, exp["scales"][op]) for r in rows[:limit]]
        if got != entry["rows"] or (len(rows) > limit) != entry["truncated"]:
            fail(f"{entry['question']} [{build}] {op}: Cypher {got[:3]}... ({len(rows)} rows) "
                 f"!= expected {entry['rows'][:3]}... ({len(entry['rows'])} rows)")
        n += 1
    # The identity check: another build id gives nothing.
    other = {**platform(exp, build), "_build_id": "b_" + "0" * 32}
    if run(d, lookup_query("issuer_count"), other):
        fail(f"[{build}] the :Build match does not hold: another build id answered")
    return n


def walk(d, exp: dict, build: str, operation: str, seed: str, deny: list) -> dict:
    """The supervisor's stepwise loop (generated-layout.md 4.4, "Traversal templates"): the step
    level by level, $_frontier and $_visited bound, the column _step added; complete when a level
    finds nothing, stopped at node_cap (the visited set) - the budget is not exercised here."""
    tpl = spec(operation)
    query = (compiled(operation)["traversal"]["step"] if SOURCE["name"] == "compiled"
             else standin.traversal_step(text(operation), tpl))
    column = tpl["traversal"]["frontier_column"]
    visited, frontier, rows, step = [seed], [seed], [], 0
    while True:
        found = run(d, query, {**platform(exp, build), "_frontier": frontier, "_visited": visited, "deny": deny})
        if not found:
            return {"rows": rows, "completion": {"state": "complete", "reason": None, "steps_reached": step}}
        step += 1
        rows += [{**r, "_step": step} for r in found]
        frontier = [r[column] for r in found]
        visited += frontier
        if len(visited) > int(tpl["node_cap"]):
            return {"rows": rows, "completion": {"state": "stopped", "reason": "node_cap", "steps_reached": step}}


def algorithm(d, exp: dict, build: str, operation: str, params: dict, deny: list) -> list[dict]:
    tpl, con = spec(operation), contract()
    if SOURCE["name"] == "compiled":
        a = compiled(operation)["algorithm"]
        texts = {"count": a["count"], "project": a["project"], "stream": a["stream"]}
    else:
        needs = standin.needs_projection(tpl)
        texts = {"count": standin.size_count(tpl, con) if needs else None,
                 "project": standin.projection(tpl, con) if needs else None, "stream": standin.stream(tpl, con)}
    graph = None
    try:
        # As the supervisor runs it (api/neo4j-supervisor.md 6.1): the size-rule count whenever
        # there is one (every compiled algorithm; jaccard and cosine are count then stream), the
        # projection only when there is one.
        if texts["count"]:
            size = run(d, texts["count"], {**platform(exp, build), "deny": deny})[0]
            rule = con["subgraphs"][tpl["algorithm"]["subgraph"]]["size_rule"]
            if (size["nodes"] > min(rule["max_nodes"], int(tpl["node_cap"]))
                    or size["relationships"] > rule["max_relationships"]):
                raise RuntimeError("413 algorithm_too_large")
        if texts["project"]:
            graph = "g_" + uuid.uuid4().hex
            run(d, texts["project"], {**platform(exp, build), "deny": deny, "_graph": graph})
        return run(d, texts["stream"], {**platform(exp, build), **params, "deny": deny, "_graph": graph})
    finally:
        if graph:
            run(d, "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName", {"g": graph})


def check_graph(d, exp: dict, build: str) -> tuple[int, dict]:
    n, record = 0, {}
    if not (TEMPLATES / "issuer_supply_community.yaml").exists():
        return n, record  # the look-ups only (branch 47 without branch 48's templates)
    for case in exp["graph"]["cases"]:
        if case["build"] != build:
            continue
        op, params, deny = case["operation"], case["parameters"], case["deny"]
        label = f"{case['case']} [{build}, deny {deny}]"
        if op in ("issuer_supplier_reach", "issuer_customer_reach"):
            got = walk(d, exp, build, op, params["issuer"], deny)
            rows = [{"reached": r["reached"], "_step": r["_step"], "via": r["via"]} for r in got["rows"]]
            if rows != case["rows"] or got["completion"]["state"] != "complete":
                fail(f"{label}: {rows} ({got['completion']}) != {case['rows']}")
            if rows and rows[0]["via"] != params["issuer"]:
                fail(f"{label}: the seed's id is not returned in the rows of level 1")
            if any(r.get("_prov_source") != "alternative.supply_chain" for r in got["rows"]):
                fail(f"{label}: a reach row does not cite its supply link")
        elif op == "issuer_supply_paths":
            rows = algorithm(d, exp, build, op, params, deny)
            found: dict[int, list] = {}
            for r in rows:
                found.setdefault(r["path"], []).append(r)
            got = [[n["node"] for n in sorted(nodes, key=lambda n: n["step"])] for _, nodes in sorted(found.items())]
            costs = [[fixed(n["cost"], 3) for n in sorted(nodes, key=lambda n: n["step"])]
                     for _, nodes in sorted(found.items())]
            if got != case["paths"] or costs != case["costs"]:
                fail(f"{label}: {got} {costs} != {case['paths']} {case['costs']} (summed weight, scale 3)")
        elif op == "issuer_supply_community":
            rows = algorithm(d, exp, build, op, params, deny)
            mine = [r for r in rows if r["member"] == "ISS-GL-0042"]
            members = sorted(r["member"] for r in rows if mine and r["community"] == mine[0]["community"])
            communities = {r["community"] for r in rows if r["member"] in members}
            if members != case["members"] or communities != ({case["community"]} if case["community"] else set()) \
                    or any(r["community_size"] != len(members) for r in rows if r["member"] in members):
                fail(f"{label}: {communities} {members} != {case['community']} {case['members']}")
            if any(r["community"] != min(x["member"] for x in rows if x["community"] == r["community"]) for r in rows):
                fail(f"{label}: a community is not named by its smallest member id")
            record[f"communities deny {deny}"] = sorted({(r["community"], r["community_size"]) for r in rows})
        elif op == "issuer_similar_by_neighbours":
            rows = algorithm(d, exp, build, op, params, deny)
            got = [{"similar": r["similar"], "score": fixed(r["score"], 3)} for r in rows][:10]
            if got != case["rows"]:
                fail(f"{label}: {got} != {case['rows']}")
        n += 1
    # The whole Louvain partition (named by canonical ids) and the embedding answers, recorded so
    # that a second load can be compared with this one (builder test 26, two loads).
    tpl = spec("issuer_supply_community")
    graph = "g_" + uuid.uuid4().hex
    run(d, standin.projection(tpl, contract()), {**platform(exp, build), "deny": [], "_graph": graph})
    try:
        recs = run(d, "CALL gds.louvain.stream($g, {maxLevels: 10, maxIterations: 10, concurrency: 1}) "
                      "YIELD nodeId, communityId RETURN gds.util.asNode(nodeId).id AS id, communityId", {"g": graph})
    finally:
        run(d, "CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName", {"g": graph})
    groups: dict = {}
    for r in recs:
        groups.setdefault(r["communityId"], []).append(r["id"])
    partition = sorted(sorted(m) for m in groups.values())
    record["louvain_partition"] = {m[0]: m for m in partition}
    record["louvain_sha256"] = hashlib.sha256(json.dumps(partition).encode()).hexdigest()
    for issuer in EMBEDDING_PROBES:
        rows = algorithm(d, exp, build, "issuer_similar_by_embedding", {"node": issuer}, [])
        record[f"embedding {issuer}"] = [(r["similar"], fixed(r["score"], 3)) for r in rows][:10]
    # The deny case on the embedding operation: the query API withholds it (409), the stand-in
    # only shows that $deny alone would not hide a restricted issuer's influence on the vectors.
    return n, record


def cmd_check(build: str, run_no: str) -> None:
    exp = expected()
    with driver() as d:
        lookups = check_lookups(d, exp, build)
        graphs, record = check_graph(d, exp, build)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{build}-{SOURCE['name']}-{run_no}.json").write_text(json.dumps(record, indent=1, sort_keys=True))
    print(f"{build} run {run_no} ({SOURCE['name']}): {lookups} look-up runs, {graphs} graph cases, {len(FAILED)} differ")
    if record:
        print(json.dumps({k: v for k, v in record.items() if k.startswith(("embedding", "community"))}, indent=1))
        print("louvain communities:", json.dumps(record["louvain_partition"]))
    if FAILED:
        sys.exit(1)


def cmd_same(build: str) -> None:
    one = json.loads((RESULTS / f"{build}-{SOURCE['name']}-1.json").read_text())
    two = json.loads((RESULTS / f"{build}-{SOURCE['name']}-2.json").read_text())
    if one != two:
        print("DIFFERS: two loads of", build, "give other answers:",
              {k: (one.get(k), two.get(k)) for k in set(one) | set(two) if one.get(k) != two.get(k)})
        sys.exit(1)
    print(f"{build}: two loads give the same answers"
          + (f" (Louvain {one['louvain_sha256'][:12]}, embeddings equal)" if one else ""))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["load", "check", "same"])
    p.add_argument("--build", required=True)
    p.add_argument("--run", default="1")
    p.add_argument("--source", choices=["standin", "compiled"], default="standin")
    a = p.parse_args()
    SOURCE["name"] = a.source
    {"load": lambda: cmd_load(a.build), "check": lambda: cmd_check(a.build, a.run),
     "same": lambda: cmd_same(a.build)}[a.command]()
