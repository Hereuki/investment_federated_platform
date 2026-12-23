# Test plan - portal database server

| | |
|---|---|
| Element | `portal-db-<cell>`: the web application's own data, outside the enforcement boundary. Image `ifp/postgres` with `IFP_DB_ROLE` for the portal server |
| Folder | `deploy/images/postgres/`, `deploy/db/`; tables are created by Django's migrations |
| Design | sections 2.2, 3.1, 6.1 |
| Enforcement | none; its rule is about what it must **not** hold |

Cases 01 to 05 are the shared image cases (see [db-record.md](db-record.md)).

## What it must do

1. On first start create this server's one role and one database for the portal.
2. Hold: web sessions (Keycloak tokens, encrypted by the portal), the conversation index (pointers and a
   generated title), feedback (rating and category), pinned answers (pointers).

## What it must refuse / must not hold

- No answer text, no facts, no prompts, no question text, nothing a user types (fix B4).
- No readable token.
- Connections from anything but that cell's portal.
- Sign-in as a superuser from the network.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| DBO-01 | L2 | First start with an empty volume | The portal role and database exist; no role of another server | fix C6 |
| DBO-02 | L2 | Restart with the existing volume | Scripts do not run again; sessions survive | review 1 finding 1.8 |
| DBO-03 | L2 | Health check | `pg_isready` turns healthy | fix H3 |
| DBO-04 | L2 | Sign in as the superuser over the network | Refused | design 3.3 |
| DBO-05 | L2 | Server version | PostgreSQL 18 | conventions |
| DBO-06 | L2 | Apply Django's migrations as the portal role | Tables are created; a second run changes nothing | fix C6 |
| DBO-07 | L2 | List every column of every portal table | No column is meant for free text typed by a user: titles are generated, feedback is rating + category | fix B4 |
| DBO-08 | L4 | After the full browser suite, dump every table and search for the test questions, answer sentences and marker values | None | design 6.1 rule 5 |
| DBO-09 | L4 | Search the dump for token-shaped strings | None readable: stored tokens are encrypted | design 4.1 |
| DBO-10 | L4 | From `ask-service`, an agent, the other cell's portal: connect to `portal-db` | No route | design 7.2 |
| DBO-11 | L4 | The only containers on the portal-database network | `portal`, `portal-db` | design 7.2 |
| DBO-12 | L4 | Stop `portal-db` | The portal reports not ready; the platform services stay healthy | fix H2 |

## Test data

- The browser suite's activity.

## How to run

```
docker build -f deploy/images/postgres/Dockerfile --target test .   # cases 01 to 05 of the shared image
sh portal/api/checks/l2.sh                                         # DBO-01 to DBO-07 with the portal's own migrations
```

Branch 22 runs DBO-01 to DBO-07 in the portal's L2 project (`portal/api/compose.test.yaml`):
DBO-02 (restart), DBO-03 (health) and the second migration run of DBO-06 are steps of
`portal/api/checks/l2.sh`, the rest are tests of `portal/api/l2/tests/test_l2.py`. DBO-04 holds
because `deploy/db/portal/02_superuser_local_only.sql` takes the superuser's password at the end
of the first start. DBO-08 to DBO-12 are L4 (branches 35 and 36).
