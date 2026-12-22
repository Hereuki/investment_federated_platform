# e2e

**Skeleton: stub.** This folder holds the image `ifp/e2e`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `e2e`: Browser tests through the real front door. Shares the network namespace of edge, so it uses the same addresses as a person: http://localhost:8080, :8081, :8082.

Part of profile `test` only. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

A job: it runs once and exits. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

Key files: none. The stub does not read them yet.


## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `global` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `GLOBAL` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `e2e`. | `e2e` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message (exit code 1).
- It logs one line: `skeleton: nothing to do yet`.
- It exits with code 0. It is safe to run again.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f tests/e2e/Dockerfile -t ifp/e2e .
docker build -f tests/e2e/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The browser tests (the later branch chooses the browser tooling and may change the base of this image); the job then exits with a code other than 0 when a test fails.
