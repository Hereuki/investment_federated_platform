"""Team Cypher (`templates/<operation>.cypher`, kinds `graph` and `traversal`): the checker and the
generator (generated-layout.md 4.4 "The Cypher form", 7.5; drawing 07; review 07-r5 B1, M1, M2).

The checker parses the text with the shared parser (`ifp_common.cypher`: the grammar is the closed
clause list) and walks the syntax tree against the closed allow-list of 4.4, table by table:

- clauses: no LIMIT (`limit_in_template`); ORDER BY and SKIP after the final RETURN only; no
  `WITH *`, `RETURN *`; everything else is refused by the parser (`clause_not_allowed`,
  `procedure_not_allowed` for `CALL <name>`);
- expressions: one label per node pattern, every node labelled or reached by a typed
  relationship, every relationship typed; no map literal outside a pattern, no map projection,
  no `=~`, no `reduce`, no dynamic property, no pattern predicate outside `EXISTS {}`
  (`deny_unfilterable`), no nested subquery expression; variable-length, quantified and
  shortest-path patterns only in `kind: traversal` (`pattern_kind`) with a literal upper bound of at
  most `caps.chain_depth_cap` (`unbounded_pattern`);
- functions by name; the compiler-only names and `$deny`, `$_...` refused
  (`compiler_only_function`; `$_frontier`, `$_visited` only in a stepwise traversal);
- labels, types and properties of the contract (`label_not_in_contract`, `term_outside_contract`):
  never `:Build`, `walls`, `residency` or a property starting with `_`;
- every rule of 4.4 under its old name: `subject_class`, `parameter_mismatch`, `column_type`,
  `missing_scale`, `aggregate_rule`, and the ORDER BY rule (`clause_not_allowed`);
- decimals as scaled integers (`decimal_expression`).

The generator writes the compiled text from the same tree (never the team's text): the :Build match
first; for `kind: traversal` the $deny filter on every node the query touches (named and unnamed
nodes, inner path nodes, pattern comprehensions, COUNT {}, EXISTS {}, COLLECT {}; so both ends of
every relationship); the provenance columns; the scaled decimal literals; LIMIT limit + 1 (node_cap
for a traversal).
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass, field, fields

from ifp_common.cypher import nodes as cn
from ifp_common.cypher import CypherError, function_refusal, parse, render
from ifp_common.cypher.allow import AGGREGATES, PATH_FUNCTIONS
from ifp_common.cypher.render import expr as render_expr

from . import graphmap as gm
from . import templates as tpl
from .common import COLUMN_TYPE, term_name

CYPHER_KINDS = ("graph", "traversal")
DENY_KINDS = ("traversal", "algorithm")
FORMS = ("stepwise", "bounded")
STEP_PARAMETERS = ("_frontier", "_visited")
NEVER_KEYS = frozenset({"walls", "residency"})
EVERY_ENTITY_KEYS = {"id": {"entity", "string"}, "source": {"string"}, "validFrom": {"date"}, "validTo": {"date"},
                     "knownAt": {"dateTime"}}
PROV_ITEMS = [("source", "_prov_source"), ("validFrom", "_prov_valid_from"), ("validTo", "_prov_valid_to"),
              ("knownAt", "_prov_known_at")]
BUILD_MATCH = ("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, "
               "region: $_region})")
PARAM_TYPES = {"entity": {"entity", "string"}, "string": {"string"}, "integer": {"integer"}, "decimal": {"decimal"},
               "date": {"date"}, "dateTime": {"dateTime"}, "boolean": {"boolean"}, "enum": {"enum", "string"}}
STRING_FUNCTIONS = {"tostring", "tolower", "toupper", "trim", "ltrim", "rtrim", "replace", "substring", "left",
                    "right", "type", "reverse"}


@dataclass
class Info:
    """What the checker knows of a variable or an expression."""

    kind: str = "value"                         # node | rel | path | value | list:<kind>
    classes: set = field(default_factory=set)   # node: classes; rel: relations
    types: set = field(default_factory=set)     # column types a value can have
    scales: set = field(default_factory=set)    # decimal scales
    params: set = field(default_factory=set)    # entity parameters a node is bound to
    param: str | None = None                    # the expression is this parameter
    id_of: str | None = None                    # the expression is <var>.id


def _list_of(info: Info) -> Info:
    return Info(f"list:{info.kind}", set(info.classes), set(info.types), set(info.scales))


def _element_of(info: Info) -> Info:
    if info.kind.startswith("list:"):
        return Info(info.kind[5:], set(info.classes), set(info.types), set(info.scales))
    return Info()


def _number_literal(e):
    if isinstance(e, cn.Literal) and e.kind in ("integer", "float"):
        return e
    if isinstance(e, cn.UnaryOp) and e.op == "-" and isinstance(e.operand, cn.Literal) \
            and e.operand.kind in ("integer", "float"):
        return e.operand
    return None


def _conjuncts(e):
    if isinstance(e, cn.BinOp) and e.op == "AND":
        return _conjuncts(e.left) + _conjuncts(e.right)
    return [e] if e is not None else []


class Analysis:
    """One pass over a team query: findings, the final RETURN, scales."""

    def __init__(self, view, spec: dict, caps: dict):
        self.view = view
        self.onto = view.onto
        self.kind = spec.get("kind", "graph")
        self.form = (spec.get("traversal") or {}).get("form") if self.kind == "traversal" else None
        self.seed = (spec.get("traversal") or {}).get("seed") if self.form == "stepwise" else None
        self.depth_cap = int((caps or {}).get("chain_depth_cap", 4))
        self.params = {p.get("name"): p for p in spec.get("parameters") or []}
        self.used: set = set()
        self.step_params: set = set()
        self.param_scales: dict = {}
        self.findings: list = []
        self.labels = {gm.label(c): c for c in view.classes}
        self.types = {gm.rel_type(r): r for r in view.relations}
        self.final: cn.Return | None = None
        self.final_scope: dict = {}
        self.columns: dict = {}                # alias -> (item, info)
        self.subquery_depth = 0
        self.scaled: set = set()               # ids of the literals the compiler scales

    def add(self, code: str, message: str) -> None:
        if (code, message) not in self.findings:
            self.findings.append((code, message))

    # --- clauses --------------------------------------------------------------------------------

    def run(self, tree: cn.Query) -> None:
        self.query(tree, {}, top=True)
        for node in cn.walk(tree):
            if isinstance(node, cn.Literal) and node.kind == "float" and id(node) not in self.scaled:
                self.add("decimal_expression", f"the float {node.text}: a float literal is only a decimal compared "
                                               "with a decimal property")

    def query(self, q: cn.Query, scope: dict, top: bool) -> dict:
        scope = dict(scope)
        for clause in q.clauses:
            if isinstance(clause, cn.Match):
                for pattern in clause.patterns:
                    self.pattern(pattern, scope)
                if clause.where is not None:
                    self.expr(clause.where, scope)
                    self.bind_ids(clause.where, scope)
            elif isinstance(clause, cn.With):
                scope = self.projection(clause, scope, final=False)
            elif isinstance(clause, cn.Unwind):
                scope[clause.var] = _element_of(self.expr(clause.expr, scope))
                self.name_rule(clause.var)
            elif isinstance(clause, cn.Return):
                result = self.projection(clause, scope, final=top)
                if top:
                    self.final = clause
                    self.final_scope = scope
                return result
        return scope

    def projection(self, clause, scope: dict, final: bool) -> dict:
        is_return = isinstance(clause, cn.Return)
        if clause.star:
            self.add("clause_not_allowed", f"{'RETURN' if is_return else 'WITH'} * is not allowed: name the values")
        if clause.limit is not None:
            self.add("limit_in_template", "LIMIT is not written by the team: the compiler adds limit + 1")
        if not final and (clause.order or clause.skip is not None):
            self.add("clause_not_allowed", "ORDER BY and SKIP stand after the final RETURN only")
        new = dict(scope) if clause.star else {}
        for index, item in enumerate(clause.items):
            info = self.expr(item.expr, scope)
            name = item.alias or (item.expr.name if isinstance(item.expr, cn.Var) else None)
            if name is None and is_return and not final:
                new[f" column {index}"] = info  # the RETURN of a COLLECT {} needs no name
                continue
            if name is None:
                self.add("parameter_mismatch", f"the RETURN item {render_expr(item.expr)} needs AS <name>")
                continue
            self.name_rule(name)
            new[name] = info
            if final:
                self.columns[name] = (item, info)
        order_scope = {**scope, **new}
        for sort in clause.order:
            self.expr(sort.expr, order_scope)
        if clause.skip is not None:
            skip = clause.skip
            ok = (isinstance(skip, cn.Literal) and skip.kind == "integer") or (
                isinstance(skip, cn.Param) and self.params.get(skip.name, {}).get("type") == "integer")
            if not ok:
                self.add("clause_not_allowed", "SKIP takes an integer literal or an integer parameter")
            self.expr(skip, scope)
        if isinstance(clause, cn.With) and clause.where is not None:
            self.expr(clause.where, new)
            self.bind_ids(clause.where, new)
        return new

    def name_rule(self, name: str) -> None:
        if name.startswith("_"):
            self.add("compiler_only_function", f"{name}: names that start with _ belong to the compiler")

    def bind_ids(self, where, scope: dict) -> None:
        """WHERE v.id = $p binds the node v to the entity parameter p; v.id IN $_frontier to the seed."""
        for conjunct in _conjuncts(where):
            if not (isinstance(conjunct, cn.BinOp) and conjunct.op in ("=", "IN")):
                continue
            pairs = [(conjunct.left, conjunct.right)] + ([(conjunct.right, conjunct.left)] if conjunct.op == "=" else [])
            for a, b in pairs:
                if not (isinstance(a, cn.Prop) and a.key == "id" and isinstance(a.subject, cn.Var)
                        and isinstance(b, cn.Param)):
                    continue
                info = scope.get(a.subject.name)
                if info is None or info.kind != "node":
                    continue
                if conjunct.op == "=" and self.params.get(b.name, {}).get("type") == "entity":
                    info.params.add(b.name)
                    if not info.classes and term_name(self.params[b.name].get("class")):
                        info.classes.add(term_name(self.params[b.name]["class"]))
                if conjunct.op == "IN" and b.name == "_frontier" and self.seed:
                    info.params.add(self.seed)

    # --- patterns -------------------------------------------------------------------------------

    def pattern(self, p: cn.Pattern, scope: dict) -> None:
        if p.selector:
            self.variable_pattern(p.selector, *(p.element.parts[1].length or (1, 1)))
        self.element(p.element, scope)
        if p.var:
            self.name_rule(p.var)
            scope[p.var] = Info("path")

    def variable_pattern(self, what: str, low: int, high) -> None:
        if self.kind != "traversal":
            self.add("pattern_kind", f"{what}: variable-length, quantified and shortest-path patterns belong to "
                                     "kind: traversal")
        if high is None:
            self.add("unbounded_pattern", f"{what}: a pattern needs an integer upper bound (reach of unknown depth "
                                          "is a stepwise traversal)")
        elif high > self.depth_cap:
            self.add("unbounded_pattern", f"{what}: the upper bound {high} is above chain_depth_cap {self.depth_cap}")

    def element(self, e: cn.PathElement, scope: dict, group: bool = False) -> None:
        parts = e.parts
        for index, part in enumerate(parts):
            if isinstance(part, cn.NodePattern):
                near = [parts[i] for i in (index - 1, index + 1) if 0 <= i < len(parts)]
                typed = any(isinstance(x, cn.RelPattern) and x.types for x in near) or \
                    any(isinstance(x, cn.QuantifiedPath) for x in near)
                self.node(part, scope, group, typed)
            elif isinstance(part, cn.RelPattern):
                self.rel(part, scope, group)
            else:
                self.variable_pattern("a quantified path pattern", part.low, part.high)
                if sum(isinstance(x, cn.RelPattern) for x in part.element.parts) != 1:
                    self.add("clause_not_allowed", "a quantified path pattern holds exactly one relationship")
                inner = dict(scope)
                self.element(part.element, inner)
                if part.where is not None:
                    self.expr(part.where, inner)
                for name, info in inner.items():
                    if name not in scope:
                        scope[name] = _list_of(info)

    def node(self, p: cn.NodePattern, scope: dict, group: bool, typed: bool) -> None:
        if len(p.labels) > 1:
            self.add("label_not_in_contract", f"({p.var or ''}:{':'.join(p.labels)}): one label per node pattern")
        classes = set()
        for name in p.labels:
            if name == gm.BUILD_LABEL:
                self.add("label_not_in_contract", ":Build is matched by the compiler, never in team text")
            elif name not in self.labels:
                self.add("label_not_in_contract", f":{name} is not a label of a class of the contract")
            else:
                classes.add(self.labels[name])
        info = scope.get(p.var) if p.var else None
        if info is not None and info.kind != "node":
            self.add("clause_not_allowed", f"{p.var} is a {info.kind}, not a node")
            info = None
        if not p.labels and info is None and not typed:
            self.add("clause_not_allowed", f"({p.var or ''}): a node is labelled or reached by a typed relationship "
                                           "(MATCH (n) alone is refused)")
        if info is None:
            info = Info("node")
        info.classes |= classes
        if p.props is not None:
            for key, value in p.props.items:
                if key == "id":
                    self.expr(value, scope)
                    if isinstance(value, cn.Param) and self.params.get(value.name, {}).get("type") == "entity":
                        info.params.add(value.name)
                        if not info.classes and term_name(self.params[value.name].get("class")):
                            info.classes.add(term_name(self.params[value.name]["class"]))
                    continue
                prop = self.property_info(info, key, f"({p.var or ''} {{{key}: ...}})")
                self.compare(prop, value, scope)
        if p.var:
            self.name_rule(p.var)
            scope[p.var] = _list_of(info) if group else info

    def rel(self, p: cn.RelPattern, scope: dict, group: bool) -> None:
        if not p.types:
            self.add("clause_not_allowed", "a relationship pattern names its type (-[:TYPE]->)")
        relations = set()
        for name in p.types:
            if name not in self.types:
                self.add("label_not_in_contract", f":{name} is not a relationship type of a relation of the contract")
            else:
                relations.add(self.types[name])
        if p.length is not None:
            self.variable_pattern(f"[*{p.length[0]}..{'' if p.length[1] is None else p.length[1]}]", *p.length)
        if p.quantifier is not None:
            self.variable_pattern("a quantified relationship", *p.quantifier)
        info = Info("rel", relations)
        if p.props is not None:
            for key, value in p.props.items:
                prop = self.property_info(info, key, f"[{p.var or ''} {{{key}: ...}}]")
                self.compare(prop, value, scope)
        if p.var:
            self.name_rule(p.var)
            many = group or p.length is not None or p.quantifier is not None
            scope[p.var] = _list_of(info) if many else info

    def property_info(self, owner: Info, key: str, where: str) -> Info:
        if key in NEVER_KEYS or key.startswith("_"):
            self.add("label_not_in_contract", f"{where}: the property {key} is never named in team text")
            return Info()
        if owner.kind in ("node", "rel") and key in EVERY_ENTITY_KEYS:
            if key == "id" and owner.kind == "rel":
                self.add("term_outside_contract", f"{where}: a relationship has no id")
            return Info(types=set(EVERY_ENTITY_KEYS[key]))
        if owner.kind == "node":
            classes = owner.classes or set(self.view.classes)
            found = [p for cls in sorted(classes) for p in self.view.props(cls) if p.name == key]
            if not found:
                shown = " or ".join(sorted(f"ifp:{c}" for c in owner.classes)) if owner.classes else "any class"
                self.add("term_outside_contract", f"{where}: the contract has no ifp:{key} for {shown}")
                return Info()
            return Info(types={COLUMN_TYPE[p.datatype] for p in found},
                        scales={p.scale for p in found if p.datatype == "decimal"})
        if owner.kind == "rel":
            if key == "weight":
                return Info(types={"float"})
            relations = owner.classes or set(self.view.relations)
            found = [a for r in sorted(relations) for a in self.onto.relations[r].attributes if a.name == key]
            if not found:
                self.add("term_outside_contract", f"{where}: no relation of the contract has the attribute ifp:{key}")
                return Info()
            return Info(types={COLUMN_TYPE[a.datatype] for a in found},
                        scales={a.scale for a in found if a.datatype == "decimal"})
        if owner.kind == "path" or owner.kind.startswith("list:"):
            self.add("clause_not_allowed", f"{where}: a {owner.kind} has no properties")
        return Info()

    # --- decimals -------------------------------------------------------------------------------

    def compare(self, left: Info, right_expr, scope: dict) -> None:
        right = self.expr(right_expr, scope)
        self.decimal_pair(left, right, right_expr, "=")

    def decimal_pair(self, left: Info, right: Info, right_expr, op: str) -> None:
        if "decimal" not in left.types or not left.scales:
            return
        if len(left.scales) != 1:
            self.add("decimal_expression", "a value bound to decimals of more than one scale is compared")
            return
        scale = next(iter(left.scales))
        literal = _number_literal(right_expr)
        if literal is not None:
            self.scale_literal(literal, scale)
            return
        if isinstance(right_expr, cn.ListLit) and op == "IN":
            for item in right_expr.items:
                found = _number_literal(item)
                if found is None:
                    self.add("decimal_expression", "a decimal is compared IN a list that is not of numbers")
                    return
                self.scale_literal(found, scale)
            return
        if right.param is not None:
            ptype = self.params.get(right.param, {}).get("type")
            if ptype != "decimal":
                self.add("decimal_expression", f"the decimal (scale {scale}) is compared with the parameter "
                                               f"{right.param} of type {ptype}; declare it decimal")
                return
            self.param_scales.setdefault(right.param, set()).add(scale)
            return
        if "decimal" in right.types:
            if right.scales and right.scales != {scale}:
                self.add("decimal_expression", f"decimals of scale {scale} and {sorted(right.scales)} are compared")
            return
        if right.types & {"integer", "float"}:
            self.add("decimal_expression", f"a decimal (scale {scale}) is compared with a number that is not scaled")

    def scale_literal(self, node: cn.Literal, scale: int) -> None:
        if id(node) in self.scaled:
            return
        value = decimal.Decimal(node.text or str(node.value)) * (decimal.Decimal(10) ** scale)
        if value != value.to_integral_value():
            self.add("decimal_expression", f"the number {node.text or node.value} has more decimals than the scale {scale}")
            return
        node.value, node.kind, node.text = int(value), "integer", str(int(value))
        self.scaled.add(id(node))

    # --- expressions ----------------------------------------------------------------------------

    def param_info(self, name: str) -> Info:
        if name in STEP_PARAMETERS:
            if self.kind != "traversal":
                self.add("pattern_kind", f"${name} belongs to the step of a stepwise traversal")
            elif self.form != "stepwise":
                self.add("compiler_only_function", f"${name} is bound by the supervisor in a stepwise traversal only")
            self.step_params.add(name)
            return Info("list:value", types={"string"}, param=name)
        if name.startswith("_") or name == "deny":
            self.add("compiler_only_function", f"${name} is bound by the compiler and the supervisor, never in team text")
            return Info()
        spec = self.params.get(name)
        if spec is None:
            self.add("parameter_mismatch", f"${name} is not a declared parameter (a parameter needs a declared type)")
            return Info(param=name)
        self.used.add(name)
        info = Info(types=set(PARAM_TYPES.get(spec.get("type"), set())), param=name)
        if spec.get("type") == "decimal":
            info.scales = set(self.param_scales.get(name, set()))
        if spec.get("type") == "entity":
            info.params.add(name)
            if term_name(spec.get("class")):
                info.classes.add(term_name(spec["class"]))
        return info

    def expr(self, e, scope: dict) -> Info:
        if isinstance(e, cn.Literal):
            kinds = {"integer": {"integer"}, "float": {"float"}, "string": {"string", "enum"}, "boolean": {"boolean"},
                     "null": set()}
            return Info(types=set(kinds[e.kind]))
        if isinstance(e, cn.Param):
            return self.param_info(e.name)
        if isinstance(e, cn.Var):
            info = scope.get(e.name)
            if info is None:
                self.add("cypher_syntax", f"{e.name} is not defined here")
                return Info()
            return info
        if isinstance(e, cn.Prop):
            owner = self.expr(e.subject, scope)
            info = self.property_info(owner, e.key, render_expr(e))
            if e.key == "id" and isinstance(e.subject, cn.Var) and owner.kind == "node":
                info.id_of = e.subject.name
                info.classes = set(owner.classes)
                info.params = set(owner.params)
            return info
        if isinstance(e, cn.Index):
            owner = self.expr(e.subject, scope)
            index = self.expr(e.index, scope)
            if owner.kind in ("node", "rel") or "string" in index.types:
                self.add("clause_not_allowed", f"{render_expr(e)}: no dynamic property access (write v.key)")
                return Info()
            return _element_of(owner)
        if isinstance(e, cn.Slice):
            owner = self.expr(e.subject, scope)
            for bound in (e.low, e.high):
                if bound is not None:
                    self.expr(bound, scope)
            return owner
        if isinstance(e, cn.LabelTest):
            self.expr(e.subject, scope)
            if len(e.labels) != 1:
                self.add("label_not_in_contract", "a label predicate names one label")
            for name in e.labels:
                if name == gm.BUILD_LABEL:
                    self.add("label_not_in_contract", ":Build is matched by the compiler, never in team text")
                elif name not in self.labels:
                    self.add("label_not_in_contract", f":{name} is not a label of a class of the contract")
            return Info(types={"boolean"})
        if isinstance(e, cn.FuncCall):
            return self.function(e, scope)
        if isinstance(e, cn.BinOp):
            return self.binop(e, scope)
        if isinstance(e, cn.UnaryOp):
            info = self.expr(e.operand, scope)
            if e.op == "NOT":
                return Info(types={"boolean"})
            if "decimal" in info.types and _number_literal(e) is None:
                self.add("decimal_expression", "unary minus on a decimal is refused (integers only)")
            return Info(types=set(info.types), scales=set(info.scales))
        if isinstance(e, cn.IsNull):
            self.expr(e.operand, scope)
            return Info(types={"boolean"})
        if isinstance(e, cn.ListLit):
            infos = [self.expr(item, scope) for item in e.items]
            kinds = {i.kind for i in infos}
            joined = Info(kinds.pop() if len(kinds) == 1 else "value")
            for i in infos:
                joined.types |= i.types
                joined.scales |= i.scales
            return _list_of(joined)
        if isinstance(e, cn.MapLit):
            self.add("clause_not_allowed", "a map literal stands only as the property map of a node or relationship")
            for _, value in e.items:
                self.expr(value, scope)
            return Info()
        if isinstance(e, cn.ListComp):
            local = dict(scope)
            local[e.var] = _element_of(self.expr(e.source, scope))
            if e.where is not None:
                self.expr(e.where, local)
            return _list_of(self.expr(e.projection, local) if e.projection is not None else local[e.var])
        if isinstance(e, cn.PatternComp):
            local = dict(scope)
            self.element(e.element, local)
            if e.path_var:
                local[e.path_var] = Info("path")
            if e.where is not None:
                self.expr(e.where, local)
            return _list_of(self.expr(e.projection, local))
        if isinstance(e, cn.Quantifier):
            local = dict(scope)
            local[e.var] = _element_of(self.expr(e.source, scope))
            self.expr(e.where, local)
            return Info(types={"boolean"})
        if isinstance(e, cn.Reduce):
            self.add("clause_not_allowed", "reduce() is not on the closed list")
            return Info()
        if isinstance(e, cn.Case):
            subject = self.expr(e.subject, scope) if e.subject is not None else None
            out = Info()
            for when, then in e.whens:
                found = self.expr(when, scope)
                if subject is not None:
                    self.decimal_pair(subject, found, when, "=")
                result = self.expr(then, scope)
                out.types |= result.types
                out.scales |= result.scales
            if e.default is not None:
                result = self.expr(e.default, scope)
                out.types |= result.types
                out.scales |= result.scales
            return out
        if isinstance(e, cn.Subquery):
            return self.subquery(e, scope)
        if isinstance(e, cn.PatternPredicate):
            self.add("deny_unfilterable", f"the pattern predicate {render_expr(e)}: write EXISTS {{ ... }}")
            return Info(types={"boolean"})
        raise TypeError(type(e).__name__)

    def subquery(self, e: cn.Subquery, scope: dict) -> Info:
        if self.subquery_depth:
            self.add("clause_not_allowed", f"{e.kind} {{ }} inside another subquery expression (one level only)")
        self.subquery_depth += 1
        try:
            if e.query is not None:
                inner = self.query(e.query, scope, top=False)
                if e.kind == "COLLECT":
                    last = e.query.clauses[-1]
                    if not isinstance(last, cn.Return) or len(last.items) != 1:
                        self.add("clause_not_allowed", "COLLECT { } returns exactly one column")
                        return Info("list:value")
                    return _list_of(next(iter(inner.values())) if inner else Info())
            else:
                local = dict(scope)
                for pattern in e.patterns:
                    self.pattern(pattern, local)
                if e.where is not None:
                    self.expr(e.where, local)
        finally:
            self.subquery_depth -= 1
        return Info(types={"integer"}) if e.kind == "COUNT" else Info(types={"boolean"})

    def function(self, e: cn.FuncCall, scope: dict) -> Info:
        refusal = function_refusal(e)
        if refusal is not None:
            self.add(*refusal)
        args = [self.expr(a, scope) for a in e.args]
        key = e.key
        first = args[0] if args else Info()
        if key in PATH_FUNCTIONS and (len(e.args) != 1 or first.kind != "path"):
            self.add("function_not_allowed", f"{e.name} takes a path variable only")
        decimal_arg = any("decimal" in a.types for a in args)
        if key == "count":
            return Info(types={"integer"})
        if key in ("sum", "min", "max"):
            return Info(types=set(first.types), scales=set(first.scales))
        if key == "collect":
            return _list_of(first)
        if key in ("size", "length"):
            return Info(types={"integer"})
        if key in ("head", "last"):
            return _element_of(first)
        if key == "tail":
            return first
        if key == "nodes":
            return Info("list:node")
        if key == "relationships":
            return Info("list:rel")
        if key == "coalesce":
            out = Info()
            for a in args:
                out.types |= a.types
                out.scales |= a.scales
            return out
        if key in ("abs", "sign"):
            return Info(types=set(first.types), scales=set(first.scales)) if key == "abs" else Info(types={"integer"})
        if decimal_arg and key in ("tostring", "tointeger", "toboolean"):
            self.add("decimal_expression", f"{e.name} of a decimal is refused: decimals are scaled integers")
        if key in STRING_FUNCTIONS:
            return Info(types={"string"})
        if key == "tointeger":
            return Info(types={"integer"})
        if key in ("toboolean", "isempty"):
            return Info(types={"boolean"})
        if key == "split":
            return Info("list:value", types={"string"})
        return Info()

    def binop(self, e: cn.BinOp, scope: dict) -> Info:
        if e.op == "=~":
            self.add("clause_not_allowed", "the regular expression =~ is not on the closed list")
        if e.op in ("AND", "OR", "XOR"):
            self.expr(e.left, scope)
            self.expr(e.right, scope)
            return Info(types={"boolean"})
        if e.op in ("=", "<>", "<", ">", "<=", ">=", "IN"):
            left = self.expr(e.left, scope)
            right = self.expr(e.right, scope)
            self.decimal_pair(left, right, e.right, e.op)
            if e.op != "IN":
                self.decimal_pair(right, left, e.left, e.op)
            return Info(types={"boolean"})
        if e.op in ("STARTS_WITH", "ENDS_WITH", "CONTAINS", "=~"):
            self.expr(e.left, scope)
            self.expr(e.right, scope)
            return Info(types={"boolean"})
        left = self.expr(e.left, scope)
        right = self.expr(e.right, scope)
        decimals = "decimal" in left.types or "decimal" in right.types
        if e.op in ("+", "-"):
            if decimals:
                if not ("decimal" in left.types and "decimal" in right.types) or len(left.scales | right.scales) != 1:
                    self.add("decimal_expression", f"{e.op} of decimals needs two decimals of one scale")
                    return Info(types={"decimal"})
                return Info(types={"decimal"}, scales=left.scales | right.scales)
            if e.op == "+" and ("string" in left.types or "string" in right.types):
                return Info(types={"string"})
            return Info(types={"integer"} if left.types == right.types == {"integer"} else set())
        if decimals:
            self.add("decimal_expression", f"{e.op} of a decimal is refused (only sum, + and - at one scale)")
            return Info(types={"decimal"})
        return Info(types={"integer"})


# --- The rules of the .yaml file and how it fits the query (4.4) ---------------------------------


def spec_findings(view, operation: str, spec: dict, caps: dict) -> list:
    """The rules of a template's .yaml that do not depend on the query language."""
    out = []
    if spec.get("operation") != operation:
        out.append(("parameter_mismatch", f"operation is {spec.get('operation')!r}, the file is {operation}.yaml"))
    for key in ("summary", "result", "parameters", "aggregate"):
        if key not in spec:
            out.append(("parameter_mismatch", f"the .yaml file needs the key {key}"))
    if "cross_region" in spec and (spec.get("cross_region") is not False or not spec.get("aggregate")):
        # generated-layout.md 4.4 (branch 39): a total that stays in its cell says cross_region: false
        out.append(("aggregate_rule", "cross_region is only written as false, and only on a total (aggregate: true)"))
    if out:
        return out
    for parameter in spec.get("parameters") or []:
        if parameter.get("type") not in tpl.PARAMETER_TYPES:
            out.append(("parameter_mismatch", f"parameter {parameter.get('name')}: the type {parameter.get('type')!r} "
                                              f"is not one of {', '.join(tpl.PARAMETER_TYPES)}"))
        if parameter.get("type") == "enum" and not parameter.get("values"):
            out.append(("parameter_mismatch", f"parameter {parameter.get('name')}: an enum states its values"))
        if parameter.get("type") == "entity" and term_name(parameter.get("class")) not in view.classes:
            out.append(("term_outside_contract",
                        f"parameter {parameter.get('name')}: {parameter.get('class')} is not a class of the contract"))
    names = [p.get("name") for p in spec.get("parameters") or []]
    if len(set(names)) != len(names):
        out.append(("parameter_mismatch", "a parameter is declared twice"))
    result = spec.get("result") or {}
    subject = result.get("subject") or {}
    total = bool(spec.get("aggregate"))
    kind = spec.get("kind", "graph")
    if total:
        if kind != "graph":
            out.append(("aggregate_rule", f"a {kind} template is never a total"))
        if "var" in subject or "class" in subject:
            out.append(("aggregate_rule", "a total names no entity: result.subject has a label only"))
        if result.get("provenance_of") is not None:
            out.append(("aggregate_rule", "a total has no provenance_of: it is not the fact of one record"))
        for parameter in spec.get("parameters") or []:
            if parameter.get("type") not in ("enum", "boolean"):
                out.append(("aggregate_rule", f"an aggregate takes only enum or boolean parameters; "
                                              f"{parameter.get('name')} is {parameter.get('type')}"))
    else:
        if "var" not in subject or "class" not in subject:
            out.append(("subject_class", "result.subject needs var and class"))
        if result.get("provenance_of") is None:
            out.append(("parameter_mismatch", "result.provenance_of is missing"))
    if "class" in subject and term_name(subject["class"]) not in view.classes:
        out.append(("term_outside_contract", f"result.subject: {subject['class']} is not a class of the contract"))
    if kind == "traversal":
        out += traversal_findings(spec, caps)
    elif "label" not in subject or "statement" not in result or "limit" not in result:
        out.append(("parameter_mismatch", "result needs subject.label, statement and limit"))
    columns = result.get("columns") or []
    for column in columns:
        if column.get("type") not in tpl.COLUMN_TYPES:
            out.append(("column_type", f"column {column.get('name')}: the type {column.get('type')!r} is unknown"))
        if "values" in column and column.get("type") != "enum":
            out.append(("column_type", f"column {column.get('name')}: only an enum column states values"))
        if "scale" in column and column.get("type") != "decimal":
            out.append(("column_type", f"column {column.get('name')}: only a decimal column states a scale"))
    cnames = [c.get("name") for c in columns]
    if len(set(cnames)) != len(cnames):
        out.append(("parameter_mismatch", "two columns have the same name"))
    if total:
        group_size = [c for c in columns if c.get("name") == "group_size"]
        if not group_size or group_size[0].get("type") != "integer":
            out.append(("aggregate_rule", "an aggregate needs a column group_size of type integer"))
        for column in columns:
            if column.get("type") not in tpl.TOTAL_COLUMN_TYPES:
                out.append(("aggregate_rule", f"a total carries no record and no free text: column {column.get('name')} "
                                              f"is {column.get('type')}, not one of {', '.join(tpl.TOTAL_COLUMN_TYPES)}"))
            elif column.get("type") == "enum" and not column.get("values"):
                out.append(("aggregate_rule", f"a total states the values of an enum column: {column.get('name')} has none"))
        enum_vars = {c.get("var") for c in columns if c.get("type") == "enum"}
        for name in tpl.PLACEHOLDER_RE.findall(subject.get("label", "")):
            if name not in enum_vars:
                out.append(("aggregate_rule", f"the label of a total names enum columns only; {{{name}}} is not one"))
        column_vars = {c.get("var") for c in columns}
        for name in tpl.PLACEHOLDER_RE.findall(result.get("statement", "")):
            if name not in column_vars:
                out.append(("aggregate_rule", f"the statement of a total names columns only; {{{name}}} is not one"))
    elif any(c.get("name") == "group_size" for c in columns):
        out.append(("aggregate_rule", "a column group_size belongs to an aggregate only"))
    return out


