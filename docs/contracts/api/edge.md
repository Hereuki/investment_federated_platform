# edge: the front door

Terms used here:

- **Door**: a container that publishes a port on the host.
- **Reverse proxy**: a program that receives a request and passes it on to another service.
- **Static files**: the built React application (HTML, scripts, styles), served as files.
- **Upstream**: the service a request is passed on to.

## 1. Purpose

`edge` is the only way from a browser into the platform. It serves the built React files, passes
`/api/*` to the portal of the cell whose port was used, and passes the realm's sign-in pages to
Keycloak. It holds no data, no token and no key, and it decides nothing about access.

## 2. Runs as

Copied from `topology.yaml`.

| Item | Value |
|---|---|
| Container | `edge` (global, one) |
| Image | `ifp/edge`, `deploy/images/edge/Dockerfile`: stage 1 `node:26-alpine` builds `portal/web/`; stage 2 `caddy:2.11` with the `Caddyfile` and the built files at `/srv/web` |
| Networks | `public` (the host ports), `id-front` (Keycloak), `eu-edge` (`portal-eu`), `us-edge` (`portal-us`), `edge-dev` (`web-dev`, profile `dev`), `welcome` (the `welcome` job) |
| Host ports | `127.0.0.1:8080:8080`, `127.0.0.1:8081:8081`, `127.0.0.1:8082:8082`. Plain HTTP. Never `0.0.0.0` |
| Waits for | nothing. It resolves upstream names at request time |
| Health check | `caddy_edge`: `wget -q --spider http://127.0.0.1:8080/healthz` (BusyBox `wget` of the image; it sends `GET`) |
| Memory limit | 64 MiB (measured: 15 MiB idle, peak 22) |
| User | uid 10001, set in the image |
| File system | read-only root; `/tmp` is a memory file system, and the image sets `XDG_DATA_HOME=/tmp/caddy/data` and `XDG_CONFIG_HOME=/tmp/caddy/config`, so Caddy's data and config folders are on it |
| Rights | all Linux capabilities dropped; `no-new-privileges`. The ports are above 1024, so Caddy needs no capability; the image holds a copy of the `caddy` binary without its file capability, because a binary with a file capability does not start under `no-new-privileges` |
| Stop | Caddy is process 1 (no init process); on SIGTERM it finishes requests in flight and exits with code 0 (measured) |

File system, rights and user are fields of the image's entry in `topology.yaml` (`hardening`);
the renderer reads them there.

Who may call it (`allowed_calls`):

| Caller | Through | Credential |
|---|---|---|
| a browser on the host | `127.0.0.1:8080`, `:8081`, `:8082` | the portal's cookie and CSRF header, checked by the portal, not here |
| `welcome` | network `welcome`, as `http://edge:8080`, `:8081`, `:8082` | none |
| `e2e` (profile `test`) | shares the network of `edge`, so it uses `http://localhost:8080` like a person | as a browser |

What it calls: `portal-eu:8000` (network `eu-edge`), `portal-us:8000` (`us-edge`),
`keycloak:8080` (`id-front`), `web-dev:5173` (`edge-dev`, profile `dev` only). Nothing else:
it shares no network with any other container.

## 3. Settings

| Variable | Default | Meaning |
|---|---|---|
| `EDGE_PORTAL_EU` | `portal-eu:8000` | upstream of `/api/*` on port 8080 |
| `EDGE_PORTAL_US` | `portal-us:8000` | upstream of `/api/*` on port 8081 |
| `EDGE_KEYCLOAK` | `keycloak:8080` | upstream of the sign-in paths on port 8082 |
| `EDGE_WEB_DEV` | empty | profile `dev` only: when set (`web-dev:5173`), pages on 8080 and 8081 come from the React development server instead of the built files. `topology.yaml` lists it in the env of `edge` as `${IFP_WEB_DEV:-}` |

The listening ports are fixed (8080, 8081, 8082) and are not settings.

## 4. Routing

