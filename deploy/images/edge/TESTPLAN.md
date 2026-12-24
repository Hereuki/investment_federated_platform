# Test plan: ifp/edge

Three levels:

| Level | Command (from the repository root) | Where the cases are |
|---|---|---|
| L1, image | `docker build -f deploy/images/edge/Dockerfile --target test .` | `tests/run-tests.sh` (route tests inside the image); stage `web-test` (the web gate of `portal/web`) |
| L3, throw-away project | `sh deploy/images/edge/checks/l3.sh` | `checks/compose.l3.yaml`, `checks/l3_front_door.py`, `checks/l3_stub.py` |
| L4, running platform | `COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/stack_check.sh` and `.../s1_browser.sh` | `checks/stack_check.sh`, `checks/stack_browser.py`, `checks/s1_browser.mjs` |

The route tests start the door with its real `Caddyfile`, and stub services in place of the two
portals and Keycloak (`tests/stubs.Caddyfile`). A stub answers with its own name, the method
and the path it received. Requests are sent as raw HTTP, so that paths with `..` arrive
unchanged. The case numbers E1 to E16 are those of `docs/contracts/api/edge.md`, section 11;
E0 and E17 are added here; EDG-nn are the cases of `docs/test-plans/front-door.md`; W1 is the
drift check of the web stages. Every script prints the case number with every check.

## The cases of the test plan (`docs/test-plans/front-door.md`)

