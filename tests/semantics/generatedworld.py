"""The builds of the demo data: what the templates return on the generated files.

The generators of the data products write the demo data (python -m seedlib,
data-products/README.md). This module takes the files they really write and
builds, without a database, what a standing build of an agent would hold:

  1. the accepted rows of the global pack and of one cell's pack, with their
     walls and residency (dplib.simulate_ingest: the row pipeline of
     docs/contracts/api/ingest.md);
  2. the rows the wall scope may see: every wall of the row is a wall of the
     scope;
  3. of several versions of one entity or link, the one in force on the demo
     date as known now (dplib.select: docs/contracts/data-model.md, 2.8);
  4. the classes, relations and properties of the agent's projection and
     contract, the edge weights and the text chunks (sampleworld.graph_of,
     sampleworld.chunks_of: the same code that builds the sample world).

A template is then run on that graph with rdflib. test_agents_generated.py
runs every publish test of every questions.yaml on it, in both cells, so the
expected values of the questions and the generated data cannot drift apart.

It is also the script the expected values are computed with. It prints, for
every test question on a template, the rows the generated data give:

    python tests/semantics/generatedworld.py              every agent
    python tests/semantics/generatedworld.py risk client  some agents

(inside the checker image, where rdflib and the repository folders are; see
tests/semantics/README.md). A row is printed with its values by column
name, in the written form of an expected fact, and with its provenance.

This is not the builder: no database, no Ontop, no embedding. The builder
runs the same questions on the real builds (api/projection-builder.md, 7).
"""

from __future__ import annotations

import functools
import sys

import agentlib
import dplib
import sampleworld
import semlib

# The wall of each wall scope slug (docs/contracts/demo-world.md, section 2).
SCOPE_WALLS = {"public": (), "m001": ("M-{R}-001",), "m002": ("M-{R}-002",), "rl01": ("RL-{R}-01",)}


def demo_date() -> str:
    return dplib.world()["demo_date"]


def scope_walls(cell: str, scope: str) -> frozenset:
    return frozenset(wall.replace("{R}", dplib.CELLS[cell]) for wall in SCOPE_WALLS[scope])


def _text(value):
    """A landing value as the sample rows carry it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _local(curie: str) -> str:
    return semlib.local(dplib.term(curie))


@functools.lru_cache(maxsize=None)
def versions(cell: str) -> tuple[dict, dict]:
    """Every accepted version of every entity and link of one cell.

    Returns (entities, links): (class, id) -> versions, and
    (relation, from, to) -> versions. A version has the keys of dplib.select
    (valid_from, valid_to, known_at) and "walls", "product" and "row": the
    properties or attributes by their ontology name.
    """
    entities: dict[tuple, list] = {}
    links: dict[tuple, list] = {}
    for ident, object_name, _, row, walls, _ in dplib.simulate_ingest(cell)["accepted"]:
        mapping_object = dplib.products()[ident]["mapping"]["objects"][object_name]
        time = mapping_object["time"]
        stamp = {
            "valid_from": row.get(time["valid_from"]),
            "valid_to": row.get(time["valid_to"]) if time.get("valid_to") else None,
            # A product that does not state when a row became known: known from the start.
            "known_at": row.get(time["known_at"]) if time.get("known_at") else None,
            "walls": frozenset(walls),
            "product": ident,
        }
        for item in mapping_object.get("entities") or []:
            values = {
                name: _text(row[source])
                for name, source in (item.get("properties") or {}).items()
                if row.get(source) is not None
            }
            key = (_local(item["class"]), dplib.fill(item["id"], row))
            entities.setdefault(key, []).append({**stamp, "row": values})
        for relation in dplib.links(mapping_object, row):
            values = {
                name: _text(row[source])
                for name, source in (relation.get("attributes") or {}).items()
                if row.get(source) is not None
            }
            key = (
                _local(relation["relation"]),
                dplib.fill(relation["from"]["id"], row),
                dplib.fill(relation["to"]["id"], row),
            )
            links.setdefault(key, []).append({**stamp, "row": values})
    return entities, links


def _in_force(found: list[dict], walls: frozenset, as_of: str, known_at: str) -> dict | None:
    """The version a build of this scope holds: behind no wall outside the scope, in force, known."""
    seen = [
        {**version, "known_at": version["known_at"] or ""}
        for version in found
        if version["walls"] <= walls
    ]
    chosen = dplib.select(seen, as_of, known_at)
    if chosen is None:
        return None
    return {**chosen, "known_at": chosen["known_at"] or None}


def _provenance(version: dict) -> dict:
    out = {"data_product": version["product"], "valid_from": version["valid_from"]}
    if version["valid_to"] is not None:
        out["valid_to"] = version["valid_to"]
    if version["known_at"] is not None:
        out["known_at"] = version["known_at"]
    return out


@functools.lru_cache(maxsize=None)
def visible_rows(cell: str, scope: str, as_of: str | None = None, known_at: str | None = None) -> tuple[tuple, tuple]:
    """The entity rows and link rows a build of this cell and wall scope holds.

    as_of and known_at are the time pair; left out, the standing build of the
    demo: the demo date, as known at the moment of ingestion.
    """
    as_of = as_of or demo_date()
    known_at = known_at or dplib.INGEST_NOW
    walls = scope_walls(cell, scope)
    all_entities, all_links = versions(cell)
    entities = []
    for (cls, ident), found in sorted(all_entities.items()):
        chosen = _in_force(found, walls, as_of, known_at)
        if chosen is not None:
            entities.append({"class": cls, "id": ident, **chosen["row"], "provenance": _provenance(chosen)})
    links = []
    for (relation, start, end), found in sorted(all_links.items()):
        chosen = _in_force(found, walls, as_of, known_at)
        if chosen is not None:
            links.append({"relation": relation, "from": start, "to": end, **chosen["row"], "provenance": _provenance(chosen)})
    return tuple(entities), tuple(links)


@functools.lru_cache(maxsize=None)
def build(agent: str, cell: str, scope: str) -> sampleworld.Build:
    """What a standing build of the agent's projection holds, from the generated files."""
    entities, links = visible_rows(cell, scope)
    # A link whose end the scope does not show is left out, as the builder does.
    return sampleworld.graph_of(agent, list(entities), list(links), strict=False)


