# portal (API): the Django back end

This folder holds the image `ifp/portal`. It signs people in against Keycloak, keeps their web
session, and offers the API under `/api/v1/` that the React application calls. Every request about
data goes to `ask-service-<cell>` with the person's exchanged token; the portal relays the answer
and keeps only pointers. It holds no session token, has no route to data, decides nothing about
access, and stores nothing a person types.

Contract: `docs/contracts/api/portal.md`. Tables: `docs/contracts/data-model.md`, section 7.
Test plans: `docs/test-plans/portal-backend.md` (PRT), `docs/test-plans/db-portal.md` (DBO);
the cases and measured runs of this folder are in `TESTPLAN.md`. The committed OpenAPI document
is `portal/api-contract/portal.openapi.json`.

## How it runs

One image, two containers. `IFP_SERVICE` says which one. The image has one start command,
`python -m portal`:

| `IFP_SERVICE` | What happens |
|---|---|
| `portal` | Reads its settings and its three key files (a missing one stops the start), then serves on port 8000 with Uvicorn (`portal.asgi:application`, through `ifp_common.serve`: exit code 0 on SIGTERM). |
| `portal-migrate` | Waits for the database (up to 120 seconds), takes the advisory lock 7314022, runs the Django migrations, gives `portal_app` its rights on the tables, exits 0. Two jobs started together: the second waits, then applies nothing. No key files. |

Both run as user 10001 with a read-only root file system. The image declares no volume.

`python manage.py <command>`: `migrate --noinput`, `export_openapi_schema --output <file>`,
`purge_sessions` (contract, section 13).

## The apps (contract 4.1)

| Package | Owns | Does |
|---|---|---|
| `portal` | - | settings, URLs, the NinjaAPI, the start command |
| `core` | - | error shape, request id, `Cache-Control: no-store`, one log line per request, 413 over 64 KiB, `/healthz`, `/readyz`, the two management commands |
| `accounts` | `accounts_websession` | sign-in, callback, sign-out, `GET /api/v1/me`; the CSRF and session middleware; token encryption (AES-256-GCM), refresh and exchange |
| `contexts` | `contexts_lastcontext` | relays the contexts, adds `last_used`; remembers the last one |
| `ask` | - | create a turn, the event stream relay, cancel, read a turn |
| `conversations` | `conversations_conversation`, `conversations_turnpointer` | the index: pointers and the generated title |
| `feedback` | `feedback_feedback` | a rating and a category passed to ask-service (`POST /v1/turns/{id}/feedback`), then one row per person and turn, a newer one replacing the older (branch 32) |
| `library` | `library_pin` | pins: pointers to the person's own turns, listed with the conversation's generated title (branch 32) |
| `stewardship`, `oversight` | - | `/api/v1/steward|oversight/<rest>`: the path is checked, then relayed to ask-service path for path (branch 31) |
| `platform_client` | - | the ONLY module that calls out: `ask.py` (assertion + exchanged token on every call) and `keycloak.py` (Authlib for the PKCE pair and the sign-in address; the token calls) |

A test fails if another module imports an HTTP client library (`tests/test_static.py`, PRT-15).

## Sign-in, cookies, CSRF (contract 5)

1. `GET /api/v1/auth/login?next=/ask` - 302 to
   `KEYCLOAK_ISSUER/protocol/openid-connect/auth?response_type=code&client_id=...&redirect_uri=<PORTAL_PUBLIC_URL>/api/v1/auth/callback&scope=openid&state&nonce&code_challenge&code_challenge_method=S256`
   (`&prompt=login` with `fresh=1`). The sign-in in progress (state, nonce, PKCE verifier, next, the
   time) is sealed with `token-enc.key` into the cookie `ifp_<cell>_login` (Path `/api/v1/auth`, 600 s).
2. Keycloak sends the browser to `/api/v1/auth/callback?code&state`. The portal swaps the code at
   `KEYCLOAK_INTERNAL_URL` (client secret as HTTP Basic, the PKCE verifier), checks the ID token
   (signature, `iss`, `aud`, `nonce`, `exp`) and drops it, stores the access and refresh tokens
   encrypted (AES-256-GCM, associated data `<session_key>:<column>`), and answers 302 to `next`
   with the session cookie and a new CSRF cookie. Failures: 302 `/signin?error=sign_in_expired |
   sign_in_failed | sign_in_not_configured | identity_unavailable`.
