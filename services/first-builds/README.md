# first-builds

**Skeleton: stub.** This folder holds the image `ifp/first-builds`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `first-builds-<cell>`: Queues the eight standing demo builds through the real builder and waits until each is live or has failed (at most 15 minutes). Writes the outcome to the status volume. Always exits 0.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

A job: it runs once and exits. Started with `python -m app`. Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key) and public. The stub does not read them yet.


## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `first-builds`. | `first-builds` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `REGISTRY_URL` | text | Address of this cell's registry-api. | `http://registry-api-<cell>:8000` |
| `FIRST_BUILDS_TIMEOUT_SECONDS` | whole number, optional | The longest time to wait for the builds, in seconds. Default 900. | `900` |
| `FIRST_BUILDS_STATUS_FILE` | text, optional | The file the outcome is written to (volume <cell>-status, read by the welcome job). Default `/status/first-builds.json`. | `/status/first-builds.json` |
| `FIRST_BUILDS_POLL_SECONDS` | whole number, optional | The pause between two polls of the registry. Default 5. Not used by the stub. | not set |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message (exit code 1).
- It logs one line: `skeleton: nothing to do yet`.
- It writes the status file in the layout of `docs/contracts/api/jobs.md`, section 5 (code in
  `app/status.py`): `complete: true`, `timed_out: false`, the eight standing builds, each with
  state `failed` and `failure_code: not_implemented`, and the summary `total 8, live 0,
  failed 8, pending 0`. Nothing was built, so nothing is reported as live. The welcome text
  then says `0 of 8 live (failed: ...)`.
- It logs `status_written`, or `status_not_written` when the file cannot be written.
- It always exits with code 0 after that, also when the status file cannot be written.
- It is safe to run again.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/first-builds/Dockerfile -t ifp/first-builds .
docker build -f services/first-builds/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

Queueing the eight standing builds at registry-api and waiting for each to be live or failed.
