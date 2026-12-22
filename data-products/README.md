# Data products

A data product is a data set that one team publishes for others. It comes with
a contract: a written promise about its fields, its quality and how fresh it
is. This folder holds the 21 data products of the demo.

All data is synthetic. Seeded generators make it. No real issuer, person,
client or fund appears. No licence for a commercial taxonomy is held, so the
sector, risk-factor, regulation and macro lists are invented stand-ins.

A line marked with * says something that has not been verified yet.

The binding texts are in `docs/contracts/`:

| Text | What it fixes |
|---|---|
| `generated-layout.md`, section 3 | The four files of a product and the landing files |
| `demo-world.md`, sections 6 to 8 | The 21 products, the row budgets, the planted cases |
| `api/ingest.md`, part B | What the jobs that run the generators must do |

## 1. What is here

```
data-products/
  <family>/<product>/
    contract.odcs.yaml   the data contract (Open Data Contract Standard 3.2.0)
    mapping.yaml         source columns -> terms of the ontology
    product.yaml         wall rule, residency tag, synthetic flag, inputs, targets
    generator.py         the synthetic generator
  _lib/seedlib/          the helper package of the generators, and the runner
  README.md              this page
  TESTPLAN.md            which checks exist, and where
```

`<family>` is one of `market`, `reference`, `alternative`, `internal`,
`derived`. The id of a product is `<family>.<product>`, for example
`internal.holdings`.

## 2. The products

"Lines" is the number of lines in each landing file. "Rows" is the number of
record rows these lines become: one per entity and one per link. The budget is
the one of `demo-world.md`, section 6.

Global products. They are written once and loaded in both cells.

| Product | Wall rule | Landing files (lines) | Rows | Budget |
|---|---|---|---|---|
| `reference.issuers` | none | issuers (60) | 60 | 60 |
| `reference.security_master` | none | venues (4), instruments (90) | 274 | 274 |
| `reference.sector_classification` | none | sector_nodes (40), sector_hierarchy (36), issuer_sectors (65) | 141 | 141 |
| `reference.funds` | none | jurisdictions (6), regulations (6), benchmarks (2), funds (4) | 38 | 38 |
| `reference.fund_holdings` | none | holdings (62) | 186 | 190 |
| `reference.officers` | none | persons (60), roles (90) | 150 | 150 |
| `reference.risk_factors` | none | risk_factors (8) | 8 | 8 |
| `market.eod_prices` | none | prices (2700) | 2700 | 2700 |
| `market.factor_returns` | none | returns (240) | 240 | 240 |
| `market.macro_series` | none | observations (96) | 96 | 96 |
| `alternative.esg_scores` | none | assessments (60) | 120 | 120 |
| `alternative.supply_chain` | none | supplier_links (120), peer_links (100) | 220 | 220 |
| `alternative.macro_linkages` | none | indicators (8), sensitivities (60) | 68 | 68 |

Products of a cell. They are written for each cell (`eu`, `us`) with that
cell's own identifiers. The numbers are the same in both cells.

| Product | Wall rule | Landing files (lines) | Rows | Budget |
|---|---|---|---|---|
| `reference.regional_funds` | none | funds (3) | 15 | 15 |
| `internal.clients` | column `mandate_id` | clients (3, one of them planted to be rejected), contacts (2) | 6 | 6 |
| `internal.mandates` | column `mandate_id` | mandates (2), restrictions (4), restriction_sectors (2) | 22 | 22 |
| `internal.holdings` | column `mandate_id` | holdings (44, four of them planted to be rejected) | 120 | 120 |
| `internal.engagements` | none, with a named approval | engagements (6) | 12 | 12 |
| `internal.deal_events` | column `restricted_list_id` | deal_events (2) | 4 | 4 |
| `derived.factor_exposures` | column `mandate_id` | exposures (16) | 48 | 48 |
| `market.ticks` | each message lists its walls | none: a stream has no landing file | - | 5 per second |

Together a cell holds 1,492 graph rows and 3,036 series points.

