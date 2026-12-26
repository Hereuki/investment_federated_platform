"""The syntax tree of the closed Cypher subset.

Every class here is one form the parser accepts; there is no node for anything else (no CALL,
no write clause, no UNION, no USE, no SHOW). `walk(tree)` visits every node, depth first, in
the order of the text.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields


class Node:
    """Base of every syntax-tree node."""


# --- Expressions -------------------------------------------------------------------------------


@dataclass(eq=False)
class Literal(Node):
    value: object          # int, float, str, bool or None
    kind: str              # "integer" | "float" | "string" | "boolean" | "null"
    text: str = ""         # the number as written (for integer and float)


@dataclass(eq=False)
class Param(Node):
    name: str


@dataclass(eq=False)
class Var(Node):
    name: str


@dataclass(eq=False)
class Prop(Node):
    subject: Node
    key: str


@dataclass(eq=False)
class Index(Node):
    subject: Node
    index: Node


@dataclass(eq=False)
class Slice(Node):
    subject: Node
    low: Node | None
    high: Node | None


@dataclass(eq=False)
class LabelTest(Node):
    subject: Node
    labels: list


@dataclass(eq=False)
class FuncCall(Node):
    name: str               # as written, dotted (gds.util.asNode)
    args: list
    distinct: bool = False
    star: bool = False      # count(*)

    @property
    def key(self) -> str:
        """The name in lower case: Cypher function names ignore case."""
        return self.name.lower()


@dataclass(eq=False)
class BinOp(Node):
    op: str                 # OR XOR AND = <> < > <= >= IN STARTS_WITH ENDS_WITH CONTAINS =~ + - * / % ^
    left: Node
    right: Node


@dataclass(eq=False)
class UnaryOp(Node):
    op: str                 # NOT | - | +
    operand: Node


@dataclass(eq=False)
class IsNull(Node):
    operand: Node
    negated: bool


@dataclass(eq=False)
class ListLit(Node):
    items: list


@dataclass(eq=False)
class MapLit(Node):
    items: list             # [(key, expr)]


@dataclass(eq=False)
class ListComp(Node):
    var: str
    source: Node
    where: Node | None
    projection: Node | None


@dataclass(eq=False)
class PatternComp(Node):
    path_var: str | None
    element: "PathElement"
    where: Node | None
    projection: Node


@dataclass(eq=False)
class Quantifier(Node):
    kind: str               # all | any | none | single
    var: str
    source: Node
    where: Node


@dataclass(eq=False)
class Reduce(Node):
    acc: str
    init: Node
    var: str
    source: Node
    expr: Node


@dataclass(eq=False)
class Case(Node):
    subject: Node | None
    whens: list             # [(when, then)]
    default: Node | None


@dataclass(eq=False)
class Subquery(Node):
    kind: str               # COUNT | EXISTS | COLLECT
    query: "Query | None"   # the long form: { MATCH ... [RETURN ...] }
    patterns: list | None   # the short form: { (a)-->(b), ... [WHERE ...] }
    where: Node | None = None


@dataclass(eq=False)
class PatternPredicate(Node):
    """A pattern used as a predicate, for example WHERE (a)-[:R]->(b)."""

    element: "PathElement"


# --- Patterns ----------------------------------------------------------------------------------


@dataclass(eq=False)
class NodePattern(Node):
    var: str | None
    labels: list
    props: "MapLit | None"


@dataclass(eq=False)
class RelPattern(Node):
    var: str | None
    types: list
    direction: str          # "out" (-->), "in" (<--), "both" (--)
    props: "MapLit | None"
    length: tuple | None = None        # variable length *: (min, max); max None = unbounded
    quantifier: tuple | None = None    # quantified relationship -[]->{m,n}: (min, max)


@dataclass(eq=False)
class QuantifiedPath(Node):
    element: "PathElement"
    where: Node | None
    low: int
    high: int | None        # None = unbounded (+, *, {m,})


@dataclass(eq=False)
class PathElement(Node):
    parts: list             # NodePattern, then (RelPattern, NodePattern | QuantifiedPath, NodePattern)*


@dataclass(eq=False)
class Pattern(Node):
    var: str | None
    selector: str | None    # None | "shortestPath" | "allShortestPaths"
    element: PathElement


# --- Clauses -----------------------------------------------------------------------------------


@dataclass(eq=False)
class Item(Node):
    expr: Node
    alias: str | None


@dataclass(eq=False)
class SortItem(Node):
    expr: Node
    descending: bool


@dataclass(eq=False)
class Match(Node):
    optional: bool
    patterns: list
    where: Node | None


@dataclass(eq=False)
class With(Node):
    distinct: bool
    star: bool
    items: list
    order: list = field(default_factory=list)
    skip: Node | None = None
    limit: Node | None = None
    where: Node | None = None


@dataclass(eq=False)
class Unwind(Node):
    expr: Node
    var: str


@dataclass(eq=False)
class Return(Node):
    distinct: bool
    star: bool
    items: list
    order: list = field(default_factory=list)
    skip: Node | None = None
    limit: Node | None = None


@dataclass(eq=False)
class Query(Node):
    clauses: list


def children(node: Node):
    """The direct child nodes of `node`, in the order of the text."""
    for f in fields(node):
        value = getattr(node, f.name)
        yield from _nodes_in(value)


def _nodes_in(value):
    if isinstance(value, Node):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _nodes_in(item)


def walk(node: Node):
    """`node` and every node below it, depth first."""
    yield node
    for child in children(node):
        yield from walk(child)
