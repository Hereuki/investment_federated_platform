# deploy: how the platform is started and built

This folder holds the Compose files and the image folders. This page says how the Compose
files are made, how the images are built, and which choices were made here.

Figures marked with * were not measured.

## 1. Start, stop, reset

Run these in the repository root. You need Docker and nothing else.

| What | Command |
|---|---|
| Start everything | `docker compose up --build` |
| Start with the test containers | `docker compose --profile test up --build` |
| Start with the React dev server | `docker compose --profile dev up --build` |
| Stop, keep the data | `docker compose down` |
| Stop and delete the data | `docker compose down -v` |

The project name is `ifp`. The default start has 121 containers: 102 keep running, 19 are jobs
that do one task and exit with code 0. The last job, `welcome`, prints the addresses and the
demo logins. Cross-region totals are part of the default start; there is no profile for them.

Only five ports are published, all on `127.0.0.1`: 8080, 8081, 8082 (`edge`) and 8090, 8091
(`api-door-eu`, `api-door-us`).

## 2. The files

| File | Holds | Written by |
|---|---|---|
| `compose.yaml` (repository root) | the name `ifp` and the list of the three files below | hand |
| `deploy/compose/global.yaml` | what exists once, and the image builders (section 4) | the renderer |
| `deploy/compose/cell.template.yaml` | one cell with placeholders such as `<cell>` | the renderer |
| `deploy/compose/cell-eu.yaml`, `cell-us.yaml` | the template filled in for one cell | the renderer |
| `deploy/compose/identities.json` | the identities that have a key folder; copied into `ifp/volumes-init` and `ifp/keys-init` | the renderer |

Do not edit the generated files. `docs/contracts/topology.yaml` is the single source. Change it,
then render again. The template is not a file Compose reads. It is committed so that a reader
can see what is the same in both cells.

`compose.yaml` lists the three files under one `path`. Compose then merges them into one model.
That matters: a service in one file waits for a service in another file, and joins networks
defined in another file.

## 3. Render and check the Compose files

The renderer is `tools/render_compose.py`. It reads `docs/contracts/topology.yaml`.

**The container way (no Python on the host, no folder mounted).** Files go into the image with
`COPY` and come out with `docker build --output`.

```
# write the five files again
docker build -f tools/render.Dockerfile --target export --output type=local,dest=. .

# fail, and show the difference, if a committed file is stale
docker build -f tools/render.Dockerfile --target check .

# run the Compose tests (they include the stale check)
docker build -f tools/render.Dockerfile --target test .
```

**The host way (a convenience for developers).** Needs Python 3.12 or newer and PyYAML.

```
python tools/render_compose.py            # write the five files
python tools/render_compose.py --check    # exit 1 if a file is stale
```

Both ways write the same bytes. Line endings are LF on every host.

The renderer stops with a plain message when `topology.yaml` cannot be rendered. Examples: an
unknown key in a service, a `${NAME}` with no known demo default, a memory budget that does not
add up, an image that must be pinned by digest and has no digest.

The tests are in `tests/compose/`. They read `topology.yaml` with their own code, not with the
renderer, and compare it with the committed files. They check: nothing is stale; every service
is there with the right image, networks, volumes, limits, health check, start-up order and
profile; only the five door ports are published, on `127.0.0.1`; no bind mount and no Docker
socket; every service has a memory limit and log rotation; internal networks are internal; no
network joins the two cells; the default start stays at or under 48 GiB of memory limits.

After a change to the Compose files, also run `docker compose config` once per profile:

```
docker compose config --quiet
docker compose --profile test config --quiet
docker compose --profile dev config --quiet
```

## 4. How images are built

Rules for every Dockerfile:

1. The build context is the repository root. Paths in `COPY` start there.
2. An in-house Python image starts with the line `FROM ifp/python-base`. An agent image starts
   with `FROM ifp/agent-runtime`.
3. The last stage is the image that runs. A stage named `test` runs the unit tests.
   `docker compose up --build` builds the last stage. Run the tests with
   `docker build -f <Dockerfile> --target test .`

No Dockerfile needs to know anything else. The Compose files do the rest, as follows.

### 4.1 One builder per image

The two base images are built by two jobs of the topology, `python-base` and
`agent-runtime`. Each builds its image, runs `true` and exits 0.

Every other image built here has one Compose service that builds it and never runs. Its
name is `image-` plus the image name without `ifp/`: `image-postgres`, `image-query-api`.
All builders are in `global.yaml`.

```yaml
image-session-service:
  image: ifp/session-service
  pull_policy: build            # never looked up in a registry
  build:
    context: ../..              # the repository root
    dockerfile: services/session-service/Dockerfile
    additional_contexts:
      ifp/python-base: service:python-base
  scale: 0                      # no container, ever
  network_mode: none
```

