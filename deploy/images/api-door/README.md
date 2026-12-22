# ifp/api-door

The separate door for other internal systems (programs, not people). Caddy `2.11` with a
`Caddyfile`. One per cell: `api-door-eu` on port 8090, `api-door-us` on port 8091. Compose
publishes each on `127.0.0.1` only.

Contract: `docs/contracts/api/api-door.md`. The routes, matched in this order:

| # | Request | Goes to | Notes |
|---|---|---|---|
| 1 | `GET /healthz` | answered by the door | 200 `ok`, `text/plain` |
| 2 | `POST /realms/ifp/protocol/openid-connect/token` | Keycloak | POST only. This is where a system gets its token. |
| 3 | `POST /session/v1/system-sessions` | session-service, as `/v1/system-sessions` | POST only. The prefix `/session` is removed. |
| 4 | `/v1/*` | systems-query | Any method. Path and query string unchanged. |
| 5 | `/mcp/*` | systems-query | Any method. An event stream is passed on at once and has no time limit. |
| 6 | `GET /.well-known/oauth-protected-resource/*` | systems-query | GET only. |
| 7 | `GET /openapi/*` | systems-query | GET only. |
| 8 | everything else | nobody | 404 |

The door adds no credential and checks none. Each service behind it checks the caller's
assertion and token itself.

Before a request goes on, the door removes `X-IFP-Approval`, `X-IFP-Remote-Authorization`,
`Cookie`, `Forwarded` and every `X-Forwarded-*` the caller sent. It writes
`X-Forwarded-For` and `X-Forwarded-Proto` itself. `Authorization`, `X-IFP-Assertion`,
`X-IFP-Request-Id` and the MCP headers go on unchanged. Answers of the services go back
unchanged. The door sends no CORS headers.

It waits 10 seconds for a service to accept and 60 seconds for the answer to begin (not on
`/mcp/*`).

## Refusals

The door's own refusals have an **empty body**.

| Status | When |
|---|---|
| 404 | Any other path. Also `/readyz`, the other paths of Keycloak and of session-service, `/v1`, `/mcp` and `/openapi` without a path below them, and path tricks with `..`. |
| 405 | Another method than POST on routes 2 and 3 (the answer carries `Allow: POST`); another method than GET on routes 6 and 7. |
| 413 | A request body above 1 MiB. |
| 502 | The service behind the door is down. |

The access log is one JSON line per request: time, method, path without its query string,
status, duration and the request id. No header values, no bodies. Health checks are not
logged.

## Settings

All four are required by `start.sh`. The contract gives defaults for the three addresses;
the start script still asks for all four, because the same image serves both cells and a
wrong default would send one cell's calls to the other. Compose sets all four.

| Variable | Example | Meaning |
|---|---|---|
| `DOOR_PORT` | `8090` | The port to listen on, 1024 to 65535. |
| `DOOR_KEYCLOAK` | `keycloak:8080` | Address of Keycloak. |
| `DOOR_SESSION` | `session-service-eu:8000` | Address of this cell's session-service. |
| `DOOR_QUERY` | `systems-query-eu:8000` | Address of this cell's systems-query. |

The start script `start.sh` checks them. A missing setting or a wrong port stops the start
with exit code 64 and a message that names the setting.

## How it runs

User 10001, read-only root file system, all capabilities dropped, `no-new-privileges`.
`/tmp` is a memory file system and holds Caddy's data and config folders. The door
looks a service up when a request comes in, so it starts before the services and needs no
network to become healthy. Health check:
`wget -q --spider http://127.0.0.1:<port>/healthz`.

Like `ifp/edge`, the image holds a plain copy of the Caddy program without its file
capability (see `deploy/images/edge/README.md`).

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/api-door/Dockerfile -t ifp/api-door .
docker build -f deploy/images/api-door/Dockerfile --target test .
```

The second command runs `tests/run-tests.sh` against a running door with stub services. The
cases are in `TESTPLAN.md`.

## Measured

- Test stage: 134 checks passed, 0 failed.
- In the full start both doors are healthy, answer `/healthz` on `http://localhost:8090`
  and `:8091`, and reach Keycloak and systems-query but no database (`tests/skeleton`,
  checks `systems-door-eu`, `systems-door-us`).
- Many requests at once: not measured*.

\* Not measured.
