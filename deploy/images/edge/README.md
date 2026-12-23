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

- **`/api/*`.** Method, path, query, body and `Host` go on unchanged. These headers are
  removed before the portal sees the request: `Authorization`, `X-IFP-Assertion`,
  `X-IFP-Approval`, `X-IFP-Request-Id`, `X-IFP-Remote-Authorization` and every
  `X-Forwarded-*` the caller sent (the door writes its own). `Cookie`, `Origin`,
  `X-CSRFToken` and `Last-Event-ID` are kept. Cookies of the other cell are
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

The pages are the React application of `portal/web`, built inside the image. The stages
`web-deps`, `web-test` and `web-build` run exactly what `portal/web/Dockerfile` runs (its stages
`deps`, `test` and `build`):

| Stage | What runs |
|---|---|
| `web-deps` | `npm ci`; the sources, `public/` (the icon), `scripts/`, the lint and client settings, and the committed OpenAPI document at `/api-contract/` |
| `web-test` | type check, lint (`oxlint`, no warning allowed), unit tests, and the check that the committed typed client equals one generated again (WEB-01, WEB-02) |
| `web-build` | `npm run build`, then `scripts/check-dist.mjs`: only `index.html`, `favicon.svg` and `assets/<name>.<hash>.js|css`, the same for both cells, no other address |

Only `dist/` is copied to `/srv/web`; the door holds no Node.js, no source and no `node_modules`
(EDG-17). The test stage compares the two Dockerfiles (case W1): if someone changes the web
stages of one and not the other, the build fails, so the two copies cannot drift apart.

Both portal ports serve the same files; the page learns its cell from `GET /api/v1/me`. An
unknown path gets `index.html` (status 200, the React router shows the screen, or "There is no
such page"). Files under `/assets/` have a hash in their name and are cached for a year
(`public, max-age=31536000, immutable`); a missing file there is 404 `not_found`, never the
page. `index.html`, the fallback and `/favicon.svg` are `no-cache`. Static files are compressed
(`zstd`, `gzip`) when the browser accepts it; `/api/*` never is.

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

The second command runs the web gate (stage `web-test`) and then the route tests of
`tests/run-tests.sh` against a running door with stub services. The cases are in
`TESTPLAN.md`.

Checks in `checks/`, from the repository root:

| Script | Where | What |
|---|---|---|
| `checks/l3.sh` | a throw-away project `ifp-t24` (no published port, removed at the end) | the real image, hardened as the platform runs it, in front of stand-ins for the portals and Keycloak; the real `welcome`. Header and cookie stripping through Docker's names, an event stream of one event per second, 120 seconds of silence, health with nothing behind the door, `welcome` waiting for a stopped door (JWL-13), memory, stop |
| `checks/stack_check.sh` | the running platform | EDG-02 to EDG-12 and EDG-18 from the host and from a scripted browser; EDG-13 to EDG-15 through `services/sample-system/checks/stack_check.sh` (the systems door, branch 33); EDG-16 as an expected failure of branch 37 |
| `checks/s1_browser.sh` | the running platform | milestone S1 in Chromium: the person's walk below (WEB-07 to WEB-10) |

```
sh deploy/images/edge/checks/l3.sh
COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/stack_check.sh
COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/s1_browser.sh
```

`s1_browser.sh` runs Chromium (Playwright 1.66.1, image
`mcr.microsoft.com/playwright:v1.66.1-noble`) in a throw-away container in the network view of
`edge`, so `http://localhost:8080` is the front door exactly as for a person on the host. It
first waits until `welcome` has ended with code 0 (`docker inspect`: `exited 0`; `docker compose
wait` alone can return while the job is still "created") and takes the login of `rob.risk` from
the banner on welcome's stdout.

## Milestone S1 by hand

1. Start the platform with the stand-in model, from the repository root:
   `IFP_LOCAL_ROUTE=stub docker compose up --build -d` (about 5 minutes on a warm build cache).
2. Wait for the welcome text: `docker compose logs -f welcome` until it shows the closing line
   of `=`, or `docker compose wait welcome`. Check `docker compose ps -a welcome`: "Exited (0)".
   The banner says `Views built:   EU 8 of 8 live    US 8 of 8 live` and
   `local model: stub (IFP_LOCAL_ROUTE=stub)`, and lists the logins.
3. Open `http://localhost:8080` in a browser. The sign-in screen says "EU cell". Click "Sign in".
4. The browser goes to `http://localhost:8082/realms/ifp/...`, the sign-in page. Type the login
   of the EU risk analyst as printed: user `rob.risk`, password `demo-rob.risk`.
5. Back on `http://localhost:8080`, "Where are you working?" lists exactly the three contexts the
   banner printed for `rob.risk`: Mandate M-EU-001 (EU), Mandate M-EU-002 (EU), Public (EU). Pick
   "Mandate M-EU-001 (EU)".
6. The Ask screen shows, before you type: the context band "Mandate M-EU-001 (EU)" with "EU cell",
   the agent chip "Automatic", the time chip "Latest", and the model line "Your question will be
   answered by the built-in stand-in model, inside the EU cell."
7. Type "Which factor exposures moved most this week in mandate M-EU-001?" and press Send. Status
   lines appear (checking access, reading the view, writing, filing); no answer text yet.
8. After about 2 seconds the answer appears with "Evidence verified" and citation markers
   (MOMENTUM -0.12 first). The Facts tab lists the verified rows; the Receipt tab shows the audit
   reference `evt_...` and "Local model stub, ran in the EU cell".
9. Sign out with "Sign out". To stop: `docker compose down` (add `-v` to forget everything).

## Measured

On one machine (Windows 11, Docker Desktop), 23 Dec 2026, branch 24 on main 1933abb. The full
runs are in `TESTPLAN.md`.

- Test stage: the web gate (type check; oxlint 0 warnings, 0 errors; 95 unit tests; the typed
  client check) and 158 route checks, 0 failed.
- L3: one event per second through the door, each read within 1 ms of being sent; a stream
  silent for 120 seconds still delivered its last event; the hardened door used 16 MiB after the
  tests and stopped with exit code 0.
- The one command with new volumes: 4 min 51 s; `welcome` exited 0, 8 of 8 views live per cell.
  `stack_check.sh` 99 checks ok; `s1_browser.sh` 36 checks ok, the slice question answered in
  1.4 s in Chromium. The door at 41 MiB of its 64 MiB after the checks (contract: 15 idle, 22
  peak, measured on the skeleton with a placeholder page).
- The image is 161 MB (the Caddy base image 92 MB); it declares no volume (4.5).
- Many requests at once: not measured*.

\* Not measured.
