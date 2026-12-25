# catalog-api

The thin catalog of one cell: data products with their contracts, owners, lineage events,
quality scores, freshness, glossary terms and the synthetic flag. Every entry carries the walls
of what it describes, and every look-up made for a person or a system is filtered by the wall
scope of the session token. It holds no business rows and nothing about rejected records.

Contract: `docs/contracts/api/catalog-api.md`. Tables: `docs/contracts/data-model.md`, 5.2.
Test plan: `docs/test-plans/catalog-api.md` (CAT-01 to CAT-15) and `docs/test-plans/db-platform.md`
(DBP-01 to DBP-12); `TESTPLAN.md` maps every case to its test.

## What it does

| Route | Caller (assertion) | What |
|---|---|---|
| `PUT /v1/owners`, `PUT /v1/glossary` | `ingest-batch` | replace the owner list or the glossary, one transaction (5.1) |
| `PUT /v1/products/{product_id}` | `ingest-batch` | register a product, idempotent: 201 new, 200 existing (5.2) |
| `POST /v1/lineage` | `ingest-batch`, `projection-builder` | one OpenLineage run event: 201 new, 200 the same again (5.3) |
| `POST /v1/products/{product_id}/quality` | `ingest-batch` | a quality score (5.4) |
| `PUT /v1/products/{product_id}/freshness` | `ingest-batch`; `tick-ingest` for `market.ticks` only | a load; an earlier time is ignored (5.5) |
| `GET /v1/source-stamps?products=a,b` | `projection-builder` | what a build copies about its sources, among them `synthetic` (5.6) |
| `GET /v1/products`, `/v1/products/{id}`, `/v1/products/{id}/lineage`, `/v1/lineage/events` | `query-api`, `systems-query`, `oversight-service`, each with a session token | look-ups, wall filter (5.7, 5.8) |
| `GET /v1/glossary`, `/v1/glossary/{term}`, `/v1/owners` | the same | no wall filter (5.9, 5.10) |

Writes need the assertion only. Reads need the assertion and a session token with audience
`catalog-api`; `oversight-service` needs a steward session (403 `steward_session_required`).

**The wall filter.** An entry is visible if every wall of the entry is among the walls of the
session's one scope, or the session is all-walls. The scope comes from the token only; a query
parameter that tries to name a scope is refused (422). An entry that is not visible does not
exist: it is left out of lists, by id it gives the same 404 `not_found` as an unknown id, a
list holds no count, and a page cursor is made from visible entries only. The lineage walk does
not go through a product the session may not see. Lineage events are filtered in SQL
(`walls <@ scope`) and again in Python.

**Registration checks** (EP1's second barrier): the body has every field of 5.2 and no other
(the first missing or wrong field is named in the message); the contract is an ODCS 3.2
document (`app/odcs/`, the schema the semantics checker uses) whose `id` is the product id and
whose `version` is `contract_version`; the owner is known; the wall rule is one of the four forms
of `generated-layout.md` 3.4 (there is no default); `walls` is sorted, empty for rule `none`
and equal to the set of a `constant` rule; then, in this order: `lineage_input_unknown`,
`weaker_wall_rule`, `public_approval_missing`, `wrong_residency`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on
SIGTERM). Runs as user 10001 with a read-only root file system; 160 MiB.

Start-up, before `/healthz` answers 200: settings, keys (`own/assertion.key` and the public key
set), migrations as `catalog_owner` under the advisory lock 7803. Then, in the background,
`release.loaded` is written to `audit-service` (tried again with a growing pause up to 30 s);
until it is written every `/v1/` route answers 503 `catalog_api_unavailable` and `/readyz`
shows `release_recorded: false`. A database that cannot be reached gives the same 503.

Of the generated files the image holds `generated/release.json` only (`generated-layout.md`, 7.1).
It holds no policy data: session tokens are checked with `ifp_common.walls.NOT_HELD`, so the
walls of the token are taken as the token states them (the token is signed by session-service).

Audit events: `release.loaded` at every start, `call.refused` when an incoming assertion fails
(the shared dependencies write it). Nothing else.

## Settings

| Variable | Kind | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | common | | `IFP_SERVICE=catalog-api`; `IFP_CELL` is `eu` or `us` |
| `PLATFORM_DB_HOST` | text | required | `platform-db-<cell>` |
| `PLATFORM_DB_PORT` | integer | `5432` | |
| `DB_NAME` | text | `catalog` | |
| `IFP_PW_CATALOG_OWNER` | secret | required | role `catalog_owner`, migrations only |
| `IFP_PW_CATALOG_APP` | secret | required | role `catalog_app`, everything else |
| `AUDIT_URL` | text | required | `http://audit-service-<cell>:8000` |

