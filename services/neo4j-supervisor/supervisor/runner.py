"""How one admitted /v1/run call runs, per kind (api/neo4j-supervisor.md 6.1, "Per kind").

    graph       the compiled query once; past its timeout 504 query_timeout
    traversal   stepwise: the step query level by level with $_frontier and $_visited, until the
                frontier is empty (complete), the budget is spent (stopped, budget) or the visited
                set would pass node_cap (stopped, node_cap); the rows of every finished level.
                bounded: one statement; past the budget 409 operation_budget_spent
    algorithm   count (the size rule: 413 algorithm_too_large, nothing projected), the
                projection $_graph, the GDS estimate (its memory guard: 413), the stream call with
                the mapping back; past the budget 409 operation_budget_spent: all or nothing.
                The caller drops $_graph in finally. A stream-only similarity (jaccard, cosine):
                the count, then the stream alone; no $_graph is projected, tracked or dropped.

Every statement runs in a READ transaction (graph.Graph.transaction) whose server-side timeout is
what is left of the call's time; all transactions of one call carry the call's run id.
This module runs in a worker thread; the HTTP side waits for it and confirms the end.
"""

from __future__ import annotations

import time

from . import graph as g

ENGINE = {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16"}


class RunError(Exception):
    def __init__(self, status: int, code: str, **detail):
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


def run(graph, template, bound: dict, *, timeout: float, run_id: str, max_bytes: int) -> dict:
    """(columns, rows, completion) of the call, or RunError."""
    deadline = time.monotonic() + timeout
    if template.kind == "graph":
        return _graph(graph, template.cypher, bound, timeout, run_id, max_bytes)
    if template.kind == "traversal":
        if template.traversal["form"] == "bounded":
            return _bounded(graph, template, bound, timeout, run_id, max_bytes)
        return _stepwise(graph, template, bound, deadline, run_id, max_bytes)
    return _algorithm(graph, template, bound, deadline, run_id, max_bytes)


def _one(graph, text, bound, timeout, run_id, max_bytes):
    with graph.transaction(run_id, timeout, max_bytes) as tx:
        return tx.query(text, bound)


def _graph(graph, text, bound, timeout, run_id, max_bytes):
    try:
        columns, rows = _one(graph, text, bound, timeout, run_id, max_bytes)
    except g.RunTimeout:
        raise RunError(504, "query_timeout") from None
    return {"columns": columns, "rows": rows, "completion": None}


def _bounded(graph, template, bound, timeout, run_id, max_bytes):
    text = template.cypher or template.traversal["step"]
    try:
        columns, rows = _one(graph, text, bound, timeout, run_id, max_bytes)
    except g.RunTimeout:
        raise RunError(409, "operation_budget_spent") from None
    return {"columns": columns, "rows": rows,
            "completion": {"state": "complete", "reason": None, "steps_reached": None}}


def _stepwise(graph, template, bound, deadline, run_id, max_bytes):
    spec = template.traversal
    seed = bound[spec["seed"]]
    frontier = [seed] if not isinstance(seed, list) else list(seed)
    visited = list(dict.fromkeys(frontier))
    columns, rows, steps = None, [], 0
    state, reason = "complete", None
    while frontier:
        left = deadline - time.monotonic()
        if left <= 0:
            state, reason = "stopped", "budget"
            break
        params = dict(bound, _frontier=list(frontier), _visited=list(visited))
        try:
            step_columns, step_rows = _one(graph, spec["step"], params, left, run_id, max_bytes)
        except g.RunTimeout:
            state, reason = "stopped", "budget"
            break
        if columns is None:
            columns = step_columns
        if spec["frontier_column"] not in step_columns:
            raise RunError(502, "neo4j_error", reason="frontier_column")
        at = step_columns.index(spec["frontier_column"])
        seen = set(visited)
        reached = list(dict.fromkeys(r[at] for r in step_rows if isinstance(r[at], str) and r[at] not in seen))
        if not reached:
            break                      # the frontier is empty: complete
        if template.node_cap is not None and len(visited) + len(reached) > template.node_cap:
            state, reason = "stopped", "node_cap"
            break
        rows.extend(step_rows)
        steps += 1
        visited.extend(reached)
        frontier = reached
    return {"columns": columns or [], "rows": rows,
            "completion": {"state": state, "reason": reason, "steps_reached": steps}}


def _algorithm(graph, template, bound, deadline, run_id, max_bytes):
    spec = template.algorithm

    def left():
        rest = deadline - time.monotonic()
        if rest <= 0:
            raise g.RunTimeout()
        return rest

    try:
        # (1) the size rule, before anything is projected
        columns, rows = _one(graph, spec["count"], bound, left(), run_id, max_bytes)
        nodes, rels = _counts(columns, rows)
        rule = template.size_rule or {}
        if nodes > rule.get("max_nodes", nodes) or rels > rule.get("max_relationships", rels) \
                or (template.node_cap is not None and nodes > template.node_cap):
            raise RunError(413, "algorithm_too_large", reason="size_rule")
        # (2) the projection, (3) the estimate - neither for a stream-only similarity -, (4) the
        # stream call with the mapping back
        if template.projects:
            _one(graph, spec["project"], bound, left(), run_id, max_bytes)
            if spec.get("estimate"):
                _one(graph, spec["estimate"], bound, left(), run_id, max_bytes)
        columns, rows = _one(graph, spec["stream"], bound, left(), run_id, max_bytes)
    except g.RunTimeout:
        raise RunError(409, "operation_budget_spent") from None
    except g.TooLarge:
        raise RunError(413, "algorithm_too_large", reason="memory_guard") from None
    return {"columns": columns, "rows": rows, "completion": None}


def _counts(columns, rows) -> tuple[int, int]:
    if not rows:
        return 0, 0
    row = dict(zip(columns, rows[0]))
    nodes = row.get("nodes", rows[0][0])
    rels = row.get("relationships", rows[0][1] if len(rows[0]) > 1 else 0)
    if not isinstance(nodes, int) or not isinstance(rels, int):
        raise RunError(502, "neo4j_error", reason="count_query")
    return nodes, rels
