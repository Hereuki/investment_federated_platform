# e2e

The browser suite of the platform (`docs/test-plans/web-app.md`, WEB-07 to WEB-25, and the
e2e cases of `docs/contracts/api/web.md`, section 11). Image `ifp/e2e`, job `e2e`, profile `test`.

```
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e              # the whole suite
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e -k web_12    # one case (pytest -k)
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm -e E2E_GATE=true e2e   # the merge gate
```

Run it on the running platform (after the one command and the welcome banner), with the same
`IFP_LOCAL_ROUTE` the platform was started with and no `ANTHROPIC_API_KEY`, or Compose recreates
the running services. On a project of another name add `-p <name>`.

## How it reaches the platform

The job shares the network namespace of `edge` (`network_mode: service:edge`), so inside it
`http://localhost:8080` (EU portal), `:8081` (US portal) and `:8082` (sign-in pages) are the front
door exactly as a person's browser on the host sees them. The sign-in redirects name
`http://localhost:8082` and simply work; no address is mapped or forwarded. Nothing is published.

## What it runs

Chromium (Playwright's headless shell, version 1.66.1, the same as the Playwright image of the
earlier checks) driven from Python with pytest. The browser and its system libraries are installed
when the image is built; nothing is fetched when the job runs. One Chromium for the run, one fresh
browser context (no cookies, no storage) per person and case.

- `app/__main__.py` reads the settings, then runs `suite/` with pytest; extra arguments go to
  pytest. Exit code 0 only when every case that ran passed.
- `app/demo_world.py` reads who signs in and what they see from the files the welcome banner is
  made from: the realm file Keycloak imports (`deploy/keycloak/realm-ifp.json`: user, password,
  job role, cells), `deploy/keycloak/demo-users.yaml` (working contexts) and the rendered policy
  data (`generated/policy/data.json`: context labels, the agents of each job role, the standing
  builds). No login is typed into a test.
- `app/portal.py` is what a person does (sign in, pick a context, ask, read the tabs) and what the
  browser saw (every request, response and JSON or HTML body). Every wait is on the page's own
  state, never on a timer. A question refused because the agent is busy (`agent_unavailable`, the
  agent's 429 `agent_busy`) or because the person has two questions running (`too_many_turns`) is
  asked again after a pause (3, 6, 12, 20, 30 s): another suite may be asking the same agents.
- `suite/` holds the cases, one file per WEB case or group (see `TESTPLAN.md`).

## What it changes on the platform

Questions (about 35 turns with their trails and conversations in the demo people's History),
sign-ins, one feedback, one pin and unpin, one all-walls request of `stella.steward` (approved by
`carl.compliance`, then cancelled), one restriction request of `carl.compliance` that is cancelled
(nothing restricted), and one restriction of a cited fact's subject added and lifted again by two
compliance officers (WEB-16; it holds for a few seconds). It never builds a view, except WEB-14's
"Build one" with `E2E_GATE=true`, which uses one of `E2E_BUILD_USER`'s three builds of the day.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Default |
|---|---|---|---|
| `IFP_CELL` | text | `global` | set by the topology |
| `IFP_REGION` | text | `GLOBAL` | set by the topology |
| `IFP_SERVICE` | text | This image accepts only `e2e`. | set by the topology |
| `IFP_KEYS_DIR` | text, optional | Not read by this job. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. | `info` |
| `E2E_EU_URL`, `E2E_US_URL`, `E2E_SIGNIN_URL` | origin, optional | The front door as a browser sees it. | `http://localhost:8080`, `:8081`, `:8082` |
| `E2E_ANSWER_TIMEOUT_S` | whole number, optional | How long one question may take to be answered. At least 10. | `300` |
| `E2E_GATE` | true/false, optional | Also run the cases that use up a daily quota (WEB-14's build). | `false` |
| `E2E_BUILD_USER` | text, optional | Whose build-on-request quota the gate's WEB-14 uses. | `rob.risk` |

The job writes two log lines (`e2e_started`, `e2e_finished` with the exit code) and pytest's report.

## Build and test

```
docker build -f tests/e2e/Dockerfile -t ifp/e2e .
docker build -f tests/e2e/Dockerfile --target test .      # the unit tests (TESTPLAN.md, E1 to E8)
```

Without Compose, the base image must exist first; add
`--build-context ifp/python-base=docker-image://ifp/python-base`.
