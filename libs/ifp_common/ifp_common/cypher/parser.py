"""A recursive-descent parser for the closed Cypher subset (Neo4j 5 syntax, read clauses only).

The grammar knows exactly these clauses: MATCH, OPTIONAL MATCH (with WHERE), WITH (DISTINCT,
ORDER BY, SKIP, LIMIT, WHERE), UNWIND and RETURN (DISTINCT, ORDER BY, SKIP, LIMIT). A query ends
with RETURN; one statement only. Any other word where a clause starts (CREATE, MERGE, SET, DELETE,
DETACH, REMOVE, FOREACH, LOAD CSV, CALL, USE, SHOW, TERMINATE, UNION, EXPLAIN, PROFILE, CYPHER,
GRANT, DROP, ALTER, ...) is refused with `clause_not_allowed`; anything the grammar does not know is
refused with `cypher_syntax`. There is no allow-list of refusals to keep complete: the list of
what is ALLOWED is the grammar itself.

Patterns: node patterns with labels (`:A:B`) and a property map; relationships with types (`:A|B`),
a direction, a variable length (`*`, `*n`, `*m..n`, `*..n`, `*m..`) or a quantifier (`{m,n}`, `+`,
`*`); quantified path patterns `((a)-->(b)){m,n}` between node patterns; `p = ...`;
`shortestPath(...)` and `allShortestPaths(...)`. Label expressions (`|`, `&`, `!`, `%`), inline
WHERE inside a node or relationship pattern, path selectors (`ANY`, `SHORTEST k`) and match modes
are refused.

Expressions: the operators of Neo4j 5 with its precedence (OR, XOR, AND, NOT, comparison, the
predicates IN, STARTS WITH, ENDS WITH, CONTAINS, =~, IS [NOT] NULL, + -, * / %, ^, unary + -),
properties, subscripts and slices, label tests (`n:Label`), function calls (`ns.name(...)`,
`count(*)`, DISTINCT), list and map literals, list comprehensions, pattern comprehensions,
`all/any/none/single(x IN list WHERE ...)`, `reduce(...)`, CASE, `COUNT {}`, `EXISTS {}`,
`COLLECT {}` and pattern predicates. Map projections, `!=`, `||`, chained comparisons, type
predicates (`IS ::`) and `IS NORMALIZED` are refused.

Which functions, labels and patterns a caller may use is NOT decided here: the compiler's checker
and the steward guard read the tree and decide (`ifp_common.cypher.allow`).
"""

from __future__ import annotations

from . import lexer as lx
from . import nodes as n
from .errors import CypherRefused, CypherSyntaxError

MAX_DEPTH = 40               # nesting of expressions and sub-queries
MAX_LENGTH = 100_000         # characters of one query
INT64_MAX = 2 ** 63 - 1

# Words that are never a variable (fail closed: Neo4j allows some of them, this parser does not).
RESERVED = frozenset("""
ALL AND ANY AS ASC ASCENDING BY CALL CASE COLLECT CONTAINS COUNT CREATE CYPHER DELETE DESC DESCENDING DETACH
DISTINCT DROP ELSE END ENDS EXISTS EXPLAIN FALSE FILTER FINISH FOREACH FROM GRANT IN INSERT IS LET LIMIT LOAD
MATCH MERGE NONE NOT NULL OPTIONAL OR ORDER PROFILE REMOVE RETURN SET SHOW SINGLE SKIP STARTS TERMINATE THEN
TRUE UNION UNWIND USE WHEN WHERE WITH XOR YIELD
""".split())
CLAUSE_STARTS = ("MATCH", "OPTIONAL", "WITH", "UNWIND", "RETURN")
# Path selectors and match or path modes of Neo4j 5 / GQL: refused by name where a pattern starts.
PATTERN_PREFIXES = frozenset({"SHORTEST", "ANY", "ALL", "WALK", "TRAIL", "ACYCLIC", "REPEATABLE", "DIFFERENT"})
_COMPARISON = ("=", "<>", "<", ">", "<=", ">=")


