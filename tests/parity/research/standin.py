"""A stand-in for the compiler's Cypher generator, for this agent's parity harness only.

Branches 47 and 48. The real generator is branch 43's (compiler/; generated-layout.md 4.4 "The
Cypher form" and 7.5). Until it is merged this file makes the same insertions on Research's
templates, so that the rewritten Cypher can be run on a real slot now; at integration the parity
suite (tests/parity/, branch 45) runs the compiler's own output, and the answers this file gives
(parity/expected.yaml) are the reference it can be compared with. It handles exactly the forms
Research's templates use; anything else raises.

  lookup(text, spec)            7.5 steps 3, 4, 7: the :Build match, the provenance columns, limit + 1
  traversal_step(text, spec)    the same, plus $deny on every node a MATCH names (step 5); limit
                                node_cap. The level-by-level loop is the supervisor's (neo4j_check.walk)
  size_count / projection / stream (spec, contract)
                                an algorithm template: the count of the size rule, the projection
                                from the deny-filtered input, the stream call and the mapping back,
                                with the answer columns of 4.4's table; scores and costs as scaled
                                integers at scale 3
"""

from __future__ import annotations

import re

BUILD_MATCH = ("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
               "wallScope: $_wall_scope, region: $_region})")
PROVENANCE = ("{v}.source AS _prov_source, {v}.validFrom AS _prov_valid_from, "
              "{v}.validTo AS _prov_valid_to, {v}.knownAt AS _prov_known_at")
_NODE = re.compile(r"\(\s*([a-z_][a-z0-9_]*)\s*[:){]")


def _strip(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if line.strip() and not line.strip().startswith("//"))


def _with_provenance(text: str, spec: dict) -> str:
    var = spec["result"].get("provenance_of")
    if not var or spec.get("aggregate"):
        return text
    head, sep, order = text.rpartition("\nORDER BY ")
    if not sep:
        raise ValueError("no ORDER BY")
    return f"{head},\n       {PROVENANCE.format(v=var)}\nORDER BY {order}"


def lookup(text: str, spec: dict) -> str:
    return f"{_with_provenance(BUILD_MATCH + chr(10) + _strip(text), spec)}\nLIMIT {int(spec['result']['limit']) + 1}"


