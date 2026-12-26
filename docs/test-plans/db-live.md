# Test plan - live database server

| | |
|---|---|
| Element | `live-db-<cell>`: the latest tick values, kept apart from the build tables (fix C3). Image `ifp/postgres` with `IFP_DB_ROLE` for the live server |
| Folder | `deploy/images/postgres/`, `deploy/db/`; its one table is created by the tick consumer's migration |
| Design | sections 2.5, 3.1, 7.2 |
| Enforcement | the database-level barrier for live values: row-level security by wall scope |

Cases 01 to 05 are the shared image cases (see [db-record.md](db-record.md)).

## What it must do

1. On first start create this server's roles only: `tick_writer` and a read-only role for the query API.
2. Hold one table of latest values: instrument, value, event time, receipt time, `walls`, `residency`, source.
3. Force row-level security on the reader: a row is visible only if every wall in `walls` is in the wall scope
   the query API sets for the transaction.
4. Keep only the newest value per instrument (an older tick must not replace a newer one).

## What it must refuse

- The reader role writing; the writer role reading other than what an upsert needs.
- The reader seeing anything when no wall scope is set.
- A row with missing tags, an unknown wall or a foreign residency.
- Connections from anything but the tick consumer and the agents' query API.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBL-01 | L2 | First start with an empty volume | The live roles exist; no role of another server | fix C6 |
| DBL-02 | L2 | Restart with the existing volume | Scripts do not run again | review 1 finding 1.8 |
| DBL-03 | L2 | Health check | `pg_isready` turns healthy | fix H3 |
| DBL-04 | L2 | Sign in as the superuser over the network | Refused | design 3.3 |
| DBL-05 | L2 | Server version and settings | PostgreSQL 18; a memory limit that fits a small server | fix H5 |
| DBL-06 | L2 | As the reader with no scope set | No rows | fix C3 |
| DBL-07 | L2 | As the reader with scope {} (no wall); with {`M-EU-001`} | Rows behind no wall; plus rows behind `M-EU-001` | fix C3, D2 |
| DBL-08 | L2 | As the reader with scope {`M-EU-001`}: the private quote behind `M-EU-002` | Hidden | walls |
| DBL-09 | L2 | As the reader: INSERT, UPDATE, DELETE; switch off row-level security | Refused | least privilege |
| DBL-10 | L2 | As `tick_writer`: upsert a newer value, then an older one | The newer stays | point-in-time |
| DBL-11 | L2 | As `tick_writer`: a row with `walls` NULL; with residency of the other cell | Refused | EP1 |
| DBL-12 | L4 | From `serving-db`'s clients (the builder, the query API instances), the portal, an agent, `systems-query`: connect to `live-db` | No route | fix C3 |
| DBL-13 | L4 | The only containers on the live network | `live-db`, `tick-ingest`, `query-api` | design 7.2 |
| DBL-14 | L4 | Stop `live-db`; ask a question that needs no live value; one that does | The first is answered; the second is refused "live feed not running" | fix H2 |

## Test data

- Live rows behind no wall, behind `M-EU-001` and behind `M-EU-002` (marker price).

## How to run

```
docker compose build postgres
docker compose -f deploy/images/postgres/compose.test.yaml -p ifp-test-db run --rm test-live
```
