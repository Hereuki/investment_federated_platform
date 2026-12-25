"""Algorithm templates (generated-layout.md 4.4 "Algorithm templates", 7.5; drawing 07).

A team names an approved subgraph type of its contract (`contract.yaml`, `subgraphs`), the
algorithm and its parameters; the compiler writes every line of Cypher:

1. the count (the size rule, left-out item 24 (b)): the nodes and relationships the projection
   would hold, with the :Build match and $deny; for a similarity, every candidate node (above
   node_cap the supervisor refuses, so the stream's LIMIT node_cap never cuts) and the subgraph's
   relationships that touch one;
2. the projection: the Cypher-aggregation `gds.graph.project($_graph, ...)` from the deny-filtered
   input with the :Build match;
3. the estimate on the projection's real counts;
4. the stream call (`concurrency: 1`, `randomSeed: 42` where the algorithm takes one);
5. the mapping back: `gds.util.asNode`, then `NOT n.id IN $deny` again, then the answer columns.

`jaccard` and `cosine` are stream-only (owner's decision of 2026-12-25): the count, then the stream
alone, plain Cypher on the stored graph; `project` and `estimate` are null and no text names
$_graph.

The supervisor binds $_graph (unique per request), $_build_id, $_projection, $_wall_scope,
$_region, $deny and the declared parameters, and drops $_graph in `finally`. Nothing of the team's
is ever interpolated: labels and types come from the label map, numbers are checked integers.
"""

from __future__ import annotations

import re

from . import graphmap as gm
from .common import term_name

COMMUNITIES = ("louvain", "leiden", "wcc")
PATHS = ("bfs", "dijkstra", "yens")
SIMILARITY = ("jaccard", "cosine")
ALGORITHM_NAMES = COMMUNITIES + PATHS + SIMILARITY
ORIENTATIONS = ("undirected", "natural")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
DEFAULT_MAX_NODES = 17728          # caps.projection_max_nodes (generated-layout.md 5) until caps.yaml carries it (45)
DEFAULT_MAX_RELATIONSHIPS = 62520  # caps.projection_max_relationships, likewise
SCALE = 3                          # the scale of a score and of a path cost (4.4)
SEED = 42

# Per algorithm: the settings a team may set {name: (minimum, maximum, default)} and the caller's
# entity parameters (4.4, the table of algorithm.name).
SETTINGS = {
    "louvain": {"maxLevels": (1, 10, 10), "maxIterations": (1, 20, 10)},
    "leiden": {"maxLevels": (1, 10, 10)},
    "wcc": {},
    "bfs": {"maxDepth": (1, 20, 20)},
    "dijkstra": {},
    "yens": {"k": (1, 3, 3)},
    "jaccard": {"k": (1, 10, 10)},
    "cosine": {"k": (1, 10, 10)},
}
CALLER = {"louvain": (), "leiden": (), "wcc": (), "bfs": ("source", "target"), "dijkstra": ("source", "target"),
          "yens": ("source", "target"), "jaccard": ("node",), "cosine": ("node",)}
ANSWER = {  # the answer columns the compiler provides: name -> type
    "communities": {"member": "entity", "community": "entity", "community_size": "integer"},
    "bfs": {"step": "integer", "node": "entity"},
    "dijkstra": {"step": "integer", "node": "entity", "cost": "decimal"},
    "yens": {"path": "integer", "step": "integer", "node": "entity", "cost": "decimal"},
    "similarity": {"node": "entity", "similar": "entity", "score": "decimal"},
}
SUBJECT = {"communities": "member", "bfs": "node", "dijkstra": "node", "yens": "node", "similarity": "similar"}


def family(algorithm: str) -> str:
    if algorithm in COMMUNITIES:
        return "communities"
    if algorithm in SIMILARITY:
        return "similarity"
    return algorithm


def caps_limits(caps: dict) -> tuple[int, int]:
    caps = caps or {}
    return (int(caps.get("projection_max_nodes", DEFAULT_MAX_NODES)),
            int(caps.get("projection_max_relationships", DEFAULT_MAX_RELATIONSHIPS)))


