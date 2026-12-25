# api-door: the systems door

Terms used here:

- **Registered system**: another internal program (not a person, not an agent) that the firm has
  approved to read through the platform. It has a Keycloak client, a key pair of its own and a
  system contract (`generated-layout.md`, section 6).
- **Door**: a container that publishes a port on the host and forwards a fixed list of paths.

## 1. Purpose

`api-door-<cell>` is the separate way in for registered systems, away from the door people use
(`edge`). It forwards a short, fixed list of paths to three services and answers 404 to
everything else. It checks no credential and changes no content: every forwarded service checks
the call exactly as if it had come from inside.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `api-door-<cell>` |
| Image | `ifp/api-door` (`deploy/images/api-door/Dockerfile`), `FROM caddy:2.11`, holding one `Caddyfile` |
| Host port | `127.0.0.1:8090` (EU), `127.0.0.1:8091` (US), plain HTTP. Inside Docker: `http://api-door-<cell>:<the same port>` |
| Networks | `<cell>-systems-door` (lets it publish the port), `<cell>-systems` (to `session-service` and `systems-query`), `<cell>-systems-client` (from `sample-system`), `<cell>-id-systems` (to Keycloak) |
| Waits for | nothing; a forwarded service that is not up yet gives 502 |
| Memory limit | 64 MiB (measured: 12 MiB idle, peak 20) |
| Health check | `wget -q --spider http://127.0.0.1:<port>/healthz` (`topology.yaml`, `healthchecks.caddy_door`) |
| User, file system, rights | as `edge` (`api/edge.md`, section 2): uid 10001 set in the image; read-only root; `/tmp` a memory file system that holds Caddy's data and config folders; all capabilities dropped; `no-new-privileges`. Fields of the image's entry in `topology.yaml` (`hardening`) |
| Stop | exits with code 0 on SIGTERM (measured) |

## 3. Settings

| Variable | Default | Meaning |
|---|---|---|
| `DOOR_PORT` | `8090` (EU), `8091` (US) | the port it listens on |
| `DOOR_KEYCLOAK` | `keycloak:8080` | where the token path goes |
| `DOOR_SESSION` | `session-service-<cell>:8000` | where `/session/*` goes |
| `DOOR_QUERY` | `systems-query-<cell>:8000` | where the query paths go |

"Default" here means the value `topology.yaml` gives. The image itself has **no** default: its
start script refuses to start (exit code other than 0, one plain line on stderr) unless all four
variables are set, and unless `DOOR_PORT` is a number from 1024 to 65535. A default inside the
image would name one cell's services, and a door started without its settings would then
forward into the wrong cell.

## 4. Routes

Matched in this order. `<contract>` is a system contract, for example `sys-sample-dashboard`.

| # | Method and path at the door | Forwarded to | Notes |
|---|---|---|---|
| 1 | `GET /healthz` | answered by the door | 200, body `ok`, `Content-Type: text/plain` |
| 2 | `POST /realms/ifp/protocol/openid-connect/token` | `keycloak:8080`, path unchanged | client-credentials sign-in of a system (`api/keycloak-realm.md`, 7.3). Any other method: 405 |
| 3 | `POST /session/v1/system-sessions` | `session-service-<cell>:8000` as `POST /v1/system-sessions` | the prefix `/session` is removed (`api/session-service.md`, 5.5). Every other path under `/session/`: 404 |
| 4 | `POST /v1/<contract>/<operation>`, `GET /v1/keys/envelope` | `systems-query-<cell>:8000`, path unchanged | the system's operations on the REST surface, and the public key that verifies their envelopes (`api/query-api.md`, 5.6) |
| 5 | `POST /mcp/<contract>`, `GET /mcp/<contract>` | `systems-query-<cell>:8000` | the same operations, MCP surface |
| 6 | `GET /.well-known/oauth-protected-resource/mcp/<contract>` | `systems-query-<cell>:8000` | the metadata document an MCP client asks for first (`api/query-api.md`, 5.4). Other methods: 405 |
| 7 | `GET /openapi/<contract>.json` | `systems-query-<cell>:8000` | the contract's OpenAPI document. Other methods: 405 |
| 8 | everything else, including `/readyz`, `/admin`, `/realms/master/*` and every path not listed above | - | 404, empty body |

Under route 4 the door forwards any path that starts with `/v1/`; which of them exist for a
system is decided by `systems-query` (steward and platform-only paths do not exist in systems
mode and answer 404 there).

