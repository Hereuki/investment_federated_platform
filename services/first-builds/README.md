# first-builds

The job `first-builds-<cell>` (image `ifp/first-builds`). Contract: `docs/contracts/api/jobs.md`,
section 5. It makes the demo usable at first start: it asks the real builder, through the real
queue, for the standing builds of its cell, waits until each is live or has failed, and writes
what happened for `welcome`. It never blocks the start: it always exits 0.

## What a run does

1. Reads `standing_builds` from `generated/policy/data.json` (eight per cell): wall scope
   `<cell>-<scope>`, projection = the projection of the agent's contract.
2. For each, `POST /v1/build-requests` on `registry-api-<cell>` with its own assertion:
   `kind: standing`, `reason: first_start`, `only_if_no_live_build: true`,
   `rebuild_if_older_than_seconds: 302400` (84 hours). A scope that already has a live build
   younger than that is answered `existing: true, status: done` and printed `already live`;
   nothing is queued. While the registry answers 503 or cannot be reached the call is tried
   again (1 s, doubling to 10 s) inside the time limit (the lesson of branch 12: services start
   in any order).
3. Polls `GET /v1/build-requests/{id}` every `FIRST_BUILDS_POLL_SECONDS` until each request is
   `done` (`live`), `failed` or `refused` (`failed` with the registry's code), or the time limit
   has passed (`pending`, `timed_out: true`). No request is cancelled; a build that ends later
   is live all the same.
4. Writes `/status/first-builds.json` after step 2 and after every change, by rename.

It prints one plain line per build as it ends (`risk m001 (eu-m001): live`, `... failed:
publish_test_failed`, `... already live`, `... timed out`) and a summary line
(`first builds: 7 of 8 live; failed: risk m002 (publish_test_failed)`). The JSON log lines carry
the same codes and no business content. It has no route to `audit-service`, so it logs the
release hash (`release_loaded`) instead of writing the audit event.

It calls `registry-api` only. It never writes to a database, never touches a slot, never builds.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` (`first-builds`), `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | as every service | |
| `REGISTRY_URL` | text | this cell's registry-api | `http://registry-api-<cell>:8000` |
| `FIRST_BUILDS_TIMEOUT_SECONDS` | whole number | how long to wait for the builds in all. Default 900 | `900` |
| `FIRST_BUILDS_STATUS_FILE` | text | where the outcome is written. Default `/status/first-builds.json` | `/status/first-builds.json` |
| `FIRST_BUILDS_POLL_SECONDS` | whole number | pause between polls. Default 5 | not set |

A missing or wrong setting stops the job with a plain message (exit code 1): a wiring defect,
not a build outcome.

## Build and test

```
docker build -f deploy/images/python-base/Dockerfile -t <tag> .
docker build -f services/first-builds/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .
```

The second command runs the unit tests (JFB-01 to JFB-05, the job cases 26 to 32 of
`api/jobs.md`). The job also runs for real in the L2/L3 project of the builder
(`services/projection-builder/checks/l2.sh`, step "first-builds"). `TESTPLAN.md` maps the cases.
