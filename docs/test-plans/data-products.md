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

Product names are proposals*: the branch that writes `data-products/` fixes them and corrects this table and
`docs/traceability.md`.

| Family | Products | Residency | Wall rule |
|---|---|---|---|
| Market data | `eod-prices`, `corporate-actions`, `macro-indicators`, `tick-quotes` | GLOBAL | no wall; one private quote in `tick-quotes` carries a mandate's wall |
| Reference data | `security-master` (with the dated ISIN / LEI / FIGI crosswalk), `issuers`, `officers-and-boards`, `sector-taxonomy`, `benchmarks`, `venues`, `regulatory-regimes`, `risk-factor-taxonomy` | GLOBAL | no wall |
| Alternative data | `esg-scores`, `supply-chain-links`, `news-items` | GLOBAL | no wall |
| Internal data | `mandates`, `holdings`, `clients`, `orders-and-executions` | the cell | the mandate's wall |
| Internal data | `research-notes`, `restricted-lists` | the cell | no wall, or the restricted list's wall per note |
| Internal data | `funds`, `engagements` | the cell | no wall, with `public_approved_by` |
| Derived data | `factor-returns`, `peer-similarity` | GLOBAL | no wall (inputs carry none) |
| Derived data | `factor-exposures` | the cell | the walls of the holdings it is derived from |
| Derived data | `firm-exposure-totals` | the cell | the union of the walls of all mandates in the total |
| Derived data | `data-quality-metrics` | the cell | no wall, with `public_approved_by` |

## What it must do

1. Each product has: a contract (ODCS document) with owner, fields, quality and freshness targets; a mapping
   to ontology terms; a wall rule; a residency tag; its declared inputs if it is derived; the registration
   "synthetic: yes"; a generator.
2. Generators are **deterministic** (a fixed seed) and work to a stated row budget.
3. Generators place the values tests rely on: one marker per wall and per cell; the figure restated from 4.0%
   to 4.2%; the row derived from two mandates; one row with the wrong residency (offered to the other cell);
   the awkward ticks; one issuer on the restricted list with a note; the private quote.
4. `ref-publish` writes the global pack once; each cell ingests it through its own EP1. `seed-data-<cell>`
   writes that cell's regional pack. Each writes a manifest of row counts.
5. The US cell mirrors the EU cell with its own identifiers (`M-US-...`, `RL-US-...`) and its own markers.

## What it must refuse

- A contract with no wall rule, no residency, no owner or no synthetic registration.
- A derived product with no declared inputs.
- An internal product with rule "no wall" and no `public_approved_by`.
- Real names of people, real client names, real licensed codes, real e-mail addresses in generated data.
- A generator run that exceeds its row budget.
- A regional pack that contains a row resident in the other cell (except the one deliberate bad row, which
  sits in a separate "must be refused" file).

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
| DPR-10 | L1 | The two-mandate derived row; the wrong-residency row; the restricted issuer and its note; the private quote; the awkward ticks | Each exists exactly once, where the tests expect it | README section 8 |
| DPR-11 | L1 | Search generated data for a list of real-looking patterns (e-mail addresses, known company and scheme names kept in the test) | None found | repository rules, decision D6 |
| DPR-12 | L1 | Compare the EU and US regional packs | Same shape, different identifiers and markers; no shared resident row | decision Q2 |
| DPR-13 | L1 | Every product belongs to one of the five families and feeds at least one core graph or the series store (see `docs/traceability.md`) | Yes; all five families and all eight core graphs are fed | drawing 01 |
| DPR-14 | L2 | `ref-publish` then `seed-data-eu` into empty volumes; run both again | Packs and manifests are written; the second run changes nothing | design 7.4 |
| DPR-15 | L2 | Ingest the packs (the real ingestion image) | Every product is accepted except the deliberate bad rows, which are refused with their reasons | EP1 |
| DPR-16 | L2 | Register all products in the catalog; ask "all synthetic?" for each demo build's sources | Yes for all | fix F1 |
| DPR-17 | L1 | Freshness and quality targets in each contract | Present and used by at least one agent contract's guarantee | drawing 01 |
| DPR-18 | L1 | Identifier crosswalk in `security-master` | Dated; at least one identifier is reused by a different instrument at a later date | drawing 01 entity resolution |
| DPR-19 | L1 | Every product's contract names a domain owner (a team name, not a person) | Yes | repository rules |
| DPR-20 | L4 | After a clean start: row counts in the record tables per product | Equal the manifests minus the refused rows | design 7.5 |

## Test data

- The products themselves; the lists of forbidden patterns kept in the test folder.

## How to run

```
docker compose build python-base
docker build --target test services/ingest
docker compose -f services/ingest/compose.test.yaml -p ifp-test-ingest run --rm test
```

The generators and their checks live in the ingestion image: `seed-data` and `ref-publish` are that image
with another command.