`internal.clients` takes the residency of a row from the column
`domicile_region`. Every other product of a cell is tagged with the region of
the cell that loads it.

## 3. Run a generator in a container

You need Docker and nothing else. Run these from the root of the repository.
The landing files appear in the folder `landing-out`.

The global products:

```
docker run --rm -v "$PWD/data-products:/data-products:ro" -v "$PWD/landing-out:/landing" \
  -e PYTHONPATH=/data-products/_lib -e PYTHONDONTWRITEBYTECODE=1 python:3.13-slim \
  python -m seedlib --scope global --seed 20261221 --out /landing/global
```

The products of one cell (`eu` with region `EU`, or `us` with region `US`):

```
docker run --rm -v "$PWD/data-products:/data-products:ro" -v "$PWD/landing-out:/landing" \
  -e PYTHONPATH=/data-products/_lib -e PYTHONDONTWRITEBYTECODE=1 python:3.13-slim \
  python -m seedlib --scope cell --cell eu --region EU --seed 20261221 --out /landing/cell
```

One product only: add `--product internal.holdings`.

The runner needs Python 3.13 and its standard library. It reaches no network
and no database.

### What the jobs call

The jobs `ref-publish` and `seed-data-<cell>` of a later branch call the same
entry point. With `data-products/_lib` on the Python path:

```
python -m seedlib --scope global --seed 20261221 --out /landing
python -m seedlib --scope cell --cell eu --region EU --seed 20261221 --out /landing
```

Each option can be left out. Then a setting is read instead:

| Option | Setting | Default |
|---|---|---|
| `--scope` | `SEED_SCOPE` | none: must be given |
| `--cell` | `IFP_CELL` | none: needed for scope `cell` |
| `--region` | `IFP_REGION` | none: needed for scope `cell` |
| `--seed` | `SEED_VALUE` | `20261221` |
| `--out` | `SEED_OUT_DIR` | `/landing` |
| `--products` | `SEED_PRODUCTS_DIR` | the folder this package lives in |

So with the settings of `api/ingest.md`, part B3, the command is just
`python -m seedlib`.

From Python:

```python
from seedlib import runner
code = runner.run(scope="cell", cell="eu", region="EU", seed=20261221, out_dir="/landing")
```

What a run does:

1. It takes the products of the scope in the order of their ids. Scope
   `global` means the products with the residency rule `global`. Scope `cell`
   means all others.
2. A product whose folder holds a complete manifest with the same seed and the
   same contract version is skipped. So a second run writes nothing.
3. Otherwise the folder is emptied and the generator writes its files.
4. The runner counts the lines, makes the SHA-256 of each file and writes
   `_manifest.json` last, under another name first and then renamed.
5. `market.ticks` is a stream. It gets no folder.

| Exit code | Meaning |
|---|---|
| 0 | Every product of the scope is complete. |
| 1 | A generator raised an error. Its folder has no manifest. The other products are written. |
| 2 | Bad settings, or the output folder cannot be written. Nothing is written. |

### The tick stream

`market/ticks/generator.py` writes no file. The container `tick-replay-<cell>`
of a later branch calls it:

```python
messages(cell, region, seed, start_ms, clock=utc_now)
```

It gives messages without end, in the format of `api/stream.md`, section 4.
`start_ms` is the start time of the publishing process in milliseconds. The
caller sends five messages per second.

## 4. Where the planted cases are

A planted case is a value that tests in other parts of the platform rely on.
The generators take them from `_lib/seedlib/planted.py`, which is typed from
`demo-world.md`, section 7. The checks keep a second copy, typed from the
contract again: `tests/semantics/fixtures/data-products/demo_world.yaml`.

`<R>` is the region of the cell: `EU` or `US`.

