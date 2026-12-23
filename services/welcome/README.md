# welcome

The image `ifp/welcome`. A job: the last one of a start. It runs once and exits.

## What it does

Contract: `docs/contracts/api/jobs.md`, section 6, and `docs/contracts/demo-world.md`,
section 9.

1. It waits until the three doors answer: the EU portal, the US portal and the sign-in
   address. It asks every `WELCOME_POLL_SECONDS`, for at most `WELCOME_TIMEOUT_SECONDS`. A
   door is ready when a plain GET gives HTTP 200. A redirect or an error status is "not yet".
2. It reads what `first-builds` wrote about each cell's standing builds.
3. It prints the banner: the five addresses, the model routes, the build status of each
   cell, and every demo login with password, role, cells and working contexts.

If a door never answers, the banner is still printed. Its first line is then
`WARNING: not ready after 20 minutes: <doors>`. The job exits with code 0 in both cases.

The banner says twice that these are demo logins: in its title line, and in the line
`Passwords are fixed demo values. Do not put real data into this system.`

This is the banner as printed at the end of a full start with `IFP_LOCAL_ROUTE=stub` (the user
table is cut here):

```
==========================================================================================
 Investment federated platform - DEMO. Synthetic data only. These are demo logins.
==========================================================================================
 Open:   EU portal   http://localhost:8080
         US portal   http://localhost:8081
         Sign-in     http://localhost:8082   (you are sent there automatically)
 Other internal systems:  EU http://localhost:8090   US http://localhost:8091

 Model routes:  local model: stub (IFP_LOCAL_ROUTE=stub)
                hosted model: not configured (set ANTHROPIC_API_KEY)

 Views built:   EU 8 of 8 live    US 8 of 8 live

 USER             PASSWORD              ROLE                CELLS   WORKING CONTEXTS
 rita.research    demo-rita.research    research-analyst    EU      Public (EU);
                                                                    Restricted list RL-EU-01 (EU)
 ravi.research    demo-ravi.research    research-analyst    EU      Public (EU)
 rob.risk         demo-rob.risk         risk-analyst        EU      Mandate M-EU-001 (EU);
                                                                    Mandate M-EU-002 (EU);
                                                                    Public (EU)
 ...one entry per demo user...

 Passwords are fixed demo values. Do not put real data into this system.
 To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".
==========================================================================================
```

With the default route (the local model, `llama`) the line reads `local model: ready` once both
portals report it, and the hosted route stands on the same line.

### Where the lines come from

- **Logins.** From the Keycloak realm file `deploy/keycloak/realm-ifp.json`, the file
  Keycloak imports (the image holds a copy at `/app/realm-ifp.json`): the user name, the
  password of the user's password credential, the job role (group `/roles/<role>`) and the
  cells (groups `/regions/<REGION>`). So the printed logins are the logins Keycloak holds.
  The order of the table and the working contexts come from the source file the realm is made
  from, `deploy/keycloak/demo-users.yaml` (copy at `/app/demo-users.yaml`). Both files must
  name the same people in the same order with the same job role and cells; if not, the job
  stops without a banner (exit 1) and says to render the realm file again.
- **Labels of the working contexts.** From the named wall scopes of the rendered policy data,
  `generated/policy/data.json` (the image holds a copy at `/app/generated/policy/data.json`):
  the labels the session service and the portal show. A working context of `demo-users.yaml`
  that is not a wall scope of the policy data stops the job. The reader also takes the policy
  source form (`policy/wall_scopes.yaml`); both give the same labels.
- **Views built.** From `/status/eu/first-builds.json` and `/status/us/first-builds.json`
  (`summary` and `builds`). `live` counts as live. Other builds are named:
  `(failed: ...)` and `(still building: ...)`. A missing or odd file gives `<CELL> unknown`.
  Only names made of lower-case letters, digits and dashes are printed.
- **Hosted model.** `configured` when `WELCOME_HOSTED_ROUTE` is `on`. Compose sets that when
  an API key was given at start. The key itself never reaches this job. No key is needed.
