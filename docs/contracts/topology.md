# Topology: what runs, and what may talk to what

`topology.yaml` is the single source for what runs. This file says the same in words. If the two
ever differ, `topology.yaml` is right and this file has a defect. The Compose files are rendered
from `topology.yaml`; nobody edits them by hand.

Read this file to learn: which containers exist, what each is for, which networks and volumes
join them, in which order they start, who may call whom, and how much memory they may use.
The wiring variables of each service (the `env` blocks) are only in `topology.yaml`.

## 1. The shape

**One Compose project.** The project is named `ifp`. `docker compose up --build`, run in the
repository root, starts the whole default start: 121 containers, of which 102 keep running and 19
are jobs that do one task and exit. There is no second command.

**A global part and two cells.** A *cell* is a complete, separate copy of the platform for one
region. There are two: `eu` (region `EU`) and `us` (region `US`). The *global part* exists once:
sign-in (Keycloak), the front door, and a few start-up jobs. Two cells share nothing that holds
business data:

- no network joins a container of one cell with a container of the other cell;
- no volume written in one cell is mounted in the other;
- each cell has its own databases, keys, policy engine, agents and audit trail.

What both cells do share: Keycloak (identities only), the front door `edge` (it passes requests
on and holds nothing), and two read-only volumes: `models` (model files) and `global-ref`
(synthetic data products tagged `GLOBAL`, which each cell loads into its own database). One
more container, `xregion-broker`, has a path to both cells; it carries totals over groups only
and is part of the default start (`api/xregion-broker.md`).

**Compose files.**

| File | Holds | Written by |
|---|---|---|
| `compose.yaml` | `name: ifp` and an `include:` of the three files below | hand |
| `deploy/compose/global.yaml` | the global part | `tools/render_compose.py` |
| `deploy/compose/cell-eu.yaml`, `deploy/compose/cell-us.yaml` | one cell each | `tools/render_compose.py`, from `deploy/compose/cell.template.yaml` |

`tools/render_compose.py` reads `topology.yaml`. The rendered files are committed. A test renders
them again and fails if a byte differs.

**Names.** A service of a cell carries the cell as a suffix: `query-api-eu`. A network or volume
of a cell carries it as a prefix: `eu-control`, `eu-record-db-data`. Global things carry no cell.
The service name is also the host name other containers use.

**Doors.** Only door containers publish a port on the host, and only on `127.0.0.1`. The ports
are fixed. Everything is plain HTTP: this is a demo on one machine.

| Host address | Container | Leads to |
|---|---|---|
| `http://localhost:8080` | `edge` | the EU portal: the React pages, and `/api/*` passed to `portal-eu` with the path unchanged |
| `http://localhost:8081` | `edge` | the US portal: the React pages, and `/api/*` passed to `portal-us` with the path unchanged |
| `http://localhost:8082` | `edge` | Keycloak's sign-in pages of realm `ifp` (`/realms/ifp/*`, `/resources/*`); every other path answers 404, so the admin console is not reachable. No Keycloak administrator exists in the running stack (`api/keycloak-realm.md`, 9.5) |
| `http://localhost:8090` | `api-door-eu` | the EU door for other internal systems |
| `http://localhost:8091` | `api-door-us` | the US door for other internal systems |

The systems door forwards exactly these paths and answers 404 to the rest:

| Path at the door | Forwarded to |
|---|---|
| `POST /realms/ifp/protocol/openid-connect/token` | `keycloak:8080` |
| `/session/v1/system-sessions` | `session-service-<cell>:8000`, as `/v1/system-sessions` |
| `/v1/*`, `/mcp/*`, `/openapi/*`, `GET /.well-known/oauth-protected-resource/*` | `systems-query-<cell>:8000` |
| `/healthz` | answered by the door itself |

**Addresses inside Docker.** Every in-house service listens on port 8000 and is called as
`http://<service>-<cell>:8000` (global services: `http://<service>:8000`). The two third-party
model servers (`local-llm`, `embedding`) are started on port 8000 too. The exceptions:

| Container | Port |
|---|---|
| every PostgreSQL server (`*-db-<cell>`, `identity-db`) | 5432 |
| `opa-<cell>` | 8181 |
| `kafka-<cell>` | 9092 |
| `keycloak` | 8080 (9000 for its own health check) |
| `edge` | 8080, 8081, 8082 |
| `api-door-<cell>` | 8090 (EU), 8091 (US) |

**What every in-house container has in common.** In-house means: built in this repository from
`ifp/python-base` (directly, or through `ifp/agent-runtime`), and `ifp/ontop` (until branch 54), which runs the
in-house supervisor (`topology.yaml`, `conventions.in_house_base` and the image entries).

| Item | Value |
|---|---|
| Port | 8000 |
| `GET /healthz` | 200 when the process has finished its own start-up (keys read, its own migrations applied). Docker's health check asks this (section 5.5) |
| `GET /readyz` | 200 when the service and everything it needs can serve a request; otherwise 503 |
| User | `10001:10001`, never root (the two `volumes-init` jobs are the exception: section 5.6) |
| File system | read-only root; `/tmp` is a memory file system |
| Rights | all Linux capabilities dropped; `no-new-privileges`; an init process as process 1 |
| Restart | `unless-stopped`; jobs: `no`. This holds for every container, in-house or not |
| Stop | exits with code 0 within 30 seconds of SIGTERM (`README.md`, section 3, "Stop") |
| Logs | Docker `json-file`, at most 3 files of 10 MB |
| Common variables | `IFP_CELL` (`eu`, `us`, or `global`), `IFP_REGION` (`EU`, `US`, or `GLOBAL`), `IFP_SERVICE` (the service name without the cell suffix; this is the identity in its service assertions), `IFP_KEYS_DIR=/run/ifp/keys`, `IFP_LOG_LEVEL=info` |
| First database connection | retried for at least 60 seconds (first after 1 second, doubling up to 10 seconds) before the process gives up; this holds for jobs too |
| Keys | its own private keys read-only at `/run/ifp/keys/own`, the cell's public keys read-only at `/run/ifp/keys/public` (`tokens.md`, section 1.4) |

**Images.** Versions are pinned in `topology.yaml` under `images`. Every built image has an
entry there with its folder (`dockerfile`) and the image it starts from (`from`): by its exact
name, or by one of the two rules `ifp/agent-<agent>` and `ifp/<service>`. Nothing is read from
comments.

| Image | Built from | Used by |
|---|---|---|
| `ifp/python-base` | `python:3.13-slim` | base of every in-house service; holds `libs/ifp_common` and `bash` |
| `ifp/<service>` | `ifp/python-base` | one in-house service; `services/<service>/Dockerfile` |
| `ifp/volumes-init` | `ifp/python-base` | the two `volumes-init` jobs; `services/volumes-init/Dockerfile`; the one image that runs as root |
| `ifp/fake-anthropic`, `ifp/agent-hostile`, `ifp/wall-tests`, `ifp/contract-tests`, `ifp/e2e` | `ifp/python-base` | the test containers; `tests/fake-anthropic/`, `tests/hostile-agent/`, `tests/wall/`, `tests/contract/`, `tests/e2e/` |
| `ifp/web-dev` | `node:26-alpine` | `web-dev` (profile `dev`); `portal/web/Dockerfile` |
| `ifp/portal` | `ifp/python-base` | `portal-<cell>`, `portal-migrate-<cell>` |
| `ifp/agent-runtime`, `ifp/agent-<agent>` | `ifp/python-base`, then the runtime | the agent containers |
| `ifp/postgres` | `pgvector/pgvector:1.0.0-pg18` | every database server; `IFP_DB_ROLE` picks the first-start scripts (`data-model.md`, section 1) |
| `ifp/ontop` | `ontop/ontop:5.5.0` | slots and steward endpoints; adds the PostgreSQL driver 42.7.15 and the Python supervisor. Ontop, until branch 54 (section 9 has its successor `ifp/neo4j-slot`) |
| `ifp/opa` | `openpolicyagent/opa:1.23.3` | `opa-<cell>`; holds the policy bundle |
| `ifp/keycloak` | `quay.io/keycloak/keycloak:26.8.4` | `keycloak`; holds the realm file |
| `ifp/edge`, `ifp/api-door` | `caddy:2.11` (the React files are built with `node:26-alpine`) | the doors |
| `apache/kafka:4.4.0` | used as it is | `kafka-<cell>` |
| `ghcr.io/ggml-org/llama.cpp:server` | used as it is, pinned by digest (the digest and the day it was resolved are fields of its entry) | `local-llm-<cell>` |
| `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10` | used as it is | `embedding-<cell>` |

**How the base images are built first.** Compose builds images side by side and does not order
builds by `depends_on`. A Dockerfile that says `FROM ifp/python-base` would otherwise look for
that image in a registry and fail. So:

- `python-base` and `agent-runtime` are Compose services of their own (jobs of the global part).
  Each has a `build` section; its container runs `true` and exits with code 0.
- Every image that starts `FROM ifp/python-base` declares
  `build.additional_contexts: {"ifp/python-base": "service:python-base"}`. The five agent
  images declare `build.additional_contexts: {"ifp/agent-runtime": "service:agent-runtime"}`
  as well. Compose then builds the named service first and hands its image to the build under
  that name. An image that starts from no built image (`ifp/postgres`, the doors, ...)
  declares none. The hostile test agent starts from `ifp/python-base` today; when its branch
  builds it on the agent runtime, it changes `from` in the image's entry.
- Every other built image is built by one build-only Compose service, `image-<name>` (scale 0:
  it never gets a container). A service that runs a built image names the image with
  `pull_policy: never` and waits for its builder, so that starting one service alone builds
  its image first (`topology.yaml`, `conventions.image_builders`). The builders are not
  containers and are not counted.
- This needs Docker Compose 2.22 or newer. `preflight` runs inside a container and cannot see
  the Compose version; an older Compose stops at build time with its own error, before any
  container starts. The repository's `README.md` names the minimum version.

`tools/render_compose.py` writes these settings; `topology.yaml` records them under
`images.build_bases`.

Generated files (`generated-layout.md`) are committed and copied into the images at build time.
No container compiles anything at start.

## 2. Zones and their services

A zone is a group of services with one job. `<cell>` stands for `eu` or `us`; every row of a
cell table exists twice. "Health check" names an entry of `conventions.healthchecks` in
`topology.yaml`; `-` means the container is a job and has none.

### 2.1 Global part (exists once)

**Zone `bootstrap`.** Jobs that prepare the machine and print the welcome banner. Each does one task and exits with code 0. All are safe to run again: they skip what is already done.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `preflight` | job | `ifp/preflight` | 64 | - | none | Reads the memory and disk Docker really has; prints a plain warning below 32 GB memory or 30 GB free disk. Always exits 0. |
| `python-base` | job | `ifp/python-base` | 16 | - | none | Exists so that Compose builds the base image of every in-house service before the images that start FROM it (images.build_bases). Its container runs `true` and exits 0. |
| `agent-runtime` | job | `ifp/agent-runtime` | 16 | - | none | Exists so that Compose builds the agent runtime image before the five agent images that start FROM it. Its container runs `true` and exits 0. |
| `volumes-init` | job | `ifp/volumes-init` | 64 | - | none | Creates the folder layout of the global shared volumes and gives them to uid/gid 10001. |
| `model-fetch` | job | `ifp/model-fetch` | 256 | - | `fetch-egress` | Downloads the language model file and the embedding model once, checks the pinned checksums, writes /models/.complete. Skips what is already there. |
| `ref-publish` | job | `ifp/seed-data` | 512 | - | none | Generates the synthetic GLOBAL data products (fixed seed) into the global-ref volume. Skips if already complete. |
| `welcome` | job | `ifp/welcome` | 64 | - | `welcome` | Last job. Polls the doors until ready (at most 20 minutes), then prints the three addresses, every demo login, the build status of each cell and which model routes are live. |

**Zone `identity`.** Sign-in. Keycloak is the identity provider: it signs people in, holds the demo users with their job roles and entitlements, and signs in registered systems. It exists once and serves both cells. It holds no business data.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `identity-db` | service | `ifp/postgres` | 192 | postgres | `id-db` | Keycloak's database. |
| `keycloak` | service | `ifp/keycloak` | 1024 | keycloak | `id-db`, `id-front`, `eu-id-portal`, `eu-id-session`, `eu-id-systems`, `us-id-portal`, `us-id-session`, `us-id-systems` | Signs people in; holds demo users, job roles and entitlements; signs in registered systems. Realm ifp is imported at first start. |

**Zone `edge`.** The front door. The only container that publishes the portal and sign-in ports on the host.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `edge` | service | `ifp/edge` | 64 | caddy_edge | `public`, `id-front`, `eu-edge`, `us-edge`, `edge-dev`, `welcome` | The front door. Port 8080 = EU portal, 8081 = US portal, 8082 = sign-in. Serves the built React files, passes /api/ to that cell's portal and only the realm's sign-in paths to Keycloak. Publishes `127.0.0.1:8080:8080`, `127.0.0.1:8081:8081`, `127.0.0.1:8082:8082`. |

**Zone `xregion`.** Cross-region totals. `xregion-broker` is the only container with a network path to both cells. It relays requests for totals over groups and holds nothing on disk (`api/xregion-broker.md`).

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `xregion-broker` | service | `ifp/xregion-broker` | 128 | in_house | `eu-xr`, `us-xr` | The only component with a path to both cells. Relays aggregate-only requests for cross-region questions. Holds nothing on disk. |