Each port is one site. A site matches **any** host name (`welcome` calls `edge:8080`, a browser
calls `localhost:8080`). Within a site the first matching row wins.

### 4.1 Port 8080: the EU portal

| # | Method and path | What happens |
|---|---|---|
| 1 | `GET /healthz` | `edge` answers 200 `{"status": "ok", "service": "edge", "cell": "global"}` |
| 2 | any method, `/api/*` | passed to `EDGE_PORTAL_EU`, path and query unchanged (section 5) |
| 3 | `GET` or `HEAD`, any other path | a static file from `/srv/web` if one exists at that path; otherwise `/srv/web/index.html` with status 200 (the React router then shows the screen) |
| 4 | any other method on a non-`/api/` path | 405 `method_not_allowed` |

### 4.2 Port 8081: the US portal

The same four rows with `EDGE_PORTAL_US`. The static files are the same build: the React
application learns its cell from `GET /api/v1/me`, not from the build.

### 4.3 Port 8082: sign-in

| # | Method and path | What happens |
|---|---|---|
| 1 | `GET /healthz` | 200, as above |
| 2 | any method, `/realms/ifp/*` | passed to `EDGE_KEYCLOAK`, unchanged |
| 3 | `GET` or `HEAD`, `/resources/*` | passed to `EDGE_KEYCLOAK`, unchanged (styles and scripts of the sign-in page) |
| 4 | everything else | 404 `not_found` |

Row 4 is what keeps Keycloak's administration console (`/admin/*`), the `master` realm
(`/realms/master/*`), `/metrics`, `/health/*` and the welcome page (`/`) away from the host.

## 5. What `edge` does to a request and a response

### 5.1 Requests passed to a portal (`/api/*`)