def node_cap_ceiling(caps: dict) -> int:
    from .algorithms import caps_limits
    return caps_limits(caps)[0]


def traversal_findings(spec: dict, caps: dict) -> list:
    out = []
    block = spec.get("traversal")
    result = spec.get("result") or {}
    if not isinstance(block, dict):
        return [("traversal_rule", "a traversal states a traversal block (form, seed, frontier_column)")]
    form = block.get("form")
    if form not in FORMS:
        out.append(("traversal_rule", "traversal.form is stepwise or bounded"))
    params = {p.get("name"): p for p in spec.get("parameters") or []}
    seed = block.get("seed")
    if seed not in params or params[seed].get("type") != "entity":
        out.append(("traversal_rule", "traversal.seed names an entity parameter"))
    if form == "stepwise":
        column = block.get("frontier_column")
        types = {c.get("var"): c.get("type") for c in result.get("columns") or []}
        if types.get(column) != "entity":
            out.append(("traversal_rule", "traversal.frontier_column names an entity column"))
    cap = spec.get("node_cap")
    ceiling = node_cap_ceiling(caps)
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= ceiling:
        out.append(("traversal_rule", f"node_cap is set, a whole number from 1 to {ceiling} (caps.projection_max_nodes)"))
    if "limit" in result:
        out.append(("traversal_rule", "a traversal has no limit: the node cap bounds it"))
    if "label" not in (result.get("subject") or {}) or "statement" not in result:
        out.append(("parameter_mismatch", "result needs subject.label and statement"))
    return out