3. Cookies: `ifp_<cell>_session` = 32 random bytes as base64url (only its SHA-256 is stored;
   HttpOnly, SameSite=Lax, Path=/api, Max-Age=28800); `ifp_<cell>_csrf` = Django's CSRF token
   (readable by the page, Path=/). No Domain; `Secure` with `COOKIE_SECURE=true`.
4. Every POST, PUT, PATCH, DELETE under `/api/` needs `X-CSRFToken: <CSRF cookie>`; an `Origin`
   header, when present, must equal `PORTAL_PUBLIC_URL`. Otherwise 403 `csrf_failed`.
   `GET /api/v1/me` always sets the CSRF cookie.
5. Before every call to ask-service: refresh if the access token ends within 30 s (row lock), then
   the token exchange (`audience=PLATFORM_AUDIENCE`, `scope=ifp-aud-platform-<cell>`), used for that
   one call. `invalid_grant` ends the web session (401); Keycloak away or the client refused: 503
   `identity_unavailable`, the session is kept. ask-service's 401 `keycloak_token_invalid`: refresh,
   exchange, repeat once.
6. `POST /api/v1/auth/logout` deletes the web session, then ends the Keycloak sign-in session from
   the server with the refresh token (both portals).

Idle 30 minutes or 8 hours after sign-in: the row is deleted, the cookie cleared, 401.

## The API

`portal/api-contract/portal.openapi.json` lists every path, body and answer. In short:

