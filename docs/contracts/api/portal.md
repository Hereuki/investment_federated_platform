# portal: the Django back end and the API React calls

Terms used here:

- **BFF (back end for front end)**: the web server signs the person in and keeps every token. The
  browser holds only a cookie.
- **Web session**: the portal's own server-side record behind that cookie. It is not a platform
  session and gives no right to data.
- **Sign-in token**: the Keycloak access token the portal receives for a person. The platform
  refuses it.
- **Exchanged token**: the Keycloak token the portal obtains from the sign-in token for one call
  to `ask-service`. Only this cell's platform accepts it (`tokens.md`, 2.2).
- **CSRF**: a hostile page making the browser send a request on the person's behalf. The defence
  is a header that only our own pages can set.
- **SSE (server-sent events)**: an HTTP response that stays open while the server pushes events.
- **Pointer**: an id of something the platform stores (a turn, a receipt). Never content.
- **Turn**: one question and its answer. **Conversation**: a list of turns, pinned to one working
  context and one time pair.

## 1. Purpose

`portal-<cell>` signs people in against Keycloak, keeps their web session, and offers the API
under `/api/v1` that the React application calls. Every request about data is passed to
`ask-service-<cell>` with the person's exchanged token; the portal relays the answer and keeps
only pointers. It holds no session token, has no route to data, decides nothing about access, and
stores nothing a person types.

## 2. Runs as

Copied from `topology.yaml`.

| Item | `portal-<cell>` | `portal-migrate-<cell>` (job) |
|---|---|---|
| Image | `ifp/portal` (`portal/api/Dockerfile`, `FROM ifp/python-base`) | the same image |
| Command | none in `topology.yaml`: the image starts `python -m portal`, which reads `IFP_SERVICE`. `portal`: Uvicorn with `portal.asgi:application` on `0.0.0.0:8000`, started through `ifp_common.serve` (exit code 0 on SIGTERM) | `IFP_SERVICE=portal-migrate`: the Django migration (`migrate --noinput`), then exit 0 |
| Networks | `<cell>-edge`, `<cell>-id-portal`, `<cell>-portal-db`, `<cell>-front` | `<cell>-portal-db` |
| Keys | own: yes (`/run/ifp/keys/own`), public: **no** | none |
| Waits for | `portal-db-<cell>` healthy, `portal-migrate-<cell>` completed, `keys-init-<cell>` completed | `portal-db-<cell>` healthy |
| Memory limit | 320 MiB | 256 MiB |
| Health check | `in_house` (`GET http://127.0.0.1:8000/healthz`) | none |
| Host port | none. Reached through `edge`: `http://localhost:8080` (EU), `http://localhost:8081` (US) | - |

Key files the portal reads from `/run/ifp/keys/own` (`tokens.md`, 1.4): `assertion.key` (signs
its service assertions, identity `portal`), `django-secret.key` (Django's secret key, read as
text), `token-enc.key` (encrypts stored Keycloak tokens and the sign-in cookie). It has no public
keys: it verifies no platform signature and cannot read an envelope's signature.

Who may call it: `edge` only (network `<cell>-edge`), on behalf of a browser. The portal accepts
no service assertion and no bearer token from anyone.

## 3. Settings

Wiring variables (set in `topology.yaml`):

| Variable | Example (`eu`) | Meaning |
|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | `eu`, `EU`, `portal` | common variables |
| `PORTAL_PUBLIC_URL` | `http://localhost:8080` | the address a browser uses. Builds the redirect address and the trusted origin |
| `PORTAL_DB_HOST`, `PORTAL_DB_NAME`, `PORTAL_DB_USER` | `portal-db-eu`, `portal`, `portal_app` | the portal's database. `portal-migrate` gets `PORTAL_DB_USER=portal_owner` |
| `IFP_PW_PORTAL_APP` (`portal-migrate`: `IFP_PW_PORTAL_OWNER`) | `demo-eu-portal-app` (DEMO) | database password |
| `ASK_URL` | `http://ask-service-eu:8000` | the only platform address |
| `KEYCLOAK_ISSUER` | `http://localhost:8082/realms/ifp` | the `iss` of every Keycloak token, and the base of the browser's sign-in address |
| `KEYCLOAK_INTERNAL_URL` | `http://keycloak:8080` | where the portal itself calls Keycloak |
| `OIDC_CLIENT_ID` | `ifp-portal-eu` | |
| `OIDC_CLIENT_SECRET` | `demo-portal-eu-secret` (DEMO) | |
| `PLATFORM_AUDIENCE` | `ifp-platform-eu` | the audience asked for in the token exchange |
| `SESSION_COOKIE_NAME` | `ifp_eu_session` | |
| `CSRF_COOKIE_NAME` | `ifp_eu_csrf` | |
| `COOKIE_SECURE` | `false` | `true` adds `Secure` to every cookie (production, behind TLS) |

Further settings, with defaults built into the image:

| Variable | Default | Meaning |
|---|---|---|
| `SESSION_IDLE_SECONDS` | `1800` | a web session unused for this long ends |
| `SESSION_MAX_SECONDS` | `28800` | a web session ends this long after sign-in |
| `PORTAL_QUESTION_MAX_CHARS` | `2000` | longest question accepted |
| `PORTAL_CELL_LINKS` | `eu=http://localhost:8080,us=http://localhost:8081` | the links of the cell switch on the screen |
| `PORTAL_ALLOWED_HOSTS` | `localhost,127.0.0.1,edge,portal-<cell>` | host names Django accepts (`edge` because `welcome` calls `http://edge:8080/api/readyz`) |
| `ASK_TIMEOUT_SECONDS` | `10` | time limit of a call to `ask-service` (not of an event stream, and not of the relay of 7.7) |
| `RELAY_TIMEOUT_SECONDS` | `150` | time limit of a relayed steward or oversight call (7.7). Long on purpose: a console query may take 20 seconds, and a decision that executes a restriction or an erasure up to 120 seconds |
| `STREAM_SILENCE_SECONDS` | `45` | an upstream event stream silent for this long is treated as lost |
| `PORTAL_DEV_DOCS` | `false` | `true` serves the browsable API page at `/api/docs` |
| `IFP_LOG_LEVEL` | `info` | |

## 4. The Django project

Folder `portal/api/`: `manage.py`, package `portal` (`settings.py`, `urls.py`, `asgi.py`), one
package per app below, `tests/` (pytest), `requirements.txt`, `TESTPLAN.md`, `README.md`,
`Dockerfile` (with a `test` target). Django with django-ninja (the API and its OpenAPI document)
and Authlib (the Keycloak client), served by Uvicorn. No Channels, WebSockets, Redis or Celery.
Exact versions are pinned in `requirements.txt`.

Django parts in use: `django.contrib.contenttypes` and the CSRF middleware. **Not** installed:
`django.contrib.auth`, `admin`, `sessions`, `messages`. People exist only in Keycloak; the web
session is the portal's own table.

### 4.1 Apps

| App | Owns (tables: `data-model.md`, section 7) | Responsibility |
|---|---|---|
| `accounts` | `accounts_websession` | sign-in, callback, sign-out, `GET /api/v1/me`; the session middleware; encrypted token storage, refresh and exchange |
| `contexts` | `contexts_lastcontext` | relays the working contexts `ask-service` returns; remembers the last one used |
| `ask` | - | create a turn, relay its event stream, cancel, read a turn. Each is a pass-through |
| `conversations` | `conversations_conversation`, `conversations_turnpointer` | the person's own index of conversations: pointers and a generated title |
| `feedback` | `feedback_feedback` | a rating plus a category; forwarded to `ask-service` |
| `library` | `library_pin` | pinned answers (pointers) |
| `stewardship` | - | relays `/api/v1/steward/*` |
| `oversight` | - | relays `/api/v1/oversight/*` |
| `platform_client` | - | the ONLY module that calls out of the portal: one typed client for `ask-service` (signs the service assertion, adds the exchanged token) and the Keycloak client |
| `core` | - | error shape, request id, logging, `/healthz`, `/readyz` |

A test fails if any module other than `platform_client` imports an HTTP client library.

### 4.2 What the portal stores, and what it must never store

Stored (database `portal`):

| What | Where | Note |
|---|---|---|
| the web session: person id (`sub`), display name, user name, job roles (a display copy), times | `accounts_websession` | the cookie value is stored only as its SHA-256 (column `session_key`, 64 hex characters) |
| the person's Keycloak access token and refresh token | `accounts_websession`, columns `access_token_enc`, `refresh_token_enc` | encrypted, section 5.3. The ID token is checked at sign-in and not kept; there is no column for it |
| the last working context id | `contexts_lastcontext` | an id, used only to preselect |
| conversation index: ids, context id, agent id, time pair, a generated title, archived flag | `conversations_conversation` | the title is `<agent name> - <context label> - <date>`; a person cannot edit it |
| turn pointers: turn id, sequence, status, receipt id | `conversations_turnpointer` | |
| feedback: turn id, rating, category | `feedback_feedback` | no free text exists |
| pins: turn id | `library_pin` | |

Never stored, cached, logged or written to a file, by any code path:

1. a question, an answer, a fact, an envelope, a prompt, a suggestion text, or any other text a
   person typed or the platform returned as content;
