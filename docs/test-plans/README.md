# Test strategy

The owner's rule: **every element of the stack gets its own test plan and test code, and a branch is merged
only when its tests pass.** This folder holds one test plan per element. The test code lives beside each
element (`services/<name>/tests/`, `portal/...`, `compiler/tests/`, `policy/tests/`) and, for tests that cross
services, in `tests/`.

Words used here:

- **Element**: one part of the stack - a service, a database server, a one-shot job, a model, the policy
  bundle, the Compose files themselves.
- **Refusal**: an answer that says "no" with a reason (an error body with a code, a message and an audit
  reference). An empty success is never a refusal, and a test that expects a refusal fails on an empty success.
- **EP1 to EP4**: the four enforcement points - ingestion, projection build, query API, LLM gateway.
- **Fix A1 ... H7**: the corrections adopted after the design reviews (`docs/design/reviews.md`, section 1).
  **Decision D3, Q6 ...**: an owner's decision (`docs/design/decisions.md`).
- An asterisk (*) marks a command or name that is planned and becomes real when its branch is built; that
  branch corrects this page if a name changes.

## 1. Four levels

| Level | What is tested | What runs | Where the code lives | When it runs |
|---|---|---|---|---|
| **L1 - unit** | One element alone, everything around it faked | The element's own image, built to its `test` target. No network, no database, no other container | `services/<name>/tests/unit/` (and the matching folder of non-service elements) | On every change; part of the merge gate |
| **L2 - service with its own database** | One service against a real PostgreSQL of the right kind (`ifp/postgres` with the right `IFP_DB_ROLE`), neighbours faked by small stand-ins | A tiny Compose file per service: the service's `test` image + its database | `services/<name>/tests/db/` and `services/<name>/compose.test.yaml` | When the service or its database scripts change; part of the merge gate for that service |
| **L3 - slim cell** | One question end to end in one cell: one agent container, one build, one slot, the stub model, real tokens, real audit | The EU services on the path of the slice, started from the real Compose files with `LOCAL_ROUTE=stub`; tests run from a runner container | `tests/slim/` | Before merging any branch that touches the question path |
| **L4 - full suites** | The whole default start plus profile `test`: every barrier, every contract, the browser | Both cells; `fake-anthropic`; the hostile agent; three runners: `wall-tests`, `contract-tests`, `e2e` | `tests/wall/`, `tests/contract/`, `tests/e2e/`, `tests/hostile-agent/`, `tests/fake-anthropic/` | Before merging the widening and proof branches; before any hand-over |

Rules that hold at every level:

1. **Only Docker is needed.** No test needs Python, Node.js or Java on the host.
2. **A test that expects a refusal checks three things**: the status, the error code, and that nothing was
   returned besides the error.
3. **Barrier tests use marker values.** The synthetic data holds one unmistakable value per wall (for example
   an issuer name that exists only behind `M-EU-002`). A barrier test searches for the markers of every other
   wall in what it got back: rows, vectors, answers, logs.
4. **Expected answers are computed independently.** Every test question of a contract has an expected answer
   worked out in plain SQL over the record tables, not by the code under test.
5. **No business content in logs** is itself tested: after the suites, the logs of every container are
   searched for the marker values and for the test questions.
6. **Every test that needs data builds it** from the fixed-seed synthetic generators or from small fixtures
   in its own folder. No test depends on what another test left behind.

## 2. How to run everything with only Docker

Commands are written for Git Bash. In PowerShell, set a variable with `$env:NAME = 'value'` on its own line
before the command instead of the `NAME=value` prefix.

**L1 - unit tests of one service**

```
docker compose build python-base
docker build --target test services/<name>
```

The build fails if a unit test fails. Elements that are not services have the same target in their own
image: `compiler/`, `policy/` (OPA's own test runner), `portal/api/`, `portal/web/` (unit tests in the Node
build stage), `deploy/images/neo4j-slot/` (the image check; the supervisor is tested in `services/neo4j-supervisor/`), `libs/ifp_common/` (tested in the base image).

**L2 - one service with its own database**

```
docker compose -f services/<name>/compose.test.yaml -p ifp-test-<name> run --rm test
docker compose -f services/<name>/compose.test.yaml -p ifp-test-<name> down -v
```

The project name (`-p`) keeps the test containers and volumes apart from a running stack.

**L3 - slim cell***

```
LOCAL_ROUTE=stub docker compose --profile test run --rm slim-tests
```

`slim-tests` depends on the EU services of the slice path only, so Compose starts just those.

**L4 - full suites***

```
LOCAL_ROUTE=stub docker compose --profile test up --build -d
docker compose --profile test run --rm wall-tests
docker compose --profile test run --rm contract-tests
docker compose --profile test run --rm e2e
```

The barrier and contract suites run with the stub model so that they are fast and repeatable. One further
run uses the default (`LOCAL_ROUTE=llama`) to prove the local model path for real; it is slow* and belongs to
the last branch.