| Path | |
|---|---|
| `GET /healthz`, `/readyz`, `/api/healthz`, `/api/readyz` | no session. `readyz` checks `portal_db`, `keycloak` (JWKS), `ask_service` (its `/readyz`); `local_model` only reported |
| `GET /api/v1/auth/login`, `GET /api/v1/auth/callback`, `POST /api/v1/auth/logout`, `GET /api/v1/me` | sign-in (no session needed) |
| `GET /api/v1/contexts`, `PUT /api/v1/contexts/last`, `GET /api/v1/contexts/{id}/suggestions` | contexts |
| `POST /api/v1/turns`, `GET /api/v1/turns/{id}`, `GET /api/v1/turns/{id}/events`, `POST /api/v1/turns/{id}/cancel` | asking |
| `GET /api/v1/conversations`, `GET|PATCH /api/v1/conversations/{id}` | the index |
| `PUT /api/v1/turns/{id}/feedback` | the body checked (rating and category only, one of the five pairs), passed to ask-service; on its 200 one row per person and turn is kept; its errors are passed on and nothing is stored |
| `GET /api/v1/library/pins`, `PUT|DELETE /api/v1/library/pins/{id}` | the person's pins, from the portal's own index (404 without a pointer of this person); no call to the platform |
| `/api/v1/steward/<rest>`, `/api/v1/oversight/<rest>` | built in branch 31 (`stewardship/relay.py`): path checked on the raw path (404 outside the allowed set), then GET, POST, DELETE relayed to ask-service unchanged (query string, body, the portal's assertion and the exchanged token; `RELAY_TIMEOUT_SECONDS`); the answer unchanged; nothing stored. One view per method, so each has its own operationId (`stewardship_api_steward_get`, ...): the web client needs no renaming |
| `GET /api/openapi.json` | the document, with a session; `/api/docs` only with `PORTAL_DEV_DOCS=true` |

Errors always have `{"error": {"code", "message", "audit_ref"}}`. The portal's own codes:
`unauthenticated` 401, `csrf_failed` 403, `not_found` 404, `method_not_allowed` 405,
`payload_too_large` 413, `validation_failed` 422, `internal_error` 500, `not_implemented` 501,
`identity_unavailable` / `ask_service_unavailable` / `portal_db_unavailable` 503. Everything else
is ask-service's answer, passed on unchanged (status and body).

## The event stream (contract 8)

`GET /api/v1/turns/{id}/events` opens `GET /v1/turns/{id}/events` at ask-service with a fresh
exchanged token and relays the bytes as they arrive (Uvicorn sends each chunk at once; no
compression, no buffering): `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control:
no-store`, `X-Accel-Buffering: no`. Resume: `Last-Event-ID` (wins) or `?after=<seq>`; the number
goes upstream as `Last-Event-ID` and `?after`. At `done` the pointer's status and receipt are
written and the response ends. The upstream silent for `STREAM_SILENCE_SECONDS` (45), broken, or
ended without `done`: one `error` event without `id:` (`stream_interrupted`, `fatal` false), then
the end; the browser reconnects and resumes. The browser going away closes the upstream stream;
the run goes on.

## For branch 23 (the React web)

- Generate the typed client from `portal/api-contract/portal.openapi.json` (OpenAPI 3.1; schema
  names such as `TurnRequest`, `TurnCreated`, `TurnRead`, `ContextList`, `Me`, `ErrorBody`).
- Start with `GET /api/v1/me`: it sets the CSRF cookie and says `signed_in`. To sign in, send the
  browser (a full page load, not fetch) to `/api/v1/auth/login?next=<path>`; after Keycloak it
  lands on `next`. A sign-in failure lands on `/signin?error=<code>`.
- Send every POST, PUT, PATCH, DELETE with `X-CSRFToken: <value of cookie me.csrf.cookie>` and
  `credentials: "same-origin"`. The session cookie is HttpOnly: the page never sees it, and no
  token ever reaches the page.
- A turn: `POST /api/v1/turns` (201 with `turn_id`, `route`, `title`, `events_url`), then
  `new EventSource(events_url)`; close it after `done` (otherwise the browser reconnects). An
  `error` event without `id` (`stream_interrupted`) is not fatal: let EventSource reconnect, it
  sends `Last-Event-ID` itself. Then `GET /api/v1/turns/{id}` for the stored answer.
- Any 401 `unauthenticated`: show the sign-in. 403 `fresh_sign_in_required` (later branches):
  `/api/v1/auth/login?fresh=1&next=<path>`.

## For branch 24 (the front door)

What `edge` must forward to this service (the current `deploy/images/edge/Caddyfile` does it already):

- `:8080/api/*` to `portal-eu:8000`, `:8081/api/*` to `portal-us:8000`: method, path, query and
  body unchanged; the `Host` header unchanged (`localhost:8080`, which the portal accepts; the
  callback address is built from `PORTAL_PUBLIC_URL`, not from the Host).
- Streaming: no buffering and no compression on `/api/*` (`flush_interval -1`), no read time limit
  shorter than the stream (keep-alive every 15 s); the portal sets `X-Accel-Buffering: no`.
- Remove from every browser request: `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval`,
  `X-IFP-Remote-Authorization`, `X-IFP-Request-Id`, `X-Forwarded-*`, and the other cell's
  `ifp_<other>_*` cookies. Keep `Cookie`, `Origin`, `X-CSRFToken`, `Last-Event-ID`, `Content-Type`.
- Body limit at least 64 KiB (the portal answers 413 above it; edge allows 1 MiB).
- `:8082` forwards only `/realms/ifp/*` and `/resources/*` to Keycloak, with the portal cookies
  removed. `welcome` polls `http://edge:8080/api/readyz` (host `edge` is allowed).
- Pages: `/signin` and every other non-`/api/` path are the React build's (`try_files ... /index.html`).

## Settings

Environment variables only (`portal/config.py`). Wiring (from `topology.yaml`): `IFP_CELL`,
`IFP_REGION`, `IFP_SERVICE`, `PORTAL_PUBLIC_URL`, `PORTAL_DB_HOST`, `PORTAL_DB_NAME`,
`PORTAL_DB_USER`, `IFP_PW_PORTAL_APP` (`portal-migrate`: `IFP_PW_PORTAL_OWNER`), `ASK_URL`,
`KEYCLOAK_ISSUER`, `KEYCLOAK_INTERNAL_URL`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`,
`PLATFORM_AUDIENCE`, `SESSION_COOKIE_NAME`, `CSRF_COOKIE_NAME`, `COOKIE_SECURE`. Built-in
defaults: `SESSION_IDLE_SECONDS` 1800, `SESSION_MAX_SECONDS` 28800, `PORTAL_QUESTION_MAX_CHARS`
2000, `PORTAL_CELL_LINKS` `eu=http://localhost:8080,us=http://localhost:8081`,
`PORTAL_ALLOWED_HOSTS` `localhost,127.0.0.1,edge,portal-<cell>`, `ASK_TIMEOUT_SECONDS` 10,
`RELAY_TIMEOUT_SECONDS` 150, `STREAM_SILENCE_SECONDS` 45, `PORTAL_DEV_DOCS` false, `IFP_LOG_LEVEL`
info. `PORTAL_DB_ENGINE=sqlite` exists for the unit tests only.

Key files (`/run/ifp/keys/own`, written by `keys-init-<cell>`): `assertion.key`,
`django-secret.key`, `token-enc.key`. A missing or malformed one (owner, mode 0400, shape) stops
the start with a plain message. `portal-migrate` reads none.

## Logs

One JSON line per request, event `request`: method, the route pattern (never the real path, never a
query string), status, milliseconds. Further events: `sign_in`, `sign_in_failed`, `sign_out`,
`session_ended`, `token_refreshed`, `oidc_client_refused`, `identity_unreachable`,
`ask_service_unreachable`, `pointer_write_failed`, `stream_interrupted`, `csrf_refused`,
`keycloak_logout_failed`. `ids` hold `request_id`, `user_sub`, `turn_id`. Never a name, a question,
an answer, a token, a cookie value or the client secret.

## Build and test

Run from the repository root. Only Docker is needed.

```
docker build -f portal/api/Dockerfile -t ifp/portal .
docker build -f portal/api/Dockerfile --target test .                       # L1: the unit tests
docker build -f portal/api/Dockerfile --target openapi -o portal/api-contract .   # the document again
sh portal/api/checks/l2.sh            # L2: own databases, real Keycloak, strict stand-in of ask-service (ifp-t22-portal)
sh portal/api/checks/l3.sh            # L3: the slim cell, every callee real (ifp-t22)
COMPOSE="docker compose -p ifp-main" sh portal/api/checks/slice_check.sh   # the running platform
COMPOSE="docker compose -p ifp-main" sh portal/api/checks/history_check.sh # branch 32 on the running platform
```

The L1 tests use SQLite and in-process fakes of Keycloak and ask-service (`tests/fakes.py`), as
strict as the real ones. Where the base image is not built yet, add
`--build-context ifp/python-base=docker-image://ifp/python-base` after building it.

## Files

- `manage.py`, `portal/` (settings, URLs, API, start command), the apps listed above.
- `tests/`: L1 (pytest, run in the image's `test` stage).
- `l2/`: the stand-in of ask-service and the L2 suite; `compose.test.yaml`, `compose.l3.yaml`.
- `checks/`: `browser.py` (the scripted browser), `slice_check.py`, `l2.sh`, `l3.sh`, `slice_check.sh`;
  `history_check.py`, `history_check.sh` (branch 32 on the running platform).

## Choices made here

1. Authlib makes the PKCE pair, the random values and the sign-in address; the calls to Keycloak's
   token, logout and key addresses are plain httpx in `platform_client/keycloak.py`, because the
   portal's behaviour depends on Keycloak's exact answer (contract 5.4). The ID token is checked
   with PyJWT against Keycloak's keys (kept 10 minutes, read again once for an unknown key id).
2. django-ninja marks its views exempt from Django's CSRF check; the portal therefore checks CSRF
   in its own middleware with Django's own `CsrfViewMiddleware` code, for every view alike, after
   comparing `Origin` with `PORTAL_PUBLIC_URL`.
3. The event stream is the only async view. The upstream read time limit is
   `STREAM_SILENCE_SECONDS + 5` (also for the answer's headers); the relay's own silence timer of
   `STREAM_SILENCE_SECONDS` ends it first.
4. The tables of `feedback` and `library` were made in branch 22, so branch 32 added no schema
   change. Feedback has no unique key per person and turn: the portal deletes the older row and
   writes the newer one in one transaction; `GET /api/v1/turns/{id}` reads the newest. A feedback
   the platform recorded but the portal could not keep is still answered 200 (log event
   `feedback_write_failed`), as a pointer is.
5. `portal-db`'s superuser has no password after the first start (`deploy/db/portal/02_...`):
   it signs in through the local socket only (DBO-04).