2. a session token (the portal never receives one);
3. an exchanged token (it lives in memory for the one call it was made for);
4. the client secret and the keys (they stay in the environment and the key files);
5. a response of `ask-service` (every read goes to the platform again);
6. a wall scope, region or agent treated as fact: the portal passes ids on, the platform decides.

The portal also must not: call a language model or import a model library; build a prompt; write
an audit event; verify or interpret an envelope; send any token to the browser, in a body, a
header, a cookie or an address.

## 5. Sign-in, web session, cookies, CSRF

### 5.1 Cookies

Browsers send a `localhost` cookie to every port of `localhost`, so each cell uses its own names.
`edge` also removes the other cell's cookies before a request reaches a portal (`edge.md`, 5.1).

| Cookie | Example | Holds | Attributes |
|---|---|---|---|
| `SESSION_COOKIE_NAME` | `ifp_eu_session` | 32 random bytes as base64url (43 characters). Nothing can be read from it | `HttpOnly; SameSite=Lax; Path=/api; Max-Age=28800` |
| `CSRF_COOKIE_NAME` | `ifp_eu_csrf` | Django's CSRF token | `SameSite=Lax; Path=/; Max-Age=28800`; NOT `HttpOnly`, the page must read it |
| `ifp_<cell>_login` | `ifp_eu_login` | the sign-in in progress: `state`, `nonce`, PKCE verifier, `next` and the time it was made; encrypted with `token-enc.key` (AES-256-GCM, associated data: the cookie name) | `HttpOnly; SameSite=Lax; Path=/api/v1/auth; Max-Age=600` |

No cookie has a `Domain` attribute. `Secure` is added to all three when `COOKIE_SECURE=true`.
The session cookie has `Path=/api`, so it is never sent to Keycloak's pages on port 8082.

### 5.2 Sign-in, step by step

Standard authorization-code sign-in with PKCE (`S256`). The portal builds every address from two
settings and never reads Keycloak's discovery document (`keycloak-realm.md`, section 9).

| # | Who | Request | What happens |
|---|---|---|---|
| 1 | browser | `GET http://localhost:8080/api/v1/auth/login?next=/ask` | the portal makes `state`, `nonce` and a PKCE verifier, puts them in the cookie `ifp_eu_login`, and answers 302 to the address of step 2 |
| 2 | browser | `GET http://localhost:8082/realms/ifp/protocol/openid-connect/auth?response_type=code&client_id=ifp-portal-eu&redirect_uri=http%3A%2F%2Flocalhost%3A8080%2Fapi%2Fv1%2Fauth%2Fcallback&scope=openid&state=<state>&nonce=<nonce>&code_challenge=<challenge>&code_challenge_method=S256` | Keycloak shows its sign-in page (through `edge`, port 8082). With `fresh=1` in step 1 the portal adds `&prompt=login`, so the person must type the password again. With `lang=en` or `lang=fr` in step 1 it adds `&ui_locales=<lang>`, so the page is in that language (branch 56a, `web.md` 4.4); any other `lang` is dropped |
| 3 | browser | `GET http://localhost:8080/api/v1/auth/callback?code=<code>&state=<state>` | Keycloak sends the browser back |
| 4 | portal | `POST http://keycloak:8080/realms/ifp/protocol/openid-connect/token` with `Authorization: Basic base64(client id : client secret)` and body `grant_type=authorization_code&code=<code>&redirect_uri=http%3A%2F%2Flocalhost%3A8080%2Fapi%2Fv1%2Fauth%2Fcallback&code_verifier=<verifier>` | Keycloak returns `access_token`, `refresh_token`, `id_token`, `expires_in` |
| 5 | portal | `GET http://keycloak:8080/realms/ifp/protocol/openid-connect/certs` (cached 10 minutes) | checks the ID token: signature, `iss = KEYCLOAK_ISSUER`, `aud = OIDC_CLIENT_ID`, `nonce`, `exp` |
| 6 | portal | - | creates the web session (5.3), sets the session cookie and the CSRF cookie, deletes `ifp_eu_login`, answers 302 to `next` |

Rules:

- `redirect_uri` is always `PORTAL_PUBLIC_URL + "/api/v1/auth/callback"`.
- `next` must be a path of this site: it starts with one `/`, not with `//` or `/\`, and has no
  scheme. Anything else becomes `/`.
- Every sign-in makes a new session key; a session the browser already had is deleted.
- If step 3 to 5 fails, the portal sets no session and answers 302 to `/signin?error=<code>`:

| `<code>` | When |
|---|---|
| `sign_in_expired` | the cookie `ifp_<cell>_login` is missing, older than 600 seconds, or `state` does not match |
| `sign_in_failed` | Keycloak returned an error to the callback, the code swap was refused, or the ID token failed a check |
| `sign_in_not_configured` | Keycloak answered `unauthorized_client` or `invalid_client` (wrong client secret) |
| `identity_unavailable` | Keycloak could not be reached |

### 5.3 The web session

One row of `accounts_websession` per signed-in browser.

| Topic | Rule |
|---|---|
| Key | `session_key` = lower-case hex SHA-256 of the cookie value |
| Display copy | `user_sub`, `username`, `display_name`, `job_roles` are read from the access token (`sub`, `preferred_username`, `name`, the `/roles/...` entries of `ifp_groups`) at sign-in and at every refresh. They are shown on the screen and decide nothing |
| Token storage | each token is encrypted with AES-256-GCM, key `token-enc.key`, a fresh 12-byte nonce, associated data `<session_key>:<column name>`; stored as nonce + ciphertext + tag |
| `auth_time` | the access token's `auth_time` |
| Idle limit | a request arriving more than `SESSION_IDLE_SECONDS` after `last_seen_at` ends the session. `last_seen_at` is written at most once a minute |
| Absolute limit | `expires_at = created_at + SESSION_MAX_SECONDS` |
| Ended session | the row is deleted, the session cookie is cleared, the request is answered 401 `unauthenticated` |
| Clean-up | rows past `expires_at` are deleted at sign-in time of any person (no background worker) |

### 5.4 Tokens: refresh and exchange

Before **every** call to `ask-service` the portal does, in this order:

1. **Refresh if needed.** If the access token expires in less than 30 seconds:
   `POST http://keycloak:8080/realms/ifp/protocol/openid-connect/token` with the client's Basic
   credentials and `grant_type=refresh_token&refresh_token=<refresh token>`. The new tokens
   replace the old ones in the row. Refreshes of one session are serialised (row lock).
2. **Exchange.** The request of `keycloak-realm.md`, section 7.4, with
   `audience=PLATFORM_AUDIENCE` and `scope=ifp-aud-platform-<cell>`. The result is used as
   `Authorization: Bearer` for this one call and then dropped. It is never cached.

| Keycloak answer | Portal behaviour |
|---|---|
| refresh or exchange: `invalid_grant` (the sign-in session ended, or the person signed out elsewhere) | delete the web session; 401 `unauthenticated` |
| `invalid_client`, `unauthorized_client` | 503 `identity_unavailable`; log event `oidc_client_refused` |
| not reachable, or a 5xx | 503 `identity_unavailable`; the web session is kept |
| `ask-service` answers 401 `keycloak_token_invalid` | refresh and exchange once more and repeat the call once; then pass the error on |

### 5.5 Sign-out

`POST /api/v1/auth/logout` (section 7.2). The portal deletes the web session, then calls
`POST http://keycloak:8080/realms/ifp/protocol/openid-connect/logout` with the client's Basic
credentials and `refresh_token=<refresh token>`. That ends the person's Keycloak sign-in session,
for both portals. A failure of this call is logged and does not fail the sign-out. The browser is
never sent to Keycloak to sign out, because that would put the ID token into an address.

### 5.6 CSRF

| Topic | Rule |
|---|---|
| Which requests | every `POST`, `PUT`, `PATCH`, `DELETE` under `/api/`. `GET` and `HEAD` never change anything |
| Header | `X-CSRFToken: <value of the cookie CSRF_COOKIE_NAME>` |
| Getting the cookie | `GET /api/v1/me` always sets it, signed in or not |
| Origin | the `Origin` header, when present, must equal `PORTAL_PUBLIC_URL` |
| Failure | 403 `csrf_failed` |

The API is same-origin only: the portal sends no cross-origin (CORS) header at all.

## 6. What every path under `/api/v1` shares

The rules of `README.md`, section 4 apply (JSON, `lower_snake_case`, list shape, timestamps,
decimals as strings, unknown request fields refused, error shape). In addition:

| Topic | Rule |
|---|---|
| Who is calling | the session cookie. No cookie, an unknown one or an ended session: 401 `unauthenticated`. Exceptions: the paths of 7.1 and 7.2 marked "no session needed" |
| Request id | the portal makes `X-IFP-Request-Id` (32 hex) for every request, sends it to `ask-service`, returns it in the response header. A value sent by a browser is ignored |
| Pass-through | where a path says "passed through", the portal forwards the validated body to `ask-service` and returns its status and body unchanged, errors included (`README.md`, 4.4, rule 4) |
| Caching | every response carries `Cache-Control: no-store` |
| Ownership | the portal filters its own tables by the session's `user_sub`. Whether a person may read a turn's **content** is decided by `ask-service` on every read, from the exchanged token |
| Roles | the portal checks no job role. A screen hidden by React is presentation; a relayed call the person may not make is refused by the platform |