def _deny_every_node(text: str) -> str:
    """$deny on every node variable each MATCH names: in its WHERE, or in a new one."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        if line.startswith("MATCH ") or line.startswith("OPTIONAL MATCH "):
            names = [n for n in dict.fromkeys(_NODE.findall(line)) if n != "_b"]
            if names:
                cond = " AND ".join(f"NOT {n}.id IN $deny" for n in names)
                if i + 1 < len(lines) and lines[i + 1].startswith("WHERE "):
                    out.append(f"WHERE ({lines[i + 1][6:]}) AND {cond}")
                    i += 1
                else:
                    out.append(f"WHERE {cond}")
        i += 1
    return "\n".join(out)


def traversal_step(text: str, spec: dict) -> str:
    body = _with_provenance(BUILD_MATCH + "\n" + _deny_every_node(_strip(text)), spec)
    return f"{body}\nLIMIT {int(spec['node_cap'])}"


# ------------------------------------------------------------------ algorithm templates


def _rel_type(curie: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", curie.split(":", 1)[1]).upper()


def _sub(spec: dict, contract: dict) -> dict:
    sub = contract["subgraphs"][spec["algorithm"]["subgraph"]]
    [label] = [c.split(":", 1)[1] for c in sub["classes"]]  # Research's subgraph types hold one class
    types = "|".join(_rel_type(r) for r in sub["relations"])
    return {"label": label, "types": types, "undirected": sub["orientation"] == "undirected", **sub}


def needs_projection(spec: dict) -> bool:
    return spec["algorithm"]["name"] in ("yens", "bfs", "dijkstra", "louvain", "leiden", "wcc")


def size_count(spec: dict, contract: dict) -> str:
    """The size rule (left-out item 24 (b)): what the projection would hold, counted first."""
    s = _sub(spec, contract)
    return (f"{BUILD_MATCH}\nMATCH (s:{s['label']}) WHERE NOT s.id IN $deny\nWITH count(s) AS nodes\n"
            f"OPTIONAL MATCH (a:{s['label']})-[r:{s['types']}]->(b:{s['label']}) "
            f"WHERE NOT a.id IN $deny AND NOT b.id IN $deny\nRETURN nodes, count(r) AS relationships")


def projection(spec: dict, contract: dict) -> str:
    """The Cypher-aggregation projection from the deny-filtered input, with the :Build match."""
    s = _sub(spec, contract)
    config = ", {undirectedRelationshipTypes: ['*']}" if s["undirected"] else ""
    weight = ", relationshipProperties: r {.weight}" if s.get("weight") else ""
    return (f"{BUILD_MATCH}\nMATCH (s:{s['label']}) WHERE NOT s.id IN $deny\n"
            f"OPTIONAL MATCH (s)-[r:{s['types']}]->(t:{s['label']}) WHERE NOT t.id IN $deny\n"
            f"WITH gds.graph.project($_graph, s, t, {{sourceNodeLabels: labels(s), targetNodeLabels: labels(t), "
            f"relationshipType: type(r){weight}}}{config}) AS g\n"
            f"RETURN g.nodeCount AS nodes, g.relationshipCount AS relationships")


def _scaled3(expr: str) -> str:
    """A float of GDS as a scaled integer at scale 3, rounded half up (no float reaches an envelope)."""
    return f"toInteger(floor({expr} * 1000 + 0.5))"


def _params(spec: dict) -> dict:
    return spec["algorithm"].get("parameters") or {}


def stream(spec: dict, contract: dict) -> str:
    name, limit = spec["algorithm"]["name"], int(spec["result"]["limit"]) + 1
    s = _sub(spec, contract)
    lab, types = s["label"], s["types"]
    if name == "yens":
        return (f"{BUILD_MATCH}\nMATCH (a:{lab} {{id: $source}}), (z:{lab} {{id: $target}})\n"
                f"WHERE NOT a.id IN $deny AND NOT z.id IN $deny\n"
                f"CALL gds.shortestPath.yens.stream($_graph, {{sourceNode: a, targetNode: z, k: {_params(spec)['k']}, "
                f"relationshipWeightProperty: 'weight', concurrency: 1}}) YIELD index, nodeIds, costs\n"
                f"UNWIND range(0, size(nodeIds) - 1) AS i\n"
                f"WITH index, i, gds.util.asNode(nodeIds[i]) AS n, costs[i] AS cost\n"
                f"WHERE NOT n.id IN $deny\n"
                f"RETURN index + 1 AS path, i AS step, n.id AS node, n.name AS node_name, {_scaled3('cost')} AS cost,\n"
                f"       {PROVENANCE.format(v='n')}\nORDER BY path, step\nLIMIT {limit}")
    if name in ("louvain", "leiden", "wcc"):
        call = {"louvain": "gds.louvain.stream", "leiden": "gds.leiden.stream", "wcc": "gds.wcc.stream"}[name]
        conf = ", ".join([f"{k}: {v}" for k, v in _params(spec).items()] + ["concurrency: 1"]
                         + (["randomSeed: 42"] if name == "leiden" else []))
        yield_ = "componentId AS communityId" if name == "wcc" else "communityId"
        return (f"{BUILD_MATCH}\nCALL {call}($_graph, {{{conf}}}) YIELD nodeId, {yield_}\n"
                f"WITH gds.util.asNode(nodeId) AS n, communityId WHERE NOT n.id IN $deny\n"
                f"WITH communityId, collect(n) AS members, min(n.id) AS community\n"
                f"UNWIND members AS member\n"
                f"RETURN community, member.id AS member, member.name AS member_name, size(members) AS community_size,\n"
                f"       {PROVENANCE.format(v='member')}\nORDER BY community, member\nLIMIT {limit}")
    k = min(int(_params(spec)["k"]), limit - 1) + 1
    if name == "jaccard":
        return (
                f"{BUILD_MATCH}\nMATCH (n:{lab} {{id: $node}}) WHERE NOT n.id IN $deny\n"
                f"OPTIONAL MATCH (n)-[:{types}]-(x:{lab}) WHERE NOT x.id IN $deny AND x <> n\n"
                f"WITH n, collect(DISTINCT x) AS near\n"
                f"WITH n, near, [x IN near | id(x)] AS mine\n"
                f"UNWIND near AS x\n"
                f"MATCH (x)-[:{types}]-(c:{lab}) WHERE NOT c.id IN $deny AND c <> n\n"
                f"WITH n, mine, collect(DISTINCT c) AS candidates\n"
                f"UNWIND candidates AS c\n"
                f"OPTIONAL MATCH (c)-[:{types}]-(m:{lab}) WHERE NOT m.id IN $deny AND m <> c\n"
                f"WITH n, mine, c, collect(DISTINCT id(m)) AS theirs\n"
                f"WITH n, c, gds.similarity.jaccard(mine, theirs) AS score\n"
                f"WHERE score > 0\n"
                f"RETURN n.id AS node, n.name AS node_name, c.id AS similar, c.name AS similar_name, "
                f"{_scaled3('score')} AS score,\n       {PROVENANCE.format(v='c')}\n"
                f"ORDER BY score DESC, similar\nLIMIT {k}")
    if name == "cosine":
        return (f"{BUILD_MATCH}\nMATCH (n:{lab} {{id: $node}}) WHERE NOT n.id IN $deny AND n._fastrp IS NOT NULL\n"
                f"MATCH (c:{lab}) WHERE c <> n AND NOT c.id IN $deny AND c._fastrp IS NOT NULL\n"
                f"WITH n, c, gds.similarity.cosine(n._fastrp, c._fastrp) AS score\n"
                f"RETURN n.id AS node, n.name AS node_name, c.id AS similar, c.name AS similar_name, "
                f"{_scaled3('score')} AS score,\n       {PROVENANCE.format(v='c')}\n"
                f"ORDER BY score DESC, similar\nLIMIT {k}")
    raise ValueError(f"no stand-in for the algorithm {name}")
