# Test plan - platform database server

| | |
|---|---|
| Element | `platform-db-<cell>`: the access zone's own bookkeeping. Image `ifp/postgres` with `IFP_DB_ROLE` for the platform server |
| Folder | `deploy/images/postgres/`, `deploy/db/`; tables are created by each owning service's migrations |
| Design | sections 2.3, 3.1, 7.2 |
| Enforcement | none on business data (it holds none); it keeps each service's bookkeeping apart |

Cases 01 to 05 are the shared image cases (see [db-record.md](db-record.md)).

## What it must do

1. On first start create five databases and one role each: `registry` (registry-api), `catalog`
   (catalog-api), `session` (session-service), `ask` (ask-service), `oversight` (oversight-service).
2. Let each role connect to its own database only and create tables there (each service migrates itself).
3. Hold no question text, no answer text and no facts: turn index, sessions, approvals, builds, slots, queue,
   restrictions, catalog entries.

## What it must refuse

- A service role connecting to another service's database.
- Sign-in as a superuser from the network.
- Connections from containers that own no database here (the portal, agents, the query API, the gateway, the
  builder).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBP-01 | L2 | First start with an empty volume | Five databases and five roles exist; no role of another server | fix C6 |
| DBP-02 | L2 | Restart with the existing volume | Scripts do not run again; data is intact | review 1 finding 1.8 |
| DBP-03 | L2 | Health check | `pg_isready` turns healthy | fix H3 |
| DBP-04 | L2 | Sign in as the superuser over the network | Refused | design 3.3 |
| DBP-05 | L2 | Server version | PostgreSQL 18 | conventions |
| DBP-06 | L2 | Each role connects to its own database and creates a table | Works | fix C6 |
| DBP-07 | L2 | Each role tries to connect to each of the other four databases | Refused, 20 times | one writer per database |
| DBP-08 | L2 | Two instances of one service start their migrations at the same moment | Each migration applies once (advisory lock) | fix C6 |
| DBP-09 | L2 | A migration fails half-way | It is rolled back; the service reports not ready; the next start retries | fix C6 |
| DBP-10 | L4 | After the full suites, dump every table of the five databases and search for questions, answers and marker values | None: the turn index holds ids, owner, context and status only; the restriction list holds item ids | design 2.3 |
| DBP-11 | L4 | From the portal, an agent, `query-api`, `llm-gateway`, `projection-builder`: connect to `platform-db` | No route | design 7.2 |
| DBP-12 | L4 | The only containers on the platform-database network | `platform-db` and the five owning services | design 7.2 |

## Test data

- None beyond what each service's own tests create.

## How to run

```
docker compose build postgres
docker compose -f deploy/images/postgres/compose.test.yaml -p ifp-test-db run --rm test-platform
```
