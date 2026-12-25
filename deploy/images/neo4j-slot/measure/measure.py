"""The measuring runner of branch 40 (TESTPLAN.md, cases NSM-* and NSF-*).

It runs in its own container that shares the slot's network namespace (Neo4j listens on
127.0.0.1 only) and the slot volume (/slot). load.sh, in the slot container, does the process
half of the load sequence; this file does the Cypher half and the measuring. Results are JSON
files in /slot/status, collected by run.sh.

    python measure.py gen --kind slot|steward       write the CSV files into /slot/import
    python measure.py load --kind slot|steward      steps 2, 3, 4 and 6: times, memory
    python measure.py algorithms --run N            one per-request projection, every algorithm
    python measure.py steward                       free-form read-only queries on a steward copy
    python measure.py facts                         the facts that need a running server
"""

from __future__ import annotations

import hashlib
import logging
import json
import os
import pathlib
import sys
import threading
import time

from neo4j import GraphDatabase, READ_ACCESS
from neo4j.exceptions import Neo4jError

SLOT = pathlib.Path("/slot")
STATUS = SLOT / "status"
IMPORT = SLOT / "import"
URI = "bolt://127.0.0.1:7687"
AUTH = ("neo4j", os.environ.get("NEO4J_PASSWORD", ""))
logging.getLogger("neo4j").setLevel(logging.ERROR)
FASTRP = {"embeddingDimension": 256, "randomSeed": 42, "concurrency": 1, "writeConcurrency": 1,
          "writeProperty": "fastrp", "iterationWeights": [0.0, 1.0, 1.0]}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def write_json(name: str, data) -> None:
    tmp = STATUS / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, default=str), encoding="utf-8")
    tmp.rename(STATUS / name)


def set_phase(name: str) -> None:
    (STATUS / "phase").write_text(name + "\n", encoding="utf-8")


def wait_file(name: str, timeout: float = 900) -> None:
    end = time.time() + timeout
    while not (STATUS / name).exists():
        if time.time() > end or (STATUS / "phase").exists() and (STATUS / "phase").read_text().strip() == "failed":
            raise SystemExit(f"{name} did not appear")
        time.sleep(0.1)


def wait_ready(timeout: float = 600) -> float:
    """The first moment a session answers RETURN 1 (the server is ready for queries)."""
    end = time.time() + timeout
    while time.time() < end:
        if (STATUS / "phase").exists() and (STATUS / "phase").read_text().strip() == "failed":
            raise SystemExit("the slot failed: see its log")
        try:
            with GraphDatabase.driver(URI, auth=AUTH, connection_timeout=2) as d:
                with d.session(database="neo4j") as s:
                    s.run("RETURN 1").consume()
            return time.time()
        except Exception:
            time.sleep(0.2)
    raise SystemExit("Neo4j did not answer")


def times_file() -> dict:
    out = {}
    path = STATUS / "times"
    if path.exists():
        for line in path.read_text().splitlines():
            k, v = line.split("=", 1)
            out[k] = float(v)
    return out


