# Test plan of the ontology

The full plan is `docs/test-plans/ontology.md`. It names the cases OLG-01 to
OLG-16. This page says which of them are implemented, and where.

A line marked with * says something that has not been verified yet.

## How to run

From the root of the repository, with Docker only:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The ontology has no image of its own. Today the L1 checks of the ontology,
the data products and the agent folders all run in this one build. It runs
every test module in `tests/semantics/` and fails when a check fails. The
modules for this folder are named `test_ontology_*.py`.

The cases that need the compiler (the second half of OLG-14, and OLG-15) and
the L3 case (OLG-16) run when the compiler branch exists, in the compiler's
`test` target:*

```
docker build --target test -f compiler/Dockerfile .
```

Last run of the modules of this folder (`test_ontology_*.py`), after the
review of the finished branch (`docs/contracts/CHANGES-AFTER-SEMANTICS.md`,
section 11): 322 passed, 2 skipped.

## Cases of the plan

| Case | What it checks | Where | State |
|---|---|---|---|
| OLG-01 | Every Turtle file parses; no undefined prefix; contract layout, prefixes, version; every subject has a type; LF in every file of the folder | `test_ontology_files.py` | done |
| OLG-02 | Every class has a FIBO link or the "no equivalent" mark, never both | `test_ontology_classes.py` | done |
| OLG-03 | Every FIBO link is a well-formed FIBO address and is on the list of checked addresses | `test_ontology_classes.py` | done |
| OLG-04 | Every class, relation, property and attribute has one label and one definition | `test_ontology_classes.py` | done |
| OLG-05 | Eight domain folders, none empty; the domain of a term is its folder | `test_ontology_classes.py` | done |
| OLG-06 | Every class and relation of the eight domains is in a core graph; all eight core graphs have members; no "reference only" mark exists (the marks are the fifteen of the contract); the platform terms of `ifp.ttl` need no core graph | `test_ontology_classes.py` | done |
| OLG-07 | The shapes are valid SHACL; one shape per class; every rule can become a data check | `test_ontology_shapes.py` | done |
| OLG-08 | Good records pass; each bad record is reported with the shape it breaks | `test_ontology_shapes.py` | done |
| OLG-09 | Both ends of every relation are classes that exist | `test_ontology_relations.py` | done |
| OLG-10 | The person classes are marked: client contact, person, employee. Employee is marked in the ontology and is not loaded in the demo: no projection names it. No instrument class is marked | `test_ontology_classes.py` | done |
| OLG-11 | No name of a licensed scheme, of its owner or of one of its categories in any ontology file (category names are kept as hashes: a guard, not a copy of a scheme); no code in the form of a real scheme's codes (kept as patterns, one list per scheme: the sector, the ESG and the risk-factor stand-in, applied to every `skos:notation`); no layout of a licensed scheme; no real category word inside a label; fixed label forms for the schemes with levels | `test_ontology_taxonomies.py` | done |
| OLG-12 | Membership is dated; a member that moves has two dated rows | `test_ontology_taxonomies.py`; `test_dataproducts_ingest.py` | done on sample rows here; the rows the generator writes are checked by `test_sector_membership_is_dated_and_never_overlaps` |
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
| Every decimal property and attribute has `ifp:scale`, a whole number from 0 to 8, with the value of the contract (0, 1 or 2); nothing else has one (`missing_scale`) | `test_ontology_relations.py` |
| An attribute name is unique among all attributes and differs from every property name (`attribute_name_clash`); a rule on an attribute stands inside its declaration | `test_ontology_relations.py` |
| The platform terms and the fifteen marks of the contract exist in `ifp.ttl`, and no other | `test_ontology_relations.py` |
| Every scheme is marked as an invented stand-in, with one of the five allowed values of `ifp:standInFor`; concepts are well formed | `test_ontology_taxonomies.py` |
| Every scheme has its `ifp:idPrefix` (`SEC-`, `EST-`, `FAC-`, `REG-`, `MAC-`); prefix plus code is a valid entity id; the planted ids exist | `test_ontology_taxonomies.py` |
| The codes have the form of the contract: sector `A`, `A1`, `A1a` (40 codes); ESG `^X[A-C][1-9]?$` (12 codes); exactly the eight risk factor codes, in order; the shapes hold the two patterns | `test_ontology_taxonomies.py` |
| The key at the end of a label is the code; a definition names the node above | `test_ontology_taxonomies.py` |
| The decimals of the good records have no more decimals than their scale | `test_ontology_shapes.py` |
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
| `demo_world_terms.yaml` | The classes, relations, properties and concepts that the demo world needs; the scale of every decimal; the id prefix of every scheme; the two code patterns; the eight factor codes. |
| `glossary_terms.yaml` | Business words and the term each must lead to. |

