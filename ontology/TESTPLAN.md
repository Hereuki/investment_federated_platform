# Test plan of the ontology

The full plan is `docs/test-plans/ontology.md`. It names the cases OLG-01 to
OLG-16. This page says which of them are implemented, and where.

A line marked with * says something that has not been verified yet.

## How to run

From the root of the repository, with Docker only:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build runs every test module in `tests/semantics/`. It fails when a check
fails. The modules for this folder are named `test_ontology_*.py`.

Last run in this branch: 247 passed, 2 skipped.

## Cases of the plan

| Case | What it checks | Where | State |
|---|---|---|---|
| OLG-01 | Every Turtle file parses; no undefined prefix; contract layout, prefixes, LF, version | `test_ontology_files.py` | done |
| OLG-02 | Every class has a FIBO link or the "no equivalent" mark, never both | `test_ontology_classes.py` | done |
| OLG-03 | Every FIBO link is a well-formed FIBO address and is on the list of checked addresses | `test_ontology_classes.py` | done |
| OLG-04 | Every class, relation, property and attribute has one label and one definition | `test_ontology_classes.py` | done |
| OLG-05 | Eight domain folders, none empty; the domain of a term is its folder | `test_ontology_classes.py` | done |
| OLG-06 | Every class and relation is in a core graph; all eight core graphs have members | `test_ontology_classes.py` | done |
| OLG-07 | The shapes are valid SHACL; one shape per class; every rule can become a data check | `test_ontology_shapes.py` | done |
| OLG-08 | Good records pass; each bad record is reported with the shape it breaks | `test_ontology_shapes.py` | done |
| OLG-09 | Both ends of every relation are classes that exist | `test_ontology_relations.py` | done |
| OLG-10 | The person classes are marked; no instrument class is | `test_ontology_classes.py` | done |
| OLG-11 | No name, code form or layout of a licensed scheme in any ontology file | `test_ontology_taxonomies.py` | done |
| OLG-12 | Membership is dated; a member that moves has two dated rows | `test_ontology_taxonomies.py` | done |
| OLG-13 | No cycle in the class tree; every relation has one domain and one range | `test_ontology_relations.py` | done |
| OLG-14 | The build-identity term exists and is used by the compiler | `test_ontology_compiler.py` | half: the term exists (done); "used by the compiler" is skipped |
| OLG-15 | Every term used by a contract, template or mapping exists | `test_ontology_compiler.py` | skipped |
| OLG-16 | The steward area shows a class with its definition and FIBO link | not here | level L3; needs the running platform |

The two skipped checks carry this reason: "expected to fail until branch 08:
needs the schema compiler (compiler/), which is not written yet". Branch 08
replaces the skip with the real check.*

## Checks beyond the plan

These are not named in the plan. They hold the conventions of
`docs/contracts/generated-layout.md`, section 2, and the needs of
`docs/contracts/demo-world.md`.

| What it checks | Where |
|---|---|
| A term is written in exactly one file; names follow the conventions | `test_ontology_files.py` |
| Every class, relation and property that the demo world needs exists | `test_ontology_classes.py`, `test_ontology_relations.py`, `test_ontology_shapes.py` |
| The ontology stays lean: no class beyond the agreed list | `test_ontology_classes.py` |
| A relation lives in the folder of its subject class | `test_ontology_relations.py` |
| Relation attributes are declared in full; only the six value types are used | `test_ontology_relations.py` |
| The platform terms of the contract exist in `ifp.ttl` | `test_ontology_relations.py` |
| Every scheme is marked as an invented stand-in; concepts are well formed | `test_ontology_taxonomies.py` |
| Every concept fits the shape of its class; the planted concepts exist | `test_ontology_taxonomies.py` |
| Every name leads to exactly one term; every business word resolves | `test_ontology_glossary.py` |
| Definitions are plain and say more than the label | `test_ontology_glossary.py` |
| The fixture files have the right form; checker files are ASCII with LF | `test_ontology_fixtures.py` |

## Fixtures

All fixtures are in `tests/semantics/fixtures/ontology/`.

| File | Use |
|---|---|
| `good/<domain>.ttl` | Records that must pass. Together they use every class, relation and property. |
| `bad/<domain>.ttl` | Records that must fail. |
| `bad/expected.yaml` | For each bad record: the record, the shape, the path and the kind of rule it breaks. |
| `membership.yaml` | Dated membership rows, good and bad, for OLG-12. |
| `fibo_verified.yaml` | The FIBO addresses that were checked against the published release, and the classes with no equivalent. |
| `demo_world_terms.yaml` | The classes, relations, properties and concepts that the demo world needs. |
| `glossary_terms.yaml` | Business words and the term each must lead to. |

The list of names of licensed schemes for OLG-11 is
`tests/semantics/denylist.yaml`. It is kept in the test folder, never in the
ontology.

## Do the checks really catch faults?

Each check was tried once against a broken copy of the ontology (a missing
FIBO mark, a wrong domain, a relation to an unknown class, a real category
name, a cycle in the class tree, CRLF line ends, and others). Each fault made
the build fail. These trials were run by hand; they are not part of the
build.