class HeapSampler(threading.Thread):
    """Samples the JVM's heap and non-heap use every 0.25 s through dbms.queryJmx (a built-in
    procedure: the allow-list does not cover built-ins, fact 2). Max per phase."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.phase = "start"
        self.peaks: dict[str, dict] = {}

    def run(self):
        with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
            while not self.stop.is_set():
                try:
                    recs, _, _ = d.execute_query(
                        "CALL dbms.queryJmx('java.lang:type=Memory') YIELD attributes "
                        "RETURN attributes.HeapMemoryUsage.value.properties AS heap, "
                        "attributes.NonHeapMemoryUsage.value.properties AS nonheap", database_="system")
                    h, n = recs[0]["heap"], recs[0]["nonheap"]
                    p = self.peaks.setdefault(self.phase, {"heap_used_max": 0, "heap_committed_max": 0, "heap_max": h["max"],
                                                           "nonheap_used_max": 0, "samples": 0})
                    p["heap_used_max"] = max(p["heap_used_max"], h["used"])
                    p["heap_committed_max"] = max(p["heap_committed_max"], h["committed"])
                    p["nonheap_used_max"] = max(p["nonheap_used_max"], n["used"])
                    p["samples"] += 1
                except Exception as exc:  # the server is restarting: no sample
                    self.peaks.setdefault("_errors", {}).setdefault(type(exc).__name__, 0)
                time.sleep(0.25)


def timed(session_or_driver, query: str, **params):
    t = time.perf_counter()
    recs, summary, _ = session_or_driver.execute_query(query, params, database_="neo4j")
    return time.perf_counter() - t, recs, summary


# ------------------------------------------------------------------------------------------ gen
def cmd_gen(kind: str) -> None:
    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    if kind == "slot":
        import gen_build
        m = gen_build.make(IMPORT)
    else:
        import gen_steward
        m = gen_steward.make(IMPORT, pathlib.Path("/app/data-products"))
    (IMPORT / "import.args").write_text("\n".join(m["import_args"]) + "\n", encoding="utf-8")
    log("generated", kind, m["rows"], "rows,", m["nodes"], "nodes,", m["relationships"], "relationships")


# ------------------------------------------------------------------------------------------ load
def cmd_load(kind: str) -> None:
    manifest = json.loads((IMPORT / "manifest.json").read_text())
    wait_file("started1")
    t_ready1 = wait_ready()
    log("first start: ready")
    sampler = HeapSampler()
    sampler.start()
    out = {"kind": kind}
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        # step 3: a uniqueness constraint (and so an index) on id for every label; wait online
        set_phase("indexes"); sampler.phase = "indexes"
        t = time.perf_counter()
        for label in manifest["labels"] if "labels" in manifest else manifest["per_label"]:
            d.execute_query(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:`{label}`) REQUIRE n.id IS UNIQUE", database_="neo4j")
        if kind == "slot":
            d.execute_query("CREATE CONSTRAINT IF NOT EXISTS FOR (n:Build) REQUIRE n.id IS UNIQUE", database_="neo4j")
            d.execute_query("CREATE INDEX IF NOT EXISTS FOR (n:Build) ON (n.buildId)", database_="neo4j")
        else:
            d.execute_query("CREATE CONSTRAINT IF NOT EXISTS FOR (n:LoadStamp) REQUIRE n.id IS UNIQUE", database_="neo4j")
        while d.execute_query("SHOW INDEXES YIELD state WHERE state <> 'ONLINE' RETURN count(*) AS c",
                              database_="neo4j").records[0]["c"]:
            time.sleep(0.1)
        out["indexes_s"] = time.perf_counter() - t
        # step 4: FastRP, written once (slots only)
        if kind == "slot":
            set_phase("fastrp"); sampler.phase = "fastrp"
            t = time.perf_counter()
            labels = [label for label in manifest["labels"]]
            rec = d.execute_query("CALL gds.graph.project('load-fastrp', $labels, {ALL: {type: '*', orientation: 'UNDIRECTED'}}) "
                                  "YIELD nodeCount, relationshipCount, projectMillis RETURN *", {"labels": labels},
                                  database_="neo4j").records[0]
            out["fastrp_projection"] = dict(rec)
            out["fastrp_projection_s"] = time.perf_counter() - t
            try:
                gl = d.execute_query("CALL gds.graph.list('load-fastrp') YIELD memoryUsage, sizeInBytes RETURN *",
                                     database_="neo4j").records[0]
                out["fastrp_projection_memory"] = dict(gl)
            except Neo4jError as exc:
                out["fastrp_projection_memory"] = f"not measured: {exc.code}"
            t2 = time.perf_counter()
            rec = d.execute_query("CALL gds.fastRP.write('load-fastrp', $cfg) YIELD nodePropertiesWritten, computeMillis, writeMillis "
                                  "RETURN *", {"cfg": FASTRP}, database_="neo4j").records[0]
            out["fastrp_write"] = dict(rec)
            out["fastrp_write_s"] = time.perf_counter() - t2
            d.execute_query("CALL gds.graph.drop('load-fastrp') YIELD graphName RETURN graphName", database_="neo4j")
            out["fastrp_total_s"] = time.perf_counter() - t
    set_phase("stop"); sampler.phase = "stop"
    (STATUS / "loaded").touch()
    wait_file("started2")
    sampler.phase = "start2"
    t_ready2 = wait_ready()
    log("read-only restart: ready")
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        set_phase("check"); sampler.phase = "check"
        if kind == "slot":
            recs = d.execute_query("MATCH (b:Build) RETURN b.buildId AS id", database_="neo4j").records
            out["build_check"] = len(recs) == 1 and recs[0]["id"] == manifest["build_id"]
        else:
            recs = d.execute_query("MATCH (s:LoadStamp) RETURN s.role AS role, s.loadedAt AS at", database_="neo4j").records
            out["build_check"] = len(recs) == 1 and recs[0]["role"] == "steward_allwalls"
        try:
            d.execute_query("CREATE (:Probe)", database_="neo4j")
            out["write_refused"] = False
        except Neo4jError as exc:
            out["write_refused"] = exc.code
        counts = d.execute_query("MATCH (n) WITH count(n) AS n MATCH ()-[r]->() RETURN n, count(r) AS r", database_="neo4j").records[0]
        out["counts"] = {"nodes": counts["n"], "relationships": counts["r"]}
    tf = times_file()
    out["import_s"] = tf["import_end"] - tf["import_begin"]
    out["first_start_s"] = t_ready1 - tf["start1_launch"]
    out["stop_s"] = tf["stop_end"] - tf["stop_begin"]
    out["readonly_restart_s"] = t_ready2 - tf["start2_launch"]
    out["load_total_s"] = time.time() - tf["import_begin"]
    sampler.stop.set(); sampler.join()
    out["heap"] = sampler.peaks
    write_json("load.json", out)
    set_phase("ready")
    (STATUS / "ready").touch()
    log("loaded:", json.dumps({k: v for k, v in out.items() if k.endswith("_s")}))


# ------------------------------------------------------------------------------------------ algorithms
PROJECT = """
MATCH (b:Build {buildId: $build})
MATCH (s) WHERE NOT s:Build AND NOT s.id IN $deny
OPTIONAL MATCH (s)-[r]->(t) WHERE NOT t.id IN $deny
WITH gds.graph.project($g, s, t,
  {sourceNodeLabels: labels(s), targetNodeLabels: labels(t), relationshipType: type(r),
   relationshipProperties: r {.weight}},
  {undirectedRelationshipTypes: ['*']}) AS g
