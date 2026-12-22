# Test plan - data products and synthetic generators

| | |
|---|---|
| Element | The data products of the investment data mesh, each with its contract, mapping, wall rule, residency tag and a **synthetic generator**; the jobs that run the generators: `ref-publish` (global reference pack) and `seed-data-<cell>` (regional pack) |
| Folder | `data-products/<family>/<product>/` |
| Design | sections 2.1, 2.6, 3.3, 7.4, 7.5, 8; decisions D6, Q2; fix D4, F1 |
| Enforcement | the inputs to EP1: a contract states the wall rule and residency that ingestion then enforces |

A **data product** is a data set that one domain team publishes for others, with a contract (a written
promise about its fields, quality and freshness). All data here is invented.

## The planned products

The 21 products are those of `data-products/`. `docs/contracts/demo-world.md`, section 6, is the
source for their residency, wall rule, content and row budget.

| Family | Products | Residency | Wall rule |
|---|---|---|---|
| Reference data | `reference.issuers`, `reference.security_master`, `reference.sector_classification`, `reference.funds`, `reference.fund_holdings`, `reference.officers`, `reference.risk_factors` | GLOBAL | no wall |
| Reference data | `reference.regional_funds` | the cell | no wall |
| Market data | `market.eod_prices`, `market.factor_returns`, `market.macro_series` | GLOBAL | no wall |
| Market data | `market.ticks` (a stream: no landing file) | the cell | per series: five public price series, one mark series behind a mandate's wall |
| Alternative data | `alternative.esg_scores`, `alternative.supply_chain`, `alternative.macro_linkages` | GLOBAL | no wall |
| Internal data | `internal.clients`, `internal.mandates`, `internal.holdings` | the cell | the mandate's wall |
| Internal data | `internal.deal_events` | the cell | the restricted list's wall |
| Internal data | `internal.engagements` | the cell | no wall, with `public_approved_by` |
| Derived data | `derived.factor_exposures` | the cell | the walls of the holdings it is derived from |

Not in the demo data: orders and executions, research notes, news items, corporate actions, a
product of totals across mandates, a product of data-quality metrics (quality and freshness are
computed at ingestion and kept by the catalog).

## What it must do

1. Each product has: a contract (ODCS document) with owner, fields, quality and freshness targets; a mapping
   to ontology terms; a wall rule; a residency tag; its declared inputs if it is derived; the registration
   "synthetic: yes"; a generator.
2. Generators are **deterministic** (a fixed seed) and work to a stated row budget.
3. Generators place the values tests rely on (`demo-world.md`, section 7): one marker per wall and per
   cell; the figure restated from 4.0% to 4.2%; the five rows ingestion must reject, among them one row
   with the wrong residency; the planted bad tick (the 50th message of the stream, value -1); the deal
   event behind the restricted list with its marker headline; the walled mark series
   `MARK-PRT-<R>-M001`. A row derived from two mandates is not planted: it is a fixture of the
   ingestion tests (ING-07).
4. `ref-publish` writes the global pack once; each cell ingests it through its own EP1. `seed-data-<cell>`
   writes that cell's regional pack. Each writes a manifest of row counts.
5. The US cell mirrors the EU cell with its own identifiers (`M-US-...`, `RL-US-...`) and its own markers.

## What it must refuse

- A contract with no wall rule, no residency, no owner or no synthetic registration.
- A derived product with no declared inputs.
- An internal product with rule "no wall" and no `public_approved_by`.
- Real names of people, real client names, real licensed codes, real e-mail addresses in generated data.
- A generator run that exceeds its row budget.
- A regional pack that contains a row resident in the other cell (except the one deliberate bad row of
  `demo-world.md`, 7.5, which sits in the normal landing file after the good rows and is refused at
  ingestion).