def _aggregates_in(expr) -> bool:
    stack = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, cn.Subquery):
            continue
        if isinstance(node, cn.FuncCall) and node.key in AGGREGATES:
            return True
        stack.extend(cn.children(node))
    return False


def _analyse(view, text: str, spec: dict, caps: dict):
    try:
        tree = parse(text)
    except CypherError as error:
        line = text[:error.pos].count("\n") + 1 if isinstance(text, str) else 1
        return None, None, [(error.code, f"{error.message} (line {line})")]
    analysis = Analysis(view, spec, caps)
    analysis.run(tree)
    return tree, analysis, list(analysis.findings)


def check(view, operation: str, text: str, spec: dict, caps: dict | None = None) -> list:
    """Every rule for one Cypher template: the text, the .yaml and how they fit."""
    caps = caps or {}
    out = spec_findings(view, operation, spec, caps)
    kind = spec.get("kind", "graph")
    if kind not in CYPHER_KINDS:
        out.append(("pattern_kind", f"a .cypher template has the kind graph or traversal, not {kind!r}"))
        return out
    if out:
        return out
    tree, analysis, findings = _analyse(view, text, spec, caps)
    out += findings
    if tree is None:
        return out
    seed = analysis.seed
    for name in sorted(set(analysis.params) - analysis.used - ({seed} if seed else set())):
        out.append(("parameter_mismatch", f"the parameter {name} is not used in the query"))
    if analysis.form == "stepwise" and set(STEP_PARAMETERS) - analysis.step_params:
        out.append(("traversal_rule", "the step of a stepwise traversal uses $_frontier and $_visited"))
    for name, parameter in sorted(analysis.params.items()):
        if parameter.get("type") == "decimal" and name in analysis.used:
            scales = analysis.param_scales.get(name, set())
            if len(scales) != 1:
                out.append(("missing_scale", f"the decimal parameter {name} must be compared with decimal properties "
                                             f"of one scale (found {sorted(scales) or 'none'})"))
                out.append(("decimal_expression", f"the decimal parameter {name} is not compared with one decimal "
                                                  "property"))
    out += result_findings(analysis, spec)
    return list(dict.fromkeys(out))


