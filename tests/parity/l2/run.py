"""L2 of the Cypher templates of branches 49 to 52: run every .cypher on Neo4j against the
parity expectations (tests/parity/expected/<contract>.yaml).

For each build of the generated demo data that a case needs (agent x cell x wall scope), the
build is loaded into one Neo4j database as a slot holds it (cypherlib.property_graph: labels and
relationship types from the label map, decimals as scaled integers, provenance properties), then
each case's template runs with its slot parameters. What the compiler adds to a team template is
done here the way drawing 07 states it, so that the team text is what runs:

- a decimal literal compared with a scaled property is written at the property's scale;
- the provenance columns of provenance_of (7.5: `<var>.source AS _prov_source`, `<var>.validFrom AS
  _prov_valid_from`, `<var>.validTo AS _prov_valid_to`, `<var>.knownAt AS _prov_known_at`);
- LIMIT limit + 1, the cut at the limit and the truncation flag.

The :Build match is left out: the database holds one build only. Then every row is compared
with no tolerance: the names and values the slot returns, the provenance, and the columns,
label and statement after the decimals are restored (as the query API does).

Run by tests/parity/l2/l2.sh in the throw-away Compose project ifp-t49; exits 1 on any difference.
"""

from __future__ import annotations

import datetime
import os
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tests" / "semantics"))

from neo4j import GraphDatabase  # noqa: E402
from neo4j.time import Date, DateTime  # noqa: E402

import agentlib  # noqa: E402
import cypherlib  # noqa: E402
import generatedworld  # noqa: E402

PROVENANCE = ("source", "valid_from", "valid_to", "known_at")


def _convert(props: dict) -> dict:
    out = {}
    for key, value in props.items():
        if isinstance(value, dict) and "date" in value:
            value = datetime.date.fromisoformat(value["date"])
        elif isinstance(value, dict) and "datetime" in value:
            value = datetime.datetime.fromisoformat(value["datetime"].replace("Z", "+00:00"))
        out[key] = value
    return out


def load(session, build) -> dict:
    graph = cypherlib.property_graph(build)
    session.run("MATCH (n) DETACH DELETE n").consume()
    for label, nodes in sorted(graph["nodes"].items()):
        session.run(f"CREATE INDEX IF NOT EXISTS FOR (n:`{label}`) ON (n.id)").consume()
        session.run(f"UNWIND $rows AS r CREATE (n:`{label}`) SET n = r", rows=[_convert(n) for n in nodes]).consume()
    session.run("CALL db.awaitIndexes(60)").consume()
    groups: dict[tuple, list] = {}
    for rel_type, from_label, from_id, to_label, to_id, props in graph["rels"]:
        groups.setdefault((rel_type, from_label, to_label), []).append({"f": from_id, "t": to_id, "p": _convert(props)})
    for (rel_type, from_label, to_label), rows in sorted(groups.items()):
        session.run(f"UNWIND $rows AS r MATCH (a:`{from_label}` {{id: r.f}}) MATCH (b:`{to_label}` {{id: r.t}}) "
                    f"CREATE (a)-[x:`{rel_type}`]->(b) SET x = r.p", rows=rows).consume()
    return {"nodes": sum(len(n) for n in graph["nodes"].values()), "rels": len(graph["rels"])}


def compiled(cypher: str, entry: dict, scales: dict) -> str:
    """The team text with what the compiler adds (see the module docstring)."""
    text = cypherlib.literal_scaling(cypherlib.strip(cypher, keep_strings=True), scales).rstrip()
    if entry["provenance_of"]:
        p = entry["provenance_of"]
        extra = ", ".join(f"{p}.{cypherlib.PROVENANCE_PROPERTIES[name]} AS _prov_{name}" for name in PROVENANCE)
        head, _, tail = text.rpartition("ORDER BY")
        text = f"{head.rstrip()}, {extra}\nORDER BY{tail}"
    return f"{text}\nLIMIT {entry['limit'] + 1}"


