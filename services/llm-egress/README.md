# llm-egress

**Skeleton: stub.** This folder holds the image `ifp/llm-egress`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `llm-egress-<cell>`: The gateway's only way towards the internet: a forward proxy that allows one host and port and refuses everything else.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: none. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/llm-egress.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `llm-egress`. | `llm-egress` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `EGRESS_ALLOW` | text, optional | The one host and port the proxy lets through, written host:port. Default `api.anthropic.com:443`. | `${IFP_EGRESS_ALLOW:-api.anthropic.com:443}` |
| `EGRESS_CONNECT_TIMEOUT_SECONDS` | whole number, optional | Longest wait for the destination to accept. Default 10. Not used by the stub. | not set |
| `EGRESS_IDLE_TIMEOUT_SECONDS` | whole number, optional | A silent connection is closed after this time. Default 300. Not used by the stub. | not set |
| `EGRESS_MAX_CONNECTIONS` | whole number, optional | Connections at one time. Default 32. Not used by the stub. | not set |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- An `EGRESS_ALLOW` that is not exactly one `host:port` stops the start with exit code 2 and
  the log event `egress.config_invalid` (`docs/contracts/api/llm-egress.md`, section 3).
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {"config": true}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/llm-egress/Dockerfile -t ifp/llm-egress .
docker build -f services/llm-egress/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The forward proxy (CONNECT to the one allowed host and port, refusal of everything else).
The contract answers 404 on unknown paths; the stub answers 501 on them, like every stub.