def result_findings(analysis: Analysis, spec: dict) -> list:
    out = []
    result = spec["result"]
    subject = result.get("subject") or {}
    total = bool(spec.get("aggregate"))
    columns = result.get("columns") or []
    final, found = analysis.final, analysis.columns
    if final is None:
        return out
    aggregated = any(_aggregates_in(item.expr) for item in final.items)
    if total and not aggregated:
        out.append(("aggregate_rule", "an aggregate must group its rows (an aggregate function in RETURN)"))
    if total:
        entry = found.get("group_size")
        if entry is not None and not (isinstance(entry[0].expr, cn.FuncCall) and entry[0].expr.key == "count"):
            out.append(("aggregate_rule", "group_size is a count(...) in the final RETURN"))
    if not total and aggregated:
        out.append(("aggregate_rule", "a template with aggregate: false has no aggregate function in its final RETURN "
                                      "(the compiler adds the provenance columns there); aggregate in a WITH"))
    wanted = [(f"column {c.get('name')}", c.get("var")) for c in columns]
    if not total:
        wanted = [("result.subject.var", subject.get("var"))] + wanted
    for where, name in wanted:
        if name not in found:
            out.append(("parameter_mismatch", f"{where}: {name} is not returned by the query"))
    extra = {"_step"} if spec.get("kind") == "traversal" else set()
    for where, sentence in (("result.statement", result.get("statement", "")),
                            ("result.subject.label", subject.get("label", ""))):
        for name in tpl.PLACEHOLDER_RE.findall(sentence):
            if name not in found and name not in extra:
                out.append(("parameter_mismatch", f"{where}: {{{name}}} is not returned by the query"))
    for alias, (item, info) in found.items():
        if info.kind != "value":
            out.append(("column_type", f"{alias}: a column returns a value (an entity as v.id), never a node, "
                                       "relationship, path or list"))
    entity_aliases = set()
    for column in columns:
        entry = found.get(column.get("var"))
        if entry is None:
            continue
        item, info = entry
        if column.get("type") == "entity":
            is_param = info.param is not None and analysis.params.get(info.param, {}).get("type") == "entity"
            if info.id_of is None and not is_param:
                out.append(("column_type", f"column {column['name']}: an entity column is v.id of a labelled node or "
                                           "an entity parameter"))
            else:
                entity_aliases.add(column.get("var"))
        elif info.types and column.get("type") not in info.types:
            out.append(("column_type", f"column {column['name']}: declared {column['type']}, but {column['var']} holds "
                                       f"{' or '.join(sorted(info.types))}"))
        if column.get("type") == "decimal" and "scale" not in column and len(info.scales) != 1:
            out.append(("missing_scale", f"column {column['name']}: {column['var']} is computed or bound to more than "
                                         "one property; state its scale"))
    if not total:
        entry = found.get(subject.get("var"))
        if entry is not None:
            item, info = entry
            cls = term_name(subject.get("class"))
            if info.id_of is None:
                out.append(("subject_class", f"result.subject: {subject.get('var')} must be v.id of a node"))
            elif cls not in info.classes:
                out.append(("subject_class", f"result.subject: the query does not say that {subject.get('var')} is a "
                                             f"{subject.get('class')} (write :{gm.label(cls) if cls else '?'} on its node, "
                                             "or bind an entity parameter of that class)"))
            else:
                entity_aliases.add(subject.get("var"))
        provenance = result.get("provenance_of")
        if provenance is not None and provenance_var(analysis, provenance) is None:
            out.append(("parameter_mismatch", f"result.provenance_of: {provenance} must be v.id of a returned node or a "
                                              "node or relationship variable visible at the RETURN"))
        for name, parameter in sorted(analysis.params.items()):
            if parameter.get("type") != "entity" or (name not in analysis.used and name != analysis.seed):
                continue
            if not any(name in found[alias][1].params for alias in entity_aliases):
                out.append(("parameter_mismatch", f"the entity parameter {name} is not returned in every row as an "
                                                  "entity column or as the subject"))
    else:
        column_vars = {c.get("var") for c in columns}
        surplus = sorted(set(found) - column_vars)
        if surplus:
            out.append(("aggregate_rule", f"a total returns exactly the values of its columns; also returned: {surplus}"))
    out += order_findings(final, found, columns, subject, total)
    return out


