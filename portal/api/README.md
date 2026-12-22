# portal (API)

**Demo branch: the paths of the one end-to-end demonstration are built.** This folder holds the
image `ifp/portal`. It signs a person in with Keycloak, keeps the web session, and passes the
demo question to `ask-service` and its answer back. Every other path under `/api/v1/` answers
501 (see "Not built in the demo branch").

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

## What is built (demo branch)

| Path | What it does |
|---|---|
| `GET /api/v1/auth/login?next=&fresh=` | 302 to Keycloak's sign-in page (authorization code, PKCE S256, `state`, `nonce` in the encrypted cookie `ifp_<cell>_login`) |
| `GET /api/v1/auth/callback` | code swap at `KEYCLOAK_INTERNAL_URL`, ID token checked (JWKS, `iss`, `aud`, `nonce`), web session created, 302 to `next`; failures 302 to `/signin?error=<code>` |
| `POST /api/v1/auth/logout` | CSRF; deletes the session, ends the Keycloak sign-in with the refresh token |
| `GET /api/v1/me` | who is signed in, cells, CSRF cookie and header names; always sets the CSRF cookie |
| `GET /api/v1/contexts` | passed through to `ask-service` `GET /v1/contexts` (wall scopes, agents, model routes) |
| `POST /api/v1/turns` | CSRF; shape checked (422), passed through to `POST /v1/turns`; adds `title` and `events_url` |
| `GET /api/v1/turns/{turn_id}/events` | the event stream of `ask-service`, relayed byte for byte (`after` / `Last-Event-ID`) |
| `GET /api/v1/turns/{turn_id}` | passed through, wrapped as `{"turn": ..., "pinned": false, "feedback": null}` |

Every call to `ask-service` carries `X-IFP-Assertion` (iss `portal`, aud `ask-service`), the
person's token exchanged for `PLATFORM_AUDIENCE` (refreshed first when it expires within 30 s;
never stored), and `X-IFP-Request-Id`. Its status and body are returned unchanged.

Web session: table `accounts_websession` (cookie stored as SHA-256 only; access and refresh
token AES-256-GCM with `own/token-enc.key`). Cookie `SESSION_COOKIE_NAME`: `HttpOnly`,
`SameSite=Lax`, `Path=/api`. CSRF: header `X-CSRFToken` equal to the cookie `CSRF_COOKIE_NAME`
(and `Origin`, when sent, equal to `PORTAL_PUBLIC_URL`), else 403 `csrf_failed`.

Key files read from `IFP_KEYS_DIR/own`: `assertion.key`, `token-enc.key` (at first use), and
`django-secret.key` (a random key is still made when it is missing).

## Not built in the demo branch

Answer 501 `not_implemented`: `PUT /api/v1/contexts/last`, `GET /api/v1/contexts/{id}/suggestions`,
`POST /api/v1/turns/{id}/cancel`, `PUT /api/v1/turns/{id}/feedback`, `/api/v1/conversations*`,
`/api/v1/library/*`, `/api/v1/steward/*`, `/api/v1/oversight/*`, `/api/openapi.json`.

Also left out: the conversation index and turn pointers (`title` is computed, not stored),
`last_used` (always false), the retry after `keycloak_token_invalid`, the cross-region second
exchange, the committed OpenAPI document, Authlib (the sign-in is written with httpx and PyJWT
from the base image), Django's own CSRF middleware (a double-submit check of the same header
and cookie), `purge_sessions`, the import test of `platform_client`. Test plan cases of
portal.md, section 14, not listed under "Build and test" are not tested.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f portal/api/Dockerfile -t ifp/portal .
docker build -f portal/api/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. They use SQLite, so they
need no database server (`tests/test_demo_path.py`: P1, P2, P4, P9, P20 to P22, P25, P29, P30, B8).

The slice check (plan branch 22) runs in a throw-away Compose project: Keycloak with the demo
realm, PostgreSQL, the portal, the front door, and the stand-ins of `ask-service` and
`session-service` in `tests/fakes/` (`tests/fakes/README.md`). The script `tests/slice/run_slice.py`
signs in as `rob.risk` on Keycloak's page, asks the demo question, reads the events and the filed
answer, and checks the refusals (no cookie, forged cookie, no CSRF header, wall scope and agent
not held, another person reading the turn, sign-out).

```
docker compose -p dpw-slice -f portal/api/compose.test.yaml run --build --rm test
docker compose -p dpw-slice -f portal/api/compose.test.yaml down -v --rmi local
```

Measured once on one machine: test stage 107 tests pass; the slice check: 31 checks pass.

## Files

- `manage.py`: the Django command line.
- `portal/__main__.py`: the start command. Serves or migrates.
- `portal/config.py`: the settings models.
- `portal/settings.py`: the Django settings module.
- `portal/api.py`, `portal/urls.py`, `portal/health.py`: the paths.
- `portal/middleware.py`: request id, host check, error bodies, request log line.
- `portal/apps.py`: the app, and the grant to `portal_app` after a migration.
- `portal/asgi.py`: the ASGI entry point.
- `portal/platform_client.py`: the only calls out (Keycloak, `ask-service`).
- `portal/accounts/`: sign-in, web session, CSRF, token refresh and exchange, `/me`.
- `portal/ask/`: contexts and turns, the event-stream relay.
- `tests/fakes/`, `tests/slice/`, `compose.test.yaml`: the slice check.