| Id | Where | What is checked |
|---|---|---|
| EDG-01 | L1 (E0) | `caddy validate` on the `Caddyfile` as shipped; the build fails otherwise |
| EDG-02 | L4 `stack_check.sh`, `s1_browser.sh` | `http://localhost:8080/` and `:8081/` are the page; `/api/v1/me` gives `eu` on 8080 and `us` on 8081; in Chromium the badge says "EU cell" and "US cell" |
| EDG-03 | L4 `stack_check.sh` | `GET :8080/api/v1/contexts` without a cookie: 401 from the EU portal (and 401 on 8081) |
| EDG-04 | L4 `stack_check.sh`, `s1_browser.sh` | `/api/v1/auth/login` answers 302 to `http://localhost:8082/realms/ifp/protocol/openid-connect/auth?...`; that address is Keycloak's sign-in form of realm `ifp`; its style sheet comes through 8082 |
| EDG-05 | L1 (E10), L3, L4 `stack_check.sh` | `/`, `/admin/...`, the master realm, `/metrics`, `/health/...`, `..` tricks on 8082: 404 `not_found` from the door; the realm's OpenID configuration: 200 from Keycloak |
| EDG-06 | L4 `stack_check.sh` | of every container of the project only `edge` (8080, 8081, 8082) and `api-door-eu`/`-us` (8090, 8091) publish, all on `127.0.0.1` |
| EDG-07 | L4 `stack_check.sh` | from the host, every non-loopback IPv4 address of the host on 8080-8082: no answer; from a container on Docker's default bridge (outside the project's networks), the bridge gateway on 8080-8082: refused. Docker Desktop's name `host.docker.internal` does reach the ports: it is Docker Desktop's way to the host's loopback, not a network address of the host (noted, not counted) |
| EDG-08 | L1, L4 `stack_check.sh` | `/v1/risk/...`, `/v1/turns`, `/mcp/...`, `/readyz`, `/query-api-eu/readyz` on 8080: the page (`index.html`), never a service's answer; `POST /v1/turns`: 405. The test plan says "404"; `edge.md` 4.1 row 3 (the contract) answers every other GET with the page, where the React router shows "There is no such page". What the case guards (only the page and `/api/` exist) is what is checked |
| EDG-09 | L4 `stack_check.sh` | from `edge`, none of 23 service and database names (ask-service, query-api, session-service, gateway, audit, registry, agent, databases, Kafka, Ontop slot, the US cell, api-door, broker, models) resolves |
| EDG-10 | L1, L3, L4 `stack_check.sh`, `stack_browser.py` | on 8080: `Host: localhost:8081`, `Host: portal-us:8000`, an absolute address of `portal-us`, `X-Forwarded-Host`, `..` in the path: always the EU portal, never the US one (and the mirror on 8081); a US session cookie sent to 8080, as itself or renamed, signs nobody in; forged platform headers: still 401 |
| EDG-11 | L3, L4 `stack_browser.py`, `s1_browser.sh` | L3: one event per second upstream, each read within 200 ms of being sent, one second apart, not compressed. L4: the stream of the slice question through the door: the status events are read while the run is going, about 1.1 s before `done`; in Chromium the status lines show before the answer |
| EDG-12 | L4 `stack_browser.py`, `stack_check.sh`, `s1_browser.sh` | after sign-in on 8080: `ifp_eu_session` HttpOnly, SameSite=Lax, Path=/api, no Secure; the sign-in cookie and the CSRF cookie likewise without Secure. With `COOKIE_SECURE=true` (the portal's own code in a second process inside `portal-eu`, the running server unchanged) all three carry Secure |
| EDG-13 | L4 `stack_check.sh` -> `services/sample-system/checks/stack_check.sh` (branch 33); L3 `services/sample-system/checks/l3.sh` | the sample system's own loop succeeded (`/v1/status`), and a whole round made through the door by the probe: token, system session, both operations, envelopes verified. Not run yet - integration |
| EDG-14 | L4 `stack_check.sh` -> `services/sample-system/checks/stack_check.sh` (branch 33); L3 | through `127.0.0.1:8090` from the host without credentials: portal, Keycloak admin, sign-in page, `ask-service` and other session paths: 404; the agents' query API and the steward path with the sample system's own session (probe D6): 404 `not_found`. Without credentials `/v1/<agent contract>/...` reaches `systems-query` and is 401 there (step 1 comes before step 5), so that part needs the system's credentials. Not run yet - integration |
| EDG-15 | L4 `stack_check.sh` -> `services/sample-system/checks/stack_check.sh` (branch 33); L3 | of every service of the project, only `keycloak`, `session-service-eu`, `systems-query-eu` and `sample-system-eu` resolve from `api-door-eu`, and its networks are exactly `eu-systems-door`, `eu-systems`, `eu-systems-client`, `eu-id-systems`. Resolved by the contracts: `api-door.md` routes 2 to 7 and design section 14 (`<cell>-id-systems`) give the door Keycloak's token path as a third upstream, and `sample-system-eu` shares `eu-systems-client` as its client (the door forwards nothing to it); `docs/test-plans/front-door.md` EDG-15 now says so. Not run yet - integration |
| EDG-16 | L4, expected failure | a taken host port: a plain error naming the port, in the runbook. Branch 37 |
| EDG-17 | L1, L4 `stack_check.sh` | `/srv/web` holds `index.html`, `favicon.svg`, hashed script and style sheet, since branch 38 the bundled Inter font (`assets/inter-*.woff2`, and `.woff`), and nothing else; no `node`, `npm`, `/web` or `node_modules` in the image or the running container; the web gate passed before the image was tested |
| EDG-18 | L1, L3, L4 `stack_check.sh` | the probe is the contract's (`wget -q --spider http://127.0.0.1:<port>/healthz`); it passes with nothing behind the door and fails when the door does not answer (L1); in the running platform `edge`, `api-door-eu` and `api-door-us` are healthy and the names they forward to resolve from them (`portal-eu`, `portal-us`, `keycloak`; `keycloak`, `session-service-<cell>`, `systems-query-<cell>`). The test plan says "healthy only when its upstream names resolve"; `edge.md` 2 and 9 (the contract) say the door waits for nothing and its `/healthz` is 200 as soon as Caddy listens, so the probe can fail only for the door itself |

The expected failures are real probes in `stack_check.sh`: while they fail they print `xfail`;
once one passes it prints `XPASS` and counts as a failure, so the delivering branch removes the
mark (as `pytest.mark.xfail(strict=True)`).

## L1: what it must do

| # | Case |
|---|---|
| E0 | The `Caddyfile` is valid as shipped, with its default addresses (EDG-01). |
| W1 | The stages `web-deps`, `web-test` and `web-build` copy the same files and run the same commands as the stages `deps`, `test` and `build` of `portal/web/Dockerfile`. |
| EDG-17 | The built files and nothing else are in `/srv/web`; no Node.js; the web gate passed. |
| E1 | `GET /healthz` answers 200 and the JSON `{"status":"ok","service":"edge","cell":"global"}` on ports 8080, 8081 and 8082. The contract's health check command passes. |
| E2 | `/api/v1/me` on 8080 reaches the EU portal and on 8081 the US portal. Method, path and query string arrive unchanged. |
| E3 | `/ask`, `/c/cnv_x`, `/` and `/steward/quality` give the web page, with `Cache-Control: no-cache` and the security headers; `HEAD` too. `/favicon.svg` is the icon (`image/svg+xml`, `no-cache`), not the page. |
| E4 | A script and a style sheet under `/assets/` are cached for a year (`immutable`), with their types. They are compressed; an API answer is never compressed. Since branch 38 the bundled font too: 200, `font/woff2`, cached for a year (162 route tests pass, 24 Dec 2026). |
| EDG-08 | Paths of other services on 8080 give the page; no stub is called. |
| EDG-10 | Host headers, an absolute address and `..` aimed at the US portal on 8080 reach the EU portal. |
| E7 | `Authorization`, `X-IFP-Assertion`, `X-IFP-Approval`, `X-IFP-Request-Id` and `X-IFP-Remote-Authorization` do not reach the portal; `X-Forwarded-*` are written by the door. |
| E8 | On 8080 the portal gets `ifp_eu_session` and other cookies, not `ifp_us_session`. The mirror on 8081. |
| E9 | On 8082 Keycloak gets its own cookies, not the portal's `ifp_*` cookies. |
| E11 | On 8082 `GET /resources/...` and `POST /realms/ifp/...` reach Keycloak with `Host: localhost:8082` and `X-Forwarded-Proto: http`. |
| E13 | An event stream is not held back: each event is there before the next is sent. |
| E15 | A request with `Host: edge:8080` is routed like `localhost:8080`. |
| E16 | The access log has no query string, no cookie and no `Authorization` header. Health checks are not logged. |
| E17 | With `EDGE_WEB_DEV` set, pages come from the development server; `/api/*` still goes to the portal. |
| EDG-18 | The health check passes with no service up and fails with the door stopped. |

## L1: what it must refuse

| # | Case |
|---|---|
| E5 | A missing file under `/assets/` is 404 `not_found`, without the cache header of an asset. |
| E6 | `POST` to a page is 405 `method_not_allowed`. |
| E10 | Ports 8080 and 8081 never reach Keycloak. On 8082 everything but the realm's paths is 404 and Keycloak is not called: `/`, `/admin` and below, the master realm, another realm name, `/metrics`, `/health/ready`, and path tricks with `..`. |
| E12 | With the services down: `/api/*` gives 502 `portal_unavailable`, the sign-in paths give 502 `identity_unavailable`; `/healthz` and the page still answer 200. |
| E14 | A body of 2 MiB to `/api/v1/turns` is 413 `payload_too_large`; exactly 1 MiB is passed on. |

## L3 (`checks/l3.sh`, project `ifp-t24`)

The real image with the hardening of the rendered Compose files (uid 10001, read-only root,
`/tmp` in memory, no capability, `no-new-privileges`, 64 MiB), on internal networks named as in
the topology; stand-ins `portal-eu`, `portal-us` (port 8000) and `keycloak` (port 8080) that
answer with what they received; the real `ifp/welcome`; a tester in the network namespace of
`edge`.

| Step | Cases |
|---|---|
| 1 | EDG-18: `edge` alone turns healthy with the contract's probe; E12: 502 `portal_unavailable` and `identity_unavailable` in the error shape, the page still 200 |
| 2 | E2, E7, E8, E9, E11 through Docker's names; EDG-05; EDG-10; EDG-11 (one event per second, each read within 200 ms, a second apart, not compressed); E13 second half (120 seconds without a byte, then the last event still arrives) |
| 3 | JWL-13 of `welcome`: with `portal-us` stopped, `welcome` keeps waiting and writes nothing on stdout; when it is back, the banner without a warning, exit 0 |
| 4 | the container's user, read-only root, capabilities; memory below 64 MiB; SIGTERM gives exit code 0 |

## L4: milestone S1 in the browser (`checks/s1_browser.sh`)

Chromium through the running front door, as a person: `http://localhost:8080`, the sign-in
screen ("EU cell"), Keycloak's page on 8082 with the login of `rob.risk` read from the banner,
the context picker with exactly the printed contexts (WEB-07), the Ask screen with the context
band, "Automatic", "Latest" and the model line before typing (WEB-08), the slice question with
status lines, citations, verified facts and a receipt with audit reference and model (WEB-09),
no answer text while progress is shown or before the receipt (WEB-10). On the way: the stream is
`text/event-stream` and not compressed, the page carries the content security policy, the
script is immutable, the icon is the SVG, the browser refuses nothing under the policy, every
request goes to 8080 or 8082, only the EU cookies are held, nothing is stored; 8081 serves the
same build and names the US cell and does not see the EU sign-in; sign-out ends the session.

## Measured runs

One machine (Windows 11, Docker Desktop), 23 Dec 2026, branch `feat/edge-front-door` on main
1933abb.

| Run | Result |
|---|---|
| `docker build -f deploy/images/edge/Dockerfile --target test .` | stage `web-test`: type check passes, oxlint "Found 0 warnings and 0 errors", 95 unit tests in 7 files pass, the committed client equals the generated one; then `ifp/edge tests: 158 passed, 0 failed` (E0 to E17, EDG-01, -08, -10, -17, -18, W1) |
| W1 shown to fail | `npm run lint` changed to `npm run lint --quiet` in a copy of `portal/web/Dockerfile`: the stage comparison says DIFFERENT |
| `sh deploy/images/edge/checks/l3.sh` | `front door L3: all ok`: 15 steps ok, the tester 37 checks ok. `edge` alone healthy after 8 s; E12 502s in the error shape. One event per second through 8081: lags 0 to 1 ms, gaps 1.0 s. After 120.0 s of silence the last event arrived (lag 0 ms). JWL-13: 15 s waiting with nothing on stdout, then the banner, exit 0. `edge` at 16 MiB of 64 after the tests; SIGTERM, exit code 0. Project removed: 0 containers, 0 networks, its 3 images |
| The one command, `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main up --build -d`, new volumes except `ifp-main_models` | 4 min 51 s; `welcome` `exited 0`; 102 containers running, 19 jobs exited 0; banner: `EU 8 of 8 live    US 8 of 8 live`, `local model: stub (IFP_LOCAL_ROUTE=stub)` |
| `COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/stack_check.sh` | `front door on the running platform: all ok`: 99 checks ok, 0 failed; `xfail` EDG-13, EDG-14, EDG-15 (branch 33), EDG-16 (branch 37) (branch 24's run; since branch 33 EDG-13 to EDG-15 are one counted check that runs `services/sample-system/checks/stack_check.sh`; on the full stack of the integration of phase D it passes: `front door on the running platform: all ok`, 100 ok, `xfail` EDG-16 only, 939 s). EDG-07: five host addresses (169.254.83.107, 172.21.176.1, 172.31.112.1, 192.168.1.172, 192.168.16.1) no answer on 8080-8082; the bridge gateway 172.17.0.1 refused; `host.docker.internal` answered (Docker Desktop, noted). EDG-11: the slice question's status events read 0.95 s before `done`, in 6 separate moments for 20 events. EDG-12: the demo cookies without Secure; with `COOKIE_SECURE=true` all three with Secure |
| `stack_browser.py` again after a fix of how the sign-in cookie is picked (the cookie as set, not its deletion) | 15 checks ok: `ifp_eu_login` HttpOnly, Lax, `Max-Age=600`, no Secure; status events 1.02 s before `done` |
| `COMPOSE="docker compose -p ifp-main" sh deploy/images/edge/checks/s1_browser.sh` | `S1 in the browser: all ok`, 36 checks ok (twice on this start; the second run after a change of a detail text only). The slice question answered in 1.4 and 1.5 s, "Evidence verified", 8 markers, 8 of 8 fact rows verified, receipt `evt_...`, "Local model stub, ran in the EU cell"; the first status line 0.9 to 1.0 s before the answer |
| `edge` in the running platform | healthy; 41 MiB of 64 after the checks and two browser walks (`docker stats`) |
| Regressions on the same start | `portal/web/checks/slice_browser.sh` all ok (24); `portal/api/checks/slice_check.sh` all ok; `services/ask-service/checks/slice_check.sh` all ok; `agents/_runtime/checks/slice_check.sh` all ok; `services/query-api/checks/slice_check.sh` all ok; `IFP_PROJECT=ifp-main sh deploy/images/keycloak/tests/stack.sh` "all checks hold"; `audit-service-eu` verify: 221 events, 8 anchors, 0 findings, intact (US: 129, 4, 0, intact) |

## Not tested

- Many requests at once*.
- More than six event streams from one browser (the HTTP/1.1 limit stated in `edge.md` 6)*.
- The development server through the door (profile `dev`) in the running platform*: L1 E17 only.

\* Not tried.