# --- Subgraph types and defining relations (contract.yaml, 4.2) ----------------------------------


def check_subgraphs(view, contract: dict, projection: dict, caps: dict) -> list:
    out = []
    items = contract.get("subgraphs")
    if items is None:
        return out
    if not isinstance(items, dict):
        return [("algorithm_rule", "subgraphs is a map: name -> {classes, relations, weight, orientation, size_rule}")]
    weights = {term_name(e.get("relation")): (e.get("weight") or {}) for e in projection.get("edges") or []}
    max_nodes, max_rels = caps_limits(caps)
    for name, item in sorted(items.items()):
        where = f"subgraphs: {name}"
        if not isinstance(name, str) or not NAME_RE.match(name) or not isinstance(item, dict):
            out.append(("algorithm_rule", f"{where}: a snake_case name and a map"))
            continue
        unknown = set(item) - {"classes", "relations", "weight", "orientation", "size_rule"}
        if unknown:
            out.append(("algorithm_rule", f"{where}: unknown keys {sorted(unknown)}"))
        classes = [term_name(c) for c in item.get("classes") or []]
        relations = [term_name(r) for r in item.get("relations") or []]
        if not classes:
            out.append(("algorithm_rule", f"{where}: classes names at least one class"))
        for cls in classes:
            if cls not in view.classes:
                out.append(("term_outside_contract", f"{where}: ifp:{cls} is not a class of the contract"))
        for relation in relations:
            if relation not in view.relations:
                out.append(("term_outside_contract", f"{where}: ifp:{relation} is not a relation of the contract"))
                continue
            rel = view.onto.relations[relation]
            if rel.domain not in classes or rel.range not in classes:
                out.append(("algorithm_rule", f"{where}: ifp:{relation} ends outside the subgraph's classes"))
        if not isinstance(item.get("weight", False), bool):
            out.append(("algorithm_rule", f"{where}: weight is true or false"))
        elif item.get("weight") and any(r not in weights or not weights[r] for r in relations):
            out.append(("algorithm_rule", f"{where}: weight: true needs a weight in the projection for every relation"))
        if item.get("orientation", "undirected") not in ORIENTATIONS:
            out.append(("algorithm_rule", f"{where}: orientation is undirected or natural"))
        rule = item.get("size_rule", {})
        if not isinstance(rule, dict) or set(rule) - {"max_nodes", "max_relationships"}:
            out.append(("algorithm_rule", f"{where}: size_rule is {{max_nodes, max_relationships}}"))
            continue
        for key, ceiling in (("max_nodes", max_nodes), ("max_relationships", max_rels)):
            value = rule.get(key, ceiling)
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= ceiling:
                out.append(("algorithm_rule", f"{where}: size_rule.{key} is a whole number from 1 to {ceiling} "
                                              f"(caps.projection_{key})"))
    return out


def check_defining_relations(view, contract: dict) -> list:
    out = []
    items = contract.get("defining_relations")
    if items is None:
        return out
    if not isinstance(items, list):
        return [("deny_expansion_rule", "defining_relations is a list of {relation, deny}")]
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) != {"relation", "deny"}:
            out.append(("deny_expansion_rule", f"defining_relations {number}: {{relation, deny}}"))
            continue
        if term_name(item["relation"]) not in view.relations:
            out.append(("deny_expansion_rule", f"defining_relations {number}: {item['relation']} is not a relation of "
                                               "the contract"))
        if item["deny"] not in ("subject", "object"):
            out.append(("deny_expansion_rule", f"defining_relations {number}: deny is subject or object"))
    return out


def size_rule(sub: dict, caps: dict) -> dict:
    max_nodes, max_rels = caps_limits(caps)
    rule = sub.get("size_rule") or {}
    return {"max_nodes": min(int(rule.get("max_nodes", max_nodes)), max_nodes),
            "max_relationships": min(int(rule.get("max_relationships", max_rels)), max_rels)}


# --- Template rules ------------------------------------------------------------------------------


