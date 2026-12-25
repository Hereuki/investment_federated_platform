"""The Research builds of the demo data as Neo4j slot files, and the answers they must give.

Branches 47 and 48 (phase H). The parity harness of this agent, step 1 of 2 (step 2 is
neo4j_check.py, run on a throw-away slot by run_l2.sh).

It takes the standing builds of the Research agent exactly as the semantics checker builds them
from the files the generators write (tests/semantics/generatedworld.py: the accepted rows, the
wall scope, the version in force, the projection), and

  1. writes each build as the files of step 1 of the slot's load sequence (drawing 07): one CSV
     per label (n_<label>.csv) and per relationship type (e_<type>.csv), sorted by id, plus the
     :Build node and the neo4j-admin arguments (import.args). The ontology-to-label map of
     drawing 07: a class is a label, an object property a relationship type in upper snake
     case, an ifp:Link a relationship with its attributes and weight; decimals are scaled
     integers (value x 10^scale, the scale of the ontology); every node and relationship carries
     the provenance properties source, validFrom, validTo and knownAt (generated-layout.md 4.4,
     "The Cypher form"). The tag properties walls and residency are not written: no template
     reads them and the publish wall tests are the builder's (branch 44).
  2. with --write-expected, writes expected.yaml next to this file: for every test question of
     agents/research/questions.yaml on one of the 12 look-ups, in each of its cells and wall
     scopes, every row the SPARQL template gives on that build (values in order, provenance) -
     the answer the Cypher rewrite must give too (the parity of the switch procedure, step 3);
     and for the graph operations of branch 48 the answers computed here with networkx,
     independently of Neo4j and GDS (reach, paths, the planted community, shared neighbours).

Run inside the semantics checker image, or any Python with tests/semantics/requirements.txt
and networkx:

    python agents/research/parity/export.py --out <folder> [--write-expected]
"""

from __future__ import annotations

import argparse
import csv
import decimal
import json
import pathlib
import re
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tests" / "semantics"))

import agentlib  # noqa: E402
import generatedworld  # noqa: E402
import networkx as nx  # noqa: E402
import semlib  # noqa: E402
from rdflib import RDF, Literal, URIRef  # noqa: E402
from rdflib.namespace import XSD  # noqa: E402

AGENT = "research"
IFP = semlib.IFP
CELLS = ("eu", "us")
SCOPES = ("public", "rl01")
LOOKUPS = ["instrument_count", "issuer_count", "issuer_count_by_sector", "issuer_deal_events", "issuer_esg",
           "issuer_instruments", "issuer_macro_sensitivities", "issuer_officers", "issuer_peers", "issuer_profile",
           "issuer_suppliers", "issuer_suppliers_of_suppliers"]
LINK_TERMS = {IFP.linkRelation, IFP.linkFrom, IFP.linkTo}
BUILD_ID = {f"{c}-{s}": "b_47" + f"{c}{s}".encode().hex().ljust(28, "0")[:28] for c in CELLS for s in SCOPES}


