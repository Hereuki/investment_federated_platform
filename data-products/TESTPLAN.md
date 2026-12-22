# Test plan of the data products

The full plan is `docs/test-plans/data-products.md`. It names the cases DPR-01
to DPR-20. This page says which of them are implemented, and where.

A line marked with * says something that has not been verified yet.

## How to run

From the root of the repository, with Docker only:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The build runs every test module in `tests/semantics/`. It fails when a check
fails. The modules for this folder are named `test_dataproducts_*.py`. Their
shared helpers are in `tests/semantics/dplib.py`.

The checks write the landing files themselves. They call the entry point the
jobs will call, `python -m seedlib`, in a process of its own, twice for each
scope (global, cell `eu`, cell `us`). Nothing is read from a network or a
database.

Last run in this branch: 1448 passed, 11 skipped. Of these, 1177 passed and 9
skipped are in the modules of this folder (`test_dataproducts_*.py`); the
others are the ontology's.

## Cases of the plan

| Case | What it checks | Where | State |
|---|---|---|---|
| DPR-01 | Every contract is valid ODCS 3.2.0 (the public JSON Schema) and has the project's fields; wall rule, residency, owner and synthetic flag are present; a file without one of them is reported | `test_dataproducts_contracts.py` | done |
| DPR-02 | Every class, relation, property and attribute of every mapping exists in the ontology; relation ends are the ends the ontology gives; every source column exists; required values are supplied | `test_dataproducts_mappings.py` | done here against the ontology; "through the compiler" is skipped |
| DPR-03 | Every derived product declares inputs, and they are registered products | `test_dataproducts_contracts.py` | done |
| DPR-04 | A derived product's wall rule is not weaker than its inputs' rules; fixtures with a weaker rule are reported; every pair of rule classes is tried | `test_dataproducts_contracts.py` | done |
| DPR-05 | An internal product behind no wall names an approval | `test_dataproducts_contracts.py` | done |
| DPR-06 | Two runs with the same seed give identical bytes, manifests included; the two runs use different hash seeds of Python | `test_dataproducts_generators.py` | done |
| DPR-07 | Row counts are within the budget; counts and hashes equal the manifest; a generator over its budget is stopped | `test_dataproducts_generators.py`, `test_dataproducts_ingest.py` | done |
| DPR-08 | Each wall marker and each residency marker is in exactly one row, of its own wall and cell | `test_dataproducts_planted.py` | done |
| DPR-09 | The restated figure: two rows for one fact; the selection rule gives the expected weight for every time pair of the contract | `test_dataproducts_planted.py` | done |
| DPR-10 | The wrong-residency row, the issuer to restrict, the walled tick series and the bad tick each exist exactly once | `test_dataproducts_planted.py` | done for these four; the two-mandate derived row and the note of the restricted issuer are skipped: the contract plants neither |
| DPR-11 | No name of a licensed scheme, no e-mail or web address, no real company name, no licensed code form in generated data; public identifiers are plainly invented | `test_dataproducts_synthetic.py` | done, with the limit below |
| DPR-12 | The EU and US packs have the same shape, their own identifiers and markers, and share no row | `test_dataproducts_planted.py` | done |
| DPR-13 | Every product is in one of the five families and feeds a core graph or the series store; all eight core graphs are fed | `test_dataproducts_contracts.py`, `test_dataproducts_mappings.py` | done |
| DPR-14 | `ref-publish` then `seed-data-eu` into empty volumes; a second run changes nothing | `test_dataproducts_generators.py` | the runner is checked (second run, damaged folders, exit codes); the jobs and their volumes are skipped |
| DPR-15 | The ingestion image accepts the packs, except the planted bad rows | `test_dataproducts_ingest.py` | skipped; the same rules are run in plain Python, see below |
| DPR-16 | Every product is registered synthetic in the catalog | `test_dataproducts_contracts.py` | skipped; `synthetic: true` in every `product.yaml` is checked |
| DPR-17 | Freshness and quality targets are present and used by an agent contract | `test_dataproducts_contracts.py` | half: present (done); "used by an agent contract" is skipped |
| DPR-18 | The identifier crosswalk is dated; an identifier is reused later | `test_dataproducts_synthetic.py` | half: identifiers sit on dated rows (done); the reuse is skipped: the contract plants none |
| DPR-19 | The owner of every product is a team, not a person | `test_dataproducts_contracts.py` | done |
| DPR-20 | Row counts in the record tables after a clean start | not here | level L4; skipped |

