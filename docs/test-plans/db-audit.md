# Test plan - audit database server

| | |
|---|---|
| Element | `audit-db-<cell>`: the audit trail's storage, administered apart. Image `ifp/postgres` with `IFP_DB_ROLE` for the audit server |
| Folder | `deploy/images/postgres/`, `deploy/db/`; tables are created by the audit service's migrations |
| Design | sections 2.7, 3.1, 3.3 (Audit), 7.2 |
| Enforcement | the storage barrier behind the audit promise: insert-only, one writer, one network |

Cases 01 to 05 are the shared image cases (see [db-record.md](db-record.md)).

## What it must do

1. On first start create this server's roles only: a migration role and `audit_writer`.
2. Hold the hash-chained event table, the encrypted payloads and the key table.
3. Let `audit_writer` INSERT and read, and nothing else, on events and payloads. Destroying a person's key
   (erasure) is the one permitted removal: one row of the key table, by a separate statement the audit service
   runs after a two-person approval. Which database role runs that one statement is fixed by the audit branch*.
4. Hold no chain key and no payload master key: those stay in the audit service.

## What it must refuse

- UPDATE, DELETE and TRUNCATE on the event and payload tables, by any role a service can use.
- Any connection from a container other than `audit-service`.
- Sign-in as a superuser from the network.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBA-01 | L2 | First start with an empty volume | The audit roles exist; no role of another server | fix C6 |
| DBA-02 | L2 | Restart with the existing volume | Scripts do not run again; the chain is intact | review 1 finding 1.8 |
| DBA-03 | L2 | Health check | `pg_isready` turns healthy | fix H3 |
| DBA-04 | L2 | Sign in as the superuser over the network | Refused | design 3.3 |
| DBA-05 | L2 | Server version | PostgreSQL 18 | conventions |
| DBA-06 | L2 | As `audit_writer`: INSERT an event; SELECT it | Works | single writer |
| DBA-07 | L2 | As `audit_writer`: UPDATE, DELETE, TRUNCATE on events and payloads; DROP a table | Refused | tamper evidence |
| DBA-08 | L2 | Search the database's own settings, tables and catalogs for the chain key and the payload master key | Absent | design 3.3 |
| DBA-09 | L2 | Read a payload row directly | Encrypted bytes; no question, answer or marker value | decision Q5 |
| DBA-10 | L2 | Delete one person's key row as the erasure statement | The row is gone; events and payloads are unchanged; the event table still verifies | decision Q7 |
| DBA-11 | L4 | From every container except `audit-service`: connect to `audit-db` | No route | design 14 |
| DBA-12 | L4 | The only containers on the audit network | `audit-service`, `audit-db` | design 7.2 |
| DBA-13 | L4 | Stop `audit-db`; ask a question | Refused "cannot be recorded" | drawing 02 rule |
| DBA-14 | L4 | `docker compose down` (without `-v`) and up again | The chain continues from the last event; verify reports "intact" | hand-over |

## Test data

- Event and payload fixtures from the audit service's tests.

## How to run

```
docker compose build postgres
docker compose -f deploy/images/postgres/compose.test.yaml -p ifp-test-db run --rm test-audit
```
