"""The clauses of a parsed query, by name: the interface guard 1 of the steward route reads
(services/neo4j-supervisor/steward/clauses.py, branch 46).

    clauses("MATCH (i) WHERE EXISTS { MATCH (i)-->() } RETURN i.id LIMIT 5")
    -> ["MATCH", "WHERE", "EXISTS {}", "MATCH", "RETURN", "LIMIT"]

Every clause of the one statement, nested ones included (inside EXISTS, COUNT and COLLECT
subquery expressions), as upper-case names: "MATCH", "OPTIONAL MATCH", "WHERE", "WITH",
"UNWIND", "RETURN", "ORDER BY", "SKIP", "LIMIT"; a subquery expression as "EXISTS {}",
"COUNT {}" or "COLLECT {}", followed by its own clauses. The first name is the first clause of
the statement. A text the grammar does not accept raises CypherSyntaxError or CypherRefused
(parse()); a node this function does not know raises CypherSyntaxError (fail closed).
"""

from __future__ import annotations

from . import nodes as n
from .errors import CypherSyntaxError
from .parser import parse


def clauses(text: str) -> list[str]:
    """The clause names of `text` in the order of the text (see the module text)."""
    out: list[str] = []
    _query(parse(text), out)
    return out


def _query(query: n.Query, out: list[str]) -> None:
    for clause in query.clauses:
        if isinstance(clause, n.Match):
            out.append("OPTIONAL MATCH" if clause.optional else "MATCH")
            _inner(clause.patterns, out)
            if clause.where is not None:
                out.append("WHERE")
                _inner(clause.where, out)
        elif isinstance(clause, n.Unwind):
            out.append("UNWIND")
            _inner(clause.expr, out)
        elif isinstance(clause, (n.With, n.Return)):
            out.append("WITH" if isinstance(clause, n.With) else "RETURN")
            _inner(clause.items, out)
            if clause.order:
                out.append("ORDER BY")
                _inner(clause.order, out)
            if clause.skip is not None:
                out.append("SKIP")
                _inner(clause.skip, out)
            if clause.limit is not None:
                out.append("LIMIT")
                _inner(clause.limit, out)
            if isinstance(clause, n.With) and clause.where is not None:
                out.append("WHERE")
                _inner(clause.where, out)
        else:
            raise CypherSyntaxError(f"unknown clause {type(clause).__name__}", 0)


def _inner(value, out: list[str]) -> None:
    """The subquery expressions below `value` (a node or a list of nodes) and their clauses."""
    if isinstance(value, (list, tuple)):
        for item in value:
            _inner(item, out)
        return
    if not isinstance(value, n.Node):
        return
    if isinstance(value, n.Subquery):
        out.append(f"{value.kind.upper()} {{}}")
        if value.query is not None:
            _query(value.query, out)
        if value.patterns is not None:  # the short form { (a)-->(b) }: patterns, no clause
            _inner(value.patterns, out)
        if value.where is not None:
            out.append("WHERE")
            _inner(value.where, out)
        return
    if isinstance(value, n.Query):
        _query(value, out)
        return
    for child in n.children(value):
        _inner(child, out)