The list for OLG-11 is `tests/semantics/denylist.yaml`. It is kept in the
test folder, never in the ontology. It holds the names of licensed schemes
and of their owners in plain text, and the form of their codes. It holds the
category names of those schemes only as hashes, so the repository does not
hold them as text. The file says how to add a name. It was decided to keep
this list: it is a guard, not a copy of a scheme
(`docs/contracts/CHANGES-AFTER-SEMANTICS.md`, S-06).

The key `scheme_code_rules` of that file holds the code forms a stand-in may
not use, one list per scheme. `refused_code` in `semlib.py` applies them to a
code. The data-product and agent checks call it on the codes they write.*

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

### After the semantics alignment

The steps A-1 to A-14 added checks for the scale of a decimal, the id prefix
of a scheme, the code forms and the two new properties of a factor exposure.
These twenty faults were tried, each on a copy of the folder, in a container.
Each one made the tests fail. The last column names the first test that
failed.

| Fault | First test that failed |
|---|---|
| The scale of `weeklyChange` removed | `test_every_decimal_property_and_attribute_has_a_scale` |
| The scale of `weightPct` is 2, not 1 | `test_the_scales_are_the_ones_of_the_contract` |
| The scale of the attribute `revenueSharePct` removed | `test_every_decimal_property_and_attribute_has_a_scale` |
| A scale on a text property | `test_every_decimal_property_and_attribute_has_a_scale` |
| The mark `ifp:scale` not declared in `ifp.ttl` | `test_olg06_there_is_no_reference_only_mark` |
| `ifp:idPrefix` of the ESG scheme removed | `test_a_scheme_is_marked_as_an_invented_stand_in` |
| `ifp:idPrefix` of the sector scheme changed | `test_every_scheme_has_its_id_prefix` |
| An ESG topic with a code of an initial and a digit | `test_planted_concept_ids_exist`; alone, `test_olg11_no_code_has_the_form_of_a_real_scheme` fails too |
| A sector node with a code of six digits | `test_planted_concept_ids_exist`; alone, `test_olg11_no_code_has_the_form_of_a_real_scheme` fails too |
| The factor `CARRY` with the code it had before | `test_every_business_word_resolves`; alone, `test_olg11_no_code_has_the_form_of_a_real_scheme` fails too |
| A ninth risk factor | `test_the_risk_factor_codes_are_exactly_the_eight_of_the_contract` |
| An attribute named like the property `weightPct` | `test_relation_attributes_are_declared_in_full` |
| The old pattern of `EsgTopic.code` in the shape | `test_olg08_good_records_pass` |
| The old pattern of `SectorNode.code` in the shape | `test_olg08_good_records_pass` |
| `previousExposureValue` missing from the shape | `test_olg06_a_property_is_in_the_core_graphs_of_the_classes_that_use_it` |
| `weeklyChange` allowed only from -10 to 10 | `test_olg08_good_records_pass` |
| `weeklyChange` made required | `test_olg08_good_records_pass` |
| A range rule written on a property in `classes.ttl` | `test_olg13_owl_is_used_only_for_the_class_hierarchy` |
| The code rule of the sector scheme changed in the deny list | `test_olg11_the_code_rules_are_the_ones_of_the_contract` |
| The definition of a topic names another pillar than its own | `test_olg11_labels_of_a_scheme_with_levels_are_letters_and_numbers` |

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- OLG-16: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): the steward glossary in a browser: needs a browser suite case on the steward area (L3).