### 2.2 Cell part (exists once per cell)

**Zone `bootstrap`.** Per-cell jobs that prepare the shared volumes and create the cell's keys.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `volumes-init-<cell>` | job | `ifp/volumes-init` | 64 | - | none | Creates the folder layout of this cell's shared volumes (including `keys/private/<identity>`, keys/public and `slots/slot-<nn>`) and gives them to uid/gid 10001. |
| `keys-init-<cell>` | job | `ifp/keys-init` | 64 | - | none | Generates this cell's key pairs and symmetric keys into the keys volume. Creates only what is missing; never replaces a key. |

**Zone `portal`.** The web application of the cell. It is outside the platform's trust: it holds no session token and has no route to data. Its only platform address is `ask-service-<cell>`.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `portal-db-<cell>` | service | `ifp/postgres` | 192 | postgres | `<cell>-portal-db` | The portal's own database. |
| `portal-migrate-<cell>` | job | `ifp/portal` | 256 | - | `<cell>-portal-db` | Creates or upgrades the portal tables (Django migrate). |
| `portal-<cell>` | service | `ifp/portal` | 320 | in_house | `<cell>-edge`, `<cell>-id-portal`, `<cell>-portal-db`, `<cell>-front` | The web application's back end: sign-in, cookie session, the API React calls, conversation index, feedback; relays the event stream. Holds no session token and no route to data. |

**Zone `access`.** The platform services a question passes through: policy (OPA), sessions, the registry of builds, the catalog, the ask service, the query API for agents, and the gateway to the language models.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `platform-db-<cell>` | service | `ifp/postgres` | 256 | postgres | `<cell>-platform-db` | Database server for the access zone's bookkeeping: databases registry, catalog, session, ask. |
| `opa-<cell>` | service | `ifp/opa` | 96 | opa | `<cell>-control` | Answers 'may this caller do this?' from the baked-in policy bundle. Read-only: the bundle cannot be changed at run time. No answer means refusal. |
| `session-service-<cell>` | service | `ifp/session-service` | 160 | in_house | `<cell>-control`, `<cell>-id-session`, `<cell>-platform-db`, `<cell>-systems`, `<cell>-xr` | Checks Keycloak tokens, reads entitlements from them, issues the session token bound to ONE wall scope, keeps approvals and the list of closed sessions. |
| `registry-api-<cell>` | service | `ifp/registry-api` | 160 | in_house | `<cell>-control`, `<cell>-platform-db` | Dynamic state only: builds, slots and what is live; the build-request queue; query-time restrictions (the deny list). |
| `catalog-api-<cell>` | service | `ifp/catalog-api` | 160 | in_house | `<cell>-control`, `<cell>-platform-db` | The thin catalog: data-product contracts, lineage events, quality scores, freshness, glossary, owners. Entries carry walls and are filtered by the caller's wall scope. |
| `ask-service-<cell>` | service | `ifp/ask-service` | 256 | in_house | `<cell>-front`, `<cell>-control`, `<cell>-platform-db`, `<cell>-embed`, `<cell>-xr`, the 8 agent networks | People's way in. Lists working contexts, proposes the agent, obtains the session, opens the run at the gateway, starts and watches the agent, checks envelope signatures, files the answer, closes the session, reopens stored answers. Passes steward and oversight requests on to oversight-service. |
| `query-api-<cell>` | service | `ifp/query-api` | 256 | in_house | `<cell>-control`, `<cell>-serving`, `<cell>-serving-db`, `<cell>-embed`, `<cell>-live-db`, `<cell>-xr`, the 8 agent networks | EP3, agents only. One OpenAPI operation and one identical MCP tool per approved template; checks token, session state and policy, picks the build, probes build identity, fills the template, applies restrictions, signs the envelope, writes the audit records. |
| `llm-gateway-<cell>` | service | `ifp/llm-gateway` | 256 | in_house | `<cell>-control`, `<cell>-llm-local`, `<cell>-llm-out`, the 8 agent networks | EP4, the only way to a language model. Owns the run transcript; accepts only the registered instructions, the recorded question, platform-built history and signed envelopes of this session; applies the model routing rule; audits every call. Has a built-in stub model. |
| `llm-egress-<cell>` | service | `ifp/llm-egress` | 64 | in_house | `<cell>-llm-out`, `<cell>-egress` | The gateway's only way towards the internet: a forward proxy that allows one host and port and refuses everything else. |
| `local-llm-<cell>` | service | `ghcr.io/ggml-org/llama.cpp:server` | 3584 | llama | `<cell>-llm-local` | The local open-source language model (Qwen3-4B, CPU). Answers only the gateway. |

**Zone `agent`.** The five agents, one container per agent and wall scope: eight per cell. An agent container is untrusted. Each sits alone on its own network with the three services it talks to, so no agent can reach another agent, a database, a slot or the internet.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `agent-<agent>-<scope>-<cell>` | service x 8 | `ifp/agent-<agent>` | 128 each | in_house | `<cell>-agent-<agent>-<scope>` | One agent for exactly one wall scope. Drives the run step by step at the gateway and calls the query API. Untrusted: reaches only query-api and llm-gateway. |

The eight agent containers of a cell, and the network each one sits on:

| Container | Agent | Wall scope | Surface | Network |
|---|---|---|---|---|
| `agent-research-public-<cell>` | research | `<cell>-public` | MCP | `<cell>-agent-research-public` |
| `agent-research-rl01-<cell>` | research | `<cell>-rl01` | MCP | `<cell>-agent-research-rl01` |
| `agent-risk-m001-<cell>` | risk | `<cell>-m001` | REST | `<cell>-agent-risk-m001` |
| `agent-risk-m002-<cell>` | risk | `<cell>-m002` | REST | `<cell>-agent-risk-m002` |
| `agent-client-m001-<cell>` | client | `<cell>-m001` | REST | `<cell>-agent-client-m001` |
| `agent-client-m002-<cell>` | client | `<cell>-m002` | REST | `<cell>-agent-client-m002` |
| `agent-trading-m001-<cell>` | trading | `<cell>-m001` | REST | `<cell>-agent-trading-m001` |
| `agent-ops-public-<cell>` | ops | `<cell>-public` | MCP | `<cell>-agent-ops-public` |

**Zone `serving`.** Where builds live and are read. A build is one projection of the graph for one agent, one wall scope, one region and one time pair, written into its own schema of `serving-db-<cell>`. Each live build is served by one Ontop slot (Ontop translates SPARQL into SQL). Ontop serves until branch 54; from branch 44 Neo4j slots join, agent by agent (section 9).

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `serving-db-<cell>` | service | `ifp/postgres` | 768 | postgres | `<cell>-serving-db` | Holds the build tables agents read and their vectors: one schema and one reader role per build. |
| `ontop-slot-<nn>-<cell>` | service x 2, the spares only (10 until branch 47, 8 until branch 49, 6 until branch 50, 4 until branch 51, 3 until branch 52, section 9.2) | `ifp/ontop` | 1024 each | ontop | `<cell>-serving`, `<cell>-serving-db` | One translator per live build (SPARQL in, SQL out). The supervisor is the only listener; it admits a request only if the session token matches the slot's assignment. Idle slots run no Java. Ontop, until branch 54. |
| `embedding-<cell>` | service | `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10` | 768 | tei | `<cell>-embed` | Turns text into 384-number vectors with one shared model (bge-small-en-v1.5), so build and search always match. |
| `projection-builder-<cell>` | service | `ifp/projection-builder` | 768 | in_house | `<cell>-record`, `<cell>-serving-db`, `<cell>-serving`, `<cell>-embed`, `<cell>-control` | EP2. Takes build requests from the registry queue one at a time: select (wall scope and region first), weight, analyse, embed, publish to a free slot, test, switch. |
| `first-builds-<cell>` | job | `ifp/first-builds` | 64 | - | `<cell>-control` | Queues the eight standing demo builds through the real builder and waits until each is live or has failed (at most 15 minutes). Writes the outcome to the status volume. Always exits 0. |

The ten slots were `ontop-slot-01-<cell>` ... `ontop-slot-10-<cell>` (Ontop, until branch 54; the pool shrinks as agents switch, section 9.2: since branch 52, `ontop-slot-01` and `-02`, the spares only: every standing build is on a Neo4j slot). Eight served the standing
builds; two are spare, for builds on request and for switching a build without downtime.
Which slot serves which build is not fixed: `projection-builder-<cell>` writes each slot's
assignment file (`tokens.md`, section 6).

**Zone `record`.** The record tables: the append-only source of truth of the cell, and the batch ingestion that fills them (enforcement point EP1).

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `record-db-<cell>` | service | `ifp/postgres` | 512 | postgres | `<cell>-record`, `<cell>-record-steward` | The system of record: append-only bitemporal node and edge tables, series and tick history, the quarantine. |
| `seed-data-<cell>` | job | `ifp/seed-data` | 512 | - | none | Generates this cell's synthetic regional data products (fixed seed) into the landing volume. Skips if already complete. |
| `ingest-batch-<cell>` | job | `ifp/ingest` | 768 | - | `<cell>-record`, `<cell>-control` | EP1. Applies the generated record-table migrations, registers the data products in the catalog, then maps, validates, resolves and appends tagged rows. Rejects go to the quarantine. Safe to run again. |

**Zone `stream`.** The tick path: a Kafka topic, a replay job that publishes synthetic ticks, the ingestion of ticks, and the small database of latest values.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `kafka-<cell>` | service | `apache/kafka:4.4.0` | 512 | kafka | `<cell>-stream` | One message broker for the tick replay (single node). Topic `ifp.<cell>.ticks.v1`. |
| `tick-replay-<cell>` | service | `ifp/tick-replay` | 64 | in_house | `<cell>-stream` | Publishes synthetic ticks in event-time order at a chosen speed. |
| `live-db-<cell>` | service | `ifp/postgres` | 128 | postgres | `<cell>-live-db` | Latest tick values only, in a small database of its own, under row-level security. |
| `tick-ingest-<cell>` | service | `ifp/tick-ingest` | 128 | in_house | `<cell>-stream`, `<cell>-record`, `<cell>-live-db`, `<cell>-control` | EP1 for ticks. Reads ticks, validates, tags (walls, residency, receipt time), appends to tick history and updates the latest-value table; one audit event per window. |

**Zone `steward`.** The steward route: free-form, read-only queries for data stewards and compliance officers over the record tables in place, and the service behind the steward and oversight screens. Nothing here is on an agent network.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `steward-query-<cell>` | service | `ifp/query-api` | 160 | in_house | `<cell>-control`, `<cell>-steward` | The query API image in steward mode: free-form read-only queries for stewards and compliance: Cypher on the steward copies of the Neo4j steward instances from branch 53 (`STEWARD_ENGINE=neo4j`, section 9; SPARQL on the steward Ontop endpoints before). The only caller of the steward instances; not on any agent network. |
| `ontop-steward-<cell>` | service | `ifp/ontop` | 1024 | ontop | `<cell>-steward`, `<cell>-record-steward` | Ontop over views of the record tables, signed in as steward_ro: sees only rows behind no wall. Ontop, until branch 54 (left the default start in branch 53: the cell template no longer holds it). |
| `ontop-steward-allwalls-<cell>` | service | `ifp/ontop` | 1024 | ontop | `<cell>-steward`, `<cell>-record-steward` | Ontop over views of the record tables, signed in as steward_allwalls: sees every row of the cell. The supervisor admits only sessions carrying a valid, unexpired all-walls claim. Ontop, until branch 54 (left the default start in branch 53: the cell template no longer holds it). |
| `oversight-service-<cell>` | service | `ifp/oversight-service` | 128 | in_house | `<cell>-control` | Steward and oversight actions: two-person approvals, all-walls steward sessions, adding or removing a restriction, steward console queries, audit reference look-up, erasure requests. Keeps no data of its own. |

**Zone `systems`.** The way in for other internal systems (dashboards, notebooks, applications): a separate door on the host, a separate query API instance, and one sample system.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `systems-query-<cell>` | service | `ifp/query-api` | 160 | in_house | `<cell>-control`, `<cell>-systems`, `<cell>-serving`, `<cell>-serving-db` | The query API image in systems mode: the door for other registered internal systems. Serves only the 'no wall' scope. |
| `api-door-<cell>` | service | `ifp/api-door` | 64 | caddy_door | `<cell>-systems-door`, `<cell>-systems`, `<cell>-systems-client`, `<cell>-id-systems` | The separate door for other internal systems, on 127.0.0.1. Forwards three path groups and nothing else. Publishes `127.0.0.1:<systems_port>:<systems_port>`. |
| `sample-system-<cell>` | service | `ifp/sample-system` | 64 | in_house | `<cell>-systems-client` | A tiny registered system (sample-dashboard). Every 60 seconds it signs in with its client credentials, obtains a system session and calls its two operations through the door. |

**Zone `audit`.** The tamper-evident audit trail: one writer, its database, and the keeper of the anchor file.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `audit-db-<cell>` | service | `ifp/postgres` | 192 | postgres | `<cell>-audit` | The audit trail: hash-chained events, encrypted payloads, per-person keys. |
| `audit-anchor-<cell>` | service | `ifp/audit-anchor` | 64 | in_house | `<cell>-anchor` | Keeps the latest chain hashes outside the audit service's reach: accepts one anchor line at a time from audit-service and appends it to its own volume. Never rewrites. |
| `audit-service-<cell>` | service | `ifp/audit-service` | 160 | in_house | `<cell>-control`, `<cell>-audit`, `<cell>-anchor` | The single writer of the audit trail: chains events by keyed hash, stores prompts and answers encrypted per person, hands each anchor to audit-anchor, serves receipts and (to their owner) stored answers. |

