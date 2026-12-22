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

Last run in this branch: 257 passed, 2 skipped.

## Cases of the plan

| Case | What it checks | Where | State |
|---|---|---|---|
| OLG-01 | Every Turtle file parses; no undefined prefix; contract layout, prefixes, version; every subject has a type; LF in every file of the folder | `test_ontology_files.py` | done |
| OLG-02 | Every class has a FIBO link or the "no equivalent" mark, never both | `test_ontology_classes.py` | done |
| OLG-03 | Every FIBO link is a well-formed FIBO address and is on the list of checked addresses | `test_ontology_classes.py` | done |
| OLG-04 | Every class, relation, property and attribute has one label and one definition | `test_ontology_classes.py` | done |
| OLG-05 | Eight domain folders, none empty; the domain of a term is its folder | `test_ontology_classes.py` | done |
| OLG-06 | Every class and relation is in a core graph; all eight core graphs have members | `test_ontology_classes.py` | done |
| OLG-07 | The shapes are valid SHACL; one shape per class; every rule can become a data check | `test_ontology_shapes.py` | done |
| OLG-08 | Good records pass; each bad record is reported with the shape it breaks | `test_ontology_shapes.py` | done |
| OLG-09 | Both ends of every relation are classes that exist | `test_ontology_relations.py` | done |
| OLG-10 | The person classes are marked; no instrument class is | `test_ontology_classes.py` | done |
| OLG-11 | No name, code form or layout of a licensed scheme in any ontology file; no real category word inside a label; fixed label forms for the schemes with levels | `test_ontology_taxonomies.py` | done |
| OLG-12 | Membership is dated; a member that moves has two dated rows | `test_ontology_taxonomies.py` | done on sample rows; the rows of the generator are checked by the data-products branch* |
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
| Every scheme is marked as an invented stand-in, with one of the five allowed values of `ifp:standInFor`; concepts are well formed | `test_ontology_taxonomies.py` |
| A scheme with levels has a relation from its concept class to itself | `test_ontology_taxonomies.py` |
| Every core graph has classes, counting the ends of its relations | `test_ontology_classes.py` |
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

The list for OLG-11 is `tests/semantics/denylist.yaml`. It is kept in the
test folder, never in the ontology. It holds the names of licensed schemes
and of their owners in plain text, and the form of their codes. It holds the
category names of those schemes only as hashes, so the repository does not
hold them as text. The file says how to add a name.

## Do the checks really catch faults?

Each check was tried against a broken copy of the ontology. These trials were
run by hand, in containers; they are not part of the build.

The first round (a missing FIBO mark, a wrong domain, a relation to an
unknown class, a cycle in the class tree, and others) made the build fail
each time. A review then showed faults that passed: a real category word
inside a label, a scheme name in small letters, a term without a type, and
CRLF line ends in `README.md`. After the review fixes, these sixteen faults
were tried and each one made the tests fail:

| Fault | Before the review fixes |
|---|---|
| A real category word inside a sector label | passed (shown by the review) |
| A real category word inside a factor label | passed (shown by the review) |
| A scheme name written in small letters | passed (shown by the review) |
| A term without a type | passed (shown by the review) |
| CRLF line ends in `README.md` | passed (shown by the review) |
| A category name of the hash list inside a definition | not tried |
| Free text in `ifp:standInFor` | not tried |
| A sector label that is not in the fixed form | not tried |
| The parent relation of the ESG topic points to another class | no such relation |
| The pattern of the ISIN removed from the shape | no such property |
| The currency of a portfolio made optional | it was optional |
| The quantity of a holding made required again | it was required |
| The platform class for a data product removed | no such class |
| The made-up canary name removed from the hash list | no hash list |
| An eight-digit code in a taxonomy file | found |
| A label on the allowed list that is no label of ours | no allowed list |

The check that the ignore file was read was tried once with the old Docker
builder: the build stopped, as it must.
