"""Ontology: the business glossary.

The glossary is not a file of its own. It is the label, the other names
(skos:altLabel) and the definition of every class, relation, property,
relation attribute and taxonomy concept. The compiler writes
generated/catalog/glossary.json from them. These tests make sure that every
word a person or an agent may use leads to exactly one term, and that the
definitions are plain.

Purpose 5 of docs/test-plans/ontology.md ("a plain-language definition - the glossary").
"""

import re

import semlib
from semlib import FIXTURES

semlib.require_folder("ontology")

WORDS = semlib.load_yaml(FIXTURES / "ontology" / "glossary_terms.yaml")["terms"]

# Names of things in the catalog: business terms and platform terms.
INDEXED = ("class", "relation", "property", "attribute", "concept", "scheme")


def _index() -> dict:
    index: dict = {}
    for entry in semlib.glossary_entries():
        if entry["kind"] not in INDEXED:
            continue
        for name in entry["labels"] + entry["alt_labels"]:
            index.setdefault(semlib.normalise(name), set()).add(entry["term"])
    return index


def _look_up(words: str, index: dict):
    key = semlib.normalise(words)
    if key in index:
        return index[key]
    if key.endswith("s") and key[:-1] in index:
        return index[key[:-1]]
    return set()


def test_every_name_leads_to_exactly_one_term():
    """No two terms share a label or another name."""
    shared = {name: sorted(terms) for name, terms in _index().items() if len(terms) > 1}
    assert not shared, f"names that lead to more than one term: {shared}"


def test_every_business_word_resolves():
    """The words of the demo questions each lead to the right term."""
    index = _index()
    problems = []
    for row in WORDS:
        found = _look_up(row["words"], index)
        if found != {row["term"]}:
            problems.append(f"{row['words']!r} must lead to {row['term']}, leads to {sorted(found)}")
    assert not problems, "\n".join(problems)
    assert len(WORDS) >= 40


def test_every_glossary_entry_has_names_and_a_definition():
    problems = []
    for entry in semlib.glossary_entries():
        if len(entry["labels"]) != 1:
            problems.append(f"{entry['term']}: needs exactly one label")
        if len(entry["definitions"]) != 1:
            problems.append(f"{entry['term']}: needs exactly one definition")
        for name in entry["labels"] + entry["alt_labels"]:
            if name != name.strip() or not name:
                problems.append(f"{entry['term']}: the name {name!r} has spaces around it or is empty")
        if set(map(semlib.normalise, entry["labels"])) & set(map(semlib.normalise, entry["alt_labels"])):
            problems.append(f"{entry['term']}: another name repeats the label")
    assert not problems, "\n".join(problems)


def test_definitions_are_plain():
    """Short sentences, plain ASCII text, a full stop at the end, no address of a term."""
    problems = []
    for entry in semlib.glossary_entries():
        for text in entry["definitions"]:
            where = entry["term"]
            if not text.isascii():
                problems.append(f"{where}: the definition has a character outside ASCII")
            if not text.endswith("."):
                problems.append(f"{where}: the definition ends with a full stop")
            if text != text.strip() or "  " in text or "\n" in text:
                problems.append(f"{where}: the definition has stray spaces or line breaks")
            if not text[:1].isupper():
                problems.append(f"{where}: the definition starts with a capital letter")
            if len(text) > 320:
                problems.append(f"{where}: the definition is longer than 320 characters")
            for sentence in re.split(r"(?<=[.:;])\s+", text):
                if len(sentence.split()) > 30:
                    problems.append(f"{where}: a sentence has more than 30 words")
            if re.search(r"\b(ifp|tax|id|sh|owl|rdfs?):\w", text):
                problems.append(f"{where}: a definition uses plain words, not the address of a term")
    assert not problems, "\n".join(problems)


def test_a_definition_does_not_just_repeat_the_label():
    problems = []
    for entry in semlib.glossary_entries():
        for text in entry["definitions"]:
            for label in entry["labels"]:
                if semlib.normalise(text.rstrip(".")) == semlib.normalise(label):
                    problems.append(f"{entry['term']}: the definition only repeats the label")
            if len(text.split()) < 4:
                problems.append(f"{entry['term']}: the definition has fewer than four words")
    assert not problems, "\n".join(problems)
