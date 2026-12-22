"""A small sample world, and the running of templates on it.

fixtures/agents/sample_world.yaml holds the planted cases of
docs/contracts/demo-world.md. This module turns them into the statements one
build would show through the mapping of docs/contracts/generated-layout.md,
7.3: one graph per agent, cell and wall scope. A template is then run on that
graph with rdflib, and its rows are compared with the expected facts.

What a build holds is decided here the way the builder decides it
(docs/contracts/api/projection-builder.md, section 5):

  1. the rows the wall scope may see: rows behind no wall, and the rows of
     the one wall of the scope; of several versions of one entity the latest;
  2. of those, the classes and relations of the agent's projection spec, and
     of each class only the properties the agent's contract has for it
     (generated-layout.md, 4.2: terms.properties limits what a build copies);
  3. the weight of each edge, by the rule of the spec;
  4. the text chunks, each with the entities it references.

This is not the builder and not the query API. It leaves out the time pair
of a request and the build-identity check. The restriction rule of the query
API (api/query-api.md, 4.2) is mimicked by restricted_row and
restricted_chunk, so that a check can ask what is left after a restriction.

generatedworld.py builds the same kind of graph from the files the generators
of the data products really write, and runs the same templates on it.
"""

from __future__ import annotations

import decimal
import functools
import re
from typing import NamedTuple

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD

import agentlib
import semlib
from semlib import ID, IFP

ENTITY_KEYS = ("class", "id", "valid_from", "provenance")
LINK_KEYS = ("relation", "from", "to", "provenance")


@functools.lru_cache(maxsize=None)
def world() -> dict:
    return agentlib.load(agentlib.FIXTURES / "sample_world.yaml")


def _instrument(number: int) -> str:
    return f"INS-GL-{number:04d}"


def _generated_weights(large: int, other: int) -> list[str]:
    """Weights for generated holdings: band large from 3.0 up to 5.0, band other below 3.0.

    The first of each band sits on the border (3.0 and 2.9), so a template
    that draws the line in the wrong place is found.
    """
    weights = [f"{3.0 + 0.4 * index:.1f}" for index in range(large)]
    weights += [f"{2.9 - 0.1 * index:.1f}" for index in range(other)]
    return weights


def _mandate_rows(cell: dict, mandate: dict) -> tuple[list, list]:
    entities, links = [], []
    head, client, contact, portfolio = mandate["mandate"], mandate["client"], mandate["contact"], mandate["portfolio"]
    entities.append({"class": "Mandate", **head, "currency": cell["currency"]})
    entities.append({"class": "Client", **client})
    entities.append({"class": "ClientContact", **contact})
    entities.append({"class": "Portfolio", **portfolio, "currency": cell["currency"]})
    links += [
        {"relation": "givenBy", "from": head["id"], "to": client["id"]},
        {"relation": "contactFor", "from": contact["id"], "to": client["id"]},
        {"relation": "hasMandatePortfolio", "from": head["id"], "to": portfolio["id"]},
        {"relation": "subjectTo", "from": head["id"], "to": mandate["regulation"]},
        {"relation": "benchmarkedAgainst", "from": portfolio["id"], "to": mandate["benchmark"]},
    ]
    for restriction in mandate["restrictions"]:
        row = {key: value for key, value in restriction.items() if key != "sector"}
        entities.append({"class": "MandateRestriction", **row})
        links.append({"relation": "restricts", "from": restriction["id"], "to": head["id"]})
        if "sector" in restriction:
            links.append({"relation": "excludesSector", "from": restriction["id"], "to": restriction["sector"]})

    holdings = [dict(row) for row in mandate["holdings"]["planted"]]
    generated = mandate["holdings"]["generated"]
    first = world()["generated_instruments"]["first"]
    for index, weight in enumerate(_generated_weights(generated["large"], generated["other"])):
        holdings.append({"instrument": _instrument(first + index), "quantity": str(1000 + 100 * index), "weightPct": weight})
    for holding in holdings:
        name = f"HLD-{portfolio['id']}-{holding['instrument']}"
        entities.append({"class": "Holding", "id": name, "quantity": holding["quantity"], "weightPct": holding["weightPct"]})
        links.append({"relation": "heldIn", "from": name, "to": portfolio["id"]})
        links.append({"relation": "holdsInstrument", "from": name, "to": holding["instrument"]})
    # Two versions of every exposure, one week apart. The first states no
    # change; the second carries the value before it and the change, the way
    # the data product supplies them.
    earlier, later = world()["exposure_dates"]
    for factor, exposure in mandate["exposures"].items():
        name = f"FEX-{portfolio['id']}-FAC-{factor}"
        entities.append({"class": "FactorExposure", "id": name, "valid_from": earlier, "exposureValue": exposure["previous"]})
        entities.append(
            {
                "class": "FactorExposure",
                "id": name,
                "valid_from": later,
                "exposureValue": exposure["value"],
                "previousExposureValue": exposure["previous"],
                "weeklyChange": exposure["change"],
            }
        )
        links.append({"relation": "exposureOf", "from": name, "to": portfolio["id"]})
        links.append({"relation": "toFactor", "from": name, "to": f"FAC-{factor}"})
    return entities, links


