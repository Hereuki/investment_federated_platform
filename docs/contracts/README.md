# Contracts: read this first

This folder holds the contracts of the platform: the exact agreements between its parts. A
contract says what one part offers and what the other part may rely on - paths, fields, status
codes, table columns, file names. Two people who never talk to each other must be able to build
the two sides of any call from these files alone.

The contracts are binding. Code that disagrees with a contract is wrong, or the contract is
changed first, in the same branch. A contract never describes how a service works inside.

## 1. The platform in one page

The platform answers investment questions from one shared knowledge graph. The record stays in
PostgreSQL tables. Until branch 54 the graph is *virtual*: a translator (Ontop, until branch 54)
reads the build tables as a graph. Drawing 07 (decided 2026-12-25, `docs/design/decisions.md` 4a)
replaces it, one agent at a time from branch 47: each live build is loaded into its own Neo4j
instance (a *Neo4j slot*), and the steward route reads two steward copies of the record in Neo4j.
Five AI agents (Research, Risk, Client, Trading, Ops) each see only their own cut of that graph.

Three kinds of limit are enforced in several independent places:

- **Walls.** An information barrier around one client mandate or one restricted list. A person,
  and the agent working for that person, sees only what lies behind the walls of the working
  context they chose, plus what lies behind no wall.
- **Regions.** The platform runs as two *cells*, EU and US. Data that is resident in a region
  never leaves its cell.
- **Time.** Every answer is true for a stated pair of times: the date in the world, and what was
  known by then.

The path of a question:

1. A person signs in (Keycloak), opens a cell's portal and picks a working context.
2. The portal passes the question to `ask-service`. It obtains a session bound to one agent, one
   wall scope, one region and one time pair, and starts that agent's container.
3. The agent may do two things only: ask the LLM gateway for the next step, and call approved
   operations of the query API.
4. The query API reads a *build* (a prepared cut of the graph for exactly that agent, wall
   scope, region and time pair) and returns signed *envelopes* of facts.
5. The gateway lets the language model see only those envelopes. The final answer cites them.
6. Every step is written to a tamper-evident audit trail before and after it happens.

The four enforcement points, named EP1 to EP4 everywhere:

| Point | Where | What it enforces |
|---|---|---|
| EP1 | ingestion (`ingest-batch`, `tick-ingest`) | every row gets a wall tag and a residency tag, or is rejected |
| EP2 | `projection-builder` | a build contains only rows of its wall scope and region |
| EP3 | the query API | only approved operations, only for an open session, only on the right build |
| EP4 | `llm-gateway` | which language model may receive which data, and what it may be shown |

## 2. The files

Shared contracts. Read them in this order.

| File | Settles |
|---|---|
| `README.md` | this index, the fixed conventions, what every HTTP API shares, the glossary |
| `topology.yaml` | the single source for what runs: services, images, networks, volumes, memory limits, start-up order, the complete list of allowed calls, the wiring variables of each service |
| `topology.md` | the same in words: one table per zone, the start-up order, the allowed calls |
| `tokens.md` | every credential: service assertion, Keycloak token, session token, signed envelope, approval record, per-build database credentials and the Neo4j slot's assignment, demo secrets; the helper functions of `libs/ifp_common` |
| `data-model.md` | every database: roles and rights, tables and columns, the record-table pattern, row-level security, the point-in-time rule, the build schema, the audit trail |
| `generated-layout.md` | the source files teams write (ontology, data products, agents, policy, systems) and the files the compiler generates from them; the compiler's commands |
| `demo-world.md` | the synthetic world: walls, wall scopes, standing builds, demo users, data products, planted cases with exact ids and expected results, test questions |

Service contracts are in the folder `api/`. A file is named after what it describes; several
small jobs share one file. Section 6 says what such a file must contain. The table maps every
service and job of `topology.yaml` (named without the cell suffix) to its contract.

