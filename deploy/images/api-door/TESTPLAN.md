# Test plan: ifp/api-door

The tests are in `tests/run-tests.sh`. They run inside the image while the stage `test` is
built:

```
docker build -f deploy/images/api-door/Dockerfile --target test .
```

The script starts the door with its real `Caddyfile` and start script, and stub services in
place of Keycloak, session-service and systems-query (`tests/stubs.Caddyfile`). A stub
answers with its own name, the method and the path it received. Requests are sent as raw
HTTP, so that paths with `..` arrive unchanged.

The script prints a label with every check. D1, D4, D8 and D9 are cases of
`docs/contracts/api/api-door.md`, section 8. The other labels are local: R = a route of
section 3 of the contract, H = headers, S = stream, L = log, F = a service is down.

## What it must do

| Label | Case |
|---|---|
| D1 | `GET /healthz` answers 200 `ok` as `text/plain`. The health check command passes. |
| R2 | `POST` to the token path reaches Keycloak, path unchanged. |
| R3 | `POST /session/v1/system-sessions` reaches session-service as `/v1/system-sessions`. |
| R4 | `/v1/*` reaches systems-query with GET and POST; path and query string unchanged. |
| R5 | `/mcp/*` reaches systems-query with GET and POST. |
| R6 | `GET /.well-known/oauth-protected-resource/...` reaches systems-query. |
| R7 | `GET /openapi/...` reaches systems-query. |
| H1 | `Authorization`, the assertion, the request id, `Content-Type`, `Accept`, the MCP headers and `Last-Event-ID` go on unchanged. |
| H3 | An answer of a service goes back unchanged, error body included. |
| H4 | The door sends no CORS headers. |
| S1 | An event stream on `/mcp/*` is not held back: each event is there before the next is sent. |
| L1 | The access log has method, path without query string, status, duration and request id. Health checks are not logged. |
| start | With `DOOR_PORT=8091` the door listens on 8091. |

## What it must refuse

| Label | Case |
|---|---|
| H2 | `X-IFP-Approval`, `X-IFP-Remote-Authorization`, `Cookie`, `Forwarded` and forged `X-Forwarded-*` do not reach a service. |
| D9 | GET, PUT, DELETE and PATCH on the token path and the session path: 405 with `Allow: POST`. POST, PUT and DELETE on the metadata path and on an OpenAPI document: 405. Empty body. |
| D4 | Every other path, with GET and POST: 404, empty body, no service is called. Among them `/`, `/readyz`, `/admin/`, the other Keycloak paths (sign-in page, keys, introspection, discovery, the master realm), the other session-service paths, `/v1`, `/mcp`, `/openapi` alone, and path tricks with `..`. |
| D8 | A body of 2 MiB: 413, empty body. A body of exactly 1 MiB is passed on. |
| F1 | With the services down: 502 with an empty body on every forwarded route; `/healthz` still answers 200. |
| start | A start without `DOOR_PORT`, `DOOR_KEYCLOAK`, `DOOR_SESSION` or `DOOR_QUERY`: exit 64, and the message names the setting. A port below 1024. A port that is not a number. |

## Checked in the running platform

| # | Case | How |
|---|---|---|
| D1 | Both doors answer `/healthz` on their own port. | `docker compose -f tests/skeleton/compose.yaml up --build systems-door-eu systems-door-us` |
| D10 | The doors are published on `127.0.0.1` only. | `sh tests/skeleton/check.sh`, part 2 (or the commands of `tests/README.md`) |
| 20 | The container runs as user 10001 with a read-only root and no capabilities, and is healthy. | `docker compose ps api-door-eu api-door-us` in a full start |

## Not tested

- D2, D3, D5 (the part "nothing reaches session-service" with the real service), D6, D7:
  they need the real services behind the door. Those are stubs in the skeleton.
- Many requests at once*.

\* Not tried.