def provenance_var(analysis: Analysis, name: str) -> str | None:
    entry = analysis.columns.get(name)
    if entry is not None and entry[1].id_of is not None:
        return entry[1].id_of
    info = analysis.final_scope.get(name)
    if info is not None and info.kind in ("node", "rel"):
        return name
    return None


def order_findings(final: cn.Return, found: dict, columns: list, subject: dict, total: bool) -> list:
    if not final.order:
        return [("clause_not_allowed", "the final RETURN is followed by ORDER BY, so that a cut at the limit is the "
                                       "same every time")]
    last = final.order[-1].expr
    if total:
        unique = {c.get("var") for c in columns if c.get("type") == "enum"}
    else:
        unique = {c.get("var") for c in columns if c.get("type") == "entity"} | {subject.get("var")}
    if isinstance(last, cn.Var) and last.name in unique:
        return []
    if isinstance(last, cn.Prop) and last.key == "id" and isinstance(last.subject, cn.Var):
        id_vars = {found[a][1].id_of for a in unique if a in found}
        if last.subject.name in id_vars:
            return []
    return [("clause_not_allowed", "the last ORDER BY key cannot be equal in two rows: the subject or an entity "
                                   "column" + (" (in a total: a group key)" if total else ""))]


# --- The generator ---------------------------------------------------------------------------------