| Service or job | Zone | Contract |
|---|---|---|
| `session-service` | access | `api/session-service.md` |
| `registry-api` | access | `api/registry-api.md` |
| `catalog-api` | access | `api/catalog-api.md` |
| `ask-service` | access | `api/ask-service.md` |
| `query-api`, `steward-query`, `systems-query`, `xregion-query` (one image, four modes) | access, steward, systems, xregion | `api/query-api.md` |
| `llm-gateway` (and the test server `fake-anthropic`) | access | `api/llm-gateway.md` |
| `llm-egress` | access | `api/llm-egress.md` |
| `local-llm` (third-party image, used through the gateway only) | access | `api/llm-gateway.md`, section 7 |
| `opa` (decision inputs and results) | access | `api/opa-policy.md` |
| `agent-<agent>-<scope>` (the run protocol between `ask-service`, the agent and the gateway) | agent | `api/agent-runtime.md` |
| `projection-builder` | serving | `api/projection-builder.md` |
| `ontop-slot-<nn>`, `ontop-steward`, `ontop-steward-allwalls` (the supervisor; until branch 54) | serving, steward | `api/ontop-supervisor.md` (until branch 54) |
| `neo4j-slot-<nn>`, `neo4j-steward-a`, `neo4j-steward-b`, `neo4j-steward-allwalls-a`, `neo4j-steward-allwalls-b` (the Neo4j supervisor, slot mode and steward mode; from branch 44 and 46) | serving, steward | `api/neo4j-supervisor.md` |
| `steward-loader-ro`, `steward-loader-allwalls` (from branch 46) | steward | `api/jobs.md` |
| `embedding` | serving | `api/embedding.md` |
| `first-builds` | serving | `api/jobs.md`, section 5 |
| `ingest-batch` | record | `api/ingest.md`, part A |
| `seed-data`, `ref-publish` | record, bootstrap | `api/ingest.md`, part B |
| `kafka` (the topic and the tick message), `tick-replay`, `tick-ingest`, `live-db` | stream | `api/stream.md` |
| `oversight-service` | steward | `api/oversight-service.md` |
| `api-door` | systems | `api/api-door.md` |
| `sample-system` | systems | `api/sample-system.md` |
| `audit-service` (with the audit event format) | audit | `api/audit-service.md` |
| `audit-anchor` | audit | `api/audit-service.md`, section 9 |
| `portal`, `portal-migrate` (the API the React pages call) | portal | `api/portal.md` |
| the React application served by `edge` | portal | `api/web.md` |
| `edge` | edge | `api/edge.md` |
| `keycloak` (the realm, its clients and demo users) | identity | `api/keycloak-realm.md` |
| `preflight`, `volumes-init`, `keys-init`, `model-fetch`, `welcome` | bootstrap | `api/jobs.md`, sections 1 to 4 and 6 |
| `python-base`, `agent-runtime` (jobs that only build a base image) | bootstrap | `topology.md`, section 2 ("How the base images are built first") |
| `xregion-broker` | xregion | `api/xregion-broker.md` |
| the databases (`record-db`, `serving-db`, `platform-db`, `audit-db`, `portal-db`, `live-db`, `identity-db`) | several | `data-model.md` |
| test containers (`e2e`, `wall-tests`, `contract-tests`, `agent-hostile`) | test | the "Test plan" section of each contract; wiring in `topology.yaml` |

`CHANGES-AFTER-REVIEW.md` lists what the review of these contracts found and what was changed.

**Neo4j replaces the virtual graph (branch 41).** The contracts describe the target of drawing
07 and the migration states (two engines and two slot pools side by side, delivery plan phase
H). Whatever names Ontop, SPARQL, `.rq` files or the translator is marked "until branch 54",
the branch that removes them. The test plans of the change: `docs/test-plans/neo4j-supervisor.md`
(from `ontop-supervisor.md`, which stays until branch 54), `docs/test-plans/steward-loader.md`, `tests/parity/TESTPLAN.md`,
and new cases in `schema-compiler.md`, `query-api.md`, `projection-builder.md`,
`registry-api.md`, `db-serving.md` and `tests/wall/TESTPLAN.md`.

Where two files could both say something, the shared file wins, in the order of the first table.

## 3. Fixed conventions

These come from the build brief and hold for every part. Where a later review fix replaced a
line of the brief, the row says so.

