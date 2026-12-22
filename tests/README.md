# tests

Tests that do not belong to one service. Everything here runs in containers. Nothing needs
Python, Node or any other tool on the host.

## Where the tests are

| Tests | Where | How they run |
|---|---|---|
| Unit tests of one service | `services/<name>/tests`, `agents/<name>/tests`, `portal/api/tests` | In the `test` stage of that image: `docker build -f <folder>/Dockerfile --target test .` |
| Unit tests of the shared package | `libs/ifp_common/tests` | `docker build -f deploy/images/python-base/Dockerfile --target test .` |
| Checks of the Compose files against the topology | `tests/compose` | `docker build -f tools/render.Dockerfile --target test .` |
| Checks of the running skeleton | `tests/skeleton` | section "Skeleton checks" below |
| Checks of the real embedding server | `tests/embedding` | section "Embedding checks" below |
| The end-to-end demo against the running platform | `tests/demo` | `sh tests/demo/check.sh` (`tests/demo/README.md`) |
| `model-fetch` against the real model site | `services/model-fetch/checks` | `sh services/model-fetch/checks/real.sh` (`services/model-fetch/README.md`) |
| Tests of the whole running platform | the five image folders below | Containers of the Compose profile `test` |

Every command runs from the repository root. A failed test fails the build.

The unit tests of a service need the base image in the local image store first:
`docker compose build python-base` (for an agent also `docker compose build agent-runtime`).
Then add `--build-context ifp/python-base=docker-image://ifp/python-base` to the
`docker build` command when the base image is not found.

## The folders here

| Folder | Image | Containers | What it does |
|---|---|---|---|
| `compose/` | none | none | Compares the Compose files with `docs/contracts/topology.yaml` and the hand-over rules. |
| `skeleton/` | `ifp/skeleton-checks` | its own Compose file, not part of the platform | Checks the running skeleton: barriers between the networks, the front door, a demo sign-in. |
| `demo/` | `ifp/demo-check` | its own Compose file, not part of the platform | Asks the demo question through the front door like a browser, checks the answer, two refusals and the recorded side (receipt, audit verify). |
| `embedding/` | `ifp/embedding-checks` | its own Compose file, not part of the platform | Checks the real embedding server on the fetched model files: 384 numbers, the same text gives the same vector, limits, no network, read-only volume. |
| `fake-anthropic/` | `ifp/fake-anthropic` | `fake-anthropic-<cell>` | Will stand in for the hosted model API, so the hosted route is tested without a key. |
| `hostile-agent/` | `ifp/agent-hostile` | `agent-hostile-<cell>` | Will be an agent that breaks the rules on purpose. It takes the place of `agent-client-m001-<cell>`. |
| `wall/` | `ifp/wall-tests` | `wall-tests-<cell>` | Will hold the barrier tests: an unregistered caller tries every forbidden path and expects a refusal. |
| `contract/` | `ifp/contract-tests` | `contract-tests-<cell>` | Will send generated requests against the OpenAPI documents of the systems door. |
| `e2e/` | `ifp/e2e` | `e2e` | Will hold the browser tests through the real front door. |

## Skeleton checks

Start the platform first and wait for the welcome text. The checks change nothing in the
platform. They need Docker only. No check container mounts the Docker socket or a folder.

### In one go

With a POSIX shell (Linux, macOS, Git Bash, WSL):

```
sh tests/skeleton/check.sh
```

It prints one line per check and ends with `skeleton checks: all hold` and exit code 0, or
with the number of failed checks and exit code 1. It takes about two minutes*.

| Part | What it shows |
|---|---|
| 1 all healthy | every container of the default start exists, every service is running and healthy, every job ended with code 0, no container was restarted or stopped for lack of memory (`docs/contracts/topology.md`, section 5.5); every volume a container uses has a name (section 5.6) |
| 2 ports | only `127.0.0.1:8080`, `8081`, `8082`, `8090` and `8091` are published |
| 3 barriers by name | from inside 12 containers: allowed pairs connect, forbidden pairs do not. Every name asked for must be a service of the platform, so a misspelt name fails |
| 4 barriers by IP address | forbidden pairs do not connect by address either |
| 5 front door | placeholder pages on 8080 and 8081, sign-in pages of realm `ifp` on 8082, a demo user of each cell signs in, a wrong password is refused, `/admin/` and the master realm are 404 |
| 6 no administrator | the realm `master` of Keycloak has no user |

### The same with plain docker commands

These work in any shell, also PowerShell.

All healthy. Every line must read `running healthy 0` or `exited  0`:

```
docker compose ps -a --format "{{.Service}} {{.State}} {{.Health}} {{.ExitCode}}"
```

