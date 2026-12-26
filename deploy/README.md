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

The renderer is `tools/render_compose.py`. It reads `docs/contracts/topology.yaml` and nothing
else: it holds no table of its own. Image folders, base images, health probes and their timing,
hardening, restart policy, stop grace period, labels, the digest of a pinned image, the demo
secret defaults and the form of their names, the words of the global part and the paths of the
files written are all fields of the contract. A test fails when a name of an image, a digest,
a demo default or one of those words appears in the renderer. The rules the renderer applies
(for example the two key mounts of `keys:`) are written in the header of the contract.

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
add up, an image that must be pinned by digest and has no digest, an image whose entry does
not say its hardening, a volume path an image declares that no named volume and no memory file
system covers.

The tests are in `tests/compose/`. They read `topology.yaml` with their own code, not with the
renderer, and compare it with the committed files. They check: nothing is stale; every service
is there with the right image, networks, volumes, limits, health check, start-up order and
profile; only the five door ports are published, on `127.0.0.1`; no bind mount and no Docker
socket; every service has a memory limit and log rotation; internal networks are internal; no
network joins the two cells; the limits of the default start add up to exactly 49,152 MiB
(48 GiB); every container carries the hardening its image entry names, and no container is
left without an entry; no health probe starts Python or Java; the OPA probe can fail; every
container has the stop grace period and the restart policy of the contract; every volume path
an image declares is covered, so that no volume without a name is made.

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
   with `FROM ifp/agent-runtime`. The entry of the image under `images.built` in `topology.yaml`
   says the same in its field `from`, and names the Dockerfile in its field `dockerfile`.
3. The last stage is the image that runs. A stage named `test` runs the unit tests.
   `docker compose up --build` builds the last stage. Run the tests with
   `docker build -f <Dockerfile> --target test .`

No Dockerfile needs to know anything else. The Compose files do the rest, as follows.

### 4.1 One builder per image

The two base images are built by two jobs of the topology, `python-base` and
`agent-runtime`. Each builds its image, runs `true` and exits 0.

Every other image built here has one Compose service that builds it and never runs. Its
name is `image-` plus the image name without `ifp/`: `image-postgres`, `image-query-api`
(`conventions.image_builders` in `topology.yaml`: prefix `image-`, scale 0). All builders are
in `global.yaml`: 35 in the default start, 41 with the three profiles (`test`, `dev`, `hostile`).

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

Only the builders of images that start from a built image get such an input: the renderer
follows the field `from` of the image's entry. The builders of `ifp/postgres`, `ifp/keycloak`,
`ifp/opa`, `ifp/neo4j-slot`, `ifp/edge`, `ifp/api-door` and `ifp/web-dev` get none: their entries
name a third-party image in `from`.

### 4.3 Hazard (b): one image, many services

`ifp/postgres` is used by 13 services, `ifp/neo4j-slot` by 28 (per cell 10 slots and 4 steward
instances). With one builder per image, each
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
| `local-llm-<cell>` with the real Qwen3-4B file | an earlier full start, with the old probes (the last row of this table has the present figures) | healthy; 3.1 to 3.4 GiB of the 3.5 GiB limit in use while idle; speed of an answer not measured* |
| `embedding-<cell>` with the 8 pinned files | the same earlier start | healthy; 325 to 455 MiB of the 768 MiB limit |
| `keycloak` | the same earlier start | healthy; about 660 MiB of the 1 GiB limit |
| `kafka-<cell>` | the same earlier start | healthy; 350 to 370 MiB of the 512 MiB limit |
| Health checks of `keycloak`, `opa-<cell>`, `edge`, the databases | run against the base images (Keycloak in dev mode, OPA without the bundle) | all reported healthy |
| `kafka-<cell>` with two memory file systems on the volume paths the image declares and the platform does not use (`/etc/kafka/secrets`, `/mnt/shared/config`) | a throw-away container with the rendered variables, no capability, 512 MiB and no swap, a new volume; then a second start on that volume | the probe passed at both starts; a topic was created and was there after the second start; no volume without a name. A container made without the two memory file systems got one for each path |
| The full start with the probes, limits and hardening of sections 6.1 and 6.2 (kept volumes) | memory in use and highest value seen, from the container's own counters, a few minutes after the start, idle | `keycloak` 585 and 589 of 1,024 MiB; `kafka-<cell>` 334 to 336 and 340 to 346 of 512 (no swap used; before, with Kafka's own tool as the probe, the highest value was the limit); `local-llm-<cell>` 2,334 and 2,337 of 3,584; `embedding-<cell>` 324 and 328 of 768; `identity-db` 41 and 45 of 192; `audit-anchor-<cell>` 16 and 21 of 64 |