def rel_type(relation: str) -> str:
    """ifp:suppliesTo -> SUPPLIES_TO (drawing 07, the ontology mapping)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", relation).upper()


def view(cell: str, scope: str):
    return generatedworld.build(AGENT, cell, scope)


def to_property_graph(found) -> tuple[dict, list]:
    """The rdflib graph of a build as nodes (label -> id -> properties) and relationships."""
    graph = found.graph
    scales = agentlib.scales()
    nodes: dict[str, dict[str, dict]] = {}
    ident_of = {}

    def value(term: URIRef, literal: Literal):
        if literal.datatype == XSD.decimal and term in scales:
            scaled = decimal.Decimal(str(literal)).scaleb(scales[term])
            assert scaled == scaled.to_integral_value(), (term, literal)
            return ("long", int(scaled))
        if literal.datatype == XSD.decimal:
            return ("double", float(str(literal)))
        if literal.datatype in (XSD.integer, XSD.int, XSD.long):
            return ("long", int(str(literal)))
        if literal.datatype == XSD.date:
            return ("date", str(literal))
        if literal.datatype == XSD.dateTime:
            return ("datetime", str(literal))
        if literal.datatype == XSD.boolean:
            return ("boolean", str(literal).lower())
        return ("string", str(literal))

    def provenance(subject) -> dict:
        p = found.provenance.get(subject, {})
        # The types of the export plan (generated/builder/<projection>.export.json).
        out = {"source": ("string", p.get("data_product")), "validFrom": ("date", p.get("valid_from")),
               "knownAt": ("datetime", p.get("known_at"))}
        if p.get("valid_to"):
            out["validTo"] = ("date", p["valid_to"])
        return {k: v for k, v in out.items() if v[1] is not None}

    for subject, cls in graph.subject_objects(RDF.type):
        if cls == IFP.Link:
            continue
        ident = agentlib.entity_id(subject)
        ident_of[subject] = ident
        props = {"id": ("string", ident)}
        for term, literal in graph.predicate_objects(subject):
            if isinstance(literal, Literal):
                props[semlib.local(term)] = value(term, literal)
        props.update(provenance(subject))
        nodes.setdefault(semlib.local(cls), {})[ident] = props
    rels = []
    for link in graph.subjects(RDF.type, IFP.Link):
        relation = graph.value(link, IFP.linkRelation)
        start, end = graph.value(link, IFP.linkFrom), graph.value(link, IFP.linkTo)
        props = {}
        for term, literal in graph.predicate_objects(link):
            if isinstance(literal, Literal) and term not in LINK_TERMS:
                props[semlib.local(term)] = value(term, literal)
        props.update(provenance(link))
        rels.append({"type": rel_type(semlib.local(relation)), "from": ident_of[start], "to": ident_of[end],
                     "props": props})
    rels.sort(key=lambda r: (r["type"], r["from"], r["to"]))
    return nodes, rels


def write_build(out: pathlib.Path, key: str, nodes: dict, rels: list, cell: str, scope: str) -> dict:
    """The files of step 1 of the load sequence for one build, and its manifest."""
    folder = out / key
    folder.mkdir(parents=True, exist_ok=True)
    args = []
    for label in sorted(nodes):
        rows = nodes[label]
        columns: dict[str, str] = {}
        for props in rows.values():
            for name, (kind, _) in props.items():
                columns.setdefault(name, kind)
        names = ["id"] + sorted(n for n in columns if n != "id")
        header = ["id:ID"] + [n if columns[n] == "string" else f"{n}:{columns[n]}" for n in names[1:]]
        path = folder / f"n_{semlib.snake(label)}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            for ident in sorted(rows):
                w.writerow(["" if rows[ident].get(n) is None else rows[ident][n][1] for n in names])
        args.append(f"--nodes={label}=/slot/import/n_{semlib.snake(label)}.csv")
    by_type: dict[str, list] = {}
    for rel in rels:
        by_type.setdefault(rel["type"], []).append(rel)
    for typ in sorted(by_type):
        columns = {}
        for rel in by_type[typ]:
            for name, (kind, _) in rel["props"].items():
                columns.setdefault(name, kind)
        names = sorted(columns)
        header = [":START_ID", ":END_ID"] + [n if columns[n] == "string" else f"{n}:{columns[n]}" for n in names]
        path = folder / f"e_{typ.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            for rel in by_type[typ]:
                w.writerow([rel["from"], rel["to"]] + ["" if rel["props"].get(n) is None else rel["props"][n][1]
                                                       for n in names])
        args.append(f"--relationships={typ}=/slot/import/e_{typ.lower()}.csv")
    build = {"id": BUILD_ID[key], "buildId": BUILD_ID[key], "projection": AGENT, "wallScope": f"{cell}-{scope}",
             "region": cell.upper()}
    with (folder / "n_build.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["id:ID", "buildId", "projection", "wallScope", "region"])
        w.writerow([build[k] for k in ("id", "buildId", "projection", "wallScope", "region")])
    args.append("--nodes=Build=/slot/import/n_build.csv")
    (folder / "import.args").write_text("\n".join(args) + "\n", encoding="utf-8")
    manifest = {"build": build, "labels": sorted(nodes) + ["Build"], "nodes": sum(len(v) for v in nodes.values()),
                "relationships": len(rels)}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


# ------------------------------------------------------------------ expected answers: look-ups


def column_scales(operation: str) -> dict:
    spec = agentlib.template_spec(AGENT, operation)
    query, _ = agentlib.parse(agentlib.template_text(AGENT, operation))
    return {c["name"]: agentlib.column_scale(query, c) for c in spec["result"]["columns"] if c["type"] == "decimal"}


def lookup_expectations() -> list[dict]:
    """Every test question on a look-up, in each of its cells and scopes: every row SPARQL gives."""
    out = []
    questions = yaml.safe_load((ROOT / "agents" / AGENT / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    for question in questions:
        operation = question["expect"]["operation"]
        if operation not in LOOKUPS:
            continue
        for cell in agentlib.question_cells(question):
            expect = agentlib.for_cell(question["expect"], cell)
            for scope in question["scopes"]:
                result = generatedworld.run(AGENT, operation, cell, scope, expect["parameters"])
                out.append({"question": question["id"], "build": f"{cell}-{scope}", "operation": operation,
                            "parameters": expect["parameters"], "truncated": result["truncated"],
                            "rows": [{"values": r["values"], "provenance": r["provenance"]} for r in result["rows"]]})
    return out


# ------------------------------------------------------------------ expected answers: graph operations


def supply_graph(nodes: dict, rels: list, deny: frozenset = frozenset()) -> nx.DiGraph:
    g = nx.DiGraph()
    g.add_nodes_from(i for i in nodes.get("Issuer", {}) if i not in deny)
    for r in rels:
        if r["type"] == "SUPPLIES_TO" and r["from"] not in deny and r["to"] not in deny:
            g.add_edge(r["from"], r["to"], weight=decimal.Decimal(str(r["props"]["weight"][1])))
    return g


def reach(g: nx.DiGraph, start: str, upstream: bool, max_levels: int = 10_000) -> list[dict]:
    """The level-by-level walk of the stepwise traversals: one row per supply link from the
    frontier to an issuer not visited yet (an issuer reached from two frontier issuers has two
    rows), each level ordered by (reached, via)."""
    if start not in g:
        return []
    visited, frontier, rows = {start}, [start], []
    for level in range(1, max_levels + 1):
        found = sorted({(nxt, here) for here in frontier
                        for nxt in (g.predecessors(here) if upstream else g.successors(here)) if nxt not in visited})
        if not found:
            break
        rows += [{"reached": n, "_step": level, "via": via} for n, via in found]
        visited |= {n for n, _ in found}
        frontier = sorted({n for n, _ in found})
    return rows


def paths(g: nx.DiGraph, a: str, b: str, k: int = 3) -> list[list[str]]:
    """Yen's k paths of the lowest summed weight on the weighted subgraph supply_chain."""
    if a not in g or b not in g or not nx.has_path(g, a, b):
        return []
    out = []
    for p in nx.shortest_simple_paths(g, a, b, weight="weight"):
        out.append(p)
        if len(out) == k:
            break
    return out


