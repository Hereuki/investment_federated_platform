# Test plan - record database server

| | |
|---|---|
| Element | `record-db-<cell>`: the system of record. Image `ifp/postgres` (PostgreSQL 18 with pgvector) started with `IFP_DB_ROLE` for the record server |
| Folder | `deploy/images/postgres/`, `deploy/db/` (first-start scripts); record tables come from `generated/` migrations applied by ingestion |
| Design | sections 2.6, 3.1, 3.3, 7.2 |
| Enforcement | the database-level barrier behind EP1 and EP2 |

All six database plans share cases 01 to 05 (the image and its first start); the rest is specific.

## What it must do

1. On first start create this server's roles and databases only (fix C6): `ingest_writer`, `tick_writer`, a
   migration role, `builder_reader`, `steward_ro`, `steward_allwalls`. No other server's roles.
2. Hold the knowledge graph as append-only tables, one per class and per relation, each row carrying `walls`
   (a set), `residency`, `valid_from`, `valid_to`, `known_at`, `recorded_at`, `source`; tick history in schema
   `ts`, partitioned by month; the quarantine.
3. Enforce in the database: tags NOT NULL; every member of `walls` a registered wall; `residency` = GLOBAL or
   this cell's region; no UPDATE or DELETE; forced row-level security for `builder_reader` keyed to a
   per-transaction wall scope; `steward_ro` sees only rows behind no wall.
4. Report healthy with `pg_isready`; use 256 MB of shared memory (fix C2).

## What it must refuse

- Sign-in as a superuser from the network; any role of another server.
- A row with a missing tag, an unknown wall or a foreign residency - whoever inserts it.
- UPDATE, DELETE and TRUNCATE on record and tick tables by any service role.
- `builder_reader` reading with no scope set (it sees nothing) or rows outside the set scope.
- `steward_allwalls` outside an approved window*.
- Connections from containers not on the record network.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBR-01 | L2 | First start with an empty volume | The record roles and database exist; roles of other servers do not | fix C6 |
| DBR-02 | L2 | Restart with the existing volume | First-start scripts do not run again; data is intact | review 1 finding 1.8 |
| DBR-03 | L2 | Health check before and after the server accepts connections | Unhealthy, then healthy | fix H3 |
| DBR-04 | L2 | Sign in over the network as the superuser; as a service role with a wrong password | Refused | design 3.3 |
| DBR-05 | L2 | Server settings | PostgreSQL 18; pgvector available; shared memory 256 MB | fix C2, conventions |
| DBR-06 | L2 | As `ingest_writer`: insert a row with `walls` NULL; with `residency` NULL | Refused by NOT NULL | EP1 |
| DBR-07 | L2 | Insert a row whose `walls` holds an unregistered wall | Refused by the check | EP1, fix D2 |
| DBR-08 | L2 | In the EU server, insert a row with residency "US" | Refused by the check | EP1, residency |
| DBR-09 | L2 | As `ingest_writer` and as `tick_writer`: UPDATE, DELETE, TRUNCATE | Refused | append-only |
| DBR-10 | L2 | As `builder_reader` with no scope set; with scope {`M-EU-001`} | Nothing; then only rows whose every wall is in the scope | EP2, fix D2 |
| DBR-11 | L2 | As `builder_reader` with scope {`M-EU-001`}: the row with walls {`M-EU-001`, `M-EU-002`} | Hidden | fix D2 |
| DBR-12 | L2 | As `builder_reader`: try to switch off row-level security or to change role | Refused | EP2 |
| DBR-13 | L2 | As `steward_ro`: read a walled row; read the quarantine | Hidden; refused | fix B3 |
| DBR-14 | L2 | As `ingest_writer`: read (SELECT) the record tables | Refused: it may only insert | least privilege |
| DBR-15 | L2 | Insert two versions of one fact with different `known_at`; query "as known on" each date | Each date returns its own version | point-in-time |
| DBR-16 | L2 | The "no overlapping periods" check on a per-entity slice with overlapping validity | Reported as a data-check failure | design 3.3 |
| DBR-17 | L2 | Tick history: insert into a month with no partition yet | A partition exists or is created by the migration; the insert succeeds | design 3.1 |
| DBR-18 | L4 | From `query-api`, `systems-query`, an Ontop slot, the portal, an agent: connect to `record-db` | No route | design 14 |
| DBR-19 | L4 | The only containers on the record network | `record-db`, `projection-builder`, `ingest-batch`, `tick-ingest`, the two steward Ontop endpoints | design 7.2 |

## Test data

- The generated record migrations; rows for each refusal; the restated figure; the two-wall row.

## How to run

```
docker compose build postgres
docker compose -f deploy/images/postgres/compose.test.yaml -p ifp-test-db run --rm test-record
```

One test Compose file serves all six database plans, with one runner per server role.
