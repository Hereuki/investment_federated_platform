# catalog-api: data products, lineage, quality, freshness, glossary

Terms used here:

- **Data product**: one named, owned set of data with a contract (what its rows look like, where
  they may live, which walls they sit behind).
- **Lineage**: which data went into which: landing file to data product, data product to
  derived data product, data products to a build.
- **Quality score**: the share of a product's rows that passed all its score-level checks, as a
  number from 0 to 1 with three decimals.
- **Freshness**: when a product was last loaded, against how often it should be.
- **Glossary**: the business terms of the ontology, with definitions.
- **Source stamp**: the few catalog values a build copies about each of its source products
  (owner, quality, freshness, synthetic).

## 1. Purpose

`catalog-api` is the catalog of one cell: it records what ingestion registers (data products,
lineage events, quality scores, freshness, glossary terms) and answers look-ups about them. Every
entry carries the walls of what it describes, and every look-up made for a person or a system is
filtered by the wall scope of the session token. It holds no business rows and nothing about
rejected records.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `catalog-api-<cell>` |
| Image | `ifp/catalog-api` (`services/catalog-api/`); holds `generated/release.json` |
| Networks | `<cell>-control`, `<cell>-platform-db` |
| Keys | `private/catalog-api/assertion.key`; the public folder |
| Waits for | `keys-init-<cell>` completed, `platform-db-<cell>` healthy |

Who may call it (`topology.yaml`, `allowed_calls`):

| Caller | Credential | Routes |
|---|---|---|
| `ingest-batch` | assertion | writes: 5.1 to 5.5 |
| `tick-ingest` | assertion | 5.5, for product `market.ticks` only |
| `projection-builder` | assertion | 5.3 (lineage of a build), 5.6 (source stamps) |
| `query-api`, `systems-query` | assertion + session | reads: 5.7 to 5.10 |
| `oversight-service` | assertion + session (steward) | reads: 5.7 to 5.10 |

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=catalog-api` |
| `PLATFORM_DB_HOST` | string | required | `platform-db-<cell>` |
| `PLATFORM_DB_PORT` | integer | `5432` | |
| `DB_NAME` | string | `catalog` | |
| `IFP_PW_CATALOG_OWNER` | string | required | role `catalog_owner`, migrations only |
| `IFP_PW_CATALOG_APP` | string | required | role `catalog_app` |
| `AUDIT_URL` | string | required | `http://audit-service-<cell>:8000` |

## 4. Rules that hold on every route

**Writes** need the assertion only and are allowed for the callers named per route.

**Reads for a person or a system** need the assertion and a session token:

| # | Check | On failure |
|---|---|---|
| 1 | assertion, caller on the route's list | codes of `tokens.md`, 1.2 |
| 2 | session token, checks 1-6 of `tokens.md`, 3.3, audience `catalog-api`. `catalog-api` does not ask whether the session is still open (the query API instance that calls it has done so) | codes of `tokens.md`, 3.3 |
| 3 | `oversight-service` only: `kind` is `steward` and `flags.steward` is true | 403 `steward_session_required` |