## Database

Database `catalog`, schema `cat`, made by `deploy/db/platform/` (no change in this branch).
`migrations/0001_catalog.sql` makes the six tables of `data-model.md` 5.2. The tables keep the
rules that must hold whatever the service does: a known owner, an internal product behind no
wall has a named approval, a product behind no wall has no walls, no product is its own input,
scores between 0 and 1, an event id is `<runId>:<eventType>`. `catalog_app` may replace the
owner list and the glossary; it has no DELETE or UPDATE on lineage events and scores, and no
DELETE on products.

## Command line

```
docker compose exec catalog-api-<cell> python -m app.cli products
```

One line per product: id, walls, newest score, target, last load. Exit code 0; 1 with one
sentence on stderr when the database cannot be read.

## Build and test

Run from the repository root. Only Docker is needed.

```
# L1, unit tests (no database, no network): built into the test stage
docker build -f services/catalog-api/Dockerfile --target test .
#   with a base image of another name: add --build-context ifp/python-base=docker-image://<name>

# L2, a real PostgreSQL (the platform's image and first-start scripts), real keys, an audit stand-in
services/catalog-api/checks/l2.sh
```

`checks/l2.sh` builds and starts a throw-away Compose project `ifp-t11` (`compose.test.yaml`; no
published port; another name with `L2_PROJECT=<name>`), runs every step and removes the project,
its volumes and its images. Steps: (1) the main suite; (2) the audit stand-in stopped while an
instance starts; (3) the database stopped and started; (4) a restart on the same database; (5)
the command line. `KEEP=1` leaves the project running; `checks/l2.sh down` removes it.

## Choices

1. **The contract wins over CAT-08.** The test plan says a steward without approval sees walled
   entries "as opaque ids". The contract (`catalog-api.md` 4, `oversight-service.md` 5.2) says
   such an entry does not exist for the session. The stronger rule is built: no id, no count.
2. **CAT-09 "the read is audited"** is done by `oversight-service`, which opens the approved
   all-walls session (branch 31). The catalog writes only `release.loaded` and `call.refused`
   (contract, section 6); its test checks that it writes nothing for a read.
3. **CAT-10 "all synthetic?"** is the `synthetic` field of every source stamp (5.6); the builder
   stamps a build synthetic only if all are true. No separate route.
4. **A landing file's product adds its walls** to a lineage event, and a landing file of an
   unregistered product is 422 `dataset_unknown`, as a `product:` dataset is (5.3 names only
   `product:`; a landing file holds that product's rows, so leaving its walls out would be the
   weaker reading).
5. **Strict bodies and queries.** A field or query parameter the route does not take is 422
   `validation_failed`, also a repeated query parameter. A message names a field of the
   contract, never a value of the request.
6. **`contract.version` must equal `contract_version`**, and the family must be the prefix of the
   product id. Both hold for every product of `generated/catalog/products.json`.
7. **Registration of a changed body** updates the one row (200) and keeps `registered_at`; a new
   `freshness_target_seconds` changes `cat.freshness.target_seconds`.
8. **The same lineage event id with other content** answers 200 and keeps the first event.
9. **`quality_target` of a source stamp** is the target of the newest score, null with no score
   (the target travels with the score, contract "Choices").
10. **`freshness` of a product is null until the first load**, also when a target is set;
    `stale=true` lists never-loaded products (`freshness_ok` is false without a load, 5.6).
11. **The lineage graph uses the declared inputs** (`lineage_inputs`); `builds` comes from the
    newest `COMPLETE` event of each build (`build:<projection>/<scope>` output).
12. **DBP-04 passes since branch 39**, as in registry-api: `deploy/db/platform/02_superuser_local_only.sql`
    takes the superuser's password at the end of the first start. Until then it was a strict
    expected failure.
13. **jsonschema** (and what it pulls in) is the one extra package, pinned to the versions of
    `tests/semantics/requirements.txt`.

## Only the EU cell is built and tested

The US cell runs the same image with `IFP_CELL=us`. Not built or tested in this branch: a
start with `IFP_CELL=us`, the US walls and scopes in the tests, `wrong_residency` for `EU` in
the US cell, and an L2 project for the US cell.