class _Fresh:
    def __init__(self):
        self.counts: dict = {}

    def __call__(self, prefix: str) -> str:
        number = self.counts.get(prefix, 0) + 1
        self.counts[prefix] = number
        return f"{prefix}{number}"


def _map_tree(node, fn):
    """Replace every node below `node` by fn(child), depth first (children before parents)."""
    for f in fields(node):
        setattr(node, f.name, _map_value(getattr(node, f.name), fn))
    return node


def _map_value(value, fn):
    if isinstance(value, cn.Node):
        return fn(_map_tree(value, fn))
    if isinstance(value, list):
        return [_map_value(v, fn) for v in value]
    if isinstance(value, tuple):
        return tuple(_map_value(v, fn) for v in value)
    return value


def _and(where, extra: list):
    conds = ([where] if where is not None else []) + extra
    if not conds:
        return None
    out = conds[0]
    for cond in conds[1:]:
        out = cn.BinOp("AND", out, cond)
    return out


def _not_denied(var: str):
    return cn.UnaryOp("NOT", cn.BinOp("IN", cn.Prop(cn.Var(var), "id"), cn.Param("deny")))


def _path_not_denied(path_var: str):
    return cn.Quantifier("all", "_x", cn.FuncCall("nodes", [cn.Var(path_var)]), _not_denied("_x"))