| Case | Landing file | Where in the file |
|---|---|---|
| Anchor issuers, their sectors | `reference.issuers/issuers.jsonl`, `reference.sector_classification/issuer_sectors.jsonl` | `ISS-GL-0001`, `0002`, `0003`, `0005`, `0006`, `0042` |
| The two peers of Northwind Energy SE | `alternative.supply_chain/peer_links.jsonl` | `issuer_id = ISS-GL-0001` |
| The two suppliers of Halcyon Robotics AG | `alternative.supply_chain/supplier_links.jsonl` | `customer_id = ISS-GL-0042` |
| Listing and last close | `reference.security_master/instruments.jsonl`, `market.eod_prices/prices.jsonl` | `INS-GL-0001`, `0003`, `0042` on `2026-12-18` |
| The two officers of Northwind Energy SE | `reference.officers/persons.jsonl`, `roles.jsonl` | `PER-GL-0001`, `PER-GL-0002` |
| ESG score 62 | `alternative.esg_scores/assessments.jsonl` | `ESG-GL-0001` |
| Aurora Global Equity Fund | `reference.funds/funds.jsonl` | `FND-GL-0001` |
| P1, the restatement | `reference.fund_holdings/holdings.jsonl` | three lines with `holding_id = HLD-PRT-FND-GL-0001-INS-GL-0003` |
| P2, text marker of a mandate's wall | `internal.mandates/mandates.jsonl` | `objective` of `MND-<R>-001` and `MND-<R>-002` |
| P2, number marker of a mandate's wall | `internal.mandates/mandates.jsonl` | `nav_amount` of the same lines |
| P2, both markers of the restricted list | `internal.deal_events/deal_events.jsonl` | `headline` and `indicative_value` of `DEAL-<R>-0001` |
| P2, clients and contacts | `internal.clients/clients.jsonl`, `contacts.jsonl` | `CLI-<R>-0001`, `0002`; `CCT-<R>-0001`, `0002` |
| P2, restrictions | `internal.mandates/restrictions.jsonl`, `restriction_sectors.jsonl` | `RST-<R>-M001-01` and `-02`, `RST-<R>-M002-01` and `-02` |
| P2, planted positions and weight bands | `internal.holdings/holdings.jsonl` | the first 40 lines; `INS-GL-0001` and `INS-GL-0042` in `PRT-<R>-M001` |
| P2, factor exposures | `derived.factor_exposures/exposures.jsonl` | all 16 lines |
| P3, residency markers | `reference.regional_funds/funds.jsonl` | `registration_number` of `FND-<R>-0001` to `0003` |
| P4, missing wall tag | `internal.holdings/holdings.jsonl` | line 41, `HLD-PRT-<R>-M001-INS-GL-0050` |
| P4, unknown wall | `internal.holdings/holdings.jsonl` | line 42, `HLD-PRT-<R>-M999-INS-GL-0051` |
| P4, shape violation | `internal.holdings/holdings.jsonl` | line 43, `HLD-PRT-<R>-M001-INS-GL-0053`, weight `-3.0` |
| P4, unresolved entity | `internal.holdings/holdings.jsonl` | line 44, `HLD-PRT-<R>-M002-INS-GL-9999` |
| P4, wrong residency | `internal.clients/clients.jsonl` | line 3, `CLI-<R>-0099` |
| P4, the bad tick | no file | the 50th message of `messages()` after each start has `value = -1` |
| The quality case | `alternative.esg_scores/assessments.jsonl` | `ESG-GL-0058`, `0059`, `0060` with `assessed_on = 2027-06-30` |
| P5, the issuer a test restricts later | `reference.issuers/issuers.jsonl`, `reference.security_master/instruments.jsonl` | `ISS-GL-0042`, `INS-GL-0042` |
| The walled tick series | no file | series `MARK-PRT-<R>-M001` of `messages()` |

The rows that ingestion must reject sit in the normal landing files, as
`demo-world.md`, section 7.5, says. There is no separate file for them.

Two cases of the test plan have no planted row, because the contract plants
none: a derived row behind the walls of two mandates, and an identifier that a
second instrument reuses at a later date. `TESTPLAN.md` lists them.

## 5. How to add a product

1. Make the folder `data-products/<family>/<product>/`. Use small letters,
   digits and `_`.
