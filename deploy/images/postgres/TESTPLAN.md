# Test plan: ifp/postgres

The tests are in `tests/run-tests.sh`. They run inside the image while the stage `test` is
built:

```
docker build -f deploy/images/postgres/Dockerfile --target test .
```

The script starts a real server for each kind, with test passwords, exactly as a container
start does. Passwords are checked over a network address, not over loopback, because
PostgreSQL trusts loopback without a password. The numbers below are the numbers the script
prints.

## What it must do

Cases 1 to 9 run once for each of the seven kinds.

| # | Case |
|---|---|
| 1 | A first start reaches healthy: the contract's health check passes. |
| 2 | The marker file exists and names the kind. |
| 3 | The server holds exactly the roles, databases and schemas of the kind. Every sign-in role signs in with its password to its own database. |
| 5 | Kind `record`: the database setting `ifp.region` is the value of `IFP_REGION`. |
| 6 | Kind `record`: sign-in roles have a 60 second statement limit. |
| 7 | Kind `portal`: `portal_owner` can create a table in schema `public`. |
| 9 | A restart reaches healthy again, does not run the first-start scripts again, and the roles, databases and schemas are unchanged. |
| 10 | Kind `serving`: the extension `vector` exists in database `serving`. |
| 11 | The builder creates a build schema with a table and a vector column. |
| 12 | `ctl.list_builds()` shows the new build, unlocked, without a reader. |
| 16 | `ctl.lock_build` locks the build. |
| 17 | After the lock the schema and its table belong to `build_owner`. |
| 23 | The reader role signs in and reads its table without naming the schema. |
| 27 | The reader has connection limit 8, read-only by default, and a 30 second statement limit. |
| 28 | `build_verifier` reads the locked build. |
| 30 | `ctl.list_builds()` shows the build locked, with its reader. |
| 34 | `ctl.drop_build` removes the schema and the reader. |
| 35 | After the drop neither the schema nor the reader exists. |

## What it must refuse

| # | Case |
|---|---|
| 3 | A sign-in role cannot connect to a database of another role. Nobody connects to `postgres` or `template1` without being the superuser. |
| 4 | A wrong password is refused. |
| 8 | Kind `portal`: `portal_app` cannot create a table in schema `public`. |
| 13 | `lock_build` refuses a malformed build id. |
| 14 | `lock_build` refuses a build that does not exist. |
| 15 | `build_verifier` may not execute `lock_build`. |
| 18 | After the lock the builder cannot insert. |
| 19 | After the lock the builder cannot read. |
| 20 | After the lock the builder cannot drop the schema. |
| 21 | After the lock the builder cannot add a table. |
| 22 | `lock_build` refuses a build that is already locked. |
| 24 | The reader cannot write. |
| 25 | The reader cannot create a table. |
| 26 | The reader cannot call the build functions. |
| 29 | `build_verifier` cannot write to a build. |
| 31 | The builder cannot create a role itself. |
| 32 | `lock_build` refuses a build that holds a function. |
| 33 | `drop_build` refuses a malformed build id. |
| 36 | After the drop the reader cannot sign in. |
| 40 | No `IFP_DB_ROLE`: the server does not start (exit 64) and nothing is written. |
| 41 | An unknown `IFP_DB_ROLE`: exit 64. |
| 42 | A missing role password: exit 64, the message names the variable, nothing is written. |
| 43 | A `record` server with a wrong `IFP_REGION`: exit 64. |
| 44 | Data without the first-start marker: exit 65, and the health check reports not ready. |
| 45 | Data of another server kind: exit 66. |
| 46 | Kind `live`: the superuser cannot sign in over the network, not even with its password (`deploy/db/live/02_superuser_local_only.sql`; `docs/test-plans/db-live.md`, DBL-04). |
| 47 | Kind `platform`: the superuser cannot sign in over the network, not even with its password, neither to `postgres` nor to `registry` (`deploy/db/platform/02_superuser_local_only.sql`; `docs/test-plans/db-platform.md`, DBP-04; branch 39). |

Measured run, branch 39 (Docker Desktop, Windows): `ifp/postgres tests: 259 passed, 0 failed`,
the build 54 s; cases 46 and 47 ok.

## Checked by hand (not in the build)

| # | Case | Command |
|---|---|---|
| 50 | A container with a named volume at `/var/lib/postgresql` and the command `postgres -c max_connections=200` becomes healthy, shows `max_connections` 200, and is healthy again after `docker restart`. | `docker run -d -e IFP_DB_ROLE=serving -e POSTGRES_PASSWORD=... -e IFP_PW_BUILDER=... -e IFP_PW_BUILD_VERIFIER=... -v <volume>:/var/lib/postgresql --health-cmd "pg_isready -U postgres -d postgres" ifp/postgres postgres -c max_connections=200` |

## Not tested

- Many connections at once, large data, and crash recovery*.
- An upgrade of the PostgreSQL major version on an existing volume*.