def _needs_path(element: cn.PathElement, selector) -> bool:
    return bool(selector) or any(isinstance(p, cn.QuantifiedPath) or (isinstance(p, cn.RelPattern) and
                                 (p.length is not None or p.quantifier is not None)) for p in element.parts)


def _deny_element(element: cn.PathElement, path_var, selector, fresh) -> tuple:
    """(path variable, conditions) that keep every node of the element out of $deny."""
    conds = []
    for part in element.parts:
        if isinstance(part, cn.NodePattern):
            if part.var is None:
                part.var = fresh("_n")
            conds.append(_not_denied(part.var))
    if _needs_path(element, selector):
        if path_var is None:
            path_var = fresh("_p")
        conds.append(_path_not_denied(path_var))
    return path_var, conds


def inject_deny(tree: cn.Query, fresh) -> None:
    """The $deny filter on every node the query touches (kinds traversal and algorithm)."""
    def visit(node):
        if isinstance(node, cn.Match) or (isinstance(node, cn.Subquery) and node.patterns is not None):
            conds = []
            for pattern in node.patterns:
                pattern.var, found = _deny_element(pattern.element, pattern.var, pattern.selector, fresh)
                conds += found
            node.where = _and(node.where, conds)
        elif isinstance(node, cn.PatternComp):
            node.path_var, conds = _deny_element(node.element, node.path_var, None, fresh)
            node.where = _and(node.where, conds)
        return node

    _map_tree(tree, visit)


