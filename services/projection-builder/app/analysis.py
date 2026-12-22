"""Steps 2 to 4 of a build, computed from the build's own rows (api/projection-builder.md, 5).

Pure functions over the selected rows; nothing here reads or writes a database. Every result
is deterministic: inputs are sorted by id and the iteration counts are fixed (PageRank: damping
0.85, 50 iterations; label propagation: 20 rounds in id order).

The selected rows:

    data.nodes[<n_table>][<id>]          -> {column: value, ..., walls, residency, valid_from, ...}
    data.edges[<e_table>][(src, dst)]    -> {attribute: value, ..., weight, walls, residency, ...}

A derived row (reach_, d_, score) carries the union of the walls of every row it was computed
from ("inherit the strictest wall"), so it can never carry a wall the build does not hold, and
its residency is the cell's region when any of those rows is resident, else GLOBAL.
"""

from __future__ import annotations

import datetime
import decimal
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from ifp_common import clock
from ifp_common.decimals import fixed

from app.generated import PLACEHOLDER, local, relation_edge, snake

PAGERANK_DAMPING = 0.85
PAGERANK_ITERATIONS = 50
COMMUNITY_ROUNDS = 20
MIN_NAME_LENGTH = 4


@dataclass
class Data:
    nodes: dict = field(default_factory=dict)
    edges: dict = field(default_factory=dict)
    series: list = field(default_factory=list)
    edges_left_out: int = 0


def node_class(table: str) -> str:
    """n_risk_factor -> risk_factor (the class in snake_case)."""
    return table[2:]


def union(*wall_lists) -> list[str]:
    out: set[str] = set()
    for walls in wall_lists:
        out.update(walls or [])
    return sorted(out)


def residency(region: str, *rows) -> str:
    return region if any((row or {}).get("residency", "GLOBAL") != "GLOBAL" for row in rows) else "GLOBAL"


# ------------------------------------------------------------------ step 1 (rest): ends of edges


def drop_loose_edges(plan: dict, data: Data) -> int:
    """An edge whose source or target node was not selected is left out (counted)."""
    left = 0
    for edge in plan["edges"]:
        rows = data.edges.get(edge["build_table"], {})
        sources, targets = data.nodes.get(edge["from"], {}), data.nodes.get(edge["to"], {})
        for key in [k for k in rows if k[0] not in sources or k[1] not in targets]:
            del rows[key]
            left += 1
    data.edges_left_out += left
    return left


# ------------------------------------------------------------------ step 2: weight


def _decimal(value) -> decimal.Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        return decimal.Decimal(repr(value))
    try:
        return decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


def weigh(plan: dict, data: Data) -> None:
    """Set `weight` on every edge row: constant, attribute x scale, or 1."""
    for edge in plan["edges"]:
        rule = edge.get("weight") or {}
        for (src, dst), row in data.edges.get(edge["build_table"], {}).items():
            value = None
            if rule.get("kind") == "constant":
                value = _decimal(rule["value"])
            elif rule.get("kind") == "attribute":
                if rule["table"] == edge["build_table"]:
                    source = row
                elif rule["table"] == edge["from"]:
                    source = data.nodes[edge["from"]][src]
                else:
                    source = data.nodes[edge["to"]][dst]
                raw = _decimal(source.get(rule["column"]))
                value = raw * _decimal(rule["scale"]) if raw is not None else None
            row["weight"] = float(value) if value is not None else 1.0


# ------------------------------------------------------------------ step 3: chains


def _step_rows(plan_edges: dict, data: Data, step: dict):
    """(from table, to table, adjacency {node: [(next, edge row)]}) of one step of a path."""
    edge = plan_edges[step["edge"]]
    adjacency = defaultdict(list)
    for (src, dst), row in sorted(data.edges.get(step["edge"], {}).items()):
        if step["reverse"]:
            adjacency[dst].append((src, row))
        else:
            adjacency[src].append((dst, row))
    begin, end = (edge["to"], edge["from"]) if step["reverse"] else (edge["from"], edge["to"])
    return begin, end, adjacency


def _combine(how: str, left: float, right: float) -> float:
    if how == "product":
        return left * right
    if how == "min":
        return min(left, right)
    if how == "max":
        return max(left, right)
    return left + right


