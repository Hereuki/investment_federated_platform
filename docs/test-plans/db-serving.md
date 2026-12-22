# Test plan - serving database server

| | |
|---|---|
| Element | `serving-db-<cell>`: the build tables agents read, and their vectors. Image `ifp/postgres` with `IFP_DB_ROLE` for the serving server |
| Folder | `deploy/images/postgres/`, `deploy/db/`; build schemas are made by the projection builder |
| Design | sections 2.5, 3.1, 3.3, 7.6 |
| Enforcement | the database-level barrier behind EP2 and EP3: one schema and one user per build |

Cases 01 to 05 are the shared image cases (see [db-record.md](db-record.md)).

## What it must do

1. On first start create this server's roles only: the builder's working role, a **build-owner role that
   cannot sign in**, a verifier role, and the right for the builder to create per-build reader users.
2. Hold one schema per build (`b_<random id>`): tables with real primary and foreign keys, the `walls` column
   with a check "walls within this build's scope", a `chunk` table with a pgvector column, the tick slice, the
   one-row identity table, the manifest.
3. Give each build exactly one reader user (`r_<build id>`) with SELECT on its own schema only.
4. Allow 200 connections; use 256 MB of shared memory (fix C2).

## What it must refuse

- A reader user reading any other build's schema, or writing anything.
- The builder's working role changing a build after it was handed to the owner role.
- A row whose `walls` are not within the build's scope (the check constraint).
- Sign-in as the build-owner role or as a superuser from the network.
- Connections from containers not on the serving-database network - in particular the tick consumer.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBS-01 | L2 | First start with an empty volume | The serving roles exist; no role of another server | fix C6 |
| DBS-02 | L2 | Restart with the existing volume | Scripts do not run again; builds are intact | review 1 finding 1.8 |
| DBS-03 | L2 | Health check | `pg_isready` turns healthy | fix H3 |
| DBS-04 | L2 | Sign in as the superuser over the network; as the build-owner role | Refused | fix C7 |
| DBS-05 | L2 | Server settings | `max_connections` 200; shared memory 256 MB; pgvector available | fix C2 |
| DBS-06 | L2 | Create two fixture builds A and B the way the builder does; as `r_A` read A; read B | A: rows. B: refused | EP3, drawing 05 |
| DBS-07 | L2 | As `r_A`: INSERT, UPDATE, DELETE, CREATE in schema A | Refused | decision D10 |
| DBS-08 | L2 | As the builder's working role, after hand-over: alter or write a table of A; grant itself rights | Refused | fix C7 |
| DBS-09 | L2 | Before hand-over, insert into build A (scope {`M-EU-001`}) a row with walls {`M-EU-002`} | Refused by the check constraint | fix D2 |
| DBS-10 | L2 | As the verifier role (not the builder): count rows of A whose walls are not within A's scope | Zero; the verifier can read A but cannot write | fix D2 |
| DBS-11 | L2 | Vector search in `chunk` of A as `r_A`; the same query text against B as `r_A` | Results from A only; B refused | EP2 embeddings |
| DBS-12 | L2 | Read the identity row and the manifest as `r_A` | One identity row; the manifest fields are present | fix D1, E3 |
| DBS-13 | L2 | Drop build B (as the builder's retire step) | Schema, vectors and user are gone; A is untouched | design 3.1 |
| DBS-14 | L2 | Open 8 slots x 4 connections + the connections of the 3 query API instances on the serving database network (`query-api`, `systems-query`, `xregion-query`) + the builder's | Below 200; no "too many connections" | fix C2 |
| DBS-15 | L2 | As `r_A`: read table statistics of schema B | Row-count estimates may be visible: accepted and written down; no row content is | accepted weak point |
| DBS-16 | L4 | From `tick-ingest`, the portal, an agent, `ask-service`: connect to `serving-db` | No route | fix C3, design 14 |
| DBS-17 | L4 | In the running stack: every build's reader tries every other build's schema | All refused | risk 1 |
| DBS-18 | L4 | Search every build schema and its `chunk` text for the markers of walls outside its scope | None | EP2 |

## Test data

- Two fixture builds with different scopes and marker values; chunks with embeddings of the right dimension
  (384).

## How to run

```
docker compose build postgres
docker compose -f deploy/images/postgres/compose.test.yaml -p ifp-test-db run --rm test-serving
```