def check(view, operation: str, spec: dict, contract: dict, caps: dict) -> list:
    """The rules of an algorithm template (a .yaml with no query file)."""
    out = []
    if spec.get("operation") != operation:
        out.append(("parameter_mismatch", f"operation is {spec.get('operation')!r}, the file is {operation}.yaml"))
    for key in ("summary", "result", "parameters", "aggregate"):
        if key not in spec:
            out.append(("parameter_mismatch", f"the .yaml file needs the key {key}"))
    if out:
        return out
    if spec.get("kind") != "algorithm":
        return [("pattern_kind", "a template without .rq or .cypher has kind: algorithm")]
    if spec.get("aggregate"):
        out.append(("aggregate_rule", "an algorithm template is never a total"))
    block = spec.get("algorithm")
    if not isinstance(block, dict):
        return out + [("algorithm_rule", "an algorithm template has an algorithm block (name, subgraph, parameters)")]
    unknown = set(block) - {"name", "subgraph", "parameters"}
    if unknown:
        out.append(("algorithm_rule", f"algorithm: unknown keys {sorted(unknown)}"))
    name = block.get("name")
    if name not in ALGORITHM_NAMES:
        return out + [("algorithm_rule", f"algorithm.name {name!r} is not one of {', '.join(ALGORITHM_NAMES)}")]
    sub = (contract.get("subgraphs") or {}).get(block.get("subgraph"))
    if not isinstance(sub, dict):
        return out + [("algorithm_rule", f"algorithm.subgraph {block.get('subgraph')!r} is not an approved subgraph "
                                         "type of the contract")]
    if name in ("dijkstra", "yens") and not sub.get("weight"):
        out.append(("algorithm_rule", f"{name} runs on a weighted subgraph (weight: true)"))
    settings = block.get("parameters") or {}
    if not isinstance(settings, dict):
        return out + [("algorithm_rule", "algorithm.parameters is a map")]
    for key, value in settings.items():
        if key not in SETTINGS[name]:
            out.append(("algorithm_rule", f"algorithm.parameters: {key} is not a setting of {name} "
                                          f"({', '.join(SETTINGS[name]) or 'it has none'})"))
            continue
        low, high, _ = SETTINGS[name][key]
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            out.append(("algorithm_rule", f"algorithm.parameters: {key} is a whole number from {low} to {high}"))
    max_nodes, _ = caps_limits(caps)
    cap = spec.get("node_cap")
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= max_nodes:
        out.append(("algorithm_rule", f"node_cap is set, a whole number from 1 to {max_nodes} (caps.projection_max_nodes)"))
    classes = [term_name(c) for c in sub.get("classes") or []]
    params = {p.get("name"): p for p in spec.get("parameters") or []}
    if set(params) != set(CALLER[name]):
        out.append(("parameter_mismatch", f"{name} takes exactly the parameters {list(CALLER[name]) or 'none'}"))
    for pname in CALLER[name]:
        p = params.get(pname)
        if p is None:
            continue
        if p.get("type") != "entity" or term_name(p.get("class")) not in classes:
            out.append(("parameter_mismatch", f"the parameter {pname} is an entity of a class of the subgraph"))
    result = spec["result"]
    subject = result.get("subject") or {}
    fam = family(name)
    answer = ANSWER[fam]
    if subject.get("var") != SUBJECT[fam]:
        out.append(("subject_class", f"result.subject.var of a {name} template is {SUBJECT[fam]}"))
    if term_name(subject.get("class")) not in classes:
        out.append(("subject_class", f"result.subject: {subject.get('class')} is not a class of the subgraph"))
    if result.get("provenance_of", SUBJECT[fam]) != SUBJECT[fam]:
        out.append(("parameter_mismatch", f"result.provenance_of of a {name} template is {SUBJECT[fam]}"))
    if name in SIMILARITY and "node" in params and term_name(params["node"].get("class")) != term_name(subject.get("class")):
        out.append(("subject_class", "a similarity compares nodes of one class: node and the subject share it"))
    for column in result.get("columns") or []:
        if column.get("var") not in answer or column.get("name") != column.get("var") \
                or column.get("type") != answer[column.get("var")]:
            out.append(("algorithm_rule", f"column {column.get('name')}: the answer columns of {name} are "
                                          + ", ".join(f"{k} ({v})" for k, v in answer.items())))
    names = set(answer) | {f"{c}_name" for c, t in answer.items() if t == "entity"}
    for where, sentence in (("result.statement", result.get("statement", "")), ("result.subject.label", subject.get("label", ""))):
        for placeholder in re.findall(r"\{([^{}]*)\}", sentence):
            if placeholder not in names:
                out.append(("parameter_mismatch", f"{where}: {{{placeholder}}} is not returned by {name}"))
    limit = result.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        out.append(("parameter_mismatch", "result.limit is a whole number of at least 1"))
    return out