def reach(plan: dict, data: Data, region: str) -> dict[str, list[dict]]:
    """reach_<chain>: for each start node, every node reached in 1 .. depth steps.

    Several paths to the same pair: the shortest depth is kept; of the paths of that depth,
    `path_weight` is the largest; `walls` is the union over those paths (every node and edge
    row on them, the start node included)."""
    plan_edges = {e["build_table"]: e for e in plan["edges"]}
    out: dict[str, list[dict]] = {}
    for chain in plan["chains"]:
        steps = chain["steps"][: chain["depth"]]
        layers = [_step_rows(plan_edges, data, step) for step in steps]
        start_table = layers[0][0]
        rows: dict[tuple, dict] = {}
        for start in sorted(data.nodes.get(start_table, {})):
            start_row = data.nodes[start_table][start]
            frontier = [(start, None, list(start_row.get("walls") or []), [start_row])]
            for depth, (_, end_table, adjacency) in enumerate(layers, start=1):
                following = []
                for node, weight, walls, used in frontier:
                    for nxt, edge_row in adjacency.get(node, []):
                        nxt_row = data.nodes.get(end_table, {}).get(nxt)
                        if nxt_row is None:
                            continue
                        w = edge_row.get("weight", 1.0)
                        path_weight = w if weight is None else _combine(chain["combine"], weight, w)
                        path_walls = union(walls, edge_row.get("walls"), nxt_row.get("walls"))
                        path_used = used + [edge_row, nxt_row]
                        following.append((nxt, path_weight, path_walls, path_used))
                        key = (start, nxt)
                        seen = rows.get(key)
                        if seen is None or depth < seen["depth"]:
                            rows[key] = {"src_id": start, "dst_id": nxt, "depth": depth, "path_weight": path_weight,
                                         "walls": path_walls, "_res": residency(region, *path_used)}
                        elif depth == seen["depth"]:
                            seen["path_weight"] = max(seen["path_weight"], path_weight)
                            seen["walls"] = union(seen["walls"], path_walls)
                            if residency(region, *path_used) != "GLOBAL":
                                seen["_res"] = region
                frontier = following
        out[chain["table"]] = [rows[key] for key in sorted(rows)]
    return out


# ------------------------------------------------------------------ step 3: derived edges


def derived_edges(plan: dict, data: Data, reached: dict[str, list[dict]], region: str) -> dict[str, list[dict]]:
    """d_<name>: similarity between the nodes of `between` over their neighbours by `via`
    (the nodes the chain reaches at its full depth); the `top_k` best per node."""
    chains = {c["table"]: c for c in plan["chains"]}
    out: dict[str, list[dict]] = {}
    for item in plan["derived_edges"]:
        depth = chains[item["via"]]["depth"]
        neighbours: dict[str, set] = defaultdict(set)
        used_walls: dict[str, list] = defaultdict(list)
        resident: dict[str, bool] = defaultdict(bool)
        for row in reached.get(item["via"], []):
            if row["depth"] == depth:
                neighbours[row["src_id"]].add(row["dst_id"])
                used_walls[row["src_id"]] = union(used_walls[row["src_id"]], row["walls"])
                resident[row["src_id"]] = resident[row["src_id"]] or row.get("_res", "GLOBAL") != "GLOBAL"
        ids = sorted(data.nodes.get(item["between"], {}))
        rows = []
        for a in ids:
            scored = []
            for b in ids:
                if a == b:
                    continue
                left, right = neighbours.get(a, set()), neighbours.get(b, set())
                shared = len(left & right)
                if shared == 0:
                    continue
                if item["algorithm"] == "jaccard":
                    value = shared / len(left | right)
                elif item["algorithm"] == "cosine":
                    value = shared / math.sqrt(len(left) * len(right))
                else:
                    value = float(shared)
                scored.append((-value, b, value))
            scored.sort()
            for _, b, value in scored[: item["top_k"]]:
                node_a, node_b = data.nodes[item["between"]][a], data.nodes[item["between"]][b]
                walls = union(used_walls[a], used_walls[b], node_a.get("walls"), node_b.get("walls"))
                res = region if (resident[a] or resident[b]) else residency(region, node_a, node_b)
                rows.append({"src_id": a, "dst_id": b, "score": round(value, 12), "method": item["algorithm"],
                             "walls": walls, "residency": res})
        out[item["table"]] = rows
    return out


# ------------------------------------------------------------------ step 3: scores


def _graph(score: dict, data: Data, plan_edges: dict):
    nodes: dict[tuple, dict] = {}
    arcs = []
    for table in score["edges"]:
        edge = plan_edges[table]
        for (src, dst), row in sorted(data.edges.get(table, {}).items()):
            a, b = (edge["from"], src), (edge["to"], dst)
            nodes[a] = data.nodes[edge["from"]][src]
            nodes[b] = data.nodes[edge["to"]][dst]
            arcs.append((a, b, float(row.get("weight", 1.0)), row))
    return nodes, arcs


def _components(keys, arcs) -> dict[tuple, int]:
    parent = {k: k for k in keys}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, _, _ in arcs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return {k: find(k) for k in keys}


