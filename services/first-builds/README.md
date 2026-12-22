# first-builds

The job `first-builds-<cell>` (`docs/contracts/api/jobs.md`, section 5), demo depth. It queues
the eight standing builds of the cell through the real builder and the real queue, waits until
each is live or has failed (at most `FIRST_BUILDS_TIMEOUT_SECONDS`), and writes the outcome to
the status volume for `welcome`. It always exits 0.

## How it runs

Started with `python -m app`. Runs as user 10001 with a read-only root file system. Key files:
own (`assertion.key`) and public. The image holds `generated/policy/data.json`.

## What a run does

1. Reads `standing_builds` from `generated/policy/data.json`; `wall_scope` = `<cell>-<scope>`,
   `projection` = the projection of the agent's contract.
2. `POST /v1/build-requests` at `registry-api` for each, `kind: standing`, `reason: first_start`,
   `only_if_no_live_build: true`, `rebuild_if_older_than_seconds: 302400`. A 5xx (or no answer)
   is retried (1 s doubling to 10 s) inside the time limit; a 4xx is reported as `failed`,
   `request_refused`. A 501 (a registry that is still the skeleton stub) is reported as `failed`,
   `not_implemented`, and not asked again.
3. Polls `GET /v1/build-requests/{id}` every `FIRST_BUILDS_POLL_SECONDS`: `done` is `live`;
   `failed` and `refused` are `failed` with the registry's code.
4. Writes the status file after step 2, after every change, and at the end (temporary name, then
   rename), in the layout of jobs.md, section 5.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | common settings | `first-builds` |
| `REGISTRY_URL` | text | this cell's registry-api | `http://registry-api-<cell>:8000` |
| `FIRST_BUILDS_TIMEOUT_SECONDS` | whole number, default 900 | how long to wait for the builds in all | `900` |
| `FIRST_BUILDS_STATUS_FILE` | text, default `/status/first-builds.json` | the outcome (volume `<cell>-status`) | `/status/first-builds.json` |
| `FIRST_BUILDS_POLL_SECONDS` | whole number, default 5 | pause between polls | not set |

## Build and test

```
docker build -f services/first-builds/Dockerfile --target test .
```

Unit cases: `TESTPLAN.md`. The run against the real builder (with a registry fake) is part of
the projection builder's slice check (`services/projection-builder/README.md`).

## Not built in the demo branch

Nothing of jobs.md, section 5 is left out. On this branch the registry is still the skeleton
stub, so in the full stack every standing build is reported `failed`, `not_implemented`, until
`registry-api` (built on another branch) is merged.
