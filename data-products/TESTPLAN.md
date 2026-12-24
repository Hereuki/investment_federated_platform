# Test plan of the data products

The full plan is `docs/test-plans/data-products.md`. It names the 21 products
and the cases DPR-01 to DPR-20. This page says which of them are implemented,
and where.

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

The cases of level L2 and L4 (DPR-14, DPR-15, DPR-16, DPR-20) run when the
ingestion branch exists. `docs/test-plans/data-products.md` gives their
commands.

Last run in this branch, after the review of the finished branch
(`docs/contracts/CHANGES-AFTER-SEMANTICS.md`, section 11): 3025 passed, 7
skipped. Of these, 1316 passed and 5 skipped are in the modules of this folder
(`test_dataproducts_*.py`); the others are the ontology's, the agents' and the
systems'. A later branch changes these numbers; the command is what counts.

## The products

The checks cover the 21 products of `docs/contracts/demo-world.md`, section 6:
20 batch products with landing files and the stream `market.ticks`, which has
none.

| Family | Products |
|---|---|
| Reference data | `reference.issuers`, `reference.security_master`, `reference.sector_classification`, `reference.funds`, `reference.fund_holdings`, `reference.officers`, `reference.risk_factors`, `reference.regional_funds` |
| Market data | `market.eod_prices`, `market.factor_returns`, `market.macro_series`, `market.ticks` |
| Alternative data | `alternative.esg_scores`, `alternative.supply_chain`, `alternative.macro_linkages` |
| Internal data | `internal.clients`, `internal.mandates`, `internal.holdings`, `internal.deal_events`, `internal.engagements` |
| Derived data | `derived.factor_exposures` |

## Cases of the plan

| Case | What it checks | Where | State |
|---|---|---|---|
| DPR-01 | Every contract is valid ODCS 3.2.0 (the public JSON Schema) and has the project's fields; wall rule, residency, owner and synthetic flag are present; a file without one of them is reported | `test_dataproducts_contracts.py` | done |
| DPR-02 | Every class, relation, property and attribute of every mapping exists in the ontology; relation ends are the ends the ontology gives; every source column exists; required values are supplied; every end of a link that the row does not write itself says `resolve: must_exist`; the columns of a link are required | `test_dataproducts_mappings.py` | done here against the ontology; "through the compiler" is skipped |
| DPR-03 | Every derived product declares inputs, and they are registered products | `test_dataproducts_contracts.py` | done |
| DPR-04 | A derived product's wall rule is not weaker than its inputs' rules; fixtures with a weaker rule are reported; every pair of rule classes is tried | `test_dataproducts_contracts.py` | done |
| DPR-05 | An internal product behind no wall names an approval | `test_dataproducts_contracts.py` | done |
| DPR-06 | Two runs with the same seed give identical bytes, manifests included; the two runs use different hash seeds of Python | `test_dataproducts_generators.py` | done |
| DPR-07 | The line counts and the record rows of every product are exactly the budget of `demo-world.md`, section 6; `row_budget` of `product.yaml` is that number; a cell holds 1,567 graph rows and 3,036 series points; counts and hashes equal the manifest; a generator over its budget is stopped | `test_dataproducts_generators.py`, `test_dataproducts_ingest.py` | done |
| DPR-08 | Each wall marker and each residency marker is in exactly one row, of its own wall and cell | `test_dataproducts_planted.py` | done |
| DPR-09 | The restated figure: two rows for one fact; the selection rule gives the expected weight for every time pair of the contract | `test_dataproducts_planted.py` | done |
| DPR-10 | The five rows to reject, among them the wrong-residency row; the deal event `DEAL-<R>-0001` behind the restricted list with its marker headline; the walled mark series `MARK-PRT-<R>-M001`; the bad tick (the 50th message, value -1): each exists once per cell, where the contract puts it. The word `Halcyon` occurs only in rows of `ISS-GL-0042`, `INS-GL-0042` and `ENG-<R>-0001`. No accepted row is behind two walls: such a row is a fixture of ING-07 | `test_dataproducts_planted.py` | done |
| DPR-11 | No name of a licensed scheme, no e-mail or web address, no real company name, no licensed code form in generated data; public identifiers are plainly invented | `test_dataproducts_synthetic.py`, `test_dataproducts_generators.py` | done, with the limit below |
| DPR-12 | The EU and US packs have the same shape, their own identifiers and markers, and share no row, with one exception: the two files of the ESG topics (12 topic rows, 9 hierarchy links) | `test_dataproducts_planted.py` | done |
| DPR-13 | Every product is in one of the five families and feeds a core graph or the series store; all eight core graphs are fed | `test_dataproducts_contracts.py`, `test_dataproducts_mappings.py` | done |
| DPR-14 | `ref-publish` then `seed-data-eu` into empty volumes; a second run changes nothing | `test_dataproducts_generators.py` | the runner is checked (second run, damaged folders, exit codes); the jobs and their volumes are skipped |
| DPR-15 | The ingestion image accepts the packs, except the planted bad rows | `test_dataproducts_ingest.py` | skipped; the same rules are run in plain Python, see below |
| DPR-16 | Every product is registered synthetic in the catalog | `test_dataproducts_contracts.py` | skipped; `synthetic: true` in every `product.yaml` is checked |
| DPR-17 | Freshness and quality targets are present and used by an agent contract: at least one agent contract reads each product, and every contract that reads it states both guarantees, with a quality floor that is not above the product's target | `test_dataproducts_contracts.py` | done |
| DPR-18 | Every instrument and issuer has one platform id (`INS-GL-<nnnn>`, `ISS-GL-<nnnn>`); the invented ISIN and LEI values are properties, each used once; every reference between products uses the platform id; no product is a dated crosswalk and no identifier is used twice | `test_dataproducts_synthetic.py` | done |
| DPR-19 | The owner of every product is a team, not a person | `test_dataproducts_contracts.py` | done |
| DPR-20 | Row counts in the record tables after a clean start | not here | level L4; skipped |