def path_costs(g: nx.DiGraph, p: list[str]) -> list[str]:
    """The cost column of each row of a path: the summed weight up to that node, at scale 3."""
    out, total = [], decimal.Decimal(0)
    for i, node in enumerate(p):
        if i:
            total += g.edges[p[i - 1], node]["weight"]
        out.append(f"{total.quantize(decimal.Decimal('0.001'), rounding=decimal.ROUND_HALF_UP):f}")
    return out


def neighbour_sets(nodes: dict, rels: list, deny: frozenset = frozenset()) -> dict[str, set]:
    nb = {i: set() for i in nodes.get("Issuer", {}) if i not in deny}
    for r in rels:
        if r["type"] in ("SUPPLIES_TO", "PEER_OF") and r["from"] in nb and r["to"] in nb and r["from"] != r["to"]:
            nb[r["from"]].add(r["to"])
            nb[r["to"]].add(r["from"])
    return nb


def jaccard(nb: dict, issuer: str, k: int = 10) -> list[dict]:
    if issuer not in nb:
        return []
    mine = nb[issuer]
    candidates = {c for n in mine for c in nb[n]} - {issuer}
    rows = []
    for c in candidates:
        shared = len(mine & nb[c])
        union = len(mine | nb[c])
        if shared:
            score = decimal.Decimal(shared) / decimal.Decimal(union)
            rows.append({"similar": c, "score": f"{score.quantize(decimal.Decimal('0.001'), rounding=decimal.ROUND_HALF_UP):f}"})
    rows.sort(key=lambda r: (-decimal.Decimal(r["score"]), r["similar"]))
    return rows[:k]


