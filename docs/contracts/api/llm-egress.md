# llm-egress: the one way out of a cell

Terms used here:

- **Forward proxy**: a program a client asks to reach another server on its behalf.
- **`CONNECT`**: the HTTP method a client sends to a proxy to open a raw tunnel to
  `host:port`. It is how an HTTPS call goes through a proxy: the proxy sees the host and the
  port, never the content.
- **Absolute-URI request**: a request whose first line names the whole address
  (`POST http://host:port/path`). It is how a plain-HTTP call goes through a proxy.
- **Allow-list**: the list of destinations that are permitted. Here it has exactly one entry.

## 1. Purpose

`llm-egress-<cell>` is the only container of a cell, apart from the one-time job `model-fetch`,
with a route to the internet. It lets `llm-gateway-<cell>` reach one host and one port (the
hosted model's API) and refuses every other destination. It never reads, stores or changes what
passes through it, and it decides nothing about content: whether a prompt may leave the cell is
decided by the gateway (EP4, `api/llm-gateway.md`).

## 2. Runs as

| Item | Value |
|---|---|
| Container | `llm-egress-<cell>` |
| Image | `ifp/llm-egress` (`services/llm-egress/`), `FROM ifp/python-base` |
| Networks | `<cell>-llm-out` (internal; its only other member is `llm-gateway-<cell>`) and `<cell>-egress` (not internal: the route out; under profile `test` also `fake-anthropic-<cell>`) |
| Waits for | nothing |
| Memory limit | 64 MiB |
| Volumes, host ports, keys | none |
| Health check | `GET /healthz` (`topology.yaml`, `healthchecks.in_house`) |

The program is a small `asyncio` server, not a FastAPI application: a web framework cannot
answer `CONNECT`. It still follows the conventions that apply to it (port 8000, `/healthz`,
`/readyz`, the error shape, JSON logs).

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | `IFP_SERVICE` is `llm-egress` |
| `EGRESS_ALLOW` | string | `api.anthropic.com:443` | the one permitted destination, as `host:port` (Compose variable `IFP_EGRESS_ALLOW`). Exactly one pair. The host is a DNS name in lower case, or an IP address only if a test names one on purpose |
| `EGRESS_CONNECT_TIMEOUT_SECONDS` | integer | `10` | time allowed to reach the destination |
| `EGRESS_IDLE_TIMEOUT_SECONDS` | integer | `300` | a tunnel or a forwarded request with no byte in either direction for this long is closed |
| `EGRESS_MAX_CONNECTIONS` | integer | `32` | open connections at one time; one more is answered 503 `egress_busy` |

An empty or malformed `EGRESS_ALLOW` (no port, two pairs, a wildcard, a path) stops the
container at start with exit code 2 and the log event `egress.config_invalid`.

## 4. What it accepts

It listens on port 8000 and understands three kinds of request line.

| Request line | Meaning | Answer |
|---|---|---|
| `CONNECT <host>:<port> HTTP/1.1` | open a tunnel | allowed: `HTTP/1.1 200 Connection established`, then bytes are copied both ways until one side closes. Not allowed: 403 `egress_host_not_allowed` |
| `<METHOD> http://<host>[:<port>]/<path> HTTP/1.1` | forward one plain-HTTP request (port 80 when none is given) | allowed: the request is sent on with the same method, path, query and body; the answer is streamed back unchanged. Not allowed: 403 `egress_host_not_allowed` |
| `GET /healthz`, `GET /readyz` | the proxy's own health | section 6 |
| anything else (another path without a host, `https://` in an absolute-URI, a malformed line) | - | 400 `bad_request`, or 404 `not_found` for an unknown own path |

**The rule.** A request is allowed only if its host, compared in lower case and letter by
letter, and its port are equal to the pair in `EGRESS_ALLOW`. Nothing else is looked at:

- another host, a sub-domain, the same host with a trailing dot or with another port: refused;
- an IP address in place of the name: refused, even if it is the address the name resolves to
  (unless `EGRESS_ALLOW` itself is that address);
- the header `Host` is ignored for the decision; for a forwarded request it is rewritten to the
  allowed pair;
- the name is resolved by the proxy at connect time; nothing the client says about addresses is
  used.

For a forwarded request the proxy removes the hop-by-hop headers (`Proxy-Authorization`,
`Proxy-Connection`, `Connection`, `Keep-Alive`, `TE`, `Trailer`, `Transfer-Encoding`, `Upgrade`)
and adds none. Every other header, including the vendor API key, passes unchanged.

**Credential: none.** The vendor's software development kit, which makes the call inside the
gateway, cannot sign a service assertion for a proxy. The protection is the network: only
`llm-gateway-<cell>` shares `<cell>-llm-out` with the proxy. A request that carries
`X-IFP-Assertion` is treated like any other; the header is not checked.

Example, allowed (the hosted route):

```
CONNECT api.anthropic.com:443 HTTP/1.1
Host: api.anthropic.com:443

HTTP/1.1 200 Connection established

```

Example, refused:

```
CONNECT example.org:443 HTTP/1.1
Host: example.org:443

HTTP/1.1 403 Forbidden
Content-Type: application/json
Connection: close

{"error":{"code":"egress_host_not_allowed","message":"This destination is not on the allow-list of this cell.","audit_ref":null}}
```

Example, allowed under profile `test` (`EGRESS_ALLOW=fake-anthropic:8000`):

```
POST http://fake-anthropic:8000/v1/messages HTTP/1.1
Host: fake-anthropic:8000
Content-Type: application/json
```

## 5. Errors

All in the shape of `README.md`, 4.4, with `audit_ref` null.

| Status | Code | When |
|---|---|---|
| 400 | `bad_request` | the request line cannot be read, or an absolute-URI uses a scheme other than `http` |
| 403 | `egress_host_not_allowed` | host or port differ from `EGRESS_ALLOW` |
| 404 | `not_found` | an own path other than `/healthz` and `/readyz` |
| 502 | `egress_upstream_unreachable` | the allowed destination cannot be resolved or refuses the connection |
| 503 | `egress_busy` | `EGRESS_MAX_CONNECTIONS` reached |
| 504 | `egress_upstream_timeout` | no connection within `EGRESS_CONNECT_TIMEOUT_SECONDS` |

The gateway turns every one of these, and a proxy it cannot reach, into its own
503 `llm_egress_unavailable` (`api/llm-gateway.md`, section 7). Once a tunnel is open the proxy
sends no status any more; it closes the connection.

## 6. Health, logs, audit

| Path | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "llm-egress", "cell": "<cell>"}` |
| `GET /readyz` | 200 `{"status": "ready", "checks": {"config": true}}`. The internet is not probed: a cell without a hosted key must still be ready |

One log line per connection, when it ends:

```json
{"time":"2026-12-21T09:15:02Z","service":"llm-egress","cell":"eu","level":"info","event":"egress.connection","kind":"connect","host":"api.anthropic.com","port":443,"allowed":true,"outcome":"closed","bytes_up":1820,"bytes_down":5312,"duration_ms":2140}
```

`kind`: `connect` or `forward`. `outcome`: `closed`, `refused`, `unreachable`, `timeout`,
`idle`. It logs the host, the port, the byte counts and the duration only: never a header, a
path, a query string or a body. It has no route to `audit-service` and writes no audit event;
the gateway records every hosted model call in the audit trail before it makes it.

## 7. Calls it makes, data it owns, failure behaviour

| Callee | When | Credential |
|---|---|---|
| the pair in `EGRESS_ALLOW` | for each allowed request | none of its own |

It owns no data. If it stops, the hosted route fails (503 `llm_egress_unavailable` at the
gateway) and nothing is sent to the local route in its place; the local route is untouched.

## 8. Test plan

Unit tests run with `docker build --target test`; the stack tests run under profile `test` from
`wall-tests-<cell>` and through the gateway.

| # | Test | Expected |
|---|---|---|
| 1 | `CONNECT` to the allowed pair (a test server) | 200, bytes pass both ways unchanged |
| 2 | absolute-URI `POST http://<allowed>/v1/messages` | forwarded; method, path, body and the API key header arrive unchanged; hop-by-hop headers are gone |
| 3 | **barrier**: `CONNECT example.org:443` | 403 `egress_host_not_allowed`; no outward connection is opened |
| 4 | **barrier**: the allowed host with another port | 403 `egress_host_not_allowed` |
| 5 | **barrier**: the IP address of the allowed host in place of its name | 403 `egress_host_not_allowed` |
| 6 | **barrier**: a sub-domain, a trailing dot, upper-case letters in another host, a `Host` header naming the allowed host while the request line names another | 403 each time (upper-case letters of the allowed host itself are accepted) |
| 7 | absolute-URI with `https://` | 400 `bad_request` |
| 8 | `EGRESS_ALLOW` empty, with two pairs, with `*` | exit code 2 at start |
| 9 | the allowed destination is down | 502 `egress_upstream_unreachable`; through the gateway: 503 `llm_egress_unavailable`, no local fall-back |
| 10 | log lines of tests 1 to 6 | hold host, port, counts and duration; no header, path or body |
| 11 | **barrier** (stack): from `llm-gateway-<cell>`, a direct connection to an outside address without the proxy | fails: the gateway has no network with a route out |
| 12 | **barrier** (stack): from a container that is not on `<cell>-llm-out` (for example `ask-service-<cell>`), a connection to `llm-egress-<cell>:8000` | fails: no shared network |

## Choices made here

- One destination only, written as one `host:port` pair; no list, no wildcard.
- Both proxy forms are supported: `CONNECT` for the real vendor (HTTPS) and absolute-URI
  forwarding for the plain-HTTP test server.
- The comparison is by name, never by address, so a changed DNS answer cannot widen the list.
  DNS itself is trusted; that is a stated limit.
- No credential is checked; the network is the barrier. The proxy is the second barrier for
  "where a hosted call may go". For "what may be sent" there is one barrier, the policy decision
  the gateway asks for; this is stated in `api/llm-gateway.md`.
- It is an `asyncio` server, not FastAPI, because of `CONNECT`.