**The wall filter.** An entry is visible to a session if `entry.walls <@ token.walls` (every
wall of the entry is among the walls of the session's scope), or the token has `all_walls` true.
The scope is read from the token, never from a parameter. An entry that is not visible does not
exist for the caller: it is left out of lists, and asked for by id it gives 404 `not_found`.

| Entry | Its `walls` |
|---|---|
| data product | `cat.data_product.walls`: every wall its rows can sit behind (`{}` if none) |
| quality score, freshness | the walls of their product |
| lineage event | the union of the walls of its inputs and outputs |
| glossary term, owner | none: visible to every session |

Example: `internal.holdings` has walls `{M-EU-001, M-EU-002}`. A session in scope `eu-m001` does
not see it; an all-walls steward session does. `reference.issuers` has no wall and is seen by all.

## 5. API

### 5.1 `PUT /v1/owners` and `PUT /v1/glossary` - load the reference lists

Caller: `ingest-batch`. Each call replaces the whole list in one transaction (terms and owners
come from `generated/catalog/glossary.json` and `generated/catalog/products.json`).

`PUT /v1/owners` request: `{ "owners": [ { "owner": "internal-data", "name": "Internal data", "kind": "data-domain" } ] }`
(`kind`: `data-domain`, `agent-team` or `platform`). An owner still named by a product cannot be
dropped: 409 `owner_in_use`.

`PUT /v1/glossary` request:

```json
{
  "terms": [
    { "term": "ifp:Issuer", "kind": "class", "label": "Issuer",
      "other_names": ["company", "issuing company"],
      "definition": "A legal entity that issues securities.", "domain": "instruments",
      "fibo_iri": "https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/Issuer",
      "describes_person": false }
  ]
}
```

`kind`: `class`, `relation`, `property`, `attribute` (a value carried by a relation, for example
`ifp:revenueSharePct`) or `concept`. `other_names` is an array of strings and may be empty.
`fibo_iri` null means "no equivalent"; it is always null for a term that is not a class.
Response `200` for both: `{ "count": 412 }`.

### 5.2 `PUT /v1/products/{product_id}` - register a data product

Caller: `ingest-batch`. Idempotent: the same body again changes nothing.

Request (all required unless noted):

| Field | Type | Meaning |
|---|---|---|
| `family` | string | `market`, `reference`, `alternative`, `internal` or `derived` |
| `name` | string | |
| `owner` | string | must exist in `cat.owner` |
| `contract` | object | the ODCS document as JSON |
| `contract_version` | string | |
| `residency` | string | `GLOBAL`, `EU` or `US`: what this cell stores it as |
| `synthetic` | boolean | |
| `records_availability` | boolean | |
| `wall_rule` | object | the `walls` rule of `product.yaml` (`generated-layout.md`, 3.4) |
| `walls` | array of strings | every wall of this cell its rows can sit behind, sorted |
| `core_graphs` | array of strings | |
| `lineage_inputs` | array of strings | product ids |
| `public_approved_by` | string or null | |
| `freshness_target_seconds` | integer | stored in `cat.freshness.target_seconds` |

Checks made by `catalog-api` itself (the same rules ingestion applies; EP1 has two barriers):

| Check | On failure |
|---|---|
| path id equals the contract's product id; `owner` known | 422 `validation_failed` |
| every product in `lineage_inputs` is registered | 422 `lineage_input_unknown` |
| the wall rule is not weaker than the rule of any input (strength classes of `generated-layout.md`, 3.4, rule 1) | 422 `weaker_wall_rule` |
| `family` is `internal` and `wall_rule.kind` is `none`: `public_approved_by` is not empty | 422 `public_approval_missing` |
| `residency` is `GLOBAL` or this cell's region | 422 `wrong_residency` |

Response `201` (new) or `200` (existing): the product as in 5.7.

Example:

```json
{
  "family": "derived", "name": "Factor exposures", "owner": "risk-data",
  "contract": { "apiVersion": "v3.2.0", "kind": "DataContract", "id": "derived.factor_exposures", "version": "1.0.0" },
  "contract_version": "1.0.0", "residency": "EU", "synthetic": true, "records_availability": true,
  "wall_rule": { "kind": "column", "column": "mandate_id", "wall_key": "mandate" },
  "walls": ["M-EU-001", "M-EU-002"], "core_graphs": ["risk_factor_exposure"],
  "lineage_inputs": ["internal.holdings", "internal.mandates", "reference.security_master", "market.factor_returns"],
  "public_approved_by": null, "freshness_target_seconds": 86400
}
```

### 5.3 `POST /v1/lineage` - record a lineage event

Callers: `ingest-batch`, `projection-builder`. The body is one OpenLineage run event in the
standard's own shape (its camelCase names are kept; this is the one exception to the
`lower_snake_case` rule).

