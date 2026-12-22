# Test plan - ingest

| | |
|---|---|
| Element | `ingest-batch-<cell>`: batch ingestion into the record tables. A one-shot job at start; `docker compose run` for later loads. The container is named `ingest-batch-<cell>`; its source folder is `services/ingest` and its image `ifp/ingest` |
| Folder | `services/ingest/` |
| Design | sections 2.6, 3.1, 3.3, 7.4, 14 |
| Enforcement | **EP1** |

## What it must do

1. Apply the record-table migrations the compiler generated (numbered, additive), under an advisory lock.
2. Read each data product from the landing volumes (global reference pack, regional pack) as its contract
   says.
3. Map rows to ontology terms; validate them against the compiled data checks; resolve entities by their
   platform id: an id a row refers to must exist in the class table the mapping names. This build has no
   identifier crosswalk; the invented ISIN and LEI values are plain properties.
4. Tag every row: `walls` (a set, from the product's wall rule), `residency`, `valid_from`, `valid_to`,
   `known_at`, `recorded_at`, `source`.
5. For a derived data product, compare its wall rule with the tags of the inputs declared in its lineage.
6. Append rows as `ingest_writer` (INSERT only). Put rows that fail validation or tagging into the quarantine.
7. Post lineage, quality and freshness results to the catalog; write run events to the audit trail.
8. Be safe to run again: a second run of the same data adds nothing.

## What it must refuse

- A row with no wall tag or no residency tag; there is no default to "no wall".
- A wall that is not registered; a residency that is neither GLOBAL nor this cell's region.
- A derived product whose wall rule is weaker than the tags of its declared inputs.
- An internal-domain product whose rule yields "no wall" without `public_approved_by` in its contract.
- A row that breaks a compiled data check (it goes to the quarantine, never to the record tables).
- An update or a delete of an existing row: a restatement is a new row with a later `known_at`.
- A run when the audit event cannot be written.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| ING-01 | L2 | Ingest the demo data products of the EU cell | Row counts per table equal the generators' manifests; every row has all seven tags | EP1 |
| ING-02 | L2 | A product whose contract has no wall rule | The whole product is refused before any row is written | EP1, "no default to public" |
| ING-03 | L2 | A row whose wall rule yields a wall that is not registered | Row refused to the quarantine with the reason | EP1 |
| ING-04 | L2 | Offer the one US-resident row to the EU cell | Refused by ingestion; and when written directly as `ingest_writer` (bypassing the code), refused by the database constraint | EP1, residency |
| ING-05 | L2 | A derived product (factor exposures) declares holdings behind `M-EU-001` as input, with the rule "no wall" | Refused: weaker than its inputs | fix D4 |
| ING-06 | L2 | The same product with the rule "walls of the mandate" | Accepted; each row carries its mandate's wall | fix D4 |
| ING-07 | L2 | A derived row declared from two mandates (a fixture product with a `rows` wall rule; the demo data has no such row) | Stored with both walls in `walls` | fix D2 |
| ING-08 | L2 | An internal product with rule "no wall", without and with `public_approved_by` | Without: refused. With: accepted | fix D4 |
| ING-09 | L2 | A row breaking a compiled shape check (a missing required property) | Quarantined; absent from the record tables; counted in the run event | drawing 01 "map + validate; quarantine" |
| ING-10 | L2 | Restate the 4.0% figure as 4.2% with a later `known_at` | A second row is appended; the first is unchanged | point-in-time |
| ING-11 | L2 | As `ingest_writer`, try UPDATE and DELETE on a record table | Refused by the trigger | design 3.1 |
| ING-12 | L2 | Run the same load twice | The second run appends nothing | design 7.4 |
| ING-13 | L2 | Entity resolution by platform id: a relation whose `from` end or `to` end names an id that exists in no version of the class table, one that exists only in an earlier line of the same file, and one written by the same line | The first is quarantined with `unresolved_entity`; the other two are accepted | drawing 01 entity resolution |
| ING-14 | L2 | Read the quarantine as `builder_reader` and as `steward_ro` | Refused or empty: the quarantine is all-walls data | fix B3 |
| ING-15 | L1 | The audit client fails | No row is written | audit rule |
| ING-16 | L2 | Check what was posted to the (fake) catalog | One lineage event per product run, with declared inputs; quality and freshness results | drawing 01 catalog |
| ING-17 | L2 | Apply migrations twice; start two `ingest-batch` containers at once | Each migration applies once | fix C6 |
| ING-18 | L2 | Add a new class to the ontology fixture and regenerate | A new numbered migration adds a table; existing data is untouched | fix C6 |
| ING-19 | L4 | From the `ingest-batch` container, try to reach `serving-db`, an agent, the internet | No route | design 7.2 |
| ING-20 | L2 | Every member of every `walls` value in the record tables | Is a registered wall; the empty set appears only on products whose contract allows it | fix D2 |

## Test data

- The generated landing packs (fixed seed) and their row-count manifests.
- Fixture products for each refusal: no rule, unknown wall, wrong residency, weaker derived rule.
- A PostgreSQL with `IFP_DB_ROLE` of the record server.

## How to run

```
docker compose build python-base
docker build --target test services/ingest
docker compose -f services/ingest/compose.test.yaml -p ifp-test-ingest run --rm test
```