| Topic | Rule |
|---|---|
| Path, query, method, body | unchanged |
| `Host` | unchanged (`localhost:8080`). The portal builds no address from it |
| Added | `X-Forwarded-For` (the peer address), `X-Forwarded-Proto: http`, `X-Forwarded-Host` |
| Removed, if the browser sent them | `X-IFP-Assertion`, `X-IFP-Approval`, `X-IFP-Request-Id`, `X-IFP-Remote-Authorization`, `Authorization`, and any `X-Forwarded-*` |
| Cookies | on port 8080 every cookie named `ifp_us_*` is removed before the request goes to `portal-eu`; on port 8081 every cookie named `ifp_eu_*` is removed. (Browsers send a `localhost` cookie to every port of `localhost`; a portal must not see the other cell's cookie) |
| Body size | at most 1 MiB; larger: 413 `payload_too_large` |
| Compression | none on `/api/*`, in either direction |
| Buffering | none. A response of type `text/event-stream` is flushed line by line; no read or write time limit applies to it |
| Time limits | 10 seconds to connect to the portal; no limit on the response |

### 5.2 Requests passed to Keycloak (port 8082)

| Topic | Rule |
|---|---|
| Path, query, method, body, `Host` | unchanged (`Host: localhost:8082`) |
| Added | `X-Forwarded-For`, `X-Forwarded-Proto: http`, `X-Forwarded-Host: localhost:8082` |
| Cookies | every cookie named `ifp_*` is removed. Keycloak never sees a portal cookie |
| Response headers | Keycloak's own, unchanged |

### 5.3 Static files (ports 8080 and 8081)

| Topic | Rule |
|---|---|
| Folder | `/srv/web`: `index.html`, `assets/<name>.<hash>.js`, `assets/<name>.<hash>.css`, `assets/<name>.<hash>.woff2` and `.woff` (the bundled Inter font, branch 38), `favicon.svg` |
| `/assets/*` | `Cache-Control: public, max-age=31536000, immutable` (the file name changes with the content) |
| `index.html` (also as fallback) | `Cache-Control: no-cache` |
| Compression | `gzip` or `zstd` when the browser accepts it |
| Headers on every static response | `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'` , `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin` |
| A path under `/assets/` that does not exist | 404 `not_found` (no fallback to `index.html`) |

The React application never loads anything from another address: no font, script or image from
outside.

### 5.4 Errors `edge` answers itself

Body: the platform's error shape (`README.md`, 4.4), `Content-Type: application/json`.

| Status | Code | When | Message |
|---|---|---|---|
| 404 | `not_found` | port 8082 row 4; a missing file under `/assets/` | "There is nothing at this address." |
| 405 | `method_not_allowed` | row 4 of ports 8080 and 8081 | "This address accepts GET only." |
| 413 | `payload_too_large` | body over 1 MiB | "The request is too large." |
| 502 | `portal_unavailable` | the portal cannot be reached | "The portal is starting or cannot be reached. Try again in a moment." |
| 502 | `identity_unavailable` | Keycloak cannot be reached (port 8082) | "Sign-in is starting or cannot be reached. Try again in a moment." |
| any other status Caddy makes itself | `internal_error` | an error of `edge` that no row above names (a defect) | "An internal error occurred." |

`audit_ref` is always `null`: `edge` writes no audit event. Example:

```json
{ "error": { "code": "portal_unavailable",
             "message": "The portal is starting or cannot be reached. Try again in a moment.",
             "audit_ref": null } }
```

Every response of a portal or of Keycloak, including errors, is passed back unchanged.

## 6. What is blocked

| Blocked | How |
|---|---|
| Every in-house service except the two portals | `edge` shares no network with them |
| Keycloak's administration console and API, the `master` realm, metrics and health | port 8082, row 4 |
| A portal's `/healthz` and `/readyz` at the root | only `/api/*` reaches a portal; the portal offers `/api/healthz` and `/api/readyz` for the door |
| The portal's API pages for developers (`/api/docs`) | the portal answers 404 unless `PORTAL_DEV_DOCS=true` |
| Platform credentials sent from a browser | the headers of 5.1 are removed |
| One cell's cookie reaching the other cell's portal, or Keycloak | 5.1 and 5.2 |
| Access from another machine | ports are bound to `127.0.0.1` |
| Caddy's own administration endpoint | switched off (`admin off`) |
| Automatic HTTPS and certificates | switched off (`auto_https off`): no certificate exists, none is needed |
| A route from `edge` to the internet for a caller | `edge` passes requests only to the four upstreams of section 2 |

Stated limits of this demo:

- **Plain HTTP.** TLS belongs to the production front door. Cookies are therefore not `Secure`
  (`COOKIE_SECURE=false`).
- **HTTP/1.1.** Without TLS a browser does not use HTTP/2, so it opens at most six connections
  per portal address. The React application keeps at most one event stream open per tab and
  closes it at `done`; more than five tabs with a running question would wait.
- **One door for both cells and for sign-in.** In production each cell has its own front door.
- `public` is not an internal network (it must publish ports), so `edge` itself has a route out
  of Docker. It never uses it.

## 7. Logs

Caddy's access log, one JSON object per line on stdout: time, port, method, path, status,
duration, bytes. It must NOT contain: the query string of any request (the sign-in callback
carries a one-time code), the `Cookie`, `Set-Cookie` and `Authorization` headers, or any body.

## 8. Audit trail

`edge` writes nothing to the audit trail and has no route to `audit-service`. What a person does
is audited by the platform services behind the portal.

## 9. Start-up, readiness and failure behaviour

| Topic | Behaviour |
|---|---|
| Start | immediately; it waits for nothing |
| `/healthz` | 200 as soon as Caddy listens (answered by `edge` on all three ports) |
| A portal is not up yet | `/api/*` answers 502 `portal_unavailable`; pages are still served |
| Keycloak is not up yet | port 8082 answers 502 `identity_unavailable` |
| `welcome` | polls `http://edge:8080/api/readyz`, `http://edge:8081/api/readyz` and `http://edge:8082/realms/ifp/.well-known/openid-configuration` until each answers 200 |
| A portal restarts during an event stream | the stream ends; the browser reconnects with `Last-Event-ID` (`portal.md`, section 7) |

## 10. Development (profile `dev`)

Start with `IFP_WEB_DEV=web-dev:5173 docker compose --profile dev up --build`. Compose passes
the value to `edge` as `EDGE_WEB_DEV`. Then row 3 of ports 8080 and 8081 passes pages, and the
live-reload WebSocket, to the React development server; `/api/*` and port 8082 are unchanged.
With `EDGE_WEB_DEV` empty (the default) the built files are served and `web-dev` is not needed.

## 11. Test plan

Image tests (`docker build --target test`: Caddy's `validate` on the `Caddyfile`, plus a start
with three stub upstreams):

| # | Case | Expected |
|---|---|---|
| E1 | `GET /healthz` on 8080, 8081, 8082 | 200 and the JSON of 4.1 |
| E2 | `GET /api/v1/me` on 8080 / on 8081 | reaches the EU stub / the US stub, path unchanged |
| E3 | `GET /ask`, `GET /c/cnv_x` on 8080 | 200, `index.html`, `Cache-Control: no-cache`, the security headers of 5.3 |
| E4 | `GET /assets/<existing file>` | 200, `immutable` cache header |
| E5 | `GET /assets/missing.js` | 404 `not_found` |
| E6 | `POST /ask` | 405 `method_not_allowed` |
| E7 | request with `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval`, `X-IFP-Request-Id`, `X-Forwarded-For: 1.2.3.4` to `/api/v1/me` | the stub receives none of the first four and a rewritten `X-Forwarded-For` |
| E8 | request to 8080 with cookies `ifp_eu_session=a; ifp_us_session=b; other=c` | the EU stub receives `ifp_eu_session` and `other`, not `ifp_us_session`. Mirror on 8081 |
| E9 | request to 8082 `/realms/ifp/x` with `ifp_eu_session` and `KEYCLOAK_IDENTITY` cookies | the stub receives `KEYCLOAK_IDENTITY` only |
| E10 | 8082: `/admin/`, `/admin/master/console/`, `/realms/master/protocol/openid-connect/token`, `/metrics`, `/health/ready`, `/` | 404 `not_found` each; the stub is not called |
| E11 | 8082: `GET /resources/x.css` and `POST /realms/ifp/login-actions/authenticate` | reach the stub with `Host: localhost:8082` and `X-Forwarded-Proto: http` |
| E12 | upstream stub stopped | 502 `portal_unavailable` on `/api/*`; 502 `identity_unavailable` on 8082; pages still 200 |
| E13 | a stub that sends one server-sent event every second | each event arrives within 200 ms of being sent (no buffering); the connection stays open for 120 seconds without traffic limits |
| E14 | body of 2 MiB to `/api/v1/turns` | 413 `payload_too_large` |
| E15 | request with `Host: edge:8080` | routed like `localhost:8080` |
| E16 | the access log after E2 with `?code=abc` | no `abc`, no cookie value |

Against the running stack (profile `test`):

| # | Case | Expected |
|---|---|---|
| E20 | from the host: only ports 8080, 8081, 8082, 8090, 8091 are published, all on `127.0.0.1` | checked from `docker compose ps` |
| E21 | `e2e` signs in on 8080 and on 8081 | two sessions; the EU portal's log never shows an `ifp_us_*` cookie name in a request it received |
| E22 | an event stream of a real question through `edge` | `status` events arrive while the run is still going |

## Choices made here

- Three sites that match any host name, one per port; routing is by port and path only.
- `edge` answers its own errors in the platform's error shape, with `portal_unavailable` and
  `identity_unavailable` as 502.
- `edge` removes platform credential headers and the other cell's cookies before passing a
  request on. This is a second barrier; the portal never relies on it.
- Compression only for static files; never for `/api/*`, so event streams are never held back.
- A strict content security policy on the pages; the application loads nothing from elsewhere.
- No HTTP/2 without TLS; the six-connections limit is stated and the application keeps one
  stream per tab.
- The development switch is one variable, `EDGE_WEB_DEV` (Compose variable `IFP_WEB_DEV`).
- Access logs carry no query string.