| Field | Required | Rule |
|---|---|---|
| `eventType` | yes | `START`, `COMPLETE` or `FAIL` |
| `eventTime` | yes | timestamp |
| `run.runId` | yes | a UUID |
| `job.namespace` | yes | `ifp.<cell>` |
| `job.name` | yes | `ingest.<product id>` or `build.<projection>.<wall scope>` |
| `inputs`, `outputs` | yes | arrays of `{ "namespace": "ifp.<cell>", "name": "<dataset>" }` |
| `run.facets.ifp_walls.walls` | no | walls to add to the event (the builder gives the walls of the build's scope) |
| `producer`, `schemaURL` | yes | as the standard requires |

Dataset names: `product:<product id>`, `landing:<product id>/<file name>`,
`build:<projection>/<wall scope>`.

Stored: `event_id` = `<runId>:<eventType>` (the same event again: 200, nothing new);
`walls` = the union of the walls of every `product:` dataset named, plus the facet's walls. A
`product:` dataset that is not registered: 422 `dataset_unknown`.
Response `201`: `{ "event_id": "0c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f:COMPLETE" }`.

Example:

```json
{
  "eventType": "COMPLETE",
  "eventTime": "2026-12-21T08:12:44Z",
  "run": { "runId": "0c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f", "facets": {} },
  "job": { "namespace": "ifp.eu", "name": "ingest.internal.holdings" },
  "inputs": [ { "namespace": "ifp.eu", "name": "landing:internal.holdings/holdings.jsonl" } ],
  "outputs": [ { "namespace": "ifp.eu", "name": "product:internal.holdings" } ],
  "producer": "https://ifp.example/services/ingest-batch",
  "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
}
```

### 5.4 `POST /v1/products/{product_id}/quality` - record a quality score

Caller: `ingest-batch`. Request:

```json
{ "measured_at": "2026-12-21T08:13:02Z", "batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
  "score": "0.950", "checks_passed": 57, "checks_failed": 3, "target": "0.980" }
```

`score` and `target` are decimal strings from `"0.000"` to `"1.000"`. `checks_passed` and
`checks_failed` count rows. Response `201`: the same object plus `product_id`. Errors: 404
`not_found` (unknown product); 409 `already_recorded` (same product and `measured_at`).

### 5.5 `PUT /v1/products/{product_id}/freshness` - record a load

Callers: `ingest-batch`; `tick-ingest` for `market.ticks` only (another product: 403
`caller_not_allowed`). Request:
`{ "last_loaded_at": "2026-12-21T08:13:02Z", "last_known_at": "2026-12-18T18:00:00Z" }`.
A value earlier than the stored one is ignored (the stored one stays). Response `200`:

```json
{ "product_id": "internal.holdings", "target_seconds": 86400,
  "last_loaded_at": "2026-12-21T08:13:02Z", "last_known_at": "2026-12-18T18:00:00Z", "freshness_ok": true }
```

`freshness_ok` = `now - last_loaded_at <= target_seconds`, computed when the answer is made.

### 5.6 `GET /v1/source-stamps` - what a build copies about its sources

Caller: `projection-builder` (assertion only; a build is not made for one person). Query:
`products` = comma-separated product ids (required, at most 100).

Response `200`. Every asked product must be registered; otherwise 422 `source_not_registered`
with no partial answer. A registered product that has no quality score yet, or no load yet, is
returned with nulls, so a product that was registered but never loaded does not stop a build:

| Missing | Fields |
|---|---|
| no quality score | `quality_score: null`, `last_batch_id: null` |
| no load | `last_loaded_at: null`, `freshness_ok: false` |

```json
{
  "items": [
    { "data_product": "internal.holdings", "owner": "internal-data", "quality_score": "1.000",
      "quality_target": "0.980", "freshness_target_seconds": 86400,
      "last_loaded_at": "2026-12-21T08:13:02Z", "freshness_ok": true,
      "synthetic": true, "records_availability": true,
      "last_batch_id": "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f", "walls": ["M-EU-001", "M-EU-002"] }
  ],
  "next_cursor": null
}
```

`quality_score` is the newest score (a string, or null); `last_batch_id` is its `batch_id`. These
are the columns of the build table `source_stamp` (`data-model.md`, 3.3), where the two nullable
values are nullable too. A fact from such a source carries `quality_score: null` in its
provenance (`tokens.md`, 4.4).

### 5.7 `GET /v1/products` and `GET /v1/products/{product_id}`

Callers: the query API instances and `oversight-service`, with a session token. Wall filter
applies.

`GET /v1/products` query: `family`, `owner`, `below_quality_target` (`true`: only products whose
newest score is below its target), `stale` (`true`: only products with `freshness_ok` false),
`limit`, `cursor`. Order: `product_id`.

One product:

```json
{
  "product_id": "alternative.esg_scores", "family": "alternative", "name": "ESG scores",
  "owner": "alternative-data", "owner_name": "Alternative data", "contract_version": "1.0.0",
  "residency": "GLOBAL", "synthetic": true, "records_availability": true,
  "wall_rule": { "kind": "none" }, "walls": [], "core_graphs": ["esg_stewardship"],
  "lineage_inputs": [], "public_approved_by": null, "registered_at": "2026-12-21T08:10:05Z",
  "quality": { "score": "0.950", "target": "0.980", "below_target": true,
               "measured_at": "2026-12-21T08:13:02Z", "checks_passed": 57, "checks_failed": 3 },
  "freshness": { "target_seconds": 86400, "last_loaded_at": "2026-12-21T08:13:02Z",
                 "last_known_at": "2026-12-18T18:00:00Z", "freshness_ok": true }
}
```

`GET /v1/products/{product_id}` returns the same plus `contract` (the ODCS document).
`quality` and `freshness` are null until the first load.

### 5.8 `GET /v1/products/{product_id}/lineage` and `GET /v1/lineage/events`

`GET /v1/products/{product_id}/lineage`: the products up and down the lineage graph, one step
each way per `depth` (query `depth`, default 3, at most 10). Products the session may not see
are left out, and an edge is given only if both ends are visible.

Example (an all-walls steward session; a session in another scope would get 404, because this
product sits behind two mandate walls):

```json
{
  "product_id": "derived.factor_exposures",
  "upstream": [ { "product_id": "internal.holdings", "depth": 1 },
                { "product_id": "internal.mandates", "depth": 1 },
                { "product_id": "market.factor_returns", "depth": 1 },
                { "product_id": "reference.security_master", "depth": 1 } ],
  "downstream": [],
  "builds": [ { "projection": "risk", "wall_scope": "eu-m001", "last_event_time": "2026-12-21T08:40:58Z" } ]
}
```

`builds` lists the builds whose newest `COMPLETE` lineage event names this product as an input;
a build is listed only if the event passes the wall filter.

`GET /v1/lineage/events` query: `product_id`, `job_name`, `run_id`, `from`, `to`, `limit`,
`cursor`. Items: `event_id`, `event_time`, `event_type`, `job_name`, `run_id`, `inputs`,
`outputs` (arrays of dataset names), `walls`. Newest first. Wall filter on `walls`.

### 5.9 `GET /v1/glossary` and `GET /v1/glossary/{term}`

Query: `domain`, `kind`, `q` (case-insensitive match in `term`, `label`, `other_names` or
`definition`),
`limit`, `cursor`. Items as in 5.1. The term in the path is written with its prefix, percent-
encoded if needed (`/v1/glossary/ifp:Issuer`). No wall filter.

### 5.10 `GET /v1/owners`

`{ "items": [ { "owner": "internal-data", "name": "Internal data", "kind": "data-domain" } ], "next_cursor": null }`.

### 5.11 How the platform operation `catalog_lookup` maps onto these routes

A query API instance offers agents one operation, `catalog_lookup` (`api/query-api.md`, 6.5),
with the parameters `kind`, `product` and `term`. It turns the answer into facts and signs the
envelope (`kind = catalog`); `catalog-api` returns plain JSON.

| `kind` | Route | Fields the facts are made from |
|---|---|---|
| `data_product` | `GET /v1/products/{product}` | `product_id`, `family`, `owner`, `residency`, `synthetic`, `contract_version` |
| `quality` | `GET /v1/products/{product}` | `quality.score`, `quality.target`, `quality.measured_at` |
| `freshness` | `GET /v1/products/{product}` | `freshness.target_seconds`, `freshness.last_loaded_at`, `freshness.freshness_ok` |
| `lineage` | `GET /v1/products/{product}/lineage?depth=1` | one fact per entry of `upstream` |
| `glossary_term` | `GET /v1/glossary/{term}` | `term`, `kind`, `label`, `definition`, `domain`, `fibo_iri` |
| `quality_below_target` | `GET /v1/products?below_quality_target=true` | per product: `product_id`, `quality.score`, `quality.target`, `quality.measured_at` |
| `stale` | `GET /v1/products?stale=true` | per product: `product_id`, `freshness.target_seconds`, `freshness.last_loaded_at`, `freshness.freshness_ok` (a product never loaded has `freshness` null: its fact has `target_seconds` and `last_loaded_at` null and `freshness_ok` false) |

Demo case `ops-q3` (`demo-world.md`): `quality_below_target` in scope `eu-public` returns exactly
one product, `alternative.esg_scores`, score `0.950`, target `0.980`.

### 5.12 Health and error codes

`GET /healthz`, `GET /readyz` (checks: `platform_db`, `release_recorded`).

| Status | Code | When |
|---|---|---|
| 403 | `steward_session_required` | `oversight-service` without a steward session |
| 404 | `not_found` | unknown, or outside the session's wall scope |
| 409 | `owner_in_use`, `already_recorded` | 5.1, 5.4 |
| 422 | `lineage_input_unknown`, `weaker_wall_rule`, `public_approval_missing`, `wrong_residency` | 5.2 |
| 422 | `dataset_unknown`, `source_not_registered` | 5.3, 5.6 |
| 503 | `catalog_api_unavailable` | `platform-db` cannot be reached, or `release.loaded` is not recorded yet |

## 6. Audit events

| Event | When |
|---|---|
| `release.loaded` | at every start, before the first request is served |
| `call.refused` | an incoming assertion fails |

Nothing else. A look-up is audited by the query API instance that asked (`query.opened` and
`query.closed`); a registration is covered by the ingestion run's own events.

## 7. Calls it makes, data it owns, start-up

| Callee | Path | When |
|---|---|---|
| `platform-db-<cell>` | SQL as `catalog_owner` | migrations at start |
| `platform-db-<cell>` | SQL as `catalog_app` | everything else |
| `audit-service-<cell>` | `POST /v1/events` | section 6 |

Data it owns: database `catalog`, schema `cat` (`data-model.md`, section 5.2):
`cat.data_product`, `cat.lineage_event`, `cat.quality_score`, `cat.freshness`,
`cat.glossary_term`, `cat.owner`. Migrations: `services/catalog-api/migrations/`, lock key `7803`.

Start-up, before `/healthz` answers 200: read keys; apply migrations. Then, in the background,
write `release.loaded`; until that succeeded every `/v1/` route answers
503 `catalog_api_unavailable` and `/readyz` shows `release_recorded: false`.

Failure behaviour:

| Dependency down | Behaviour |
|---|---|
| `platform-db` | every `/v1/` route: 503 `catalog_api_unavailable`. Ingestion then stops before it loads a row; a build fails with `dependency_unavailable`; a look-up is refused by the query API instance |
| `audit-service` | no effect once `release.loaded` is recorded |

## 8. Command line

`docker compose exec catalog-api-<cell> python -m app.cli products` prints one line per product
(id, walls, newest score, target, last load). Exit code 0.

## 9. Test plan

| # | Case | Expected |
|---|---|---|
| 1 | register the 21 demo products in lineage order, twice | 201 then 200; one row each |
| 2 | derived product before its inputs | 422 `lineage_input_unknown` |
| 3 | derived product with rule `none` over an input with rule `column` | 422 `weaker_wall_rule` |
| 4 | internal product, rule `none`, no `public_approved_by`; with it | 422 `public_approval_missing`; 201 |
| 5 | product resident in the other region | 422 `wrong_residency` |
| 6 | quality score and freshness posted; freshness with an earlier time | stored; the earlier time ignored |
| 7 | `tick-ingest` sets freshness of `market.ticks`; of `internal.holdings` | 200; 403 `caller_not_allowed` |
| 8 | lineage event twice | 201 then 200; one row; `walls` = union of the datasets' walls |
| 9 | source stamps for registered products; one unknown product in the list | 200 with one item each; 422 `source_not_registered` |
| 9a | source stamps for a product that is registered but has no score and no load (for example `market.ticks` before the first tick) | 200; `quality_score`, `last_batch_id`, `last_loaded_at` null; `freshness_ok` false |
| 10 | **barrier**: list products with a session in `eu-public` | no product with a wall is listed; `GET /v1/products/internal.holdings` gives 404 `not_found` |
| 11 | **barrier**: the same with a session in `eu-m001` | `internal.holdings` (walls M-EU-001 and M-EU-002) still not visible |
| 12 | the same with an all-walls steward session | all 21 products |
| 13 | **barrier**: lineage of a visible product with a walled upstream | the walled product and its edge are left out |
| 14 | **barrier**: lineage events of a walled build in a public session | not listed |
| 15 | read with no session token; expired; audience without `catalog-api`; token of the other cell | 401 `session_missing`; 401 `session_expired`; 403 `session_wrong_audience`; 403 `wrong_cell` |
| 16 | an agent container's assertion (`agent-risk-m001`) | 403 `caller_not_allowed` |
| 17 | `oversight-service` with an agent session | 403 `steward_session_required` |
| 18 | a write by `query-api`; a read route by `ingest-batch` | 403 `caller_not_allowed` |
| 19 | `below_quality_target=true` after the demo load | exactly `alternative.esg_scores`, `0.950` against `0.980` |
| 20 | glossary search | terms found in every scope; `describes_person` true for `ifp:ClientContact` and `ifp:Person` |
| 21 | `platform-db` down | 503 `catalog_api_unavailable` |
| 22 | start with `audit-service` down | `/healthz` 200, `/readyz` 503, `/v1/` routes 503 until `release.loaded` is written |

## Choices made here

- The scope of a read comes from the session token only; there is no scope parameter.
- A product is visible only to a scope that covers **all** its walls (`walls <@ scope`), as
  `data-model.md` states. A product spanning two mandates is therefore seen only in an all-walls
  session.
- `catalog-api` repeats ingestion's contract checks (weaker wall rule, missing public approval,
  residency) so that a faulty ingestion cannot register what it should have refused.
- Lineage events keep the OpenLineage field names; the event id is `<runId>:<eventType>`.
- A lineage event's walls are computed from the registered products it names, plus walls the
  poster adds in the facet `ifp_walls`.
- The builder's source stamps need no session token: a build is not made for one person, and the
  builder already reads the record rows of those products.
- The catalog holds no count of rejected rows; the quarantine is all-walls data and is read
  only through the all-walls steward endpoint.
- The quality target travels with each score (`cat.quality_score.target`); the freshness target
  travels with the product registration.
- Only `release.loaded` and `call.refused` are audited here.
- `GET /v1/source-stamps` answers with nulls for a registered product that has no score or no
  load yet; only an unregistered product is an error.
- `steward-query` does not call the catalog: stewards read it through `oversight-service`.
