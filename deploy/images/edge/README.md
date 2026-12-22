# ifp/edge

The front door for people. Caddy `2.11` with a `Caddyfile` and the built web pages of
`portal/web`. It exists once and listens on three ports. Compose publishes them on
`127.0.0.1` only.

| Port | For | What it does |
|---|---|---|
| 8080 | EU portal | `/api/*` goes to `portal-eu:8000`, path unchanged. Everything else is the web page. |
| 8081 | US portal | `/api/*` goes to `portal-us:8000`, path unchanged. Everything else is the web page. |
| 8082 | Sign-in | `/realms/ifp/*` (any method) and `/resources/*` (GET, HEAD) go to `keycloak:8080`. Everything else is 404. |

Contract: `docs/contracts/api/edge.md`. Every port answers `GET /healthz` itself with 200
`{"status":"ok","service":"edge","cell":"global"}`.

## What it does to a request

- **`/api/*`.** These headers are removed before the portal sees the request:
  `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval`, `X-IFP-Request-Id` and every
  `X-Forwarded-*` the caller sent (the door writes its own). Cookies of the other cell are
  removed: `ifp_us_*` on port 8080, `ifp_eu_*` on port 8081. A body above 1 MiB is refused
  with 413. Answers are passed on at once and never compressed, so an event stream is not
  held back.
- **Pages.** GET and HEAD only; any other method is 405. Pages carry a content security
  policy, `nosniff`, `X-Frame-Options: DENY` and a referrer policy.
- **Port 8082.** The portal cookies (`ifp_*`) are removed before Keycloak sees the request.
- **Access log.** One JSON line per request, without the query string and without headers.
  Health checks are not logged.

## What it keeps out

- On port 8082 the Keycloak admin console (`/admin`), the master realm, `/health` and
  `/metrics` are not reachable. Path tricks (`..`, `%2e%2e`, `..%2f`) do not get around this.
- The portal ports never reach Keycloak.
- A refusal is JSON with the standard error body:
  `{"error": {"code": "not_found", "message": "...", "audit_ref": null}}`. The codes are
  `not_found` (404), `method_not_allowed` (405), `payload_too_large` (413),
  `portal_unavailable` and `identity_unavailable` (502), and `internal_error` for anything
  else.

## When a service behind the door is down

The door looks a service up when a request comes in. So it starts before the services and
needs no network to become healthy. While a service is down the door answers 502 with the
code `portal_unavailable` (ports 8080, 8081) or `identity_unavailable` (port 8082). The web
page and `/healthz` still work.

## The web pages

The stage `web-build` builds `portal/web` with `node:26-alpine` (`npm ci`, unit tests, then
`vite build`). The files go to `/srv/web`. An unknown path gets `index.html`, because the
pages route themselves. Files under `/assets/` have a hash in their name and are cached for a
year; a missing file there is 404. The page itself is not cached. In the skeleton the page is a placeholder.

## Settings

All optional. The defaults are the service names of the topology.

| Variable | Default | Meaning |
|---|---|---|
| `EDGE_PORTAL_EU` | `portal-eu:8000` | Where `/api/*` of port 8080 goes. |
| `EDGE_PORTAL_US` | `portal-us:8000` | Where `/api/*` of port 8081 goes. |
| `EDGE_KEYCLOAK` | `keycloak:8080` | Where the sign-in paths of port 8082 go. |
| `EDGE_WEB_DEV` | empty | Profile `dev` only: `host:port` of the development server. When set, pages come from there, not from the built files. Compose passes `IFP_WEB_DEV`. |

## How it runs

User 10001, read-only root file system, all capabilities dropped, `no-new-privileges`.
`/tmp` is a memory file system. Caddy's data and config folders are under `/tmp/caddy`, and
Caddy is told to save nothing. The admin interface of Caddy is off. Plain HTTP on purpose:
this is a demo on `127.0.0.1`. Health check: `wget -q --spider http://127.0.0.1:8080/healthz`.

The Caddy program in the base image carries a file capability (to bind ports below 1024).
A program with a file capability cannot start when all capabilities are dropped and
`no-new-privileges` is set. The image therefore holds a plain copy of the program without
that capability. This makes the image larger (161 MB; the base image is 92 MB).

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/edge/Dockerfile -t ifp/edge .
docker build -f deploy/images/edge/Dockerfile --target test .
```

The second command runs the unit tests of the web page and then the route tests of
`tests/run-tests.sh` against a running door with stub services. The cases are in
`TESTPLAN.md`.

## Measured

- Test stage: the web unit tests and 122 route checks passed, 0 failed.
- In the full start: both portals serve the page and `/api/*`, the sign-in pages come
  through port 8082, `/admin/` and the master realm are 404 (`tests/skeleton`, check
  `front-door`).
- A hardened container (as above) was healthy and used about 13 MiB. Measured once.
- Many requests at once: not measured*.
- A stream that stays silent for 120 seconds (case E13, second half): not tested*.

\* Not measured.