RETURN g.graphName AS graph, g.nodeCount AS nodes, g.relationshipCount AS rels, g.projectMillis AS ms
"""
BACK = "WITH gds.util.asNode(nodeId) AS n, communityId WHERE NOT n.id IN $deny RETURN n.id AS id, communityId"
ALGORITHMS = {
    "louvain": ("CALL gds.louvain.stream($g, {concurrency: 1, relationshipWeightProperty: 'weight'}) YIELD nodeId, communityId " + BACK,
                "CALL gds.louvain.stream.estimate($g, {concurrency: 1, relationshipWeightProperty: 'weight'}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    "leiden": ("CALL gds.leiden.stream($g, {concurrency: 1, randomSeed: 42, relationshipWeightProperty: 'weight'}) YIELD nodeId, communityId " + BACK,
               "CALL gds.leiden.stream.estimate($g, {concurrency: 1, randomSeed: 42, relationshipWeightProperty: 'weight'}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    "wcc": ("CALL gds.wcc.stream($g, {concurrency: 1}) YIELD nodeId, componentId AS communityId " + BACK,
            "CALL gds.wcc.stream.estimate($g, {concurrency: 1}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    "bfs": ("MATCH (a {id: $a}) CALL gds.bfs.stream($g, {sourceNode: a, concurrency: 1}) YIELD nodeIds "
            "RETURN size(nodeIds) AS reached",
            "MATCH (a {id: $a}) CALL gds.bfs.stream.estimate($g, {sourceNode: a, concurrency: 1}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    "dijkstra": ("MATCH (a {id: $a}), (z {id: $z}) CALL gds.shortestPath.dijkstra.stream($g, {sourceNode: a, targetNode: z, "
                 "relationshipWeightProperty: 'weight', concurrency: 1}) YIELD nodeIds, totalCost RETURN size(nodeIds) AS hops, totalCost",
                 "MATCH (a {id: $a}), (z {id: $z}) CALL gds.shortestPath.dijkstra.stream.estimate($g, {sourceNode: a, targetNode: z, "
                 "relationshipWeightProperty: 'weight', concurrency: 1}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    "yens": ("MATCH (a {id: $a}), (z {id: $z}) CALL gds.shortestPath.yens.stream($g, {sourceNode: a, targetNode: z, k: 3, "
             "relationshipWeightProperty: 'weight', concurrency: 1}) YIELD index, nodeIds, totalCost RETURN index, size(nodeIds) AS hops, totalCost",
             "MATCH (a {id: $a}), (z {id: $z}) CALL gds.shortestPath.yens.stream.estimate($g, {sourceNode: a, targetNode: z, k: 3, "
             "relationshipWeightProperty: 'weight', concurrency: 1}) YIELD bytesMin, bytesMax, requiredMemory RETURN bytesMin, bytesMax, requiredMemory"),
    # Shared-neighbour similarity: Jaccard on neighbour lists built with $deny, the candidates
    # every issuer of the build (the node cap of a template can only be smaller); never all-pairs.
    "jaccard": ("""