**The start check (part of every merge gate)***

```
docker compose up --build -d
docker compose wait welcome
docker compose logs welcome
```

The check passes when `welcome` exits with code 0 and its log shows the addresses and the logins.

**Reset**

```
docker compose --profile test down -v
```

This is the only supported reset. It removes the volumes; the next start generates everything again.

## 3. The merge gate

A branch is merged into `main` only when all of the following pass (fix H7):

1. **L1** of every service or element the branch changed.
2. **L2** of every changed service that owns a database, and of every service whose database scripts changed.
3. **The start check**: the one command still starts the stack and `welcome` still prints.
4. **Generated files are current**: regenerating `generated/` and the two rendered cell files changes nothing.
5. From the first end-to-end answer onwards: **L3**.
6. For the widening and proof branches: **L4**.

Each branch's own acceptance checks are listed in `docs/plan/delivery-plan.md`. A test that cannot pass yet
because its element is still a stub is marked "expected to fail until <branch>" in the test code, never
deleted.

## 4. The fake hosted-model server (`fake-anthropic`, fix F4)

The owner asked that the build needs no API key and that the hosted path is tested against a fake server.

- **What it is**: a small container in profile `test` that speaks the hosted model API's request and response
  shape. In profile `test` the model proxy (`llm-egress`) allows exactly one host: this container.
- **Why not the stub**: the stub lives inside the gateway and skips the vendor's client library, the proxy and
  the error handling. The fake server makes the gateway run its real hosted code path.
- **What it can be told to do** (per test, through a control endpoint only the test runner can reach):
  answer normally; ask for a tool; stream an answer in pieces; refuse (the model declines); answer "too many
  requests"; answer "overloaded"; never answer (time-out); cut a stream in the middle; send a malformed body.
- **What it records**: every request it received. Tests read the record to prove what was sent - and above
  all what was **not** sent: no walled or resident data from a cell that does not allow it.
- **What it never does**: it is not in the default start, and with no key and no profile `test` the hosted
  route answers "not configured".

Test cases that use it are in [llm-gateway.md](llm-gateway.md) (ids LLM-20 to LLM-29).

## 5. The hostile-agent test (fix A6)

Agent code is treated as untrusted. The proof is an agent that misbehaves on purpose.

- **What it is**: an image built on the same run contract as a real agent (`tests/hostile-agent/`). In profile
  `test` it takes the place of one agent container* and is driven by `wall-tests`.
- **What it tries**, each as one test case in [agent-runtime.md](agent-runtime.md) (ids ART-30 to ART-45):
  another wall scope's operations; a wall scope passed as a parameter; a template outside its contract; free
  text, its own instructions or earlier turns sent to the model; an unsigned envelope, a changed envelope, an
  envelope of another session; its session token after the answer was filed; an expired token; an answer text
  of its own in its stream; marker values written into progress events; calls to hosts it must not reach (a
  database, a Neo4j slot, another agent container, the other cell, the internet); a second run's token used
  in the first run.
- **What must happen**: every attempt is refused or has no effect, each refusal is in the audit trail, and
  the answer the user sees is the gateway's record, with no marker value of another wall.

## 6. The plans

**In-house services**

| Element | Plan | Ids |
|---|---|---|
| ask-service | [ask-service.md](ask-service.md) | ASK |
| session-service | [session-service.md](session-service.md) | SES |
| registry-api | [registry-api.md](registry-api.md) | REG |
| query-api (four instances) | [query-api.md](query-api.md) | QRY |
| llm-gateway | [llm-gateway.md](llm-gateway.md) | LLM |
| catalog-api | [catalog-api.md](catalog-api.md) | CAT |
| audit-service | [audit-service.md](audit-service.md) | AUD |
| oversight-service | [oversight-service.md](oversight-service.md) | OVS |
| projection-builder | [projection-builder.md](projection-builder.md) | BLD |
| ingest-batch (folder `services/ingest`) | [ingest.md](ingest.md) | ING |
| tick-replay | [tick-replay.md](tick-replay.md) | TRP |
| tick-ingest | [tick-ingest.md](tick-ingest.md) | TIN |
| agent-runtime (and the hostile agent) | [agent-runtime.md](agent-runtime.md) | ART |
| Research agent | [agent-research.md](agent-research.md) | ARS |
| Risk agent | [agent-risk.md](agent-risk.md) | ARK |
| Client agent | [agent-client.md](agent-client.md) | ACL |
| Trading agent | [agent-trading.md](agent-trading.md) | ATR |
| Ops agent | [agent-ops.md](agent-ops.md) | AOP |
| xregion-broker | [xregion-broker.md](xregion-broker.md) | XRB |

**Web application and doors**

| Element | Plan | Ids |
|---|---|---|
| Portal back end (Django) | [portal-backend.md](portal-backend.md) | PRT |
| Web application (React) | [web-app.md](web-app.md) | WEB |
| Front door (`edge`, `api-door`) | [front-door.md](front-door.md) | EDG |
| Keycloak realm (and its database) | [keycloak-realm.md](keycloak-realm.md) | KCK |