The limit of DPR-11: the check for real company names refuses the names of a
short list (`real_patterns.yaml`). It cannot show that no real name is used.
A second check shows that every generated issuer and person name is built from
the syllable tables of the generators, so a name typed in by hand fails. A
built name may still exist somewhere; nobody looked the names up in a company
register.*

The skipped checks and their reasons:

| Check | Reason |
|---|---|
| DPR-02, through the compiler | expected to fail until branch 08: needs the schema compiler |
| DPR-14, the jobs | expected to fail until branch 12: needs the jobs `ref-publish` and `seed-data-<cell>` |
| DPR-15 | expected to fail until branch 12: needs the ingestion image |
| DPR-16 | expected to fail until branch 11: needs the catalog service |
| DPR-17, second half | expected to fail until branch 06: needs the agent contracts |
| DPR-20 | expected to fail until branch 37: needs the whole stack after a clean start |
| DPR-10, two-mandate derived row | expected to fail until a contract change: `demo-world.md` plants no row behind two walls |
| DPR-10, the note | expected to fail until a contract change: `demo-world.md` has no research-note product |
| DPR-18, the reuse | expected to fail until a contract change: `demo-world.md` plants no dated identifier crosswalk |

The branch that brings the missing part replaces the skip with the real
check.* The last three need a decision of the owner first.

## The row pipeline in plain Python

No ingestion service exists yet. `dplib.simulate_ingest` puts the global pack
and one cell's pack through the stages of `docs/contracts/api/ingest.md`, A9,
in their order: wall tag, residency tag, shape, time, entity resolution,
duplicate. The shape stage runs the contract's own checks (required, datatype,
unique key) and the SHACL shapes of the ontology on the rows, turned into RDF
through each product's `mapping.yaml`.

| What it shows | Where |
|---|---|
| Exactly the five planted rows are rejected, each with its reason; nothing else is | `test_dataproducts_ingest.py` |
| A planted bad row has only the fault its reason names: mend that one value and the row is accepted | `test_dataproducts_ingest.py` |
| A load order exists: every product can come after the products it points to | `test_dataproducts_ingest.py` |
| Every accepted row gets the wall set and the residency its rule gives | `test_dataproducts_ingest.py` |
| Entity counts, link counts and series lengths are those of the demo world | `test_dataproducts_ingest.py` |
| Both ends of every accepted link are entities that some product of the packs writes | `test_dataproducts_ingest.py` |

The last line goes beyond the contract. The mapping format marks only the far
end of a link with `resolve: must_exist`, so the pipeline looks up that end
alone. A link that starts at an entity nobody writes passes the pipeline, here
and in the real service.* The check of both ends finds it: for each of the
seven schema objects that write links and no entity, one row is given a start
that does not exist, the pipeline accepts it, and the check reports it.

This is a stand-in for the real service, not a proof about it.* The real
ingestion (branch 12) must pass DPR-15 on the same files.

## Checks beyond the plan