| Topic | Convention |
|---|---|
| Languages | In-house services: Python 3.13 (`python:3.13-slim`), FastAPI + Uvicorn, `httpx`, `psycopg` 3, `pydantic` 2, `PyJWT` + `cryptography`. Portal: Django + django-ninja + Authlib. Web: React + Vite + TypeScript, built in a Node container. Every dependency is pinned to an exact version in a lock or requirements file |
| Base image | One shared base image `ifp/python-base` (built from `deploy/images/python-base/`), holding `libs/ifp_common` installed as a package, and `bash` (the health probe needs it; it comes with `python:3.13-slim`). Every in-house service image is `FROM ifp/python-base` |
| Service folder | `services/<name>/` with `Dockerfile`, `requirements.txt`, `app/` (package `app`, entry `app.main:app`), `tests/` (pytest), `TESTPLAN.md`, `README.md` (what it does, its API, its settings). A service that owns tables also has `migrations/` |
| Dockerfile | The build context is always the repository root. Line 1 is `FROM ifp/python-base` alone (agent images: `FROM ifp/agent-runtime`), so that Compose can hand the base image built in the same run to the build under that name. Then named stages: the service stage (`FROM ifp/python-base AS service`), a stage `test` that runs the unit tests while it is built and is built only with `--target test`, and the run-time image as the last stage. The `CMD` must make the process exit with code 0 on SIGTERM (row "Stop"). Until the launcher of branch 03 exists, the images start `uvicorn` from its command line and exit with 143 |
| Port | Every in-house HTTP service listens on 8000 inside its container |
| Health | `GET /healthz` (process up) and `GET /readyz` (dependencies reachable) |
| Health check | Docker asks every standing container whether it is healthy. The probe of an in-house service is `bash` with built-ins only: it opens `127.0.0.1:8000`, sends `GET /healthz` and wants ` 200 ` in the first line. No probe starts a Python or a Java program: a probe runs in every container for as long as the stack runs, and with 102 containers its cost decides how busy an idle machine is (measured: section "Choices made here"). Timing for all: every 2 seconds while a container starts (`start_interval`, inside a `start_period` of 120 seconds, 300 for the slow starters), then every 30 seconds (`interval`), time limit 5 seconds, unhealthy after 4 failures in a row. Probes and timing are in `topology.yaml`, `conventions.healthchecks` and `conventions.healthcheck_timing`; an image does not carry its own `HEALTHCHECK` |
| Stop | On SIGTERM a service stops taking new requests, finishes those in flight, and its process **exits with code 0**, within 30 seconds (`topology.yaml`, `conventions.stop`; rendered as `stop_grace_period: 30s`). A container that is still there after 30 seconds is killed (exit code 137), which counts as a defect. Third-party programs exit as they do: the Java programs (Kafka, Keycloak) with 143, which is their normal answer to SIGTERM |
| Hardening | Every in-house container: uid 10001, read-only root file system, `/tmp` on a memory file system, an init process, no capability, no new privileges (`topology.yaml`, `conventions.in_house_defaults`). Every other image: what its entry under `images` in `topology.yaml` says (`hardening`), with a note of what could not be done and why. Details: `topology.md`, section 5.6 |
| First database connection | Every service and job that uses a database retries its first connection (and its migrations) for at least 60 seconds, once a second, before it gives up with a non-zero exit code. A database container can be marked healthy a moment before it accepts every role's sign-in |
| Base images first | `ifp/python-base` and `ifp/agent-runtime` are built by two one-shot Compose services (`python-base`, `agent-runtime`; command `true`). Every image that starts `FROM` one of them names it in its build section: `additional_contexts: {"ifp/python-base": "service:python-base"}` (agent images: `{"ifp/agent-runtime": "service:agent-runtime"}`). Compose then builds the base first. This needs Docker Compose 2.22 or newer (and Docker Engine 25 or newer for the health-check timing). An older Compose stops at build time with its own error; `preflight` runs inside a container and cannot check it. Details: `topology.md`, section 1 |
| Host ports | No in-house service publishes a host port. Only the doors do: `edge` (8080 EU portal, 8081 US portal, 8082 sign-in) and `api-door-<cell>` (8090 EU, 8091 US), all on `127.0.0.1`, plain HTTP |
| Settings | Environment variables only, read through `ifp_common.settings`. Names in UPPER_SNAKE. Every service gets `IFP_CELL` (`eu` or `us`; `global` in the global part), `IFP_REGION` (`EU` or `US`; `GLOBAL`), `IFP_SERVICE` (its own name without the cell suffix). An empty value counts as not set. `IFP_REGION` must be the region of `IFP_CELL`. An image accepts only the `IFP_SERVICE` values it was built for (one name, or the few names of an image that runs as several containers, such as `portal` and `portal-migrate`). A missing or wrong setting stops the process with exit code 1 and one plain line that names the variable and never shows a value |
| Calls between services | Header `X-IFP-Assertion: <60-second signed service assertion>`. Calls made for a person or a system also carry `Authorization: Bearer <session token>` (or, before a session exists, the Keycloak token). Formats and helpers: `libs/ifp_common`, specified in `tokens.md` |
| Errors | JSON `{ "error": { "code": "<snake_case>", "message": "<plain sentence>", "audit_ref": "<id or null>" } }` with the right HTTP status. A refusal is never an empty success |
| Logs | One JSON object per line on stdout: time, service, cell, level, event, ids. NEVER business content (no question text, no facts, no prompts) |
| Database ownership | Each database (or schema, where noted) is written by exactly one service. *Replaced by review fix:* there is no shared job that creates schemas. The database image `ifp/postgres` creates only roles and databases at first start (chosen by `IFP_DB_ROLE`, scripts in `deploy/db/`); each service applies its own numbered migrations at start (`data-model.md`, section 1) |
| Generated files | *Review fix:* contracts, templates, instructions, mappings and policy are committed generated files, copied into images at build time. Nothing is compiled at start, and no folder is shared for it |
| Tests | Each service has unit tests that run with `docker build --target test` (or `docker compose -f services/<name>/compose.test.yaml -p <unique> run --rm test`), needing nothing on the host but Docker. Cross-service tests live in `tests/` and run against the running stack under profile `test` |
| No host tools | Nothing in the default path may need Python, Node, Java or make on the host. Helper scripts in `tools/` are conveniences for developers and each has a container equivalent |
| Line endings | `.gitattributes` forces LF for everything except binary files. Shell scripts are `sh`, not bash-only. The one exception is the health probe, which calls `bash` by name inside a container whose image has it |
| Windows | Never bind-mount source or data folders in the default path; build files into images, keep data in named volumes |
| Naming of cell things | A service carries the cell as a suffix (`query-api-eu`); a network or volume carries it as a prefix (`eu-control`, `eu-record-db-data`) |
| Cookies | Names carry the cell (`ifp_eu_session`, `ifp_us_session`), because browsers share cookies across the ports of one host. HttpOnly, SameSite=Lax; `Secure` is a setting, off in this demo |
| Secrets | No host step. Demo passwords have built-in defaults in the Compose files (`${VAR:-default}`), marked DEMO. Key pairs are made at first start by `keys-init-<cell>` into a volume |
| Models | Local language model `Qwen/Qwen3-4B-GGUF`, file `Qwen3-4B-Q4_K_M.gguf`, served by `ghcr.io/ggml-org/llama.cpp:server` (pinned by digest) with tool calling (`--jinja`), thinking switched off. How thinking is off (the flag `--reasoning-budget 0` alone still let answers begin with thinking-style prose): the server starts with `--reasoning off` and `--chat-template-kwargs '{"enable_thinking":false}'`, so the model's template closes an empty think block before the answer; `--reasoning-format deepseek` moves any thought that still appears out of the answer text into `reasoning_content`; the gateway sends `chat_template_kwargs: {"enable_thinking": false}` with every request and never uses `reasoning_content` or a `<think>` block as answer text (`api/llm-gateway.md`, 7.2). Embedding model `BAAI/bge-small-en-v1.5` (384 dimensions), served by `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10`. Both are fetched once by `model-fetch` into the volume `models`, with pinned checksums |
| Plan modes | The agent runtime has two. `model`: the model chooses tools (hosted model). `guided`: the runtime picks the best-matching approved templates and asks the model only to write the answer from the signed envelopes (local model). Both produce the same events, envelopes and audit records |
| Model routes | `LOCAL_ROUTE=llama` by default, `LOCAL_ROUTE=stub` for tests and weak machines. The hosted route is on only when `ANTHROPIC_API_KEY` is set |
| Images | `pgvector/pgvector:1.0.0-pg18`, `ontop/ontop:5.5.0` (until branch 54), `neo4j:5.26.35-community` by digest with GDS 2.13.16 by checksum (`ifp/neo4j-slot`, from branch 44; built and pushed nowhere: `pull_policy: never`, decision 4a, GPLv3 inside one legal entity), `quay.io/keycloak/keycloak:26.8.4`, `openpolicyagent/opa:1.23.3`, `caddy:2.11`, `node:26-alpine`, `python:3.13-slim`, `apache/kafka:4.4.0`, `ghcr.io/ggml-org/llama.cpp:server`, `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10`. An image is named by a version tag, in `topology.yaml` and in every `FROM` line. Only an image whose single tag moves is named by digest: `ghcr.io/ggml-org/llama.cpp:server`, whose digest and the day it was resolved are fields of its entry in `topology.yaml`. A version tag can be pushed again by its publisher; this demo accepts that (a stated limit), and what is installed on top of an image is pinned exactly |
| One command | `docker compose up --build` in the repository root starts everything, cross-region totals included. There is no second command. One Compose project, `ifp` |