**Zone `xregion`.** The cell's side of cross-region totals: a fourth instance of the query API image that answers only the broker, and only with totals over groups of a minimum size.

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `xregion-query-<cell>` | service | `ifp/query-api` | 160 | in_house | `<cell>-xr`, `<cell>-control`, `<cell>-serving`, `<cell>-serving-db` | The query API image in xregion mode: answers the cross-region broker with aggregate-only envelopes (totals over groups of a minimum size). |

### 2.3 Services that start only with a profile

A profile is a Compose switch: `docker compose --profile <name> up`. The default start uses none.
The profiles of today are `test`, `dev` and `hostile` (section 8; `hostile` since branch 37). From
branch 46 until branch 53 a fourth, `steward-neo4j`, held the Neo4j steward instances and their
loaders (section 9); from branch 53 they are in the default start. Cross-region totals are part of the default start.

| Service | Part | Profile | Kind | Image | Memory (MiB) | Networks | What it does |
|---|---|---|---|---|---|---|---|
| `web-dev` | global | `dev` | service | `ifp/web-dev` | 1024 | `edge-dev` | React development server with live reload (developers only). |
| `e2e` | global | `test` | job | `ifp/e2e` | 2048 | shares the network of `edge` | Browser tests through the real front door. Shares the network namespace of edge, so it uses the same addresses as a person: http://localhost:8080, :8081, :8082. |
| `fake-anthropic-<cell>` | cell | `test` | service | `ifp/fake-anthropic` | 96 | `<cell>-egress` | Stands in for the hosted model API so the real hosted code path is tested without a key. Reachable as host name fake-anthropic on this cell's egress network. |
| `agent-hostile-<cell>` | cell | `hostile` | service | `ifp/agent-hostile` | 128 | `<cell>-agent-client-m001` | A deliberately hostile agent image. It takes the place of `agent-client-m001-<cell>` (stop that one first), holds that agent's key, and tries to carry facts between sessions, send free text to the model and reach forbidden addresses. |
| `wall-tests-<cell>` | cell | `test` | job | `ifp/wall-tests` | 256 | `<cell>-control`, `<cell>-front` | Barrier tests. Acts as an unregistered caller (identity wall-tests, which no service accepts) on the control and front networks and expects a refusal on every forbidden path. |
| `contract-tests-<cell>` | cell | `test` | job | `ifp/contract-tests` | 512 | shares the network of `api-door-<cell>` | Generated requests against the systems door's OpenAPI documents. Shares the network namespace of `api-door-<cell>`, so it uses `http://localhost:<systems_port>` like an outside system. |

## 3. Networks

Networks are the first barrier: a container can open a connection only to a container that
shares a network with it. Rules:

- Every network is *internal* (Docker gives it no route out to the host's network or the
  internet) unless the table says **no**. Four kinds are not internal: `public` and
  `<cell>-systems-door` (so that a door can publish its host port), `fetch-egress` (the model
  download) and `<cell>-egress` (the hosted model).
- Every network has a fixed subnet `<prefix>.<index>.0/24`, so that two runs give the same
  addresses and the ranges never collide: prefix `10.77` for global networks, `10.78` for the EU
  cell, `10.79` for the US cell.
- A network lists every member. A container that is not listed must not be attached; a test
  compares the rendered Compose files with these tables.
- Sharing a network is necessary, not sufficient: the called service still checks the caller's
  service assertion against its own allow-list (section 6).

### 3.1 Global networks

| Network | Subnet | Internal | Members | Purpose |
|---|---|---|---|---|
| `public` | `10.77.1.0/24` | **no** | `edge` | Lets edge publish its three host ports on 127.0.0.1. Nothing else joins it. |
| `id-front` | `10.77.2.0/24` | yes | `edge`, `keycloak` | Sign-in pages from the front door to Keycloak. |
| `id-db` | `10.77.3.0/24` | yes | `keycloak`, `identity-db` | Only Keycloak reaches its database. |
| `edge-dev` | `10.77.4.0/24` | yes | `edge`, `web-dev` | Development pages (profile dev). |
| `fetch-egress` | `10.77.5.0/24` | **no** | `model-fetch` | The model download. No standing container is a member. |
| `welcome` | `10.77.6.0/24` | yes | `edge`, `welcome` | Lets the welcome job poll the doors through edge. |

### 3.2 Cell networks

`<prefix>` is `10.78` in the EU cell and `10.79` in the US cell.

| Network | Subnet | Internal | Members | Purpose |
|---|---|---|---|---|
| `<cell>-edge` | `<prefix>.1.0/24` | yes | `edge`, `portal-<cell>` | The browser side reaches the portal and nothing else. |
| `<cell>-id-portal` | `<prefix>.2.0/24` | yes | `keycloak`, `portal-<cell>` | The portal's token traffic with Keycloak. |
| `<cell>-id-session` | `<prefix>.3.0/24` | yes | `keycloak`, `session-service-<cell>` | The session service fetches Keycloak's public keys. The portal is not a member. |
| `<cell>-id-systems` | `<prefix>.4.0/24` | yes | `keycloak`, `api-door-<cell>` | Registered systems get their Keycloak token through the systems door. |
| `<cell>-portal-db` | `<prefix>.5.0/24` | yes | `portal-<cell>`, `portal-migrate-<cell>`, `portal-db-<cell>` | The portal's own data. |
| `<cell>-front` | `<prefix>.6.0/24` | yes | `portal-<cell>`, `ask-service-<cell>`, `wall-tests-<cell>` | The only platform address the portal can reach. |
| `<cell>-control` | `<prefix>.7.0/24` | yes | `ask-service-<cell>`, `session-service-<cell>`, `opa-<cell>`, `registry-api-<cell>`, `catalog-api-<cell>`, `query-api-<cell>`, `steward-query-<cell>`, `systems-query-<cell>`, `xregion-query-<cell>`, `llm-gateway-<cell>`, `oversight-service-<cell>`, `audit-service-<cell>`, `projection-builder-<cell>`, `ingest-batch-<cell>`, `tick-ingest-<cell>`, `first-builds-<cell>`, `wall-tests-<cell>` | Platform services talking to each other. Agents and the portal are not members. Who may call whom on it is fixed by allowed_calls and enforced by each callee. |
| `<cell>-platform-db` | `<prefix>.8.0/24` | yes | `platform-db-<cell>`, `registry-api-<cell>`, `catalog-api-<cell>`, `session-service-<cell>`, `ask-service-<cell>` | Bookkeeping data; each service reaches only its own database. |
| `<cell>-embed` | `<prefix>.9.0/24` | yes | `embedding-<cell>`, `query-api-<cell>`, `ask-service-<cell>`, `projection-builder-<cell>` | The shared embedding model. |
| `<cell>-serving` | `<prefix>.10.0/24` | yes | `query-api-<cell>`, `systems-query-<cell>`, `xregion-query-<cell>`, `projection-builder-<cell>`, `ontop-slot-<nn>-<cell> (2)`, `neo4j-slot-<nn>-<cell> (10)` | SPARQL to the slots (Ontop, until branch 54; the Neo4j slots join from branch 44, section 9.3). Each slot's supervisor still checks the caller and the session. |
| `<cell>-serving-db` | `<prefix>.11.0/24` | yes | `serving-db-<cell>`, `query-api-<cell>`, `systems-query-<cell>`, `xregion-query-<cell>`, `projection-builder-<cell>`, `ontop-slot-<nn>-<cell> (2)` | Build tables. The Ontop slots are members until branch 54; Neo4j slots never join it. |
| `<cell>-record` | `<prefix>.12.0/24` | yes | `record-db-<cell>`, `projection-builder-<cell>`, `ingest-batch-<cell>`, `tick-ingest-<cell>` | The record tables. The query API instances and the slots are not members. |
| `<cell>-record-steward` | `<prefix>.13.0/24` | yes | `record-db-<cell>`, `steward-loader-ro-<cell>`, `steward-loader-allwalls-<cell>` | The two steward loaders read the steward views (from branch 53; before, the steward Ontop endpoints read the record tables in place, section 9.3). |
| `<cell>-steward` | `<prefix>.14.0/24` | yes | `steward-query-<cell>`, `neo4j-steward-a-<cell>`, `neo4j-steward-b-<cell>`, `neo4j-steward-allwalls-a-<cell>`, `neo4j-steward-allwalls-b-<cell>` | The steward route. steward-query is the only caller. The Ontop members left in branch 53, when the four Neo4j steward instances joined the default start. |
| `<cell>-audit` | `<prefix>.15.0/24` | yes | `audit-service-<cell>`, `audit-db-<cell>` | Only the single writer touches audit storage. |
| `<cell>-anchor` | `<prefix>.16.0/24` | yes | `audit-service-<cell>`, `audit-anchor-<cell>` | Anchor lines from the audit service to the anchor keeper. |
| `<cell>-stream` | `<prefix>.17.0/24` | yes | `kafka-<cell>`, `tick-replay-<cell>`, `tick-ingest-<cell>` | The tick path. |
| `<cell>-live-db` | `<prefix>.18.0/24` | yes | `live-db-<cell>`, `tick-ingest-<cell>`, `query-api-<cell>` | Latest tick values. tick-ingest is not on the serving networks. |
| `<cell>-llm-local` | `<prefix>.19.0/24` | yes | `llm-gateway-<cell>`, `local-llm-<cell>` | The local model answers only the gateway. |
| `<cell>-llm-out` | `<prefix>.20.0/24` | yes | `llm-gateway-<cell>`, `llm-egress-<cell>` | The gateway's only way towards the internet. |
| `<cell>-egress` | `<prefix>.21.0/24` | **no** | `llm-egress-<cell>`, `fake-anthropic-<cell>` | The one route out of the cell, behind the allow-list of llm-egress. |
| `<cell>-systems` | `<prefix>.22.0/24` | yes | `api-door-<cell>`, `session-service-<cell>`, `systems-query-<cell>` | What the systems door may reach inside the cell. |
| `<cell>-systems-client` | `<prefix>.23.0/24` | yes | `sample-system-<cell>`, `api-door-<cell>` | The sample system reaches the door and nothing else. |
| `<cell>-systems-door` | `<prefix>.24.0/24` | **no** | `api-door-<cell>` | Lets the systems door publish its host port on 127.0.0.1. |
| `<cell>-xr` | `<prefix>.25.0/24` | yes | `xregion-broker`, `ask-service-<cell>`, `query-api-<cell>`, `session-service-<cell>`, `xregion-query-<cell>` | The one path between cells, aggregate-only. |

The eight agent networks, `<cell>-agent-<agent>-<scope>` (subnets `<prefix>.31.0/24` to `<prefix>.38.0/24`, in the
order of the agent table in 2.2), are all internal. Each has four members: its one agent
container, `ask-service-<cell>`, `query-api-<cell>` and `llm-gateway-<cell>`. In profile `test`,
`agent-hostile-<cell>` joins `<cell>-agent-client-m001`.

## 4. Volumes

A volume is a named Docker volume. Rules:

- Each volume has exactly one writer. Every other mount is read-only.
- A database volume is mounted by its database server only.
- A shared volume is mounted by sub-path wherever a reader needs only part of it: a service sees
  its own private keys and not another service's; a slot sees its own assignment file and not
  another slot's.
- The `volumes-init` jobs run first, as root, and do one thing: create the folders of the shared
  volumes and hand them to user `10001`. No other container runs as root.
- `docker compose down` keeps the volumes. `docker compose down -v` removes them; the next start
  begins from nothing.

### 4.1 Global volumes

| Volume | Only writer | Readers (read-only) | Holds |
|---|---|---|---|
| `identity-db-data` | `identity-db` | - | Keycloak's database files |
| `models` | `model-fetch` | local-llm-eu, local-llm-us, embedding-eu, embedding-us | llm/Qwen3-4B-Q4_K_M.gguf, embedding/bge-small-en-v1.5/, checksums.json, .complete |
| `global-ref` | `ref-publish` | ingest-batch-eu, ingest-batch-us | the synthetic GLOBAL data products as landing files |

### 4.2 Cell volumes

| Volume | Only writer | Readers (read-only) | Holds |
|---|---|---|---|
| `<cell>-portal-db-data` | `portal-db-<cell>` | - | portal database files |
| `<cell>-platform-db-data` | `platform-db-<cell>` | - | registry, catalog, session, ask databases |
| `<cell>-serving-db-data` | `serving-db-<cell>` | - | build schemas and vectors |
| `<cell>-record-db-data` | `record-db-<cell>` | - | record tables, series and tick history, quarantine |
| `<cell>-live-db-data` | `live-db-<cell>` | - | latest tick values |
| `<cell>-audit-db-data` | `audit-db-<cell>` | - | the audit trail |
| `<cell>-kafka-data` | `kafka-<cell>` | - | the tick topic log |
| `<cell>-keys` | `keys-init-<cell>` | every in-house service of the cell, by sub-path, xregion-broker | `private/<identity>/` and public/ (layout in tokens.md, section 1.4) |
| `<cell>-slots` | `projection-builder-<cell>` | `ontop-slot-<nn>-<cell>` (until branch 54), each its own sub-path `slot-<nn>`; from branch 44 also `neo4j-slot-<nn>-<cell>`, sub-path `neo4j-slot-<nn>` (section 9.4) | `slot-<nn>/assignment.json` (tokens.md, section 6); for a Neo4j slot `neo4j-slot-<nn>/assignment.json` and `neo4j-slot-<nn>/export/` |
| `<cell>-build-creds` | `projection-builder-<cell>` | `query-api-<cell>`, `systems-query-<cell>`, `xregion-query-<cell>` | `<build_id>.json` per live build (tokens.md, section 6) |
| `<cell>-landing` | `seed-data-<cell>` | `ingest-batch-<cell>` | this cell's synthetic regional data products as landing files |
| `<cell>-audit-anchor` | `audit-anchor-<cell>` | - | anchor.log, one line per anchored chain hash |
| `<cell>-status` | `first-builds-<cell>` | welcome | first-builds.json: agent, scope, state per standing build; no business content |