def latest(entities: list[dict]) -> list[dict]:
    """Of several versions of one entity (rows with valid_from), the latest one.

    A row without valid_from is the only version of its entity.
    """
    out: dict[tuple, dict] = {}
    for row in entities:
        key = (row["class"], row["id"])
        before = out.get(key)
        if before is None:
            out[key] = row
        elif "valid_from" not in row or "valid_from" not in before or row["valid_from"] == before["valid_from"]:
            raise ValueError(f"the sample world has the id {row['id']} twice")
        elif row["valid_from"] > before["valid_from"]:
            out[key] = row
    return list(out.values())


def visible_rows(cell: str, scope: str) -> tuple[list, list]:
    """Step 1: every row a build of this cell and wall scope may see."""
    data = world()
    here = data["cells"][cell]
    entities = list(data["global"]["entities"]) + list(data["extra"]["entities"])
    links = list(data["global"]["links"]) + list(data["extra"]["links"])
    generated = data["generated_instruments"]
    for number in range(generated["first"], generated["first"] + generated["count"]):
        entities.append({"class": "Instrument", "id": _instrument(number), "name": f"Sample instrument {number:04d}", "instrumentType": "equity"})
    for fund in here["funds"]:
        portfolio = f"PRT-{fund['id']}"
        entities.append({"class": "Fund", "id": fund["id"], "name": fund["name"], "registrationNumber": fund["registrationNumber"]})
        entities.append({"class": "Portfolio", "id": portfolio, "name": f"{fund['name']} portfolio", "currency": here["currency"]})
        links += [
            {"relation": "hasPortfolio", "from": fund["id"], "to": portfolio},
            {"relation": "domiciledIn", "from": fund["id"], "to": fund["domicile"]},
            {"relation": "governedBy", "from": fund["id"], "to": fund["regulation"]},
        ]
    for engagement in data["engagements"]:
        name = f"ENG-{here['CELL']}-{engagement['number']}"
        row = {key: value for key, value in engagement.items() if key not in ("number", "issuer", "topic")}
        entities.append({"class": "Engagement", "id": name, **row})
        links.append({"relation": "engagesWith", "from": name, "to": engagement["issuer"]})
        links.append({"relation": "concernsTopic", "from": name, "to": engagement["topic"]})
    if scope in here["mandates"]:
        more_entities, more_links = _mandate_rows(here, here["mandates"][scope])
        entities += more_entities
        links += more_links
    if scope == "rl01":
        for deal in here["deals"]:
            row = {key: value for key, value in deal.items() if key != "target"}
            if "indicativeValue" in row:
                row["currency"] = here["currency"]
            entities.append({"class": "DealEvent", **row})
            links.append({"relation": "targets", "from": deal["id"], "to": deal["target"]})
    return latest(entities), links


def entity(cls: str, name: str) -> URIRef:
    return URIRef(f"{ID}{semlib.snake(cls)}/{name}")


def reference(address) -> str:
    """An entity address as a chunk reference: <class in snake_case>/<id>."""
    return str(address)[len(str(ID)):]