def pagerank(keys: list, arcs: list) -> dict:
    """Weighted PageRank over directed arcs: damping 0.85, 50 iterations, uniform start; the
    rank of a node without out-arcs is spread over every node."""
    n = len(keys)
    if n == 0:
        return {}
    out_weight = defaultdict(float)
    incoming = defaultdict(list)
    for a, b, w, _ in arcs:
        w = max(w, 0.0)
        out_weight[a] += w
        incoming[b].append((a, w))
    rank = {k: 1.0 / n for k in keys}
    for _ in range(PAGERANK_ITERATIONS):
        dangling = sum(rank[k] for k in keys if out_weight[k] <= 0)
        new = {}
        for k in keys:
            flow = sum(rank[a] * w / out_weight[a] for a, w in incoming[k] if out_weight[a] > 0)
            new[k] = (1 - PAGERANK_DAMPING) / n + PAGERANK_DAMPING * (flow + dangling / n)
        rank = new
    return rank


def degree(keys: list, arcs: list) -> dict:
    """Number of arcs at each node, in and out."""
    count = {k: 0 for k in keys}
    for a, b, _, _ in arcs:
        count[a] += 1
        count[b] += 1
    return {k: float(v) for k, v in count.items()}


def community(keys: list, arcs: list) -> dict:
    """Label propagation, undirected, 20 rounds over the nodes in id order: each node takes the
    label most of its neighbours hold (ties: the smallest label). Communities are numbered from 1
    in the order of their first node."""
    neighbours = defaultdict(list)
    for a, b, _, _ in arcs:
        neighbours[a].append(b)
        neighbours[b].append(a)
    label = {k: i for i, k in enumerate(keys)}
    for _ in range(COMMUNITY_ROUNDS):
        changed = False
        for k in keys:
            if not neighbours[k]:
                continue
            counts = defaultdict(int)
            for other in neighbours[k]:
                counts[label[other]] += 1
            best = min(counts, key=lambda lab: (-counts[lab], lab))
            if best != label[k]:
                label[k] = best
                changed = True
        if not changed:
            break
    number: dict[int, int] = {}
    for k in keys:
        number.setdefault(label[k], len(number) + 1)
    return {k: float(number[label[k]]) for k in keys}


METRIC_FUNCTIONS = {"pagerank": pagerank, "degree": degree, "community": community}


def scores(plan: dict, data: Data, region: str) -> list[dict]:
    """The `score` table: one row per (metric, node class, node id) of the listed nodes;
    `rank` 1 = highest value (ties: smaller id first)."""
    plan_edges = {e["build_table"]: e for e in plan["edges"]}
    rows: dict[tuple, dict] = {}
    for score in plan["scores"]:
        nodes, arcs = _graph(score, data, plan_edges)
        keys = sorted(nodes)
        values = METRIC_FUNCTIONS[score["metric"]](keys, arcs)
        component = _components(keys, arcs)
        walls_of: dict[tuple, list] = defaultdict(list)
        res_of: dict[tuple, bool] = defaultdict(bool)
        for k in keys:
            walls_of[component[k]] = union(walls_of[component[k]], nodes[k].get("walls"))
            res_of[component[k]] = res_of[component[k]] or nodes[k].get("residency", "GLOBAL") != "GLOBAL"
        for a, _, _, row in arcs:
            walls_of[component[a]] = union(walls_of[component[a]], row.get("walls"))
            res_of[component[a]] = res_of[component[a]] or row.get("residency", "GLOBAL") != "GLOBAL"
        if score["metric"] == "degree":
            # A degree depends on the node and its own arcs only.
            walls_of, res_of = {}, {}
            for k in keys:
                walls_of[k] = list(nodes[k].get("walls") or [])
                res_of[k] = nodes[k].get("residency", "GLOBAL") != "GLOBAL"
            for a, b, _, row in arcs:
                for end in (a, b):
                    walls_of[end] = union(walls_of[end], row.get("walls"))
                    res_of[end] = res_of[end] or row.get("residency", "GLOBAL") != "GLOBAL"
            component = {k: k for k in keys}
        listed = [k for k in keys if k[0] in score["nodes"]]
        ordered = sorted(listed, key=lambda k: (-values[k], k[0], k[1]))
        for position, k in enumerate(ordered, start=1):
            key = (score["metric"], node_class(k[0]), k[1])
            if key in rows:
                continue
            rows[key] = {"metric": score["metric"], "node_class": node_class(k[0]), "node_id": k[1],
                         "value": round(values[k], 12), "rank": position, "walls": walls_of[component[k]],
                         "_res": region if res_of[component[k]] else "GLOBAL"}
    return [rows[key] for key in sorted(rows)]