## 4. What every in-house HTTP API shares

### 4.1 Requests and responses

| Topic | Rule |
|---|---|
| Path | starts with `/v1/`, except `/healthz`, `/readyz`, and the MCP and OpenAPI paths of the query API. The portal's paths start with `/api/v1/`, because the front door passes `/api/*` on with the path unchanged |
| Body | JSON, UTF-8, `Content-Type: application/json` |
| Field names | `lower_snake_case` |
| Unknown fields in a request | refused: 422 `validation_failed` |
| Optional fields in a response | always present; `null` when there is no value |
| Identifiers | platform ids are `<prefix>_<32 lower-case hex>` (prefixes: `tokens.md`, section 8.3). Business ids come from the data (`ISS-GL-0001`) |
| Timestamps | strings in UTC with seconds and `Z`: `"2026-12-21T09:15:02Z"` |
| Dates | strings `"YYYY-MM-DD"` |
| Decimal numbers | strings (`"4.2"`), never JSON floating-point numbers. Whole numbers are JSON integers |
| Lists | `{ "items": [ ... ], "next_cursor": "<opaque string or null>" }`. Query parameters `limit` (default 50, at most 200) and `cursor` |
| Event streams | Server-Sent Events, `Content-Type: text/event-stream`. Each event is `event: <name>` and `data: <one JSON object on one line>`. A comment line `: keep-alive` is sent every 15 seconds |

