# Runbook

How to start, stop, reset and check the platform, and what it measured on a clean machine. Written
in branch 37 (`feat/proof-clean-run-and-runbook`), the last branch of the first build, and measured
again in branch 55 (`feat/proof-neo4j-clean-run`) after the move to Neo4j. Every figure on this page
was measured on the machine below, on 2026-12-24 (branch 37) or 2026-12-25 to 27 (branches 40 and
55); nothing on this page is an estimate.

**The machine.** 12 processors, about 63 GB of memory for Docker in branch 37 (62.7 GB as `preflight`
reads it) and 82.5 GB in branch 55, Windows 11 Enterprise with Docker Desktop (WSL 2 back end, kernel 6.6.87), Docker Engine
29.10.2, Docker Compose v5.8.1. One copy of the platform at a time unless a figure says otherwise.

## 1. Start, stop, reset

Run every command from the repository root. You need Docker (with Compose) and git, nothing else.

| What | Command |
|---|---|
| Start everything (the one command) | `docker compose up --build` |
| The same, in the background | `docker compose up --build -d` |
| Read the logins again | `docker compose logs welcome` |
| Stop, keep data, keys and builds | `docker compose down` |
| The second start (warm) | `docker compose up --build` again |
| Stop and delete everything (the only reset) | `docker compose down -v` |
| Start with the test containers | `docker compose --profile test up --build -d` |

The start is over when the job `welcome` has printed the banner (the addresses, the sixteen demo
logins with their passwords, roles, cells and working contexts, the model routes, how the sixteen
first builds ended, and the demo warning) and exited with code 0. `docker compose wait welcome`
returns 0 at that moment. Nothing logs after the banner: it stays the last block on the console.

The project name is `ifp` (in `compose.yaml`). The measurements on this page were taken with
`docker compose -p ifp-main ...` only because another copy of the platform (the demo, project
`ifp`) exists on this machine; `-p ifp-main` changes the names of containers, networks and
volumes and nothing else.

**Compose v5 and `start`.** `docker compose start <service>` fails for every service of this
project ("no such service: image-<name>"): each service depends on its image builder, which has
scale 0. To start one stopped container again, use `docker start <container>`, for example
`docker start ifp-projection-builder-eu-1`. `docker compose stop <service>` works.

## 2. The model routes

| Setting (environment of the one command) | Default | Effect |
|---|---|---|
| `IFP_LOCAL_ROUTE` | `llama` | `llama`: the local model (Qwen3-4B, llama.cpp on the processor) answers walled questions. `stub`: a fixed answer writer, for weak machines and for the barrier and browser suites |
| `ANTHROPIC_API_KEY` | empty | Empty: the hosted route says "not configured" and is never used. Set: the hosted Claude route may answer data behind no wall (the EU cell keeps walled and resident data local) |
| `IFP_HOSTED_BASE_URL`, `IFP_EGRESS_ALLOW` | `https://api.anthropic.com`, `api.anthropic.com:443` | Where the hosted route goes and the one host the egress proxy lets out. Tests point both at `fake-anthropic:8000` |

Every later `docker compose` command against a running platform must carry the same three settings
it was started with, or Compose recreates the services whose configuration changed.

Examples:

```
docker compose up --build -d                                   # default: the real local model, no key
IFP_LOCAL_ROUTE=stub docker compose up --build -d              # the stub model
ANTHROPIC_API_KEY=fake-key IFP_HOSTED_BASE_URL=http://fake-anthropic:8000 \
  IFP_EGRESS_ALLOW=fake-anthropic:8000 IFP_LOCAL_ROUTE=stub \
  docker compose --profile test up --build -d                  # the hosted path against the fake
```

**The test jobs and `--profile test up`.** `up` with the profile `test` also runs the run-once test jobs
(`e2e`, `wall-tests-<cell>`, `contract-tests-<cell>`) at once, with whatever settings the start has: with
the fake key the browser suite sees the hosted route and fails on purpose-built assertions about the
local one. Run the suites with `docker compose --profile test run --rm <job>` on a platform started
for them; do not count the exit codes of the jobs `up` started.