- **Local model.** From the last answer of each portal's `/api/readyz`: its check
  `local_model`. `ready` when both cells say true, else `not ready (<cells>)`. The check cannot
  tell the stand-in from a model, so Compose tells the job the route the gateways run
  (`WELCOME_LOCAL_ROUTE` = `IFP_LOCAL_ROUTE`, default `llama`). With `stub` the text is
  `stub (IFP_LOCAL_ROUTE=stub)`, or `stub, not ready (<cells>)`: nobody takes the stand-in's
  answers for a model's.
- **Why a build failed.** The banner names a failed build; the reason (the registry's
  `failure_code` from the status file) is in the `banner` log line on stderr, field
  `failed_builds`, for example `EU risk m002: publish_test_failed`. A code that is not a plain
  code is written as `unknown`.

No line is longer than 100 characters. A long list continues on the next line, under its
column. The table columns are padded with two spaces.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION` | text | `global`, `GLOBAL`. | `global`, `GLOBAL` |
| `IFP_SERVICE` | text | This image accepts only `welcome`. | `welcome` |
| `WELCOME_PROBE_EU` | text, optional | Address polled for the EU portal. An `http` address. | `http://edge:8080/api/readyz` |
| `WELCOME_PROBE_US` | text, optional | Address polled for the US portal. | `http://edge:8081/api/readyz` |
| `WELCOME_PROBE_SIGNIN` | text, optional | Address polled for sign-in. | `http://edge:8082/realms/ifp/.well-known/openid-configuration` |
| `WELCOME_TIMEOUT_SECONDS` | whole number, optional | The longest wait, 0 to 86400. Default 1200. | `1200` |
| `WELCOME_POLL_SECONDS` | whole number, optional | The pause between two rounds of asking, 1 to 600. | not set |
| `WELCOME_HOSTED_ROUTE` | text, optional | `on` or empty. | `${ANTHROPIC_API_KEY:+on}` |
| `WELCOME_LOCAL_ROUTE` | text, optional | `llama` (default) or `stub`: the local route the gateways run. | `${IFP_LOCAL_ROUTE:-llama}` |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. User 10001, read-only root file system. Network: it reaches the
front door only. Volumes: the two status volumes at `/status/eu` and `/status/us`, read-only.

The banner is plain text on stdout, in one write. The JSON log lines (`waiting`,
`still_waiting`, `banner`) go to stderr. They never hold a login. Every setting has the
default of the contract, so the job also starts with the three common settings alone.

## Exit codes

| Code | When |
|---|---|
| 0 | The banner was printed, with or without the warning. |
| 1 | A setting is missing or wrong, or the realm file and `demo-users.yaml` disagree. No banner. |

## When it runs

`welcome` waits (Compose `depends_on`) for every job of both cells and every global job, the
two build-order jobs `python-base` and `agent-runtime` included, and for `edge` and both
`api-door` containers to be healthy. So it is the last container to start and to end, and
every other one-shot job has a dependant (JWL-11). The banner is the last block a foreground
`docker compose up` shows from the start: `opa-<cell>` and `registry-api-<cell>`, which log
every request, are not attached to that output (`attach: false`). What follows later are
housekeeping lines (a database's timed checkpoint every 5 minutes while there are writes, the
audit trail's anchor of the last events within 60 seconds).

`docker compose wait welcome` can return 0 while the job is still "created" (a property of
Compose, not of the job). The checks therefore confirm with
`docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' <project>-welcome-1` = `exited 0`.

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/welcome/Dockerfile -t ifp/welcome .
docker build -f services/welcome/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` against small door servers on
`127.0.0.1`. The cases are in `TESTPLAN.md`.

On the running platform, right after the one command (JWL-08 to JWL-12, JWL-14):

```
COMPOSE="docker compose -p ifp-main" sh services/welcome/checks/stack_check.sh
```

JWL-13 (a door stopped before `welcome` runs) is step 3 of the front door's throw-away project,
`sh deploy/images/edge/checks/l3.sh`.

## Measured

- Test stage: 62 tests pass (`tests/test_welcome.py` 53, `tests/test_jwl.py` 9).
- See `TESTPLAN.md` for the runs on the running platform and in the L3 project.
