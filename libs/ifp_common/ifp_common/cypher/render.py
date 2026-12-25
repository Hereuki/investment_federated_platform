"""The canonical text of a syntax tree.

`render(parse(text))` is a text that Neo4j reads exactly as the tree says: every name that is not
a plain name is quoted, every string is escaped, and parentheses follow the precedence of the
tree, not of the original text. The compiler writes the compiled Cypher with it, so the text that
runs is the text that was checked; the steward guard can send it on for the same reason.
"""

from __future__ import annotations

import re

from . import nodes as n
from .parser import RESERVED

_PLAIN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Precedence, low to high (the parser's levels).
_PREC = {"OR": 1, "XOR": 2, "AND": 3, "=": 5, "<>": 5, "<": 5, ">": 5, "<=": 5, ">=": 5,
         "IN": 6, "STARTS_WITH": 6, "ENDS_WITH": 6, "CONTAINS": 6, "=~": 6,
         "+": 7, "-": 7, "*": 8, "/": 8, "%": 8, "^": 9}
_NOT, _UNARY, _POSTFIX, _ATOM = 4, 10, 11, 12
_OP_TEXT = {"STARTS_WITH": "STARTS WITH", "ENDS_WITH": "ENDS WITH"}


def name(value: str) -> str:
    """A variable, label, type or key, quoted when it is not a plain name or is a reserved word."""
    if _PLAIN.match(value) and value.upper() not in RESERVED:
        return value
    return "`" + value.replace("`", "``") + "`"


def key(value: str) -> str:
    """A property or map key: reserved words need no quotes after '.' or before ':'."""
    if _PLAIN.match(value):
        return value
    return "`" + value.replace("`", "``") + "`"


def string(value: str) -> str:
    out = ["'"]
    for char in value:
        if char == "\\":
            out.append("\\\\")
        elif char == "'":
            out.append("\\'")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    out.append("'")
    return "".join(out)


def _prec(e: n.Node) -> int:
    if isinstance(e, n.BinOp):
        return _PREC[e.op]
    if isinstance(e, n.UnaryOp):
        return _NOT if e.op == "NOT" else _UNARY
    if isinstance(e, n.IsNull):
        return 6
    if isinstance(e, (n.Prop, n.Index, n.Slice, n.LabelTest)):
        return _POSTFIX
    return _ATOM


def expr(e: n.Node, parent: int = 0) -> str:
    text = _expr(e)
    return f"({text})" if _prec(e) < parent else text


def _expr(e: n.Node) -> str:
    if isinstance(e, n.Literal):
        if e.kind == "string":
            return string(e.value)
        if e.kind == "boolean":
            return "true" if e.value else "false"
        if e.kind == "null":
            return "null"
        if e.kind == "integer":
            return str(int(e.value))
        return e.text if e.text else repr(float(e.value))
    if isinstance(e, n.Param):
        return "$" + key(e.name)
    if isinstance(e, n.Var):
        return name(e.name)
    if isinstance(e, n.Prop):
        return f"{expr(e.subject, _POSTFIX)}.{key(e.key)}"
    if isinstance(e, n.Index):
        return f"{expr(e.subject, _POSTFIX)}[{expr(e.index)}]"
    if isinstance(e, n.Slice):
        low = expr(e.low) if e.low is not None else ""
        high = expr(e.high) if e.high is not None else ""
        return f"{expr(e.subject, _POSTFIX)}[{low}..{high}]"
    if isinstance(e, n.LabelTest):
        return expr(e.subject, _POSTFIX) + "".join(":" + name(label) for label in e.labels)
    if isinstance(e, n.FuncCall):
        if e.star:
            return f"{e.name}(*)"
        args = ", ".join(expr(a) for a in e.args)
        return f"{e.name}({'DISTINCT ' if e.distinct else ''}{args})"
    if isinstance(e, n.BinOp):
        level = _PREC[e.op]
        if level in (5, 6):  # not associative: both sides one level up
            left, right = expr(e.left, level + 1), expr(e.right, level + 1)
            if level == 6:
                left = expr(e.left, 7)
                right = expr(e.right, 7)
        else:
            left, right = expr(e.left, level), expr(e.right, level + 1)
        return f"{left} {_OP_TEXT.get(e.op, e.op)} {right}"
    if isinstance(e, n.UnaryOp):
        if e.op == "NOT":
            return f"NOT {expr(e.operand, _NOT)}"
        return f"{e.op}{expr(e.operand, _POSTFIX)}"
    if isinstance(e, n.IsNull):
        return f"{expr(e.operand, 7)} IS {'NOT ' if e.negated else ''}NULL"
    if isinstance(e, n.ListLit):
        return "[" + ", ".join(expr(i) for i in e.items) + "]"
    if isinstance(e, n.MapLit):
        return "{" + ", ".join(f"{key(k)}: {expr(v)}" for k, v in e.items) + "}"
    if isinstance(e, n.ListComp):
        text = f"[{name(e.var)} IN {expr(e.source)}"
        if e.where is not None:
            text += f" WHERE {expr(e.where)}"
        if e.projection is not None:
            text += f" | {expr(e.projection)}"
        return text + "]"
    if isinstance(e, n.PatternComp):
        head = f"{name(e.path_var)} = " if e.path_var else ""
        where = f" WHERE {expr(e.where)}" if e.where is not None else ""
        return f"[{head}{element(e.element)}{where} | {expr(e.projection)}]"
    if isinstance(e, n.Quantifier):
        return f"{e.kind}({name(e.var)} IN {expr(e.source)} WHERE {expr(e.where)})"
    if isinstance(e, n.Reduce):
        return f"reduce({name(e.acc)} = {expr(e.init)}, {name(e.var)} IN {expr(e.source)} | {expr(e.expr)})"
    if isinstance(e, n.Case):
        parts = ["CASE"]
        if e.subject is not None:
            parts.append(expr(e.subject))
        for when, then in e.whens:
            parts.append(f"WHEN {expr(when)} THEN {expr(then)}")
        if e.default is not None:
            parts.append(f"ELSE {expr(e.default)}")
        parts.append("END")
        return " ".join(parts)
    if isinstance(e, n.Subquery):
        if e.query is not None:
            return f"{e.kind} {{ {render(e.query, ' ')} }}"
        where = f" WHERE {expr(e.where)}" if e.where is not None else ""
        return f"{e.kind} {{ {', '.join(pattern(p) for p in e.patterns)}{where} }}"
    if isinstance(e, n.PatternPredicate):
        return element(e.element)
    raise TypeError(f"no text for {type(e).__name__}")


# --- Patterns ----------------------------------------------------------------------------------


def node_pattern(p: n.NodePattern) -> str:
    text = name(p.var) if p.var else ""
    text += "".join(":" + name(label) for label in p.labels)
    if p.props is not None:
        text += (" " if text else "") + expr(p.props)
    return f"({text})"


def _bounds(low: int, high) -> str:
    return f"{low}..{'' if high is None else high}"


def rel_pattern(p: n.RelPattern) -> str:
    inner = name(p.var) if p.var else ""
    if p.types:
        inner += ":" + "|".join(name(t) for t in p.types)
    if p.length is not None:
        low, high = p.length
        inner += "*" + (str(low) if high == low else _bounds(low, high))
    if p.props is not None:
        inner += (" " if inner else "") + expr(p.props)
    body = f"[{inner}]" if inner else ""
    text = ("<-" if p.direction == "in" else "-") + body + ("->" if p.direction == "out" else "-")
    if p.quantifier is not None:
        low, high = p.quantifier
        text += "{" + f"{low},{'' if high is None else high}" + "}"
    return text


def element(e: n.PathElement) -> str:
    out = ""
    for part in e.parts:
        if isinstance(part, n.NodePattern):
            out += (" " if out.endswith("}") else "") + node_pattern(part)
        elif isinstance(part, n.RelPattern):
            out += rel_pattern(part)
        else:
            where = f" WHERE {expr(part.where)}" if part.where is not None else ""
            bound = "{" + f"{part.low},{'' if part.high is None else part.high}" + "}"
            out += f" ({element(part.element)}{where}){bound}"
    return out


def pattern(p: n.Pattern) -> str:
    head = f"{name(p.var)} = " if p.var else ""
    if p.selector:
        return f"{head}{p.selector}({element(p.element)})"
    return head + element(p.element)


# --- Clauses -----------------------------------------------------------------------------------


def _items(star: bool, items: list) -> str:
    texts = (["*"] if star else []) + [expr(i.expr) + (f" AS {name(i.alias)}" if i.alias else "") for i in items]
    return ", ".join(texts)


def _tail(order: list, skip, limit) -> str:
    text = ""
    if order:
        text += " ORDER BY " + ", ".join(expr(s.expr) + (" DESC" if s.descending else "") for s in order)
    if skip is not None:
        text += f" SKIP {expr(skip)}"
    if limit is not None:
        text += f" LIMIT {expr(limit)}"
    return text


def clause(c: n.Node) -> str:
    if isinstance(c, n.Match):
        text = ("OPTIONAL MATCH " if c.optional else "MATCH ") + ", ".join(pattern(p) for p in c.patterns)
        if c.where is not None:
            text += f" WHERE {expr(c.where)}"
        return text
    if isinstance(c, n.With):
        text = "WITH " + ("DISTINCT " if c.distinct else "") + _items(c.star, c.items) + _tail(c.order, c.skip, c.limit)
        if c.where is not None:
            text += f" WHERE {expr(c.where)}"
        return text
    if isinstance(c, n.Unwind):
        return f"UNWIND {expr(c.expr)} AS {name(c.var)}"
    if isinstance(c, n.Return):
        return "RETURN " + ("DISTINCT " if c.distinct else "") + _items(c.star, c.items) + _tail(c.order, c.skip, c.limit)
    raise TypeError(f"no text for {type(c).__name__}")


def render(q: n.Query, separator: str = "\n") -> str:
    """The canonical text of a query, one clause per line."""
    return separator.join(clause(c) for c in q.clauses)