2. Write `contract.odcs.yaml`. Copy one of a neighbour and change it. One
   schema object per landing file; the file is named `<object>.jsonl`. Give
   every schema object a primary key. Name the owning team under
   `customProperties`, property `ifpOwner`. The owner is a team, never a
   person.
3. Write `mapping.yaml`. Every class, relation and property must exist in
   `ontology/`. Map every value the class requires (`ontology/README.md`,
   section 9). Mark the far end of a link `resolve: must_exist`, unless the
   same row writes that entity.
4. Write `product.yaml`. There is no default for the wall rule and none for
   the residency tag. A derived product lists its inputs, and its wall rule
   may not be weaker than theirs. An internal product behind no wall names an
   approval in `public_approved_by`. Keep `product`, `residency` and `ingest`
   each on one line, as the neighbours do: the runner reads these lines with a
   small reader of its own, and a check compares it with a full YAML reader.
5. Write `generator.py` with one function:
   `generate(cell, region, seed, out_dir)`. Import only the standard library
   and `seedlib`. Take every number from `seedlib.Stream(seed, ...)`, never
   from the clock or from `random`. Write files with `seedlib.landing.write`.
   Write decimal values as text.
6. Add the row budget of the product to `_lib/seedlib/budget.py`: the record
   rows of the contract and the most lines per file.
7. Add the product to the table of `docs/contracts/demo-world.md`, section 6,
   and to the copy of that table in
   `tests/semantics/fixtures/data-products/demo_world.yaml`. The checks fail
   until the two agree with the folder.
8. Run the checks: `docker build -f tests/semantics/Dockerfile --target test .`

## 6. The helper package `seedlib`

`docs/contracts/generated-layout.md`, section 3.5, allows one helper package:
`seedlib` in `data-products/_lib/`. It uses the standard library only.

| Module | Use |
|---|---|
| `rng.py` | `Stream`: numbers that depend on the seed and on a name, and on nothing else |
| `dates.py` | The demo date, trading days, month ends |
| `planted.py` | The planted cases of `demo-world.md`, section 7 |
| `standin.py` | The stand-in taxonomies as plain lists; a check compares them with `ontology/taxonomies/` |
| `world.py` | The generated issuers, instruments, venues and global funds that several products share |
| `budget.py` | The row budgets |
| `landing.py` | Writes a landing file; refuses a file over its budget |
| `miniyaml.py` | Reads the few YAML lines the runner needs |
| `runner.py` | The entry point of the jobs; writes the manifests |

## 7. Choices made here

The contracts leave some points open. These are the readings taken.

- **Names.** The issuers, officers and global funds that the contract does not
  name get coined names. An issuer name is a made-up word, a business word and
  a legal form. Venue codes start with `XST`; the registered market codes that
  start with these letters are not used.
- **Identifiers.** `isin` and `lei` have the form of the public identifiers
  and are plainly invented: they start with `ZZ` and `ZZZZ`.
- **Days.** "30 days" of prices means the 30 trading days (Monday to Friday)
  that end on the demo date, 2026-12-18. The macro series hold the 12 month
  ends from 2025-12-31 to 2026-11-30.
- **No date after the demo date**, except the three planted assessments of the
  quality case. Ingestion refuses a row that claims to be known later than
  now, so the stack must run on or after the demo date.*
- **Values of a relation.** Section 3.3 of the layout contract has no place
  for the values a relation carries (a revenue share, a role title). The
  mappings write them under `attributes:`.
- **Optional links.** A link that only some rows have (the parent of a sector
  node, the excluded sector of a restriction) is a schema object of its own.
- **A sector that changed.** Five issuers moved to another sector on
  2026-04-01. Each has two dated rows.
- **Fund holdings.** 60 holdings and the two extra versions of the restated
  one: 62 lines.
- **The row with the unknown wall** names a portfolio that does not exist
  either (`PRT-<R>-M999`). The planted id of the holding gives no other
  choice. The wall check comes first, so the reason is `unknown_wall`.