### 4.2 Headers

| Header | Direction | Meaning |
|---|---|---|
| `X-IFP-Assertion` | request | the caller's service assertion; required on every call between services (`tokens.md`, section 1) |
| `Authorization: Bearer <token>` | request | exactly one of: a session token, or a Keycloak token. The allowed-calls list says which |
| `X-IFP-Approval` | request | an approval token, on the few calls that execute a two-person action (`tokens.md`, section 5) |
| `X-IFP-Remote-Authorization: Bearer <token>` | request | only on a cross-region question, and only from `portal` to `ask-service`: the person's Keycloak token for the other cell. `ask-service` hands it once to `xregion-broker` as that call's `Authorization` and drops it. `edge` and `api-door` remove it from every request that comes from outside (`api/xregion-broker.md`) |
| `X-IFP-Request-Id` | request and response | 32 lower-case hex characters. The first service to receive a request without one makes it; a value that is not 32 lower-case hex characters counts as none and is replaced. Every onward call carries it unchanged, every response returns it, every log line has it as `ids.request_id`. It identifies; it authorises nothing |

### 4.3 Health

| Path | Answer |
|---|---|
| `GET /healthz` | 200 `{"status": "ok", "service": "<IFP_SERVICE>", "cell": "<IFP_CELL>"}` once the service's own start-up work is done. No credential. This is what Docker's health check asks (section 3, "Health check") |
| `GET /readyz` | 200 `{"status": "ready", "checks": {"<name>": true}}`, or 503 `{"status": "not_ready", "checks": {"<name>": false}}`. No credential. Check names are listed in each service contract |

Both paths answer `HEAD` like `GET`, with the same status code and no body. A process must
answer `/healthz` within the health check's time limit (5 seconds) also while it is busy.

A contract may mark a check as **informational**: it is reported in `checks` like the others
but never changes `status` or the status code (example: `local_model` in `api/ask-service.md`
and `api/portal.md`). Neither path reveals anything but these fields. The portal answers the same two under `/api/`
as well (`/api/healthz`, `/api/readyz`), so that they can be reached through the front door.

### 4.4 Errors

Every response with a status of 400 or above has this body, and nothing else:

```json
{
  "error": {
    "code": "session_closed",
    "message": "This session has been closed. Ask the question again.",
    "audit_ref": "evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903"
  }
}
```

- `code`: stable, `snake_case`. Programs decide on `code`, never on `message`.
- `message`: one plain sentence for a person. It never contains a question, a fact, an
  identifier of data the caller may not see, or a stack trace.
- `audit_ref`: the id of the audit event that recorded this refusal, or `null` if none was
  written.

Rules:

1. **A refusal is never an empty success.** "You may not see this" is an error with a code, not
   an empty list.
2. **Fail closed.** If a service cannot reach what it needs in order to decide (policy, session
   state, audit), it refuses with 503. It never proceeds without the check.
3. **Not found and not allowed look the same** where the difference would reveal that something
   exists: both answer 404 `not_found`.
4. A service passes on an error from a service it called unchanged (same status, same body),
   unless its own contract says otherwise.

Codes any service may return:

| Status | Code | When |
|---|---|---|
| 401 | `assertion_missing`, `assertion_invalid`, `assertion_expired`, `assertion_wrong_audience`, `assertion_replayed` | the service assertion fails (`tokens.md`, 1.2) |
| 403 | `wrong_cell` | a credential of the other cell |
| 403 | `caller_not_allowed` | the calling service is not on this path's allow-list |
| 401 | `unauthenticated`, `keycloak_token_invalid`, `keycloak_wrong_audience` | the Keycloak token fails (`tokens.md`, 2.5) |
| 403 | `keycloak_client_not_allowed`, `system_key_mismatch`, `fresh_sign_in_required` | as above |
| 401 | `session_missing`, `session_invalid`, `session_expired`, `session_closed` | the session token fails (`tokens.md`, 3.3) |
| 403 | `session_wrong_audience`, `session_holder_mismatch` | as above |
| 403 | `not_entitled` | the person's entitlements do not cover what was asked |
| 403 | `policy_denied` | the policy engine said no, or gave no answer |
| 404 | `not_found` | no such thing, or none the caller may see; also an unknown path |
| 405 | `method_not_allowed` | the path exists, the method does not |
| 422 | `validation_failed` | the request does not have the stated shape |
| 500 | `internal_error` | a defect. The message says only that |
| 503 | `policy_unavailable` | `opa` cannot be reached |
| 503 | `audit_unavailable` | `audit-service` cannot be reached, so nothing may be done |
| 503 | `session_state_unavailable` | `session-service` cannot say whether the session is open |
| 503 | `identity_unavailable` | Keycloak's public keys cannot be fetched and none are cached |
| 503 | `<callee>_unavailable` | any other called service cannot be reached; `<callee>` is its name with `-` written as `_`: `registry_api_unavailable`, `llm_gateway_unavailable` |