# ------------------------------------------------------------------ step 4: chunk texts


def written(value, scale) -> str:
    """A value as it stands in a chunk text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, decimal.Decimal):
        return fixed(value, scale) if scale is not None else format(value.normalize(), "f")
    if isinstance(value, int):
        return fixed(value, scale) if scale is not None else str(value)
    if isinstance(value, datetime.datetime):
        return clock.ts(value)
    if isinstance(value, datetime.date):
        return value.isoformat()
    return str(value)


def _scales(plan: dict) -> dict:
    return {n["build_table"]: {c["name"]: c.get("scale") for c in n["columns"]} for n in plan["nodes"]}


def _targets(data: Data, edge: dict, subject_id: str, reverse: bool) -> list[str]:
    rows = data.edges.get(edge["build_table"], {})
    if reverse:
        return sorted(src for (src, dst) in rows if dst == subject_id)
    return sorted(dst for (src, dst) in rows if src == subject_id)


def _walk(plan_edges: dict, data: Data, subject_table: str, subject_id: str, path: list) -> list[str]:
    """Every entity on a path of the plan's `refs`, at each step: ["issuer/ISS-1", ...]."""
    found = []
    frontier = {subject_id}
    for step in path:
        edge = plan_edges[step["edge"]]
        table = edge["from"] if step["reverse"] else edge["to"]
        rows = data.edges.get(step["edge"], {})
        if step["reverse"]:
            following = {src for (src, dst) in rows if dst in frontier}
        else:
            following = {dst for (src, dst) in rows if src in frontier}
        following = {x for x in following if x in data.nodes.get(table, {})}
        found.extend(f"{node_class(table)}/{x}" for x in following)
        frontier = following
    return found


class NameIndex:
    """The names of the build's nodes, for the search of step 4.3 (whole words, 4+ characters)."""

    def __init__(self, data: Data):
        self.entries = []
        for table in sorted(data.nodes):
            for node_id in sorted(data.nodes[table]):
                name = data.nodes[table][node_id].get("name")
                if isinstance(name, str) and len(name.strip()) >= MIN_NAME_LENGTH:
                    pattern = re.compile(r"(?<![^\W_])" + re.escape(name.strip()) + r"(?![^\W_])")
                    self.entries.append((pattern, f"{node_class(table)}/{node_id}"))

    def found_in(self, text: str) -> list[str]:
        return [ref for pattern, ref in self.entries if pattern.search(text)]


def chunks(plan: dict, data: Data, region: str) -> list[dict]:
    """Text, id, tags and references of every chunk of every profile (no vectors yet)."""
    plan_edges = {e["build_table"]: e for e in plan["edges"]}
    scales = _scales(plan)
    names = NameIndex(data)
    out = []
    for profile in plan["chunks"]:
        subject_table = profile["subject"]
        cls = node_class(subject_table)
        for subject_id in sorted(data.nodes.get(subject_table, {})):
            row = data.nodes[subject_table][subject_id]
            used_rows = [row]
            read_refs: set[str] = set()

            def put(match: re.Match) -> str:
                reverse, first, second = match.group(1), match.group(2), match.group(3)
                if second is None:
                    column = snake(first)
                    return written(row.get(column), scales[subject_table].get(column))
                edge = relation_edge(plan, subject_table, first, bool(reverse))
                target_table = edge["from"] if reverse else edge["to"]
                column = snake(second)
                values = []
                for target in _targets(data, edge, subject_id, bool(reverse)):
                    target_row = data.nodes.get(target_table, {}).get(target)
                    if target_row is None:
                        continue
                    used_rows.append(target_row)
                    read_refs.add(f"{node_class(target_table)}/{target}")
                    text = written(target_row.get(column), scales[target_table].get(column))
                    if text:
                        values.append(text)
                return ", ".join(values)

            text = PLACEHOLDER.sub(put, profile["text"])
            refs = {f"{cls}/{subject_id}"} | read_refs
            for path in profile["refs"]:
                refs.update(_walk(plan_edges, data, subject_table, subject_id, path))
            refs.update(names.found_in(text))
            out.append({
                "chunk_id": f"{profile['profile']}:{cls}/{subject_id}",
                "subject_class": cls,
                "subject_id": subject_id,
                "refs": sorted(refs),
                "profile": profile["profile"],
                "text": text,
                "walls": union(*(r.get("walls") for r in used_rows)),
                "residency": residency(region, *used_rows),
                "source": row.get("source"),
                "valid_from": row.get("valid_from"),
                "known_at": row.get("known_at"),
            })
    return out


def relation_name(edge: dict) -> str:
    return local(edge["relation"])