Error codes the portal itself produces (all others come from `ask-service` unchanged):

| Status | Code | When |
|---|---|---|
| 401 | `unauthenticated` | no valid web session; or Keycloak refused to refresh it |
| 403 | `csrf_failed` | section 5.6 |
| 404 | `not_found` | unknown path; or a conversation, turn pointer or pin that is not this person's |
| 405 | `method_not_allowed` | |
| 413 | `payload_too_large` | body over 64 KiB |
| 422 | `validation_failed` | wrong shape, unknown field, question empty or too long |
| 500 | `internal_error` | a defect |
| 501 | `not_implemented` | a path whose app a later branch of the delivery plan builds. Reserved: in this build no path answers it (feedback and the library came with branch 32, the steward and oversight relay with branch 31) |
| 503 | `identity_unavailable` | Keycloak cannot be reached for a refresh or an exchange |
| 503 | `ask_service_unavailable` | `ask-service` cannot be reached or timed out |
| 503 | `portal_db_unavailable` | the portal's database cannot be reached |

Example of an error:

```json
{ "error": { "code": "unauthenticated", "message": "You are not signed in, or your session has ended. Sign in again.", "audit_ref": null } }
```

## 7. The API

`trn_...`, `cnv_...`, `evt_...` stand for platform ids (`<prefix>_` + 32 hex). Examples show the
EU cell and the demo user `rob.risk`.

### 7.1 Health

No session needed, no credential. Offered twice: at the root for Docker, under `/api/` for the
front door.

| Path | Answer |
|---|---|
| `GET /healthz`, `GET /api/healthz` | 200 `{"status": "ok", "service": "portal", "cell": "eu"}` once keys and settings are loaded |
| `GET /readyz`, `GET /api/readyz` | 200 `{"status": "ready", "checks": {"portal_db": true, "keycloak": true, "ask_service": true, "local_model": true}}` or 503 `{"status": "not_ready", "checks": {...}}` |

Checks: `portal_db` = `SELECT 1`; `keycloak` = the JWKS address answers 200; `ask_service` =
`GET {ASK_URL}/readyz` answers 200.

`local_model` is reported for information and never changes `status`: it is the value of
`checks.local_model` in the body of that same `ask-service` answer (`api/ask-service.md`, 5.8),
and false when `ask-service` gave no answer. `welcome` reads it for the banner line
`local model:` (`api/jobs.md`, section 6).

### 7.2 Sign-in and the person (app `accounts`)

**`GET /api/v1/auth/login`** - no session needed. Query: `next` (optional path, default `/`),
`fresh` (optional, `1`). Answer: 302 to Keycloak (5.2, step 2). If the browser already has a
valid web session and `fresh` is absent: 302 to `next` at once.

**`GET /api/v1/auth/callback`** - no session needed. Query: `code`, `state` (or `error` from
Keycloak). Answer: 302 to `next`, or 302 to `/signin?error=<code>` (5.2).

**`POST /api/v1/auth/logout`** - CSRF header required. No body. Answer 200 (also when no session
existed):

```json
{ "signed_out": true, "redirect_to": "/signin" }
```

**`GET /api/v1/me`** - no session needed. Always sets the CSRF cookie. Answer 200:

```json
{
  "signed_in": true,
  "user": {
    "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
    "username": "rob.risk",
    "display_name": "Rob Risk",
    "job_roles": ["risk-analyst"]
  },
  "cell": "eu",
  "region": "EU",
  "cells": [
    { "cell": "eu", "region": "EU", "url": "http://localhost:8080", "current": true },
    { "cell": "us", "region": "US", "url": "http://localhost:8081", "current": false }
  ],
  "areas": { "steward": false, "oversight": false },
  "session": {
    "auth_time": "2026-12-21T09:10:00Z",
    "idle_expires_at": "2026-12-21T09:45:02Z",
    "expires_at": "2026-12-21T17:10:00Z"
  },
  "csrf": { "cookie": "ifp_eu_csrf", "header": "X-CSRFToken" },
  "sign_in_url": "/api/v1/auth/login"
}
```

| Field | Type | Meaning |
|---|---|---|
| `signed_in` | boolean | false: `user` and `session` are `null`, `areas` are both false |
| `user.job_roles` | array of strings | display copy; the platform reads the roles from the token, not from here |
| `cells` | array | from `PORTAL_CELL_LINKS`; the cell switch |
| `areas.steward` | boolean | a hint for the menu: true if `job_roles` holds `data-steward` or `compliance-officer` |
| `areas.oversight` | boolean | true if `job_roles` holds `compliance-officer` |
| `session.auth_time` | timestamp | when the person last typed the password |

### 7.3 Working contexts (app `contexts`)

**`GET /api/v1/contexts`** - passed through to `ask-service`; the portal adds `last_used`.
The list is computed by the platform from the person's entitlements on every call
(`demo-world.md`, section 4). Answer 200:

```json
{
  "items": [
    {
      "context_id": "eu-m001",
      "label": "Mandate M-EU-001 (EU)",
      "region": "EU",
      "barrier": "mandate",
      "walls": [ { "id": "M-EU-001", "kind": "mandate", "label": "Mandate M-EU-001" } ],
      "agents": [
        {
          "agent": "risk",
          "display_name": "Risk agent",
          "description": "Holdings, factor exposures, benchmarks and macro links of a mandate.",
          "default": true,
          "view": { "state": "live", "built_at": "2026-12-21T08:40:58Z", "max_age_hours": 168 },
          "model_route": { "route": "local", "engine": "llama", "rule": "walled-or-resident", "hosted_configured": false }
        }
      ],
      "automatic_model_routes": ["local"],
      "cross_region": [],
      "last_used": true
    },
    {
      "context_id": "eu-public",
      "label": "Public (EU)",
      "region": "EU",
      "barrier": "none",
      "walls": [],
      "agents": [
        {
          "agent": "research",
          "display_name": "Research agent",
          "description": "Issuers, sectors, people, ESG and supply chains.",
          "default": true,
          "view": { "state": "live", "built_at": "2026-12-21T08:38:02Z", "max_age_hours": 168 },
          "model_route": { "route": "local", "engine": "llama", "rule": "public-global", "hosted_configured": false }
        }
      ],
      "automatic_model_routes": ["local"],
      "cross_region": [],
      "last_used": false
    }
  ],
  "next_cursor": null
}
```

