# Test plan - catalog-api

| | |
|---|---|
| Element | `catalog-api-<cell>`: the unified catalog of data products, kept thin |
| Folder | `services/catalog-api/` |
| Design | sections 2.3, 3.1, 14 |
| Enforcement | supports EP1 (lineage, quality, freshness) and fix F1 (the "synthetic" registration) |

## What it must do

1. Store, per data product: its contract (an ODCS document), owner, glossary terms, residency, wall rule,
   declared inputs (lineage), quality scores, freshness checks, and whether it is **registered synthetic**.
2. Accept lineage events (OpenLineage format) and quality and freshness results posted by ingestion and the
   builder.
3. Answer look-ups for the query API, the steward screens and the builder.
4. Carry, for every entry, the walls of what it describes, and filter every answer by the caller's wall scope.
5. Answer the builder's question "are all these source products registered synthetic?".

## What it must refuse

- A caller not on its list of allowed callers; a write from anyone but ingestion, the tick consumer and the
  builder.
- Showing an entry, a lineage edge or a freshness figure that describes data behind a wall the session does
  not hold - including its name and its existence.
- A contract document that does not match the ODCS schema, or that has no wall rule or no residency.
- An internal-domain product whose wall rule yields "no wall" and that has no `public_approved_by`.
- A lineage event naming an input product that is not registered.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| CAT-01 | L2 | Register the demo data products from their contract files | Each is stored with owner, residency, wall rule, declared inputs and the synthetic flag | drawing 01 catalog band |
| CAT-02 | L1 | Register a contract with no wall rule; with no residency; breaking the ODCS schema | Each refused with the missing part named | EP1, "no default to public" |
| CAT-03 | L1 | Register an internal-domain product whose rule yields "no wall", without and with `public_approved_by` | Without: refused. With: accepted and the approver is stored | fix D4 |
| CAT-04 | L2 | Post a lineage event from ingestion; read the lineage of the product | The run, its inputs and outputs are returned | drawing 01 lineage |
| CAT-05 | L1 | Post a lineage event naming an unregistered input | Refused | fix D4 |
| CAT-06 | L2 | Post quality and freshness results; look the product up | The latest score and the freshness against its target are returned | drawing 01 quality, freshness |
| CAT-07 | L1 | A session with scope {`M-EU-001`} lists data products and lineage | Entries about `M-EU-002` and `RL-EU-01` data are absent; lineage edges that touch them are absent; counts do not reveal them | fix B3 |
| CAT-08 | L1 | A steward session (no approval) lists everything | Walled entries appear as opaque ids only | fix B3, design 6.2 |
| CAT-09 | L1 | An approved all-walls session lists everything | All entries are shown; the read is audited | decision Q3 |
| CAT-10 | L1 | The builder asks "all synthetic?" for a set where every product is flagged; for a set with one product not flagged | Yes; no | fix F1 |
| CAT-11 | L1 | An agent's assertion, the portal's assertion, no assertion | Each refused | design 7.2 |
| CAT-12 | L1 | A write from `query-api` or `ask-service` | Refused | design 3.1 |
| CAT-13 | L2 | Glossary: look up a term | The definition and the ontology term it belongs to, with its FIBO link | decision D5 |
| CAT-14 | L2 | Start twice against the same database | Migrations apply once; `release.loaded` is written | fix C6, E2 |
| CAT-15 | L4 | Search the logs for marker values | None found | conventions: logs |

## Test data

- The data-product contract files of `data-products/`.
- One contract fixture per refusal case.
- Sessions with different wall scopes (test-signed).

## How to run

```
docker compose build python-base
docker build --target test services/catalog-api
docker compose -f services/catalog-api/compose.test.yaml -p ifp-test-catalog run --rm test
```