def _literal(value, datatype) -> Literal:
    if datatype is None:
        raise ValueError("no type")
    if isinstance(value, bool):
        value = "true" if value else "false"
    if datatype == XSD.string:
        # In RDF 1.1 a plain text and an xsd:string text are the same value.
        # rdflib keeps them apart, so texts are written the plain way, the
        # way a blank of type string or enum is filled.
        return Literal(str(value))
    return Literal(str(value), datatype=datatype)


class Build(NamedTuple):
    """One build of an agent's projection, as the checks need it."""

    agent: str
    graph: Graph
    provenance: dict  # the address of an entity or of a link node -> its provenance


def _weight(rule: dict, relation: URIRef, row: dict, by_id: dict) -> str | None:
    """Step 2 of the builder: the weight of one edge, or None when its source has no value."""
    if rule["kind"] == "constant":
        return rule["value"]
    owner, _, name = rule["source"].partition(".")
    if owner == semlib.local(relation):
        value = row.get(name)
    else:
        source_class, _ = agentlib.relation_ends(relation)
        end = by_id.get(row["from"] if IFP[owner] == source_class else row["to"]) or {}
        value = end.get(name)
    if value is None:
        return None
    return format(decimal.Decimal(str(value)) * decimal.Decimal(rule["scale"]), "f")


def graph_of(agent: str, entities: list[dict], links: list[dict], strict: bool = True) -> Build:
    """Steps 1 to 3 of the builder: the statements of one build of the agent's projection.

    entities: rows with "class", "id", the properties by name and, when
    known, "provenance". links: rows with "relation", "from", "to", the
    attributes by name and, when known, "provenance". A row that does not
    fit the ontology raises. With strict, a link whose end is not among the
    entities raises too; without, it is left out (the builder's rule for an
    edge whose end was not selected).
    """
    spec = agentlib.projection(agent)
    nodes = {agentlib.term(node["class"]) for node in spec["nodes"]}
    weights = {agentlib.term(edge["relation"]): edge["weight"] for edge in spec["edges"]}
    has = agentlib.contract_properties(agentlib.contract(agent))

    graph = Graph()
    provenance = {}
    class_of = {}
    by_id = {}
    for row in entities:
        cls = IFP[row["class"]]
        if row["id"] in class_of:
            raise ValueError(f"the id {row['id']} is there twice")
        class_of[row["id"]] = cls
        by_id[row["id"]] = row
        properties = agentlib.class_properties(cls)
        for key in row:
            if key not in ENTITY_KEYS and IFP[key] not in properties:
                raise ValueError(f"{row['class']} has no property {key}")
        if cls not in nodes:
            continue
        subject = entity(row["class"], row["id"])
        graph.add((subject, RDF.type, cls))
        if "provenance" in row:
            provenance[subject] = dict(row["provenance"])
        for key, value in row.items():
            # Only the properties the contract has for the class are copied.
            if key not in ENTITY_KEYS and value is not None and IFP[key] in has.get(cls, ()):
                graph.add((subject, IFP[key], _literal(value, properties[IFP[key]])))

    for row in links:
        relation = IFP[row["relation"]]
        source_class, target_class = agentlib.relation_ends(relation)
        ends_found = True
        for end, expected in ((row["from"], source_class), (row["to"], target_class)):
            if class_of.get(end) != expected:
                if strict or end in class_of:
                    raise ValueError(f"{end} is linked with {row['relation']}; it is not a {semlib.local(expected)}")
                ends_found = False
        attributes = agentlib.relation_attributes(relation)
        for key in row:
            if key not in LINK_KEYS and key not in attributes:
                raise ValueError(f"{row['relation']} has no attribute {key}")
        if not ends_found or relation not in weights or source_class not in nodes or target_class not in nodes:
            continue
        source = entity(semlib.local(source_class), row["from"])
        target = entity(semlib.local(target_class), row["to"])
        graph.add((source, relation, target))
        link = URIRef(f"{ID}link/{semlib.snake(row['relation'])}/{row['from']}/{row['to']}")
        graph.add((link, RDF.type, IFP.Link))
        graph.add((link, IFP.linkRelation, relation))
        graph.add((link, IFP.linkFrom, source))
        graph.add((link, IFP.linkTo, target))
        weight = _weight(weights[relation], relation, row, by_id)
        if weight is not None:
            graph.add((link, IFP.weight, Literal(weight, datatype=XSD.decimal)))
        if "provenance" in row:
            provenance[link] = dict(row["provenance"])
        for key, value in row.items():
            if key not in LINK_KEYS and value is not None:
                graph.add((link, IFP[key], _literal(value, attributes[key])))
    return Build(agent, graph, provenance)