- A generated text that names an issuer or an instrument its row has no link to (`demo-world.md`, 7.7).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DPR-01 | L1 | Validate every contract against the ODCS schema and the project's extra fields | Valid; wall rule, residency, owner, synthetic flag present | EP1 |
| DPR-02 | L1 | Every mapping: each field maps to an ontology term that exists | Yes (through the compiler) | compatibility gate |
| DPR-03 | L1 | Every derived product declares inputs that are registered products | Yes | fix D4 |
| DPR-04 | L1 | For every derived product: the wall rule is at least as strict as its inputs' rules | Yes; a fixture with a weaker rule is reported | fix D4 |
| DPR-05 | L1 | Internal products with rule "no wall" | Each has `public_approved_by` | fix D4 |
| DPR-06 | L1 | Run every generator twice with the same seed | Identical files | repeatable tests |
| DPR-07 | L1 | Run every generator and count rows | Within the stated row budget; counts equal the manifest | review 1 finding 1.5 |
| DPR-08 | L1 | Search the generated packs for each marker | Each marker appears only in rows of its own wall and cell | barrier tests rely on it |
| DPR-09 | L1 | The restated figure | Two rows for one fact: 4.0% with the earlier known-at, 4.2% with the later | drawing 03 |
| DPR-10 | L1 | The five rows to reject (`demo-world.md`, 7.5), among them the wrong-residency row; the deal event `DEAL-<R>-0001` behind the restricted list with its marker headline; the walled mark series `MARK-PRT-<R>-M001`; the planted bad tick (the 50th message, value -1); the name of the issuer of the P5 case in generated text | Each exists exactly once per cell, where `demo-world.md` puts it. The word `Halcyon` occurs only in rows of `ISS-GL-0042`, `INS-GL-0042` and `ENG-<R>-0001`. A row derived from two mandates is not planted: ING-07 uses a fixture | README section 8 |
| DPR-11 | L1 | Search generated data for a list of real-looking patterns (e-mail addresses, known company and scheme names kept in the test) | None found | repository rules, decision D6 |
| DPR-12 | L1 | Compare the EU and US regional packs | Same shape, different identifiers and markers; no shared resident row, except the 12 ESG topic rows and their 9 hierarchy links, which are the same in both cells (`demo-world.md`, 7.8) | decision Q2 |
| DPR-13 | L1 | Every product belongs to one of the five families and feeds at least one core graph or the series store (see `docs/traceability.md`) | Yes; all five families and all eight core graphs are fed | drawing 01 |
| DPR-14 | L2 | `ref-publish` then `seed-data-eu` into empty volumes; run both again | Packs and manifests are written; the second run changes nothing | design 7.4 |
| DPR-15 | L2 | Ingest the packs (the real ingestion image) | Every product is accepted except the deliberate bad rows, which are refused with their reasons | EP1 |
| DPR-16 | L2 | Register all products in the catalog; ask "all synthetic?" for each demo build's sources | Yes for all | fix F1 |
| DPR-17 | L1 | Freshness and quality targets in each contract | Present and used by at least one agent contract's guarantee | drawing 01 |
| DPR-18 | L1 | Identifiers in `reference.security_master` and `reference.issuers` | Every instrument and issuer has one platform id (`INS-GL-<nnnn>`, `ISS-GL-<nnnn>`); the invented ISIN and LEI values are properties, each used once; every reference between products uses the platform id. This build has no dated crosswalk and no reused identifier | drawing 01 entity resolution |
| DPR-19 | L1 | Every product's contract names a domain owner (a team name, not a person) | Yes | repository rules |
| DPR-20 | L4 | After a clean start: row counts in the record tables per product | Equal the manifests minus the refused rows | design 7.5 |

## Test data

- The products themselves; the lists of forbidden patterns kept in the test folder.

## How to run

Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The L2 and L4 cases run when the ingestion branch exists:

```
docker compose build python-base
docker build --target test services/ingest
docker compose -f services/ingest/compose.test.yaml -p ifp-test-ingest run --rm test
```

The generators run in the ingestion image: `seed-data` and `ref-publish` are that image with another
command.