Codes of drawing 07 (Neo4j), used by several contracts from branch 42 to 46. Each is defined
where named; they are listed here so that no two contracts give one code two meanings:

| Status | Code | Returned by | When |
|---|---|---|---|
| 409 | `derived_withheld` | query API instances | an answer built on the FastRP embeddings, on a build whose membership record holds an entity restricted now (`api/query-api.md`, 4.3) |
| 409 | `operation_budget_spent` | Neo4j supervisor, passed on by the query API | an algorithm did not finish within `caps.graph_budget_seconds`; no partial result |
| 413 | `algorithm_too_large` | Neo4j supervisor, passed on by the query API | the projection an algorithm needs is above its size rule, or GDS's memory guard refused |
| 429 | `algorithm_busy` | query API instances | another algorithm holds the cell's algorithm lock for longer than `caps.algorithm_lock_wait_seconds` |
| 429 | `graph_call_cap_reached` | query API instances | the session's traversals and algorithms, or the person's algorithms in the last hour, reached their cap |
| 404 | `template_not_found` | Neo4j supervisor, slot mode | the template id is not in the release baked into the slot |
| 422 | `cypher_not_accepted` | Neo4j supervisor, slot mode | a request body carries query text (`query`, `cypher` or `statement`): a slot runs compiled templates only |
| 422 | `cypher_rejected` | Neo4j supervisor, steward mode | a steward query failed a guard (the closed clause list, the EXPLAIN type, the read-only run); `steward-query` answers it as 422 `query_not_allowed` |
| 502 | `neo4j_error` | Neo4j supervisor | Neo4j answered with an error that is none of the above, or broke the connection; its message is never passed on |
| 503 | `slot_loading` | Neo4j supervisor | the slot is between load steps 1 and 6; nothing is admitted before step 7 |
| 503 | `run_unconfirmed` | Neo4j supervisor | Neo4j did not end a call within `RUN_CONFIRM_SECONDS` after its transaction timeout; the supervisor stops and restarts Neo4j |
| 503 | `steward_copy_unavailable` | `steward-query` | no instance of the asked steward copy is ready |
| 409 | `membership_already_recorded` | `registry-api` | a build's membership record is written a second time |
| 422 | `membership_mismatch` | `registry-api` | the membership record's count or hash does not match its ids |

Every other code belongs to one service and is defined in that service's contract.

### 4.5 Logs

One JSON object per line on stdout:

```json
{"time": "2026-12-21T09:15:02Z", "service": "query-api", "cell": "eu", "level": "info", "event": "query.closed", "ids": {"request_id": "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4", "session_id": "ses_9a1b2c3d4e5f40718293a4b5c6d7e8f9", "run_id": "run_1b2c3d4e5f6071829a3b4c5d6e7f8091"}, "detail": {"status": 200, "ms": 41}}
```

`level` is `debug`, `info`, `warning` or `error`. `ids` holds identifiers only. `detail` holds
counts, durations, status codes and error codes. Neither ever holds a question, an answer, a
fact value, a prompt, a name of a person or a token.

## 5. Who decides what

| Question | Answered in |
|---|---|
| May service A call service B? | `topology.yaml`, `allowed_calls`. Not listed = forbidden |
| What does a credential contain, and who checks what? | `tokens.md` |
| Who may write a table? | `data-model.md`, section 1: exactly one service per database |
| What is a wall scope, who are the demo users, what must a test question return? | `demo-world.md` |
| What does a team write, and what does the compiler make of it? | `generated-layout.md` |
| What may a job role do? | `policy/` (described in `generated-layout.md`, section 5) |

## 6. What a service contract must contain

One file per service, in this order. Leave a heading out only if it truly does not apply.

1. **Purpose**: three sentences at most. What the service is for, and what it never does.
2. **Runs as**: the container names, image, networks and volumes, copied from `topology.yaml`.
3. **Settings**: every environment variable, with type, default and meaning. Names in UPPER_SNAKE.
4. **API**: for each path:
   - method and path;
   - which callers are allowed (service identities) and which credentials are required;
   - the request: every field with type, whether required, and limits;
   - the response: status code and every field;
   - every error: status, code, when;
   - which audit events it writes, and whether before or after the work;
   - one complete example of the request and of the response.
5. **Calls it makes**: callee, path, when. Must match `allowed_calls`.
6. **Data it owns**: tables (pointing to `data-model.md`) and files it writes.
7. **Start-up and readiness**: what it does before `/healthz` answers 200; the checks of `/readyz`.
8. **Command line**, if any: `python -m app.cli <command>`, with arguments and exit codes.
9. **Tests the contract implies**: the refusals that must be shown to work.
10. **Choices made here**: every detail the inputs left open and how it was settled.