## 5. What the door does to a request and a response

| Topic | Rule |
|---|---|
| Headers passed on unchanged | `Authorization`, `X-IFP-Assertion`, `X-IFP-Request-Id`, `Content-Type`, `Accept`, `Mcp-Session-Id`, `MCP-Protocol-Version`, `Last-Event-ID` |
| Headers removed from the request | `X-IFP-Approval`, `X-IFP-Remote-Authorization`, `Cookie`, `X-Forwarded-*`, `Forwarded` (the door sets `X-Forwarded-For` and `X-Forwarded-Proto` itself) |
| Service assertion | made and signed by the calling system with its own key; `aud` and `pth` name the forwarded service and the path that service sees (for route 3: `session-service`, `/v1/system-sessions`). The door cannot make one: it holds no key |
| Body limit | 1 MiB; more: 413, empty body |
| Timeouts | 10 s to connect, 60 s for the answer; event streams of the MCP surface are not buffered and have no answer timeout |
| Responses | passed back unchanged, including error bodies in the platform's error shape |
| Own errors | 404, 405, 413 with an empty body; 502 when the forwarded service cannot be reached |
| CORS | no CORS headers: the door is for programs, not browsers |

## 6. Credentials, logs, audit

The door checks nothing and holds no secret. What protects the platform behind it:

| Barrier | Where |
|---|---|
| only a registered `sys-*` client gets a token | Keycloak |
| the assertion must be signed with the key registered for that system | `session-service`, `systems-query` (`tokens.md`, section 1) |
| a system session is always the cell's "no wall" scope | `session-service` 5.5 and the policy decision |
| only the operations of the system's own contract | `systems-query` and the policy decision |
| nothing else is reachable | the door's networks: it shares none with a database, the audit service, the builder or an agent |

Access log: one JSON line per request on stdout with time, method, path without its query
string, status, duration and `X-IFP-Request-Id`; no header values, no bodies. The door writes
no audit event; the services behind it do.

## 7. Failure behaviour

| Failure | Effect |
|---|---|
| the door is down | registered systems cannot reach the cell; people and agents are not affected |
| `keycloak`, `session-service` or `systems-query` down | 502 on that route only |

## 8. Test plan

Stack tests, run by `contract-tests-<cell>` (profile `test`), which shares the door's network
namespace and so calls `http://localhost:<port>` like an outside system.

| # | Test | Expected |
|---|---|---|
| D1 | `GET /healthz` | 200 |
| D2 | the whole flow: token (route 2), system session (route 3), `POST /v1/sys-sample-dashboard/funds_by_domicile` (route 4) | 200 each; a signed envelope whose `build.wall_scope` is `<cell>-public` |
| D3 | `GET /openapi/sys-sample-dashboard.json`, `GET /.well-known/oauth-protected-resource/mcp/sys-sample-dashboard` | 200 |
| D4 | **barrier**: `GET /realms/ifp/protocol/openid-connect/auth`, `GET /realms/master/`, `GET /admin/`, `GET /realms/ifp/account` | 404 each |
| D5 | **barrier**: `POST /session/v1/sessions`, `GET /session/v1/keys`, `POST /session/v1/steward-sessions` | 404 each; nothing reaches `session-service` |
| D6 | **barrier**: `POST /v1/steward/sparql` (until branch 54; from branch 53 also `POST /v1/steward/cypher`), `POST /v1/risk/fund_holding_weight` with the sample system's session | 404 `not_found` or 403 from `systems-query`; no fact |
| D7 | **barrier**: a call with a valid token but no assertion, and one with an assertion signed by another key | 401 from the forwarded service |
| D8 | a body of 2 MiB | 413 |
| D9 | `GET` on route 2, `POST` on route 6, `POST` on route 7 | 405 |
| D9a | the image started without one of the four `DOOR_*` variables, or with `DOOR_PORT=80` | the container exits with a code other than 0 and one plain line; it does not listen |
| D10 | the door's port from another machine | not reachable: bound to `127.0.0.1` |

## Choices made here

- The door is a Caddy image with one fixed `Caddyfile`; it has no logic of its own.
- It forwards the realm's token path only, so a system can sign in without reaching the
  sign-in door for people.
- The MCP metadata path is forwarded, so an MCP client can discover the protected resource.
- `/readyz` is not offered: the door has no dependency of its own to report.