The llama.cpp image is pinned by digest. Tag `server` was
`sha256:2819eb6e66a3748779389ee00ad9fa3b70671db6f066fa259931b732b5e72c10` on 2026-12-22 (the
multi-platform index). The digest is in `docs/contracts/topology.yaml`, in the image's entry
under `images.third_party` (`pin: digest`, `digest`, `digest_resolved`). To move to a newer
build: `docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server`, change the two
fields, render again. Since branch 39 every other third-party image is pinned by digest too
(the owner's decision on `docs/design/left-out.md` 6, item 19): `apache/kafka:4.4.0` and the
embedding server under `images.third_party`, and the images the Dockerfiles start from or copy
from (`python:3.13-slim`, `node:26-alpine`, `caddy:2.11`, `pgvector/pgvector:1.0.0-pg18`,
`openpolicyagent/opa:1.23.3`, `quay.io/keycloak/keycloak:26.8.4`, `neo4j:5.26.35-community`) under
`images.base_images`. Each `FROM` and `COPY --from` line names `<tag>@<digest>`, the tag for
the reader; `tests/compose` fails when a line and the contract differ. The digests are those of
the images the last gate ran on. They are changed on purpose when upgrading.

### 6.1 Health checks

The probes and their timing are in `topology.yaml` (`conventions.healthchecks`,
`healthcheck_timing`, `healthcheck_timing_overrides`); `docs/contracts/topology.md`, section
5.5, explains them. In short:

- Every in-house container, the Neo4j slots and steward instances, Keycloak, Kafka and the embedding server
  are probed with one line of `bash` that uses built-ins (`/dev/tcp`). The databases use
  `pg_isready`, the two Caddy images `wget`, the model server `curl`, OPA its own `opa eval`.
  No probe starts Python or Java (a test checks this). Measured cost of one probe, as processor
  time of the whole `docker exec`: 0.12 s for bash against 0.76 s for the Python one-liner used
  before; Kafka's own command-line tool 7.3 s measured with the container's own checks running,
  about 4.6 s net (estimate). The cost of the `opa eval` probe was not measured*.
- Timing: every 2 s during the start period (120 s; 300 s for Keycloak, Kafka, the model
  server, the embedding server, the Neo4j slots and steward instances) until the first success, then every
  30 s; time-out 5 s; 4 failures in a row mean unhealthy. A container that becomes ready only
  after its start period is noticed up to 30 s late.
- Measured on the idle stack, 12 processors: before, the sum over the 102 containers was 158 to
  1,047 % of one processor (7 samples, mean 657 %). After: 22 to 141 % (17 samples, mean about
  66 %), while other work ran on the same machine.

### 6.2 Hardening

What each container gets is a field of the contract: `conventions.in_house_defaults` for the
in-house images, and `hardening` in the entry of every other image under `images`. The table
is in `docs/contracts/topology.md`, section 5.6. Seen with `docker inspect` on the started
stack: all 102 standing containers drop all capabilities and set `no-new-privileges`; all have
a read-only root file system except `kafka-eu` and `kafka-us`; the databases get five
capabilities back (the start script of the image changes user and hands the data folder
over); the model server and the embedding server run as user 10001; no container restarted
and none was stopped for lack of memory.

Named volumes only: `apache/kafka`, `ifp/postgres` and `ifp/neo4j-slot` declare volume paths of
their own, and Docker makes a volume without a name for each such path that nothing covers.
The contract lists the paths (`declared_volumes` of the image entry) and every one is covered
by a named volume or a memory file system (`docs/contracts/topology.md`, section 5.6). The
renderer stops otherwise, and `sh tests/skeleton/check.sh` fails when a running container
uses a volume without a name. Starts made before this was settled left two such volumes per
broker behind; `docker volume ls --filter dangling=true` lists volumes that no container
uses, theirs among them.

Each line of that table was tried in throw-away containers with new volumes (first and second
start) and on the whole stack with kept volumes. Not tried: the whole stack with new volumes,
and `ifp/web-dev` (profile `dev`), which is not hardened.

### 6.3 Stop

Every container has `stop_grace_period: 30s`. `docker compose stop` took 46 seconds for the
121 containers. Exit codes seen: 67 times 0 and 54 times 143 (the 51 in-house containers that
run Uvicorn, the two Kafka brokers and Keycloak); none was killed (137). The contract asks
for exit code 0 after a clean stop; the in-house part is a to-do for the common library
(`docs/contracts/CHANGES-AFTER-REVIEW.md`, section 4.5). Before the grace period was set,
Keycloak and the two model servers ended with 137.

## 7. Choices that are now in the contract

Until the review after the skeleton the renderer settled a number of things itself, in
constants at the top of `tools/render_compose.py`. They are fields of `topology.yaml` now, and
`docs/contracts/topology.md` explains them. Where to look:

| Topic | Where in `topology.yaml` | What it says |
|---|---|---|
| Image builders | `conventions.image_builders` | 35 extra Compose services `image-*` at scale 0 (41 with the profiles test, dev and hostile); section 4 |
| Dockerfile and base of every built image | `images.built`, fields `dockerfile` and `from` | the builder gets the base as a named input when `from` is a built image |
| Hardening | `conventions.in_house_defaults`; `hardening` in every other image entry | section 6.2 |
| `volumes-init` jobs | `hardening` of `ifp/volumes-init` | user `0:0`, all capabilities dropped, then `CHOWN`, `DAC_OVERRIDE`, `FOWNER` added: the least a root job needs to create folders and hand them to uid 10001, also on a second run |
| Restart policy | `conventions.restart` | `unless-stopped` for every service, third-party ones too; `no` for jobs |
| Stop | `conventions.stop` | grace period 30 s; a clean stop ends with exit code 0 |
| Health check `opa` | `conventions.healthchecks.opa` | the query has two steps, `r := http.send(...); r.status_code == 200`. `opa eval --fail` exits 1 only when the query has no result; a one-comparison query has the result `false` when OPA is down, so it exits 0 and can never fail (measured) |
| `attach: false` on `opa-<cell>` | the service field `attach` | a plain `docker compose up` does not show OPA's log lines; `docker compose logs opa-<cell>` does. OPA writes two lines for every request, also for its own health check |
| `EDGE_WEB_DEV` on `edge` | the `env` of `edge` | `${IFP_WEB_DEV:-}`: empty in the default start, set for profile `dev` |
| Labels | `conventions.labels` | `ifp.kind` (`service`, `job`, `image`), `ifp.zone`, `ifp.cell` on every service; for example `docker ps --filter label=ifp.kind=job` |
| Demo defaults | `conventions.demo_secret_defaults` | database passwords by the naming rule of `tokens.md` 7.1 (`rule`: the form of the name and its default); the others listed; a new `${NAME}` without a rule stops the renderer |
| Digest of a pinned image | `images.third_party`, fields `pin`, `digest`, `digest_resolved` | section 6 |
| Volume paths an image declares itself | `declared_volumes` of the image entry | each is covered by a named volume or a memory file system; section 6.2 |
| Words of the global part | `conventions.global_scope` | `global` and `GLOBAL` where a cell service gets its cell (`IFP_CELL`, `IFP_REGION`, the label `ifp.cell`) |
| Path of the identities file | `conventions.compose_files.identities` | `deploy/compose/identities.json` |

What the renderer still decides is how a contract field is written in Compose, and nothing
that a reader of the contract would have to know:

| Topic | Form | Why |
|---|---|---|
| Extra `depends_on` edge | every service that runs a built image waits for its builder (`service_started`) | starting one service builds its image; no other edge is added |
| No network listed (`networks: []`) | `network_mode: none` | otherwise Compose would attach the container to a default network |
| Volume mounts | long form, `type: volume`, sub-path by `volume.subpath` | a reader sees only its own part of a shared volume |
| `keys: {own, public}` | sub-path `private/<IFP_SERVICE>` of the volume `<cell>-keys` at `/run/ifp/keys/own`, sub-path `public` at `/run/ifp/keys/public`, both read-only | a rule, written in the header of `topology.yaml` |
| Commands | written as a list of words | no second round of shell splitting |

## 8. Known limits

- `audit-anchor-<cell>` has a limit of 64 MiB now (it was 32; `identity-db` gave 64 MiB, so
  the total is unchanged). On the started stack it used 16 MiB and peaked at 21. In a
  throw-away container without swap it stayed up at 32, 48 and 64 MiB with the new probe.
  `services/audit-anchor/README.md` and the comments of that stub still describe the 32 MiB
  limit and the old probe; they are corrected with the audit branch.
- `kafka-<cell>` keeps a writable root file system (the image writes its configuration and
  its log files under `/opt/kafka` at every start).
- The list of volume paths an image declares (`declared_volumes`) is written by hand from
  `docker image inspect`. A new image version can declare another path; the skeleton check
  on the running stack is what notices it.
- The in-house containers end with exit code 143 on `docker compose stop`, not 0 (section 6.3).
- The fixed subnets `10.77.x`, `10.78.x`, `10.79.x` must be free in Docker on the machine.
- The profiles `test` and `dev` were checked with `docker compose config` only; their containers
  were not started in this work.
- Measured figures of the full start (build time, time until the welcome text, memory, disk)
  are in the `README.md` of the repository root.