## 7. Glossary

Words are used with exactly these meanings in every contract.

| Term | Meaning |
|---|---|
| Agent | one of five AI assistants (research, risk, client, trading, ops). It runs in an untrusted container and can only call the query API and the LLM gateway |
| All-walls session | a steward session that may read every row of a cell. Needs a compliance officer, or a steward with a compliance officer's approval |
| Anchor | the latest hash of the audit chain, kept outside the audit service's reach so that a rewrite would show |
| Answer of record | the final model output as the LLM gateway recorded it. Only this is filed and shown |
| Approval | a recorded "yes" by a second person. Needed for all-walls sessions, for adding or removing a restriction, and for erasure |
| As-of | the date for which a fact is true in the world. One half of a time pair |
| Audit event | one line of the audit trail. Queries and model calls write an *opened* event before the work and a *closed* event after |
| Build | a prepared copy of one projection for one agent, one wall scope, one region and one time pair, in its own database schema. Agents read builds, never the record tables |
| Build on request | a temporary build for an earlier time pair, made when a person asks for it |
| Catalog | the list of data products with their contracts, lineage, quality and freshness |
| Cell | one complete, separate copy of the platform for one region: `eu` or `us` |
| Core graph | one of eight named parts of the knowledge graph (for example `security_corporate`). Every class belongs to at least one |
| Data product | one named, owned data set with a contract, for example `internal.holdings`. Belongs to one of five families: reference, market, alternative, internal, derived |
| Door | a container that publishes a port on the host: `edge` and `api-door-<cell>` |
| Entitlement | what a person is allowed: job role, regions, mandates, restricted lists. Held in Keycloak |
| Envelope | the signed answer of the query API to one operation: facts with their provenance, the build they came from, and a count of what was withheld |
| EP1 to EP4 | the four enforcement points: ingestion, projection builder, query API, LLM gateway (section 1) |
| Fact | one statement inside an envelope, with values and provenance. An answer may cite only facts |
| Identity (of a service) | the service name without the cell suffix, the value of `IFP_SERVICE`. It signs the service's assertions |
| In-house service | a service built in this repository from `ifp/python-base` |
| Job | a container that does one task and exits with code 0 |
| Known-at | the moment by which the source had made a fact available. The other half of a time pair |
| Lineage | which data products a data product is derived from |
| Manifest | the document stored with a build that says exactly what went into it: data cut-off, versions of spec, policy, mapping and embedding model |
| Mandate | a client's investment assignment. Each mandate is a wall |
| Ontology | the shared vocabulary of classes, relations and properties in which the graph is described |
| Ontop | until branch 54: the translator that turns a graph query (SPARQL) into SQL over PostgreSQL tables. It is what makes the graph "virtual". Replaced by Neo4j slots, one agent at a time (drawing 07) |
| Canonical community id | the smallest member id of a community found by an algorithm, so that two loads of one build name it the same |
| Cypher | Neo4j's query language. Teams write look-ups and traversals in parameterised Cypher, which the compiler parses and checks; stewards write free-form read-only Cypher |
| FastRP | fast random projection: a node embedding GDS writes once into a Neo4j slot at load (step 4), with a fixed seed. The only build-time value in a slot |
| GDS | Graph Data Science, Neo4j's algorithm library (Community edition, at most 4 threads; run single-threaded here) |
| Kind (of an operation) | `graph` (a look-up), `traversal` (reach and paths of unknown depth) or `algorithm` (communities, similarity; written by the compiler) |
| Membership record | the entity ids of one build, sent by the builder at publish and kept by the registry as long as the audit trail keeps that build's envelopes |
| Neo4j slot | one container per live build from drawing 07: a supervisor in front of one Neo4j instance listening on 127.0.0.1 only |
| Parity suite | every approved operation run on Ontop (until branch 54) and on Neo4j over the same build, every value compared with no tolerance (`tests/parity/`) |
| Scaled integer | a decimal stored as value x 10^scale in Neo4j, which has no decimal type; the scale is in the compiler's label map |
| Steward copy | the record (rows behind no wall, or every row and the quarantine) loaded into a Neo4j steward instance; each copy has an active and a standby instance |
| Operation | one approved, named query with typed parameters, for example `fund_holding_weight`. Agents can call operations and nothing else |
| Oversight | what compliance officers do: approve, restrict, look up audit references, request erasure |
| Plan mode | how an agent run decides which operations to call: `model` or `guided` (section 3) |
| Point in time | reading the data as it was known at an earlier moment, using a time pair |
| Profile | a Compose switch that adds optional containers: `test` and `dev`. Cross-region totals are part of the default start, not a profile |
| Projection | an agent's cut of the graph: which classes, relations, derived edges, scores and text chunks it gets. Written by the agent's team as a projection spec |
| Provenance | where a fact came from: data product, source row version, times |
| Quarantine | where rows rejected at ingestion are kept, with a reason code. All-walls data |
| Record tables | the append-only tables that are the system of record of a cell. A correction is a new row; nothing is updated or deleted |
| Region | `EU` or `US` |
| Registered system | another internal system (a dashboard, a notebook) allowed to call the query API through the systems door |
| Registry | the service that knows which builds exist, which are live, which slot serves each, which entities each build held (the membership record), and which entities are restricted |
| Release fingerprint | hashes of the policy, contracts, mappings and ontology an image was built with. Written to the audit trail at every start |
| Residency | where a row may be stored: `GLOBAL` (both cells) or one region |
| Restricted list | a list of issuers about which a team holds inside information. Each list is a wall |
| Restriction | an entity that compliance has blocked at query time. Facts about it are removed from every answer in the cell |
| Route | which language model a call goes to: `local` (inside the cell) or `hosted` (an outside API) |
| Run | one agent working on one question. One run id per session |
| Semantic contract | what an agent (or a registered system) may use: classes, relations, operations, guarantees |
| Service assertion | a short signed statement, valid for 60 seconds and one use, in which a service says who it is and which path it is calling |
| Session | the platform's permission for one run: one person, one agent, one wall scope, one region, one time pair. Closed when the answer is filed |
| Slot | one container that serves one live build: an Ontop slot (until branch 54) or a Neo4j slot. While its agent switches, a build has one of each |
| Standing build | a build that always exists: eight per cell |
| Standing notice | the notice every view shows once any restriction exists in the cell and its build is older than the restriction |
| Steward | a data steward: checks data quality and lineage through the steward route |
| Steward route | free-form read-only queries for stewards. No agent, no build. SPARQL over the record tables in place (Ontop, until branch 54); from branch 53 Cypher over the two steward copies |
| Stub model | a built-in stand-in for a language model, for tests and weak machines. It can choose an operation; it cannot invent fact values |
| Synthetic | invented data. A build is stamped synthetic only if every data product in it is registered synthetic |
| Systems door | `api-door-<cell>`: the separate way in for registered systems |
| Template | the query behind an operation: SPARQL with typed blanks (`.rq`, until branch 54), or parameterised Cypher (`.cypher`; an algorithm template is a subgraph type, an algorithm and parameters, and the compiler writes its Cypher) |
| Time pair | as-of plus known-at, or the word `latest` |
| Turn | one question and its answer inside a conversation. A conversation is pinned to one working context and one time pair |
| Wall | an information barrier around one mandate or one restricted list. A row carries the set of walls it lies behind; an empty set means "behind no wall" |
| Wall scope | a named set of walls, for example `eu-m001`. A row is visible in a scope only if every wall of the row is in the scope |
| Withheld count | "N items are outside your view": one number per build, computed when the build is made |
| Working context | what a person picks before asking: one wall scope. Its id is the wall scope's id |
| Zone | a group of services with one job (access, serving, record, ...) |