The limit of DPR-11: the check for real company names refuses the names of a
short list (`real_patterns.yaml`). It cannot show that no real name is used.
A second check shows that every generated issuer and person name is built from
the syllable tables of the generators, so a name typed in by hand fails. A
built name may still exist somewhere; nobody looked the names up in a company
register.*

The codes of the stand-in schemes are part of DPR-11. Every row that loads a
scheme (sectors, ESG topics, risk factors, regulations, macro indicators)
carries a code that `tests/semantics/denylist.yaml` allows. A second check
shows that the search finds a code of a refused form: a sector code of digits
only, the factor codes `YIELD` and `LIQUIDITY`, the topic code `E1`.

The skipped checks and their reasons:

| Check | Reason |
|---|---|
| DPR-02, through the compiler | runs in the compiler's test image (`compiler/tests/test_outputs.py` compiles every real mapping); skipped here (relabelled in branch 37) |
| DPR-14, the jobs | runs as the jobs of every start and in `services/seed-data/tests` (test_04: a second run changes nothing); skipped here |
| DPR-15 | runs in the ingestion L2 (`services/ingest/l2/tests/test_main.py`: exactly the five planted rows refused); skipped here |
| DPR-16 | runs in the ingestion L2 (`test_main.py::test_dpr16_*`); skipped here |
| DPR-20 | runs in the ingestion L2 (`test_main.py::test_ing01_record_rows_per_product_are_the_budget_of_demo_world`); on the clean run of branch 37 the first load read 4,038 rows, accepted 4,033 and refused the 5 planted rows (EU); skipped here |

The branch that brings the missing part replaces the skip with the real
check.*

## The row pipeline in plain Python

No ingestion service exists yet. `dplib.simulate_ingest` puts the global pack
and one cell's pack through the stages of `docs/contracts/api/ingest.md`, A9,
in their order: wall tag, residency tag, shape, time, entity resolution,
duplicate. The shape stage runs the contract's own checks (required, datatype,
unique key) and the SHACL shapes of the ontology on the rows, turned into RDF
through each product's `mapping.yaml`.

The entity stage follows `docs/contracts/generated-layout.md`, 3.3. It looks
up both ends of a link. An end marked `resolve: must_exist` is met by an
entity of a product loaded before, of an earlier line of the same product, or
of the same line. A link whose from or to id is built from an empty column is
not written and is no error.

| What it shows | Where |
|---|---|
| Exactly the five planted rows are rejected, each with its reason; nothing else is | `test_dataproducts_ingest.py` |
| A planted bad row has only the fault its reason names: mend that one value and the row is accepted | `test_dataproducts_ingest.py` |
| A load order exists: every product can come after the products it points to, from either end of a link, and after the inputs of its lineage | `test_dataproducts_ingest.py` |
| Every accepted row gets the wall set and the residency its rule gives | `test_dataproducts_ingest.py` |
| Entity counts, link counts and series lengths are those of the demo world | `test_dataproducts_ingest.py` |
| Both ends of every accepted link are entities that some product of the packs writes | `test_dataproducts_ingest.py` |
| A link from an entity nobody writes is rejected as `unresolved_entity`; so is a link to one. Tried on the first row of each of the eight schema objects that write links and no entity | `test_dataproducts_ingest.py` |
| The topic hierarchy is accepted: both of its ends are topics of the file written before it | `test_dataproducts_ingest.py` |
| A row with an empty link column writes one link less; the contract stops such a row earlier, at the shape stage, because every link column is required | `test_dataproducts_ingest.py`, `test_dataproducts_mappings.py` |

Two ways to meet `must_exist` are in the stand-in and in no data: an end
written by an earlier line of the same file, and an end written by the same
line. No mapping of the demo needs them.*

This is a stand-in for the real service, not a proof about it.* The real
ingestion (branch 12) must pass DPR-15 on the same files.

## Checks beyond the plan