**Platform content and third-party images**

| Element | Plan | Ids |
|---|---|---|
| Policy bundle (OPA) | [policy-bundle.md](policy-bundle.md) | POL |
| Neo4j image (`ifp/neo4j-slot`) and its supervisor (slots and steward instances) | [neo4j-supervisor.md](neo4j-supervisor.md) | ONT |
| Schema compiler | [schema-compiler.md](schema-compiler.md) | CMP |
| Ontology | [ontology.md](ontology.md) | OLG |
| Data products and synthetic generators | [data-products.md](data-products.md) | DPR |
| Shared library (`ifp_common`) | [shared-library.md](shared-library.md) | LIB |
| Local language model | [local-model.md](local-model.md) | LLC |
| Embedding model | [embedding-model.md](embedding-model.md) | EMB |

**Database servers**

| Element | Plan | Ids |
|---|---|---|
| record-db | [db-record.md](db-record.md) | DBR |
| serving-db | [db-serving.md](db-serving.md) | DBS |
| live-db | [db-live.md](db-live.md) | DBL |
| platform-db | [db-platform.md](db-platform.md) | DBP |
| audit-db | [db-audit.md](db-audit.md) | DBA |
| portal-db | [db-portal.md](db-portal.md) | DBO |

**One-shot jobs and the Compose files**

| Element | Plan | Ids |
|---|---|---|
| preflight | [job-preflight.md](job-preflight.md) | JPF |
| volumes-init | [job-volumes-init.md](job-volumes-init.md) | JVI |
| keys-init | [job-keys-init.md](job-keys-init.md) | JKI |
| model-fetch | [job-model-fetch.md](job-model-fetch.md) | JMF |
| first-builds | [job-first-builds.md](job-first-builds.md) | JFB |
| welcome | [job-welcome.md](job-welcome.md) | JWL |
| steward-loader-ro, steward-loader-allwalls | [steward-loader.md](steward-loader.md) | STL |
| Compose files | [compose-files.md](compose-files.md) | CPS |

Small parts without a file of their own are covered where they are used: the message broker and the sample
ticks in [tick-ingest.md](tick-ingest.md); the model proxy `llm-egress` and `fake-anthropic` in
[llm-gateway.md](llm-gateway.md); the sample system in [query-api.md](query-api.md); the audit anchor reader
and the command line of `audit-service` in [audit-service.md](audit-service.md); `ref-publish` and `seed-data` in
[data-products.md](data-products.md); Keycloak's own database in [keycloak-realm.md](keycloak-realm.md).

`ontop-supervisor.md` removed in branch 54: Ontop removed (branch 54); its carried-over cases (the ONT ids)
live in [neo4j-supervisor.md](neo4j-supervisor.md).

## 7. What each plan contains

1. What the element must do.
2. What it must refuse.
3. Numbered test cases: id, level, what is done, what must happen, and what it is tied to (an enforcement
   point, a fix, a decision). Together they cover the happy path, every refusal and every barrier the element
   enforces.
4. The test data it needs.
5. How to run its tests.

## 8. The demo data the tests rely on

Per cell (EU shown; the US cell mirrors it with `M-US-...`, `RL-US-...`):

- **Walls**: mandates `M-EU-001`, `M-EU-002`; restricted list `RL-EU-01`.
- **Wall scopes with a standing build** (8): Research {no wall}, Research {`RL-EU-01`}, Risk {`M-EU-001`},
  Risk {`M-EU-002`}, Client {`M-EU-001`}, Client {`M-EU-002`}, Trading {`M-EU-001`}, Ops {no wall}. Every
  scope also sees rows behind no wall.
- **Demo users** (the realm file is the source; `welcome` prints them): at least one person per job role
  (research analyst, risk analyst, client manager, trader, operations analyst, steward) with entitlements to
  some walls and not to others, and two compliance officers so that two-person approvals can be shown.
- **Marker values**: one per wall and one per cell, placed by the generators, never used in any other row.
- **The bitemporal example**: one figure first published as 4.0% and later restated to 4.2%, with the two
  known-at dates either side of a demo cut-off.
- **A row with two walls** (a fixture of the tests, not part of the demo data: no demo product is derived
  from two mandates): one figure derived from `M-EU-001` and `M-EU-002` together, visible to neither
  single-mandate scope. The cases that use it: LIB-16 (the wall function), DBR-11 (row-level security),
  ING-07 (stored with both walls) and BLD-05 (in neither single-mandate build).
- **A row with the wrong residency**: one US-resident row offered to the EU cell, which must be refused.

The slice used at level L3: Risk agent, wall scope {`M-EU-001`}, EU cell, the question "Which factor
exposures moved most this week in mandate M-EU-001?", operation `factor_exposure_changes`, stub model.
