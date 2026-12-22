# ifp/postgres

One image for every database server of the platform. It is `pgvector/pgvector:1.0.0-pg18`
plus three small things:

1. The first-start scripts of every server kind, from `deploy/db/<kind>/`.
2. An entrypoint that refuses a wrong or incomplete configuration before any data is written.
3. A guard in front of `pg_isready`, so that "healthy" is reported only after the first-start
   scripts have finished.

## Server kinds

The variable `IFP_DB_ROLE` picks the kind. Each kind has its own folder in `deploy/db/`.

| `IFP_DB_ROLE` | Used by | Makes |
|---|---|---|
| `identity` | identity-db | role and database `keycloak` |
| `record` | record-db-`<cell>` | database `record`, six roles, schemas `ctl`, `rec`, `ts`, `quarantine`, `stw` |
| `serving` | serving-db-`<cell>` | database `serving` with pgvector, four roles, three build functions |
| `live` | live-db-`<cell>` | database and schema `live`, three roles |
| `platform` | platform-db-`<cell>` | databases `registry`, `catalog`, `session`, `ask`, each with an owner and an app role |
| `audit` | audit-db-`<cell>` | database `audit`, schema `aud`, two roles |
| `portal` | portal-db-`<cell>` | database `portal`, two roles |

No tables are made here. Tables come later from migrations. The details of each kind are in
`deploy/db/README.md`.

## Settings

| Variable | Needed | Meaning |
|---|---|---|
| `IFP_DB_ROLE` | always | The server kind, one of the seven above. |
| `POSTGRES_PASSWORD` | first start | Password of the superuser `postgres`. |
| the names in `deploy/db/<kind>/env.required` | first start | One password per sign-in role, for example `IFP_PW_RECORD_OWNER`. |
| `IFP_REGION` | first start, kind `record` | `EU` or `US`. Stored as the database setting `ifp.region`. |
| `IFP_PG_MARKER` | never in Compose | Path of the marker file. Used by the tests only. |

Demo values of the passwords are defaults in the Compose files
(`docs/contracts/tokens.md`, section 7). No password is written into the image.

## What happens at start

- **First start** (empty volume). The entrypoint checks the settings. PostgreSQL makes its data
  folder. Then `00-ifp-first-start.sh` runs every `*.sql` file of the kind, in name order, with
  `ON_ERROR_STOP`. Each password reaches the SQL as a psql variable
  (`IFP_PW_RECORD_OWNER` becomes `:'pw_record_owner'`). psql reads the value from the
  environment itself, so no password is written on a command line. The marker file is written last.
- **Later starts.** The marker is there. Nothing is run again. Passwords are not changed.

The marker is `/var/lib/postgresql/ifp-first-start.done`. It holds the kind. It sits at the
top of the data volume, so it lives and dies with the data.

## Refusals (exit codes)

| Code | When |
|---|---|
| 64 | `IFP_DB_ROLE` is missing or unknown. Or, on a first start, `POSTGRES_PASSWORD` or a name of `env.required` is empty, or `IFP_REGION` is not `EU` or `US` for kind `record`. Nothing is written. |
| 65 | The volume holds a database but no marker: an earlier first start did not finish. |
| 66 | The marker names another kind than `IFP_DB_ROLE`: the volume belongs to another server. |

For 65 and 66 the fix is to remove that volume (`docker compose down -v` resets everything).

## Health check

The contract's command is `pg_isready -U postgres -d postgres`. In this image `pg_isready` is
a guard: it answers "not ready" until the marker exists, then runs the real tool against
`127.0.0.1`. Without the guard a service could connect during the short first-start phase,
before its role exists.

## How to run it

Mount one named volume at `/var/lib/postgresql`. Run the image as it is (it starts as root
and drops to user `postgres`, like the base image). The Compose files drop all capabilities
and give five back: CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID. That is what the start as
root needs to hand the data folder to `postgres` and to change user; with none the first
start fails, without DAC_OVERRIDE the second (`docs/contracts/topology.md`, section 5.6).
The root file system is read-only, with `/tmp` and `/var/run/postgresql` in memory. The base
image declares `/var/lib/postgresql` as a volume: without a named volume there, Docker makes
one without a name at every start. Extra server options go in the command, for example
`postgres -c max_connections=200`.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/postgres/Dockerfile -t ifp/postgres .
docker build -f deploy/images/postgres/Dockerfile --target test .
```

The second command starts every server kind inside the build and checks it. The cases are in
`TESTPLAN.md`.

## Measured

- Test stage: 256 checks passed, 0 failed.
- A `serving` container with a named volume was healthy about 2 seconds after start, and
  again after a restart (measured once on one machine).
- Start time and memory under load: not measured*.