def parse(text: str) -> n.Query:
    """The syntax tree of one read query. Raises CypherSyntaxError or CypherRefused."""
    if isinstance(text, str) and len(text) > MAX_LENGTH:
        raise CypherSyntaxError(f"the query is longer than {MAX_LENGTH} characters", 0)
    parser = _Parser(lx.tokenize(text))
    try:
        query = parser.query(require_return=True)
    except RecursionError:
        raise CypherSyntaxError("the query nests too deep", 0) from None
    parser.accept_punct(";")
    token = parser.peek()
    if token.kind != lx.EOF:
        if token.kind == lx.NAME:
            word = token.value.upper()
            reason = (f"{word} is not on the closed clause list" if word == "UNION"
                      else f"{word}: text after the end of the query (one read query only)")
            raise CypherRefused(reason, token.pos)
        raise CypherSyntaxError("text after the end of the query (one statement only)", token.pos)
    return query


class _Parser:
    def __init__(self, tokens: list):
        self.tokens = tokens
        self.pos = 0
        self.depth = 0

    # --- token helpers --------------------------------------------------------------------------

    def peek(self, ahead: int = 0) -> lx.Token:
        index = min(self.pos + ahead, len(self.tokens) - 1)
        return self.tokens[index]

    def next(self) -> lx.Token:
        token = self.peek()
        if token.kind != lx.EOF:
            self.pos += 1
        return token

    def error(self, message: str, token: lx.Token | None = None):
        token = token or self.peek()
        shown = token.value if token.kind != lx.EOF else "the end of the query"
        raise CypherSyntaxError(f"{message} (found {shown!r})", token.pos)

    def accept_word(self, *words: str) -> lx.Token | None:
        if self.peek().is_word(*words):
            return self.next()
        return None

    def expect_word(self, word: str) -> lx.Token:
        token = self.accept_word(word)
        if token is None:
            self.error(f"{word} expected")
        return token

    def accept_punct(self, *marks: str) -> lx.Token | None:
        if self.peek().is_punct(*marks):
            return self.next()
        return None

    def expect_punct(self, mark: str) -> lx.Token:
        token = self.accept_punct(mark)
        if token is None:
            self.error(f"{mark!r} expected")
        return token

    def variable(self) -> str:
        token = self.peek()
        if token.kind == lx.QNAME:
            self.next()
            return token.value
        if token.kind == lx.NAME and token.value.upper() not in RESERVED:
            self.next()
            return token.value
        self.error("a variable name expected")

    def at_variable(self, ahead: int = 0) -> bool:
        token = self.peek(ahead)
        return token.kind == lx.QNAME or (token.kind == lx.NAME and token.value.upper() not in RESERVED)

    def symbolic(self) -> str:
        """A label, relationship type, property key or map key: any name, quoted or not."""
        token = self.peek()
        if token.kind in (lx.NAME, lx.QNAME):
            self.next()
            return token.value
        self.error("a name expected")

    def deeper(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.error(f"the query nests deeper than {MAX_DEPTH} levels")

    # --- clauses --------------------------------------------------------------------------------

    def query(self, require_return: bool) -> n.Query:
        self.deeper()
        clauses = []
        while True:
            token = self.peek()
            if token.is_word("OPTIONAL"):
                self.next()
                if not self.peek().is_word("MATCH"):
                    word = self.peek()
                    raise CypherRefused(f"OPTIONAL {word.value.upper()} is not on the closed clause list", word.pos)
                self.next()
                clauses.append(self.match(optional=True))
            elif token.is_word("MATCH"):
                self.next()
                clauses.append(self.match(optional=False))
            elif token.is_word("WITH"):
                self.next()
                clauses.append(self.with_clause())
            elif token.is_word("UNWIND"):
                self.next()
                expr = self.expression()
                self.expect_word("AS")
                clauses.append(n.Unwind(expr, self.variable()))
            elif token.is_word("RETURN"):
                self.next()
                clauses.append(self.return_clause())
                break
            elif clauses and not require_return and (token.kind == lx.EOF or token.is_punct("}")):
                break
            elif token.is_word("CALL") and self.peek(1).kind == lx.NAME:
                name = self._dotted_name(1)
                raise CypherRefused(f"CALL {name}: no procedure may be called", token.pos, "procedure_not_allowed")
            elif token.kind == lx.NAME:
                raise CypherRefused(f"{token.value.upper()} is not on the closed clause list "
                                    "(MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, RETURN, ORDER BY, SKIP, LIMIT)",
                                    token.pos)
            else:
                self.error("a clause expected")
        if require_return and not isinstance(clauses[-1], n.Return):
            self.error("a query ends with RETURN")
        self.depth -= 1
        return n.Query(clauses)

    def match(self, optional: bool) -> n.Match:
        patterns = [self.pattern()]
        while self.accept_punct(","):
            patterns.append(self.pattern())
        where = self.expression() if self.accept_word("WHERE") else None
        return n.Match(optional, patterns, where)

    def projection(self):
        distinct = bool(self.accept_word("DISTINCT"))
        star = bool(self.accept_punct("*"))
        items = []
        if not star or self.accept_punct(","):
            items.append(self.item())
            while self.accept_punct(","):
                items.append(self.item())
        return distinct, star, items

    def item(self) -> n.Item:
        expr = self.expression()
        alias = self.variable() if self.accept_word("AS") else None
        return n.Item(expr, alias)

    def tail(self):
        order = []
        if self.accept_word("ORDER"):
            self.expect_word("BY")
            order.append(self.sort_item())
            while self.accept_punct(","):
                order.append(self.sort_item())
        skip = self.expression() if self.accept_word("SKIP") else None
        if self.peek().is_word("OFFSET"):
            raise CypherRefused("OFFSET is not on the closed clause list (write SKIP)", self.peek().pos)
        limit = self.expression() if self.accept_word("LIMIT") else None
        return order, skip, limit

    def sort_item(self) -> n.SortItem:
        expr = self.expression()
        descending = False
        if self.accept_word("DESC", "DESCENDING"):
            descending = True
        else:
            self.accept_word("ASC", "ASCENDING")
        return n.SortItem(expr, descending)

    def with_clause(self) -> n.With:
        distinct, star, items = self.projection()
        for item in items:
            if item.alias is None and not isinstance(item.expr, n.Var):
                self.error("an expression in WITH needs AS")
        order, skip, limit = self.tail()
        where = self.expression() if self.accept_word("WHERE") else None
        return n.With(distinct, star, items, order, skip, limit, where)

    def return_clause(self) -> n.Return:
        distinct, star, items = self.projection()
        order, skip, limit = self.tail()
        return n.Return(distinct, star, items, order, skip, limit)

    # --- patterns -------------------------------------------------------------------------------

    def _dotted_name(self, ahead: int) -> str:
        parts = [self.peek(ahead).value]
        while self.peek(ahead + 1).is_punct(".") and self.peek(ahead + 2).kind == lx.NAME:
            parts.append(self.peek(ahead + 2).value)
            ahead += 2
        return ".".join(parts)

    def pattern(self) -> n.Pattern:
        var = None
        token = self.peek()
        if token.kind == lx.NAME and token.value.upper() in PATTERN_PREFIXES and not self.peek(1).is_punct("="):
            raise CypherRefused(f"{token.value.upper()}: path selectors and path modes are not on the closed list",
                                token.pos)
        if self.at_variable() and self.peek(1).is_punct("="):
            var = self.variable()
            self.next()
        token = self.peek()
        if token.kind == lx.NAME and token.value.lower() in ("shortestpath", "allshortestpaths") \
                and self.peek(1).is_punct("("):
            self.next()
            self.next()
            element = self.path_element()
            self.expect_punct(")")
            selector = "shortestPath" if token.value.lower() == "shortestpath" else "allShortestPaths"
            if len(element.parts) != 3 or not isinstance(element.parts[1], n.RelPattern):
                self.error("shortestPath takes one relationship between two nodes")
            return n.Pattern(var, selector, element)
        return n.Pattern(var, None, self.path_element())

    def path_element(self) -> n.PathElement:
        parts = [self.node_pattern()]
        while True:
            if self.peek().is_punct("-", "<"):
                parts.append(self.rel_pattern())
                parts.append(self.node_pattern())
            elif self.peek().is_punct("("):
                parts.append(self.quantified_path())
                parts.append(self.node_pattern())
            else:
                break
        return n.PathElement(parts)

    def node_pattern(self) -> n.NodePattern:
        self.expect_punct("(")
        var = self.variable() if self.at_variable() else None
        labels = []
        while self.accept_punct(":"):
            labels.append(self.symbolic())
        props = self.map_literal() if self.peek().is_punct("{") else None
        self.expect_punct(")")
        return n.NodePattern(var, labels, props)

    def rel_pattern(self) -> n.RelPattern:
        left = bool(self.accept_punct("<"))
        self.expect_punct("-")
        var, types, length, props = None, [], None, None
        if self.accept_punct("["):
            if self.at_variable():
                var = self.variable()
            if self.accept_punct(":"):
                types.append(self.symbolic())
                while self.accept_punct("|"):
                    self.accept_punct(":")
                    types.append(self.symbolic())
            if self.accept_punct("*"):
                length = self.length()
            if self.peek().is_punct("{"):
                props = self.map_literal()
            self.expect_punct("]")
        self.expect_punct("-")
        right = bool(self.accept_punct(">"))
        if left and right:
            self.error("a relationship has one direction or none (<--> is not allowed)")
        direction = "in" if left else "out" if right else "both"
        quantifier = None
        if self.peek().is_punct("+", "*", "{"):
            if length is not None:
                self.error("a relationship has a variable length or a quantifier, not both")
            quantifier = self.quantifier()
        return n.RelPattern(var, types, direction, props, length, quantifier)

    def integer_token(self) -> int:
        token = self.next()
        if token.kind != lx.INTEGER:
            self.error("a whole number expected", token)
        value = int(token.value)
        if value > INT64_MAX:
            self.error("the number is too large", token)
        return value

    def length(self) -> tuple:
        if self.peek().kind == lx.INTEGER:
            low = self.integer_token()
            if self.accept_punct(".."):
                high = self.integer_token() if self.peek().kind == lx.INTEGER else None
            else:
                high = low
        elif self.accept_punct(".."):
            low = 1
            high = self.integer_token() if self.peek().kind == lx.INTEGER else None
        else:
            low, high = 1, None
        if high is not None and high < low:
            self.error("the upper bound of a length is below the lower bound")
        return (low, high)

    def quantifier(self) -> tuple:
        if self.accept_punct("+"):
            return (1, None)
        if self.accept_punct("*"):
            return (0, None)
        self.expect_punct("{")
        low = self.integer_token() if self.peek().kind == lx.INTEGER else None
        if self.accept_punct(","):
            high = self.integer_token() if self.peek().kind == lx.INTEGER else None
        else:
            if low is None:
                self.error("a quantifier states a number")
            high = low
        self.expect_punct("}")
        low = 0 if low is None else low
        if high is not None and high < low:
            self.error("the upper bound of a quantifier is below the lower bound")
        return (low, high)

    def quantified_path(self) -> n.QuantifiedPath:
        self.expect_punct("(")
        element = self.path_element()
        if not any(isinstance(p, n.RelPattern) for p in element.parts):
            self.error("a quantified path pattern holds a relationship")
        where = self.expression() if self.accept_word("WHERE") else None
        self.expect_punct(")")
        if not self.peek().is_punct("+", "*", "{"):
            self.error("a quantified path pattern needs a quantifier")
        low, high = self.quantifier()
        return n.QuantifiedPath(element, where, low, high)

    # --- expressions ----------------------------------------------------------------------------

    def expression(self) -> n.Node:
        self.deeper()
        try:
            return self.or_expr()
        finally:
            self.depth -= 1

    def or_expr(self):
        left = self.xor_expr()
        while self.accept_word("OR"):
            left = n.BinOp("OR", left, self.xor_expr())
        return left

    def xor_expr(self):
        left = self.and_expr()
        while self.accept_word("XOR"):
            left = n.BinOp("XOR", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept_word("AND"):
            left = n.BinOp("AND", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept_word("NOT"):
            self.deeper()
            try:
                return n.UnaryOp("NOT", self.not_expr())
            finally:
                self.depth -= 1
        return self.comparison()

    def comparison(self):
        left = self.predicate()
        token = self.peek()
        if token.is_punct(*_COMPARISON):
            self.next()
            right = self.predicate()
            if self.peek().is_punct(*_COMPARISON):
                self.error("comparisons are not chained (write AND)")
            return n.BinOp(token.value, left, right)
        if token.is_punct("!="):
            self.error("write <> for 'not equal'")
        return left

    def predicate(self):
        left = self.additive()
        if self.accept_word("IS"):
            negated = bool(self.accept_word("NOT"))
            self.expect_word("NULL")
            return n.IsNull(left, negated)
        if self.accept_word("IN"):
            return n.BinOp("IN", left, self.additive())
        if self.accept_word("STARTS"):
            self.expect_word("WITH")
            return n.BinOp("STARTS_WITH", left, self.additive())
        if self.accept_word("ENDS"):
            self.expect_word("WITH")
            return n.BinOp("ENDS_WITH", left, self.additive())
        if self.accept_word("CONTAINS"):
            return n.BinOp("CONTAINS", left, self.additive())
        if self.accept_punct("=~"):
            return n.BinOp("=~", left, self.additive())
        return left

    def additive(self):
        left = self.multiplicative()
        while self.peek().is_punct("+", "-"):
            op = self.next().value
            left = n.BinOp(op, left, self.multiplicative())
        return left

    def multiplicative(self):
        left = self.power()
        while self.peek().is_punct("*", "/", "%"):
            op = self.next().value
            left = n.BinOp(op, left, self.power())
        return left

    def power(self):
        left = self.unary()
        while self.accept_punct("^"):
            left = n.BinOp("^", left, self.unary())
        return left

    def unary(self):
        if self.peek().is_punct("-", "+"):
            op = self.next().value
            return n.UnaryOp(op, self.postfix())
        return self.postfix()

    def postfix(self):
        expr = self.atom()
        while True:
            if self.accept_punct("."):
                expr = n.Prop(expr, self.symbolic())
            elif self.peek().is_punct("["):
                self.next()
                if self.accept_punct(".."):
                    high = None if self.peek().is_punct("]") else self.expression()
                    self.expect_punct("]")
                    expr = n.Slice(expr, None, high)
                    continue
                index = self.expression()
                if self.accept_punct(".."):
                    high = None if self.peek().is_punct("]") else self.expression()
                    self.expect_punct("]")
                    expr = n.Slice(expr, index, high)
                    continue
                self.expect_punct("]")
                expr = n.Index(expr, index)
            elif self.peek().is_punct("{") and isinstance(expr, n.Var):
                raise CypherRefused("a map projection (v {.key}) is not on the closed list", self.peek().pos)
            elif self.peek().is_punct(":") and isinstance(expr, n.Var):
                labels = []
                while self.accept_punct(":"):
                    labels.append(self.symbolic())
                expr = n.LabelTest(expr, labels)
            else:
                return expr

    def atom(self):
        token = self.peek()
        if token.kind == lx.INTEGER:
            value = self.integer_token()
            return n.Literal(value, "integer", token.value)
        if token.kind == lx.FLOAT:
            self.next()
            value = float(token.value)
            if value in (float("inf"), float("-inf")):
                self.error("the number is too large", token)
            return n.Literal(value, "float", token.value)
        if token.kind == lx.STRING:
            self.next()
            return n.Literal(token.value, "string")
        if token.kind == lx.PARAM:
            self.next()
            return n.Param(token.value)
        if token.is_word("TRUE", "FALSE"):
            self.next()
            return n.Literal(token.value.upper() == "TRUE", "boolean")
        if token.is_word("NULL"):
            self.next()
            return n.Literal(None, "null")
        if token.is_punct("["):
            return self.list_like()
        if token.is_punct("{"):
            return self.map_literal()
        if token.is_punct("("):
            return self.paren_or_pattern()
        if token.is_word("CASE"):
            return self.case()
        if token.is_word("COUNT", "EXISTS", "COLLECT") and self.peek(1).is_punct("{"):
            self.next()
            return self.subquery(token.value.upper())
        if token.kind == lx.NAME and self._function_ahead():
            return self.function()
        if self.at_variable():
            return n.Var(self.variable())
        self.error("an expression expected")

    def _function_ahead(self) -> bool:
        ahead = 1
        while self.peek(ahead).is_punct(".") and self.peek(ahead + 1).kind == lx.NAME:
            ahead += 2
        return self.peek(ahead).is_punct("(")

    def function(self):
        parts = [self.next().value]
        while self.accept_punct("."):
            parts.append(self.next().value)
        name = ".".join(parts)
        lower = name.lower()
        self.expect_punct("(")
        if lower in ("all", "any", "none", "single"):
            var = self.variable()
            self.expect_word("IN")
            source = self.expression()
            self.expect_word("WHERE")
            where = self.expression()
            self.expect_punct(")")
            return n.Quantifier(lower, var, source, where)
        if lower == "reduce":
            acc = self.variable()
            self.expect_punct("=")
            init = self.expression()
            self.expect_punct(",")
            var = self.variable()
            self.expect_word("IN")
            source = self.expression()
            self.expect_punct("|")
            expr = self.expression()
            self.expect_punct(")")
            return n.Reduce(acc, init, var, source, expr)
        if lower in ("shortestpath", "allshortestpaths"):
            self.error(f"{name} is written in MATCH only")
        if self.accept_punct("*"):
            self.expect_punct(")")
            if lower != "count":
                self.error("only count takes *")
            return n.FuncCall(name, [], False, True)
        distinct = bool(self.accept_word("DISTINCT"))
        args = []
        if not self.peek().is_punct(")"):
            args.append(self.expression())
            while self.accept_punct(","):
                args.append(self.expression())
        self.expect_punct(")")
        return n.FuncCall(name, args, distinct, False)

    def list_like(self):
        self.expect_punct("[")
        if self.accept_punct("]"):
            return n.ListLit([])
        if self.at_variable() and self.peek(1).is_word("IN"):
            var = self.variable()
            self.next()
            source = self.expression()
            where = self.expression() if self.accept_word("WHERE") else None
            projection = self.expression() if self.accept_punct("|") else None
            self.expect_punct("]")
            return n.ListComp(var, source, where, projection)
        if self.peek().is_punct("(") or (self.at_variable() and self.peek(1).is_punct("=")
                                         and self.peek(2).is_punct("(")):
            saved = self.pos, self.depth
            try:
                path_var = None
                if self.at_variable():
                    path_var = self.variable()
                    self.next()
                element = self.path_element()
                if not any(isinstance(p, n.RelPattern) for p in element.parts):
                    self.error("a pattern comprehension holds a relationship")
                where = self.expression() if self.accept_word("WHERE") else None
                self.expect_punct("|")
                projection = self.expression()
                self.expect_punct("]")
                return n.PatternComp(path_var, element, where, projection)
            except CypherSyntaxError:
                self.pos, self.depth = saved
        items = [self.expression()]
        while self.accept_punct(","):
            items.append(self.expression())
        self.expect_punct("]")
        return n.ListLit(items)

    def map_literal(self) -> n.MapLit:
        self.expect_punct("{")
        items, seen = [], set()
        if not self.peek().is_punct("}"):
            while True:
                key_token = self.peek()
                key = self.symbolic()
                if key in seen:
                    self.error(f"the key {key} is written twice", key_token)
                seen.add(key)
                self.expect_punct(":")
                items.append((key, self.expression()))
                if not self.accept_punct(","):
                    break
        self.expect_punct("}")
        return n.MapLit(items)

    def paren_or_pattern(self):
        saved = self.pos, self.depth
        try:
            element = self.path_element()
            if any(isinstance(p, (n.RelPattern, n.QuantifiedPath)) for p in element.parts):
                return n.PatternPredicate(element)
        except CypherSyntaxError:
            pass
        self.pos, self.depth = saved
        self.expect_punct("(")
        expr = self.expression()
        self.expect_punct(")")
        return expr

    def case(self):
        self.expect_word("CASE")
        subject = None if self.peek().is_word("WHEN") else self.expression()
        whens = []
        while self.accept_word("WHEN"):
            condition = self.expression()
            self.expect_word("THEN")
            whens.append((condition, self.expression()))
        if not whens:
            self.error("CASE needs WHEN")
        default = self.expression() if self.accept_word("ELSE") else None
        self.expect_word("END")
        return n.Case(subject, whens, default)

    def subquery(self, kind: str):
        self.expect_punct("{")
        self.deeper()
        short = self.peek().is_punct("(") or (self.at_variable() and self.peek(1).is_punct("="))
        if short and kind != "COLLECT":
            patterns = [self.pattern()]
            while self.accept_punct(","):
                patterns.append(self.pattern())
            where = self.expression() if self.accept_word("WHERE") else None
            result = n.Subquery(kind, None, patterns, where)
        else:
            query = self.query(require_return=(kind == "COLLECT"))
            result = n.Subquery(kind, query, None, None)
        self.expect_punct("}")
        self.depth -= 1
        return result