## 5. Start-up order

Compose starts a service when everything it waits for has reached the stated condition:

| Condition here | Compose condition | Meaning |
|---|---|---|
| started | `service_started` | the container exists and runs |
| healthy | `service_healthy` | its health check passes |
| completed | `service_completed_successfully` | the job has exited with code 0 |

The tables below are the complete list of `depends_on` edges. An edge that is not listed does not
exist.

### 5.1 Every `depends_on` edge of the default start

| Service | Waits for |
|---|---|
| `preflight` | nothing |
| `python-base` | nothing |
| `agent-runtime` | nothing |
| `volumes-init` | nothing |
| `model-fetch` | `volumes-init` (completed) |
| `ref-publish` | `volumes-init` (completed) |
| `identity-db` | nothing |
| `keycloak` | `identity-db` (healthy) |
| `edge` | nothing |
| `welcome` | `preflight` (completed), `volumes-init` (completed), `model-fetch` (completed), `ref-publish` (completed), `edge` (healthy), `volumes-init-<cell>` (completed), `keys-init-<cell>` (completed), `seed-data-<cell>` (completed), `ingest-batch-<cell>` (completed), `portal-migrate-<cell>` (completed), `first-builds-<cell>` (completed), `api-door-<cell>` (healthy), `xregion-broker` (healthy), `xregion-query-<cell>` (healthy) |
| `xregion-broker` | `keys-init-<cell>` (completed) |
| `volumes-init-<cell>` | nothing |
| `keys-init-<cell>` | `volumes-init-<cell>` (completed) |
| `portal-db-<cell>` | nothing |
| `portal-migrate-<cell>` | `portal-db-<cell>` (healthy) |
| `portal-<cell>` | `portal-db-<cell>` (healthy), `portal-migrate-<cell>` (completed), `keys-init-<cell>` (completed) |
| `platform-db-<cell>` | nothing |
| `opa-<cell>` | nothing |
| `session-service-<cell>` | `keys-init-<cell>` (completed), `platform-db-<cell>` (healthy) |
| `registry-api-<cell>` | `keys-init-<cell>` (completed), `platform-db-<cell>` (healthy) |
| `catalog-api-<cell>` | `keys-init-<cell>` (completed), `platform-db-<cell>` (healthy) |
| `ask-service-<cell>` | `keys-init-<cell>` (completed), `platform-db-<cell>` (healthy) |
| `query-api-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed) |
| `llm-gateway-<cell>` | `keys-init-<cell>` (completed) |
| `llm-egress-<cell>` | nothing |
| `local-llm-<cell>` | `model-fetch` (completed) |
| `agent-<agent>-<scope>-<cell>` | `keys-init-<cell>` (completed) |
| `serving-db-<cell>` | nothing |
| `ontop-slot-<nn>-<cell>` (until branch 54) | `volumes-init-<cell>` (completed), `keys-init-<cell>` (completed) |
| `embedding-<cell>` | `model-fetch` (completed) |
| `projection-builder-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed), `record-db-<cell>` (healthy), `serving-db-<cell>` (healthy) |
| `first-builds-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed), `ingest-batch-<cell>` (completed), `registry-api-<cell>` (healthy), `projection-builder-<cell>` (healthy), `embedding-<cell>` (healthy), `opa-<cell>` (healthy), `catalog-api-<cell>` (healthy), `audit-service-<cell>` (healthy), `session-service-<cell>` (healthy) |
| `record-db-<cell>` | nothing |
| `seed-data-<cell>` | `volumes-init-<cell>` (completed) |
| `ingest-batch-<cell>` | `keys-init-<cell>` (completed), `record-db-<cell>` (healthy), `seed-data-<cell>` (completed), `ref-publish` (completed), `catalog-api-<cell>` (healthy), `audit-service-<cell>` (healthy) |
| `kafka-<cell>` | nothing |
| `tick-replay-<cell>` | `kafka-<cell>` (healthy) |
| `live-db-<cell>` | nothing |
| `tick-ingest-<cell>` | `keys-init-<cell>` (completed), `kafka-<cell>` (healthy), `record-db-<cell>` (healthy), `live-db-<cell>` (healthy), `ingest-batch-<cell>` (completed), `audit-service-<cell>` (healthy) |
| `steward-query-<cell>` | `keys-init-<cell>` (completed) |
| `ontop-steward-<cell>` (until branch 54) | `keys-init-<cell>` (completed), `record-db-<cell>` (healthy), `ingest-batch-<cell>` (completed) |
| `ontop-steward-allwalls-<cell>` (until branch 54) | `keys-init-<cell>` (completed), `record-db-<cell>` (healthy), `ingest-batch-<cell>` (completed) |
| `oversight-service-<cell>` | `keys-init-<cell>` (completed) |
| `systems-query-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed) |
| `api-door-<cell>` | nothing |
| `sample-system-<cell>` | `keys-init-<cell>` (completed), `api-door-<cell>` (healthy) |
| `audit-db-<cell>` | nothing |
| `audit-anchor-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed) |
| `audit-service-<cell>` | `keys-init-<cell>` (completed), `audit-db-<cell>` (healthy), `audit-anchor-<cell>` (healthy) |
| `xregion-query-<cell>` | `keys-init-<cell>` (completed), `volumes-init-<cell>` (completed) |

`welcome` waits for the listed cell services of BOTH cells. For a service written with a
placeholder (`agent-...`, `ontop-slot-<nn>-...`, the latter until branch 54) every instance has the same edges.

### 5.2 Edges of the profile services

| Service | Waits for |
|---|---|
| `web-dev` | nothing |
| `e2e` | `edge` (healthy) |
| `fake-anthropic-<cell>` | nothing |
| `agent-hostile-<cell>` | `keys-init-<cell>` (completed) |
| `wall-tests-<cell>` | `keys-init-<cell>` (completed) |
| `contract-tests-<cell>` | `api-door-<cell>` (healthy), `keys-init-<cell>` (completed) |

### 5.3 The same order as waves

A service is in wave N when everything it waits for is in an earlier wave. Services of one wave
start side by side.

| Wave | Services |
|---|---|
| 1 | `preflight`, `python-base`, `agent-runtime`, `volumes-init`, `identity-db`, `edge`, `volumes-init-<cell>`, `portal-db-<cell>`, `platform-db-<cell>`, `opa-<cell>`, `llm-egress-<cell>`, `serving-db-<cell>`, `record-db-<cell>`, `kafka-<cell>`, `live-db-<cell>`, `api-door-<cell>`, `audit-db-<cell>` |
| 2 | `model-fetch`, `ref-publish`, `keycloak`, `keys-init-<cell>`, `portal-migrate-<cell>`, `seed-data-<cell>`, `tick-replay-<cell>` |
| 3 | `xregion-broker`, `portal-<cell>`, `session-service-<cell>`, `registry-api-<cell>`, `catalog-api-<cell>`, `ask-service-<cell>`, `query-api-<cell>`, `llm-gateway-<cell>`, `local-llm-<cell>`, `agent-<agent>-<scope>-<cell>`, `ontop-slot-<nn>-<cell>` (until branch 54), `embedding-<cell>`, `projection-builder-<cell>`, `steward-query-<cell>`, `oversight-service-<cell>`, `systems-query-<cell>`, `sample-system-<cell>`, `audit-anchor-<cell>`, `xregion-query-<cell>` |
| 4 | `audit-service-<cell>` |
| 5 | `ingest-batch-<cell>` |
| 6 | `first-builds-<cell>`, `tick-ingest-<cell>`, `ontop-steward-<cell>`, `ontop-steward-allwalls-<cell>` (the two Ontop steward endpoints until branch 54) |
| 7 | `welcome` |

### 5.4 What the edges do not cover

The edges are kept few on purpose: a long chain of "healthy" conditions makes one slow container
block the whole start. The rest is each service's own duty:

1. **A service must not fail because something it calls is not up yet.** It finishes its own
   start-up, answers `/healthz` with 200, and answers `/readyz` with 503 until what it needs
   responds. Outbound calls made during start-up are retried: first after 1 second, doubling up
   to 10 seconds, without limit.
2. **Nobody waits for Keycloak.** Keycloak is the slowest container to start. `portal-<cell>` and
   `session-service-<cell>` fetch its public keys at the first request that needs them, and
   retry. `ask-service-<cell>` and `oversight-service-<cell>` share no network with Keycloak:
   they get the same keys from `session-service-<cell>` (`GET /v1/keycloak/jwks`).
3. **Nobody waits for `edge` or `api-door-<cell>` except the last jobs.** The doors resolve the
   services behind them at request time and answer 502 until those are up.
4. **Each service that owns a database applies its own migrations at start**, as that database's
   owner role, before it answers `/healthz` with 200 (`data-model.md`, section 1). There is no
   shared "create all schemas" job. `ingest-batch-<cell>` applies the record-table migrations;
   that is why the steward endpoints and `tick-ingest-<cell>` wait for it.
5. **A slot starts empty.** `ontop-slot-<nn>-<cell>` (until branch 54) is healthy as soon as its supervisor
   listens; it starts Ontop when `projection-builder-<cell>` writes its assignment file (Ontop,
   until branch 54; a Neo4j slot behaves the same way, section 9.5).
6. **`first-builds-<cell>` always exits 0.** It queues each of the eight standing builds that
   is missing or older than 84 hours, waits at most 15 minutes, and writes what happened to
   `<cell>-status`. A build that failed is reported in the welcome banner; it does not stop the
   start. While the stack runs, `projection-builder-<cell>` keeps the standing builds fresh by
   itself (`api/projection-builder.md`, section 14).
7. **`welcome` is the last container.** It waits for every job of both cells and for the three
   cross-region services, then polls the
   doors itself (`http://edge:8080/api/readyz`, `http://edge:8081/api/readyz`, and the sign-in
   address) for at most 20 minutes, then prints the banner (`demo-world.md`, section 9).
8. **A second `docker compose up` changes nothing.** Every job checks whether its work is
   already done and skips it.
9. **A database is "healthy" only when it accepts network connections.** The PostgreSQL check
   connects over TCP (`pg_isready -h 127.0.0.1`), because the image's first-start scripts run
   against a temporary server that listens on the local socket only. Even so, every service and
   every job retries its first database connection for at least 60 seconds
   (`portal-migrate-<cell>` included).
10. **`python-base` and `agent-runtime` are jobs without work.** They exist so that Compose
   builds the two base images first (section 1, "How the base images are built first").

### 5.5 Health checks: probes and timing

**Timing.** While a container starts, its check runs every 2 seconds (`start_interval`) and a
failure does not count. That lasts until the first success, at most for the start period: 120
seconds, 300 for the slow starters below. From then on the check runs every 30 seconds, with a
time limit of 5 seconds, and a container is marked unhealthy after 4 failures in a row (two
minutes). All of this needs Docker Engine 25 or newer.

How Docker does it was measured (Engine 29): `start_interval` is used only inside the start
period and only until the first success; a container that becomes ready after its start period
is noticed at the next regular check, up to 30 seconds late. So the start period is long, which
costs nothing, and the interval is long, which saves processor time.

| Health check | Start period | Why |
|---|---|---|
| `keycloak` | 300 s | imports the realm at the first start |
| `llama` | 300 s | loads a model file of several gigabytes |
| `kafka` | 300 s | a Java program that starts while a hundred other containers start (kept as it was; not measured again) |
| `ontop` | 300 s | twelve supervisors start side by side in each cell (Ontop, until branch 54) |
| `tei` | 300 s | loads the embedding model |
| all others | 120 s | |

**Probes.** A probe runs in every standing container for as long as the stack runs, so it must
cost next to nothing, and it must be able to fail. No probe starts a Python or a Java program.

| Health check | Used by | Probe |
|---|---|---|
| `in_house` | every image built from `ifp/python-base` | `bash`: open `127.0.0.1:8000`, send `GET /healthz`, want ` 200 ` in the first line |
| `ontop` | slots and steward endpoints | the same against `/readyz` (`api/ontop-supervisor.md`, section 7). Ontop, until branch 54 |
| `keycloak` | `keycloak` | the same against port 9000, `/health/ready` |
| `tei` | `embedding-<cell>` | the same against `/health` |
| `kafka` | `kafka-<cell>` | `bash`: send a Kafka ApiVersions request (14 bytes) to port 9092 and want the same correlation id back |
| `postgres` | every database | `pg_isready` over TCP |
| `opa` | `opa-<cell>` | `opa eval --fail` with a query in two steps (request, then comparison), so that a dead OPA gives exit code 1 |
| `caddy_edge`, `caddy_door` | the doors | `wget --spider` on the door's own `/healthz` |
| `llama` | `local-llm-<cell>` | `curl -fsS` on `/health` |

