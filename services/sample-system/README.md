# sample-system

**Skeleton: stub.** This folder holds the image `ifp/sample-system`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `sample-system-<cell>`: A tiny registered system (sample-dashboard). Every 60 seconds it signs in with its client credentials, obtains a system session and calls its two operations through the door.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key of identity sys-sample-dashboard) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/sample-system.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `sys-sample-dashboard`. | `sys-sample-dashboard` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `DOOR_URL` | text | Address of this cell's systems door. | `http://api-door-<cell>:<systems_port>` |
| `SYSTEM_CLIENT_ID` | text, optional | Keycloak client of this system. Default `sys-sample-dashboard`. | `sys-sample-dashboard` |
| `SYSTEM_CLIENT_SECRET` | secret text | Client secret of that Keycloak client. | demo secret `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` (tokens.md, section 7.2) |
| `SAMPLE_INTERVAL_SECONDS` | whole number, optional | Seconds between two rounds of calls. Default 60. | `60` |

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
docker build -f services/sample-system/Dockerfile -t ifp/sample-system .
docker build -f services/sample-system/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The 60-second loop: sign in, obtain a system session, call the two operations through the door.
The check `last_round` of `/readyz` (`docs/contracts/api/sample-system.md`) comes with it;
the stub's `/readyz` has no checks.
