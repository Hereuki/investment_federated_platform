# llm-egress

The image `ifp/llm-egress` (container `llm-egress-<cell>`): the one way out of a cell. A forward
proxy that lets `llm-gateway-<cell>` reach exactly one host and port (the hosted model's API) and
refuses every other destination. It never reads, stores or changes what passes through it and
decides nothing about content: whether a prompt may leave the cell is the gateway's decision
(EP4).

Contract: `docs/contracts/api/llm-egress.md`. Test plan: `TESTPLAN.md` here (the contract's
section 8 and the gateway's LLM-30, LLM-31).

## What is built (branch 29)

| Part | State |
|---|---|
| 4 `CONNECT <host>:<port>`: a tunnel, bytes copied both ways unread | built |
| 4 absolute-URI forwarding `<METHOD> http://<host>[:<port>]/<path>`: hop-by-hop headers removed, `Host` rewritten to the allowed pair, the answer streamed back unchanged following its framing (length, chunked, until close); an answer dropped upstream is dropped for the client too | built |
| 4 the rule: host compared in lower case letter by letter, and port, against `EGRESS_ALLOW`; the `Host` header and addresses the client names are not looked at; the name is resolved here at connect time | built |
| 5 errors in the shape of README 4.4: 400 `bad_request`, 403 `egress_host_not_allowed`, 404 `not_found` (unknown own path), 502 `egress_upstream_unreachable`, 503 `egress_busy`, 504 `egress_upstream_timeout` | built |
| 3 settings, `EGRESS_ALLOW` checked at start (exit code 2, `egress.config_invalid`), the time-outs, `EGRESS_MAX_CONNECTIONS` | built |
| 6 `/healthz`, `/readyz` (`config`; the internet is not probed), one log line per connection | built |
| exit code 0 on SIGTERM | built |

## How it runs

A small `asyncio` server (`app/proxy.py`, `app/main.py`), not a FastAPI application: a web
framework cannot answer `CONNECT`. Listens on port 8000. Started with `python -m app.main`;
importing the module starts nothing. Runs as user 10001 with a read-only root file system, 64 MiB,
on `<cell>-llm-out` (shared with the gateway only) and `<cell>-egress` (the route out; under
profile `test` also `fake-anthropic-<cell>`). No key, no volume, no host port. The platform's bash
health probe (`GET /healthz`, read the status line) works as for every in-house image.

Exit codes: 0 on SIGTERM or SIGINT (open connections are closed first); 2 for an `EGRESS_ALLOW`
that is not one `host:port` pair; 1 for another missing or wrong setting.

## Settings

Environment variables only (`app/config.py`), section 3 of the contract.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | text | the cell, region, and identity (`llm-egress` only) | `<cell>`, `<CELL>`, `llm-egress` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | text, optional | not used (no key); log level | `/run/ifp/keys`, `info` |
| `EGRESS_ALLOW` | text, optional | the one destination, `host:port`. Default `api.anthropic.com:443` | `${IFP_EGRESS_ALLOW:-api.anthropic.com:443}`; under profile `test` the stack is started with `IFP_EGRESS_ALLOW=fake-anthropic:8000` |
| `EGRESS_CONNECT_TIMEOUT_SECONDS` | whole number, optional | time to reach the destination (504 after it). Default 10 | not set |
| `EGRESS_IDLE_TIMEOUT_SECONDS` | whole number, optional | a tunnel or forwarded exchange with no byte in either direction this long is closed. Default 300 | not set |
| `EGRESS_MAX_CONNECTIONS` | whole number, optional | open connections at one time; one more is 503 `egress_busy`. Default 32 | not set |

## Logs

One line per connection, when it ends: event `egress.connection` with `kind` (`connect`,
`forward`), `host`, `port`, `allowed`, `outcome` (`closed`, `refused`, `unreachable`, `timeout`,
`idle`), `bytes_up`, `bytes_down`, `duration_ms`. Never a header, a path, a query string or a body.
Health probes are not logged. The fields are under `detail`, as `ifp_common.logging` writes
every line.

## Build and test

From the repository root, Docker only.

```
docker build -f services/llm-egress/Dockerfile --target test .     # L1
sh services/llm-gateway/checks/l2_hosted.sh                          # L2 with the gateway and the fake
COMPOSE="docker compose -p ifp-main" sh services/llm-gateway/checks/hosted_stack_check.sh   # L4
```

L1 runs the proxy in the test process against a small HTTP server on 127.0.0.1 (the allow-list
names that address on purpose), with raw sockets and httpx as clients, and starts `python -m
app.main` once for the exit code. The gateway's L1 (`services/llm-gateway/tests/test_hosted.py`)
also runs this program, between the vendor's SDK and the fake. The L2 checks pass (integration
of phase D); the L4 checks are not run yet (full stack).

## Choices

1. **A refused connection lingers**: after the error answer the proxy ends its sending side and
   reads what the client still sends for up to one second, so a body nobody reads does not make
   the kernel reset the connection before the client has read the refusal.
2. **A chunked request body** is read whole and sent on with `Content-Length`
   (`Transfer-Encoding` is hop-by-hop; section 4 removes it). The gateway's SDK sends a length.
3. **Keep-alive towards the client**: after a complete forwarded answer the next request on the
   same connection is read and checked again; towards the destination every forwarded request
   has its own connection, closed after the answer.
4. **An answer dropped by the destination** midway is dropped for the client too (the
   connection is reset, no last chunk), so the client never takes a cut answer for a whole one.
5. **The response passes unchanged**, hop-by-hop headers included: section 4 names the request's.
6. **Own paths** answer only `GET`; any other own path or method is 404 `not_found`.

## Memory

The 64 MiB limit is to be measured at integration (the stub peaked at 38 MiB with FastAPI and
Uvicorn; this program imports neither): `checks/l2_hosted.sh` step 4 and
`checks/hosted_stack_check.sh` step 4 read the cgroup `memory.peak`.
