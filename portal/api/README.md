# portal (API)

**Skeleton: a real, very small Django project.** This folder holds the image `ifp/portal`.
Today it starts, checks its settings, talks to its database, and answers the health paths.
Everything under `/api/v1/` answers 501. A later branch builds the portal in this same folder.

## What it will do

- `portal-<cell>`: the backend of the web portal. Sign-in with Keycloak, the server-side
  session, the screens' API. Its only platform address is `ask-service`.
- `portal-migrate-<cell>`: a job. It creates or upgrades the portal tables, then exits.

Source of these lines: `docs/contracts/topology.yaml`. The service contract is
`docs/contracts/api/portal.md`.

## How it runs

One image, two containers. `IFP_SERVICE` says which one this is. The image has one start
command, `python -m portal`:

| `IFP_SERVICE` | What happens |
|---|---|
| `portal` | Serves on port 8000 with Uvicorn (`portal.asgi:application`). |
| `portal-migrate` | Waits for the database (up to 120 seconds), runs the Django migrations, exits 0. |

Both run as user 10001 with a read-only root file system. Only `/tmp` can be written.

`python manage.py migrate --noinput` does the same as the job. The job is safe to run again:
the second run finds nothing to do.

## Paths

| Path | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "portal", "cell": "<cell>"}`. Does not touch the database. |
| `GET /api/readyz` | 200 `{"status": "ready", "checks": {"portal_db": true, "keycloak": true, "ask_service": true, "local_model": false}}`, or 503 with `"status": "not_ready"` when one of the first three is false. |
| `GET /readyz`, `GET /api/healthz` | The same two answers, under the other prefix. |
| anything under `/api/v1/` | 501 with the standard error body, code `not_implemented`. |
| anything else | 404 with the standard error body, code `not_found`. |

The four checks of `/api/readyz` (`docs/contracts/api/portal.md`):

| Check | How | Counts for ready |
|---|---|---|
| `portal_db` | `SELECT 1` on the portal database | yes |
| `keycloak` | `GET <KEYCLOAK_INTERNAL_URL>/realms/ifp/protocol/openid-connect/certs` answers 200 | yes |
| `ask_service` | `GET <ASK_URL>/readyz` answers 200 | yes |
| `local_model` | the check `local_model` in that answer of the ask service | no, it is shown only |

In the skeleton the ask service is a stub and has no such check, so `local_model` is false.
The welcome text prints that as `local model: not ready`.

Every answer carries the header `X-IFP-Request-Id`. Every error has the body
`{"error": {"code": ..., "message": ..., "audit_ref": null}}`. The interactive API pages
(`/api/docs`) are off.

The front door (`edge`) sends `/api/*` to this service. The `welcome` job polls
`/api/readyz` through the front door.

## Settings

Environment variables only, read in `portal/config.py` through `ifp_common.settings`.
`portal/settings.py` (the Django settings module) takes every value from there.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | `portal` or `portal-migrate`. | as named |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `PORTAL_DB_HOST` | text | Host name of this cell's portal database server. | `portal-db-<cell>` |
| `PORTAL_DB_NAME` | text | Name of the portal database. | `portal` |
| `PORTAL_DB_USER` | text | The database role: `portal_app` (portal) or `portal_owner` (portal-migrate). | as named |
| `IFP_PW_PORTAL_APP` | secret | Password of `portal_app`. Needed by `portal`. | demo default in Compose |
| `IFP_PW_PORTAL_OWNER` | secret | Password of `portal_owner`. Needed by `portal-migrate`. | demo default in Compose |

Needed by `portal` only:

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `PORTAL_PUBLIC_URL` | text | The address a browser uses for this cell's portal. | `http://localhost:8080` (eu) |
| `ASK_URL` | text | Address of this cell's ask-service. | `http://ask-service-<cell>:8000` |
| `KEYCLOAK_ISSUER` | text | The issuer written in Keycloak tokens. | `http://localhost:8082/realms/ifp` |
| `KEYCLOAK_INTERNAL_URL` | text | Address of Keycloak inside Docker. | `http://keycloak:8080` |
| `OIDC_CLIENT_ID` | text | The portal's Keycloak client in this cell. | `ifp-portal-<cell>` |
| `OIDC_CLIENT_SECRET` | secret | The secret of that client. | demo default in Compose |
| `PLATFORM_AUDIENCE` | text | The audience of the token for platform calls. | `ifp-platform-<cell>` |
| `SESSION_COOKIE_NAME` | text | Name of the session cookie. It carries the cell. | `ifp_<cell>_session` |
| `CSRF_COOKIE_NAME` | text | Name of the CSRF cookie. It carries the cell. | `ifp_<cell>_csrf` |
| `COOKIE_SECURE` | true or false | Marks cookies as HTTPS only. | `false` |

A missing or wrong setting stops the start with a plain message that names it. The exit code
is 1.

`PORTAL_DB_ENGINE=sqlite` exists for the unit tests only. No container sets it.

## What the skeleton does now

- It reads and checks every setting above. Of the sign-in settings only the two Keycloak
  addresses and `ASK_URL` are used, by the ready check.
- It answers the paths in the table above.
- It refuses a `Host` header it does not know with 400. It knows `localhost`, `127.0.0.1`,
  `edge`, `portal-<cell>` and the host of `PORTAL_PUBLIC_URL`.
- It writes one JSON log line per request (method, status, time; never the path). A good
  answer on a health path is logged at level `debug`, so it does not show by default.
- The migration job creates the tables of Django's content types (two migrations). The portal
  has no tables of its own yet.
- After each migration run the job gives the role `portal_app` the right to read and write
  the tables. The database start script (`deploy/db/portal`) only lets that role connect.
- The Django secret key is read from `<IFP_KEYS_DIR>/own/django-secret.key`. If the file is
  not there, the skeleton makes a random key for this run and logs a warning
  (`portal.django_secret_not_read`). Nothing is signed with the key yet.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f portal/api/Dockerfile -t ifp/portal .
docker build -f portal/api/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. They use SQLite, so they
need no database server. The test cases are listed in `TESTPLAN.md`.

Measured once on one machine: the serving container used 56 MB of memory after a few
requests (limit in the topology: 320 MB). Test stage: 81 tests pass.

## Files

- `manage.py`: the Django command line.
- `portal/__main__.py`: the start command. Serves or migrates.
- `portal/config.py`: the settings models.
- `portal/settings.py`: the Django settings module.
- `portal/api.py`, `portal/urls.py`, `portal/health.py`: the paths.
- `portal/middleware.py`: request id, host check, error bodies, request log line.
- `portal/apps.py`: the app, and the grant to `portal_app` after a migration.
- `portal/asgi.py`: the ASGI entry point.

## Not yet

- Sign-in with Keycloak (Authlib is not installed yet), the server-side session, CSRF.
- The portal's own tables and migrations.
- Every path under `/api/v1/`.
- Calls to `ask-service`, other than the ready check.
- The random secret key when the key file is missing: the portal branch makes the file
  required.
