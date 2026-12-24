# deploy/db - first-start scripts of the database servers

One folder per server kind. The image `ifp/postgres` copies all of them and runs the folder
named by `IFP_DB_ROLE`, once, on the first start of an empty volume
(see `deploy/images/postgres/README.md`).

Each folder holds:

- `env.required`: the environment variables the scripts need, one per line. The entrypoint
  refuses to start when one is empty.
- `NN_name.sql`: the scripts, run in name order as the superuser, with `ON_ERROR_STOP`.

A variable reaches the SQL as a psql variable: drop the prefix `IFP_`, lower-case the rest.
`IFP_PW_RECORD_OWNER` is `:'pw_record_owner'`. `IFP_REGION` is `:'region'`.

These scripts make roles, databases, schemas and grants. They make no tables. Tables come
from migrations of the services that own them. Source of the names:
`docs/contracts/data-model.md`, sections 1, 2.1, 3.1, 4, 6 and 7.

## The kinds

| Folder | Database(s) | Roles (sign-in unless noted) | Schemas |
|---|---|---|---|
| `identity` | `keycloak` | `keycloak` (owner) | Keycloak makes its own tables in `public` |
| `record` | `record` | `record_owner` (owner), `ingest_writer`, `tick_writer`, `builder_reader`, `steward_ro`, `steward_allwalls` | `ctl`, `rec`, `ts`, `quarantine`, `stw` |
| `serving` | `serving` | `builder`, `build_verifier`; no sign-in: `build_admin`, `build_owner`; later one reader role per live build | `ctl`, then one schema per build |
| `live` | `live` | `live_owner` (owner), `live_writer`, `live_reader` | `live` |
| `platform` | `registry`, `catalog`, `session`, `ask` | for each database an `_owner` and an `_app` role, for example `registry_owner`, `registry_app` | `reg`, `cat`, `ses`, `ask` |
| `audit` | `audit` | `audit_owner` (owner), `audit_writer` | `aud` |
| `portal` | `portal` | `portal_owner` (owner), `portal_app` | `public` (Django's tables) |

Rules that hold for every kind:

- `PUBLIC` may not connect to any database, also not to `postgres` or `template1`. A role
  connects only where it was granted `CONNECT`.
- Owner roles run migrations. App, writer and reader roles get their table rights from those
  migrations, not here.
- Kind `record`: every sign-in role has `statement_timeout` 60 s, and the database carries the
  setting `ifp.region` (`EU` or `US`).

## Kinds `audit`, `record`, `serving`, `portal`, `live` and `platform`: the superuser signs in through the local socket only

`audit/02_superuser_local_only.sql` takes the password from the superuser as the last step of
the first start (`ALTER ROLE ... PASSWORD NULL`). The image's `pg_hba.conf` asks every
network connection for a password, so the superuser can no longer sign in over the network,
whatever password is tried (`docs/test-plans/db-audit.md`, DBA-04). `record/02_superuser_local_only.sql` does the same
on `record-db-<cell>` (`docs/test-plans/db-record.md`, DBR-04).
`serving/03_superuser_local_only.sql` does the same on `serving-db-<cell>`
(`docs/test-plans/db-serving.md`, DBS-04).
`portal/02_superuser_local_only.sql` does the same on `portal-db-<cell>`
(`docs/test-plans/db-portal.md`, DBO-04; tested in `portal/api/checks/l2.sh`).
`live/02_superuser_local_only.sql` does the same on `live-db-<cell>`
(`docs/test-plans/db-live.md`, DBL-04; tested in the build of `ifp/postgres`, case 46, and in
`services/tick-ingest/checks/l2.sh`).
`platform/02_superuser_local_only.sql` does the same on `platform-db-<cell>` (branch 39;
`docs/test-plans/db-platform.md`, DBP-04; tested in the build of `ifp/postgres`, case 47, and in
the L2 suites of `services/registry-api` and `services/catalog-api`).
`docker compose exec audit-db-<cell> psql -U postgres` still works: the local socket is
trusted, and so is the loopback address inside the container (`psql -h 127.0.0.1`, as the check
scripts use on `platform-db-<cell>`). `POSTGRES_PASSWORD` of `audit-db-<cell>`,
`record-db-<cell>`, `serving-db-<cell>`, `portal-db-<cell>`, `live-db-<cell>` and
`platform-db-<cell>` is still required by the entrypoint and is not used after the first start.
The other kind, `identity`, keeps the superuser's password.

Kind `live`: the table `live.latest_value`, its row-level security and its rights come from the
migrations of `services/tick-ingest/migrations/`, applied as `live_owner` when `tick-ingest`
starts (`docs/contracts/data-model.md`, section 4).

The tables of schema `aud`, the triggers that refuse UPDATE, DELETE and TRUNCATE, and the
rights of `audit_writer` (SELECT and INSERT; UPDATE of four columns of `aud.subject_key`,
which is the erasure) come from the migrations of `services/audit-service/migrations/`,
applied as `audit_owner` when `audit-service` starts.

## Kind `serving`: the three build functions

`serving/02_build_functions.sql` installs the functions of `docs/contracts/data-model.md`,
section 3.1. They are part of the server set-up, not tables, so they are made here.

| Function | Who may call it | What it does |
|---|---|---|
| `ctl.lock_build(build_schema text, reader_password text)` | `builder` | Gives the schema and everything in it to `build_owner`, takes every right from `builder`, and makes the reader role of the build. |
| `ctl.drop_build(build_schema text)` | `builder` | Drops the schema and its reader role. |
| `ctl.list_builds()` | `builder` | Lists the build schemas, whether each is locked, and its reader. |

All three run with the rights of `build_admin` (`SECURITY DEFINER`) and a fixed
`search_path`. `builder` itself cannot create roles.

`lock_build` refuses: a name that is not a build id, a schema that does not exist, a schema
already locked or not owned by `builder`, a schema that holds a function, a reader that
already exists, and a reader password shorter than 20 characters.

A reader role is named `r_` plus the hex part of the build id. It can sign in, has at most
8 connections, reads only, has a 30 second statement limit, and its `search_path` is its own
schema. Because of that `search_path`, a query that uses a pgvector operator must write it
with its schema, for example `OPERATOR(public.<=>)`.

## Changing these files

These scripts run only on an empty volume. After a change, reset the volumes
(`docker compose down -v`) and run the test stage of `ifp/postgres`:

```
docker build -f deploy/images/postgres/Dockerfile --target test .
```