## Choices made here

- Service contracts are files under `api/`, with the fixed outline of section 6; small jobs
  share a file, and the table in section 2 maps every service and job to its contract.
- `X-IFP-Request-Id` is 32 hex characters without a prefix, made by the first service that
  receives a request without one.
- Requests with unknown fields are refused; optional response fields are always present.
- Lists share one shape (`items`, `next_cursor`; `limit` default 50, at most 200).
- Event streams are Server-Sent Events with a keep-alive comment every 15 seconds.
- "Not found" and "not allowed to know" share 404 `not_found`.
- A called service that cannot be reached gives 503 `<callee>_unavailable`, with four fixed short
  names (`policy`, `audit`, `session_state`, `identity`).
- Errors of a called service are passed on unchanged unless a contract says otherwise.
- Health check (after the skeleton). Measured on the running skeleton, 102 idle containers on
  a machine with 12 processors: with a Python one-liner every 10 seconds, between 1.6 and 10.5
  processors were busy (seven samples of `docker stats` 20 seconds apart, mean 6.6). One
  `docker exec` alone costs about 0.11 processor-seconds; the Python one-liner made it 0.76,
  Kafka's command-line tool 7.3 measured with the container's own checks running, about 4.6
  net (estimate). So both were changed: the probe (bash built-ins) and the
  interval (30 seconds after the start phase). The figures after the change are in
  `CHANGES-AFTER-REVIEW.md`, "After the skeleton".
- A service exits with code 0 on SIGTERM. Uvicorn 0.58 started from its command line ends a
  clean shutdown by raising the signal again (exit code 143), so the shared library starts it:
  every in-house HTTP image has `CMD ["python", "-m", "ifp_common.serve", "app.main:app"]`
  (`libs/ifp_common/ifp_common/serve.py`); the portal calls the same function.
- Image tags: version tags are accepted; a digest only where the tag has no version.
