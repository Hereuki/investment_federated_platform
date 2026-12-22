"""Reading a query template: parse it and list what it holds (generated-layout.md, 4.4).

The query is parsed with rdflib's SPARQL parser and translated to its algebra, so the checks
read the patterns, not the text. Nothing here knows a contract; templates.py judges.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from pyparsing import ParseResults
from rdflib import URIRef, Variable
from rdflib.namespace import RDF
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from rdflib.plugins.sparql.parserutils import CompValue

from .common import IFP_NS

BLANK_RE = re.compile(r"\?_p_([A-Za-z0-9_]+)")
IFP_LINK = URIRef(IFP_NS + "Link")


def _item(node, key):
    """A member of a parse node, or None. CompValue.get would return the key."""
    return dict.get(node, key)


def _walk(node, visit, optional=False):
    if isinstance(node, CompValue):
        visit(node, optional)
        inside = optional or node.name == "OptionalGraphPattern"
        for value in dict.values(node):
            _walk(value, visit, inside)
    elif isinstance(node, (list, tuple, set, frozenset, ParseResults)):
        for value in node:
            _walk(value, visit, optional)
    else:
        visit(node, optional)


def variables_in(node) -> list[str]:
    found = []

    def visit(item, _optional):
        if isinstance(item, Variable):
            found.append(str(item))

    _walk(node, visit)
    return found


class _Groups:
    """Which variables are tied together by a pattern, a BIND, a total or a FILTER."""

    def __init__(self):
        self.parent = {}

    def find(self, name):
        self.parent.setdefault(name, name)
        while self.parent[name] != name:
            name = self.parent[name]
        return name

    def tie(self, names):
        names = list(names)
        for name in names:
            self.parent[self.find(name)] = self.find(names[0])

    def parts(self) -> tuple:
        groups = {}
        for name in self.parent:
            groups.setdefault(self.find(name), set()).add(name)
        return tuple(sorted(tuple(sorted(group)) for group in groups.values()))


def _link_problems(triples: list) -> list[str]:
    """A link node is read together with its relation, between the same two ends."""
    out = []
    names = {n: URIRef(IFP_NS + n) for n in ("linkRelation", "linkFrom", "linkTo")}
    for link in sorted({s for s, p, o in triples if p == RDF.type and o == IFP_LINK}, key=str):
        parts = {}
        for name, address in names.items():
            found = [o for s, p, o in triples if s == link and p == address]
            if len(found) != 1:
                out.append(f"?{link}: a link node names ifp:{name} once")
            else:
                parts[name] = found[0]
        if len(parts) == 3 and (parts["linkFrom"], parts["linkRelation"], parts["linkTo"]) not in triples:
            out.append(f"?{link}: the query does not hold the relation itself between the two ends of the link")
    return out


class Query(NamedTuple):
    form: str  # SelectQuery, AskQuery, ...
    names: frozenset  # the kinds of parse nodes
    variables: frozenset  # every variable name
    required: frozenset  # variables seen outside every OPTIONAL
    selected: tuple  # the variables of the outer SELECT, in order; () for SELECT *
    addresses: frozenset  # every address written in the query
    prefixes: dict  # prefix -> address
    path_mods: tuple  # the *, + and ? found on paths
    has_top_limit: bool
    variable_predicates: tuple
    parts: tuple  # groups of variables that no pattern ties together
    link_problems: tuple
    triples: tuple  # every triple pattern, sub-queries included
    binds: tuple  # (variable, what it is bound to)
    counts: frozenset  # variables that hold the result of a COUNT
    ordered: bool
    subqueries: int
    nested_subquery: bool
    outer_total: bool  # GROUP BY or an aggregate function outside every sub-query


def parse(text: str) -> tuple[Query | None, list[tuple[str, str]]]:
    """Parse one query. Returns what was found in it, and (code, sentence) for each refusal."""
    try:
        tree = parseQuery(text)
    except Exception as error:  # noqa: BLE001 - pyparsing raises its own classes
        try:
            parseUpdate(text)
        except Exception:  # noqa: BLE001
            first = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
            return None, [("forbidden_sparql", f"the query does not parse: {first}")]
        return None, [("forbidden_sparql", "an update is not allowed, only SELECT or ASK")]

    prologue, query = tree[0], tree[1]
    prefixes = {}
    for declaration in prologue:
        if isinstance(declaration, CompValue) and declaration.name == "PrefixDecl":
            prefixes[_item(declaration, "prefix") or ""] = str(_item(declaration, "iri"))

    names, variables, required, addresses, mods, unknown = set(), set(), set(), set(), [], set()

    def visit(node, _optional):
        if isinstance(node, CompValue):
            names.add(node.name)
            if node.name == "pname":
                prefix = _item(node, "prefix") or ""
                if prefix in prefixes:
                    addresses.add(URIRef(prefixes[prefix] + (_item(node, "localname") or "")))
                else:
                    unknown.add(prefix)
            if node.name == "PathElt" and _item(node, "mod"):
                mods.append(str(_item(node, "mod")))
        elif isinstance(node, Variable):
            variables.add(str(node))
        elif isinstance(node, URIRef):
            addresses.add(node)

    def visit_pattern(node, optional):
        if isinstance(node, Variable) and not optional:
            required.add(str(node))

    _walk(query, visit)
    _walk(_item(query, "where"), visit_pattern)

    findings = []
    for prefix in sorted(unknown):
        findings.append(("forbidden_sparql", f"the prefix {prefix}: is not declared"))
    for prefix, address in sorted(prefixes.items()):
        if prefix == "ifp" and address != IFP_NS:
            findings.append(("forbidden_sparql", f"the prefix ifp: must stand for {IFP_NS}"))
        elif prefix not in ("ifp", "xsd"):
            findings.append(("forbidden_sparql", f"a template declares ifp: and xsd: only, not {prefix}:"))
        elif prefix == "xsd" and address != "http://www.w3.org/2001/XMLSchema#":
            findings.append(("forbidden_sparql", "the prefix xsd: must stand for the XML Schema address"))

    selected = []
    for item in _item(query, "projection") or []:
        variable = _item(item, "var") or _item(item, "evar")
        if variable is not None:
            selected.append(str(variable))
        if _item(item, "evar") is not None:
            inside = set(variables_in(_item(item, "expr")))
            kinds = set()
            _walk(_item(item, "expr"), lambda n, _o: kinds.add(n.name) if isinstance(n, CompValue) else None)
            if inside <= required or any(kind.startswith("Aggregate_") for kind in kinds):
                required.add(str(_item(item, "evar")))

    depths = []
    outer_total = [_item(query, "groupby") is not None]

    def visit_depth(node, depth):
        if isinstance(node, CompValue):
            if node.name == "SubSelect":
                depth += 1
                depths.append(depth)
            elif depth == 0 and node.name.startswith("Aggregate_"):
                outer_total[0] = True
            for value in dict.values(node):
                visit_depth(value, depth)
        elif isinstance(node, (list, tuple, set, frozenset, ParseResults)):
            for value in node:
                visit_depth(value, depth)

    visit_depth(query, 0)

    variable_predicates, triples, binds, counts = [], [], [], set()
    groups = _Groups()
    if not unknown:
        try:
            algebra = translateQuery(parseQuery(text)).algebra
        except Exception as error:  # noqa: BLE001
            findings.append(("forbidden_sparql", f"the query cannot be read: {error}"))
        else:

            def visit_algebra(node, _optional):
                if not isinstance(node, CompValue):
                    return
                if node.name == "BGP":
                    for triple in _item(node, "triples") or []:
                        if isinstance(triple[1], Variable):
                            variable_predicates.append(str(triple[1]))
                        groups.tie(variables_in(triple))
                        triples.append(tuple(triple))
                elif node.name == "Extend":
                    binds.append((str(_item(node, "var")), _item(node, "expr")))
                    if variables_in(_item(node, "expr")):
                        groups.tie(variables_in([_item(node, "var"), _item(node, "expr")]))
                elif node.name.startswith("Aggregate_"):
                    if node.name == "Aggregate_Count":
                        counts.add(str(_item(node, "res")))
                    groups.tie(variables_in([_item(node, "vars"), _item(node, "res")]))
                elif node.name == "Filter":
                    groups.tie(variables_in(_item(node, "expr")))

            _walk(algebra, visit_algebra)

    return (
        Query(
            form=query.name,
            names=frozenset(names),
            variables=frozenset(variables),
            required=frozenset(required),
            selected=tuple(selected),
            addresses=frozenset(addresses),
            prefixes=prefixes,
            path_mods=tuple(mods),
            has_top_limit=_item(query, "limitoffset") is not None,
            variable_predicates=tuple(variable_predicates),
            parts=groups.parts(),
            link_problems=tuple(_link_problems(triples)),
            triples=tuple(triples),
            binds=tuple(binds),
            counts=frozenset(counts),
            ordered=_item(query, "orderby") is not None,
            subqueries=len(depths),
            nested_subquery=any(depth > 1 for depth in depths),
            outer_total=outer_total[0],
        ),
        findings,
    )


def form_findings(query: Query) -> list[tuple[str, str]]:
    """The rules for the .rq file that need no contract (4.4, code forbidden_sparql)."""
    out = []
    if query.form not in ("SelectQuery", "AskQuery"):
        out.append(("forbidden_sparql", f"{query.form}: only SELECT or ASK is allowed"))
    if "ServiceGraphPattern" in query.names:
        out.append(("forbidden_sparql", "SERVICE is not allowed"))
    for mod in query.path_mods:
        out.append(("forbidden_sparql", f"a path of unknown length ({mod}) is not allowed"))
    if "PathNegatedPropertySet" in query.names:
        out.append(("term_outside_contract", "a negated path (!) reaches terms outside the contract"))
    for name in query.variable_predicates:
        out.append(("term_outside_contract", f"?{name} stands where a relation or property must be named"))
    if "DatasetClause" in query.names or "GraphGraphPattern" in query.names:
        out.append(("forbidden_sparql", "FROM and GRAPH are not allowed: a build is one graph"))
    if query.has_top_limit:
        out.append(("forbidden_sparql", "LIMIT and OFFSET are not written by the team: the compiler sets LIMIT"))
    if query.form == "SelectQuery" and not query.selected:
        out.append(("forbidden_sparql", "SELECT * is not allowed: name the variables"))
    if query.form == "SelectQuery" and not query.ordered:
        out.append(("forbidden_sparql", "a SELECT template ends with an ORDER BY, so that a cut at the limit is the same every time"))
    if query.subqueries > 1 or query.nested_subquery:
        out.append(("forbidden_sparql", "at most one sub-query, not nested"))
    if len(query.parts) > 1:
        shown = "; ".join(", ".join(f"?{n}" for n in part if not n.startswith("__")) for part in query.parts)
        out.append(("forbidden_sparql", f"the query has parts that share no variable (a cross product): {shown}"))
    for problem in query.link_problems:
        out.append(("forbidden_sparql", problem))
    for name in sorted(query.variables):
        if name.startswith("_") and not name.startswith("_p_"):
            out.append(("forbidden_sparql", f"?{name}: names that start with _ belong to the compiler"))
    return out


def bound_from(query: Query, blank: str) -> set[str]:
    """The variables a BIND fills from one variable, the variable itself included."""
    out = {blank}
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out and name not in out:
                out.add(name)
                changed = True
    return out
