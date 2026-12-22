# contract-tests

**Skeleton: stub.** This folder holds the image `ifp/contract-tests`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `contract-tests-<cell>`: Generated requests against the systems door's OpenAPI documents. Shares the network namespace of api-door-<cell>, so it uses http://localhost:<systems_port> like an outside system.

Part of profile `test` only. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

A job: it runs once and exits. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

Key files: the key of sys-sample-dashboard (own) and public. The stub does not read them yet.


## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `sys-sample-dashboard`. | `sys-sample-dashboard` |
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
docker build -f tests/contract/Dockerfile -t ifp/contract-tests .
docker build -f tests/contract/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The generated contract tests; the job then exits with a code other than 0 when a test fails.