| What it checks | Where |
|---|---|
| The folder layout; the 21 products of the demo world; LF and ASCII in every file | `test_dataproducts_files.py` |
| A generator imports only the standard library and `seedlib`; no hidden randomness; only the tick generator reads the clock | `test_dataproducts_files.py` |
| The three files of a product name the same product and version; tag columns exist | `test_dataproducts_contracts.py` |
| Residency, wall rule, core graphs, lineage and approval are those of the demo-world table | `test_dataproducts_contracts.py` |
| Column types fit the ontology types; time columns follow the rules; a far end that must exist is not written by the same row | `test_dataproducts_mappings.py` |
| The landing-file format: one compact JSON object per line, keys in contract order, decimals as text | `test_dataproducts_generators.py` |
| Scope `global` and scope `cell` are disjoint and together are all batch products; the stream gets no file | `test_dataproducts_generators.py` |
| The runner: skip on a second run, rewrite of a damaged folder, exit codes 0, 1 and 2, settings without options, call from Python | `test_dataproducts_generators.py` |
| The small YAML reader of the runner reads what a full reader reads | `test_dataproducts_generators.py` |
| The taxonomy lists of the generators equal `ontology/taxonomies/` | `test_dataproducts_generators.py` |
| Every anchor entity, P1, P2, P3, the quality case and P5 at their exact ids and values | `test_dataproducts_planted.py` |
| The weight bands (3 and 17, 6 and 14); what a mandate never holds; the factor exposures | `test_dataproducts_planted.py` |
| The tick stream: six series in turn, bands, the 50th message, sequence numbers | `test_dataproducts_planted.py` |
| Dated sector membership never overlaps; price days are trading days; no date after the demo date | `test_dataproducts_ingest.py` |
| No moment after `2026-12-18T18:00:00Z` in any column of any landing line; the writer of the landing files refuses one | `test_dataproducts_ingest.py`, `test_dataproducts_generators.py` |
| A report, a publication, an assessment and an engagement are dated on a weekday | `test_dataproducts_ingest.py` |
| The weights of each global fund add up to 100 percent (99.5 to 100.5 for every time pair of case P1, exactly 100.0 on the demo date) | `test_dataproducts_planted.py` |
| The weights of a mandate portfolio are a part of the whole: between 30 and 65 percent | `test_dataproducts_planted.py` |
| The bond fund holds bonds in its own currency only | `test_dataproducts_planted.py` |
| Every issuer has an officer; all but one have exactly one chief executive; nobody leads two issuers | `test_dataproducts_planted.py` |
| Every generated issuer and person name is built from the syllable tables | `test_dataproducts_synthetic.py` |
| A share in yen is quoted in whole yen | `test_dataproducts_ingest.py` |
| The ODCS schema is the file of the release tag: its SHA-256 is pinned | `test_dataproducts_contracts.py` |
| The freshness target is the contract's frequency (batch) or latency (stream) | `test_dataproducts_contracts.py` |

## Test records

| File in `tests/semantics/` | Use |
|---|---|
| `fixtures/data-products/demo_world.yaml` | What the contract fixes, typed from the contract and not from the generators |
| `fixtures/data-products/bad_products.yaml` | `product.yaml` files that must be refused, and neighbours that must pass |
| `fixtures/data-products/real_patterns.yaml` | Forms of real contact details, names of real companies, registered venue codes |
| `denylist.yaml` | Names and code forms of licensed schemes (from the ontology branch) |
| `schemas/odcs-json-schema-v3.2.0.json` | The public JSON Schema of ODCS 3.2.0, from the release tag `v3.2.0` |
| `schemas/dataproducts.yaml` | The form of `product.yaml` and `mapping.yaml`, and the project's fields of a contract |
| `schemas/dataproducts_fixtures.yaml` | The form of the three fixture files |

## What no check covers

These are limits of the data, listed in `README.md`, section 8.

- A quantity does not follow from the weight, the price and the portfolio
  value. The planted rows of the contract do not fit either.
- The 20 listed holdings of a mandate portfolio are not the whole portfolio.
- The stand-in ESG framework is loaded by no product. Engagement topics are
  plain text.
- No name was looked up in a company register.* The venue codes were compared
  with the public list of market codes by the first writer only.*

## Open points

- The checks of this folder take about 20 seconds of the build.
- The real ingestion may read a detail of the contract in another way than
  `dplib.simulate_ingest` does. Then DPR-15 shows it in branch 12.*
- The count "4 items are outside your view" is checked on the rows of this
  branch. Which rows the research projection really holds is decided by the
  projection spec of a later branch.*
