# Test plan - front door

| | |
|---|---|
| Element | `edge` (the door for people: ports 8080, 8081, 8082) and `api-door-<cell>` (the door for other internal systems: ports 8090, 8091). One image, Caddy with the built React files copied in |
| Folder | `deploy/images/edge/` |
| Design | sections 2.1, 2.8, 4.1, 7.2, 7.3, 14; build brief shape 3 |
| Enforcement | none; it limits **what can be reached from the host** |

## What it must do

1. Publish plain HTTP on `127.0.0.1` only: 8080 (EU web application), 8081 (US web application), 8082
   (sign-in), 8090 and 8091 (systems doors).
2. On 8080 and 8081: serve the React files; pass `/api/` to that cell's portal and nothing else.
3. On 8082: forward **only the realm's sign-in and token paths** to Keycloak.
4. On 8090 and 8091: forward only two things - the session service's token path for systems and the systems
   query API.
5. Pass cookies and the event stream through untouched (no buffering of a stream).
6. Need no certificate, no host name to resolve and no file on the host.

## What it must refuse

- Any connection that does not arrive on `127.0.0.1` (the ports are not bound on other addresses).
- The Keycloak admin console and every Keycloak path outside the realm's sign-in and token paths.
- Any path to a platform service other than the listed ones: there is no route from a door to `ask-service`,
  the agents' query API, the gateway, a database or an Ontop slot.
- EU traffic to the US portal and the reverse: port 8080 can only reach `portal-eu`.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| EDG-01 | L1 | Check the door's configuration file with the server's own validator in the image build | Valid; the build fails otherwise | conventions |
| EDG-02 | L4 | `GET http://localhost:8080/` and `:8081/` from the host | The web application's page; a badge for the right cell | shape 3 |
| EDG-03 | L4 | `GET http://localhost:8080/api/v1/contexts` with no cookie | 401 from the EU portal | design 6.3 |
| EDG-04 | L4 | Open the sign-in address the portal redirects to on 8082 | Keycloak's sign-in page for the realm | design 4.1 |
| EDG-05 | L4 | `GET http://localhost:8082/admin/`, the master-realm paths, the management and metrics paths | Not forwarded (404 from the door) | fix C8 |
| EDG-06 | L4 | Inspect the published ports of every container of the project | Only `edge` (8080, 8081, 8082) and the two `api-door` containers (8090, 8091) publish, all on `127.0.0.1` | conventions, design 7.2 |
| EDG-07 | L4 | From another container outside the project's networks, connect to the host's ports on a non-loopback address | Refused | shape 3 |
| EDG-08 | L4 | Through 8080, ask for paths that would reach other services (`/v1/risk/...`, `/mcp/...`, `/readyz` of a service) | 404: only the page and `/api/` exist | design 14 |
| EDG-09 | L4 | From `edge`, resolve `ask-service-eu`, `query-api-eu`, `session-service-eu`, any database | No route | design 7.2 |
| EDG-10 | L4 | A request to port 8080 with a Host header or path aimed at the US portal | Served by the EU portal or refused; never the US portal | decision Q2 |
| EDG-11 | L4 | Open an event stream through the door and send one event per second upstream | Each event arrives within about a second: no buffering | design 6.3 |
| EDG-12 | L4 | Sign in on 8080 and read the response headers | The cookie `ifp_eu_session` is HttpOnly, SameSite=Lax, has no `Secure` flag in the demo setting; with the setting on, the flag is present | shape 3 |
| EDG-13 | L4 | Systems door: the sample system gets a token and calls its two operations through 8090 | Both succeed | decision D13 |
| EDG-14 | L4 | Through 8090, ask for the agents' query API paths, the portal, Keycloak admin, `ask-service` | 404 | fix G1, design 2.8 |
| EDG-15 | L4 | From `api-door-eu`, resolve anything but its upstreams `keycloak` (the realm's token path only, network `<cell>-id-systems`), `session-service-eu`, `systems-query-eu`, and its client `sample-system-eu` (network `<cell>-systems-client`; the door forwards nothing to it) | No route | design 7.2, 14; `api/api-door.md` 2, 4 |
| EDG-16 | L4 | Start with a port already taken on the host | A plain error naming the port; documented in the runbook | hand-over |
| EDG-17 | L1 | The React build inside the image | The image holds the built files; the default start needs no Node.js on the host or at run time | owner's hand-over rule |
| EDG-18 | L4 | Health check of each door | Healthy only when its upstream names resolve | fix H3 |

## Test data

- The running stack; the sample system's registration.

## How to run

```
docker compose build edge
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k door
```