@functools.lru_cache(maxsize=None)
def build(agent: str, cell: str, scope: str) -> Build:
    """One sample build of the agent's projection."""
    entities, links = visible_rows(cell, scope)
    return graph_of(agent, entities, links)


def build_graph(agent: str, cell: str, scope: str) -> Graph:
    return build(agent, cell, scope).graph


def as_text(value) -> str | None:
    """A result value as a fact carries it: an entity as its id, a value as text."""
    if value is None:
        return None
    if isinstance(value, URIRef):
        return agentlib.entity_id(value)
    return str(value)


def run_on(found: Build, operation: str, parameters: dict) -> dict:
    """Run one template on one build.

    Returns {"rows": [...], "truncated": bool}. Each row has "values" (the
    columns of the template, by column name; a decimal in the written form
    of its scale), "subject" (the id, None for a total), "statement",
    "label", "provenance" (of the record the template names with
    provenance_of) and "texts" (everything the row holds, for the search of
    must_not_contain).
    """
    agent = found.agent
    spec = agentlib.template_spec(agent, operation)
    text = agentlib.template_text(agent, operation)
    result = spec["result"]
    query, _ = agentlib.parse(text)
    scales = {
        column["var"]: agentlib.column_scale(query, column) for column in result["columns"] if column["type"] == "decimal"
    }
    rows = []
    answer = found.graph.query(agentlib.fill(text, spec, parameters))
    for row in answer:
        bound = {}
        for variable in answer.vars:
            value = as_text(row[variable])
            if value is not None and scales.get(str(variable)) is not None:
                value = agentlib.fixed(value, scales[str(variable)])
            bound[str(variable)] = value
        fill_in = {name: ("" if value is None else value) for name, value in bound.items()}
        statement = result["statement"].format(**fill_in)
        label = result["subject"]["label"].format(**fill_in)
        source = row[result["provenance_of"]] if "provenance_of" in result else None
        rows.append(
            {
                "values": {
                    column["name"]: bound[column["var"]]
                    for column in result["columns"]
                    if bound.get(column["var"]) is not None
                },
                "subject": bound.get(result["subject"].get("var")),
                "statement": statement,
                "label": label,
                "provenance": found.provenance.get(source, {}),
                "texts": [value for value in bound.values() if value is not None] + [statement, label],
            }
        )
    limit = result["limit"]
    return {"rows": rows[:limit], "truncated": len(rows) > limit}


def run(agent: str, operation: str, cell: str, scope: str, parameters: dict) -> dict:
    """Run one template on one sample build."""
    return run_on(build(agent, cell, scope), operation, parameters)


def failures(agent: str, expect: dict, result: dict) -> list[str]:
    """The publish test of one entry on the rows of a run: what fails (generated-layout.md, 4.5)."""
    spec = agentlib.template_spec(agent, expect["operation"])
    texts = [text for row in result["rows"] for text in row["texts"]]
    return agentlib.publish_test_failures(expect, result["rows"], spec, texts)


def matches(agent: str, operation: str, expected: dict, row: dict) -> bool:
    """Every expected value is in the row, compared by the type of its column."""
    return agentlib.fact_matches({"values": expected}, row, agentlib.template_spec(agent, operation))


# --- Text chunks -------------------------------------------------------------------

NAME_NET_MIN = 4