def _typed_parameters(tree: cn.Query, params: dict) -> None:
    """A date or dateTime parameter is bound as text and read with date() / datetime() (compiler text)."""
    wrap = {"date": "date", "dateTime": "datetime"}

    def visit(node):
        if isinstance(node, cn.Param) and params.get(node.name, {}).get("type") in wrap:
            return cn.FuncCall(wrap[params[node.name]["type"]], [node])
        return node

    _map_tree(tree, visit)


def _walls_union(paths: list, var: str | None):
    """The union of the walls of the nodes of these paths (and of var), for _prov_walls."""
    sources = []
    for path in paths:
        sources.append(cn.FuncCall("nodes", [cn.Var(path)]))
    if var is not None:
        sources.append(cn.ListLit([cn.Var(var)]))
    if not sources:
        return cn.ListLit([])
    nodes_list = sources[0]
    for extra in sources[1:]:
        nodes_list = cn.BinOp("+", nodes_list, extra)
    # reduce is not allowed in team text; the compiler writes it here
    return cn.Reduce("_w", cn.ListLit([]), "_y", nodes_list,
                     cn.BinOp("+", cn.Var("_w"),
                              cn.ListComp("_z", cn.Prop(cn.Var("_y"), "walls"),
                                          cn.UnaryOp("NOT", cn.BinOp("IN", cn.Var("_z"), cn.Var("_w"))), None)))


def compile_cypher(view, operation: str, text: str, spec: dict, caps: dict | None = None) -> dict:
    """The Cypher members of a compiled template that passed check()."""
    caps = caps or {}
    tree, analysis, _ = _analyse(view, text, spec, caps)
    kind = spec.get("kind", "graph")
    result = spec["result"]
    total = bool(spec.get("aggregate"))
    fresh = _Fresh()
    final = analysis.final
    prov = None if total else provenance_var(analysis, result["provenance_of"])
    deny = kind in DENY_KINDS
    if deny:
        inject_deny(tree, fresh)
    if prov is not None:
        final.items += [cn.Item(cn.Prop(cn.Var(prov), key), alias) for key, alias in PROV_ITEMS]
        if kind == "traversal":
            index = tree.clauses.index(final)
            paths = []
            for clause in reversed(tree.clauses[:index]):
                if isinstance(clause, cn.With):
                    break
                if isinstance(clause, cn.Match) and not clause.optional:
                    paths += [p.var for p in clause.patterns if p.var and _needs_path(p.element, p.selector)]
            final.items.append(cn.Item(_walls_union(sorted(set(paths)), prov), "_prov_walls"))
    limit = int(spec["node_cap"]) if kind == "traversal" else int(result["limit"]) + 1
    final.limit = cn.Literal(limit, "integer", str(limit))
    params = {p["name"]: p for p in spec.get("parameters") or []}
    _typed_parameters(tree, params)
    cypher = BUILD_MATCH + "\n" + render(tree)
    parameters = []
    for p in spec.get("parameters") or []:
        scale = next(iter(analysis.param_scales.get(p["name"], {None}))) if p["type"] == "decimal" else None
        parameters.append({"encoder": p["type"], "name": p["name"], "scale": scale})
    columns_scale = {}
    for column in result.get("columns") or []:
        if column.get("type") == "decimal":
            entry = analysis.columns.get(column["var"])
            scales = entry[1].scales if entry else set()
            columns_scale[column["name"]] = int(column["scale"]) if "scale" in column else next(iter(scales), None)
    traversal = None
    if kind == "traversal":
        block = spec["traversal"]
        traversal = {"form": block["form"], "frontier_column": block.get("frontier_column"), "seed": block["seed"],
                     "step": cypher if block["form"] == "stepwise" else None}
    return {"cypher": cypher, "cypher_parameters": parameters, "deny": deny, "column_scales": columns_scale,
            "traversal": traversal, "node_cap": int(spec["node_cap"]) if kind == "traversal" else None}
