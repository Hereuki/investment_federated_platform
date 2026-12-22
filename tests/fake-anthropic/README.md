# fake-anthropic

**Skeleton: stub.** This folder holds the image `ifp/fake-anthropic`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `fake-anthropic-<cell>`: Stands in for the hosted model API so the real hosted code path is tested without a key. Reachable as host name fake-anthropic on this cell's egress network.

Part of profile `test` only. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: none. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. Its place in the platform is in `docs/contracts/topology.md`, section 8.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `fake-anthropic`. | `fake-anthropic` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f tests/fake-anthropic/Dockerfile -t ifp/fake-anthropic .
docker build -f tests/fake-anthropic/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The stand-in for the hosted model API (messages, errors, refusals, streaming).