**The hostile agent has a profile of its own, `hostile`** (since branch 37, the owner's decision).
`agent-hostile-<cell>` answers to the name `agent-client-m001-<cell>` on that agent's network; in the
profile `test` it was started beside the real Client agent and took part of the Client turns, which
failed (found on the clean run: ACL-09 of the hosted check). Only `tests/wall/hostile.sh` (part 7 of
`tests/wall/check.sh --hostile`) starts it, after stopping the real agent, and removes it at the end.

## 3. Measured figures

### 3.0a The clean install of v1.5.0 (French and English, query plans), 2026-12-27

From `main` after the merges of branches 56a and 56b (7ec27e0), on the machine of 3.0. Started from nothing
but the downloaded models: `docker compose --profile test --profile hostile down`, every volume of the
project removed **except `ifp-main_models`** (the models are never removed; `model-fetch` checks them
against their pins), the 42 `ifp/*` images and the eight pinned third-party images removed (`neo4j` and
`pgvector` stayed: another project on the machine uses them). Then the pulls, `docker compose --profile
test build --no-cache`, and the one command with the default route and no key.

| Figure | Measured |
|---|---|
| Pulls (Kafka, llama.cpp, text-embeddings-inference; the bases are pulled by the build) | 44 s |
| The build, no cache, profile `test` | 42 in-house images in **204 s** |
| **Cold start**: the one command until `welcome` exited 0 (no model download: the models kept) | **1,040 s** (17 min 20 s); banner EU 8 of 8, US 8 of 8 live; local model ready, hosted model not configured; 106 containers |
| The welcome check at once (JWL-08 to JWL-12, the 16 logins) | all ok, 40 checks (233 s) |
| Memory in use at rest (`docker stats`) | 41,559 MiB |
| `tests/local-model/checks/stack_check.sh` | no FAIL (217 s) |
| `agents/_runtime/checks/teams/answers_check.sh` | first run 3 FAIL: `keycloak_token_invalid` in ARK-09 and ARK-14. The check signed its five persons in once at the start, and an access token lives 300 s (`accessTokenLifespan`); since branch 56b AOP-11 and ARK-09 go through the fallback of a guided run, so the check took 365 s. Fixed: each case signs its person in again. Second run **no FAIL** (485 s; ARK-09 212.5 s) |
| `contract-tests-eu`, `-us` | all hold, ok 9 each (20, 21 s) |
| audit verify, both cells | intact (EU 947 events, US 746; findings 0) |
| `sh tools/dod_check.sh` | all checks passed (19 s) |
| The browser suite (`e2e`, the real model), WEB-30 (French sign-in) and WEB-32 (a query plan) included | **53 passed, 5 skipped, 1 xfailed** (998 s) |
| The hosted path: the fake key, `--profile test up -d` with the stub route (95 s), `hosted_stack_check.sh` | all checks ok (68 ok; the US cell's cases xfail, out of scope) |
| Back to the default start (no key, no test containers) | welcome exited 0 after 76 s; 106 containers, none unhealthy |
| `PROJECT=ifp-main sh tests/wall/check.sh --hostile` on the stub route (all seven parts) | ok 310, xfail 4 (cross-region, left out) and **3 XPASS**: ALG-01 to ALG-03 still carried the mark "expected to fail until integration/phase-h", merged long ago, and passed. The mark removed (`tests/wall/app/algorithms.py`; the barrier suite's unit tests 50 passed); part 7 again: all hold, ok 31 (761 s). In all: **ok 313, xfail 4, no FAIL** (1,999 s + 761 s) |
| Back to the default route | `LOCAL_ROUTE=llama`, 106 containers, none unhealthy |

Not run on this install: the second start (unchanged by 56a and 56b; it passed on v1.4.0's clean install).
Seen in the answers check, for the owner: an off-scope question to an agent (ARK-09, a Research question
to the Risk agent; AOP-11) used to be refused; with the fallback the agent now looks it up with
`semantic_search` and answers, the rules of the barrier still held (no operation and no fact of the other
agent), but ARK-09's answer hedged ("we can infer ...").

### 3.0 The clean install of branch 55 (Neo4j only), 2026-12-27

Measured on the machine above with Docker's memory raised to 82.5 GiB (`docker info`; `preflight`:
"Docker has 82.5 GB of memory, 870.2 GB of free disk, 12 processors. The platform needs 73 GB of
memory, 30 GB of free disk and 5 processors. OK."), from `main` after the merge of branches 53 to 55.
The run started from nothing: `docker compose --profile test --profile hostile down -v` (every volume,
the downloaded models too), every `ifp/*` image and every pinned third-party image of the platform
removed, no container of the project left (`neo4j` and `pgvector` stayed: another project on the
machine uses them). Then the pulls, `docker compose --profile test build --no-cache`, and the one
command with the default route and no key.

| Figure | Measured |
|---|---|
| Pulls: the ten pinned third-party images (Kafka, Caddy, llama.cpp, text-embeddings-inference, Neo4j 5.26.35, Node, OPA, pgvector, Python, Keycloak) | 74 s in all (llama.cpp 25 s, text-embeddings-inference 17 s, Kafka 16 s, the others 2 to 3 s: layers shared with other images on the machine were not fetched again); 3.74 GB of images added |
| The build, no cache, profile `test` | 42 in-house images in **182 s**; 1.82 GB of images added. `ifp/neo4j-slot` (Neo4j, GDS and the supervisor; the slots and the steward instances) 1.18 GB, `ifp/e2e` 1.43 GB, `ifp/keycloak` 757 MB, `ifp/postgres` 691 MB, the Python images 247 to 329 MB on the shared 247 MB base |
| **Cold start**: `docker compose up --build -d`, until `welcome` exited 0 | **1,146 s** (19 min 6 s); banner EU 8 of 8, US 8 of 8 live; local model ready, hosted model not configured; 106 containers running |
| of which the model download (`model-fetch`) | 246 s |
| of which the synthetic data and the first load (`seed-data-eu`, `ingest-batch-eu`) and the two steward loaders | 2 s, 11 s, 3 s |
| of which the sixteen first builds (`first-builds-eu` and `-us` in parallel, after the models; each select, export, import, FastRP, two JVM starts, publish tests) | **833 s** (EU) and 823 s (US); 16 of 16 live |
| From nothing: pulls + build + cold start | 74 + 182 + 1,146 s = **23.4 minutes** |
| Memory in use at rest, a minute after the cold start (`docker stats`, 106 containers) | **42,706 MiB**, 57% of the 74,752 MiB ceiling |
| Memory in use at its highest (`docker stats` every 20 s, during the browser suite with the real model, section 4.1) | **46,003 MiB**, 62% of the ceiling; no container OOM-killed or restarted |
| Disk after the cold start (`docker system df -v`) | the 61 volumes of the project 16.8 GB (the models 2.6 GB, the two Kafka logs 1.1 GB each, each Neo4j instance holding a build or a copy about 0.5 GB with its preallocated transaction logs); images 5.6 GB added (3.74 pulled, 1.82 built); containers' own layers about 0.2 GB: **about 22.6 GB**, under the stated 30 GB (the build cache not counted: it grows with every rebuild until `docker builder prune`) |
| The welcome check at once after the cold start (JWL-08 to JWL-12; JWL-10 signs in all 16 printed logins) | all ok (234 s) |
| `tests/local-model/checks/stack_check.sh` (default route) | no FAIL: the slice question answered and verified in 55.0 s; ten warm turns, slowest 12.0 s (mark 30 s); local-llm-eu at its 3,584 MiB limit with the model's page cache, nothing killed (232 s) |
| `agents/_runtime/checks/teams/answers_check.sh` | no FAIL (199 s) |
| `contract-tests-eu`, `-us` | all hold, ok 9 each (19, 20 s) |
| audit verify, both cells | intact |
| `sh tools/dod_check.sh` (items 10 and 13, the runtime part included) | all checks passed: no Ontop image, container or file; every live build in a Neo4j slot (11 s) |
| No volume refused a container (JVI-07); new public keys after `down -v` (JKI-11) | 0 "permission denied" lines; the keys differ |
| **The second start**: `docker compose down` (62 s), `docker compose up -d` until welcome exits 0, then the welcome check | welcome exited 0 after 185 s; the welcome check all ok, nothing after the banner (the steward instances detached, JWL-08); audit verify intact in both cells (62 + 185 + 310 s) |
| The hosted path: the fake key, `--profile test up -d` with the stub route (134 s), then `services/llm-gateway/checks/hosted_stack_check.sh` | all checks ok (68 ok, 1 xfail for the US cell); first run 2 FAIL in the check itself: LLM-20 and LLM-24 still expected an answer from a reply without a tool call, which branch 39 refuses (`no_approved_query`); the check corrected |
| Without a key (stub route): `hosted_stack_check.sh` (LLM-16) | all checks ok: the hosted route "not configured", nothing reaches the proxy or the fake |
| Back to the default start (no key, no test profile) | welcome exited 0 after 185 s; 8 of 8 live per cell; 106 containers, none unhealthy |

Not run again on the clean install: the barrier suite and the browser suite (`e2e`). Both passed in the
gate of branches 53 to 55 on the same commits, and the browser suite again on the real model after it
(section 4.1: wall 315 ok, 4 xfail; e2e 51 passed, 5 skipped, 1 xfailed). The message of the tag v1.4.0
counts them among the clean install's results; this paragraph corrects it.

The first builds dominate the start: sixteen builds, each with two JVM starts of a Neo4j slot with GDS
(section 3.6), where the Ontop builds of branch 37 took 139 s for all sixteen. The tables 3.1 to 3.5
below are branch 37's run (Ontop), kept as its record.

**Before a demo** (owner's decision, 2026-12-27: the start time is accepted as measured): start the
platform at least 20 minutes ahead on a machine where it has never run, or after `down -v`. A second
start on the same volumes takes about 3 minutes (185 to 196 s), because every slot resumes its build
(ONT-89) and nothing is built again.

All on 2026-12-24, on the machine above, with `docker compose -p ifp-main` (section 1). The run
started from nothing: `docker compose --profile test down -v` (every volume, the downloaded models
too), every `ifp/*` image removed, no container of the project left.

These figures are a record of the first build, before drawing 07: the graph was then served by Ontop
slots and two Ontop steward endpoints per cell, which branch 54 removed. Where a row below names
Ontop, it records that run. Today the builds are served by the Neo4j slots (10 per cell, 2,048 MiB
each) and the steward route by four Neo4j steward instances per cell (1,152 MiB each); their measured
figures are in 3.6, and branch 55 measures the whole default start again (`docs/plan/delivery-plan.md`).

### 3.1 Images

**Third-party images**, pulled by `docker pull` before the build (each alone, one after the other).
Since branch 39 every one is pinned by digest (`docs/contracts/topology.yaml`, `images.third_party`
and `images.base_images`); a build pulls exactly those digests, whatever the tag names today:

| Image | Size | Pull time |
|---|---|---|
| `python:3.13-slim` (base of every in-house Python image) | 179 MB | 7 s* |
| `node:26-alpine` (build stage of the web application only) | 253 MB | 2 s* |
| `quay.io/keycloak/keycloak:26.8.4` | 751 MB | 12 s* |
| `pgvector/pgvector:1.0.0-pg18` (base of `ifp/postgres`) | 690 MB | 3 s |
| `openpolicyagent/opa:1.23.3` | 96 MB | 1 s |
| `caddy:2.11` (base of `ifp/edge`, `ifp/api-door`) | 92 MB | 3 s |
| `ontop/ontop:5.5.0` (pinned by digest; base of `ifp/ontop`) | 312 MB | 2 s |
| `apache/kafka:4.4.0` | 705 MB | 17 s |
| `ghcr.io/ggml-org/llama.cpp:server` (pinned by digest) | 1,249 MB | 28 s |
| `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10` | 940 MB | 19 s |
| **all ten** | **5,267 MB** | **96 s** |

\* A first build attempt had already fetched part of these three layers a minute before (it
stopped on the web build, see the note below), so their times are lower than on a machine that never
had them. The browser tests' scripted-browser checks also pull `mcr.microsoft.com/playwright`
(not part of the platform).

**In-house images**: `docker compose --profile test build --no-cache` built all 42 (35 of the
default start, 7 more of the profile `test`) in **201 s** (Compose builds in parallel; the Python
packages and the browser of `ifp/e2e` are downloaded during the build). Sizes as `docker images`
shows them:

| Image | Size | Image | Size |
|---|---|---|---|
| `ifp/python-base` | 247 MB | `ifp/agent-runtime` and the 5 agents, `ifp/agent-hostile` | 266 MB each |
| the 27 other in-house Python images | 247 to 270 MB each (`ifp/llm-gateway` 303 MB, `ifp/portal` 329 MB) | `ifp/e2e` (test) | 1.43 GB |
| `ifp/postgres` | 691 MB | `ifp/keycloak` | 756 MB |
| `ifp/ontop` | 432 MB | `ifp/edge` / `ifp/api-door` | 164 / 161 MB |
| `ifp/opa` | 96 MB | | |

The in-house Python images share the 247 MB base, so the 42 images add only about **1.7 GB** to
the disk (`docker system df`: 11.39 GB before the build, 13.09 GB after, the third-party images
already pulled).

Note on the clean build: the first no-cache attempt stopped after 60 s in the web build of
`ifp/edge` (`Unable to resolve @typescript/typescript-linux-x64`): `npm ci` skips an optional
platform package whose download fails, without an error. The second attempt, same files, built
everything. If it happens, run the build again.

### 3.2 Disk

| What | Measured |
|---|---|
| Third-party images | 5.3 GB |
| In-house images (42, shared layers counted once) | 1.7 GB |
| Build cache added by the no-cache build | 1.75 GB (22.03 GB before, 23.78 GB after) |
| Volumes after the first start (29) | 5.9 GB: the models 2.7 GB (2,631 MB downloaded), the two Kafka logs 2.2 GB, the thirteen databases 1.0 GB, the rest under 1 MB |
| Containers' own layers (102 running) | about 0.2 GB |
| **Total** | **about 14.6 GB** |

The stated minimum of 30 GB of free disk for Docker (design 7.9) is confirmed with room to spare;
images, cache and volumes grow with every rebuild until `docker builder prune` (Docker's own
command, never run by the platform).

### 3.3 Memory

The memory limits of the default start add up to exactly 49,152 MiB (48 GiB), the global part and
two cells (102 standing containers; `docs/contracts/topology.yaml`). In use, as `docker stats`
reports it (page cache of files not counted):

| Moment | Sum over the 102 containers | Largest |
|---|---|---|
| At rest, right after the first start (default route: the real local model loaded in both cells) | **18,770 MiB** (38% of the limits) | `local-llm-us` 3,224 and `local-llm-eu` 2,881 of 3,584; `keycloak` 698 of 1,024; `embedding-us` 458 of 768; each Kafka about 365 of 512; each Ontop endpoint that holds a build (8 slots and 2 steward endpoints per cell) 306 to 352 of 1,024; an idle slot runs no Java |
| During answers (the ten slice turns of LLC-10; the 57 browser cases with the real model) | at most **19,575 MiB** | `local-llm-us` 3,468 and `local-llm-eu` 3,007 of 3,584; the browser job `e2e` 321 of 2,048; `portal-eu` 73 of 320; `ask-service-eu` 63 of 256; `llm-gateway-eu` 48 of 256; an agent container 69 of 128; `edge` 51 of 64 |

`local-llm-eu` (cgroup `memory.peak`, the memory-mapped model file's page cache included) reached
its limit of 3,584 MiB during the ten turns; the kernel took page cache back 1,161 times, nothing
was killed (`oom_kill` 0), no restart. Java runs in the 8 slots that hold a build and the 2 steward
endpoints of each cell (300 to 352 MiB each, 20 in all, ONT-22); the 2 idle slots per cell hold only
their supervisor (41 MiB). So the platform runs in about 19 GiB of the 48 GiB of
limits; with `IFP_LOCAL_ROUTE=stub` the two models (about 6 GiB) are idle.

### 3.4 Start times

| Start | Measured |
|---|---|
| **Cold start**: `docker compose up --build -d` with no volume, images already built (3.1), default route, no key; until `welcome` exited 0 | **518 s** (8 min 38 s): 57 s for Compose's build pass (all layers cached), then 461 s for the start |
| of which the model download (`model-fetch`, 9 files, 2,631 MB) | 282 s (about 9.3 MB/s) |
| of which the synthetic data (`seed-data-<cell>`) and the first load (`ingest-batch-eu`: 20 products, 4,038 rows read, 4,033 accepted, 5 planted bad rows refused) | 2 s and 17 s |
| of which the sixteen first builds (`first-builds-eu` and `-us` in parallel, after the embedding model was there) | **139 s**; 16 of 16 live |
| From nothing on a new machine: pulls + build + cold start | about 96 + 201 + 518 s = **13.6 minutes** |
| **Warm start**: `docker compose down` (76 s), then `docker compose up --build -d` again; until `welcome` exited 0 | **342 s** (5 min 42 s): about 60 s for the cached build pass; the models kept, the first builds "already live" (19 s). The same with the stub route later: `down` 52 s, start 261 s |
| A start with clean volumes but the models kept (stub route) | 371 s and 356 s (two runs) |

Most of a warm start is the services' own start (Keycloak, the thirteen databases, the Ontop
endpoints loading their mappings), not data work.

### 3.5 The local model (Qwen3-4B Q4_K_M, llama.cpp on 4 of the 12 processors)

| Figure | Measured | The owner's mark |
|---|---|---|
| The first answer after a start (the model reads its instructions for the first time), slice question, whole turn | 57.9 s | reported, not judged |
| Warm answers: ten slice turns in a row, whole turn (question to `done`) | **9.1 s** mean, **10.2 s** slowest | 30 s: **met** |
| The first question to each other agent (its own instructions not cached yet), whole turn | 25 to 35 s (Client 30.6, Research 34.9 and 25.1, Risk with a Research question 31.8) | (see the report: decision for the owner) |
| The model alone (L3), the slice answer the first time the server sees that prompt | 30.9 s (1,076 tokens in at 21.1 per second, 57 out at 5.7 per second) | reported, not judged since branch 37 |
| The model alone (L3), ten slice answers in a row | 11.1 s mean, 12.5 s slowest | |
| LLC-04: correct answers over the 12 Risk test questions (every figure in the facts, every citation a shown fact) | **0.75** | 0.75: **met** (at the mark) |
| LLC-03: well-formed tool calls (model mode) / the expected operation | 1.00 / 0.88 (8 questions, 0 malformed) | recorded |
| Loading: health 200 / container healthy after the start | 2.4 s / 14 s | |
| The browser suite with the real model (57 cases, both cells) | 747 s (12.5 minutes; 128 to 263 s with the stub) | |

The local route plans in `guided` mode: the routing entry of the question chooses the operation,
the model writes the answer from the facts. See `docs/design/left-out.md` 6 for what the 4B model
does not do.

### 3.6 Neo4j measured (branch 40)

Measured on 2026-12-25 on the same machine, with `sh deploy/images/neo4j-slot/measure/run.sh`: the
throw-away project `ifp-t40` only, no published port, one thing at a time, while `ifp-main` was
running beside it (about 19 GB in use). Image `ifp/neo4j-slot`: Neo4j 5.26.35 Community and GDS
2.13.16 (`deploy/images/neo4j-slot/`). Every figure is the slowest or largest of three runs; the
cases, the data and every run are in `deploy/images/neo4j-slot/TESTPLAN.md`. What the figures mean
for the limits and the host is in `docs/contracts/topology.md` 7.1 (a proposal for the owner).

**One slot at `build_row_cap`**: a synthetic build of 50,000 rows shaped like the Risk projection
(17,978 nodes, 32,022 relationships), heap 768 MiB, page cache 64 MiB, limit 2,048 MiB, 4 CPUs.

| Figure | Measured |
|---|---|
| Import (`neo4j-admin database import full`, sorted CSV; 4 threads / 1 thread, which fact 5 needs) | 9.7 s / 10.5 s |
| First start, until the first answered query | 23.8 s (29.7 s once in three more loads) |
| Constraints and indexes online | 1.7 s |
| FastRP written at load (native projection, 256 dimensions, concurrency 1) | 3.1 s |
| Stop | 10.6 s |
| The read-only restart (the second JVM start) | 22.4 s |
| The whole load sequence, import to ready | 74 s (85 s with that slow start) |
| Memory at the peak (cgroup, load and every algorithm) | **1,689 MiB**; at rest after the load 1,547 MiB |
| of which: heap (pre-touched) / metaspace and symbols (GDS) / GC, class, code, threads / page cache | 768 / 397 / 170 / 29 MiB (the server JVM: 1,394 MiB committed) |
| of which: the boot loader JVM that `neo4j console` keeps beside the server | 156 MiB |
| The store with its indexes (what the page cache needs) | 33 MiB |
| The per-request projection (Cypher aggregation, 9 relationship types with `weight`, undirected) | 328.6 MiB, built in 4.6 s |
| Louvain / Leiden / WCC on it, concurrency 1 | 2.0 / 1.3 / 1.6 s |
| BFS / Dijkstra / Yen (k = 3) | 0.2 / 0.3 / 0.4 s |
| Jaccard (one issuer against 1,500) / cosine on FastRP (one holding against 9,786) | 1.1 / 0.8 s |
| Heap 512 MiB instead of 768 | the load passes; the per-request projection fails: Java heap OutOfMemoryError |

**One steward instance with the demo record** (the all-walls copy from the repository's seeded
generators: 513 nodes, 1,010 relationships; no GDS; heap 512 MiB, page cache 64 MiB):

| Figure | Measured |
|---|---|
| Import / first start / read-only restart / the whole load | 9.9 / 10.0 / 9.2 / 44 s |
| Memory at the peak | **944 MiB** (server JVM 809 MiB committed, boot loader 131 MiB) |
| Free-form read-only queries (counts, 1 to 4 supply steps, a search over every property, the whole copy streamed) | 0.29 to 0.69 s each |

**An idle spare** (no Java, no supervisor yet): 0.6 MiB. **Without the boot loader** (the
server's own command line): a slot 1,548 MiB, a steward instance 839 MiB. **Disk**: each instance
preallocates 257 MiB of transaction logs.

GDS adds about 13 s to every start of a slot (23.8 s against 10.0 s for a steward instance). A
slot that has not finished loading is not served (drawing 07, step 7), so a build takes 74 to
85 s from the import to ready at the cap.

**On the running platform (branch 55, the demo data)**, measured on `ifp-main` during the run of
section 4.1:

| Figure | Measured |
|---|---|
| A build from its request to live (select, export, import, FastRP, two JVM starts, publish tests, switch), the registry's `live_at - created_at` | 88 to 143 s per build (the 16 standing builds and 3 requested builds of EU; Research EU public the slowest) |
| Memory of a slot holding a build (cgroup `memory.peak`, the whole run) | 1,816 to 1,895 MiB of 2,048; an idle spare 48 MiB |
| Memory of a steward instance (the same) | an active copy 1,029 to 1,041 MiB of 1,152; a standby 44 MiB until it loads |
| Traversals answered (the audit trail's `duration_ms` of `query.closed`, the whole call with policy and audit) | supplier reach 50 to 117 ms; customer reach 46 to 64 ms |
| Algorithms answered (the same) | communities 14 to 1,197 ms (38 calls, mean 264 ms); supply paths 179 to 201 ms; similar by neighbours 65 to 68 ms; similar by embedding 72 to 92 ms |
| Memory in use, the whole platform, at the end of the gate | 44,623 MiB in 106 containers (60% of the 74,752 MiB ceiling); no container OOM-killed or restarted |

## 4. Checks after a start

Run the welcome check first, before anything else touches the platform (JWL-08 reads the console as
a person sees it), and keep the browser closed meanwhile:

```
sh services/welcome/checks/stack_check.sh            # COMPOSE="docker compose -p <project>" for another name
```

Two checks spend the same day's quota and cannot both pass on one set of volumes on one day: the
build-on-request check (`services/ask-service/checks/build_on_request_check.sh`) uses all three of
rob.risk's builds of the day and needs both spare slots idle; the e2e suite with `E2E_GATE=true`
(WEB-14's "Build one") uses one of rob.risk's builds and leaves that build live in a slot for 24 hours.
Run them on separate fresh volumes (the P1 merge gate did: the build check after the welcome check on
the first set, then the e2e suite with `E2E_GATE=true` first on a second set: 52 passed, 4 skipped,
1 xfailed).

Then the checks of the elements. The run of branch 55 (Neo4j only, after branch 54 removed Ontop) comes
first; the tables of branch 37's clean run (Ontop) follow it as the record of that run. The commands are
as in each script's header; `COMPOSE="docker compose -p ifp-main"` here.

### 4.1 The run of branch 55 (Neo4j only), 2026-12-26 and 27

**With the stub** (`IFP_LOCAL_ROUTE=stub`), after a start with clean volumes (the models kept), then
ATR-05 on the real model, then the stub again:

| Check | Result | Time |
|---|---|---|
| the start: `IFP_LOCAL_ROUTE=stub docker compose up --build -d`, volumes removed except the models | welcome exited 0; banner EU 8 of 8, US 8 of 8 live; 106 containers running | 1,020 s |
| `services/welcome/checks/stack_check.sh` (first) | all ok | 234 s |
| `agents/_runtime/checks/teams/stack_check.sh` | no FAIL (JFB-06: 8 assigned, 2 idle per pool) | 317 s |
| `bash services/registry-api/checks/stack.sh` | all checks ok | 41 s |
| `services/ask-service/checks/build_on_request_check.sh` | all ok | 214 s |
| `ONLY_ATR05_BUILD=1 sh services/tick-ingest/checks/stack_check.sh` (real model) | no FAIL | 133 s |
| `deploy/images/edge/checks/stack_check.sh` | all ok | 986 s |
| `bash deploy/images/edge/checks/s1_browser.sh`; `portal/web/checks/slice_browser.sh`; `history_browser.sh` | all ok | 92, 9, 12 s |
| the slice checks of `portal/api`, `ask-service`, `agents/_runtime`, `query-api` | all ok | 28, 11, 5, 8 s |
| `IFP_PROJECT=ifp-main sh deploy/images/keycloak/tests/stack.sh` | all checks hold | 30 s |
| `portal/api/checks/history_check.sh` | all ok | 23 s |
| `services/tick-ingest/checks/stack_check.sh` | no FAIL | 202 s |
| the skeleton checks | all hold | 150 s |
| `docker compose --profile test run --rm e2e` | 51 passed, 5 skipped, 1 xfailed | 127 s |
| the DBO cases | all ok | 175 s |
| `docker compose --profile test run --rm contract-tests-eu`, then `-us` | all hold, ok 9 each | 20, 17 s |
| `PROJECT=ifp-main sh tests/wall/check.sh --hostile` (all seven parts) | all hold: ok 315, xfail 4 (cross-region, left out) | 1,918 s |
| the ONT-21 check | no FAIL | 44 s |
| audit verify, both cells | intact (EU 5,045 events, US 2,496; findings 0) | - |

**With the default route (the real local model, no key)**, on the same volumes:

| Check | Result | Time |
|---|---|---|
| `tests/local-model/checks/stack_check.sh` (LLC, LLM-32, ARK-12) | no FAIL; the slice question answered and verified (73.0 s); ten turns all answered, 8.0 to 10.4 s (mark 30 s); local-llm-eu peak 2,425 of 3,584 MiB, oom_kill 0 | about 400 s |
| `agents/_runtime/checks/teams/answers_check.sh` | no FAIL; first questions 9.3 to 35.0 s | 194 s |
| `CASES=no_model_permitted sh tests/e2e/checks/web15_refusals.sh` | all ok | 40 s |
| `services/oversight-service/checks/stack_check.sh` | all ok | 18 s |
| audit verify, both cells | intact (EU 5,391 events, US 2,661; findings 0) | - |
| `docker compose --profile test run --rm e2e` (both cells; WEB-12: all 20 people ask their agent, the real model) | 51 passed, 5 skipped, 1 xfailed | 831 s |
| **the second start (definition of done, item 12)**: `docker compose down`, `docker compose up -d`, until welcome exits 0 | live builds identical before and after (17); every slot resumed its build (17 `slot_resumed`, ONT-89); public keys unchanged (JKI-10); audit verify intact in both cells (EU 6,269 events, US 3,199) | 56 + 192 s |
| the welcome check after that start | JWL-08 FAIL: the steward instances load their copy again (about 220 s) and wrote their `steward_load_ready` line after the banner; fixed (`attach: false`, as the slots) and passed on the clean install (section 3.0) | 312 s |

The four steward instances per cell, read by `docker stats` during the run: each active copy 996 to
1,024 MiB of its 1,152 MiB limit, at rest and after the barrier suite alike; each standby 39 MiB until it
loads (allwalls-b loaded during the run, 1,004 to 1,020 MiB).

**Found by the run of branch 55 and fixed in it**

| Found | Cause | Fix |
|---|---|---|
| Every Research build failed its publish tests (`research-q22`): 11 rows judged against 10 | the builder judged the rows a compiled template reads (its limit plus one, to see a cut answer) where the query API cuts them to the limit | the builder cuts the rows to the template's limit before it judges them (BLD-40) |
| The welcome check failed JWL-08: the steward instances wrote Neo4j notification warnings every 30 s | the steward driver kept server notifications on, as the slot supervisor does not | the steward driver opens with notifications off |
| After `compose up` recreated the slot containers, every slot stayed `assignment_invalid` and no view answered | a loaded slot's `export/` is deleted after the load (projection-builder 9n), so a restarted container could not check its assignment again | the slot keeps a resume marker and a restart resumes the loaded build (ONT-89) |
| The barrier suite failed NW-13 and NW-17 on `neo4j-steward-b-*` | the standby's sub-path is empty until the next batch: a test defect | an empty `b/` passes; an empty `a/` still fails (NW-13) |
| After the second start the welcome check failed JWL-08: the four steward instances of each cell wrote a line after the banner | on a second start the builds are already live, so `welcome` finished before the steward instances had loaded their copies again; their ready line went to the console | the steward instances are kept out of the foreground output (`attach: false` in `topology.yaml`, as the slots) |
| The model check failed while the machine slept for 5 h 40 min in its middle (sign-in tokens expired) | the host, not the platform | none needed: the same check passed on the same stack after the wake |

### 4.2 The clean run of branch 37 (Ontop), 2026-12-24

What ran on the clean run of branch 37, in this order, with its result and time:

**With the default route (the real local model, no key)**, right after the cold start:

| Check | Result | Time |
|---|---|---|
| `services/welcome/checks/stack_check.sh` (first) | all ok (40), banner 8 of 8 / 8 of 8 | 213 s |
| `tests/local-model/checks/stack_check.sh` (LLC, LLM-32, ARK-12) | no FAIL, 59 ok | 216 s |
| `tests/local-model/checks/l3.sh` (the model alone) | LLC-04 0.75 pass; LLC-05 failed at 30.9 s with the old single answer (section 3.5) | 728 s |
| the same after the timing change (on the stub stack, beside the barrier suite's part 7) | no FAIL: LLC-04 0.75; LLC-05 first answer 45.2 s (reported), warm answer 11.8 s (mark 30 s); ten answers 13.5 s mean, 28.2 s slowest (the machine busy with part 7) | 977 s |
| `agents/_runtime/checks/teams/answers_check.sh` (ACL-11, ARS-11, ARS-14, ARK-09, ARK-14, AOP-11, ATR-09, ATR-10) | no FAIL; audit verify intact | 230 s |
| `docker compose --profile test run --rm e2e` (both cells; WEB-12: all 20 people ask their agent) | 51 passed, 5 skipped, 1 xfailed | 767 s |
| `ONLY_ATR05_BUILD=1 sh services/tick-ingest/checks/stack_check.sh` | no FAIL; the series_at half an expected failure (open point) | 24 s |
| `sh tests/e2e/checks/web15_refusals.sh` (view too stale, feed not running, not recorded) | all ok | 158 s |
| `sh services/oversight-service/checks/case23_check.sh` | all ok; the gate on again | 36 s |
| the second start: `docker compose down`, the one command again, the welcome check, audit verify | data, keys, builds kept; **two defects found and fixed** (below); welcome check FAIL (JWL-08), audit verify `broken` in both cells | 76 + 342 + 226 s |

**With the stub** (`IFP_LOCAL_ROUTE=stub`), after a start with clean volumes (the models kept):

| Check | Result | Time |
|---|---|---|
| the start: `IFP_LOCAL_ROUTE=stub docker compose up --build -d`, volumes removed except the models | welcome exited 0 | 371 s |
| `services/welcome/checks/stack_check.sh` (first) | all ok (40) | 209 s |
| `PROJECT=ifp-main sh tests/wall/check.sh --hostile` (all seven parts) | all hold: ok 230, xfail 4 (cross-region, left out) | 1,555 s |
| `docker compose --profile test run --rm contract-tests-eu`, then `-us` | all hold, ok 9 each | 18 s each |
| `docker compose --profile test run --rm e2e` | 51 passed, 5 skipped, 1 xfailed | 125 s |
| `agents/_runtime/checks/teams/stack_check.sh` | 204 ok, 1 FAIL: JFB-06 counted 9 assigned slots in EU, because the hostile run had left a requested build live (24 hours); passed on fresh volumes (below) | 308 s |
| `deploy/images/edge/checks/stack_check.sh` (EDG-16 counted) | all ok | 960 s |
| `bash deploy/images/edge/checks/s1_browser.sh` | all ok | 94 s |
| `bash portal/web/checks/slice_browser.sh` | all ok | 9 s |
| `bash portal/web/checks/history_browser.sh` | all ok | 12 s |
| the slice checks of `portal/api`, `ask-service`, `agents/_runtime`, `query-api` | all ok | 32, 13, 6, 8 s |
| `IFP_PROJECT=ifp-main sh deploy/images/keycloak/tests/stack.sh` | 2 passed | 38 s |
| `portal/api/checks/history_check.sh` | all ok | 24 s |
| `services/tick-ingest/checks/stack_check.sh` | no FAIL | 225 s |
| `services/ask-service/checks/build_on_request_check.sh` | needs both spare slots; one held by the hostile run's build; passed on fresh volumes (below) | 4 s |
| `services/session-service/checks/stack.sh` | no FAIL (SES-17, SES-18 xfail with their reasons) | 5 s |
| `tests/local-model/checks/stack_check.sh` (stub: LLC-12) | no FAIL | 33 s |
| `services/llm-gateway/checks/hosted_stack_check.sh` without a key (LLM-16: "not configured") | all ok | 24 s |
| `ACL08=1 sh services/oversight-service/checks/stack_check.sh` (last: it destroys a key) | all ok | 34 s |
| the hosted path: the fake key, `--profile test up --build -d` (83 s), then `hosted_stack_check.sh` | all checks ok (68 ok); first try: ACL-09 failed (the hostile agent, see section 2) and step 3 hung (fixed) | 125 s |

**With the stub on fresh volumes again** (the models kept; no key, no test profile), after the fixes:

| Check | Result | Time |
|---|---|---|
| the start, then the welcome check | welcome exited 0 after 356 s; all ok (40) | 246 s |
| `agents/_runtime/checks/teams/stack_check.sh` | no FAIL (JFB-06: 8 assigned, 2 idle per cell) | 317 s |
| `services/ask-service/checks/build_on_request_check.sh` (rob.risk's builds) | all ok | 67 s |
| `WALL_PARTS=7 sh tests/wall/check.sh --hostile` (the hostile agent with its own profile `hostile`) | all hold, ok 28; `agent-hostile-eu` removed after | 718 s |
| **the second start (definition of done, item 12)**: `docker compose down` (52 s), the one command again (welcome exited 0 after 261 s), the welcome check | all ok (40): nothing after the banner (the steward fix holds); live builds (9 EU, 8 US), keys and record rows kept, audit verify EU intact | 52 + 261 + 235 s |
| audit verify US after that start | `broken`, 8 findings: one session's close had reached the trail just before the stop while its commit had not; audit refused it ever after (409) and the first fix stopped the whole sweep at it. Fixed (one failing close holds back no other; given up after 30 minutes); `session-service` rebuilt in place: **intact** in both cells | - |

**Found by the clean run and fixed in branch 37**

| Found | Cause | Fix |
|---|---|---|
| After the second start `audit-service ... verify` said `broken`: 6 `unclosed_opened` per cell (`session.opened` without its close) | `session-service` has no start-up dependency on `audit-service` and was up about 76 s earlier; its expiry sweep closed the sessions that expired while the platform was down, committed the close and lost `session.closed` (`close_not_audited`), never to be written again | `session-service`: the sweep closes an expired session only once its event is stored; until then it stays open (it gives no access) and the next sweep, once a minute, closes it. The next second start showed the other half: a close already in the trail (the stop fell between event and commit) is refused ever after, so one failing close holds back no other and is given up 30 minutes after the session expired. L1 tests and L2 pass; verified on the stack |
| After the second start the welcome check failed JWL-08: the four steward Ontop endpoints wrote lines after the banner | On a second start the first builds are already live, so `welcome` finished about 20 s before the steward endpoints had loaded their mappings; their refused health probes (503) are logged | `welcome` waits for `ontop-steward-<cell>` and `ontop-steward-allwalls-<cell>` to be healthy (`docs/contracts/topology.yaml`, rendered again) |
| The first no-cache build stopped in the web build of `ifp/edge` | `npm ci` skipped an optional platform package of TypeScript whose download failed, without an error | none needed: the second attempt built; noted in 3.1 |
| The local model's L3 timing (LLC-05) failed the owner's 30 s mark at 30.9 s | it timed the first time the server read the whole slice prompt, which the owner's rule does not judge after a start | the phase asks twice and judges the warm answer, as the L4 check does; whether the first answer per prompt should count is a point for the owner (`docs/design/left-out.md` 6 item 15) |

## 5. Troubleshooting

| What you see | What to do |
|---|---|
| `Bind for 127.0.0.1:8080 failed: port is already allocated` (or 8081, 8082, 8090, 8091) | Another program holds that port on this machine (often a second copy of the platform). Stop it, or stop the other copy with `docker compose -p <its project> down`, then run the one command again. The platform publishes exactly these five ports, all on 127.0.0.1 |
| `docker compose start <service>` fails with "no such service: image-..." | Use `docker start <container>` (section 1) |
| `preflight` prints a warning about memory, disk or processors | The start goes on; the warning says what may go wrong. **Memory:** give Docker at least the figure the warning names (73 GB by default, the host figure of branch 54): Docker Desktop, Settings > Resources > Memory, Apply & restart, then run the one command again. `IFP_LOCAL_ROUTE=stub` (section 2) leaves the local model out and saves its memory. **Disk:** free space, or raise the disk limit in Settings > Resources; give Docker at least 30 GB of free disk. **Processors:** give Docker at least 5 (Settings > Resources > CPU limit); with fewer, the Neo4j slots and the local model share processors and answers that run a graph algorithm are slower. The figures measured in branch 37 are in section 3 |
| `welcome` waits for a long time on a first start | It waits for the model download (2.6 GB) and the sixteen first builds. Follow `docker compose logs -f model-fetch first-builds-eu first-builds-us` |
| The banner says a view failed | `docker compose logs first-builds-eu` names the build and its failure code; the sign-in works regardless. `docker compose down` and the one command again retry only what is missing |
| A question ends "The view is too old for this agent" | The view is older than the agent's contract allows (168 hours); the builder refreshes standing views every hour once they are 84 hours old. Check that `projection-builder-<cell>` runs |
| A question ends "No language model is permitted ... or the permitted one is not running" | `docker compose ps local-llm-eu opa-eu llm-gateway-eu`: all must be healthy; on a weak machine start with `IFP_LOCAL_ROUTE=stub` |
| The first answer after a start takes about a minute | Expected with the local model: the model reads its instructions for the first time. Later answers of the same agent take about 10 seconds (section 3) |
| Something is wrong and you want to start from nothing | `docker compose down -v`, then the one command. This deletes every volume, the downloaded models too |
| After switching the portal to French, Keycloak's sign-in page stays in English (an install started before branch 56a) | Keycloak imports the realm only into an empty identity database, so an older install keeps the realm without French. Reset Keycloak's own volume and start it again: `docker compose stop keycloak identity-db`, `docker compose rm -f keycloak identity-db`, `docker volume rm <project>_identity-db-data` (for example `ifp-main_identity-db-data`), then the one command. The sixteen demo users come back from the realm file; only Keycloak's sessions are lost, so everyone signs in again (`deploy/images/keycloak/README.md`: the realm is changed by changing its sources and resetting the volumes) |
| Docker Desktop's licence | Larger organisations need paid seats (Docker's terms); see `docs/design/left-out.md` 6 item 13 |
