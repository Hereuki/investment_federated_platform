"""A small sample world, and the running of templates on it.

fixtures/agents/sample_world.yaml holds the planted cases of
docs/contracts/demo-world.md. This module turns them into the statements one
build would show through the mapping of docs/contracts/generated-layout.md,
7.3: one graph per agent, cell and wall scope. A template is then run on that
graph with rdflib, and its rows are compared with the expected facts.

What a build holds is decided here the way the builder decides it:

  1. the rows the wall scope may see: rows behind no wall, and the rows of
     the one wall of the scope;
  2. of those, the classes and relations of the agent's projection spec.

This is not the builder and not the query API. It leaves out the time pair,
the build-identity check and the provenance pattern. The restriction rule of
the query API (api/query-api.md, 4.2) is mimicked by restricted_row and
restricted_chunk, so that a check can ask what is left after a restriction.
"""

from __future__ import annotations

import functools

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD

import agentlib
import semlib
from semlib import ID, IFP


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
    for factor, value in mandate["exposures"].items():
        name = f"FEX-{portfolio['id']}-FAC-{factor}"
        entities.append({"class": "FactorExposure", "id": name, "exposureValue": value})
        links.append({"relation": "exposureOf", "from": name, "to": portfolio["id"]})
        links.append({"relation": "toFactor", "from": name, "to": f"FAC-{factor}"})
    return entities, links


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
        row = {key: value for key, value in engagement.items() if key not in ("number", "issuer")}
        entities.append({"class": "Engagement", "id": name, **row})
        links.append({"relation": "engagesWith", "from": name, "to": engagement["issuer"]})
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
    return entities, links


def entity(cls: str, name: str) -> URIRef:
    return URIRef(f"{ID}{semlib.snake(cls)}/{name}")


def _literal(value, datatype) -> Literal:
    if datatype is None:
        raise ValueError("no type")
    if datatype == XSD.string:
        # In RDF 1.1 a plain text and an xsd:string text are the same value.
        # rdflib keeps them apart, so texts are written the plain way, the
        # way a blank of type string or enum is filled.
        return Literal(str(value))
    return Literal(str(value), datatype=datatype)


@functools.lru_cache(maxsize=None)
def build_graph(agent: str, cell: str, scope: str) -> Graph:
    """Step 2: the statements of one build of the agent's projection."""
    spec = agentlib.projection(agent)
    nodes = {agentlib.term(node["class"]) for node in spec["nodes"]}
    edges = {agentlib.term(edge["relation"]) for edge in spec["edges"]}
    entities, links = visible_rows(cell, scope)

    graph = Graph()
    class_of = {}
    for row in entities:
        cls = IFP[row["class"]]
        if row["id"] in class_of:
            raise ValueError(f"the sample world has the id {row['id']} twice")
        class_of[row["id"]] = cls
        properties = agentlib.class_properties(cls)
        for key in row:
            if key not in ("class", "id") and IFP[key] not in properties:
                raise ValueError(f"the sample world gives {row['class']} a property {key} it does not have")
        if cls not in nodes:
            continue
        subject = entity(row["class"], row["id"])
        graph.add((subject, RDF.type, cls))
        for key, value in row.items():
            if key not in ("class", "id"):
                graph.add((subject, IFP[key], _literal(value, properties[IFP[key]])))

    for row in links:
        relation = IFP[row["relation"]]
        source_class, target_class = agentlib.relation_ends(relation)
        for end, expected in ((row["from"], source_class), (row["to"], target_class)):
            if class_of.get(end) != expected:
                raise ValueError(f"the sample world links {end} with {row['relation']}; it is not a {semlib.local(expected)}")
        attributes = agentlib.relation_attributes(relation)
        for key in row:
            if key not in ("relation", "from", "to") and key not in attributes:
                raise ValueError(f"the sample world gives {row['relation']} an attribute {key} it does not have")
        if relation not in edges or source_class not in nodes or target_class not in nodes:
            continue
        source = entity(semlib.local(source_class), row["from"])
        target = entity(semlib.local(target_class), row["to"])
        graph.add((source, relation, target))
        link = URIRef(f"{ID}link/{semlib.snake(row['relation'])}/{row['from']}/{row['to']}")
        graph.add((link, RDF.type, IFP.Link))
        graph.add((link, IFP.linkRelation, relation))
        graph.add((link, IFP.linkFrom, source))
        graph.add((link, IFP.linkTo, target))
        graph.add((link, IFP.weight, Literal("1.0", datatype=XSD.double)))
        for key, value in row.items():
            if key not in ("relation", "from", "to"):
                graph.add((link, IFP[key], _literal(value, attributes[key])))
    return graph