def _plain(value):
    if isinstance(value, (Date, DateTime)):
        return value.iso_format()
    return value


def compare(case: dict, entry: dict, spec: dict, records: list, keys: list) -> list[str]:
    problems = []
    limit = entry["limit"]
    truncated = len(records) > limit
    records = records[:limit]
    if truncated != case["truncated"]:
        problems.append(f"truncated {truncated}, expected {case['truncated']}")
    if len(records) != len(case["rows"]):
        problems.append(f"{len(records)} rows, expected {len(case['rows'])}")
    result = spec["result"]
    var_scale = {column["var"]: entry["decimals"][column["name"]] for column in result["columns"]
                 if column["name"] in entry["decimals"]}
    for number, (record, expected) in enumerate(zip(records, case["rows"])):
        values = [_plain(value) for value in record]
        row = dict(zip(keys, values))
        slot = {key: row[key] for key in keys if not key.startswith("_prov_")}
        if list(slot) != list(expected["slot"]) or slot != expected["slot"]:
            problems.append(f"row {number}: slot {slot} != {expected['slot']}")
            continue
        if entry["provenance_of"]:
            provenance = {name: row[f"_prov_{name}"] for name in PROVENANCE if row[f"_prov_{name}"] is not None}
            if provenance != expected["provenance"]:
                problems.append(f"row {number}: provenance {provenance} != {expected['provenance']}")
        restored = {var: (cypherlib.restored(value, var_scale[var]) if var in var_scale and value is not None else value)
                    for var, value in slot.items()}
        api = {column["name"]: restored.get(column["var"]) for column in result["columns"]}
        if api != expected["values"]:
            problems.append(f"row {number}: values {api} != {expected['values']}")
        fill_in = {var: ("" if value is None else str(value)) for var, value in restored.items()}
        if result["subject"]["label"].format(**fill_in) != expected["label"]:
            problems.append(f"row {number}: label differs")
        if result["statement"].format(**fill_in) != expected["statement"]:
            problems.append(f"row {number}: statement differs")
    return problems


def main(arguments: list[str]) -> int:
    contracts = arguments or sorted(path.stem for path in (REPO / "tests" / "parity" / "expected").glob("*.yaml"))
    driver = GraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://neo4j:7687"), auth=None,
                                  notifications_min_severity="OFF")
    for attempt in range(60):
        try:
            driver.verify_connectivity()
            break
        except Exception:  # noqa: BLE001 - Neo4j is still starting
            time.sleep(2)
    plan: dict[tuple, list] = {}
    for contract in contracts:
        document = agentlib.load(REPO / "tests" / "parity" / "expected" / f"{contract}.yaml")
        for operation, entry in document["operations"].items():
            for case in entry["cases"]:
                plan.setdefault((document["agent"], case["cell"], case["scope"]), []).append(
                    (contract, operation, entry, case, document["property_scales"]))
    failed = passed = 0
    with driver.session(database="neo4j") as session:
        for (agent, cell, scope), cases in sorted(plan.items()):
            started = time.monotonic()
            counts = load(session, generatedworld.build(agent, cell, scope))
            print(f"build {agent} {cell}-{scope}: {counts['nodes']} nodes, {counts['rels']} relationships "
                  f"loaded in {time.monotonic() - started:.1f} s")
            for contract, operation, entry, case, scales in cases:
                spec = agentlib.template_spec(agent, operation)
                text = compiled(cypherlib.cypher_text(agent, operation), entry, scales)
                answer = session.run(text, case["slot_parameters"])
                keys = list(answer.keys())
                records = [record.values() for record in answer]
                problems = compare(case, entry, spec, records, keys)
                label = f"{contract}/{operation} [{cell}-{scope}] {case['questions'][0]} ({len(case['rows'])} rows)"
                if problems:
                    failed += 1
                    print(f"  FAIL {label}")
                    for problem in problems:
                        print(f"       {problem}")
                else:
                    passed += 1
                    print(f"  pass {label}")
    driver.close()
    print(f"parity L2: {passed} cases equal, {failed} differ")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
