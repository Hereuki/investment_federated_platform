# Test plan: ifp/edge

The route tests are in `tests/run-tests.sh`. They run inside the image while the stage `test`
is built. The stage first needs the unit tests of the web page to have passed.

```
docker build -f deploy/images/edge/Dockerfile --target test .
```

The script starts the door with its real `Caddyfile`, and stub services in place of the two
portals and Keycloak (`tests/stubs.Caddyfile`). A stub answers with its own name, the method
and the path it received. Requests are sent as raw HTTP, so that paths with `..` arrive
unchanged. The case numbers E1 to E16 are those of `docs/contracts/api/edge.md`, section 11.
E0 and E17 are added here. The script prints the number with every check.

## What it must do

| # | Case |
|---|---|
| E0 | The `Caddyfile` is valid as shipped, with its default addresses. |
| E1 | `GET /healthz` answers 200 and the JSON `{"status":"ok","service":"edge","cell":"global"}` on ports 8080, 8081 and 8082. The contract's health check command passes. |
| E2 | `/api/v1/me` on 8080 reaches the EU portal and on 8081 the US portal. Method, path and query string arrive unchanged. |
| E3 | `/ask` and `/c/cnv_x` give the web page, with `Cache-Control: no-cache` and the security headers. |
| E4 | A file under `/assets/` is cached for a year (`immutable`). It is compressed; an API answer is never compressed. |
| E7 | `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval` and `X-IFP-Request-Id` do not reach the portal; `X-Forwarded-For` is written by the door. |
| E8 | On 8080 the portal gets `ifp_eu_session` and other cookies, not `ifp_us_session`. The mirror on 8081. |
| E9 | On 8082 Keycloak gets its own cookies, not the portal's `ifp_*` cookies. |
| E11 | On 8082 `GET /resources/...` and `POST /realms/ifp/...` reach Keycloak with `Host: localhost:8082` and `X-Forwarded-Proto: http`. |
| E13 | An event stream is not held back: each event is there before the next is sent. |
| E15 | A request with `Host: edge:8080` is routed like `localhost:8080`. |
| E16 | The access log has no query string, no cookie and no `Authorization` header. Health checks are not logged. |
| E17 | With `EDGE_WEB_DEV` set, pages come from the development server; `/api/*` still goes to the portal. |

## What it must refuse

| # | Case |
|---|---|
| E5 | A missing file under `/assets/` is 404 `not_found`, without the cache header of an asset. |
| E6 | `POST` to a page is 405 `method_not_allowed`. |
| E10 | Ports 8080 and 8081 never reach Keycloak. On 8082 everything but the realm's paths is 404 and Keycloak is not called: `/`, `/admin` and below, the master realm, another realm name, `/metrics`, `/health/ready`, and path tricks with `..`. |
| E12 | With the services down: `/api/*` gives 502 `portal_unavailable`, the sign-in paths give 502 `identity_unavailable`; `/healthz` and the page still answer 200. |
| E14 | A body of 2 MiB to `/api/v1/turns` is 413 `payload_too_large`. |

## Web page unit tests

Run by the stage `web-test` (`vitest`), see `portal/web/TESTPLAN.md`.

## Checked in the running platform

| # | Case | How |
|---|---|---|
| E20 | Only ports 8080, 8081, 8082, 8090 and 8091 are published, all on `127.0.0.1`. | `sh tests/skeleton/check.sh`, part 2 (or the commands of `tests/README.md`) |
| 20 | The container runs as user 10001 with a read-only root and no capabilities, and is healthy. | `docker compose ps edge` in a full start |
| 21 | Through this door a real Keycloak signs a demo user of each cell in; the admin console and the master realm are 404. | `docker compose -f tests/skeleton/compose.yaml up --build front-door` |

## Not tested

- A real browser*.
- E13, second half: a stream that stays open for 120 seconds without traffic*.
- E21, E22: they need the real portal and a real question. The portal is a stub in the skeleton.
- Many requests at once*.

\* Not tried.
