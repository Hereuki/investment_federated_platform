# xregion-broker

**Skeleton: stub.** This folder holds the image `ifp/xregion-broker`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `xregion-broker`: The only component with a path to both cells. Relays aggregate-only requests for cross-region questions. Holds nothing on disk.

Part of profile `xregion` only. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: one pair per cell: /run/ifp/keys/eu/own, /run/ifp/keys/eu/public, /run/ifp/keys/us/own, /run/ifp/keys/us/public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/xregion-broker.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `global` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `GLOBAL` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `xregion-broker`. | `xregion-broker` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `XR_SESSION_URL_EU` | text | Address of the EU cell's session-service. | `http://session-service-eu:8000` |
| `XR_SESSION_URL_US` | text | Address of the US cell's session-service. | `http://session-service-us:8000` |
| `XR_QUERY_URL_EU` | text | Address of the EU cell's xregion-query. | `http://xregion-query-eu:8000` |
| `XR_QUERY_URL_US` | text | Address of the US cell's xregion-query. | `http://xregion-query-us:8000` |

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
docker build -f services/xregion-broker/Dockerfile -t ifp/xregion-broker .
docker build -f services/xregion-broker/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The relay of aggregate-only requests between the two cells.