def _names(graph: Graph) -> list[tuple[str, URIRef]]:
    """The name of every node of the build that is long enough for the name net."""
    return sorted(
        (str(name), subject)
        for subject, name in graph.subject_objects(IFP.name)
        if (subject, RDF.type, IFP.Link) not in graph and len(str(name)) >= NAME_NET_MIN
    )


def _stands_in(name: str, text: str) -> bool:
    """The name stands in the text as whole words: no letter or digit before or after it."""
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", text) is not None


def _step(graph: Graph, here: list, relation: URIRef, against: bool) -> list:
    found = set()
    for node in here:
        found |= set(graph.subjects(relation, node)) if against else set(graph.objects(node, relation))
    return sorted(found)


def chunks_of(found: Build) -> list[dict]:
    """The text chunks of one build, the way step 4 of the builder makes them.

    One chunk per subject row of each chunk profile. The text pattern is
    filled from the subject and from the entities one relation away: no
    target gives an empty text, several targets give their values in the
    order of their ids, joined by ", "; a decimal is written with its scale.
    Each chunk has "chunk_id", "profile", "subject_class", "subject_id",
    "text" and "refs": every entity it references, as <class>/<id>, sorted:
    the subject, every entity a placeholder reads, every entity on a path of
    the profile's "refs" (at each step), and every node of the build whose
    name stands in the text as whole words.
    """
    graph = found.graph
    spec = agentlib.projection(found.agent)
    edges = {agentlib.term(edge["relation"]) for edge in spec["edges"]}
    names = _names(graph)
    out = []
    for chunk in spec["chunks"]:
        cls = agentlib.term(chunk["subject"])
        for subject in sorted(graph.subjects(RDF.type, cls)):
            refs = {subject}

            def value(match, subject=subject, refs=refs, cls=cls):
                placeholder, problem = agentlib.chunk_placeholder(match.group(1), cls, edges)
                if problem:
                    raise ValueError(problem)
                relation, against, _, prop = placeholder
                targets = [subject] if relation is None else _step(graph, [subject], relation, against)
                refs.update(targets)
                texts = []
                for target in targets:
                    literal = graph.value(target, prop)
                    if literal is None:
                        continue
                    scale = agentlib.scales().get(prop)
                    texts.append(str(literal) if scale is None else agentlib.fixed(literal, scale))
                return ", ".join(texts)

            text = agentlib.PLACEHOLDER_RE.sub(value, chunk["text"])
            for path in chunk.get("refs") or []:
                here = [subject]
                for step in path:
                    against, name = agentlib.STEP_RE.match(step).groups()
                    here = _step(graph, here, IFP[name], bool(against))
                    refs.update(here)
            refs.update(node for name, node in names if _stands_in(name, text))
            out.append(
                {
                    "chunk_id": f"{chunk['profile']}:{reference(subject)}",
                    "profile": chunk["profile"],
                    "subject_class": semlib.local(cls),
                    "subject_id": as_text(subject),
                    "text": text,
                    "refs": sorted(reference(node) for node in refs),
                }
            )
    return out


def chunks(agent: str, cell: str, scope: str) -> list[dict]:
    """The text chunks of one sample build."""
    return chunks_of(build(agent, cell, scope))


# --- The restriction rule of the query API ------------------------------------------


def restricted_chunk(chunk: dict, entities: list[dict]) -> bool:
    """The rule of the query API for a chunk: removed when any entity it references is restricted."""
    restricted = {f"{semlib.snake(item['class'])}/{item['id']}" for item in entities}
    return bool(restricted & set(chunk["refs"]))


def restricted_row(agent: str, operation: str, row: dict, entities: list[dict]) -> bool:
    """The rule of the query API for a fact.

    Removed when its subject (class and id), or the id in a column of type
    entity, is a restricted entity. A total names no entity, so the rule
    never removes it.
    """
    spec = agentlib.template_spec(agent, operation)
    ids = {item["id"] for item in entities}
    subject = spec["result"]["subject"]
    if "class" in subject and {"class": semlib.local(agentlib.term(subject["class"])), "id": row["subject"]} in entities:
        return True
    return any(
        column["type"] == "entity" and row["values"].get(column["name"]) in ids for column in spec["result"]["columns"]
    )