A service that runs the image only names it:

```yaml
session-service-eu:
  image: ifp/session-service
  pull_policy: never            # never pulled; the builder made it
  depends_on:
    image-session-service: {condition: service_started}
```

Why each line is there:

- `scale: 0`: the builder is built but gets no container. It does not count among the 121.
- `pull_policy: build` on the builder and `pull_policy: never` on the users: Compose never asks
  a registry for an `ifp/...` image.
- `depends_on` on the builder: `docker compose up --build session-service-eu` builds the image
  first, also when you start one service only. Waiting for a builder takes no time.
- A builder of an image that only profile services use carries the same profile. The default
  start does not build test images.

### 4.2 Hazard (a): the base image must come from the same run

`FROM ifp/python-base` must mean "the base image this very run builds", not an old local image
and not a registry. The line `additional_contexts: ifp/python-base: service:python-base`
does that (`docs/contracts/topology.yaml`, `images.build_bases`). Compose hands the build of
`python-base` to the other build as a named input, and builds the base first. The same is done with `ifp/agent-runtime` for the agent images.

Only the builders of images that start from a built image get such an input, as the contract
says. The builders of `ifp/postgres`, `ifp/keycloak`, `ifp/opa`, `ifp/ontop`, `ifp/edge`,
`ifp/api-door` and `ifp/web-dev` get none: their Dockerfiles do not use the base image.

### 4.3 Hazard (b): one image, many services

`ifp/postgres` is used by 13 services, `ifp/ontop` by 24. With one builder per image, each
image is built once and exported once.

### 4.4 What was tried

Tried on Docker Engine 29.10.2, Compose v5.8.1, Buildx v0.39.0, Windows 11, Linux containers,
with tiny throw-away images. Each run started with none of the images present.

| Tried | Result |
|---|---|
| Base and child, child gets the base as `service:` input, `up --build` | base built first, child built from it, no registry asked, no container for the builder |
| Same, then the base is changed and `up --build` runs again | the child shows the new base content in the same run |
| Same files without `additional_contexts` | fails: `pull access denied` for the base image |
| Three levels: base, runtime, agent | built in order; a change in the base reaches the agent |
| One builder, 13 users with `pull_policy: never`, `up --build` | image exported once, 13 containers ran, no pull |
| Same without `pull_policy: never` | 13 pull attempts and 13 `pull access denied` messages, then it works |
| 13 services, each with the same `build:` and `image:` | 13 builds and 13 exports of one tag; works here, wasteful; not used |
| Builder without `pull_policy: build`, `up` without `--build` | one pull attempt for the built image; so the builders say `build` |
| `up --build <one user>` without `depends_on` on the builder | fails: `No such image` |
| `up --build <one user>` with `depends_on` on the builder | the image is built, the service starts |
| `up -d --wait`, `run --rm`, `pull` with builders at scale 0 | all work; `pull` skips the built images |
| The real base image and one real stub (`llm-egress`), under test names | built through this mechanism with unchanged Dockerfiles; the stub reported healthy as uid 10001 with a read-only root |

### 4.5 Everyday commands

| Want | Command |
|---|---|
| Rebuild one image | `docker compose build image-query-api` |
| Rebuild and restart one service | `docker compose up -d --build query-api-eu` |
| Unit tests of one service | `docker compose build python-base`, then `docker build -f services/query-api/Dockerfile --target test .` |
| See what would be built | `docker compose build --print` |

The second line of "unit tests" works because the first leaves `ifp/python-base` in the local
image store.

## 5. Demo secrets

Demo passwords and client secrets have built-in defaults in the Compose files, written
`${NAME:-default}` and marked `# DEMO`. Names and defaults follow `docs/contracts/tokens.md`,
section 7. They protect synthetic data only. Set the variable in your shell to override one.

`ANTHROPIC_API_KEY` has no default and is never written into a file. Without it the hosted
model route answers "not configured". No `.env` file is needed, and none is committed.

Key pairs are not here at all. `keys-init-<cell>` makes them at first start, into a volume.

## 6. Third-party services

Configured as `topology.yaml` says. What was tried with the rendered service definitions:

| Service | Tried | Result |
|---|---|---|
| `kafka-<cell>` (`apache/kafka:4.4.0`, one node, KRaft) | started with the rendered variables, volume and 512 MiB limit; created the tick topic; wrote and read one message | healthy after about 12 seconds; 295 MiB in use |
| `embedding-<cell>` (text-embeddings-inference `cpu-1.10`) | started with the model folder in the volume and `HF_HUB_OFFLINE=1` | healthy; one text gave 384 numbers; 323 MiB in use |
| `local-llm-<cell>` (llama.cpp server, pinned by digest) | started with every rendered flag and a tiny stand-in model file | healthy; a chat request with a tool list was answered |
| `local-llm-<cell>` with the real Qwen3-4B file | the full start | healthy; 3.1 to 3.4 GiB of the 3.5 GiB limit in use while idle; speed of an answer not measured* |
| `embedding-<cell>` with the 8 pinned files | the full start | healthy; 325 to 455 MiB of the 768 MiB limit |
| `keycloak` | the full start | healthy; about 660 MiB of the 1 GiB limit |
| `kafka-<cell>` | the full start | healthy; 350 to 370 MiB of the 512 MiB limit |
| Health checks of `keycloak`, `opa-<cell>`, `edge`, the databases | run against the base images (Keycloak in dev mode, OPA without the bundle) | all reported healthy |

The llama.cpp image is pinned by digest. Tag `server` was
`sha256:2819eb6e66a3748779389ee00ad9fa3b70671db6f066fa259931b732b5e72c10` on 2026-12-22 (the
multi-platform index). The digest is in `IMAGE_DIGESTS` in `tools/render_compose.py`. To move
to a newer build: `docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server`, change
the entry, render again.

## 7. Choices made here

`topology.yaml` does not settle these. The renderer does, in one place each
(the constants at the top of `tools/render_compose.py`).

| Topic | Choice | Why |
|---|---|---|
| Image builders | 35 extra Compose services `image-*` at scale 0 (41 with all profiles); they are not in `topology.yaml` | section 4 |
| Extra `depends_on` edge | every service that runs a built image waits for its builder (`service_started`) | starting one service builds its image; no other edge is added |
| No network listed | `network_mode: none` | otherwise Compose would attach the container to a default network |
| Volume mounts | long form, `type: volume`, sub-path by `volume.subpath` | a reader sees only its own part of a shared volume |
| `keys: {own, public}` | sub-path `private/<IFP_SERVICE>` at `/run/ifp/keys/own`, sub-path `public` at `/run/ifp/keys/public`, both read-only | as the header of `topology.yaml` says |
| `ifp/ontop` | gets the in-house defaults and the common variables, although it starts from `ontop/ontop` | it runs the in-house supervisor and reads files owned by uid 10001 |
| `ifp/edge`, `ifp/api-door` | read-only root, `/tmp` in memory, all capabilities dropped, `no-new-privileges`; user as the image sets it (10001); no init process and no common variables | `docs/contracts/api/edge.md`, section 2, asks for a read-only root. They are the only containers with a host port. `topology.yaml` has no field for it |
| `volumes-init` jobs | user `0:0`, all capabilities dropped, then `CHOWN`, `DAC_OVERRIDE`, `FOWNER` added | the least a root job needs to create folders and hand them to uid 10001, also on a second run |
| Restart policy of third-party services | `unless-stopped`, as for in-house services | a database should come back after a crash too |
| Health check `opa` | the query is written as two steps: `r := http.send(...); r.status_code == 200` | `opa eval --fail` exits 1 only when the query has no result. The one-comparison query of the contract has the result `false` when OPA is down, so it exits 0 and can never fail (measured: exit 0 with nothing listening; the two-step form exits 1) |
| `attach: false` on `opa-<cell>` | a plain `docker compose up` does not show OPA's log lines; `docker compose logs opa-<cell>` does | OPA writes two lines for every request, also for its own health check: 24 lines a minute, which would push the welcome text off the screen. Its command line is fixed by the contract |
| `EDGE_WEB_DEV` on `edge` | set to `${IFP_WEB_DEV:-}` although `topology.yaml` does not list it | `docs/contracts/api/edge.md`, sections 3 and 10, need it for profile `dev`; empty in the default start |
| Commands | written as a list of words | no second round of shell splitting |
| Labels | `ifp.kind` (`service`, `job`, `image`), `ifp.zone`, `ifp.cell` on every service | lets you filter, for example `docker ps --filter label=ifp.kind=job` |
| Demo defaults | database passwords by the naming rule of `tokens.md` 7.1; the four other secrets from a small table | a new `${NAME}` without a rule stops the renderer |

## 8. Known limits

- `audit-anchor-<cell>` has the 32 MiB limit of `topology.yaml`. Its stub is written to fit
  (16 MiB when idle; see `services/audit-anchor/README.md`). The room left is small: with no
  swap in Docker, a `docker exec` at the same moment as a health check can get it stopped
  for lack of memory. Docker Desktop has swap by default.
- The fixed subnets `10.77.x`, `10.78.x`, `10.79.x` must be free in Docker on the machine.
- `contract-tests-<cell>` mounts sub-paths of the keys volume but waits only for the door. It
  is a profile `test` job that runs against a started stack, where the sub-paths exist.
- Measured figures of the full start (build time, time until the welcome text, memory, disk)
  are in the `README.md` of the repository root.