def as_text(value) -> str | None:
    """A result value as a fact carries it: an entity as its id, a value as text."""
    if value is None:
        return None
    if isinstance(value, URIRef):
        text = str(value)
        return text.rsplit("/", 1)[1] if text.startswith(str(ID)) else text
    return str(value)


def run(agent: str, operation: str, cell: str, scope: str, parameters: dict) -> dict:
    """Run one template on one sample build.

    Returns {"rows": [...], "truncated": bool}. Each row has "values" (the
    columns of the template, by column name), "statement" and "label".
    """
    spec = agentlib.template_spec(agent, operation)
    query = agentlib.fill(agentlib.template_text(agent, operation), spec, parameters)
    result = build_graph(agent, cell, scope).query(query)
    rows = []
    for row in result:
        bound = {str(variable): as_text(row[variable]) for variable in result.vars}
        fill_in = {name: ("" if value is None else value) for name, value in bound.items()}
        rows.append(
            {
                "values": {
                    column["name"]: bound[column["var"]]
                    for column in spec["result"]["columns"]
                    if bound.get(column["var"]) is not None
                },
                "subject": bound.get(spec["result"]["subject"]["var"]),
                "statement": spec["result"]["statement"].format(**fill_in),
                "label": spec["result"]["subject"]["label"].format(**fill_in),
            }
        )
    limit = spec["result"]["limit"]
    return {"rows": rows[:limit], "truncated": len(rows) > limit}


def chunks(agent: str, cell: str, scope: str) -> list[dict]:
    """The text chunks of one sample build, the way step 4 of the builder makes them.

    One chunk per subject row of each chunk profile: the text pattern filled
    from the subject and from the entities its relations lead to. A value the
    sample world does not hold is left empty. Each chunk has "profile",
    "subject_class", "subject_id" and "text".
    """
    graph = build_graph(agent, cell, scope)
    out = []
    for chunk in agentlib.projection(agent)["chunks"]:
        cls = agentlib.term(chunk["subject"])
        for subject in sorted(graph.subjects(RDF.type, cls)):

            def value(match, subject=subject):
                first, _, second = match.group(1).partition(".")
                node = subject if not second else graph.value(subject, IFP[first])
                found = None if node is None else graph.value(node, IFP[second or first])
                return "" if found is None else str(found)

            out.append(
                {
                    "profile": chunk["profile"],
                    "subject_class": semlib.local(cls),
                    "subject_id": as_text(subject),
                    "text": agentlib.PLACEHOLDER_RE.sub(value, chunk["text"]),
                }
            )
    return out


def restricted_chunk(chunk: dict, entities: list[dict]) -> bool:
    """The rule of the query API for a chunk: removed when its subject is restricted."""
    return {"class": chunk["subject_class"], "id": chunk["subject_id"]} in entities


def restricted_row(agent: str, operation: str, row: dict, entities: list[dict]) -> bool:
    """The rule of the query API for a fact.

    Removed when its subject (class and id), or the id in a column of type
    entity, is a restricted entity.
    """
    spec = agentlib.template_spec(agent, operation)
    ids = {entity["id"] for entity in entities}
    subject = {"class": semlib.local(agentlib.term(spec["result"]["subject"]["class"])), "id": row["subject"]}
    if subject in entities:
        return True
    return any(
        column["type"] == "entity" and row["values"].get(column["name"]) in ids for column in spec["result"]["columns"]
    )


def matches(expected: dict, row: dict) -> bool:
    """Every expected value is in the row, compared as text."""
    return all(row["values"].get(name) == str(value) for name, value in expected.items())