All there. The first command lists the services of the start, the second the containers.
Leave out the `image-` lines of the first list (they only build an image). Then both lists
must hold the same names:

```
docker compose config --services
docker compose ps -a --format "{{.Service}}"
```

Named volumes only. The command prints one line per container and mount: container, type,
volume, path. Every volume name must start with `ifp_`. A name of 64 hex digits is a volume
Docker made by itself, for a volume path an image declares and nothing covers:

```
docker inspect --format '{{$c := .Name}}{{range .Mounts}}{{println $c .Type .Name .Destination}}{{end}}' $(docker compose ps -a -q)
```

Published ports. A published port is written with an arrow, for example
`127.0.0.1:8090->8090/tcp`; a port without an arrow is not published. Only three lines may
have an arrow: `edge` (8080 to 8082), `api-door-eu` (8090) and `api-door-us` (8091). Each
must start with `127.0.0.1:`:

```
docker compose ps --format "{{.Service}} {{.Ports}}"
```

Barriers and front door. Every line must start with `ok`. Every container must end with
code 0:

```
docker compose -f tests/skeleton/compose.yaml up --build
docker compose -f tests/skeleton/compose.yaml ps -a --format "{{.Service}} {{.ExitCode}}"
docker compose -f tests/skeleton/compose.yaml down
```

No administrator. The line for `master` must end with `0`:

```
docker compose exec -T identity-db psql -U postgres -d keycloak -At -c "select r.name, count(u.id) from realm r left join user_entity u on u.realm_id = r.id group by r.name"
```

### How the barrier checks work

`tests/skeleton/compose.yaml` holds one small container per place to look from. Each joins
the network view of one running platform container (`network_mode: "container:..."`). It
sees the names and the routes that container sees, no more and no fewer. Then
`netprobe.py` tries to open connections:

- `allow=<host>:<port>` must connect;
- `deny=<host>:<port>` must not: no name, no route, refused or no answer. The line printed
  says which. A misspelt name would also give "no name", so `check.sh` first checks that
  every name in `compose.yaml` is a service of the platform.

The pairs checked are taken from the network tables of `docs/contracts/topology.md`,
section 3. Among the forbidden ones:

| From | Must not reach |
|---|---|
| an agent | any database, another agent, the policy engine, the model servers, Keycloak, the other cell, the internet |
| the portal | the query API, the session service, the serving and record databases, the other cell, the internet |
| the query API | the record database, the audit database, the tick stream, the other cell, the internet |
| an Ontop slot | the record database, the other cell, the internet |
| the model gateway and the local model | the internet, the other cell |
| the sample system | everything but its systems door |
| the cross-region broker | every database |

`1.1.1.1:443` and `example.com:443` stand for "the internet". Only a connection attempt is
made; nothing is sent. Such a line also holds on a machine with no internet at all.

To try one more pair by hand:

```
docker compose -f tests/skeleton/compose.yaml run --rm from-agent-eu deny=record-db-eu:5432 allow=query-api-eu:8000
```

### What these checks do not show

- They show that a connection cannot be opened. They do not show what a service answers to
  a caller that may connect but is not allowed: the services are stubs.
- A barrier is checked from 12 places, not from all 102 services. `tests/compose` checks
  the network list of every service against the topology.
- The pages are fetched by a small HTTP client, not by a browser*.

## Embedding checks

They start the real embedding server twice, on the model files that `model-fetch` put into
the volume `ifp_models`, on a network with no route out, and ask it questions. The platform
must have been started once (for the volume); it does not have to run. Nothing of the
platform is changed.

Any shell:

```
docker compose -f tests/embedding/compose.yaml up --build --abort-on-container-exit --exit-code-from checks
docker compose -f tests/embedding/compose.yaml down
```

With a POSIX shell, and with more checks (no download, no write to the volume, a start with
no network at all):

```
sh tests/embedding/check.sh
```

Every line must start with `ok`. `tests/embedding/README.md` says what the lines mean and
what the server really answers.

## Skeleton state of the test profile

The five image folders are **stubs** in this branch.

- `fake-anthropic` and `hostile-agent` start, answer `GET /healthz` and `GET /readyz` with 200,
  and answer 501 on every other path.
- `wall`, `contract` and `e2e` are jobs. Each logs `skeleton: nothing to do yet` and exits 0.
  They test nothing yet. An exit code of 0 says only that the image starts.

Each folder has its own `README.md` and `TESTPLAN.md`. The real tests come with later branches.

```
docker compose --profile test up --build
```

The hostile agent uses the name and the key of `agent-client-m001-<cell>`. Stop that
container before the hostile agent is used: `docker compose stop agent-client-m001-<cell>`.

\* Not measured on more than one machine, or not tried.