def run(agent: str, operation: str, cell: str, scope: str, parameters: dict) -> dict:
    """Run one template on the build of the generated data."""
    return sampleworld.run_on(build(agent, cell, scope), operation, parameters)


def chunks(agent: str, cell: str, scope: str) -> list[dict]:
    """The text chunks of the build of the generated data, with their references."""
    return sampleworld.chunks_of(build(agent, cell, scope))


def series_newest(series_id: str, cell: str, as_of: str | None = None) -> dict | None:
    """The newest point of a batch series not later than a date: {"value", "unit", "date", "kind"}."""
    as_of = as_of or demo_date()
    best = None
    for ident, object_name, _, row, _, _ in dplib.simulate_ingest(cell)["accepted"]:
        for series in dplib.products()[ident]["mapping"]["objects"][object_name].get("series") or []:
            if dplib.fill(series["series_id"], row) != series_id:
                continue
            date = str(row[series["ts"]])[:10]
            if date <= as_of and (best is None or date > best["date"]):
                best = {
                    "value": _text(row[series["value"]]),
                    "unit": dplib.fill(series["unit"], row),
                    "date": date,
                    "kind": series["kind"],
                }
    return best


# --- The script: what the generated data give for each test question ---------------


def runs(agents=None):
    """Every test question on a look-up template, in each of its cells and wall scopes.

    A question on a traversal or an algorithm template (Neo4j only, no SPARQL form) is not run
    here: the agent's own tests compute those answers independently (agents/research/tests/
    test_graph_operations.py) and the parity harness checks them on a real slot.
    """
    for agent in agents or agentlib.AGENTS:
        operations = agentlib.contract(agent)["operations"]
        for question in agentlib.questions(agent)["questions"]:
            if question["expect"]["operation"] not in operations:
                continue
            if agentlib.template_kind(agent, question["expect"]["operation"]) in agentlib.NEO4J_ONLY_KINDS:
                continue
            for cell in agentlib.question_cells(question):
                for scope in question["scopes"]:
                    yield agent, question, cell, scope


def main(arguments: list[str]) -> int:
    unknown = [name for name in arguments if name not in agentlib.AGENTS]
    if unknown:
        print(f"not an agent: {unknown}; agents are {list(agentlib.AGENTS)}", file=sys.stderr)
        return 2
    failed = 0
    for agent, question, cell, scope in runs(arguments or None):
        expect = agentlib.for_cell(question["expect"], cell)
        result = run(agent, expect["operation"], cell, scope, expect["parameters"])
        problems = sampleworld.failures(agent, expect, result)
        failed += bool(problems)
        print(f"{question['id']} [{cell}-{scope}] {expect['operation']} {expect['parameters']}")
        print(f"  rows: {len(result['rows'])}{' (cut at the limit)' if result['truncated'] else ''}")
        for row in result["rows"]:
            print(f"  - values: {row['values']}")
            if row["provenance"]:
                print(f"    provenance: {row['provenance']}")
        for problem in problems:
            print(f"  DIFFERS: {problem}")
    print(f"{failed} entries differ from the generated data" if failed else "every entry agrees with the generated data")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