| Field | Type | Meaning |
|---|---|---|
| `context_id` | string | the wall scope id. The only thing the browser sends back |
| `label`, `region` | string | from `policy/wall_scopes.yaml` |
| `barrier` | string | `none`, `mandate` or `restricted_list`: the badge |
| `walls` | array | `id`, `kind`, `label` of each wall of the scope |
| `agents` | array | the agents this person's role may use AND that have a standing build for this scope. Never empty: a scope with no usable agent is not listed |
| `agents[].default` | boolean | exactly one is true: the role's first agent in this list |
| `agents[].view` | object | `state` (`live` or `missing`), `built_at` (timestamp or null: the moment the live view's publish tests passed, the registry's `published_at`; the same value as `built_at` in the stream, the envelope and the receipt), `max_age_hours` (integer, from the agent's contract) |
| `agents[].model_route` | object | which language model a question to this agent in this context would go to, **as of now**. `route`: `local`, `hosted` or `none` (none permitted: a question would be refused). `engine`: `llama`, `stub`, `hosted_api` or null. `rule`: the id of the matching rule of `policy/model_routing.yaml`. `hosted_configured`: whether a key for the hosted model is set |
| `automatic_model_routes` | array of strings | the distinct `route` values over `agents`: what "Automatic" could use |
| `cross_region` | array | the person's contexts in the other cell whose totals may be added to a question asked in this context (section 7.9): `{ "cell", "context_id", "label" }`. Empty when the person holds none, when the agent has no operation that returns totals, or while the cross-region broker does not answer |
| `last_used` | boolean | added by the portal from `contexts_lastcontext`; true on at most one item |

A person with no context gets `{"items": [], "next_cursor": null}`. That is not an error: the
screen shows "You have no working context in this cell".

**`PUT /api/v1/contexts/last`** - CSRF. Remembers the picker's choice. Body
`{"context_id": "eu-m001"}` (must match `^[a-z]{2}-[a-z0-9]{1,32}$`). Answer 200
`{"context_id": "eu-m001"}`. The portal does not check the id against entitlements: it is a hint
that only preselects, and `last_used` is set only on an item the platform listed. Creating a turn
also updates it.

**`GET /api/v1/contexts/{context_id}/suggestions`** - passed through. The suggested questions of
the agents usable in that context (`agents/<agent>/questions.yaml`, entries with use
`suggestion`). Answer 200:

```json
{
  "items": [
    { "id": "risk-q1", "agent": "risk", "question": "What are the largest factor exposures of mandate M-EU-001?" },
    { "id": "risk-q3", "agent": "risk", "question": "What is the value of the M-EU-001 portfolio and what is it measured against?" }
  ],
  "next_cursor": null
}
```

Errors: 403 `not_entitled` (the person does not hold the context), 404 `not_found`.

### 7.4 Asking: the two-call flow (app `ask`)

A question takes two calls. Call 1 creates the turn and returns at once. Call 2 is an event
stream that reports on the run. The answer is produced by the platform whether or not anybody
listens: closing the browser does not stop it.

```
browser                         portal                        ask-service
  | POST /api/v1/turns            |                              |
  |------------------------------>| refresh, exchange            |
  |                               | POST /v1/turns ------------->| question.received (audit),
  |                               |<------------- 201 turn, route| routing
  |<----- 201 turn_id, route -----| write pointer                |
  | GET /api/v1/turns/{id}/events |                              |
  |------------------------------>| GET /v1/turns/{id}/events -->|
  |<==== status ... evidence, text, citation, withheld, receipt, done (relayed) ====|
  |                               | update pointer at "done"     |
```

**`POST /api/v1/turns`** - CSRF. Creates a turn. The portal validates the shape, then passes the
body through.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `question` | string | yes | 1 to `PORTAL_QUESTION_MAX_CHARS` characters after trimming |
| `context_id` | string | yes | a context id from 7.3. A request, not a fact: the platform checks it |
| `conversation_id` | string or null | yes | null starts a new conversation; an id asks a follow-up in it |
| `agent` | string | yes | `automatic`, or `research`, `risk`, `client`, `trading`, `ops` |
| `time` | object | yes | `{"mode": "latest"}` or `{"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}` |
| `shown_model_routes` | array of strings | yes | the model routes the screen showed the person before sending: the chosen agent's `model_route.route`, or `automatic_model_routes` for `automatic`. Values `local`, `hosted` |
| `build_if_missing` | boolean | yes | true: if no view exists for a fixed time pair, build one and then answer. false: refuse with `no_build_for_time_pair` |
| `cross_region` | object or null | yes | null, or `{"cell": "us", "context_id": "us-m001"}` (section 7.9) |

Example request:

```json
{
  "question": "What are the largest factor exposures of mandate M-EU-001?",
  "context_id": "eu-m001",
  "conversation_id": null,
  "agent": "automatic",
  "time": { "mode": "latest" },
  "shown_model_routes": ["local"],
  "build_if_missing": false,
  "cross_region": null
}
```

Answer 201. The portal adds `title` and `events_url`; the rest is from `ask-service`:

```json
{
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "seq": 1,
  "status": "running",
  "context": { "context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU" },
  "route": {
    "agent": "risk",
    "display_name": "Risk agent",
    "routed": "automatic",
    "reason_code": "role_default",
    "alternatives": [],
    "model_route": { "route": "local", "engine": "llama", "rule": "walled-or-resident", "hosted_configured": false }
  },
  "time": { "mode": "latest" },
  "title": "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
  "events_url": "/api/v1/turns/trn_f0e1d2c3b4a5968778695a4b3c2d1e0f/events"
}
```

| Field | Meaning |
|---|---|
| `status` | `received` or `running` (the values of `ask.turn.status`, `data-model.md`, 5.4) |
| `route.routed` | `automatic` or `chosen` |
| `route.reason_code` | `role_default`, `similarity`, `rule`, or `chosen` when the person named the agent |
| `route.alternatives` | the other agents the person could name for this context |
| `title` | the conversation's generated title: `<route.display_name> - <context.label> - <D Mon YYYY, UTC>`. Content-free |

What the portal does: (1) refresh and exchange; (2) `POST /v1/turns` at `ask-service`; (3) on
201, in one database transaction: insert `conversations_conversation` if the conversation is new,
insert `conversations_turnpointer`, update `last_turn_at` and `contexts_lastcontext`; (4) answer.
If step 3 fails the portal still answers 201 (the turn exists on the platform) and logs
`pointer_write_failed`; `GET /api/v1/turns/{turn_id}` repairs the pointer later (see below).

Rules the platform applies (the portal only passes them on):

- A follow-up must name the conversation's own context and time pair. `agent` is `automatic` or
  the conversation's agent; either way the conversation's agent answers. Anything else:
  409 `conversation_pinned`.
- The agent chosen must use a model route listed in `shown_model_routes`. If not, nothing is
  sent to any model: 409 `model_route_not_shown`. The screen then reloads the contexts, shows
  the route, and the person sends again.
- To **change the agent** after seeing `route`, the screen cancels this turn and creates a new
  one with the named agent. There is no separate call for it.

Errors on call 1 (a refusal decided before the run starts). A refusal decided later arrives as an
`error` event in the stream; the screen treats both the same way (`web.md`, section 6).

| Status | Code | From | When |
|---|---|---|---|
| 422 | `validation_failed` | portal | shape; empty or too long question |
| 403 | `not_entitled` | platform | the person does not hold `context_id` (or no longer holds the conversation's context) |
| 403 | `policy_denied` | platform | the role may not use this agent for this purpose here |
| 404 | `not_found` | platform | `conversation_id` unknown or not this person's |
| 409 | `conversation_pinned` | platform | a follow-up with another context, agent or time pair |
| 409 | `turn_in_progress` | platform | the conversation's previous turn is still running |
| 409 | `no_agent_for_context` | platform | no agent this person may use has a live view for the context |
| 409 | `model_route_not_shown` | platform | see above |
| 429 | `too_many_turns` | platform | the person already has the allowed number of turns in progress (`ask-service.md`, 5.3) |
| 503 | `audit_unavailable` | platform | the question could not be recorded, so nothing was started |
| 503 | `ask_service_unavailable`, `identity_unavailable` | portal | |

**`GET /api/v1/turns/{turn_id}/events`** - the event stream. Section 8.

**`POST /api/v1/turns/{turn_id}/cancel`** - CSRF. Passed through. No body. Answer 200
`{"turn_id": "trn_...", "status": "cancelled"}`. A turn that has already finished answers 409
`turn_finished`. The portal updates the pointer's status.

**`GET /api/v1/turns/{turn_id}`** - reads one turn with its content. Passed through to
`ask-service` on every call: the platform checks again that the person is the owner, still holds
the context, and applies today's restrictions. The portal wraps the platform's body in `turn` and
adds two fields from its own tables. It also writes the turn's `status` and `receipt_ref` to the
pointer (creating the pointer if it is missing and the platform says the turn is this person's).

Answer 200:

```json
{
  "turn": {
    "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
    "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
    "seq": 1,
    "status": "answered",
    "content_state": "shown",
    "context": { "context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU" },
    "route": {
      "agent": "risk", "display_name": "Risk agent", "routed": "automatic",
      "reason_code": "role_default", "alternatives": [],
      "model_route": { "route": "local", "engine": "llama", "rule": "walled-or-resident", "hosted_configured": false }
    },
    "time": { "mode": "latest" },
    "question": "What are the largest factor exposures of mandate M-EU-001?",
    "answer": {
      "text": "The largest factor exposures of the M-EU-001 portfolio are Value at 0.42 [1], Momentum at -0.31 [2] and Size at 0.18 [3].",
      "citations": [
        { "marker": 1, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1", "verified": true },
        { "marker": 2, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:2", "verified": true },
        { "marker": 3, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:3", "verified": true }
      ]
    },
    "evidence": [
      { "verified": true, "envelope": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e", "kind": "graph", "...": "the envelope body of tokens.md, 4.3, without sig" } }
    ],
    "withheld": { "items_outside_view": 117, "standing_restriction_notice": false, "sources_left_out": [] },
    "receipt": {
      "audit_ref": "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6",
      "evidence_state": "verified",
      "dropped_items": 0,
      "model": { "route": "local", "engine": "llama", "name": "Qwen3-4B-Q4_K_M", "ran_in": "EU cell", "plan_mode": "guided" },
      "operations": [
        { "contract": "risk", "name": "portfolio_factor_exposures", "template_version": "1.0.0", "surface": "rest", "audit_ref": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b" }
      ],
      "builds": [
        { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "built_at": "2026-12-21T08:40:58Z", "age_seconds": 2073, "max_age_seconds": 604800 }
      ],
      "versions": { "contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:aa11...", "policy": "sha256:bb22...", "release": "sha256:cc33..." },
      "cross_region": null
    },
    "refusal": null,
    "created_at": "2026-12-21T09:14:40Z",
    "finished_at": "2026-12-21T09:15:31Z"
  },
  "pinned": false,
  "feedback": null
}
```

| Field | Type | Meaning |
|---|---|---|
| `turn.status` | string | `received`, `running`, `filing`, `answered`, `refused`, `failed`, `cancelled`, `interrupted`, `not_recorded` |
| `turn.content_state` | string | `pending` (not finished), `shown`, `restricted_since` (a cited fact has been restricted since: only the question is returned), `erased` (the text can no longer be read: question and answer are null), `none` (the turn has no answer: refused, failed, cancelled, interrupted, not recorded) |
| `turn.question` | string or null | from the audit store, never from the portal |
| `turn.answer` | object or null | `text`: the answer of record, with markers `[n]`; `citations`: one entry per marker. null unless `content_state` is `shown` |
| `turn.answer.citations[].verified` | boolean | false: the marker points at no verified fact (the turn is then "evidence incomplete") |
| `turn.evidence` | array | one entry per envelope the model saw: `verified` (the platform checked the signature and the session) and `envelope` (the body of `tokens.md`, 4.3; its `facts` are what the Facts tab lists). Empty unless `content_state` is `shown` |
| `turn.withheld` | object or null | `items_outside_view` (integer: the view's standing count), `standing_restriction_notice` (boolean), `sources_left_out` (array of data product ids left out of a view for an earlier date because they record no availability date) |
| `turn.receipt` | object or null | `audit_ref`: the id of the `answer.filed` audit event. `evidence_state`: `verified` or `incomplete`. `dropped_items`: items that failed the platform's check and were dropped. `model`, `operations`, `builds`, `versions`: as shown |
| `turn.refusal` | object or null | `code`, `message`, `audit_ref` when `status` is `refused` or `failed` |
| `pinned` | boolean | from `library_pin` |
| `feedback` | object or null | this person's latest feedback: `rating`, `category`, `created_at` |

Errors: 404 `not_found` (unknown, or another person's: the two look the same), 403 `not_entitled`
(the person no longer holds the context: the title stays in the list, the content does not
open), 503 `audit_unavailable` (stored answers cannot be read).

**`PUT /api/v1/turns/{turn_id}/feedback`** - CSRF. Body:

```json
{ "rating": -1, "category": "stale" }
```

`rating` is `1` or `-1`. `category`: `helpful` with rating `1`; `wrong`, `stale`,
`missing_source` or `should_not_see` with rating `-1`. Any other pair: 422 `validation_failed`.
There is no free text. The portal first passes it to `ask-service` (which checks the owner and
writes the audit event; `should_not_see` raises an incident there), then keeps one row per
person and turn in `feedback_feedback` (a newer one replaces it). Errors from the platform are
passed on and nothing is stored: 404 `not_found` (not this person's turn), 409
`turn_not_answered` (the turn has no answer yet, or was refused). Answer 200:

```json
{ "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f", "rating": -1, "category": "stale", "created_at": "2026-12-21T09:20:05Z" }
```

### 7.5 Conversations (app `conversations`)

Served from the portal's own index. No content, so no call to the platform.

**`GET /api/v1/conversations`** - query `context_id` (optional), `archived` (`true` or `false`,
default `false`), `limit`, `cursor`. Newest `last_turn_at` first. Answer 200:

```json
{
  "items": [
    {
      "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
      "title": "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
      "context_id": "eu-m001",
      "agent": "risk",
      "time": { "mode": "latest" },
      "turn_count": 2,
      "created_at": "2026-12-21T09:14:40Z",
      "last_turn_at": "2026-12-21T09:31:12Z",
      "archived": false
    }
  ],
  "next_cursor": null
}
```

**`GET /api/v1/conversations/{conversation_id}`** - the conversation and its turn pointers, in
order. The screen then reads each turn with `GET /api/v1/turns/{turn_id}`. Answer 200:

```json
{
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "title": "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
  "context_id": "eu-m001",
  "agent": "risk",
  "time": { "mode": "latest" },
  "created_at": "2026-12-21T09:14:40Z",
  "last_turn_at": "2026-12-21T09:31:12Z",
  "archived": false,
  "turns": [
    { "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f", "seq": 1, "status": "answered", "receipt_ref": "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6", "created_at": "2026-12-21T09:14:40Z", "pinned": false },
    { "turn_id": "trn_0a1b2c3d4e5f60718293a4b5c6d7e8f9", "seq": 2, "status": "running", "receipt_ref": null, "created_at": "2026-12-21T09:31:12Z", "pinned": false }
  ]
}
```

A pointer's `status` is the last one the portal saw; the true status is the platform's
(`GET /api/v1/turns/{turn_id}`).

**`PATCH /api/v1/conversations/{conversation_id}`** - CSRF. Body `{"archived": true}`. Answer
200: the conversation object as above without `turns`. Nothing can be deleted: the content lives
in the audit store.

Errors of all three: 404 `not_found` (unknown or another person's).

### 7.6 Library (app `library`)

A pin is a pointer to one of the person's own turns. Pins are private: there are no shared links
in this build. There are no saved questions (they would be typed text).

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/v1/library/pins` (`limit`, `cursor`) | - | 200, list of `{ "turn_id", "conversation_id", "title", "context_id", "agent", "pinned_at" }`, newest first |
| `PUT /api/v1/library/pins/{turn_id}` (CSRF) | none | 200 `{"turn_id": "trn_...", "pinned": true, "pinned_at": "2026-12-21T09:22:00Z"}`; repeating it changes nothing |
| `DELETE /api/v1/library/pins/{turn_id}` (CSRF) | none | 200 `{"turn_id": "trn_...", "pinned": false, "pinned_at": null}` |

404 `not_found` if the portal has no pointer of this person for `turn_id`. Opening a pinned
answer is `GET /api/v1/turns/{turn_id}`, with the platform's fresh check.

### 7.7 Steward and oversight areas (apps `stewardship`, `oversight`)

The portal is a pipe here. It knows no shape and checks no role.

| Browser path | Passed to `ask-service` as | Which passes it on to |
|---|---|---|
| `/api/v1/steward/<rest>` | `/v1/steward/<rest>` | `oversight-service`, unchanged |
| `/api/v1/oversight/<rest>` | `/v1/oversight/<rest>` | `oversight-service`, unchanged |

| Topic | Rule |
|---|---|
| Methods | `GET`, `POST`, `DELETE`. `POST` and `DELETE` need the CSRF header |
| `<rest>` | 1 to 200 characters of `A-Z a-z 0-9 _ - . : / %`, no `..`, no leading `/`, and every `%` followed by two hexadecimal digits. Otherwise 404 `not_found`. Upper-case letters and `:` are needed for glossary terms such as `ifp:Issuer` (`/api/v1/steward/glossary/ifp:Issuer`). The path is passed on as received, never decoded and encoded again |
| Time limit | `RELAY_TIMEOUT_SECONDS` (150), not `ASK_TIMEOUT_SECONDS`. Past it: 503 `ask_service_unavailable` |
| Query string, JSON body | passed on unchanged (body at most 64 KiB) |
| Credentials | as for every call: service assertion + the person's exchanged token. Nothing else, and never a header taken from the browser |
| Answer | status and body unchanged. This includes 503 `oversight_service_unavailable`, which `ask-service` answers when it cannot reach `oversight-service` |
| Storage | none. Nothing of these calls touches the portal's database or logs |

The paths, bodies and answers are defined in the contract of `oversight-service`; the screens
that use them are listed in `web.md`, section 4. Two answers matter to every screen:

- 403 `fresh_sign_in_required`: the action needs a sign-in no older than 900 seconds. The screen
  sends the browser to `/api/v1/auth/login?fresh=1&next=<current path>`.
- 403 `not_entitled` / `policy_denied`: the person's role does not allow it.

### 7.8 The portal's own OpenAPI document

| Path | Rule |
|---|---|
| `GET /api/openapi.json` | the OpenAPI 3.1 document django-ninja generates. A valid web session is required |
| `GET /api/docs` | a browsable page; only when `PORTAL_DEV_DOCS=true`, otherwise 404 `not_found` |
| `portal/api-contract/portal.openapi.json` | the committed copy, written by `python manage.py export_openapi_schema`. A test fails if the code and the copy differ. The React client is generated from this copy |

The event stream (section 8) and the relay of 7.7 are described in the document as plain paths;
their content is defined here.

### 7.9 Cross-region questions

Cross-region totals are part of the default start (`xregion-broker.md`). While the broker does
not answer, `cross_region` in 7.3 is `[]` and a turn with a non-null `cross_region` is refused by
the platform: 503 `xregion_broker_unavailable`.

What the portal does:

- 7.3: each context lists the other cell's contexts the person could add:
  `"cross_region": [ { "cell": "us", "context_id": "us-m001", "label": "Mandate M-US-001 (US)" } ]`.
- 7.4: with `"cross_region": {"cell": "us", "context_id": "us-m001"}` the portal makes a
  **second** token exchange, with `audience=ifp-platform-us` and `scope=ifp-aud-platform-us`,
  and sends the result to `ask-service` in the header
  `X-IFP-Remote-Authorization: Bearer <token>`, beside the usual `Authorization`. The portal
  never sends it anywhere else.

## 8. The event stream

**`GET /api/v1/turns/{turn_id}/events`**

| Topic | Rule |
|---|---|
| Who | the session cookie. The portal opens `GET /v1/turns/{turn_id}/events` at `ask-service` with a fresh exchanged token; `ask-service` refuses anyone but the turn's owner (404 `not_found`) |
| Before the stream starts | errors are ordinary JSON errors: 401 `unauthenticated`, 404 `not_found`, 403 `not_entitled`, 503 `ask_service_unavailable`. Opening the upstream stream is not bound by `ASK_TIMEOUT_SECONDS` (only its connection is); its read limit is `STREAM_SILENCE_SECONDS` plus 5 seconds, also for the answer's headers |
| Response headers | `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-store`, `X-Accel-Buffering: no`, `X-IFP-Request-Id` |
| First line | `retry: 2000` (the browser waits 2 seconds before reconnecting) |
| An event | three lines and an empty line: `id: <seq>`, `event: <kind>`, `data: <one JSON object on one line>` |
| `seq` | an integer, 1, 2, 3, ... per turn, set by `ask-service`. The same number is in `data.seq` |
| Keep-alive | a comment line `: keep-alive` every 15 seconds |
| Resuming | the stream starts after the number in the request header `Last-Event-ID` (a browser sends it by itself when it reconnects), else after the query parameter `after`, else from the start. The portal passes the number on as both `Last-Event-ID` and `?after=<seq>`; a value that is not 1 to 9 digits, or another query parameter, is 422 `validation_failed`. `ask-service` keeps a turn's events in memory while it runs and for 10 minutes after `done` |
| End | after `done` the portal closes the response. The screen must close its side too, or the browser reconnects |
| A finished turn whose events are gone | the stream holds one event, `done`, and ends. The screen reads `GET /api/v1/turns/{turn_id}` |
| The browser goes away | the portal closes the upstream stream. The run goes on |
| The upstream stream breaks, or is silent for `STREAM_SILENCE_SECONDS` | the portal sends one `error` event without an `id:` line (`code` `stream_interrupted`, `fatal` false) and closes. The browser reconnects and resumes |
| What the portal keeps | nothing but, at `done`, the pointer's `status` and `receipt_ref`. Events are relayed byte for byte and never logged |

### 8.1 Event kinds

Every `data` object has `turn_id` (string), `seq` (integer; null on the portal's own
`stream_interrupted`) and `at` (timestamp).

| Kind | When | Further fields of `data` |
|---|---|---|
| `status` | while the run goes on | `code` (table 8.2), `detail` (object or null; content-free) |
| `route` | once, early | the `route` object of 7.4: `agent`, `display_name`, `routed`, `reason_code`, `alternatives`, `model_route` |
| `evidence` | after the answer is filed, one per envelope | `verified` (boolean), `envelope` (the body of `tokens.md`, 4.3) |
| `text` | after the answer is filed, once | `text` (the answer of record, with markers `[n]`) |
| `citation` | after `text`, one per marker | `marker` (integer), `fact_id` (string), `verified` (boolean) |
| `withheld` | once | `items_outside_view`, `standing_restriction_notice`, `sources_left_out` |
| `receipt` | once | the `receipt` object of 7.4 |
| `error` | on a refusal or a failure | `code`, `message`, `audit_ref` (string or null), `fatal` (boolean), `can_build` (boolean: true only with `no_build_for_time_pair`) |
| `done` | last, exactly once | `status` (the turn's final status), `receipt_ref` (string or null), `evidence_state` (`verified`, `incomplete` or null) |

In this build the answer is not streamed word by word. While the run goes on the screen gets
`status` events only. `evidence`, `text`, `citation`, `withheld` and `receipt` arrive together,
after the platform has fetched the answer of record from the gateway and filed it with the audit
service. If filing fails, none of them is sent: the turn ends with `error`
(`answer_not_recorded`) and `done` with status `not_recorded`.

### 8.2 `status` codes

| `code` | `detail` | Meaning |
|---|---|---|
| `checking_access` | null | the platform is opening the session |
| `access_confirmed` | `{"context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)"}` | the session is open |
| `build_requested` | `{"request_id": "req_..."}` | a view for an earlier date was asked for |
| `build_progress` | `{"state": "queued"}`; `state` is `queued`, `building`, `testing` or `live` | the view is being built |
| `reading_view` | `{"built_at": "2026-12-21T08:40:58Z"}` | the agent run has started |
| `calling_operation` | `{"operation": "portfolio_factor_exposures", "summary": "Factor exposures of one portfolio."}` | the agent calls an approved operation; `summary` is the template's own summary line |
| `writing_answer` | `{"route": "local"}` | the language model writes the answer |
| `filing_answer` | null | the platform checks the evidence and files the answer |

A screen must ignore a `code` it does not know.

### 8.3 Order, and a complete example

`status(checking_access)`, `route`, `status(access_confirmed)`, `status(reading_view)`,
`status(calling_operation)` (once or more), `status(writing_answer)`, `status(filing_answer)`,
`evidence` (zero or more), `text`, `citation` (zero or more), `withheld`, `receipt`, `done`.
A refused turn: some `status`, then `error`, then `done`.

```
retry: 2000

id: 1
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":1,"at":"2026-12-21T09:14:40Z","code":"checking_access","detail":null}

id: 2
event: route
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":2,"at":"2026-12-21T09:14:40Z","agent":"risk","display_name":"Risk agent","routed":"automatic","reason_code":"role_default","alternatives":[],"model_route":{"route":"local","engine":"llama","rule":"walled-or-resident","hosted_configured":false}}

id: 3
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":3,"at":"2026-12-21T09:14:41Z","code":"access_confirmed","detail":{"context_id":"eu-m001","label":"Mandate M-EU-001 (EU)"}}

id: 4
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":4,"at":"2026-12-21T09:14:41Z","code":"reading_view","detail":{"built_at":"2026-12-21T08:40:58Z"}}

id: 5
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":5,"at":"2026-12-21T09:14:42Z","code":"calling_operation","detail":{"operation":"portfolio_factor_exposures","summary":"Factor exposures of one portfolio."}}

: keep-alive

id: 6
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":6,"at":"2026-12-21T09:14:44Z","code":"writing_answer","detail":{"route":"local"}}

id: 7
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":7,"at":"2026-12-21T09:15:29Z","code":"filing_answer","detail":null}

id: 8
event: evidence
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":8,"at":"2026-12-21T09:15:31Z","verified":true,"envelope":{"envelope_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e","kind":"graph","cell":"eu","region":"EU","signer":"query-api","issued_at":"2026-12-21T09:14:43Z","session_id":"ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b","run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","audit_ref":"evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b","operation":{"contract":"risk","name":"portfolio_factor_exposures","template_version":"1.0.0","surface":"rest"},"build":{"build_id":"b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e","manifest_ref":"sha256:1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e","projection":"risk","wall_scope":"eu-m001","synthetic":true,"resident":true,"built_at":"2026-12-21T08:40:58Z"},"time_pair":{"mode":"latest","as_of":"2026-12-21","known_at":"2026-12-21T08:40:11Z"},"versions":{"contract":"1.0.0","ontology":"1.0.0","mapping":"sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233","policy":"sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa","release":"sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22"},"facts":[{"fact_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1","statement":"The M-EU-001 portfolio has an exposure of 0.42 to the Value factor.","subject":{"class":"ifp:FactorExposure","id":"FEX-PRT-EU-M001-FAC-VALUE","label":"PRT-EU-M001 / Value"},"values":{"portfolio":"PRT-EU-M001","factor":"FAC-VALUE","exposure":"0.42"},"provenance":{"data_product":"derived.factor_exposures","owner":"risk-data","valid_from":"2026-12-18","valid_to":null,"known_at":"2026-12-18T18:00:00Z","quality_score":"1.000","freshness_ok":true,"synthetic":true},"live":false}],"withheld":{"items_outside_view":117,"standing_restriction_notice":false},"truncated":false,"origin":null}}

id: 9
event: text
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":9,"at":"2026-12-21T09:15:31Z","text":"The largest factor exposure of the M-EU-001 portfolio is Value at 0.42 [1]."}

id: 10
event: citation
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":10,"at":"2026-12-21T09:15:31Z","marker":1,"fact_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1","verified":true}

id: 11
event: withheld
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":11,"at":"2026-12-21T09:15:31Z","items_outside_view":117,"standing_restriction_notice":false,"sources_left_out":[]}

id: 12
event: receipt
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":12,"at":"2026-12-21T09:15:31Z","audit_ref":"evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6","evidence_state":"verified","dropped_items":0,"model":{"route":"local","engine":"llama","name":"Qwen3-4B-Q4_K_M","ran_in":"EU cell","plan_mode":"guided"},"operations":[{"contract":"risk","name":"portfolio_factor_exposures","template_version":"1.0.0","surface":"rest","audit_ref":"evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b"}],"builds":[{"build_id":"b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e","built_at":"2026-12-21T08:40:58Z","age_seconds":2073,"max_age_seconds":604800}],"versions":{"contract":"1.0.0","ontology":"1.0.0","mapping":"sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233","policy":"sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa","release":"sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22"},"cross_region":null}

id: 13
event: done
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":13,"at":"2026-12-21T09:15:31Z","status":"answered","receipt_ref":"evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6","evidence_state":"verified"}

```

A refusal:

```
id: 3
event: error
data: {"turn_id":"trn_0a1b2c3d4e5f60718293a4b5c6d7e8f9","seq":3,"at":"2026-12-21T09:31:13Z","code":"no_build_for_time_pair","message":"No view exists for that date.","audit_ref":"evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903","fatal":true,"can_build":true}

id: 4
event: done
data: {"turn_id":"trn_0a1b2c3d4e5f60718293a4b5c6d7e8f9","seq":4,"at":"2026-12-21T09:31:13Z","status":"refused","receipt_ref":null,"evidence_state":null}

```

### 8.4 Refusal codes that can arrive in `error`

The portal relays them; it produces only `stream_interrupted`. The wording a person sees is in
`web.md`, section 6.

| Code | Final status | Meaning |
|---|---|---|
| `not_entitled`, `policy_denied` | `refused` | the session was not granted |
| `no_build_for_time_pair` | `refused` | no view for the fixed time pair; `can_build` is true if the person may ask for one |
| `build_too_stale` | `refused` | the view is older than the agent's contract allows |
| `build_unavailable` | `refused` | the view cannot be read (`tokens.md`, section 6) |
| `build_failed`, `no_free_slot`, `queue_cap_reached`, `row_cap_exceeded` | `refused` | a view on request could not be made |
| `no_model_permitted` | `refused` | no language model is permitted for this data in this region, or the permitted one is not running |
| `build_not_ready` | `refused` | a view on request was still being built after the longest wait; ask again later |
| `time_pair_not_allowed` | `refused` | the time pair cannot be built (for example a known-at moment in the future) |
| `live_needs_latest`, `live_db_unavailable` | `refused` | a live value was needed with a fixed time pair; the live store cannot be reached |
| `model_refused` | `refused` | the model declined to answer. The refusal is filed: `audit_ref` is a receipt reference |
| `no_approved_query` | `refused` | (branch 39) the agent has no approved query for this kind of question; nothing was looked up. `message` names what the agent can answer. The refusal is filed: `audit_ref` is a receipt reference |
| the cross-region codes (`xregion_broker_unavailable`, `xregion_budget_exhausted`, `xregion_remote_invalid`, `xregion_leg_unknown`, and the remote cell's refusal) | `refused` | totals from the other cell could not be added (`xregion-broker.md`, 6.1) |
| `policy_unavailable`, `audit_unavailable`, `session_state_unavailable`, `<callee>_unavailable` | `failed` | a platform service could not be reached; nothing was done without its check |
| `run_failed` | `failed` | the agent run broke or ran too long |
| `transcript_too_large` | `failed` | the evidence of this one question is more than the model on this route can read at once; a narrower question works |
| `answer_not_recorded` | `not_recorded` | the answer could not be filed, so it is not shown |
| `run_interrupted` | `interrupted` | `ask-service` restarted during the run; ask again |
| `cancelled` | `cancelled` | the person cancelled |
| `stream_interrupted` | (none; not fatal) | made by the portal: the relay broke, reconnect |

## 9. Calls it makes

Exactly two callees, as in `allowed_calls`.

**Keycloak** (`http://keycloak:8080`, network `<cell>-id-portal`, client secret as HTTP Basic):
the token address (code swap, refresh, exchange), the logout address, the JWKS address. Exact
addresses: `keycloak-realm.md`, 9.2.

**`ask-service-<cell>`** (`ASK_URL`, network `<cell>-front`). Every call carries:

- `X-IFP-Assertion`: a fresh service assertion with `iss = portal`, `aud = ask-service`,
  `cell = <cell>`, `mth` and `pth` of the upstream request (`tokens.md`, section 1);
- `Authorization: Bearer <exchanged token of the signed-in person>`;
- `X-IFP-Request-Id`.

There is no call to `ask-service` without a person's token: the portal has no credential of its
own that the platform accepts for data.

| Portal path | Upstream call |
|---|---|
| `GET /api/v1/contexts` | `GET /v1/contexts` |
| `GET /api/v1/contexts/{context_id}/suggestions` | `GET /v1/contexts/{context_id}/suggestions` |
| `POST /api/v1/turns` | `POST /v1/turns` (same body) |
| `GET /api/v1/turns/{turn_id}/events` | `GET /v1/turns/{turn_id}/events?after=<seq>` (event stream) |
| `POST /api/v1/turns/{turn_id}/cancel` | `POST /v1/turns/{turn_id}/cancel` |
| `GET /api/v1/turns/{turn_id}` | `GET /v1/turns/{turn_id}` |
| `PUT /api/v1/turns/{turn_id}/feedback` | `POST /v1/turns/{turn_id}/feedback` (same body) |
| `/api/v1/steward/<rest>`, `/api/v1/oversight/<rest>` | `/v1/steward/<rest>`, `/v1/oversight/<rest>` (same method, query, body) |
| `GET /api/readyz` | `GET /readyz` (no credential) |

The upstream bodies are the ones shown in section 7, minus the fields this file marks as added by
the portal (`last_used`, `title`, `events_url`, the wrapper `turn` / `pinned` / `feedback`). The
contract of `ask-service` is the authority for them; this table must match it.

## 10. Data it owns

Database `portal` on `portal-db-<cell>`; tables and columns in `data-model.md`, section 7.
`portal-migrate-<cell>` and `portal-<cell>` retry their first database connection once a second
for at least 60 seconds before they give up: `portal-db` can be marked healthy a moment before
the roles `portal_owner` and `portal_app` can sign in (`README.md`, section 3).
`portal-migrate-<cell>` creates and upgrades them (Django migrations in `portal/api/<app>/migrations/`,
committed) as role `portal_owner`, under the advisory lock 7314022 (two jobs started at once: the
second waits, then applies nothing); `portal-<cell>` works as `portal_app`. After the migration
the job grants `portal_app` what it needs on the tables just made (USAGE on the schema; SELECT,
INSERT, UPDATE, DELETE on the tables; USAGE and SELECT on the sequences): Django creates the
tables as `portal_owner`, and nothing else would give the working role access. The portal
applies no migration itself. `portal-migrate` has no key files: the settings module must load without them
when the command is `migrate`.

Files: none. The root file system is read-only.

## 11. Audit trail

The portal writes **no** audit event and has no route to `audit-service`. What it causes is
audited by the platform:

| A person does | Audit events (written by) |
|---|---|
| asks a question | `question.received`, then `session.opened`, `run.opened`, `model.call.*`, `query.*`, `answer.filed`, `session.closed` (`ask-service`, `session-service`, `llm-gateway`, `query-api`) |
| is refused | the refusing service's event, with the reason code; its id is the `audit_ref` the screen shows |
| reads an old answer | `answer.reopened` (`ask-service` / `audit-service`) |
| gives feedback | `feedback.recorded` (`ask-service`) |
| acts in the steward or oversight area | `approval.*`, `restriction.*`, `query.*`, `erasure.done` (`session-service`, `registry-api`, `steward-query`, `audit-service`) |
| signs in or out | nothing in the platform's trail. Keycloak keeps its own sign-in log (`keycloak-realm.md`, section 10) |

Portal logs follow `README.md`, 4.5: event names such as `request`, `sign_in`, `sign_out`,
`token_refreshed`, `pointer_write_failed`, `oidc_client_refused`; `ids` may hold `request_id`,
`user_sub`, `turn_id`, `conversation_id`; `detail` holds the path pattern (never the real path of
a relay, never a query string), status, duration and error code. Never a name, a question, an
answer, a token or a cookie value.

## 12. Start-up, readiness and failure behaviour

Start-up: read the three key files and the settings; a missing one stops the process with a
plain message. Then `/healthz` answers 200. The portal does not wait for Keycloak or
`ask-service`; it retries them when a request needs them.

| What is down | What the portal does |
|---|---|
| `portal-db` | every path except `/healthz`: 503 `portal_db_unavailable`. Nobody can be recognised, so nothing is relayed |
| Keycloak | new sign-ins fail (`/signin?error=identity_unavailable`). Signed-in people: 503 `identity_unavailable` on every path that needs the platform, because no exchanged token can be made. `GET /api/v1/me`, the conversation index and the pins still work |
| `ask-service` | 503 `ask_service_unavailable` on every relayed path. Nothing is served from the portal's own data in its place: the index lists titles, never content |
| `ask-service` restarts during a turn | the stream ends; on reconnect the platform reports `run_interrupted` and status `interrupted`. A filed answer is already in the audit store and can be read |
| a platform service behind `ask-service` | its error arrives unchanged (for example 503 `audit_unavailable`) |
| the portal restarts | web sessions survive (they are in the database). Open event streams break; the browser reconnects and resumes |
| key files missing | the portal does not start |

**Stated limits of this design.**

- The portal holds, for every signed-in person, an encrypted refresh token, and it holds the
  client secret of `ifp-portal-<cell>`. Someone who takes over the portal can therefore act as
  any person who is signed in, inside that person's own entitlements, until the session ends. The
  portal cannot widen anyone's entitlements: walls, roles and regions are checked again by the
  platform on every call. This is a limit of the pattern (a server that keeps the tokens so the
  browser does not); it stays in production.
- The demo password of `portal_app` and `portal_owner` follows a public naming rule
  (`tokens.md`, 7.3), so for `portal-db` the network is the only barrier in the demo. Production
  uses generated secrets.

## 13. Command line

`python manage.py <command>` inside the image:

| Command | Does | Exit code |
|---|---|---|
| `migrate --noinput` | what `portal-migrate-<cell>` runs | 0, or 1 on failure |
| `export_openapi_schema --output <file>` | writes the OpenAPI document (7.8) | 0 |
| `purge_sessions` | deletes web sessions past their limits | 0 |

## 14. Test plan

Unit tests run with `docker build --target test` against a throwaway PostgreSQL in the test
compose file, a fake Keycloak (signs tokens with a test key) and a fake `ask-service` (records
what it receives). Stack tests run in profile `test` from `e2e`.

**Happy path**

| # | Case | Expected |
|---|---|---|
| P1 | sign-in: login, callback with a valid code | 302 to `next`; session row with encrypted tokens; cookies with the attributes of 5.1 |
| P2 | `GET /api/v1/me` signed in / not signed in | the body of 7.2; CSRF cookie set in both cases |
| P3 | `GET /api/v1/contexts` | upstream called with assertion (`iss = portal`, `aud = ask-service`, right `mth`, `pth`) and an exchanged token whose `aud` is `PLATFORM_AUDIENCE`; `last_used` added |
| P4 | `POST /api/v1/turns` | body passed unchanged; 201 with `title` and `events_url`; conversation and pointer rows written; last context updated |
| P5 | event stream | every upstream event relayed byte for byte, in order, with `id:` lines; keep-alives relayed; closed after `done`; pointer status and `receipt_ref` updated |
| P6 | resume: reconnect with `Last-Event-ID: 5` | upstream opened with `after=5` |
| P7 | follow-up, cancel, read a turn, feedback, pin, unpin, archive | each as specified in section 7 |
| P8 | token refresh: access token 20 seconds from expiry | one refresh, then the exchange; new tokens stored |
| P9 | sign-out | row deleted, cookie cleared, Keycloak logout called with the refresh token |
| P10 | steward relay `GET /api/v1/steward/glossary?limit=5` | upstream `GET /v1/steward/glossary?limit=5`; answer unchanged |
| P11 | committed OpenAPI copy | equal to the generated one |
| P12 | `/healthz`, `/readyz` at the root and under `/api/` | as 7.1; `readyz` is 503 with the failing check named |

**Each refusal**

| # | Case | Expected |
|---|---|---|
| P20 | any `/api/v1` data path without a cookie, with an unknown cookie, with an idle-expired or an 8-hour-old session | 401 `unauthenticated`; upstream not called |
| P21 | `POST`, `PUT`, `PATCH`, `DELETE` without `X-CSRFToken`, with a wrong one, with a foreign `Origin` | 403 `csrf_failed` |
| P22 | callback with a wrong `state`, without the login cookie, with an old login cookie | 302 `/signin?error=sign_in_expired`; no session |
| P23 | callback: Keycloak refuses the code; ID token with wrong `nonce`, `aud`, `iss` or signature | 302 `/signin?error=sign_in_failed` |
| P24 | callback: Keycloak answers `unauthorized_client` | `sign_in_not_configured` |
| P25 | `next=//evil.example`, `next=https://evil.example`, `next=/\evil` | redirect to `/` |
| P26 | refresh answers `invalid_grant` | session deleted; 401 `unauthenticated` |
| P27 | Keycloak unreachable at refresh or exchange | 503 `identity_unavailable`; session kept |
| P28 | `ask-service` unreachable or slower than `ASK_TIMEOUT_SECONDS` | 503 `ask_service_unavailable` |
| P29 | upstream errors 403 `not_entitled`, 409 `model_route_not_shown`, 503 `audit_unavailable` | passed on unchanged: same status, same body |
| P30 | question empty, 2001 characters, unknown field, wrong `agent`, wrong `time` shape | 422 `validation_failed`; upstream not called |
| P31 | feedback with rating `1` and category `wrong`; with a `comment` field | 422 `validation_failed` |
| P32 | conversation, pointer or pin of another person | 404 `not_found` |
| P33 | relay path with `..`, with a character outside the allowed set (a space, `?` inside the path, `%zz`), longer than 200 characters; method `PUT`; the path `steward/glossary/ifp:Issuer` | 404 `not_found` three times; 405; relayed unchanged, 200 |
| P34 | a relayed decision that takes 60 seconds; one that takes longer than `RELAY_TIMEOUT_SECONDS` | the answer is returned; 503 `ask_service_unavailable` |
| P35 | `/api/readyz` while `local-llm` is stopped | 200, `status` `ready`, `checks.local_model` false |
| P34 | `/api/docs` with `PORTAL_DEV_DOCS=false`; `/api/openapi.json` without a session | 404; 401 |
| P35 | upstream stream silent for `STREAM_SILENCE_SECONDS` | one `error` event `stream_interrupted` without `id:`, then the response ends |
| P36 | body over 64 KiB | 413 `payload_too_large` |

**Each barrier the portal must keep** (also part of `wall-tests` where marked W)

| # | Barrier | Test |
|---|---|---|
| B1 | no token reaches the browser | every response body, header, cookie and redirect address of P1 to P10 is searched for the access, refresh, ID and exchanged tokens: none found |
| B2 | nothing a person types is stored (W) | after P4 to P7 with a marker string as question, the marker is in no table of `portal-db` and in no log line. The same for the answer text and the fact values of the fake upstream |
| B3 | no platform response is cached | two `GET /api/v1/turns/{id}` cause two upstream calls; with the upstream down the second is 503, not the old body |
| B4 | the portal decides no access | a turn id of another person is passed upstream (the platform answers 404); the portal adds no check that would answer differently for an existing and a missing turn |
| B5 | a context id from the browser is never treated as fact | `PUT /contexts/last` with a foreign id does not make it appear in `GET /contexts` |
| B6 | only `platform_client` calls out | import test |
| B7 | headers from the browser never go upstream | `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval`, `X-IFP-Remote-Authorization`, `X-IFP-Request-Id` sent by the browser are not found in the upstream request |
| B8 | the stored tokens are encrypted, the cookie value is not stored | the row holds no JWT in clear and no column equal to the cookie value |
| B9 | sessions are separate per cell (stack test) | the EU cookie presented to the US portal: 401; the EU portal never receives `ifp_us_*` cookies |
| B10 | the portal reaches nothing but Keycloak, its database and `ask-service` (W, stack test) | from inside `portal-<cell>`: connections to `session-service`, `query-api`, `audit-service`, any agent, any database but its own, and the other cell all fail |
| B11 | the sign-in token is useless at the platform (stack test) | `ask-service` answers 401 `keycloak_wrong_audience` to it |
| B12 | a web session of one person cannot read another's turn (stack test) | `rob.risk` asks; `clara.client` requests the turn and its events: 404 both |

## Choices made here

- Web sessions are the portal's own table; Django's `auth`, `sessions` and `admin` apps are not
  installed.
- The session cookie has `Path=/api` and is stored only as a SHA-256; the CSRF cookie has
  `Path=/` because the page must read it.
- The sign-in in progress is kept in a short-lived encrypted cookie (`ifp_<cell>_login`), so no
  table is needed for it.
- The ID token is checked at sign-in and not kept; sign-out is done from the server with the
  refresh token, never through a browser redirect.
- One token exchange per upstream call, never cached. Group changes in Keycloak therefore reach
  the platform at the person's next request.
- Addresses of Keycloak are built from two settings; the discovery document is not read.
- `GET /api/v1/me` answers 200 when nobody is signed in (`signed_in: false`); every other path
  answers 401.
- Routing is returned in the 201 of `POST /api/v1/turns`, so the conversation's generated title
  can be written at once. This needs `ask-service` to route before it answers.
- The model route is part of every context (`model_route`), and a turn names the routes the
  screen showed (`shown_model_routes`); the platform refuses a turn that would use another one.
- "Change agent" is cancel plus a new turn; "build a view for an earlier date" is the flag
  `build_if_missing` on a new turn. Neither has its own path.
- In this build `evidence`, `text`, `citation`, `withheld` and `receipt` are sent only after the
  answer is filed; before that the stream carries `status` and `route` only.
- The conversation list and the pins are served from the portal's index (pointers); a turn's
  content always comes from the platform.
- Feedback is one row per person and turn; saved questions and shared links do not exist.
- The steward and oversight areas are a path-for-path relay; the portal knows none of their
  shapes.
- Three settings were added beside the wiring variables of `topology.yaml`, all with built-in
  defaults: `PORTAL_CELL_LINKS`, `PORTAL_ALLOWED_HOSTS`, `STREAM_SILENCE_SECONDS` (and the
  limits `SESSION_IDLE_SECONDS`, `SESSION_MAX_SECONDS`, `PORTAL_QUESTION_MAX_CHARS`,
  `ASK_TIMEOUT_SECONDS`, `PORTAL_DEV_DOCS`).
- A new request header, `X-IFP-Remote-Authorization`, carries the other cell's exchanged token
  for cross-region questions.
- Branch 22: Authlib makes the PKCE pair, the random values and the sign-in address; the calls to
  the token, logout and key addresses are plain HTTP in `platform_client`, because 5.4 reacts to
  Keycloak's exact answers. The ID token is checked with PyJWT against Keycloak's keys.
- Branch 22: a path built by a later branch answers 501 `not_implemented` (section 6); the tables
  of `feedback` and `library` are made now, so that the later branch changes no schema.
- Branches 31 and 32: the relay, feedback and the library are built; no path answers 501 any more.
- After the review: relayed steward and oversight calls get 150 seconds (`RELAY_TIMEOUT_SECONDS`);
  the relay path allows upper-case letters and `%`; `/api/readyz` reports `local_model` for
  information; `built_at` is the view's `published_at` everywhere; a model's refusal ends the
  turn as `refused` with a receipt reference; `live_feed_unavailable` was dropped because no
  service produces it; the ID token column was removed.
