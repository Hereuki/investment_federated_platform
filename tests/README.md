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
| `skeleton/` | `ifp/skeleton-checks` | its own Compose file | The checks of the empty skeleton (branch 01), kept for the record (below) |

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

## The skeleton checks (branch 01)

`sh tests/skeleton/check.sh` checked the empty skeleton: all containers healthy, the five ports,
barriers between the networks from 12 places, the front door's placeholder pages and stub answers,
no Keycloak administrator. **As a whole it no longer fits the finished platform**: its front-door
part expects the placeholder pages and "not built yet" (501) answers, and it reads only the project
`ifp`. Parts 2 to 6 are covered, from every container and in more depth, by the barrier suite
(parts 2 and 3: networks, ports, the front door's paths, Keycloak's admin console), the front-door
check (`deploy/images/edge/checks/stack_check.sh`) and the Keycloak check
(`deploy/images/keycloak/tests/stack.sh`). Part 1 (every container healthy or ended 0, every
volume named, the running containers the same as the Compose file's) is still the only running-stack
check of CPS-06, CPS-23 and CPS-29 (`tests/compose/TESTPLAN.md`). Its probe image is also used by
`deploy/images/opa/tests/stack/compose.yaml`.