MATCH (a:Issuer {id: $iss})<-[:ISSUED_BY]-(:Instrument)<-[:HOLDS_INSTRUMENT]-(h:Holding)-[:HELD_IN]->(p:Portfolio)
WHERE NOT h.id IN $deny AND NOT p.id IN $deny
WITH a, collect(DISTINCT id(p)) AS na
MATCH (c:Issuer) WHERE c <> a AND NOT c.id IN $deny
MATCH (c)<-[:ISSUED_BY]-(:Instrument)<-[:HOLDS_INSTRUMENT]-(h2:Holding)-[:HELD_IN]->(p2:Portfolio)
WHERE NOT h2.id IN $deny AND NOT p2.id IN $deny
WITH na, c, collect(DISTINCT id(p2)) AS nc
RETURN c.id AS id, gds.similarity.jaccard(na, nc) AS score ORDER BY score DESC, id LIMIT 10""", None),
    # Embedding similarity: cosine on the stored FastRP vectors, candidates every holding (the
    # largest class, 9,786 nodes).
    "cosine": ("MATCH (a:Holding {id: $hld}) MATCH (c:Holding) WHERE c <> a AND NOT c.id IN $deny "
               "RETURN c.id AS id, gds.similarity.cosine(a.fastrp, c.fastrp) AS score ORDER BY score DESC, id LIMIT 10", None),
}


def partition_digest(recs) -> tuple[str, int]:
    groups: dict = {}
    for r in recs:
        groups.setdefault(r["communityId"], []).append(r["id"])
    canon = sorted(sorted(m) for m in groups.values())  # named by the smallest member id
    return hashlib.sha256(json.dumps(canon).encode()).hexdigest(), len(canon)


def cmd_algorithms(run: str) -> None:
    manifest = json.loads((IMPORT / "manifest.json").read_text())
    wait_file("ready")
    sampler = HeapSampler()
    sampler.start()
    g = f"req-{run}"
    params = {"build": manifest["build_id"], "deny": manifest["deny_sample"], "g": g,
              "a": "eu-iss-000750", "z": "eu-pf-000299", "iss": "eu-iss-000001", "hld": "eu-hld-000002"}
    out = {"run": run, "deny_size": len(params["deny"])}
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        set_phase("projection"); sampler.phase = "projection"
        s, recs, _ = timed(d, PROJECT, **params)
        out["projection"] = {"seconds": s, **dict(recs[0])}
        gl = d.execute_query("CALL gds.graph.list($g) YIELD memoryUsage, sizeInBytes, density RETURN *", {"g": g},
                             database_="neo4j").records[0]
        out["projection_memory"] = dict(gl)
        out["algorithms"] = {}
        for name, (q, est) in ALGORITHMS.items():
            set_phase("algo-" + name); sampler.phase = "algo-" + name
            entry = {}
            if est:
                try:
                    _, erecs, _ = timed(d, est, **params)
                    entry["estimate"] = dict(erecs[0])
                except Neo4jError as exc:
                    entry["estimate"] = f"refused: {exc.code}: {exc.message[:200]}"
            s, recs, _ = timed(d, q, **params)
            entry["seconds"] = s
            entry["rows"] = len(recs)
            if name in ("louvain", "leiden", "wcc"):
                entry["partition_sha256"], entry["communities"] = partition_digest(recs)
            elif name in ("jaccard", "cosine"):
                entry["top"] = [(r["id"], r["score"]) for r in recs[:3]]
            else:
                entry["result"] = [dict(r) for r in recs[:3]]
            out["algorithms"][name] = entry
            log(name, f"{s:.3f} s")
        d.execute_query("CALL gds.graph.drop($g) YIELD graphName RETURN graphName", {"g": g}, database_="neo4j")
        set_phase("fastrp-digest"); sampler.phase = "fastrp-digest"
        recs = d.execute_query("MATCH (n) WHERE n.fastrp IS NOT NULL RETURN n.id AS id, n.fastrp AS v ORDER BY id",
                               database_="neo4j").records
        h = hashlib.sha256()
        for r in recs:
            h.update(r["id"].encode())
            h.update(json.dumps(r["v"]).encode())
        out["fastrp_digest"] = {"nodes": len(recs), "sha256": h.hexdigest(), "dimension": len(recs[0]["v"])}
        out["fastrp_sample"] = {recs[1]["id"]: recs[1]["v"][:4]}
        try:
            out["page_cache_jmx"] = [dict(r) for r in d.execute_query(
                "CALL dbms.queryJmx('org.neo4j:*') YIELD name RETURN name", database_="system").records][:40]
        except Neo4jError as exc:
            out["page_cache_jmx"] = exc.code
    sampler.stop.set(); sampler.join()
    out["heap"] = sampler.peaks
    set_phase("measured")
    write_json(f"algorithms.json", out)


# ------------------------------------------------------------------------------------------ steward
STEWARD_QUERIES = {
    "count_by_label": "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c ORDER BY label",
    "supply_paths_1_to_4": "MATCH p = (:Issuer)-[:SUPPLIES_TO*1..4]->() RETURN count(p) AS paths",
    "string_search_all_properties": "MATCH (n) WHERE any(k IN keys(n) WHERE toStringOrNull(n[k]) CONTAINS 'Halcyon') RETURN n LIMIT 100",
    "mandate_holdings": "MATCH (h:Holding)-[:HELD_IN]->(:Portfolio)<-[:HAS_MANDATE_PORTFOLIO]-(m:Mandate) RETURN m.id AS m, count(h) AS c",
    "whole_copy_streamed": "MATCH (n)-[r]->(m) RETURN n, r, m",
}


def cmd_steward() -> None:
    wait_file("ready")
    sampler = HeapSampler()
    sampler.start()
    out = {"queries": {}}
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        for run in range(3):
            for name, q in STEWARD_QUERIES.items():
                sampler.phase = "query-" + name
                set_phase("query-" + name)
                t = time.perf_counter()
                with d.session(database="neo4j", default_access_mode=READ_ACCESS) as s:
                    n = len(list(s.run(q)))
                e = out["queries"].setdefault(name, {"seconds": [], "rows": n})
                e["seconds"].append(time.perf_counter() - t)
    sampler.stop.set(); sampler.join()
    out["heap"] = sampler.peaks
    set_phase("measured")
    write_json("steward.json", out)


# ------------------------------------------------------------------------------------------ facts
MARK_PARAM = "T40MARKPARAM7f3a"
MARK_LITERAL = "T40MARKLITERAL91c2"
MARK_OK = "T40MARKOKPARAM55d0"


def try_query(d, q, db="neo4j", params=None):
    try:
        recs, summary, _ = d.execute_query(q, params or {}, database_=db)
        return {"ok": True, "query_type": summary.query_type, "rows": len(recs), "first": dict(recs[0]) if recs else None}
    except Neo4jError as exc:
        return {"ok": False, "code": exc.code, "message": (exc.message or "")[:240]}


def cmd_facts() -> None:
    wait_file("ready")
    out = {}
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        # fact 1: the query type EXPLAIN reports
        stmts = {
            "MATCH (read)": "MATCH (n) RETURN count(n)",
            "CREATE (write)": "CREATE (n:Probe) RETURN n",
            "CALL db.labels()": "CALL db.labels()",
            "CALL dbms.listConfig()": "CALL dbms.listConfig()",
            "CALL dbms.setConfigValue": "CALL dbms.setConfigValue('db.transaction.timeout', '25s')",
            "SHOW TRANSACTIONS": "SHOW TRANSACTIONS",
            "TERMINATE TRANSACTIONS": "TERMINATE TRANSACTIONS 'neo4j-transaction-1'",
            "SHOW SETTINGS": "SHOW SETTINGS",
            "SHOW PROCEDURES": "SHOW PROCEDURES",
            "SHOW INDEXES": "SHOW INDEXES",
            "SHOW DATABASES": "SHOW DATABASES",
            "SHOW USERS": "SHOW USERS",
            "CREATE USER": "CREATE USER t40probe SET PASSWORD 'throw-away-1234' CHANGE NOT REQUIRED",
            "ALTER DATABASE READ ONLY": "ALTER DATABASE neo4j SET ACCESS READ ONLY",
            "USE system SHOW USERS": "USE system SHOW USERS",
        }
        out["explain_query_type"] = {}
        for label, q in stmts.items():
            e = {}
            for db in ("neo4j", "system"):
                e[db] = try_query(d, "EXPLAIN " + q, db)
            out["explain_query_type"][label] = e
        # fact 3: read-only only by restart
        out["readonly"] = {
            "setting": try_query(d, "SHOW SETTINGS YIELD name, value, isDynamic WHERE name = 'server.databases.read_only' "
                                    "RETURN name, value, isDynamic", "system"),
            "alter_database_read_only": try_query(d, "ALTER DATABASE neo4j SET ACCESS READ ONLY", "system"),
            "alter_database_read_write": try_query(d, "ALTER DATABASE neo4j SET ACCESS READ WRITE", "system"),
            "setConfigValue_read_only": try_query(d, "CALL dbms.setConfigValue('server.databases.read_only', 'neo4j')", "system"),
            "write_on_read_only_db": try_query(d, "CREATE (n:Probe) RETURN n"),
            "vector_write_procedure": try_query(d, "MATCH (n:Issuer) WITH n LIMIT 1 CALL db.create.setNodeVectorProperty(n, 'v', [1.0]) RETURN 1"),
            "create_user_on_system": try_query(d, "CREATE USER t40probe SET PASSWORD 'throw-away-1234' CHANGE NOT REQUIRED", "system"),
            "show_users_after": try_query(d, "SHOW USERS YIELD user RETURN collect(user) AS users", "system"),
            "drop_user": try_query(d, "DROP USER t40probe", "system"),
            "create_database": try_query(d, "CREATE DATABASE t40probe", "system"),
        }
        # fact 2 at run time (the L1 check proves it on the baked settings too)
        out["allowlist"] = {
            "dbms.listConfig": try_query(d, "CALL dbms.listConfig('db.transaction.timeout') YIELD name, value RETURN name, value", "system"),
            "dbms.queryJmx": try_query(d, "CALL dbms.queryJmx('java.lang:type=Memory') YIELD name RETURN name", "system"),
            "dbms.killConnections": try_query(d, "SHOW PROCEDURES YIELD name WHERE name = 'dbms.killConnections' RETURN name", "system"),
            "procedures_loaded": try_query(d, "SHOW PROCEDURES YIELD name RETURN collect(name) AS names", "system"),
        }
        # fact 4: logs. A failed query with a marker as parameter, a syntax error with a marker as
        # literal, a runtime error, a successful query with a marker; run.sh greps the volume.
        out["log_queries"] = {
            "runtime_error_marker_param": try_query(d, "MATCH (n:Issuer) WHERE n.id <> $p RETURN 1 / 0", params={"p": MARK_PARAM}),
            "syntax_error_marker_literal": try_query(d, f"MATCH (n:Issuer {{id: '{MARK_LITERAL}'}} RETURN n"),
            "ok_marker_param": try_query(d, "MATCH (n:Issuer) WHERE n.id = $p RETURN n", params={"p": MARK_OK}),
        }
        # fact 8: the tier of every algorithm used, in the pinned GDS version (gds.list)
        try:
            names = [r["name"] for r in d.execute_query("CALL gds.list() YIELD name RETURN name", database_="neo4j").records]
            used = ["gds.graph.project", "gds.graph.drop", "gds.fastRP.write", "gds.louvain.stream", "gds.leiden.stream",
                    "gds.wcc.stream", "gds.bfs.stream", "gds.shortestPath.dijkstra.stream", "gds.shortestPath.yens.stream",
                    "gds.similarity.jaccard", "gds.similarity.cosine", "gds.util.asNode"]
            tiers = {}
            for u in used:
                hits = [n for n in names if n == u or n.endswith("." + u.split("gds.", 1)[1])]
                tiers[u] = sorted(set(hits))
            out["tiers"] = {"used": tiers, "version": try_query(d, "RETURN gds.version() AS v")}
        except Neo4jError as exc:
            out["tiers"] = exc.code
        # fact 7: the estimate on a Cypher-aggregation projection, and on fictitious counts
        manifest = json.loads((IMPORT / "manifest.json").read_text())
        params = {"build": manifest["build_id"], "deny": manifest["deny_sample"], "g": "facts-est"}
        d.execute_query(PROJECT, params, database_="neo4j")
        out["estimate"] = {
            "on_cypher_aggregation_projection": try_query(d, "CALL gds.louvain.stream.estimate('facts-est', {concurrency: 1}) "
                                                             "YIELD nodeCount, relationshipCount, requiredMemory, bytesMax RETURN *"),
            "fictitious_counts": try_query(d, "CALL gds.louvain.stream.estimate({nodeCount: 17978, relationshipCount: 64044, "
                                              "nodeProjection: '*', relationshipProjection: '*'}, {concurrency: 1}) "
                                              "YIELD requiredMemory, bytesMax RETURN *"),
            "graph_list": try_query(d, "CALL gds.graph.list('facts-est') YIELD memoryUsage, sizeInBytes RETURN *"),
        }
        # fact 1, continued: what a READ access-mode session lets through (steward guard 3)
        read_mode = {}
        for label, q in (("SHOW TRANSACTIONS", "SHOW TRANSACTIONS"), ("TERMINATE TRANSACTIONS", "TERMINATE TRANSACTIONS 'neo4j-transaction-999999'"),
                         ("SHOW SETTINGS", "SHOW SETTINGS YIELD name RETURN count(*) AS c"),
                         ("CALL dbms.listConfig()", "CALL dbms.listConfig() YIELD name RETURN count(*) AS c"),
                         ("CALL dbms.killConnections([])", "CALL dbms.killConnections([])"),
                         ("SHOW PROCEDURES", "SHOW PROCEDURES YIELD name RETURN count(*) AS c")):
            try:
                with d.session(database="neo4j", default_access_mode=READ_ACCESS) as s_:
                    res = s_.run(q)
                    rows = list(res)
                    read_mode[label] = {"ok": True, "rows": len(rows), "query_type": res.consume().query_type}
            except Neo4jError as exc:
                read_mode[label] = {"ok": False, "code": exc.code, "message": (exc.message or "")[:200]}
        out["read_access_mode"] = read_mode
        d.execute_query("CALL gds.graph.drop('facts-est', false) YIELD graphName RETURN graphName", database_="neo4j")
    out["markers"] = [MARK_PARAM, MARK_LITERAL, MARK_OK]
    write_json("facts.json", out)
    log("facts written")


def cmd_timeout() -> None:
    """Fact 6, on a read-only server started with a short db.transaction.timeout (run.sh timeout)."""
    wait_file("ready")
    manifest = json.loads((IMPORT / "manifest.json").read_text())
    out = {}
    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        out["setting"] = try_query(d, "SHOW SETTINGS YIELD name, value WHERE name = 'db.transaction.timeout' RETURN value", "system")
        t = time.perf_counter()
        out["projection"] = try_query(d, PROJECT, params={"build": manifest["build_id"], "deny": manifest["deny_sample"], "g": "to-test"})
        out["projection"]["seconds"] = time.perf_counter() - t
        q = ("MATCH (a {id: 'eu-iss-000750'}), (z {id: 'eu-pf-000299'}) WHERE a.id <> $p CALL gds.shortestPath.yens.stream("
             "'to-test', {sourceNode: a, targetNode: z, k: $k, concurrency: 1}) YIELD index RETURN count(*) AS c")
        # Without a timeout (measured on the 25 s server): k 50 about 1.2 s, 200 about 3 s, 500 about 7.6 s.
        # Under the 5 s timeout: when does the caller get the answer, and is anything still running?
        out["yens_under_timeout"] = {}
        for k in (200, 500, 1000):
            t = time.perf_counter()
            r = try_query(d, q, params={"p": MARK_PARAM, "k": k})
            r["seconds"] = time.perf_counter() - t
            r["transactions_right_after"] = try_query(
                d, "SHOW TRANSACTIONS YIELD currentQuery, status, elapsedTime "
                   "WHERE currentQuery CONTAINS 'yens' AND NOT currentQuery CONTAINS 'SHOW' RETURN collect([status, toString(elapsedTime)]) AS t")
            out["yens_under_timeout"][str(k)] = r
            log("yens k", k, json.dumps({x: r.get(x) for x in ("ok", "code", "seconds")}))
        out["projection_after"] = try_query(d, "RETURN gds.graph.exists('to-test') AS exists")
        out["transactions_after"] = try_query(d, "SHOW TRANSACTIONS YIELD currentQuery, status RETURN collect(status) AS s", "neo4j")
        out["drop"] = try_query(d, "CALL gds.graph.drop('to-test', false) YIELD graphName RETURN graphName")
    out["markers"] = [MARK_PARAM]
    write_json("timeout.json", out)
    log("timeout fact written")


def cmd_determinism() -> None:
    """Fact 5, the cause: within one load, is FastRP (and Louvain, Leiden) the same twice, with the
    projection read by 1 thread and by the default 4? And which internal node ids did the import
    give (compared across loads by run.sh)?"""
    wait_file("ready")
    manifest = json.loads((IMPORT / "manifest.json").read_text())
    out = {}

    def digest(recs, key):
        h = hashlib.sha256()
        for r in recs:
            h.update(json.dumps([r["id"], r[key]]).encode())
        return h.hexdigest()

    with GraphDatabase.driver(URI, auth=AUTH, notifications_min_severity="OFF") as d:
        recs = d.execute_query("MATCH (n) RETURN n.id AS id, id(n) AS internal ORDER BY id", database_="neo4j").records
        out["import_internal_ids_sha256"] = digest(recs, "internal")
        out["import_internal_ids_in_id_order"] = all(recs[i]["internal"] < recs[i + 1]["internal"] for i in range(len(recs) - 1)
                                                     if recs[i]["id"][:6] == recs[i + 1]["id"][:6])
        fr = {k: v for k, v in FASTRP.items() if k not in ("writeConcurrency", "writeProperty")}
        for rc in (1, 4):
            for attempt in (1, 2):
                g = f"det-{rc}-{attempt}"
                d.execute_query("CALL gds.graph.project($g, $labels, {ALL: {type: '*', orientation: 'UNDIRECTED'}}, {readConcurrency: $rc}) "
                                "YIELD graphName RETURN graphName", {"g": g, "labels": manifest["labels"], "rc": rc}, database_="neo4j")
                recs = d.execute_query("CALL gds.fastRP.stream($g, $cfg) YIELD nodeId, embedding "
                                       "RETURN gds.util.asNode(nodeId).id AS id, embedding ORDER BY id", {"g": g, "cfg": fr},
                                       database_="neo4j").records
                out[f"fastrp_stream_readConcurrency{rc}_try{attempt}"] = digest(recs, "embedding")
                d.execute_query("CALL gds.graph.drop($g) YIELD graphName RETURN graphName", {"g": g}, database_="neo4j")
        recs = d.execute_query("MATCH (n) WHERE n.fastrp IS NOT NULL RETURN n.id AS id, n.fastrp AS embedding ORDER BY id",
                               database_="neo4j").records
        out["fastrp_written_at_load"] = digest(recs, "embedding")
        params = {"build": manifest["build_id"], "deny": manifest["deny_sample"]}
        for attempt in (1, 2):
            params["g"] = f"detc-{attempt}"
            d.execute_query(PROJECT, params, database_="neo4j")
            for name in ("louvain", "leiden", "wcc"):
                recs = d.execute_query(ALGORITHMS[name][0], params, database_="neo4j").records
                out[f"{name}_try{attempt}"] = partition_digest(recs)[0]
            d.execute_query("CALL gds.graph.drop($g) YIELD graphName RETURN graphName", {"g": params["g"]}, database_="neo4j")
    write_json("determinism.json", out)
    log("determinism:", json.dumps(out, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "gen":
        cmd_gen(sys.argv[sys.argv.index("--kind") + 1])
    elif cmd == "load":
        cmd_load(sys.argv[sys.argv.index("--kind") + 1])
    elif cmd == "algorithms":
        cmd_algorithms(sys.argv[sys.argv.index("--run") + 1])
    elif cmd == "steward":
        cmd_steward()
    elif cmd == "facts":
        cmd_facts()
    elif cmd == "timeout":
        cmd_timeout()
    elif cmd == "determinism":
        cmd_determinism()
    else:
        raise SystemExit(__doc__)