The bash probes call `bash` by name and use only built-ins (`/dev/tcp`, `read`, `case`; the
Kafka probe also `head`, `tail`, `od`, `tr`), because `/bin/sh` may be a shell without
`/dev/tcp`. `bash` is in `python:3.13-slim`, in `ontop/ontop` (until branch 54), in the Keycloak image, in the
embedding image and in `apache/kafka`.

Measured cost of one probe (processor time of the whole `docker exec`, inside a container):
bash 0.12 s, which is the cost of `docker exec` alone (0.11 s); the Python one-liner the
contract had before 0.76 s; Kafka's own command-line tool 7.3 s measured with the container's
own checks running, about 4.6 s net (estimate), inside the broker's memory limit, which it
filled. A skeleton test starts the stack and fails unless every standing container reaches
`healthy` (`tests/skeleton`, case "all healthy").

### 5.6 Hardening

In-house containers get `conventions.in_house_defaults` of `topology.yaml`. Every other image
gets what its entry under `images` says (`hardening`). Each line below was tried twice: in
throw-away containers with new volumes (a first start and a second start), and on the whole
stack (a start on kept volumes, all 102 standing containers healthy). The last column says
what was not done and why.

| Image | User | Read-only root | Memory file systems | Capabilities | No new privileges | Not done, and why |
|---|---|---|---|---|---|---|
| in-house (`ifp/python-base` and what starts from it, `ifp/ontop` until branch 54) | 10001 | yes | `/tmp` | none | yes | |
| `ifp/volumes-init` | root | yes | `/tmp` | CHOWN, DAC_OVERRIDE, FOWNER | yes | runs as root: it creates folders in new volumes and gives them to uid 10001 |
| `ifp/edge`, `ifp/api-door` | 10001 (set in the image) | yes | `/tmp` (Caddy's data and config folders are under it) | none | yes | no init process: Caddy is process 1 and handles signals itself |
| `ifp/postgres` | starts as root, changes to `postgres` | yes | `/tmp`, `/var/run/postgresql` | CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID | yes | the image's start script needs these five to hand the data folder to `postgres` and to change user; with fewer, the first or the second start fails |
| `ifp/keycloak` | 1000 (the image's) | yes | `/tmp`, `/opt/keycloak/data/transaction-logs` | none | yes | |
| `ifp/opa` | 1000 (set in the image) | yes | none needed | none | yes | |
| `apache/kafka` | 1000 (the image's) | **no** | `/etc/kafka/secrets`, `/mnt/shared/config` (two volume paths the image declares; both stay empty) | none | yes | no read-only root: at every start the image writes its configuration into `/opt/kafka/config`, and Kafka writes its own log files into `/opt/kafka/logs`; on a memory file system those logs would grow inside the 512 MiB limit |
| `ghcr.io/ggml-org/llama.cpp` | 10001 (the image's is root) | yes | `/tmp` | none | yes | |
| `ghcr.io/huggingface/text-embeddings-inference` | 10001 (the image's is root) | yes | `/tmp` | none | yes | |
| `ifp/web-dev` (profile `dev`) | the image's | no | - | default | no | a developer tool; not tried |

Every container, hardened or not: a memory limit, log rotation, no host port except the doors,
named volumes only, no Docker socket.

**Named volumes only, also where an image declares a volume itself.** An image can name volume
paths of its own (`docker image inspect`, `Config.Volumes`). For every such path that a
container does not cover, Docker makes a volume without a name at every start, and
`docker compose down` leaves it behind. Three images of the platform declare paths; they are
written in `topology.yaml` as `declared_volumes` of the image entry:

| Image | Declared path | Covered by |
|---|---|---|
| `apache/kafka:4.4.0` | `/var/lib/kafka/data` | the named volume `<cell>-kafka-data` |
| `apache/kafka:4.4.0` | `/etc/kafka/secrets`, `/mnt/shared/config` | a memory file system each (not used by this platform; they stay empty) |
| `ifp/postgres` (from `pgvector/pgvector`) | `/var/lib/postgresql` | the data volume of each database |
| `ifp/ontop` (from `ontop/ontop`; until branch 54) | `/tmp` | the memory file system of the in-house defaults |

No other image named in `topology.yaml` declares a volume (looked up with `docker image
inspect` for each; `node:26-alpine` of profile `dev` included). The renderer stops when a
declared path is not covered, a Compose test checks the same, and the skeleton check
"all healthy" fails when a running container uses a volume without a name. Measured: a broker
container made without the two memory file systems gets two volumes without a name, so every
start of the stack left four behind; with them a broker starts, answers the probe at a first
and a second start, creates a topic, and no volume without a name appears.

## 6. Allowed calls

This is the complete list. A call that is not in it is forbidden, and tests try the forbidden
ones. Each row is enforced twice:

- by the network: caller and callee share the named network, and no other;
- by the callee: it checks the caller's credential. For an in-house callee this is the service
  assertion, whose issuer must be on the callee's allow-list for that path. The allow-list of
  each service is in that service's own contract file and must contain exactly the callers
  listed here.

Names are written without the cell suffix: `query-api` means `query-api-<cell>`, and the network
`control` means `<cell>-control`. A call never crosses cells, except rows that name
`xregion-broker`. `agent-*` means each of the eight agent containers, each on its own network.
`ontop-slot-*` means each of the ten Ontop slots (until branch 54); `neo4j-slot-*` each Neo4j slot (section 9).

Credentials (all defined in `tokens.md`):

| Written here | Means | Carried in |
|---|---|---|
| assertion | a service assertion: a short signed statement "I am service X, calling this path" | header `X-IFP-Assertion` |
| keycloak | the Keycloak token of the signed-in person or of the registered system | `Authorization: Bearer` |
| session | a session token issued by `session-service` | `Authorization: Bearer` |
| approval | an approval token: proof that a second person approved the action | header `X-IFP-Approval` |
| cookie | the portal's browser cookie `ifp_<cell>_session` | `Cookie` |
| client-secret | a Keycloak client secret | the token request |
| api-key | the hosted model's API key | header `x-api-key` of the forwarded request |
| db:`<role>` | a database role and its password | the database connection |
| none | nothing; the network alone limits who can call | - |

"assertion; +session where the path needs it" (and the same with `keycloak` or `approval`) means:
every call of the row carries the assertion, and only some paths also need the second
credential. The callee's contract names the credential of each path.

| # | Caller | Callee | Network | Credential | Purpose |
|---|---|---|---|---|---|
| 1 | browser (host) | `edge` | host 127.0.0.1:8080/8081/8082 | cookie | pages, /api/, sign-in |
| 2 | `edge` | `portal` | `edge` | none (passes the cookie through) | /api/ |
| 3 | `edge` | `keycloak` | `id-front` | none | the realm's sign-in paths only |
| 4 | `edge` | `web-dev` | `edge-dev` | none | pages, profile dev |
| 5 | `welcome` | `edge` | `welcome` | none | poll readiness before printing the banner |
| 6 | other internal system (host) | `api-door` | host 127.0.0.1:8090/8091 | as the forwarded call requires | token, system session, its operations |
| 7 | `sample-system` | `api-door` | `systems-client` | as the forwarded call requires | token, system session, its two operations |
| 8 | `api-door` | `keycloak` | `id-systems` | none (forwards client-secret) | client-credentials token endpoint only |
| 9 | `api-door` | `session-service` | `systems` | none (forwards assertion+keycloak) | POST /v1/system-sessions only |
| 10 | `api-door` | `systems-query` | `systems` | none (forwards assertion+session) | the calling system's own operations |
| 11 | `portal` | `keycloak` | `id-portal` | client-secret | code-for-token swap, refresh, token exchange, public keys, sign-out |
| 12 | `portal` | `portal-db` | `portal-db` | db:portal_app | its own data |
| 13 | `portal-migrate` | `portal-db` | `portal-db` | db:portal_owner | create or upgrade tables |
| 14 | `portal` | `ask-service` | `front` | assertion+keycloak | everything a person does |
| 15 | `ask-service` | `session-service` | `control` | assertion; +keycloak where the path needs it | Keycloak's public keys (GET /v1/keycloak/jwks); working contexts; open and close sessions |
| 16 | `ask-service` | `registry-api` | `control` | assertion | live builds of a context; resolve the build of a time pair; follow a build request |
| 17 | `ask-service` | `embedding` | `embed` | none | routing similarity |
| 18 | `ask-service` | `llm-gateway` | `control` | assertion; +session where the path needs it | route preview (assertion only); open the run (question + platform-built history); fetch the answer of record; close a run |
| 19 | `ask-service` | `agent-*` | `agent-<agent>-<scope>` | assertion+session | start, watch, cancel a run |
| 20 | `ask-service` | `query-api` | `control` | assertion+session | request a build for an earlier date (request_build); which stored facts are restricted today (restriction_check) |
| 21 | `ask-service` | `audit-service` | `control` | assertion; +session where the path needs it | question received, answer filed, receipt, stored answers for reopening and history; feedback, release loaded, refused calls (assertion only) |
| 22 | `ask-service` | `oversight-service` | `control` | assertion+keycloak | passes steward and oversight requests on, unchanged |
| 23 | `ask-service` | `platform-db` | `platform-db` | db:ask_owner (migrations), db:ask_app | turn and conversation index |
| 24 | `ask-service` | `xregion-broker` | `xr` | assertion; +keycloak (the person's token for the other cell) to open a leg | open and close the other cell's leg of a cross-region question |
| 25 | `session-service` | `keycloak` | `id-session` | none | fetch the public keys that verify Keycloak tokens |
| 26 | `session-service` | `opa` | `control` | assertion | scope within entitlements; role may use agent for purpose in region |
| 27 | `session-service` | `audit-service` | `control` | assertion | session opened, closed, refused; approval events |
| 28 | `session-service` | `platform-db` | `platform-db` | db:session_owner (migrations), db:session_app | sessions, approvals |
| 29 | `agent-*` | `query-api` | `agent-<agent>-<scope>` | assertion+session | approved operations (REST or MCP) |
| 30 | `agent-*` | `llm-gateway` | `agent-<agent>-<scope>` | assertion+session | next step of the run; hand back signed envelopes |
| 31 | `query-api` | `session-service` | `control` | assertion | is this session still open? |
| 32 | `query-api` | `opa` | `control` | assertion | decide the request |
| 33 | `query-api` | `registry-api` | `control` | assertion | live build, slot, restrictions, build requests |
| 34 | `query-api` | `catalog-api` | `control` | assertion+session | catalog look-ups |
| 35 | `query-api` | `audit-service` | `control` | assertion; +session where the path needs it | query opened (with session) and closed (assertion only); build requested by a person |
| 36 | `query-api` | `ontop-slot-*` | `serving` | assertion+session | filled-in SPARQL template. Ontop, until branch 54 (row 103 for Neo4j) |
| 37 | `query-api` | `serving-db` | `serving-db` | `db:r_<build>` (the build's own reader) | identity probe, vector search, series slice |
| 38 | `query-api` | `embedding` | `embed` | none | embed the search text |
| 39 | `query-api` | `live-db` | `live-db` | db:live_reader under row-level security | latest tick values |
| 40 | `query-api` | `xregion-broker` | `xr` | assertion; +session to ask for a total | one total from the other cell; the other cell's public envelope key (assertion only) |
| 41 | `steward-query` | `session-service` | `control` | assertion | is this session still open? |
| 42 | `steward-query` | `opa` | `control` | assertion | decide the request |
| 43 | `steward-query` | `registry-api` | `control` | assertion | restrictions |
| 44 | `steward-query` | `audit-service` | `control` | assertion; +session where the path needs it | query opened (with session) and closed (assertion only) |
| 45 | `steward-query` | `ontop-steward` | `steward` | assertion+session | steward SPARQL over rows behind no wall. Ontop, until branch 54 (left the default start in branch 53; row 107) |
| 46 | `steward-query` | `ontop-steward-allwalls` | `steward` | assertion+session (with the all-walls claim) | steward SPARQL over every row, approved sessions only. Ontop, until branch 54 (left the default start in branch 53; row 108) |
| 47 | `systems-query` | `session-service` | `control` | assertion | is this session still open? |
| 48 | `systems-query` | `opa` | `control` | assertion | decide the request |
| 49 | `systems-query` | `registry-api` | `control` | assertion | live build, slot, restrictions |
| 50 | `systems-query` | `catalog-api` | `control` | assertion+session | catalog look-ups |
| 51 | `systems-query` | `audit-service` | `control` | assertion; +session where the path needs it | query opened (with session) and closed (assertion only) |
| 52 | `systems-query` | `ontop-slot-*` | `serving` | assertion+session | filled-in SPARQL template. Ontop, until branch 54 (row 104 for Neo4j) |
| 53 | `systems-query` | `serving-db` | `serving-db` | `db:r_<build>` | identity probe |
| 54 | `ontop-slot-*` | `serving-db` | `serving-db` | `db:r_<build>` (its one build's reader) | generated SQL. Ontop, until branch 54: Neo4j slots read no database |
| 55 | `ontop-steward` | `record-db` | `record-steward` | db:steward_ro | generated SQL over the steward views. Ontop, until branch 54 (replaced by row 109 from branch 53) |
| 56 | `ontop-steward-allwalls` | `record-db` | `record-steward` | db:steward_allwalls | generated SQL over the steward views. Ontop, until branch 54 (replaced by row 110 from branch 53) |
| 57 | `llm-gateway` | `session-service` | `control` | assertion | is this session still open? |
| 58 | `llm-gateway` | `opa` | `control` | assertion | which model may this data go to? |
| 59 | `llm-gateway` | `audit-service` | `control` | assertion; +session where the path needs it | run and model call opened (with session) and closed (assertion only); run transcript |
| 60 | `llm-gateway` | `local-llm` | `llm-local` | none | local model |
| 61 | `llm-gateway` | `llm-egress` | `llm-out` | api-key (inside the forwarded request) | hosted model |
| 62 | `llm-egress` | internet: api.anthropic.com:443 | `egress` | none | the one allowed host and port (api/llm-egress.md) |
| 63 | `oversight-service` | `session-service` | `control` | assertion; +keycloak where the path needs it | Keycloak's public keys; approvals (two people); steward sessions; close a session |
| 64 | `oversight-service` | `registry-api` | `control` | assertion; +approval for the two changes | add or remove a restriction (with approval); list builds and slots (assertion only) |
| 65 | `oversight-service` | `catalog-api` | `control` | assertion+session | steward screens: products, lineage, glossary |
| 66 | `oversight-service` | `steward-query` | `control` | assertion+session | steward console queries |
| 67 | `oversight-service` | `audit-service` | `control` | assertion+session; erasure: +approval | audit reference look-up; feedback queue; erasure; its own release loaded and refused calls (assertion only) |
| 68 | `registry-api` | `platform-db` | `platform-db` | db:registry_owner (migrations), db:registry_app | its own database |
| 69 | `registry-api` | `audit-service` | `control` | assertion | build requested by a service, build switched, restriction added or removed |
| 70 | `catalog-api` | `platform-db` | `platform-db` | db:catalog_owner (migrations), db:catalog_app | its own database |
| 71 | `catalog-api` | `audit-service` | `control` | assertion | release loaded |
| 72 | `projection-builder` | `registry-api` | `control` | assertion | claim requests, publish, switch, retire, expire; queue standing rebuilds |
| 73 | `projection-builder` | `session-service` | `control` | assertion | a build-test session for the publish tests |
| 74 | `projection-builder` | `opa` | `control` | assertion | may this build be made? |
| 75 | `projection-builder` | `catalog-api` | `control` | assertion | source stamps (quality, freshness, last load, synthetic); lineage |
| 76 | `projection-builder` | `audit-service` | `control` | assertion | build events |
| 77 | `projection-builder` | `record-db` | `record` | db:builder_reader under row-level security | select in-scope rows |
| 78 | `projection-builder` | `serving-db` | `serving-db` | db:builder; db:build_verifier | write and lock the build; independent publish check |
| 79 | `projection-builder` | `ontop-slot-*` | `serving` | assertion+session (build-test session) | publish tests. Ontop, until branch 54 (row 106 for Neo4j) |
| 80 | `projection-builder` | `embedding` | `embed` | none | embed chunks |
| 81 | `first-builds` | `registry-api` | `control` | assertion | queue the standing builds; poll their state |
| 82 | `ingest-batch` | `record-db` | `record` | db:record_owner (migrations), db:ingest_writer | record-table migrations; append tagged rows; quarantine |
| 83 | `ingest-batch` | `catalog-api` | `control` | assertion | register data products; lineage, quality, freshness |
| 84 | `ingest-batch` | `audit-service` | `control` | assertion | ingestion run events |
| 85 | `tick-replay` | `kafka` | `stream` | none | publish ticks |
| 86 | `tick-ingest` | `kafka` | `stream` | none | consume ticks |
| 87 | `tick-ingest` | `record-db` | `record` | db:tick_writer | append tick history; quarantine |
| 88 | `tick-ingest` | `live-db` | `live-db` | db:live_owner (migrations), db:live_writer | update latest values |
| 89 | `tick-ingest` | `catalog-api` | `control` | assertion | freshness of the tick data product |
| 90 | `tick-ingest` | `audit-service` | `control` | assertion | one event per window |
| 91 | `audit-service` | `audit-db` | `audit` | db:audit_owner (migrations), db:audit_writer | append events and payloads |
| 92 | `audit-service` | `audit-anchor` | `anchor` | assertion | hand over each anchor line |
| 93 | `keycloak` | `identity-db` | `id-db` | db:keycloak | its own data |
| 94 | `model-fetch` | internet: huggingface.co:443 | `fetch-egress` | none | model files with pinned checksums |
| 95 | `xregion-broker` | `session-service` | `xr` | assertion+keycloak (the person's token exchanged for that cell) | an aggregate-only session in the other cell |
| 96 | `xregion-broker` | `xregion-query` | `xr` | assertion+session (that cell's session) | aggregate-only operations |
| 97 | `xregion-query` | `session-service` | `control` | assertion | is this session still open? |
| 98 | `xregion-query` | `opa` | `control` | assertion | decide the request |
| 99 | `xregion-query` | `registry-api` | `control` | assertion | live build, slot, restrictions |
| 100 | `xregion-query` | `audit-service` | `control` | assertion; +session where the path needs it | query opened (with session) and closed (assertion only) |
| 101 | `xregion-query` | `ontop-slot-*` | `serving` | assertion+session | aggregate templates. Ontop, until branch 54 (row 105 for Neo4j) |
| 102 | `xregion-query` | `serving-db` | `serving-db` | `db:r_<build>` | identity probe |

File hand-offs (a volume with one writer; no network call):

| Writer | Volume | Readers | What |
|---|---|---|---|
| `keys-init` | `keys` | every in-house service | keys (tokens.md, section 1.4) |
| `projection-builder` | `slots` | `ontop-slot-<nn>` (until branch 54) | `slot-<nn>/assignment.json` |
| `projection-builder` | `build-creds` | query-api, systems-query, xregion-query | `<build_id>.json` |
| `seed-data` | `landing` | ingest-batch | landing files (generated-layout.md, section 3.6) |
| `ref-publish` | `global-ref` | ingest-batch | landing files of the GLOBAL data products |
| `model-fetch` | `models` | local-llm, embedding | model files |
| `first-builds` | `status` | welcome | first-builds.json |

## 7. Memory budget

Every container has a memory limit (`mem_limit`). The limits of everything that keeps running in
the default start add up to 49,152 MiB (48.0 GiB). The ceiling is 49,152 MiB (48 GiB); 0 MiB are left.
Jobs are not counted: they exit before or while the standing services reach their working size.
Profile services are not counted either.

| Part | Zone | Standing containers | Memory (MiB) |
|---|---|---|---|
| global | identity | 2 | 1,216 |
| global | edge | 1 | 64 |
| global | xregion | 1 | 128 |
| global | **total** | 4 | **1,408** |
| one cell | portal | 2 | 512 |
| one cell | access | 10 | 5,248 |
| one cell | agent | 8 | 1,024 |
| one cell | serving | 13 | 12,544 |
| one cell | record | 1 | 512 |
| one cell | stream | 4 | 832 |
| one cell | steward | 4 | 2,336 |
| one cell | systems | 3 | 288 |
| one cell | audit | 3 | 416 |
| one cell | xregion | 1 | 160 |
| one cell | **total** | 49 | **23,872** |
| **default start** | global + 2 cells | 102 | **49,152** |

Containers in the default start: 4 standing and 7 jobs in the global part, 49 standing and 6
jobs per cell: 121 in all.

The large items, per cell: the ten slots (1,024 MiB each; an idle slot runs no Java and uses
far less than its limit), the local language model (3,584 MiB), the two steward endpoints
(1,024 MiB each), the embedding model, the builder and the serving database (768 MiB each).

Two limits were changed after the skeleton ran, and the total stayed the same.
`audit-anchor-<cell>` has 64 MiB instead of 32: at 32 MiB, on a host without swap, the health
check together with one `docker exec` got it killed for lack of memory (measured; with the bash
probe it peaks at 24 MiB, a FastAPI service of the same kind at 42). `identity-db` has 192 MiB
instead of 256: it holds Keycloak's 17 demo users and peaked at 45 MiB.

Measured on the idle skeleton, for the next change of a limit: `kafka-<cell>` reached its
512 MiB limit while the old health check ran (it started a Java program inside the container
every 10 seconds); `local-llm-<cell>` uses 2,340 of 3,584 MiB with the model loaded and no
request; `embedding-<cell>` 330 MiB idle and 640 MiB under load, of 768; `keycloak` 570 of
1,024; a database server 25 to 45 MiB.

`preflight` reads how much memory and disk Docker really has and prints a plain warning when
there is less than 32 GB of memory or 30 GB of free disk. It never stops the start.

### 7.1 Neo4j (drawing 07): measured, accepted by the owner on 2026-12-25

Branch 40 measured one Neo4j slot at `build_row_cap` and one steward instance with the demo
record (`docs/runbook.md` 3.6; `deploy/images/neo4j-slot/TESTPLAN.md`). The owner accepted the
figures below and the host figure on 2026-12-25 (the merge gate of branch 40; decision 3: measure,
then raise the ceiling; `docs/design/left-out.md` item 24). The table of section 7 still describes
today's default start: it changes with the branch that adds each container (the migration table
below says which). No Neo4j container joins the start before branch 44. `topology.yaml` carries
the same figures under `memory_budget.neo4j_proposed` (the key keeps its name; its `status` says
accepted) and the planned containers under `neo4j_planned` (section 9).

**The limit of one instance.** The rule: the largest `memory.peak` of three runs plus at least
20 %, rounded up to 128 MiB. Neo4j's heap is pre-touched (the distribution's `-XX:+AlwaysPreTouch`),
so the configured heap counts in full from the first second.

| Instance | Settings | Measured peak (three runs) | `mem_mb` (accepted) |
|---|---|---|---|
| Neo4j slot (Neo4j + GDS; the supervisor, about 41 MiB, runs inside this limit: 1,689 + 41 is below 2,048) | heap 768 MiB, page cache 64 MiB | 1,689 MiB (FastRP loaded, one per-request projection of 328.6 MiB, every algorithm) | **2,048** |
| Steward instance (Neo4j, no GDS) | heap 512 MiB, page cache 64 MiB | 944 MiB (the demo record, free-form queries) | **1,152** |
| An idle spare slot (no Java) | | 0.6 MiB (without supervisor) | the slot's limit: it is loaded on request |

Heap 512 MiB is too small for a slot: the per-request projection at the cap (nine relationship
types with `weight`) ends in a Java heap OutOfMemoryError. The page cache needs 33 MiB at the cap.

**Per cell, after branch 54** (10 Neo4j slots, 4 steward instances; Ontop serves until branch 54): 10 x 2,048 +
4 x 1,152 = 25,088 MiB in place of 12,288 (10 Ontop slots and 2 steward endpoints at 1,024, until branch 54):
**+12,800 MiB per cell**, so 36,672 MiB per cell instead of 23,872.

**The new ceiling (accepted 2026-12-25): 74,752 MiB (73.0 GiB)** = 1,408 + 2 x 36,672, for the default start
after branch 54.

**The migration** (the slot table of the delivery plan, phase H), per cell against today's 12,288:

| State | Slot and steward instances | Per cell | Default start |
|---|---|---|---|
| today, up to 43 (Ontop, until branch 54) | 10 Ontop + 2 Ontop steward | 12,288 | 49,152 (48.0 GiB) |
| from 44 (2 Neo4j spares, idle) | + 2 Neo4j | 16,384 | 57,344 (56.0 GiB) |
| after 47 (Research switched: 8 Ontop + 4 Neo4j + 2 Ontop steward; recorded on integration/phase-h) | 8 Ontop + 4 Neo4j + 2 Ontop steward | 18,432 | 61,440 (60.0 GiB) |
| after 49 (Risk switched; recorded in branch 49) | 6 Ontop + 6 Neo4j + 2 Ontop steward | 20,480 | 65,536 (64.0 GiB) |
| after 50 (Client switched; recorded in branch 50) | 4 Ontop + 8 Neo4j + 2 Ontop steward | 22,528 | 69,632 (68.0 GiB) |
| after 51 (Trading switched; recorded in branch 51) | 3 Ontop + 9 Neo4j + 2 Ontop steward | 23,552 | 71,680 (70.0 GiB) |
| after 52 (Ops and the sample system switched; recorded in branch 52) | 2 Ontop spares + 10 Neo4j + 2 Ontop steward | 24,576 | 73,728 (72.0 GiB) |
| after 53 (the steward route on Neo4j; recorded in branch 53) | 2 Ontop spares + 10 Neo4j + 4 Neo4j steward | 27,136 | 78,848 (77.0 GiB) |
| the largest agent switch (Ops, at the gate of branch 52) | 3 Ontop + 10 Neo4j + 2 Ontop steward | 25,600 | 75,776 (74.0 GiB); Ontop until branch 54 |
| branch 53 at its gate (both steward kinds running) | 2 Ontop + 10 Neo4j + 2 Ontop steward + 4 Neo4j steward | 29,184 | **82,944 (81.0 GiB)**; Ontop until branch 54 |
| from 54 (Ontop gone: until branch 54 only) | 10 Neo4j + 4 Neo4j steward | 25,088 | 74,752 (73.0 GiB) |

**The host figure (accepted 2026-12-25): 81 GiB of memory for Docker** during the migration (the sum of the
limits at branch 53's gate), **73 GiB** after it. Drawing 07 estimated 52 to 80 GiB plus the
migration peak; the first reviewer 68 to 88 GiB. The sum of limits is not the use: at rest the
platform used 18.3 GiB of its 48 (runbook 3.3); a loaded slot uses about 1.5 GiB at rest and a
steward instance about 0.9 GiB, each with a supervisor of about 41 MiB, so the use at rest after
branch 54 would be about 44 GiB (derived from the measured figures, not measured end to end*).
`preflight` warns at 32 GB until branch 43; from branch 44 it prints the host figure (81 GiB during
the migration, 73 GiB after branch 54) and warns when Docker has less. The owner raises Docker's
memory to about 84 GiB before the switch branches (47 onwards).

Between the switches (after 47 to after 52) each cell has 12 slot containers: the Ontop slots (until branch 54)
of the agents not yet switched, at 1,024 MiB, and the Neo4j slots, at 2,048 MiB. Every such state
lies between the row "from 44" and the row "the largest agent switch"; the switch branch records
its own sum in its gate.

**Options measured or sized, and what branch 41 decided** (not part of the accepted figure):

- Start the server JVM directly (the command line `neo4j console --dry-run` prints) instead of
  through `neo4j console`, which keeps a second boot-loader JVM of about 130 to 156 MiB: measured
  peaks 1,548 and 839 MiB, so limits 1,920 and 1,024 MiB, a ceiling of 71,168 MiB (69.5 GiB) and a
  migration peak of 79,360 MiB (77.5 GiB). Decided in branch 41: the supervisor starts Neo4j with
  `neo4j console`, as measured and accepted (`api/neo4j-supervisor.md`); the limits stay 2,048 and
  1,152 MiB.
- Project one relationship type, or no `weight`, where an algorithm does not need them: the
  projection at the cap is 37.9 or 39.4 MiB instead of 328.6 MiB, so a heap of 512 MiB might do*
  (not measured end to end). Decided by the owner (left-out item 24 (b)): the compiler gives each
  approved subgraph type a size rule (`algorithm_too_large` above it) and the heap stays 768 MiB
  (`generated-layout.md`, section 5 and 7.5).

\* Not measured.

## 8. Profiles

| Profile | Adds | Use |
|---|---|---|
| (none) | the default start | `docker compose up --build` |
| `test` | `e2e`, and per cell `fake-anthropic`, `wall-tests`, `contract-tests` | `docker compose --profile test up --build`; test jobs exit with a code other than 0 when a test fails |
| `hostile` | per cell `agent-hostile` | started only by `tests/wall/hostile.sh` (part 7 of the barrier suite), in the place of `agent-client-m001-<cell>`, which it stops first; removed again at the end. A profile of its own since branch 37: in `test` it was started beside the real Client agent under the same network name |
| `dev` | `web-dev` | live reload of the React pages for developers |

Cross-region totals have no profile: `xregion-broker` and `xregion-query-<cell>` are part of the
default start.

Notes on the test containers:

- `e2e` shares the network of `edge`, and `contract-tests-<cell>` shares the network of
  `api-door-<cell>`. So both use the very addresses a person or an outside system uses
  (`http://localhost:8080`, `http://localhost:8090`), and neither gains a route into a cell.
- `fake-anthropic-<cell>` stands in for the hosted model. It answers to the name `fake-anthropic`
  on `<cell>-egress`. To use it, start the stack with `ANTHROPIC_API_KEY=fake-key`,
  `IFP_HOSTED_BASE_URL=http://fake-anthropic:8000` and `IFP_EGRESS_ALLOW=fake-anthropic:8000`.
- `agent-hostile-<cell>` plays an agent that misbehaves. It takes the place, the network name
  and the key of `agent-client-m001-<cell>`; stop that container first
  (`docker compose stop agent-client-m001-<cell>`).
- `wall-tests-<cell>` sits on `<cell>-control` and `<cell>-front` with an identity (`wall-tests`)
  that no allow-list contains. Every call it makes must be refused.

There is no container for administration. Administrative commands run inside the service that
owns the task: `docker compose exec <service> python -m app.cli <command>`.

## 9. Neo4j (drawing 07): the planned topology per migration state (Ontop until branch 54)

Drawing 07 (revision 7, accepted 2026-12-25; `docs/design/decisions.md` 4a) replaces Ontop by
Neo4j Community and Graph Data Science Community, one instance per live build behind a slot
supervisor. This section is the plan, written in branch 41 before any code. Sections 1 to 8 stay
the description of today's rendered Compose files. Each change below is applied to
`topology.yaml`, the cell template and the rendered files by the branch named, and only then do
the tables of sections 1 to 8 change. `topology.yaml` holds the same plan as data under the key
`neo4j_planned`, which no tool reads until those branches. Both cells get every change in the same
branch (the US cell is rendered from the same template). Ontop and its steward endpoints stay
until branch 54.

### 9.1 What changes, branch by branch (Ontop parts until branch 54)

| Branch | Change to the topology |
|---|---|
| 42 | the image `ifp/neo4j-slot` gets the supervisor (`services/neo4j-supervisor/`); no container of the default start uses it |
| 44 | `neo4j-slot-01-<cell>` and `neo4j-slot-02-<cell>` join the default start, idle (the 2 extra spares); the Neo4j slots are on `<cell>-serving` only; their data volumes and the `<cell>-slots` sub-paths `neo4j-slot-<nn>`; allowed calls 103 to 106; `REGISTRY_GRAPH_SLOT_COUNT=2`; `preflight` prints the host figure (7.1) |
| 45 | the query API instances get `GRAPH_SLOT_URL_TEMPLATE` and `QUERY_ENGINE_<CONTRACT>` (every one `ontop`) |
| 46 | the four steward instances and the two loaders, in the profile `steward-neo4j` only (the default start does not grow); allowed calls 107 to 110 in that profile; `STEWARD_ENGINE=ontop` |
| 47 (applied on integration/phase-h), 49 (applied in `feat/migrate-risk`), 50 (applied in `feat/migrate-client`), 51 (applied in `feat/migrate-trading`), 52 (applied in `feat/migrate-ops-and-systems`) | each switch: at its gate the switching agent's builds get second slots (`neo4j-slot-<nn>`, n = its live builds); after the switch its Ontop slots leave the template and its Neo4j slots stay (9.2); `QUERY_ENGINE_<CONTRACT>=neo4j` and `REGISTRY_ENGINE_<PROJECTION>=neo4j` in the rendered files |
| 53 (applied in `feat/migrate-steward-route`) | the steward instances and loaders join the default start; `STEWARD_ENGINE=neo4j`; `ontop-steward-<cell>` and `ontop-steward-allwalls-<cell>` leave the template, and with them allowed calls 45, 46, 55, 56; `<cell>-record-steward` then holds `record-db-<cell>` and the two loaders |
| 54 | Ontop goes: the image `ifp/ontop`, the Ontop slots, rows 36, 52, 54, 79, 101, the health check `ontop`, the settings `QUERY_ENGINE`, `QUERY_ENGINE_<CONTRACT>`, `STEWARD_ENGINE`, `REGISTRY_GRAPH_SLOT_COUNT`, `REGISTRY_ENGINE_<PROJECTION>`; the Neo4j pool settles at 10 (8 live + 2 spare); `ontop-slot` session audience replaced by `graph-slot` |

### 9.2 Slot containers per state (Ontop pool until branch 54)

Per cell, EU and US alike. "Inside the cap" (`caps.slots_per_cell`, 10) is always the Ontop pool
plus the switched agents' Neo4j slots; the 2 extra spares and the second slots of a switching
agent are outside it. The standing builds per agent: Research 2, Risk 2, Client 2, Trading 1,
Ops 1.

| State | Ontop pool (`REGISTRY_SLOT_COUNT`; until branch 54) | Neo4j pool (`REGISTRY_GRAPH_SLOT_COUNT`) | Slot containers | Neo4j slot containers |
|---|---|---|---|---|
| up to 43 | 10 (8 live + 2 spare) | 0 | 10 | none |
| from 44 | 10 | 2 extra spares, idle | 12 | `neo4j-slot-01`, `-02` |
| at a switch's gate (agent with n live builds) | as before | as before + n second slots | 12 + n (at most 14) | the next n numbers |
| after 47 (Research) | 8 | 4 (2 live + 2 extra) | 12 | `01` to `04` |
| after 49 (Risk) | 6 | 6 | 12 | `01` to `06` |
| after 50 (Client) | 4 | 8 | 12 | `01` to `08` |
| after 51 (Trading) | 3 | 9 | 12 | `01` to `09` |
| after 52 (Ops) | 2 (the spares only) | 10 | 12 | `01` to `10` |
| from 54 | - | 10 (8 live + 2 spare) | 10 | `01` to `10` |

The Ontop slots keep the numbers 1 to `REGISTRY_SLOT_COUNT` (until branch 54): a switch removes
the highest-numbered Ontop slot containers. A Neo4j slot runs no Java until it is loaded*
(measured idle without the supervisor: 0.6 MiB, branch 40).

The steward route: the two Ontop steward endpoints until branch 53 (Ontop, until branch 54);
from branch 53 four Neo4j instances per cell, two copies each with an active and a standby
instance:

| Container | Copy | Health check | Memory (MiB) | Networks | From |
|---|---|---|---|---|---|
| `neo4j-steward-a-<cell>`, `neo4j-steward-b-<cell>` | the `steward_ro` copy: rows behind no wall, no quarantine | `neo4j` | 1,152 each | `<cell>-steward` | 46 (profile `steward-neo4j`), 53 (default start) |
| `neo4j-steward-allwalls-a-<cell>`, `neo4j-steward-allwalls-b-<cell>` | the `steward_allwalls` copy: every row and the quarantine | `neo4j` | 1,152 each | `<cell>-steward` | as above |
| `steward-loader-ro-<cell>` (job) | writes the `steward_ro` copy | - | 256* | `<cell>-record-steward` | as above |
| `steward-loader-allwalls-<cell>` (job) | writes the `steward_allwalls` copy | - | 256* | `<cell>-record-steward` | as above |

The loaders are jobs: they read the record as their one role, write a copy into the sub-path
of their volume that holds the older copy, and exit 0. They run after `ingest-batch-<cell>` at
every start (section 9.5), so each ingest batch is followed by a load; a batch run by hand is
followed by running the two loaders again. A job's memory is not counted (section 7). Their
limit, 256 MiB, is an estimate* to be measured in branch 46.

The Neo4j slot table, all cells:

| Service | Kind | Image | Memory (MiB) | Health check | Networks | What it does |
|---|---|---|---|---|---|---|
| `neo4j-slot-<nn>-<cell>` | service x 2 to 10 (9.2) | `ifp/neo4j-slot` | 2048 each | `neo4j` | `<cell>-serving` | One Neo4j instance per live build behind the slot supervisor (the third barrier). Neo4j listens on 127.0.0.1:7687 only; the supervisor on port 8000 is the only listener on the network. Runs only compiled templates, by id (`api/neo4j-supervisor.md`). Idle: no Java |

Container counts of the default start: today 121 (102 standing, 19 jobs). From 44: 125 (106
standing). At a switch's gate: 125 + 2 x n. From 53: 133 (110 standing, 23 jobs: per cell + 4
steward instances and 2 loaders, - 2 Ontop steward endpoints). From 54: 129 (106 standing, 23
jobs).

### 9.3 Networks (Ontop members until branch 54)

No network is added or removed. Membership changes:

| Network | From branch | Members added | Members removed |
|---|---|---|---|
| `<cell>-serving` | 44 | `neo4j-slot-<nn>-<cell>` (each Neo4j slot) | the Ontop slots in 54 (until branch 54 they stay) |
| `<cell>-serving-db` | - | none: a Neo4j slot reads no database, so it is never a member | the Ontop slots in 54 |
| `<cell>-steward` | 46 (profile), 53 | the four steward instances | `ontop-steward-<cell>`, `ontop-steward-allwalls-<cell>` in 53 |
| `<cell>-record-steward` | 46 (profile), 53 | `steward-loader-ro-<cell>`, `steward-loader-allwalls-<cell>` | the two Ontop steward endpoints in 53 |

So a slot can reach only the services on `<cell>-serving`, and a slot's own supervisor checks every
caller. A steward instance cannot reach `record-db`; a loader cannot reach a steward instance (the
copy is a file hand-off).

### 9.4 Volumes

| Volume | Only writer | Readers (read-only) | Holds | From |
|---|---|---|---|---|
| `<cell>-slots` (exists) | `projection-builder-<cell>` | each Neo4j slot its own sub-path `neo4j-slot-<nn>`, at `/run/ifp/slot` | `neo4j-slot-<nn>/assignment.json` (with the Neo4j password, `tokens.md` 6) and `neo4j-slot-<nn>/export/` (the build's CSV files, exported as `r_<hex>`, sorted by id). The builder deletes `export/` after step 7 of the load sequence or on failure | 44 |
| `<cell>-neo4j-slot-<nn>-data` (one per Neo4j slot) | `neo4j-slot-<nn>-<cell>` | - | at `/slot`: the database, transaction logs (257 MiB preallocated, measured), log files and the configuration copy. Emptied when the slot is freed or re-pointed | 44 |
| `<cell>-steward-ro-copy` | `steward-loader-ro-<cell>` | `neo4j-steward-a-<cell>` sub-path `a/`, `neo4j-steward-b-<cell>` sub-path `b/`, at `/run/ifp/copy` | the copy's CSV files and `stamp.json` (`role` = the loader's PostgreSQL `current_user`, load time, batch) | 46 |
| `<cell>-steward-allwalls-copy` | `steward-loader-allwalls-<cell>` | the two allwalls instances, the same way | as above, the all-walls copy | 46 |
| `<cell>-neo4j-steward-a-data`, `-b-data`, `<cell>-neo4j-steward-allwalls-a-data`, `-b-data` | each its instance | - | at `/slot`, as for a slot | 46 |

`volumes-init-<cell>` creates the folders `neo4j-slot-<nn>/` in `<cell>-slots` and `a/`, `b/` in
the two copy volumes and gives them to uid 10001. A data volume is mounted by its instance only
(the rule for database volumes). It gets owner 10001 from the image's `/slot` folder, which Docker
copies into a new named volume at its first mount*; if that does not hold, `volumes-init-<cell>`
prepares it (to be settled in branch 42). In branch 54 `<cell>-slots` keeps only the
`neo4j-slot-<nn>` sub-paths.

### 9.5 Start-up edges and health checks (`ontop` check until branch 54)

| Service | Waits for |
|---|---|
| `neo4j-slot-<nn>-<cell>` | `volumes-init-<cell>` (completed), `keys-init-<cell>` (completed) |
| `neo4j-steward-a-<cell>`, `-b-<cell>`, `neo4j-steward-allwalls-a-<cell>`, `-b-<cell>` | `volumes-init-<cell>` (completed), `keys-init-<cell>` (completed) |
| `steward-loader-ro-<cell>`, `steward-loader-allwalls-<cell>` | `volumes-init-<cell>` (completed), `record-db-<cell>` (healthy), `ingest-batch-<cell>` (completed) |
| `welcome` (from 53) | also both loaders of both cells (completed) |

Waves: the Neo4j slots and the steward instances are in wave 3, the loaders in wave 6 (with
`first-builds-<cell>`). A Neo4j slot and a steward instance start empty and are healthy as soon
as the supervisor listens (state `idle`); a slot loads when the builder writes its assignment and
export, a steward instance when its sub-path holds a new copy. Nothing is admitted before step 7
of the load sequence (`api/neo4j-supervisor.md`).

| Health check | Start period | Used by | Probe |
|---|---|---|---|
| `neo4j` | 300 s (two JVM starts per load, about 74 s at the cap, measured) | Neo4j slots and steward instances | `bash`: open `127.0.0.1:8000`, send `GET /readyz`, want ` 200 ` in the first line, as `ontop` (`bash` is in the Neo4j base image*) |

### 9.6 Hardening and declared volumes

| Image | User | Read-only root | Memory file systems | Capabilities | No new privileges | Not done, and why |
|---|---|---|---|---|---|---|
| `ifp/neo4j-slot` | 10001 | yes* (everything Neo4j writes is under `/slot`; tried in branch 42) | `/tmp` mounted with `exec` (the importer and Neo4j load native code through JNA; Docker's default `noexec` fails, measured in branch 40), `/data`, `/logs` | none | yes | `/tmp` is executable, unlike the in-house defaults |
| `ifp/steward-loader` | 10001 | yes | `/tmp` | none | yes | (in-house defaults, from `ifp/python-base`) |

| Image | Declared path | Covered by |
|---|---|---|
| `ifp/neo4j-slot` (from `neo4j:5.26.35-community`) | `/data`, `/logs` | a memory file system each; they stay empty (the slot writes only to `/slot`; branch 40, NSI-09) |

The image's exposed ports 7473, 7474 and 7687 come from the base image; only 7687 listens, on
127.0.0.1 inside the container, and no port is published. No Neo4j or GDS image leaves the
machine: `ifp/*` images keep `pull_policy: never` and are never pushed (open point 23).

### 9.7 Allowed calls

New rows, numbered after row 102. `neo4j-slot-*` means each Neo4j slot.

| # | Caller | Callee | Network | Credential | Purpose | From |
|---|---|---|---|---|---|---|
| 103 | `query-api` | `neo4j-slot-*` | `serving` | assertion+session | `POST /v1/run`: a compiled template by id; `deny` for traversals and algorithms only | 44 (used from 47) |
| 104 | `systems-query` | `neo4j-slot-*` | `serving` | assertion+session | `POST /v1/run` | 44 (used from 52) |
| 105 | `xregion-query` | `neo4j-slot-*` | `serving` | assertion+session | `POST /v1/run`, aggregate templates | 44 (used from 49) |
| 106 | `projection-builder` | `neo4j-slot-*` | `serving` | assertion; +session (build-test) for the publish tests | status route; publish tests through platform templates | 44 |
| 107 | `steward-query` | `neo4j-steward-a`, `neo4j-steward-b` | `steward` | assertion+session; status route assertion only | `POST /v1/cypher`, rows behind no wall | 46 (profile), 53 |
| 108 | `steward-query` | `neo4j-steward-allwalls-a`, `neo4j-steward-allwalls-b` | `steward` | assertion+session (with the all-walls claim); status route assertion only | `POST /v1/cypher`, every row, approved sessions only | 46 (profile), 53 |
| 109 | `steward-loader-ro` | `record-db` | `record-steward` | db:steward_ro | read the steward views (replaces row 55) | 46 (profile), 53 |
| 110 | `steward-loader-allwalls` | `record-db` | `record-steward` | db:steward_allwalls | read the steward views and the quarantine (replaces row 56) | 46 (profile), 53 |

Rows whose purpose grows:

| # | Added purpose | From |
|---|---|---|
| 33, 49, 99 | `POST /v1/builds/restricted-membership` (yes or no per build) | 45 |
| 72 | `PUT /v1/builds/{build_id}/membership` (the build's entity ids) | 44 |
| 37, 53, 102 | the deny expansion on staging; the algorithm lock (`pg_try_advisory_xact_lock` on a dedicated connection as the build's reader) | 45 |

Rows that are Ontop and go: 36, 52, 54, 79, 101 (until branch 54); 45, 46, 55, 56 (Ontop, until
branch 54; they leave the default start in branch 53).

File hand-offs added: `projection-builder` -> `slots` -> `neo4j-slot-<nn>`
(`neo4j-slot-<nn>/assignment.json`, `neo4j-slot-<nn>/export/`), from 44; each loader -> its copy
volume -> its two instances (`a/`, `b/`: CSV files and `stamp.json`), from 46.

### 9.8 Settings that wire it

| Service | Variable | Value |
|---|---|---|
| query API instances (agents, systems, xregion) | `GRAPH_SLOT_URL_TEMPLATE` | `http://neo4j-slot-{nn}-<cell>:8000` |
| same | `QUERY_ENGINE_<CONTRACT>` | `ontop` until the contract's switch, then `neo4j` (until branch 54) |
| `steward-query`, `oversight-service` | `STEWARD_ENGINE` | `ontop` until 53, then `neo4j` (until branch 54) |
| `steward-query` | `STEWARD_NEO4J_URLS`, `STEWARD_ALLWALLS_NEO4J_URLS` | `http://neo4j-steward-a-<cell>:8000,http://neo4j-steward-b-<cell>:8000`; the allwalls pair likewise |
| `registry-api` | `REGISTRY_SLOT_COUNT`, `REGISTRY_GRAPH_SLOT_COUNT`, `REGISTRY_ENGINE_<PROJECTION>` | per 9.2; `both` while the agent switches |
| `neo4j-slot-<nn>-<cell>` | `IFP_SERVICE=neo4j-slot-<nn>`, `NEO4J_MODE=slot`, `SLOT_NO`, `SLOT_DIR=/run/ifp/slot`, `SLOT_DATA_DIR=/slot`, `NEO4J_HEAP_MB=768`, `NEO4J_PAGECACHE_MB=64` | |
| steward instances | `IFP_SERVICE=neo4j-steward-a` (and so on), `NEO4J_MODE=steward` or `steward-allwalls`, `STEWARD_COPY_ROLE`, `NEO4J_HEAP_MB=512`, `NEO4J_PAGECACHE_MB=64` | |
| loaders | `RECORD_DB_HOST`, `RECORD_DB_NAME`, `RECORD_DB_USER` (`steward_ro` or `steward_allwalls`), the role's password | |

The Neo4j password of a slot is never a setting: it is in the slot's `assignment.json` only.
Every Neo4j JVM runs under `taskset -c 4-<nproc-1>` when the host has at least 5 CPUs, so that
`local-llm-<cell>` (`cpuset: "0-3"` from branch 48) keeps its own; with fewer the sets are shared
and `preflight` warns (branch 40, NSF-10; decided in branch 41, `api/neo4j-supervisor.md`).

### 9.9 Memory per state

Section 7.1, accepted 2026-12-25. The limits are written in `topology.yaml` and checked by the
memory test (CPS-13) in the branch that adds each container; the ceiling of section 7 is raised
in those branches: 57,344 MiB from 44, the switch states as each switch branch records them (61,440 MiB after 47, 65,536 MiB after 49, 69,632 MiB after 50, 71,680 MiB after 51, 73,728 MiB after 52, 78,848 MiB after 53),
82,944 MiB at branch 53's gate, 74,752 MiB from 54.

## Choices made here

- Cells get fixed subnets: `10.77` global, `10.78` EU, `10.79` US; one `/24` per network.
- Host ports are fixed (8080, 8081, 8082, 8090, 8091) and cannot be changed by a variable.
- "Only the edge publishes a port" is read as "only door containers": `api-door-<cell>` is a
  second, separate door for other internal systems, on `127.0.0.1`.
- Two root jobs, `volumes-init` and `volumes-init-<cell>`, prepare the shared volumes; every
  other container runs as user `10001`.
- `ref-publish` is kept: it writes the `GLOBAL` data products once, and each cell ingests them.
- There is no container for rendering the realm, creating schemas, compiling, loading the
  registry or administration. The realm file is in the Keycloak image; each service migrates its
  own database; generated files are in the images; the registry loads the release at start.
- Docker's health check calls `/healthz` (own start-up finished); `/readyz` (dependencies ready)
  is for callers and for `welcome`.
- Few `depends_on` edges; services retry instead (section 5.4).
- `welcome` polls the doors itself; `first-builds-<cell>` always exits 0 and reports through the
  volume `<cell>-status`.
- The hosted model is reached through an in-house forward proxy, `llm-egress-<cell>`, which
  allows one host and port; it is the only standing container on `<cell>-egress`.
- `audit-anchor-<cell>` is a separate small service: the only writer of the anchor volume, and
  it only appends.
- The steward endpoints reach the record database over their own network,
  `<cell>-record-steward`, so the steward route and the ingestion route never share one.
- The portal reaches oversight functions only through `ask-service-<cell>`, which passes them on
  unchanged; the portal stays on one platform network.
- Four query API instances from one image: `query-api` (agents), `steward-query`,
  `systems-query` and `xregion-query`.
- Cross-region totals are part of the default start (review finding; the build brief says the
  feature is on by default once built). To make room, the limit of `xregion-broker` is 128 MiB
  instead of 192. The default start now uses exactly the ceiling of 49,152 MiB.
- `python-base` and `agent-runtime` are Compose jobs whose only purpose is build order; they are
  counted as jobs in the container count.
- The running stack has no Keycloak administrator (`api/keycloak-realm.md`, 9.5).
- Health checks: PostgreSQL over TCP; every HTTP probe but the doors' and the local model's
  through `bash`; every 30 seconds after the start phase; a start period of 300 seconds for
  the slow starters (section 5.5).
- Hardening is stated per image in `topology.yaml` and was tried on the running stack; Kafka
  keeps a writable root (section 5.6).
- Every container gets 30 seconds to stop by itself; in-house services exit with code 0.
- `opa-<cell>` is kept out of the output of a foreground `docker compose up` (`attach: false`):
  it logs two lines for every request, also for its own health check.
- `networks: []` means no network at all; `port`, `routes` and `notes` in `topology.yaml` are
  for the reader only.
- The fixed subnets `10.77`, `10.78` and `10.79` must be free in Docker; a start on a machine
  where another network uses them stops with Docker's own error.
- Memory limits: a slot 1,024 MiB (Java heap 384 MB; an Ontop slot, until branch 54), the local
  model 3,584 MiB with a context of 4,096 tokens, so that the default start stays under 48 GiB.
- Test containers share a door's network instead of joining cell networks.
- The EU cell routes as if its data were real; the US cell uses the synthetic-demo allowance.
- (Branch 41) The Neo4j topology is written as a plan (section 9, `neo4j_planned` in
  `topology.yaml`) and applied branch by branch; sections 1 to 8 keep describing the rendered
  files, so the Compose files do not change in a documentation branch.
- (Branch 41) A Neo4j slot is on `<cell>-serving` only: it reads no database, so it leaves
  `<cell>-serving-db`. The steward instances are on `<cell>-steward` only; the loaders alone reach
  `record-db` over `<cell>-record-steward`, and hand the copy over as files.
- (Branch 41) New allowed calls are numbered from 103; the Ontop rows keep their numbers (until branch 54), so earlier references stay valid.
- (Branch 41) The steward loaders are Compose jobs, run after `ingest-batch-<cell>`: each batch is
  followed by a load without a standing container, so the accepted memory figure (which counts
  four steward instances and no loader) holds.
- (Branch 41) A Neo4j container's `/tmp` is executable (measured need), and the image-declared
  `/data` and `/logs` are memory file systems that stay empty.