| What it checks | Where |
|---|---|
| The folder layout; the 21 products of the demo world; LF and ASCII in every file | `test_dataproducts_files.py` |
| A generator imports only the standard library and `seedlib`; no hidden randomness; only the tick generator reads the clock | `test_dataproducts_files.py` |
| The three files of a product name the same product and version; tag columns exist | `test_dataproducts_contracts.py` |
| Residency, wall rule, core graphs, lineage and approval are those of the demo-world table | `test_dataproducts_contracts.py` |
| Column types fit the ontology types; time columns follow the rules | `test_dataproducts_mappings.py` |
| The landing-file format: one compact JSON object per line, keys in contract order | `test_dataproducts_generators.py` |
| Decimals: the decimal columns are those the ontology gives a scale; each value is text with exactly the decimals of its scale (0, 1 or 2) | `test_dataproducts_generators.py` |
| Scope `global` and scope `cell` are disjoint and together are all batch products; the stream gets no file | `test_dataproducts_generators.py` |
| The two cells differ in every file but the two files of the ESG topics | `test_dataproducts_generators.py` |
| The runner: skip on a second run, rewrite of a damaged folder, exit codes 0, 1 and 2, settings without options, call from Python | `test_dataproducts_generators.py` |
| The small YAML reader of the runner reads what a full reader reads | `test_dataproducts_generators.py` |
| The taxonomy lists of the generators equal the five schemes of `ontology/taxonomies/`, codes and ids | `test_dataproducts_generators.py` |
| Every anchor entity, P1, P2, P3, the quality case and P5 at their exact ids and values | `test_dataproducts_planted.py` |
| The peers of the anchor issuers; a peer pair is written as two links | `test_dataproducts_planted.py` |
| The one macro sensitivity of `ISS-GL-0001`: `MAC-0005`, 0.75 | `test_dataproducts_planted.py` |
| The officers: 60 persons, 90 roles; every issuer has exactly one chief executive; the three planted roles of `PER-GL-0001` and `PER-GL-0002` | `test_dataproducts_planted.py` |
| The mandate holdings: the planted positions, what a mandate never holds, the weight bands, no weight above 5.0 | `test_dataproducts_planted.py` |
| The quantity of every mandate holding follows from weight, portfolio value and the value of one unit, half up, at least 1; the two planted quantities are the arithmetic of the contract (457 and 182) | `test_dataproducts_planted.py` |
| The weights of a mandate portfolio are a part of the whole: between 30.0 and 65.0 percent | `test_dataproducts_planted.py` |
| The factor exposures: two versions per portfolio and factor; the later one carries the earlier value and the difference; the order by size of change | `test_dataproducts_planted.py` |
| The 12 ESG topics and their hierarchy; every engagement has one issuer and the topic of its subject; the planted engagement `ENG-<R>-0001` | `test_dataproducts_planted.py` |
| Free text: a generated text names an issuer or an instrument only in a row that has a link to it; the search finds planted violations | `test_dataproducts_synthetic.py` |
| The tick stream: six series in turn, bands, the 50th message, sequence numbers | `test_dataproducts_planted.py` |
| Dated sector membership never overlaps; the sector nodes are those of the stand-in scheme; price days are trading days | `test_dataproducts_ingest.py` |
| No row is dated after the demo date, except the planted quality case (`2099-12-31`) | `test_dataproducts_ingest.py` |
| No moment after `2026-12-18T18:00:00Z` in any column of any landing line; the writer of the landing files refuses one | `test_dataproducts_ingest.py`, `test_dataproducts_generators.py` |
| A report, a publication, an assessment and an engagement are dated on a weekday | `test_dataproducts_ingest.py` |
| The weights of each global fund add up to 100 percent (99.5 to 100.5 for every time pair of case P1, exactly 100.0 on the demo date) | `test_dataproducts_planted.py` |
| The bond fund holds bonds in its own currency only | `test_dataproducts_planted.py` |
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

- The 20 listed holdings of a mandate portfolio are not the whole portfolio.
- The quantity of a fund holding is free. It does not follow from the weight.
- The conversion rates of the quantity rule are typed into the generator and
  into the fixture. They are no data product, and they are of one day only.
- `Employee` and the relation `ledBy` are in the ontology and are loaded by no
  product.
- No name was looked up in a company register.* The venue codes were compared
  with the public list of market codes by the first writer only.*

## Open points

- The whole checker takes one to three minutes (80 and 153 seconds in the
  last two builds, on two machines). The checks of this folder are under half
  of its tests.
- The real ingestion may read a detail of the contract in another way than
  `dplib.simulate_ingest` does. Then DPR-15 shows it in branch 12.*
- The count "4 items are outside your view" is checked on the rows of this
  branch. Which rows the research projection really holds is decided by the
  projection spec of a later branch.*
- DPR-17, second half: the plan says "used by at least one agent contract's
  guarantee" and not what "used" means. The check reads it as: a contract
  reads the product (a class or a relation of the mapping is among its terms,
  a series kind of the mapping is in its projection, or, for the stream
  product, it lists `latest_value`), states both guarantees, and its
  `min_quality_score` is not above the product's `quality_target`. The
  freshness target is not compared with `max_build_age_hours`: one is about
  the age of the source, the other about the age of a build.