# --- Compiled Cypher -----------------------------------------------------------------------------

BUILD = ("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, "
         "region: $_region})")
PROV = ("{v}.source AS _prov_source, {v}.validFrom AS _prov_valid_from, {v}.validTo AS _prov_valid_to, "
        "{v}.knownAt AS _prov_known_at")
UNION = "reduce(_w = [], _y IN {nodes} | _w + [_z IN _y.walls WHERE NOT _z IN _w]) AS _prov_walls"


def _labels_test(var: str, classes: list) -> str:
    return "(" + " OR ".join(f"{var}:{gm.label(c)}" for c in sorted(classes)) + ")"


def _types(relations: list) -> str:
    return "|".join(gm.rel_type(r) for r in sorted(relations))


def _config(items: dict) -> str:
    return "{" + ", ".join(f"{k}: {v}" for k, v in items.items()) + "}"


def _name_of(cls: str, view, var: str, alias: str) -> str:
    """`<var>.name AS <alias>_name` when the contract has a name for the class."""
    return f", {var}.name AS {alias}_name" if view is not None and "name" in view.has(cls) else ""


def compile_algorithm(spec: dict, contract: dict, caps: dict, view=None) -> dict:
    block = spec["algorithm"]
    name = block["name"]
    sub = contract["subgraphs"][block["subgraph"]]
    weighted = bool(sub.get("weight"))
    classes = [term_name(c) for c in sub["classes"]]
    relations = [term_name(r) for r in sub.get("relations") or []]
    undirected = sub.get("orientation", "undirected") == "undirected"
    result = spec["result"]
    cls = term_name(result["subject"]["class"])
    label = gm.label(cls)
    limit = int(result["limit"]) + 1
    node_cap = int(spec["node_cap"])
    given = block.get("parameters") or {}
    values = {key: int(given.get(key, default)) for key, (_, _, default) in SETTINGS[name].items()}
    config = {"concurrency": 1}
    if name == "louvain":
        config.update(maxLevels=values["maxLevels"], maxIterations=values["maxIterations"])
    if name == "leiden":
        config.update(maxLevels=values["maxLevels"], randomSeed=SEED)
    if name == "bfs":
        config["maxDepth"] = values["maxDepth"]
    if name == "yens":
        config["k"] = values["k"]
    if weighted and name in ("louvain", "leiden", "dijkstra", "yens"):
        config["relationshipWeightProperty"] = "'weight'"
    fam = family(name)
    count = project = estimate = None
    if fam == "similarity":
        # The size rule of a stream-only similarity: every candidate (a node of the subject's class
        # outside $deny; with an embedding for cosine), the given node included, so above node_cap
        # the supervisor refuses (413) and the stream's LIMIT node_cap never cuts; and the
        # relationships of the subgraph that touch one, both ends outside $deny, each counted once.
        embedded = f" AND c.{gm.EMBEDDING_KEY} IS NOT NULL" if name == "cosine" else ""
        count = "\n".join([
            BUILD,
            f"MATCH (c:{label}) WHERE NOT c.id IN $deny{embedded}",
            "WITH count(c) AS nodes",
            f"OPTIONAL MATCH (s)-[r:{_types(relations)}]->(t) WHERE (s:{label} OR t:{label}) AND "
            f"{_labels_test('s', classes)} AND {_labels_test('t', classes)} AND NOT s.id IN $deny AND NOT t.id IN $deny",
            "RETURN nodes, count(r) AS relationships",
        ])
    else:
        factor = " * 2" if undirected else ""
        count = "\n".join([
            BUILD,
            f"MATCH (s) WHERE {_labels_test('s', classes)} AND NOT s.id IN $deny",
            "WITH count(s) AS nodes",
            f"OPTIONAL MATCH (s)-[r:{_types(relations)}]->(t) WHERE {_labels_test('s', classes)} AND "
            f"{_labels_test('t', classes)} AND NOT s.id IN $deny AND NOT t.id IN $deny",
            f"RETURN nodes, count(r){factor} AS relationships",
        ])
        weight = ", relationshipProperties: r {.weight}" if weighted else ""
        direction = ", {undirectedRelationshipTypes: ['*']}" if undirected else ""
        project = "\n".join([
            BUILD,
            f"MATCH (s) WHERE {_labels_test('s', classes)} AND NOT s.id IN $deny",
            f"OPTIONAL MATCH (s)-[r:{_types(relations)}]->(t) WHERE {_labels_test('t', classes)} AND NOT t.id IN $deny",
            "WITH gds.graph.project($_graph, s, t, {sourceNodeLabels: labels(s), targetNodeLabels: labels(t), "
            f"relationshipType: type(r){weight}}}{direction}) AS g",
            "RETURN g.graphName AS graph, g.nodeCount AS nodes, g.relationshipCount AS relationships",
        ])
    procedure = {"louvain": "gds.louvain.stream", "leiden": "gds.leiden.stream", "wcc": "gds.wcc.stream",
                 "bfs": "gds.bfs.stream", "dijkstra": "gds.shortestPath.dijkstra.stream",
                 "yens": "gds.shortestPath.yens.stream"}.get(name)
    params = {p["name"]: p for p in spec.get("parameters") or []}

    def ends(names):
        patterns = ", ".join(f"({n[0]}:{gm.label(term_name(params[n]['class']))} {{id: ${n}}})" for n in names)
        return f"MATCH {patterns} WHERE " + " AND ".join(f"NOT {n[0]}.id IN $deny" for n in names)

    if fam == "communities":
        estimate = (f"CALL {procedure}.estimate($_graph, {_config(config)}) "
                    "YIELD requiredMemory, bytesMax RETURN requiredMemory, bytesMax")
        yield_ = "componentId AS communityId" if name == "wcc" else "communityId"
        stream = "\n".join([
            BUILD,
            f"CALL {procedure}($_graph, {_config(config)}) YIELD nodeId, {yield_}",
            "WITH gds.util.asNode(nodeId) AS n, communityId",
            f"WHERE n:{label} AND NOT n.id IN $deny",
            "WITH communityId, collect(n) AS members, min(n.id) AS community",
            "UNWIND members AS n",
            f"RETURN n.id AS member, community, size(members) AS community_size{_name_of(cls, view, 'n', 'member')}, "
            f"{PROV.format(v='n')}, {UNION.format(nodes='members')}",
            f"ORDER BY community, member LIMIT {limit}",
        ])
    elif fam in PATHS:
        call = {"sourceNode": "s", "targetNode": "t", **config}
        if name == "bfs":
            call = {"sourceNode": "s", "targetNodes": "[t]", **config}
        cost = name != "bfs"
        yields = "index, nodeIds, costs" if cost else "nodeIds"
        estimate = "\n".join([BUILD, ends(("source", "target")),
                              f"CALL {procedure}.estimate($_graph, {_config(call)}) "
                              "YIELD requiredMemory, bytesMax RETURN requiredMemory, bytesMax"])
        path = "index + 1 AS path, " if name == "yens" else ""
        costs = f", toInteger(round(costs[step] * {10 ** SCALE})) AS cost" if cost else ""
        keep = "index, nodeIds, costs" if cost else "nodeIds"
        stream = "\n".join([
            BUILD, ends(("source", "target")),
            f"CALL {procedure}($_graph, {_config(call)}) YIELD {yields}",
            f"WITH s, t, {keep}, [x IN nodeIds | gds.util.asNode(x)] AS way",
            "WHERE all(n IN way WHERE NOT n.id IN $deny)",
            "UNWIND range(0, size(way) - 1) AS step",
            f"WITH s, t, {keep}, way, step, way[step] AS n",
            f"RETURN {path}step, n.id AS node{costs}{_name_of(cls, view, 'n', 'node')}, {PROV.format(v='n')}, "
            f"{UNION.format(nodes='way')}",
            f"ORDER BY {'path, ' if name == 'yens' else ''}step LIMIT {limit}",
        ])
    elif name == "jaccard":
        k = values["k"]
        others = _labels_test("x", classes)
        stream = "\n".join([
            BUILD,
            f"MATCH (a:{label} {{id: $node}}) WHERE NOT a.id IN $deny",
            # Each neighbour once (RETURN DISTINCT): a pair linked both ways, or by two types, is one
            # neighbour, so the score is shared neighbours over the neighbours either has (CMP-65).
            f"WITH a, COLLECT {{ MATCH (a)-[:{_types(relations)}]-(x) WHERE NOT a.id IN $deny AND {others} "
            "AND NOT x.id IN $deny "
            "RETURN DISTINCT id(x) } AS na",
            f"MATCH (c:{label}) WHERE c <> a AND NOT c.id IN $deny",
            f"WITH a, na, c ORDER BY c.id LIMIT {node_cap}",
            f"WITH a, na, c, COLLECT {{ MATCH (c)-[:{_types(relations)}]-(x) WHERE NOT c.id IN $deny AND {others} "
            "AND NOT x.id IN $deny "
            "RETURN DISTINCT id(x) } AS nc",
            "WITH a, c, gds.similarity.jaccard(na, nc) AS jaccard WHERE jaccard > 0",
            f"RETURN a.id AS node, c.id AS similar, toInteger(round(jaccard * {10 ** SCALE})) AS score"
            f"{_name_of(cls, view, 'c', 'similar')}, {PROV.format(v='c')}, {UNION.format(nodes='[a, c]')}",
            f"ORDER BY score DESC, similar LIMIT {min(k, limit - 1) + 1}",
        ])
    else:
        k = values["k"]
        key = gm.EMBEDDING_KEY
        stream = "\n".join([
            BUILD,
            f"MATCH (a:{label} {{id: $node}}) WHERE NOT a.id IN $deny AND a.{key} IS NOT NULL",
            f"MATCH (c:{label}) WHERE c <> a AND NOT c.id IN $deny AND c.{key} IS NOT NULL",
            f"WITH a, c ORDER BY c.id LIMIT {node_cap}",
            f"WITH a, c, gds.similarity.cosine(a.{key}, c.{key}) AS cosine",
            f"RETURN a.id AS node, c.id AS similar, toInteger(round(cosine * {10 ** SCALE})) AS score"
            f"{_name_of(cls, view, 'c', 'similar')}, {PROV.format(v='c')}, {UNION.format(nodes='[a, c]')}",
            f"ORDER BY score DESC, similar LIMIT {min(k, limit - 1) + 1}",
        ])
    member = {
        "concurrency": 1, "count": count, "estimate": estimate,
        "max_iterations": values.get("maxIterations"), "max_levels": values.get("maxLevels"),
        "name": name, "parameters": dict(sorted(values.items())), "project": project,
        "random_seed": SEED, "stream": stream, "subgraph": block["subgraph"],
    }
    marks = ["derived", "model-derived"] if name == "cosine" else ["derived"]
    return {"algorithm": member, "marks": marks, "node_cap": node_cap, "size_rule": size_rule(sub, caps),
            "columns": columns(name, result), "subject_var": SUBJECT[fam]}


def columns(name: str, result: dict) -> list:
    """The compiled columns: the team's (a subset of the answer columns), or every answer column."""
    answer = ANSWER[family(name)]
    chosen = [c["var"] for c in result.get("columns") or []] or list(answer)
    out = []
    for column in chosen:
        item = {"name": column, "type": answer[column], "var": column}
        if answer[column] == "decimal":
            item["scale"] = SCALE
        out.append(item)
    return out
