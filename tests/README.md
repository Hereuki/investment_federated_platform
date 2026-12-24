# tests

Tests that do not belong to one element, and where the other tests are. Everything runs in
containers. Nothing needs Python, Node or any other tool on the host. Every command runs from the
repository root.

## The levels

`docs/test-plans/README.md`, section 1, defines them. In short:

| Level | What is tested | How it runs |
|---|---|---|
| **L1** unit | One element alone, everything around it faked | In the `test` stage of its image: `docker build -f <folder>/Dockerfile --target test .`. A failed test fails the build |
| **L2** service with its database | One service against a real database of the right kind | The service's own small Compose file (`<folder>/compose.test.yaml`), in a throw-away project |
| **L3** one question end to end | The services on one question's path, the stub model, real tokens and audit | The element's `checks/l3.sh`, in a throw-away project |
| **Stack checks** | One element on the running platform | `<folder>/checks/*.sh` (about twenty folders), after the one command |
| **L4** full suites | Every barrier, every contract, the browser | The jobs of the Compose profile `test`, and `tests/wall/check.sh` (the folders below) |

The L1 tests of an in-house Python element need its base image in the local image store: run the
one command once, or `docker compose build python-base` (for an agent also `agent-runtime`). Then
add `--build-context ifp/python-base=docker-image://ifp/python-base` (and for an agent
`--build-context ifp/agent-runtime=docker-image://ifp/agent-runtime`) to the `docker build` command.

## The full suites on the running platform

Start the platform with the stub model and wait for the welcome text:

```
IFP_LOCAL_ROUTE=stub docker compose up --build -d
docker compose wait welcome
```

Every command below carries `IFP_LOCAL_ROUTE=stub`, so Compose does not recreate the services the
setting changes. Run the suites with `run --rm`: `docker compose --profile test up` would also start
the run-once jobs at once.

| Order | What | Command | Last measured |
|---|---|---|---|
| 1 | The welcome check, **first**, with no browser open on the platform (JWL-08 reads the console as a person sees it) | `sh services/welcome/checks/stack_check.sh` | all ok, about 4 minutes |
| 2 | The browser suite through the real front door (57 cases, both cells) | `IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e` | 52 passed, 4 skipped, 1 expected failure (cross-region), 2 to 4 minutes |
| 3 | The contract suites of the systems door | `IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm contract-tests-eu` (and `-us`) | ok 9 each, under 30 s |
| 4 | The barrier suite, with the hostile agent | `IFP_LOCAL_ROUTE=stub sh tests/wall/check.sh --hostile` | ok 230, 4 expected failures (cross-region), about 25 minutes |
| 5 | The audit trail of each cell | `docker compose exec audit-service-eu python -m app.cli verify` (and `-us`) | `intact` |

Another project name: `COMPOSE="docker compose -p <name>"` for the stack checks, `PROJECT=<name>`
for `tests/wall/check.sh`.

Things to know:

- **`E2E_GATE=true`** adds the browser case that builds a view on request (WEB-14's "Build one"). It
  uses one of `rob.risk`'s three builds of the day, and the build stays live for 24 hours. The
  build-on-request check (`services/ask-service/checks/build_on_request_check.sh`) uses all three
  and needs both spare slots idle, so the two need separate fresh volumes on the same day.
- **`--hostile`** stops `agent-client-m001-eu` for its run, starts `agent-hostile-eu` in its place
  (Compose profile `hostile`), and puts the real agent back at the end.
- **The oversight check destroys a key**: run `ACL08=1 sh services/oversight-service/checks/stack_check.sh`
  last.
- The order and results of every stack check at the last clean run are in `docs/runbook.md`,
  section 4.

## The folders here

| Folder | Image | Containers | What it does |
|---|---|---|---|
| `e2e/` | `ifp/e2e` | job `e2e` (profile `test`) | The browser suite: Playwright through the real front door, as the demo users (WEB-07 to WEB-25). `tests/e2e/README.md` |
| `wall/` | `ifp/wall-tests` | job `wall-tests-<cell>` (profile `test`) | The barrier suite: an unregistered caller on each network; every container's network view probed from inside; refusals; every store and log searched for planted markers; the hostile agent's run. `check.sh` drives all seven parts from the host |
| `contract/` | `ifp/contract-tests` | job `contract-tests-<cell>` (profile `test`) | Generated requests against every OpenAPI document an outside system reaches through the systems door (QRY-27) |
| `hostile-agent/` | `ifp/agent-hostile` | `agent-hostile-<cell>` (profile `hostile`) | An agent that breaks the rules on purpose, in the place of `agent-client-m001-<cell>`. Judged by part 7 of the barrier suite |
| `fake-anthropic/` | `ifp/fake-anthropic` | `fake-anthropic-<cell>` (profile `test`) | Stands in for the hosted model API, so the hosted route is tested with `fake-key`, never a real key |
| `local-model/` | none (third-party image) | none | Checks of the local model `local-llm-<cell>`: answers, tool calls, speed, the owner's pass marks (`checks/stack_check.sh`) |
| `semantics/` | none (a build) | none | Checks the semantic source files: the ontology, data products, agents, systems and policies: `docker build -f tests/semantics/Dockerfile --target test .` |
| `compose/` | none | none | Compares the Compose files with `docs/contracts/topology.yaml` and the hand-over rules: `docker build -f tools/render.Dockerfile --target test .` (and `--target check`) |
| `embedding/` | `ifp/embedding-checks` | its own Compose file | Checks the real embedding server on the fetched model files (below) |
| `skeleton/` | `ifp/skeleton-checks` | its own Compose file | Written for the skeleton of branch 01: every container healthy, the ports, barriers from 14 places, the front door, no Keycloak administrator (below) |

Each folder has its own `README.md` and `TESTPLAN.md`.

## Embedding checks

They start the real embedding server on the model files that `model-fetch` put into the volume
`ifp_models`, on a network with no route out. The platform must have been started once (for the
volume); it does not have to run.

```
docker compose -f tests/embedding/compose.yaml up --build --abort-on-container-exit --exit-code-from checks
docker compose -f tests/embedding/compose.yaml down
```

With a POSIX shell, and with more checks (no download, no write to the volume, a start with no
network at all): `sh tests/embedding/check.sh`. Every line must start with `ok`;
`tests/embedding/README.md` says what the lines mean.

## The skeleton checks

Written for the skeleton of branch 01 and brought up to the finished platform. After the start and
the welcome check (a few minutes; it changes nothing in the platform):

```
sh tests/skeleton/check.sh                     # project "ifp"
PROJECT=ifp-main sh tests/skeleton/check.sh    # another project name
```

| Part | What it shows |
|---|---|
| 1 all healthy | every container of the default start exists and is running and healthy, or ended with code 0; the containers are exactly the services and jobs of `docker compose config`; none restarted or stopped for lack of memory; every volume in use has a name |
| 2 ports | only `127.0.0.1:8080`, `8081`, `8082`, `8090` and `8091` are published |
| 3 barriers by name | from inside 14 containers: allowed pairs connect, forbidden pairs do not. Every name asked for must be a service of the platform, so a misspelt name fails |
| 4 barriers by address | forbidden pairs do not connect by IP address either |
| 5 front door | both portals serve the web application; `/api/v1/me` says "not signed in", a path that needs a session answers 401; the sign-in door serves realm `ifp` only; a demo user of each cell signs in; a wrong password is refused |
| 6 no administrator | the realm `master` of Keycloak has no user |

Last run (2026-12-24, stub route): all hold, 28 checks; 121 containers, 102 services healthy, 19
jobs ended with code 0. Part 1 is the only running-stack check of CPS-06, CPS-23 and CPS-29
(`tests/compose/TESTPLAN.md`); the barrier suite covers parts 2 to 4 from every container. The probe
image is also used by `deploy/images/opa/tests/stack/compose.yaml`.