GRAPH_CASES = {
    # The planted supply chain of demo-world.md 7.1: ISS-GL-0005 -> ISS-GL-0003 -> ISS-GL-0042 <- ISS-GL-0006.
    "reach_up_0042": ("issuer_supplier_reach", {"issuer": "ISS-GL-0042"}),
    "reach_down_0005": ("issuer_customer_reach", {"issuer": "ISS-GL-0005"}),
    "paths_0005_0042": ("issuer_supply_paths", {"source": "ISS-GL-0005", "target": "ISS-GL-0042"}),
    "paths_0042_0005": ("issuer_supply_paths", {"source": "ISS-GL-0042", "target": "ISS-GL-0005"}),
    "community_planted": ("issuer_supply_community", {}),
    "neighbours_0001": ("issuer_similar_by_neighbours", {"node": "ISS-GL-0001"}),
    "neighbours_0042": ("issuer_similar_by_neighbours", {"node": "ISS-GL-0042"}),
}
DENY_CASE = ["ISS-GL-0003", "INS-GL-0003"]  # a restriction of Cobalt Semiconductors Inc, expanded


def deepest_start(g: nx.DiGraph) -> str:
    """The issuer whose upstream walk goes deepest (the smallest id among equals): the case of
    unknown depth on the generated (coined) part of the supply network."""
    best = max(sorted(g.nodes), key=lambda n: max([r["_step"] for r in reach(g, n, True)] or [0]))
    return best


def graph_expectations(builds: dict) -> dict:
    out = {"deny_case": DENY_CASE, "cases": []}
    for key, (nodes, rels) in builds.items():
        for deny in (frozenset(), frozenset(DENY_CASE)):
            g = supply_graph(nodes, rels, deny)
            nb = neighbour_sets(nodes, rels, deny)
            cases = dict(GRAPH_CASES)
            start = deepest_start(supply_graph(nodes, rels))
            cases["reach_up_deepest"] = ("issuer_supplier_reach", {"issuer": start})
            for name, (operation, params) in cases.items():
                entry = {"case": name, "build": key, "deny": sorted(deny), "operation": operation, "parameters": params}
                if operation == "issuer_supplier_reach":
                    entry["rows"] = reach(g, params["issuer"], True)
                elif operation == "issuer_customer_reach":
                    entry["rows"] = reach(g, params["issuer"], False)
                elif operation == "issuer_supply_paths":
                    entry["paths"] = paths(g, params["source"], params["target"])
                    entry["costs"] = [path_costs(g, p) for p in entry["paths"]]
                elif operation == "issuer_supply_community":
                    # The planted chain (the component of ISS-GL-0042) is a component of its own:
                    # whatever Louvain does elsewhere, its community is the whole component
                    # (checked on GDS by neo4j_check.py, which records the whole partition).
                    comp = sorted(nx.node_connected_component(g.to_undirected(), "ISS-GL-0042")) \
                        if "ISS-GL-0042" in g else []
                    entry["members"] = comp
                    entry["community"] = comp[0] if comp else None
                elif operation == "issuer_similar_by_neighbours":
                    entry["rows"] = jaccard(nb, params["node"])
                out["cases"].append(entry)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, help="folder for the build files (outside the repository)")
    parser.add_argument("--write-expected", action="store_true", help="write agents/research/parity/expected.yaml")
    a = parser.parse_args()
    out = pathlib.Path(a.out)
    builds, manifests = {}, {}
    for cell in CELLS:
        for scope in SCOPES:
            key = f"{cell}-{scope}"
            nodes, rels = to_property_graph(view(cell, scope))
            builds[key] = (nodes, rels)
            manifests[key] = write_build(out, key, nodes, rels, cell, scope)
            print(key, manifests[key]["nodes"], "nodes", manifests[key]["relationships"], "relationships")
    if a.write_expected:
        expected = {
            "comment": "Written by agents/research/parity/export.py --write-expected from the generated demo data; "
                       "checked on Neo4j by neo4j_check.py (run_l2.sh). Do not edit by hand.",
            "builds": {k: m["build"] for k, m in manifests.items()},
            "scales": {op: column_scales(op) for op in LOOKUPS},
            "lookups": lookup_expectations(),
            "graph": graph_expectations(builds),
        }
        text = yaml.safe_dump(expected, sort_keys=False, allow_unicode=False, width=120)
        (HERE / "expected.yaml").write_text(text, encoding="utf-8", newline="\n")
        print("wrote", HERE / "expected.yaml", len(expected["lookups"]), "look-up runs,",
              len(expected["graph"]["cases"]), "graph cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
