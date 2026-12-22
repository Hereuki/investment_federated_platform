"""The glossary list of the catalog (7.11) and the flat taxonomy lists (7.12)."""

from __future__ import annotations


def glossary(onto) -> dict:
    terms = []

    def entry(term, kind, item, domain, fibo=None, person=False):
        terms.append({"definition": item.definition, "describes_person": person, "domain": domain, "fibo_iri": fibo,
                      "kind": kind, "label": item.label, "other_names": sorted(item.alt_labels), "term": term})

    for name, item in onto.classes.items():
        entry(f"ifp:{name}", "class", item, item.folder, item.fibo, item.describes_person)
    for name, item in onto.relations.items():
        entry(f"ifp:{name}", "relation", item, item.folder)
        for attribute in item.attributes:
            entry(f"ifp:{attribute.name}", "attribute", attribute, item.folder)
    for name, item in onto.properties.items():
        entry(f"ifp:{name}", "property", item, item.folder)
    for scheme in onto.schemes:
        domain = onto.classes[scheme.concept_class].folder if scheme.concept_class in onto.classes else None
        for concept in scheme.concepts:
            entry(f"tax:{scheme.name}/{concept.code}", "concept", concept, domain)
    return {"terms": sorted(terms, key=lambda t: t["term"])}


def taxonomy(scheme) -> dict:
    return {
        "concept_class": f"ifp:{scheme.concept_class}",
        "concepts": [{"broader": c.broader, "code": c.code, "id": scheme.id_prefix + c.code, "label": c.label,
                      "level": c.level} for c in scheme.concepts],
        "id_prefix": scheme.id_prefix,
        "label": scheme.label,
        "levels": scheme.levels,
        "scheme": scheme.name,
        "stand_in_for": scheme.stand_in_for,
        "synthetic": scheme.synthetic,
    }
