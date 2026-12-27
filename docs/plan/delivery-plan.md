# Delivery plan

This is the plan of work for the first build, as **feature branches in build order**. It follows the build
order of the build brief and refines it.

Words used here:

- **Feature branch**: a line of work in git for one feature, named `feat/<area>-<what>`. It is merged into
  `main` with a merge commit (`git merge --no-ff`) only when its merge gate passes.
- **Merge gate**: the tests that must pass before a branch is merged.
- **Stub**: an empty shell of a service that starts and answers its health check, and nothing more.
- **L1 to L4**: the four test levels of `docs/test-plans/README.md` (unit; service with its own database;
  slim cell; full suites).
- Test ids such as `QRY-12` refer to the plans in `docs/test-plans/`. "Fix A1" refers to
  `docs/design/reviews.md`; "decision D3" to `docs/design/decisions.md`.
- An asterisk (*) marks a command or a figure that is planned and not yet verified.

## 1. Three rules that shape the order

**Rule 1 - walking skeleton first.** After the first branch, the one command
(`docker compose up --build`) already starts **every** service of both cells as an empty shell, with every
network, volume, health check and start-up order in place, and `welcome` prints. From then on the stack
always starts; each later branch replaces one shell by the real thing. Nothing is ever integrated "at the end".

**Rule 2 - vertical slice before widening.** One question is answered end to end before anything is widened:

> A risk analyst in the EU cell, working in "Mandate M-EU-001 (EU)", asks "Which factor exposures moved most
> this week in mandate M-EU-001?" and gets a cited, filed answer in the browser, with the stub model.

This is **the slice**. Branches 10 to 24 build exactly the path this question takes, in the order the data
flows (record, serving, access, agent, portal). Each of them must pass its **slice check** - the slice
question as far as the path exists so far. Only then come the other agents, the real models, the tick stream,
the steward route, the other systems and the cross-region totals.

**Rule 3 - standard merge gate on every branch** (fix H7). Called "the standard gate" below:

1. L1 (unit tests) of every element the branch changed: `docker build --target test <folder>` succeeds.
2. L2 of every changed service that owns a database.
3. The start check: `docker compose up --build -d`, then `docker compose wait welcome` returns 0*.
4. Generated files are current: regenerating `generated/` and the rendered cell files changes nothing.
5. No file that must not be committed is in the branch (assistant tooling files, API keys, `.env` files).
6. The to-dos the skeleton left for this branch are done: `docs/contracts/CHANGES-AFTER-REVIEW.md`, section
   4.5, lists them by branch (03, 07, 10, 14, 15, 16, 20, 28, 29, 33, 36, 37, and two rows for any branch
   that adds a standing container or an image). A builder reads that table next to its own contract.

**Push the branch and `main` to `origin` after each green merge.** "Green" means the gate above has passed
and the branch is merged into `main`. This is the owner's hand-over rule 6 (`docs/design/decisions.md`,
section 3). A branch whose gate is not green is not merged.

A branch adds its own checks to these. Every branch also writes the test code for the cases of its element's
test plan; cases that depend on a later branch are marked "expected to fail until <branch>" in the code.

## 2. Milestones

| Milestone | Reached after | What is true |
|---|---|---|
| **M0 - walking skeleton** | branch 01 | The one command starts every container as a shell; networks are the final ones; `welcome` prints |
| **M1 - foundations** | branches 02 to 09 | Interfaces are written down; the shared library signs and checks tokens and envelopes; ontology, data products, agent contracts, policy and generated files are committed; demo users can sign in to Keycloak |
| **S1 - the slice** | branches 10 to 24 | The slice question is answered end to end in the browser with the stub model; L3 exists and passes |
| **W1 - widened** | branches 25 to 34 | Five agents on eight wall scopes in both cells; the local model for real; the hosted route against the fake server; ticks; the steward route; other systems; cross-region totals |
| **P1 - proven** | branches 35 to 37 | Barrier, contract and browser suites green; a clean-state run of the one command recorded with measured figures |
| **D1 - designed** | branch 38 | The portal and the sign-in page have the approved look (Mantine): one look per agent, answers as tables and a drawn graph, every suite still green |
| **O1 - owner's points closed** | branch 39 | The six open points the owner chose to build (`docs/design/left-out.md` 6: items 16 to 20 and 22) are built and tested |
| **N0 - Neo4j measured** | branch 40 | One Neo4j slot is measured at `build_row_cap` with FastRP and the largest algorithm, and one steward instance at the demo record; the facts the reviews could not verify are settled; the owner has accepted the memory ceiling and the host figure (`left-out.md` item 24) |
| **N1 - every agent on Neo4j** | branches 41 to 52 | The contracts are written; every agent and the sample system answer from Neo4j slots, each switched only after its parity suite and the suites passed; Research answers the graph questions (reach, paths, communities, similarity); Ontop holds only its 2 spare slots and the 2 steward endpoints |
| **N2 - Ontop gone** | branches 53 to 55 | The steward route runs on Neo4j; Ontop, SPARQL and the translator are removed; every suite is green from a clean start; the runbook is measured again |

## 3. What can be built in parallel

Branches in the same row do not depend on each other. A row can start when the rows it depends on are merged.

| Wave | Branches | Needs |
|---|---|---|
| A | 01 | - |
| B1 | 02, 04, 15 | A |
| B2 | 03, 05, 06 | 02 (for 03); 04 (for 05, 06) |
| B3 | 07, 08 | 02, 06 (for 07); 04, 05, 06 (for 08) |
| B4 | 09 | 07 (it takes the wall and role names from the policy data) |
| C1 | 10, 11, 14 | 03, 08 |
| C2 | 12, 13, 17 | 10, 11 (for 12); 10 (for 13); 07, 09, 10 (for 17) |
| C3 | 16, 19 | 12, 13, 14, 15 (for 16); 17 (for 19) |
| C4 | 18 | 16, 17 |
| C5 | 20 | 18, 19 |
| C6 | 21 | 20 |
| C7 | 22 | 21, 09 |
| C8 | 23, then 24 | 22 |
| D | 25, 26, 27, 28, 29, 30, 31, 32, 33 | S1 (and 31 before the restriction parts of 32) |
| D' | 34 | 25, 33, and a written threat-model review |
| E | 35, 36 in parallel; then 37 | W1 |
| F | 38 | P1 |
| G | 39 | D1 |
| H0 | 40 | O1 |
| H1 | 41 | 40 |
| H2 | 42, 43 | 41 |
| H3 | 44, 46 | 42, 43 (46 runs on beside 45) |
| H4 | 45 | 44 |
| H5 | 47 | 45 |
| H6 | 48, 49 | 47 |
| H7 | 50 | 49 |
| H8 | 51 | 50 |
| H9 | 52 | 51 |
| H10 | 53 | 46, 52 |
| H11 | 54 | 48, 53 |
| H12 | 55 | 54 |

In phase H the switch branches (47, 49, 50, 51, 52) are serial on purpose: one agent at a time. A team may
start rewriting its templates while the agent before it switches, but its branch is gated and merged only after
that switch is merged.

Two people or two agents working at once should take branches of the same wave. Branches of one wave touch
different folders (listed per branch), so they merge without conflict; the two shared places are the cell
template in `deploy/compose/` and `generated/`, which are changed in small, separate commits and re-rendered
or regenerated after each merge.

## 4. The branches, in build order

### Phase A - walking skeleton

**01 `feat/skeleton-compose-and-stubs`**

- **Delivers**: repository hygiene (`.gitattributes` forcing LF, `.gitignore`); the base image
  `ifp/python-base` with a first `libs/ifp_common` (settings, JSON logs, error body, health endpoints); the
  service template; **every in-house service as a stub** on port 8000 with `/healthz` and `/readyz`; the
  derived database image `ifp/postgres` with first-start scripts per server role; the Compose files (root
  file, global file, cell template, renderer, two rendered cell files) with all networks, address ranges,
  volumes, limits, log rotation, health checks and `depends_on`; the jobs `preflight`, `volumes-init`,
  `keys-init`, `welcome` (printing the addresses and "no logins yet"); Keycloak, Kafka, OPA and the front
  door started for real but empty; Ontop slots, agent containers, the local model and the embedding service
  as placeholders that keep their final names and networks; the empty test runners of profile `test`.
- **Folders**: repository root, `deploy/`, `libs/`, `services/*` (stubs), `agents/_runtime` (stub), `tools/`,
  `tests/` (runners).
- **Depends on**: nothing. **Parallel with**: nothing - everything else builds on it.
- **Acceptance checks**:
  - `docker compose config --quiet` -> no error, no warning about unset variables (CPS-01).
  - `docker compose up --build -d` then `docker compose wait welcome`* -> exit code 0; `docker compose logs
    welcome` shows the five addresses.
  - `docker compose ps` -> every standing container "healthy"; 10 slots, 2 steward Ontop endpoints, 8 agent
    containers, 4 query API instances and 6 database servers per cell (CPS-04).
  - Compose file checks CPS-02 to CPS-22 pass, including the network table and the call matrix (CPS-08,
    CPS-09).
  - `curl http://localhost:8080/` from the host -> a placeholder page; ports 8081, 8082, 8090, 8091 answer.
  - `docker compose down -v` then the one command again -> the same result.
- **Merge gate**: the standard gate. This branch creates the gate.

### Phase B - foundations

**02 `docs/contracts`** (a documentation branch; it keeps its `docs/` name)

- **Delivers**: `docs/contracts/` - the API of every service; token, assertion and envelope formats; the
  audit event format and names; the error codes; the layout of `generated/`; the registry data model; the
  agent run protocol (open run, next step, hand back envelopes, answer of record); the settings of each
  service.
- **Folders**: `docs/contracts/`.
- **Depends on**: 01. **Parallel with**: 04, 15.
- **Acceptance checks**: every service of design section 2 has a contract page; every call of the call matrix
  (design 14) has an operation; every OpenAPI file in the folder validates against the OpenAPI 3.1 schema in
  a container; a reviewer signs off the token formats against fixes A4, B1, D5, G1.
- **Merge gate**: documents only - the standard gate items 3 and 5.

**03 `feat/common-tokens-and-envelopes`**

- **Delivers**: the full shared library: service assertions, session-token checks, envelope signing and
  verification, keyed hashes, the audit client, the migration helper with its advisory lock, the wall-set
  function, key loading from files.
- **Folders**: `libs/ifp_common/`, `deploy/images/python-base/`.
- **Depends on**: 02. **Parallel with**: 05, 06.
- **Acceptance checks**: `docker build --target test -f deploy/images/python-base/Dockerfile .` -> LIB-01 to
  LIB-23 pass; in particular "never two wall scopes in one token" (LIB-10), replayed assertion refused
  (LIB-07), changed envelope refused (LIB-12).
- **Merge gate**: the standard gate. Every stub still starts on the new base image.

**04 `feat/semantics-ontology`**

- **Delivers**: the lean ontology in eight domains with SHACL shapes, a FIBO link or "no equivalent" marker
  on every class, the eight core graphs named, the "describes a person" marks, the glossary, the invented
  stand-in taxonomies with dated membership.
- **Folders**: `ontology/`.
- **Depends on**: 01. **Parallel with**: 02, 15.
- **Acceptance checks**: OLG-01 to OLG-13 pass in a container (a small checker until the compiler exists).
- **Merge gate**: the standard gate.

**05 `feat/semantics-data-products`**

- **Delivers**: one folder per data product in the five families: contract, mapping, wall rule, residency
  tag, declared inputs, synthetic registration, generator; the jobs `ref-publish` and `seed-data` as real
  generators; the marker values, the restated figure, the two-wall row, the wrong-residency row.
- **Folders**: `data-products/`, `services/ingest/` (generator command only).
- **Depends on**: 04. **Parallel with**: 03, 06.
- **Acceptance checks**: DPR-01 to DPR-13, DPR-17 to DPR-19 pass; `docker compose run --rm ref-publish` and
  `seed-data-eu` write packs and manifests; a second run changes nothing (DPR-14).
- **Merge gate**: the standard gate.

**06 `feat/semantics-agent-contracts`**

- **Delivers**: for each of the five agents: semantic contract, projection spec (with each relation chain and
  its depth), query templates, test questions with expected answers computed in SQL, instructions. **The Risk
  agent's slice template first.** The sample system's contract in `systems/`.
- **Folders**: `agents/research|risk|client|trading|ops/`, `systems/`.
- **Depends on**: 04. **Parallel with**: 03, 05.
- **Acceptance checks**: every contract and spec validates against its schema; every term exists in the
  ontology; no SQL or code in a spec; each agent has at least five test questions with expected answers.
- **Merge gate**: the standard gate.

**07 `feat/policy-opa-bundle`**

- **Delivers**: the rules and data in `policy/` (named wall scopes, role -> agent table, purposes, model
  routing table, "scope within entitlements"), their unit tests, and the derived read-only OPA image with a
  health probe.
- **Folders**: `policy/`, `deploy/images/opa/`.
- **Depends on**: 02, 06. **Parallel with**: 08, 09.
- **Acceptance checks**: `docker build --target test -f deploy/images/opa/Dockerfile .` -> POL-01 to POL-18,
  POL-22, POL-25 pass; the container is healthy in the stack; writes to its interface are refused (POL-19).
- **Merge gate**: the standard gate.

**08 `feat/compiler-schema-and-generated`**

- **Delivers**: the schema compiler and its tests; the first committed `generated/`: record-table migrations,
  Ontop mappings and steward lenses, per-contract OpenAPI documents and MCP tool lists, templates with the
  compiler-inserted identity check, data checks, policy data.
- **Folders**: `compiler/`, `generated/`.
- **Depends on**: 04, 05, 06. **Parallel with**: 07, 09.
- **Acceptance checks**: `docker build --target test -f compiler/Dockerfile .` -> CMP-01 to CMP-12, CMP-14,
  CMP-15, CMP-18 to CMP-22 and OLG-14, OLG-15 pass; regenerating changes nothing.
- **Merge gate**: the standard gate.

**09 `feat/identity-keycloak-realm`**

- **Delivers**: the committed demo realm (users for every role in each cell, groups per mandate and
  restricted list, regions, the two portal clients, the sample system's client, 5-minute access tokens, token
  exchange) with fixed demo secrets; the derived Keycloak image; `welcome` now prints the logins from the
  realm file.
- **Folders**: `deploy/images/keycloak/`, `services/welcome/`.
- **Depends on**: 01, 07 (wall and role names). **Parallel with**: 08, and the first branches of phase C that
  do not need sign-in (10, 11, 14).
- **Acceptance checks**: KCK-01 to KCK-10, KCK-18 pass; `docker compose logs welcome` lists every demo login;
  each printed login obtains a token whose claims match (KCK-05); the admin console is not reachable from the
  host (KCK-12).
- **Merge gate**: the standard gate.

### Phase C - the vertical slice

Each branch below ends with a **slice check**: the slice question, as far as the path now reaches.

**10 `feat/record-audit-service`**

- **Delivers**: the audit service (chain with keyed hashes, per-person encryption, anchor volume, receipts,
  release of stored answers only with a session token, opened/closed events, `release.loaded`), the anchor
  reader, the verify command (the command line of `audit-service`:
  `docker compose exec audit-service-<cell> python -m app.cli verify`).
- **Folders**: `services/audit-service/`, `services/audit-anchor/`, `deploy/db/` (audit role scripts).
- **Depends on**: 03. **Parallel with**: 11, 14.
- **Acceptance checks**: AUD-01 to AUD-14, AUD-18 to AUD-21 and DBA-01 to DBA-10 pass.
  **Slice check**: a test client writes `question.received` and reads its receipt; verify reports "intact".
- **Merge gate**: the standard gate + L2 of the audit service.

**11 `feat/record-catalog-api`**

- **Delivers**: the catalog service: products, lineage, quality, freshness, glossary, the synthetic flag,
  filtering by wall scope.
- **Folders**: `services/catalog-api/`.
- **Depends on**: 03, 05. **Parallel with**: 10, 14.
- **Acceptance checks**: CAT-01 to CAT-14, DBP-01 to DBP-09 pass.
  **Slice check**: the products feeding the Risk contract are registered and flagged synthetic.
- **Merge gate**: the standard gate + L2.

**12 `feat/record-ingest-ep1`**

- **Delivers**: batch ingestion as the real EP1, in the container `ingest-batch-<cell>`: generated migrations
  applied, mapping, validation, entity resolution, tagging with wall sets, the lineage check on derived products, the quarantine, run events.
- **Folders**: `services/ingest/`, `deploy/db/` (record role scripts).
- **Depends on**: 08, 10, 11. **Parallel with**: 13, 17.
- **Acceptance checks**: ING-01 to ING-18, ING-20 and DBR-01 to DBR-17 pass.
  **Slice check**: after the one command, the holdings and factor exposures of `M-EU-001` are in `record-db`
  with walls {`M-EU-001`}; the US-resident row was refused (ING-04).
- **Merge gate**: the standard gate + L2 of `ingest-batch`.

**13 `feat/serving-registry-api`**

- **Delivers**: the registry of dynamic state: builds, slots, queue, restrictions; atomic switch; filtering
  by wall scope; the deny list readable by the query API only.
- **Folders**: `services/registry-api/`.
- **Depends on**: 03, 10 (it files its events there). **Parallel with**: 12, 17.
- **Acceptance checks**: REG-01 to REG-18 pass.
- **Merge gate**: the standard gate + L2.

**14 `feat/serving-ontop-supervisor`**

- **Delivers**: the derived Ontop image with the supervisor: admission check, re-pointing in place, health
  ("idle" or a probe), heap and pool settings; the placeholder slots become real; `docs/accepted-risks/ontop.md`.
- **Folders**: `deploy/images/ontop/`, `docs/accepted-risks/`.
- **Depends on**: 03, 08. **Parallel with**: 10, 11.
- **Acceptance checks**: ONT-01 to ONT-18, ONT-24, ONT-25 pass; in the stack all 10 slots per cell report
  "idle" and no Java runs (ONT-08).
  **Slice check**: against a hand-made fixture build, the slice template returns the expected rows (ONT-10).
- **Merge gate**: the standard gate + L2 of the image.

**15 `feat/serving-embedding-and-model-fetch`**

- **Delivers**: the job `model-fetch` with pinned checksums and licences; the real embedding container on the
  shared read-only `models` volume.
- **Folders**: `services/model-fetch/`, cell template.
- **Depends on**: 01. **Parallel with**: anything in phase B.
- **Acceptance checks**: JMF-01 to JMF-07 pass; a real run fetches both files (JMF-08) and a second run does
  nothing (JMF-04); EMB-01 to EMB-05 pass.
- **Merge gate**: the standard gate. The start check now includes a real download; its time is noted.

**16 `feat/serving-projection-builder`**

- **Delivers**: the builder as the real EP2 (select, weight, augment and analyse, embed, manifest, publish,
  test, switch), the hand-over of build tables to a role that cannot sign in, the per-view withheld count, the
  synthetic stamp, the job `first-builds`.
- **Folders**: `services/projection-builder/`, `services/first-builds/`, `deploy/db/` (serving role scripts).
- **Depends on**: 07, 12, 13, 14, 15. **Parallel with**: 19.
- **Acceptance checks**: BLD-01 to BLD-17, BLD-20 to BLD-25, DBS-01 to DBS-15, JFB-01 to JFB-05 pass.
  **Slice check**: after the one command the Risk {`M-EU-001`} build is live on a slot; a probe through the
  supervisor returns the expected rows; no `M-EU-002` marker is in the build (BLD-02). Other demo builds may
  be live or reported failed - they do not block (fix H2).
- **Merge gate**: the standard gate + L2 of the builder + the first L3 test (build live and probed).

**17 `feat/access-session-service`**

- **Delivers**: the session service: Keycloak token checks, contexts, one-wall-scope session tokens with run
  id, conversation id and question hash, the second check through `opa`, session closure.
- **Folders**: `services/session-service/`.
- **Depends on**: 03, 07, 09, 10. **Parallel with**: 12, 13.
- **Acceptance checks**: SES-01 to SES-09, SES-16, SES-20 to SES-22 pass.
  **Slice check**: the demo risk analyst's Keycloak token yields a session token for {`M-EU-001`}; a request
  for {`M-EU-002`} is refused (SES-02).
- **Merge gate**: the standard gate + L2.

**18 `feat/access-query-api-rest`**

- **Delivers**: the query API as the real EP3 over REST: token and assertion checks, closed-session check,
  policy, live build look-up, opened/closed audit events, the identity probe, typed encoders, the call to the
  supervisor, restrictions, the signed envelope.
- **Folders**: `services/query-api/`.
- **Depends on**: 13, 14, 16, 17. **Parallel with**: nothing (it joins the two halves).
- **Acceptance checks**: QRY-01 to QRY-12, QRY-14, QRY-20, QRY-27 (REST part), QRY-31 pass.
  **Slice check (L3)**: a test client with the risk analyst's session token calls
  `POST /v1/risk/factor_exposure_changes` and gets a signed envelope equal to the expected answer (QRY-01).
- **Merge gate**: the standard gate + L2 + L3.

**19 `feat/access-llm-gateway-stub`**

- **Delivers**: the LLM gateway as the real EP4 with the stub route: the run transcript it owns, "next step",
  envelope checks, the routing rule through `opa`, opened/closed events, the answer of record, the route
  preview for a context.
- **Folders**: `services/llm-gateway/`.
- **Depends on**: 03, 07, 10, 17. **Parallel with**: 16.
- **Acceptance checks**: LLM-01 to LLM-19, LLM-34 pass (hosted route answers "not configured").
- **Merge gate**: the standard gate.

**20 `feat/agents-runtime`**

- **Delivers**: the agent runtime (run contract, tool loop, `model` and `guided` plan modes, one process per
  run, one wall scope per container); the Risk team layer; `agent-risk-m001-eu` and its US mirror become real;
  the first version of the hostile agent image.
- **Folders**: `agents/_runtime/`, `agents/risk/`, `tests/hostile-agent/`.
- **Depends on**: 18, 19. **Parallel with**: nothing.
- **Acceptance checks**: ART-01 to ART-11 pass; ARK-01, ARK-02 pass.
  **Slice check (L3)**: a test client plays `ask-service`: opens a run at the gateway, starts the agent, and
  the gateway records a final answer whose figures come from the envelope (ART-12).
- **Merge gate**: the standard gate + L3.

**21 `feat/agents-ask-service`**

- **Delivers**: the ask service: contexts, turns with owner and context, routing, session, run, watching the
  agent, fetching the answer of record, verifying envelopes, filing, releasing, closing the session; the
  progress event stream with resume.
- **Folders**: `services/ask-service/`.
- **Depends on**: 10, 13, 15, 17, 19, 20. **Parallel with**: nothing.
- **Acceptance checks**: ASK-01 to ASK-16, ASK-21, ASK-22, ASK-25 pass.
  **Slice check (L3)**: `slim-tests` asks the slice question with the risk analyst's Keycloak token and gets
  a filed answer with a receipt (ASK-11); the session is refused afterwards (ASK-16).
- **Merge gate**: the standard gate + L2 + L3.

**22 `feat/portal-django-bff`**

- **Delivers**: the Django back end: sign-in against Keycloak, cookie per cell, CSRF, encrypted token store
  with refresh and exchange, the `/api/v1/` pass-through for contexts, turns and the event stream, the
  conversation index with generated titles, its committed OpenAPI document.
- **Folders**: `portal/api/`, `portal/api-contract/`, `deploy/db/` (portal role scripts).
- **Depends on**: 09, 21. **Parallel with**: 23 can start against the committed OpenAPI document.
- **Acceptance checks**: PRT-01 to PRT-06, PRT-08 to PRT-10, PRT-12 to PRT-15, PRT-18 to PRT-21, PRT-24 and
  DBO-01 to DBO-07 pass.
  **Slice check**: a scripted sign-in and `POST /api/v1/turns` through the portal return the filed answer.
- **Merge gate**: the standard gate + L2 + L3.

**23 `feat/portal-react-web`**

- **Delivers**: the React application for the slice: sign-in, context picker, Ask (agent chip, time chip,
  model route before sending), Answer with Facts, Time, Withheld, Receipt, the refusal sentences; the typed
  client; unit tests in the Node build stage.
- **Folders**: `portal/web/`.
- **Depends on**: 22. **Parallel with**: 24.
- **Acceptance checks**: WEB-01 to WEB-06 pass in `docker build --target test portal/web`.
- **Merge gate**: the standard gate.

**24 `feat/edge-front-door`**

- **Delivers**: the front-door image with the React build copied in and the final forwarding rules: 8080,
  8081 to the portals, 8082 to the realm's sign-in paths only; `welcome` in its final form.
- **Folders**: `deploy/images/edge/`, `services/welcome/`.
- **Depends on**: 22, 23. **Parallel with**: 23 (rules), then needs its build.
- **Acceptance checks**: EDG-01 to EDG-12, EDG-17, EDG-18 and JWL-01 to JWL-14 pass.
  **Slice check = milestone S1**: after the one command, a person opens `http://localhost:8080`, signs in
  with the printed login of the EU risk analyst, picks "Mandate M-EU-001 (EU)", asks the slice question and
  reads a cited answer with a receipt (WEB-07 to WEB-10, by hand and by a first browser test).
- **Merge gate**: the standard gate + L3 + the S1 check.

### Phase D - widening

All of these start from S1 and can be built in parallel, except where noted.

**25 `feat/agents-five-teams`**

- **Delivers**: the team layers of Research, Client, Trading and Ops; all eight agent containers per cell
  real; all eight demo builds expected live in both cells; each agent's test questions as L4 tests.
- **Folders**: `agents/research|client|trading|ops/`.
- **Depends on**: S1. **Parallel with**: 26 to 33.
- **Acceptance checks**: ARS-01 to ARS-05, ACL-01 to ACL-06, ACL-14, ACL-15, ATR-01 to ATR-03, AOP-01 to
  AOP-07, ARK-04 to ARK-07 pass with the stub model; JFB-06 (16 builds live).
- **Merge gate**: the standard gate + L3 + these L4 cases.

**26 `feat/access-query-api-mcp-and-platform-ops`**

- **Delivers**: the MCP surface with the same operations as REST and a parity test; the platform operations
  `semantic_search`, `series_at`, `catalog_lookup`; the stored-SQL fallback switch (decision D14).
- **Folders**: `services/query-api/`.
- **Depends on**: 18. **Parallel with**: the rest of phase D.
- **Acceptance checks**: QRY-13, QRY-15, QRY-18, QRY-19, QRY-28, QRY-29 pass; ARS-06, ARS-09, ARS-10 pass
  once 25 is merged.
- **Merge gate**: the standard gate + L2 + L3.

**27 `feat/serving-builds-on-request`**

- **Delivers**: builds for an earlier time pair on request: `request_build`, caps, temporary builds in spare
  slots with expiry, the cut-off rule of fix E4, structural tests only, the "build one" flow in `ask-service`
  and on the screen.
- **Folders**: `services/projection-builder/`, `services/query-api/`, `services/registry-api/`,
  `services/ask-service/`, `portal/web/`.
- **Depends on**: S1. **Parallel with**: the rest of phase D (small, separate commits in shared services).
- **Acceptance checks**: BLD-18, BLD-19, QRY-22, REG-07, REG-08, ARK-08, WEB-14 pass.
- **Merge gate**: the standard gate + L2 + L3.

**28 `feat/access-local-model`**

- **Delivers**: the real `local-llm` container per cell (llama.cpp server, the fetched model file, tool
  calling on, thinking off); the gateway's `llama` route as the default; `LOCAL_ROUTE=stub` kept for tests.
- **Folders**: cell template, `services/llm-gateway/`, `agents/_runtime/` (guided mode tuning).
- **Depends on**: 15, 19, 20. **Parallel with**: the rest of phase D.
- **Acceptance checks**: LLC-01, LLC-02, LLC-06 to LLC-09, LLC-11 to LLC-14 pass; LLC-03 to LLC-05 and LLC-10
  are run and their figures recorded (tool-call pass rate, answer time, memory - not yet gated*); LLM-32 and
  ARK-12 give an answer with citations from the real model.
- **Merge gate**: the standard gate, run once with the default route and once with `LOCAL_ROUTE=stub`.

**29 `feat/access-hosted-route-and-fake`**

- **Delivers**: the hosted route through the vendor's client library, on only when `ANTHROPIC_API_KEY` is
  set; the model proxy `llm-egress` with its one allowed host; the `fake-anthropic` container in profile
  `test`.
- **Folders**: `services/llm-gateway/`, `tests/fake-anthropic/`, cell template.
- **Depends on**: 19. **Parallel with**: the rest of phase D.
- **Acceptance checks**: LLM-20 to LLM-31 pass against the fake server with no real key anywhere; with no
  key and no profile `test`, the hosted route answers "not configured" (LLM-16).
- **Merge gate**: the standard gate + these L4 cases.

**30 `feat/stream-ticks-and-live-db`**

- **Delivers**: the tick replay, the tick consumer as EP1 for ticks, the live database with row-level
  security, `latest_value` in the query API with the "latest only" rule.
- **Folders**: `services/tick-replay/`, `services/tick-ingest/`, `services/query-api/`, `deploy/db/` (live
  role scripts).
- **Depends on**: 12, 18. **Parallel with**: the rest of phase D.
- **Acceptance checks**: TRP-01 to TRP-09, TIN-01 to TIN-14, DBL-01 to DBL-14, QRY-16, QRY-17 pass; ATR-04 to
  ATR-08 pass once 25 is merged.
- **Merge gate**: the standard gate + L2 + L3.

**31 `feat/steward-route-and-oversight`**

- **Delivers**: `steward-query` and the two steward Ontop endpoints with lenses; `oversight-service` with
  two-person approvals checked by the session service (all-walls sessions, restrictions in both directions,
  erasure); the standing notice after a restriction; the steward and oversight screens.
- **Folders**: `services/oversight-service/`, `services/query-api/` (steward settings),
  `services/session-service/`, `services/ask-service/` (pass-through), `portal/api/`, `portal/web/`.
- **Depends on**: S1. **Parallel with**: the rest of phase D.
- **Acceptance checks**: OVS-01 to OVS-16, SES-10 to SES-13, QRY-24, REG-12 to REG-14, AUD-10, AUD-11,
  CMP-17, ARS-08, WEB-20, WEB-21 pass.
- **Merge gate**: the standard gate + L2 + L3.

**32 `feat/portal-history-and-reopen`**

- **Delivers**: history, reopening a stored answer under today's rules, follow-up questions with
  platform-built history, feedback (rating + category), the library, the Help screen, the remaining refusal
  screens.
- **Folders**: `services/ask-service/`, `services/query-api/` (`reopen_answer`), `portal/api/`, `portal/web/`.
- **Depends on**: S1; the "since restricted" case needs 31. **Parallel with**: the rest of phase D.
- **Acceptance checks**: ASK-17 to ASK-20, QRY-21, AUD-08, AUD-09, PRT-07, PRT-11, WEB-15, WEB-16, WEB-19,
  WEB-22, ACL-12, ACL-13 pass.
- **Merge gate**: the standard gate + L2 + L3.

**33 `feat/systems-door`**

- **Delivers**: `systems-query`, `api-door` on ports 8090 and 8091, the registered sample system with a
  "no wall" token bound to its own key.
- **Folders**: `services/query-api/` (systems settings), `services/session-service/`, `systems/`,
  `deploy/images/edge/` (door rules), `services/sample-system/`.
- **Depends on**: 17, 18. **Parallel with**: the rest of phase D.
- **Acceptance checks**: SES-14, SES-15, QRY-25, QRY-26, EDG-13 to EDG-15, CMP-22, JKI-12 pass.
- **Merge gate**: the standard gate + L3.

**34 `feat/xregion-broker`**

- **Delivers**: first a written threat-model review of the cross-region outline (design 7.8); then the
  broker, the cross-region context, aggregate-only sessions, minimum group size and query budget, the
  aggregate flag on envelopes. `ask-service` hands the request to the broker over the network `<cell>-xr`
  (design 7.2, and the call-matrix row `ask-service` -> `xregion-broker` in design 14). The broker joins the
  default start.
- **Folders**: `docs/` (the review), `services/xregion-broker/`, `services/query-api/`,
  `services/session-service/`, `services/llm-gateway/`, `services/ask-service/`, `portal/`.
- **Depends on**: 25, 33, and the review being accepted. **Parallel with**: phase E preparation.
- **Acceptance checks**: XRB-01 to XRB-14 pass.
- **Merge gate**: the standard gate + L4 cross-region cases. If the review is not accepted in time, this
  branch is left out of the build and listed in `docs/design/left-out.md`; nothing else depends on it.
- **Status**: left out of this build. The owner chose to build the EU cell only, so the review is not written
  and the branch is not built; listed in `docs/design/left-out.md`, section 4 (cross-region questions).

### Phase E - proof

**35 `feat/proof-barrier-and-contract-tests`**

- **Delivers**: the complete `wall-tests` suite (every "blocked by construction" line of design 14, every
  barrier case of the plans, the full hostile-agent run, the search of all logs and stores for marker
  values), and `contract-tests` (generated requests against every OpenAPI document).
- **Folders**: `tests/walls/`, `tests/hostile-agent/`, `tests/contracts/`.
- **Depends on**: W1. **Parallel with**: 36.
- **Acceptance checks**: `LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests` -> all pass,
  including ART-30 to ART-45, CPS-24 to CPS-26, DBS-17, DBS-18 and every "L4 ... no route" case;
  `... run --rm contract-tests` -> QRY-27 passes for every contract.
- **Merge gate**: the standard gate + the two suites green.
- **Status**: built. The folders are the repo's `tests/wall/` and `tests/contract/` (singular); the variable is
  `IFP_LOCAL_ROUTE`. The acceptance command (accepted by the owner) is `sh tests/wall/check.sh`, the full barrier
  suite driven from the host because no check container may mount the Docker socket;
  `docker compose --profile test run --rm wall-tests-<cell>` is its part 1 (the unregistered caller). QRY-27 runs in
  `contract-tests-<cell>` against the one document the systems door serves (`sys-sample-dashboard`); the agent
  contracts keep it in query-api's L2, the other-region form a strict expected failure until 34. The hostile run
  (`check.sh --hostile`) stops `agent-client-m001-eu` and is run at the gate. The cross-door reach of the
  outward containers is a stated limit of design 14. The agents' answer cases ACL-11, ARS-11, ARS-14, ARK-09
  (answer half) and ARK-14 moved to 37.

**36 `feat/proof-browser-tests`**

- **Delivers**: the browser suite through the real front door, for every demo user and both cells.
- **Folders**: `tests/e2e/`.
- **Depends on**: W1. **Parallel with**: 35.
- **Acceptance checks**: `LOCAL_ROUTE=stub docker compose --profile test run --rm e2e` -> WEB-07 to WEB-25
  pass; every demo user asks a suggested question of their agent and gets a cited answer (WEB-12).
- **Merge gate**: the standard gate + the suite green.

**37 `feat/proof-clean-run-and-runbook`**

- **Delivers**: a clean-state run of the one command on a machine with only Docker, with the default routes
  (local model for real), and `docs/runbook.md` with the **measured** figures: image sizes, disk used, memory
  in use, cold and warm start times, time of the sixteen first builds, answer time of the local model; the
  design's estimates corrected; the list of open points for the owner refreshed.
- **Folders**: `docs/runbook.md`, `docs/design/` (corrections), Compose limits if the measurements ask for it.
- **Depends on**: 35, 36. **Parallel with**: nothing.
- **Acceptance checks**: the definition of done below, item by item.
- **Merge gate**: the definition of done.
- **Status**: built. The clean run, its figures and the checks run are in `docs/runbook.md`; the open points
  it found are in `docs/design/left-out.md`, section 6.

### Phase F - design

Added by the owner on 2026-12-24, after the build: the portal works but its look is plain (one hand-written
style sheet). The owner chose the Mantine component library over Bootstrap and approved mock-ups of five
screens (the portal's sign-in page, the sign-in service's form, Ask with one look per agent, an answer's Facts
tab, an answer's Graph tab). This phase changes presentation only: no contract, route, call or check of the
platform changes.

**38 `feat/portal-design-mantine`**

- **Delivers**:
  - **Mantine** in `portal/web` (exact pins in the lock file, licences listed with the others): a theme with
    one blue for actions and one colour and icon per agent (risk orange, research violet, client indigo,
    trading teal, ops green), the Inter font **bundled** with the page (no font or script fetched from the
    internet at run time), and a dark mode.
  - **The frame**: a top bar with the product, the cell badge, the menu, the person, their role and Sign out;
    the demo banner; the working context as a band with its barrier badge and "Change context".
  - **Sign in**: the portal's sign-in page as a landing page (what the platform does, the cell, the Sign in
    button), and a **Keycloak login theme** in the same look, built into the Keycloak image, with the demo
    password hint.
  - **One look per agent on Ask**: the person's agents (only those of their role and context, as today) as a
    list with icon and colour; for the chosen agent a card with its description and the data it reads, the
    question box, the agent and time controls, the model route line beside Send, suggested questions as cards,
    and recent conversations with that agent. The look comes from the agent's id: nothing new is asked of the
    platform.
  - **The answer**: numbered citations in the text; the dates and the model as labels; "Evidence verified";
    real tabs (Facts, Graph, Time, Withheld, Receipt) with counts; facts as a table with a source label per row;
    refusals as notices with a title, the platform's sentence, the reference and the next step as a button;
    loading and empty states while an answer streams or a build is requested.
  - **The graph** (still React Flow and elkjs, branch 36): node colour and shape by kind (mandate, fund,
    holding, issuer, factor, and the other classes of the ontology), edge labels, a legend, zoom and fit
    controls, and a details panel for the selected node, with "Show in Facts" and "Ask the <agent> about it".
  - **The other screens in the same look**: History and Library as lists, Help, the steward and oversight
    screens as tables, a narrow-screen layout (the menu folds, wide tables scroll).
- **Folders**: `portal/web/`, `deploy/images/keycloak/` (the login theme), `portal/web/checks/`, `tests/e2e/`
  (selectors only).
- **Depends on**: P1. **Parallel with**: nothing (it needs the stack for the browser suite).
- **Rules**: the wording the tests and the contracts rely on stays (Sign in, "You are about to sign in to the
  EU cell.", Your question, Send, the tab names, the refusal sentences); a test that finds an element by its
  role or text is updated in the same commit as the screen it tests, never loosened; the menu still hides what a
  person cannot use, and every call is still checked by the platform; no new library without its licence in the
  list.
- **Acceptance checks**:
  - L1: `portal/web` type check, lint, unit tests and build green; the Keycloak image's tests green.
  - An accessibility check on every screen, light and dark (contrast at least 4.5:1, keyboard order, labels on
    icon buttons), with the tool chosen in the branch and its licence checked.
  - The page fetches nothing from outside the platform (a browser check that lists every request).
  - `IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e` green; `slice_browser.sh`,
    `history_browser.sh` and `s1_browser.sh` green; the welcome check first, as always.
  - Screenshots of the five approved screens and of History, Library, steward and oversight, light and dark,
    saved by the browser check for the owner to look at (not committed).
- **Merge gate**: the standard gate + the browser suites green + the owner's look at the screenshots.
- **Status**: built. Mantine 9 (the current major); the finished turn in one column; elkjs used under
  EPL-2.0 (both the owner's decisions of 2026-12-24). The owner looked at the screenshots
  (`portal/web/checks/design_browser.sh`) and approved the merge on 2026-12-24.

### Phase G - the owner's open points

Added by the owner on 2026-12-24, after going through every open point of `docs/design/left-out.md`,
section 6. Fourteen confirm an assumption or wait for compliance; these six are built.

**39 `fix/owner-open-points`**

- **Delivers** (each item numbered as in `left-out.md` 6):
  - **16, suppliers' suppliers**: an approved query template that reads the reach table (the second supplier
    step), offered to the Research agent, with a routing entry for that question, so ARS-11 ("the suppliers of
    Halcyon Robotics AG's suppliers") is answered from cited facts instead of repeating the direct suppliers.
  - **17, a price for an earlier date**: a routing entry that sends a price question with an earlier date
    (ATR-05, with "Build one") to `series_at` (closing prices) instead of `latest_value`, so it is answered
    rather than refused `live_needs_latest`.
  - **18, a down local model**: `llm-gateway` reports the local route unavailable while `local-llm-<cell>`
    does not answer its health check, so a turn ends with the existing refusal "No language model is permitted,
    or the permitted one is not running" (`no_model_permitted`); it comes back by itself when the model does.
    The case of WEB-15 that is skipped today can then be caused on purpose (stop `local-llm-<cell>`).
  - **19, base images by digest**: every third-party base image pinned by digest (as Ontop and llama.cpp
    already are), in the Dockerfiles and `docs/contracts/topology.yaml`, with the tag kept beside it for the
    reader; the digests are the ones the last gate ran on.
  - **20, the security test cases**: DBO-09, DBO-11, DBO-12 (the portal database's dump searched for tokens),
    ONT-21 (a registry entry pointing one scope at another scope's slot is refused), CPS-09 (every allowed call
    of the call matrix has a shared network), AUD-15 (the audit service stopped before a question: the turn is
    refused, nothing is answered unrecorded), each at the level its test plan names.
  - **22, the platform database's superuser**: `deploy/db/platform/` gets the local-only superuser rule the
    other databases have (`02_superuser_local_only.sql`); DBP-04 passes (no longer a strict expected failure) in
    the L2 suites of `registry-api` and `catalog-api`.
  - Added by the owner on 2026-12-24, after `tom.trader` asked the Research agent "how many issuers do you have
    in the database ?" and got "Nothing was found in this view." (no operation was chosen in `guided` mode, none
    was called; the EU cell holds 60 issuers):
    - **A, an honest reply when no operation fits**: when a run chooses no operation (`guided`) or asks for no
      tool (`model`), the turn ends with a new refusal, not the "nothing found" sentence, saying that the agent
      has no approved query for this kind of question, that nothing was looked up, and what it can answer
      (from the agent's own description). The code, its sentence and where it is decided are written into
      `api/web.md` (refusal table), `api/agent-runtime.md` (guided mode) and `api/llm-gateway.md` first.
      "Nothing was found in this view." stays for an operation that ran and returned no fact.
    - **B, count operations**: approved query templates that count issuers, instruments and funds in the
      view, in total and by sector or country, offered to the Research and Ops agents with routing entries
      ("how many issuers ...", "count all issuers"), each answer citing its count as a fact.
    - **C, plural-tolerant matching**: the `guided` planner's word match treats plain variants (a trailing
      "s", "es") as the same word, so "issuers" matches "issuer"; the local model's LLC checks and every
      agent's routing tests are run again and must still meet the owner's marks.
- **Folders**: the query templates and routing sources (and what `compiler/` generates from them under
  `generated/`), `agents/research/`, `agents/ops/`, `agents/_runtime/`, `services/llm-gateway/`, every
  `Dockerfile` with a third-party base,
  `docs/contracts/topology.yaml` (rendered again), `deploy/db/platform/`, the test folders of the six cases.
- **Depends on**: D1. **Parallel with**: nothing.
- **Rules**: contracts first (a new template, routing entry or gateway state is written into its contract
  before the code); every change has its test case in the element's TESTPLAN with the measured result; the
  answers of the other agents and questions do not change (the local model's LLC checks still meet the
  owner's marks: at least 0.75, warm answers within 30 s).
- **Acceptance checks**: L1 of every element changed; L2 of `registry-api` and `catalog-api` (DBP-04 passes);
  the compiler's and renderer's tests; ARS-11 and ATR-05 answered at L3 or on the stack; "how many issuers
  do you have in the database ?" answered with the count, and a question no operation fits refused with the
  new code; WEB-15's "no model permitted" case caused on purpose; then the standard gate from a clean start (every base image
  pulled by its digest), the local model check on the default route, and the audit trails intact.
- **Merge gate**: the standard gate + the acceptance checks above.
- **Status**: built (items 16, 17, 18, 19, 20, 22, A, B, C) and merged (main 09dad6c, milestone O1,
  2026-12-25). The O1 gate ran from a clean start on the stub route, then on the real local model; three
  checks failed first on their own faults (the teams check merged the time-fixed entry trading-q3-fixed into
  the latest-view question; WEB-15's no_model_permitted is said by the route line before sending, Send
  disabled; ATR-05's build date had no closing prices in its 30-day window) and passed after the fixes, rerun
  from a clean start. ATR-05 with "Build one" needs a free slot: run it before the build-on-request check
  or on its own volumes.
  Choices to confirm: one planted supply link (Meridian Power SA supplies Cobalt Semiconductors Inc) gives
  the demo a second supply step; the counts of a view are totals with `cross_region: false`; Ops has no
  issuer class, so it counts funds and instruments, Research issuers and instruments.

### Phase H - Neo4j replaces the virtual graph

Added by the owner on 2026-12-25. The new requirement: traversal of unknown depth and graph algorithms at
question time (paths and reach, communities, similarity; no centrality). The owner accepted drawing 07
(`architecture/07-neo4j-serving-proposal.png`, revision 7) after two independent reviews. The decisions are in
`docs/design/decisions.md`, section 4a; the open points 23 to 25 in `docs/design/left-out.md`, section 6.
Architecture first is done: this phase builds the drawing and does not redesign it. If a branch finds that
something cannot be built as drawn, it stops, and the point goes back to the owner as a change to the drawing
before any code works around it.

**Rules for the whole phase** (the owner's):

1. **Measure first, contracts before code.** Branch 40 measures. Branch 41 writes every contract change of the
   drawing's "What changes" panel, with the migration states, and every test plan. No code branch starts before
   41 is merged.
2. **Every element gets its test plan and its test code** in the branch that builds it. Cases that need a later
   branch are marked "expected to fail until <branch>" (rule 3).
3. **One agent at a time.** An agent is switched only after its parity suite and the barrier (wall), contract,
   ONT, DBO and browser suites pass with its contracts on Neo4j. A contract that reads the same builds switches
   in the same branch: the sample system reads the Ops build, and `xregion-query`'s `holding_totals` reads the
   Risk builds.
4. **The slot pools during the migration** (owner, 25 Dec 2026). The Neo4j pool has 2 extra spare slots per
   cell, outside the cap of 10. While an agent switches, its builds also get second slots outside the cap. After
   the switch its Ontop slots go and its Neo4j slots count inside the cap. So the Ontop pool keeps its 2 spares
   and the Neo4j pool has 2: "Build one" works for agents on either engine. WEB-14 and ART-44 run in every
   switch branch. The 2 extra slots go when Ontop goes.
5. **Ontop is removed only at the end** (branch 54), after every agent, the sample system and the steward
   route have switched. Until then a switch is undone by reverting its merge commit: the setting and the Ontop
   slots come back together. The `.rq` files stay until 54 for that reason.
6. **EU cell first.** The US cell is rendered from the same cell template, so it gets each change in the same
   branch. It is checked to start healthy (the start check and part 1 of the barrier suite), as in the earlier
   phases; the in-depth checks run on EU. The contracts keep both cells; nothing about US is deleted.
7. **Every branch is merged with its gate green** (rule 3). From branch 44 the start check includes the Neo4j
   slots.
8. **No Neo4j or GDS image leaves the machine.** GPLv3 is accepted only while both cells are one legal entity
   (open point 23): `ifp/*` images keep `pull_policy: never` and are never pushed to a registry.

**Slot containers per cell** (EU and US alike). The standing builds per agent: Research 2, Risk 2, Client 2,
Trading 1, Ops 1. "Inside the cap" is always 10: the Ontop pool plus the switched agents' Neo4j slots.

| State | Ontop pool | Neo4j pool | Slot containers |
|---|---|---|---|
| today, up to 43 | 10 (8 live + 2 spare) | - | 10 |
| from 44 | 10 | 2 extra spares, idle | 12 |
| during a switch, at its gate (agent with n live builds) | as before | as before + n second slots | 12 + n (at most 14) |
| after 47 (Research) | 8 | 2 + 2 extra | 12 |
| after 49 (Risk) | 6 | 4 + 2 extra | 12 |
| after 50 (Client) | 4 | 6 + 2 extra | 12 |
| after 51 (Trading) | 3 | 7 + 2 extra | 12 |
| after 52 (Ops) | 2 (the spares only) | 8 + 2 extra | 12 |
| after 54 | - | 10 (8 live + 2 spare) | 10 |

The drawing adds the 2 extra spares at the first switch. They come in branch 44 instead, idle (no JVM until
loaded*), so that 44 and 45 are tested on the stack. The steward route keeps its 2 Ontop endpoints until 53,
then has 4 Neo4j instances (2 copies, each active and standby). Each Neo4j instance is 1 to 2 GiB* until branch
40 measures it.

**The switch procedure** (branches 47, 49, 50, 51 and 52). Each switch branch:

1. Rewrites the agent's query templates as parameterised Cypher (`agents/<agent>/templates/*.cypher`) that
   passes the compiler's checker. A reader from another team checks every rewrite against its `.rq` and its
   test questions.
2. Publishes the agent's standing builds to both engines (`slot_no` and `graph_slot_no`; the pool sizes
   "during a switch").
3. Runs the parity suite (`tests/parity/`) for every operation of every contract that reads those builds.
4. With those contracts on Neo4j (`QUERY_ENGINE_<contract>=neo4j` in the branch's stack), runs: the barrier
   suite with the hostile agent (`sh tests/wall/check.sh --hostile`); `contract-tests`; the ONT cases of the
   supervisor plan (ONT-19, ONT-21 and ONT-23 on the Neo4j pool included); the DBO checks
   (`portal/api/checks/stack_dbo.sh`); the browser suites (`e2e`, `slice_browser.sh`, `history_browser.sh`,
   `s1_browser.sh`); the agent's L4 test questions; WEB-14 and ART-44 on both pools; LLC-05 and LLC-10 on the
   default route.
5. Switches: the setting is committed in the rendered cell files; the agent's Ontop slots are removed (the pool
   sizes "after"); its builds keep `graph_slot_no` only.
6. Runs step 4 again from a clean start, and records the parity and suite results in the agent's TESTPLAN.

Its merge gate: the standard gate + steps 3 to 6 green.

**40 `feat/serving-neo4j-measure`** (milestone N0)

- **Delivers**:
  - The slot base image `ifp/neo4j-slot`: Neo4j 5 Community and GDS Community, by digest and by checksum,
    the versions taken from the GDS compatibility matrix (D14 replaced), with the drawing's settings (listen on
    127.0.0.1 only, HTTP off, query log off, parameter logging off, LOAD CSV file URLs off, no APOC, a procedure
    allow-list). No supervisor yet.
  - A measuring run in a throw-away Compose project: one slot loaded with a synthetic build at `build_row_cap`
    (50,000 rows, shaped like the largest projection; the demo builds are smaller*), FastRP written at load,
    one per-request projection with the largest allowed algorithm (Louvain, Leiden, WCC, BFS, Yen, Jaccard and
    cosine similarity) at concurrency 1; and one steward instance loaded with the demo record (which
    `build_row_cap` does not cap).
  - The figures: heap, page cache and projection memory at the peak; import time; first start; the read-only
    restart (the second JVM start); FastRP time; each algorithm's time at the cap; an idle spare's memory.
  - The facts the reviews could not verify, each recorded as true or false with its evidence: the query type
    EXPLAIN reports for `SHOW` and administration commands; whether `dbms.security.procedures.allowlist` can
    exclude `dbms.*`; read-only only by restart (`server.databases.read_only`), and `ALTER DATABASE ... READ
    ONLY` refused in Community; `db.logs.query.enabled=OFF` and parameter logging off, and what `debug.log`
    holds after a failed query; FastRP vectors equal after a re-import of the same sorted CSV, and communities
    equal as partitions; `db.transaction.timeout` ends a running GDS stream call (and the projection stays in
    the catalog); the GDS estimate on a Cypher-aggregation projection; the tier of every algorithm used, in the
    pinned GDS version; the `neo4j-admin database import full` syntax; how disjoint CPU sets for the slots and
    `local-llm` can be written for a host whose CPU count is not known*.
  - From the figures: the memory limit per slot and per steward instance, the cell's new ceiling and the host
    figure (`docs/contracts/topology.md` section 7, `topology.yaml`); left-out item 24 answered.
- **Folders**: `deploy/images/neo4j-slot/` (Dockerfile, settings, `measure/`), `docs/runbook.md` (a section
  "Neo4j measured"), `docs/contracts/topology.md` (section 7), `docs/contracts/topology.yaml`,
  `docs/design/left-out.md` (item 24).
- **Depends on**: O1. **Parallel with**: nothing; every later figure and contract depends on it.
- **Test plan**: `deploy/images/neo4j-slot/TESTPLAN.md` (new): the image check (base by digest, GDS by
  checksum, licences listed, settings in force) and the measuring run as recorded cases.
- **Acceptance checks**:
  - L1 of the image: digests and checksum checked; the settings read back from the running server.
  - The measuring run gives every figure above, three runs, the slowest kept; every fact has an outcome.
  - A fact that contradicts the drawing (for example FastRP not equal after a re-import, or an algorithm
    outside Community) is written up for the owner, and branch 41 waits for the answer.
- **Merge gate**: the standard gate (no container joins the default start) + **the owner accepts the host
  figure** (the drawing estimates 52 to 80 GiB*; decision 3: measure, then raise the ceiling). If the owner does
  not accept it, phase H stops here.
- **Status**: built and merged (main 3df683b, milestone N0, 2026-12-25). Neo4j 5.26.35 Community and GDS
  2.13.16; a slot peaks at 1,689 MiB at the cap, a steward instance at 944 MiB (`docs/runbook.md` 3.6). The owner
  accepted the host figure (2,048 MiB per slot, 1,152 MiB per steward instance, ceiling 74,752 MiB, 81 GiB for
  Docker during the migration) and decided the measured points (`left-out.md` item 24): import with one thread,
  a size rule per subgraph type, guard 1 as the steward barrier, the GDS licence with item 23.

- **Status of 41 to 52** (one entry for the parallel push): written in parallel and merged on
  `integration/phase-h` (the owner relaxed rule 3 for this push, 25 Dec 2026): 41 `docs/contracts-neo4j`, 42
  `feat/serving-neo4j-slot`, 43 `feat/compiler-cypher`, 44 `feat/serving-builder-neo4j`, 45
  `feat/access-query-api-neo4j`, 46 `feat/steward-route-neo4j`, 47 and 48 together on `feat/research-neo4j`, 49
  to 52 together on `feat/agents-neo4j`, then the integration fixes; gated there and merged (main 96a4b7b,
  2026-12-26). **Research is switched** (`QUERY_ENGINE_RESEARCH=neo4j`, `REGISTRY_ENGINE_RESEARCH=neo4j`, pools
  8 Ontop + 4 Neo4j per cell); Risk, Client, Trading and Ops have their Cypher templates and pass their parity
  runs (L2) but stay on Ontop, the default, until their switches. Owner decisions on the way: Research has no
  Ontop fallback; similarity (jaccard, cosine) runs as a size-rule count, then the stream (decisions.md 4a).
  Gate at 44abc5f: clean start 8 of 8 live per cell; e2e, contract tests, wall (every barrier, Neo4j rows of each
  scope, the hostile agent, the algorithm loop stopped by the per-person cap), the agents' stack check, ATR-05,
  the real-model suites and the audit chains. Milestone N1 is **not** reached: the switches of 49 to 52 remain.
  Known weakness: `services/registry-api/checks/stack.sh` can race the running builder for its own request.

**41 `docs/contracts-neo4j`** (a documentation branch)

- **Delivers**: every contract change of the drawing's "What changes" panel, before any code. Each states the
  migration states (two engines, two pools) and marks what goes in branch 54.
  - `api/query-api.md`: step 12 (the SQL identity probe on staging only) and step 13 (`POST /v1/run` to the slot
    supervisor); the kinds `traversal` and `algorithm`; the budgets (20 s for those two kinds; look-ups keep
    `QUERY_TIMEOUT_SECONDS`; `TURN_TIMEOUT_SECONDS` stays the hard stop); the deny expansion and `$deny`;
    `derived_withheld`, `algorithm_busy`, `algorithm_too_large`, `operation_budget_spent`; the algorithm lock;
    decimals restored; `restriction_check` on stored envelopes of retired builds; steward mode with Cypher and
    the result rule; the engine switch per contract (`QUERY_ENGINE_<contract>`) and one for the steward route.
  - `api/ontop-supervisor.md` becomes the Neo4j supervisor contract (`api/neo4j-supervisor.md`): slot mode and
    steward mode, `/v1/run`, admission checks 1 to 7, the load sequences, the sweeper, the status route, `$deny`
    never logged. The Ontop sections stay, marked "until branch 54".
  - `tokens.md` 3.2 (the audiences `neo4j-slot-NN` and `graph-slot`; both session audiences accepted for one
    token lifetime at the cut-over); the envelope kinds; the marks `derived` and `model-derived`;
    `assignment.json` with the Neo4j password.
  - `api/registry-api.md` 2, 4 and 5: the membership record, kept as long as the audit trail;
    `POST /v1/builds/restricted-membership` and its callers (yes or no only, so no wall filter); `graph_slot_no`;
    two pools with `REGISTRY_SLOT_COUNT` per pool; the requested-build rule per pool; slots receive the expanded
    list per query.
  - `generated-layout.md` 4.4: the checker's **closed** allow-list written out by name (every clause,
    expression, function and procedure; no `gds.*` wildcard; the functions only the compiler may write marked as
    such), every rule of today's 4.4 carried over under its name, the aggregate rules; the encoder table; 5
    (caps); 7.3 (steward); 7.5.
  - `data-model.md` 3.3: the staging schema stays as the load source; `d_`, `score` and `reach_` are never
    imported; the form of the ontology-to-label map.
  - `api/opa-policy.md` (the kinds, the calls per session and per person, the caps from `policy/caps.yaml`);
    `api/llm-gateway.md` and `api/agent-runtime.md` (their caps move into `caps.yaml`).
  - `api/session-service.md`, `api/projection-builder.md` (export, publish tests, the build-test audience),
    `api/jobs.md` (first-builds, the two steward loaders), `api/ingest.md` (the steward reload trigger),
    `api/audit-service.md` (the receipt: engine, versions, slot, seed, caps, steps, complete or stopped; the
    steward's Cypher text), `api/web.md`, `api/oversight-service.md`, `README.md` 4.4 (the error codes).
  - `topology.md` and `topology.yaml`: the images, the slot data volumes, the pools per state (the table
    above), the steward instances and loaders, allowed calls 55, 56 and 79, slots off `<cell>-serving-db`,
    memory from branch 40, `preflight`.
  - `docs/design/design.md` 7.6 and 14; `decisions.md` section 4 (the Ontop consequences).
  - The test plans: `docs/test-plans/neo4j-supervisor.md` (from `ontop-supervisor.md`; ONT ids kept where a
    case carries over, new cases after ONT-25), `schema-compiler.md`, `query-api.md`, `projection-builder.md`,
    `registry-api.md`, `db-serving.md`, `tests/wall/TESTPLAN.md` (the drawing's "Suite -> what changes" table),
    `tests/parity/TESTPLAN.md` (new), the steward loaders' plan; `docs/traceability.md`.
- **Folders**: `docs/contracts/`, `docs/test-plans/`, `docs/design/`, `tests/wall/TESTPLAN.md`,
  `tests/parity/TESTPLAN.md`, `docs/traceability.md`.
- **Depends on**: 40. **Parallel with**: nothing.
- **Test plan**: this branch writes them.
- **Acceptance checks**: every line of the drawing's "What changes" panel has its contract section; every row of
  its "Suite -> what changes" table has its test cases; every OpenAPI file still validates (as in branch 02); a
  reviewer who did not write them signs off the allow-list (closed, one entry per function) and the steward
  guard list against review findings B1, B2 and R5; nothing in `docs/contracts/` says "Ontop" without "until
  branch 54".
- **Merge gate**: documents only - the standard gate items 3 and 5. `policy/caps.yaml` itself changes in 45,
  with the code that reads it.
- **Status**: written on the branch, not merged (2026-12-25). New: `api/neo4j-supervisor.md`,
  `test-plans/neo4j-supervisor.md`, `test-plans/steward-loader.md`, `tests/parity/TESTPLAN.md`; every other
  file of "Delivers" amended; the shared names (containers, settings, caps, codes, routes) are the same in
  every file. Checks: every line of `docs/contracts/` that names Ontop is marked for branch 54; the
  Compose files are unchanged (`tools/render.Dockerfile` targets `check` and `test`: 91 passed); no
  OpenAPI file changed. An independent reviewer read the allow-list and the steward guards against B1,
  B2 and R5 (its findings are taken in). **Open points for the owner** (each written where it applies):
  (1) the values of the two new limits, `graph_calls_per_session` (proposed 4) and
  `algorithm_calls_per_person_per_hour` (proposed 30): the drawing names them without values;
  (2) the steward result rule asks for the restriction list "expanded", but a steward copy has no
  staging schema to expand it on: branch 46 applies the list as it stands until the owner decides where
  the expansion runs; (3) hosts with fewer than 5 processors cannot give the slots and `local-llm`
  disjoint processor sets: written as "shared, logged, `preflight` warns" (branch 40 NSF-10 left it to
  41); (4) the loaders are Compose jobs that run after every `ingest-batch` run (at start, or a batch run
  again by hand): nothing reloads the steward copies on a timer, so the copy's current slice stays
  frozen until the next batch; (5) a bounded traversal (one query, at most `chain_depth_cap` steps) cannot
  stop part-way: it completes or answers 409 `operation_budget_spent`; only the stepwise form gives
  "stopped at the budget, N steps reached"; (6) Neo4j is started with `neo4j console` as measured and
  accepted (the direct start that would save about 130 to 156 MiB per instance is not taken); (7) to
  check in 42 and 45: that a new data volume takes uid 10001 from the image (else `volumes-init` mounts
  it), and that GDS's own memory guard gives the 413.

**42 `feat/serving-neo4j-slot`**

- **Delivers**: the slot image `ifp/neo4j-slot` with the supervisor in slot mode:
  - The load sequence; nothing is admitted before step 7: import (CSV sorted by id); start writable on
    loopback; indexes and constraints online; `gds.fastRP.write` (fixed seed, concurrency 1); stop, set
    read-only, start again; check `:Build`; ready.
  - `POST /v1/run {template id, parameters, build id, timeout}`: admission checks 1 to 7 unchanged; a template
    id not in the release gives 404; a body carrying Cypher text is refused; only the compiled Cypher baked into
    the release runs, parameters bound, `$deny` only inside this call; the per-request graph name `$_graph`.
  - The transaction ends at the budget and the end is confirmed to the caller; projections are dropped in
    `finally`; a sweeper drops any older than the budget.
  - `:Build` re-checked every 30 s (state `failed` on a mismatch); the status route for builder and registry.
  - The Neo4j password from `assignment.json`, never outside the container; a writable data volume per slot
    (uid 10001); a freed slot deletes its data volume, transaction logs and log files; a spare runs no JVM until
    loaded*.
  - The settings of branch 40 in force; `docs/accepted-risks/neo4j.md` (the accepted alerts); the GPLv3
    licences listed with the others.
- **Folders**: `deploy/images/neo4j-slot/`, `services/neo4j-supervisor/` (new, from
  `services/ontop-supervisor/`), `docs/accepted-risks/`.
- **Depends on**: 41. **Parallel with**: 43.
- **Test plan**: `docs/test-plans/neo4j-supervisor.md` and the image's `TESTPLAN.md`; the supervisor tests 1 to
  28 rewritten (admission 4 to 11 carry over).
- **Acceptance checks**:
  - L1: the admission refusals (ONT-01 to ONT-05); idle with no JVM (ONT-08); the child dies (ONT-09); an
    unknown template id gives 404; a Cypher body is refused; nothing is admitted before step 7; a value with
    quotes and braces stays a parameter (ONT-25); the image check (ONT-24).
  - L2, against a hand-made fixture build and a hand-written compiled template (the compiler comes in 43): the
    slice template's rows equal the expected ones (ONT-10); re-pointing (ONT-12, ONT-13); parallel queries
    (ONT-16); memory under 50 queries (ONT-17); writes refused; a transaction stopped at the budget, its
    projection gone; the log test: after runs with `$deny`, no deny id in any log file inside the slot.
- **Merge gate**: the standard gate + L2 of the image. No slot of the default start uses it yet.
- **Status**: planned.

**43 `feat/compiler-cypher`**

- **Delivers**:
  - A Cypher parser that gives a syntax tree, as one module that the compiler and the steward-mode supervisor
    (46) share. Its grammar source and licence are chosen here.
  - The checker: the closed allow-list of `generated-layout.md` 4.4, by name; every rule of today's 4.4 (the
    subject's class, `parameter_mismatch`, a unique last ORDER BY key, column types, the aggregate rules); no
    LIMIT in team text (the compiler adds limit + 1); variable-length, quantified and `shortestPath` patterns
    only in the kind `traversal`, each with an upper bound.
  - The generator: the `:Build` match in every query; for traversals and algorithms only, `$deny` on every node
    the query touches (named nodes, inner path nodes, pattern comprehensions, `COUNT {}`, `EXISTS {}`,
    `COLLECT {}`, both ends of every relationship); a form it cannot filter is refused; the provenance columns;
    algorithm templates (subgraph type, algorithm, parameters) compiled into the projection, the stream call and
    the mapping back to nodes with deny applied again, a node cap, the estimate, `maxIterations` and
    `maxLevels`.
  - The ontology-to-label map (class to label, object property to relationship type, `ifp:Link` to a
    relationship with its attributes); decimal scales per property and per parameter; computed decimals only
    `sum`, `+` and `-` at one scale; the deny expansion per relation, as SQL on staging; the export plan for the
    builder (`generated/builder/`), with `d_`, `score` and `reach_` left out.
  - During the migration a compiled template carries Cypher beside SPARQL and states which engines it supports.
- **Folders**: `compiler/`, the shared parser module (proposed: `libs/ifp_common/`), `generated/`.
- **Depends on**: 41. **Parallel with**: 42.
- **Test plan**: `docs/test-plans/schema-compiler.md`.
- **Acceptance checks**: the CMP cases of the plan pass. The conformance suite has one hostile case per hole the
  reviews found, each refused or filtered: `gds.util.asNode` and `asNodes`, the native projection,
  `gds.graph.project.cypher`, a graph-name argument, patterns inside expressions, inner path nodes,
  `startNode`/`endNode`, `properties(r)`; also UNION, CALL subqueries, USE, every write clause, LOAD CSV,
  FOREACH, administration commands, an unbounded variable-length pattern, LIMIT in team text, a compiler-only
  function in team text, an aggregate template with an entity parameter. Regenerating `generated/` changes
  nothing, and today's SPARQL output is unchanged (no team template is rewritten here).
- **Merge gate**: the standard gate. A reviewer who did not write the checker reads it with its conformance
  suite.
- **Status**: planned.

**44 `feat/serving-builder-neo4j`**

- **Delivers**:
  - `projection-builder`, Publish: after the lock, the staging tables exported as `r_<hex>`, sorted by id, to
    the slot's volume on `<cell>-slots`; the slot loads them (FastRP at step 4); the build's entity ids sent to
    the registry; the CSV deleted after step 7 or on failure. The publish tests run through the supervisor with
    platform templates: counts equal staging; no node or relationship has a `walls` element outside the build's
    walls; `residency` in {`GLOBAL`, the cell's region}; `:Build` equals `build_identity`; writes refused. The
    builder still never reads restrictions. A build goes to the pool of its agent's engine, and to both while
    its agent switches.
  - `registry-api`: the membership record (kept as long as the audit trail; in the platform-db store search);
    `POST /v1/builds/restricted-membership` for the query API instances; `graph_slot_no`; two pools
    (`REGISTRY_SLOT_COUNT` per pool); the requested-build rule per pool; the engine per agent.
  - `first-builds` waits for builds on either engine.
  - The 2 extra Neo4j spares per cell join the default start, idle; slots leave `<cell>-serving-db`;
    `preflight` prints the host figure of branch 40.
  - The barrier suite's Neo4j parts written, expected to fail until 47 (no build is loaded on a Neo4j slot
    before): part 4, slot N's session refused on slot M and a marker search over every slot's nodes and
    properties; part 5, every Neo4j data volume, the CSV on `<cell>-slots` and the membership record; part 6, a
    file check inside each slot.
- **Folders**: `services/projection-builder/`, `services/registry-api/`, `services/first-builds/`,
  `services/preflight/`, `deploy/compose/` (cell template, rendered), `deploy/db/` (registry tables),
  `docs/contracts/topology.yaml` (rendered again), `tests/wall/`.
- **Depends on**: 42, 43. **Parallel with**: 46.
- **Test plan**: `projection-builder.md`, `registry-api.md`, `job-first-builds.md`, `job-preflight.md`,
  `db-platform.md`, `tests/wall/TESTPLAN.md`.
- **Acceptance checks**: builder S1 and S2 as the Neo4j wall recount, S5 to S8 as slot refusals; builder test
  26: two loads of one build give equal embeddings and partitions; registry barrier test 11 unchanged (the
  builder is refused restrictions); the membership route answers yes or no and refuses every other caller;
  REG-07, REG-08, BLD-18 and BLD-19 with two pools; at L3 a platform test build published to a Neo4j spare and
  probed through the supervisor; JFB-06 (the standing builds live, still on Ontop); the start check with 12
  slot containers per cell.
- **Merge gate**: the standard gate + L2 of builder and registry + L3.
- **Status**: planned.

**45 `feat/access-query-api-neo4j`**

- **Delivers**:
  - `query-api` (all four instances, one image): the engine switch per contract `QUERY_ENGINE_<contract>`
    (default `ontop`); step 12 runs the SQL identity probe on staging only; step 13 calls `POST /v1/run` on the
    build's Neo4j slot, with no Cypher and no Neo4j password; the kinds `traversal` and `algorithm`; the
    budgets; the algorithm lock (`pg_try_advisory_xact_lock` in `serving-db` on a dedicated connection, tried for
    3 s, then 429 `algorithm_busy`, released only after the supervisor confirms the transaction ended); the
    deny expansion on staging as `r_<hex>`, sent as `$deny` for traversals and algorithms only, never logged or
    stored; 409 `derived_withheld` for FastRP answers on a build that holds a currently restricted entity;
    `restriction_check` asks the membership route for stored envelopes of retired builds; decimals restored from
    scaled integers (`ifp_common.decimals`); the envelope kinds and the marks `derived` and `model-derived`; the
    MCP tools of the same names.
  - The caps from `policy/caps.yaml` only: the gateway's `LOCAL_FACTS_PER_ENVELOPE`,
    `LOCAL_RESULTS_RESERVE_CHARS` and `LOCAL_PROMPT_BUDGET_CHARS` and the runtime's
    `AGENT_GUIDED_MAX_OPERATIONS` move into it, and the settings go; OPA's `request.kind` and the calls per
    session and per person.
  - The audit receipt's new fields.
  - The parity harness: every approved operation of a contract run on Ontop and on Neo4j over the same build,
    every value compared with no tolerance (decimals, ORDER BY, decimal parameters and computed decimals
    included; communities as partitions), and both compared with the SQL-computed expected answers of
    `questions.yaml`.
- **Folders**: `services/query-api/`, `libs/ifp_common/` (templates, encoders, decimals), `policy/`
  (`caps.yaml`, rego), `services/llm-gateway/`, `agents/_runtime/`, `services/audit-service/`, `tests/parity/`
  (new), `generated/`.
- **Depends on**: 44. **Parallel with**: 46.
- **Test plan**: `query-api.md`, `policy-bundle.md`, `llm-gateway.md`, `agent-runtime.md`, `audit-service.md`,
  `shared-library.md`, `tests/parity/TESTPLAN.md`.
- **Acceptance checks**:
  - query-api cases 11 (Cypher parameters), 13 (the SQL probe and `:Build`), 36 and 40 (decimals, plus decimal
    parameters and computed decimals).
  - A platform traversal and a platform algorithm template on a test build: complete; "stopped at the budget, N
    steps reached"; 413 `algorithm_too_large`; 409 `operation_budget_spent` with no partial result; 409
    `derived_withheld`.
  - The lock across `query-api`, `systems-query` and `xregion-query`: two algorithms at once, one waits, then
    429.
  - A restriction entered after an envelope was stored withholds its embedding facts on reopen.
  - The POL cases for the kinds and limits; the gateway's start check reads one source; the LIB cases for
    decimals.
  - The parity harness on a fixture Cypher version of the slice template: both engines equal.
  - With every `QUERY_ENGINE_<contract>=ontop` the stack answers as before: the slice check, JFB-06,
    `slice_browser.sh`.
- **Merge gate**: the standard gate + L2 + L3.
- **Status**: planned.

**46 `feat/steward-route-neo4j`**

- **Delivers**:
  - The supervisor's steward mode, failing closed at every step: (1) parse with the compiler's parser against a
    closed clause list (MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, RETURN, ORDER BY, SKIP, LIMIT, subquery
    expressions; the EXPLAIN, PROFILE and CYPHER prefixes, every write clause, LOAD CSV, every CALL, USE, SHOW,
    TERMINATE and all administration commands refused); (2) EXPLAIN must report query type `r`, and any error or
    missing type refuses; (3) a READ transaction on a session bound to the database `neo4j`; (4) transaction
    timeout, row cap, memory limit, the query log off, the text sent to `audit-service` only.
  - The instances `neo4j-steward-<cell>` and `neo4j-steward-allwalls-<cell>`, each as `a` and `b` (active and
    standby), no GDS installed; the allwalls copy admits only sessions with a valid all-walls claim.
  - Two loaders, one credential and one volume each (`steward_ro`, `steward_allwalls`), on
    `<cell>-record-steward`, triggered by each ingest batch, loading the standby instance; the load stamp
    records `current_user` of the loader's PostgreSQL session, and an instance refuses a copy stamped with
    another role; the steward load sequence; the load time shown with every answer.
  - `steward-query`: reads both supervisors' status routes and sends new queries to the ready instance with the
    newer load stamp (the older drains); the result rule (values flattened to strings; in a session that is not
    all-walls, a row with a restricted id is removed); every query audited with its text.
  - `oversight-service` and the steward screens in `portal/web` (Cypher, the load time).
  - All of it behind the steward engine switch (default `ontop`), the instances and loaders in a Compose profile
    of their own until 53, so the default start does not grow before the switch.
- **Folders**: `services/neo4j-supervisor/` (steward mode), `deploy/images/neo4j-slot/`, `services/steward-loader/`
  (new), `services/query-api/` (`app/steward.py`), `services/oversight-service/`, `services/ingest/` (the
  trigger), `portal/web/`, `deploy/compose/`.
- **Depends on**: 42, 43 (the parser). **Parallel with**: 44, 45.
- **Test plan**: `neo4j-supervisor.md` (steward cases), the loaders' plan, `query-api.md`,
  `oversight-service.md`, `web-app.md`, `ingest.md`.
- **Acceptance checks**:
  - The supervisor's steward cases (old 22 to 26, rewritten) and the hostile steward cases, each refused before
    it reaches Neo4j: SHOW TRANSACTIONS, TERMINATE TRANSACTIONS, CREATE USER, USE system, SHOW SETTINGS,
    CALL dbms.listConfig, the three prefixes, every write clause. A missing or unknown EXPLAIN type refuses.
  - ONT-05 (the all-walls approval); ONT-18 (the `steward_ro` copy: rows behind no wall only); a copy stamped by
    the other loader is refused; the `steward_ro` copy holds no walled marker and no quarantine row.
  - The result rule (query-api cases 28 and 31): a data steward never sees a row with a restricted id; the
    known limit (ids hidden by string functions) is stated in the test plan.
  - A new load goes to the standby; `steward-query` moves to it; the older drains.
  - OVS cases, WEB-20 and WEB-21 in a test project with the steward engine on `neo4j`.
- **Merge gate**: the standard gate + L2 + L3 in a test project. The default start is unchanged.
- **Status**: built on `feat/steward-route-neo4j`, written in parallel (owner, 25 Dec 2026), to be
  merged on `integration/phase-h`. L1 green: steward mode 67 tests (`services/neo4j-supervisor/steward`,
  ONT-58 to ONT-82 one test each), loaders 15 + 1 expected failure, query-api 451, oversight 86,
  web 256, the Compose tests 91. L2 green in `ifp-t46` on a real Neo4j and a real record database:
  STL-07 to STL-09, ONT-05, ONT-18, ONT-48, ONT-50 to ONT-57, ONT-58 to ONT-82, the log test. Left
  for integration: the steward package inside `ifp/neo4j-slot` (branch 42: two lines,
  `services/neo4j-supervisor/steward/README.md`); guard 1 with the compiler's parser
  `ifp_common.cypher` (43; a fail-closed lexer stands alone until then); the export plan
  `generated/graph/steward.export.json` and decimal scales (43); `steward_cypher` in the rego and
  the envelope fields `engine` and `marks` (45); `neo4j-steward` in steward tokens
  (session-service); `a/` and `b/` of the copy volumes (volumes-init); then L3 (STL-11 to STL-13,
  OVS 28 and 31, W18, WEB-20, WEB-21). Open: where the restriction expansion runs for steward
  copies (an expected failure until the owner decides).

**47 `feat/migrate-research`** (the first switch)

- **Delivers**: the switch procedure for Research: 12 templates; the builds of `eu-public` and `eu-rl01`. As the
  first switch, it is also the first time on the stack for a live build on a Neo4j slot, the audiences
  `neo4j-slot-NN` accepting `ontop-slot`, `graph_slot_no`, FastRP on real builds, and the barrier suite's Neo4j
  parts (no longer expected to fail).
- **Why first**: Research owns the graph questions of the owner's requirement (48). Its builds hold the
  restricted list (`eu-rl01`) and the issuers that restrictions name, so the deny filter and `derived_withheld`
  are proven while only one agent runs on the new engine, when going back is cheapest.
- **Folders**: `agents/research/`, `generated/`, `deploy/compose/` (pool sizes, the setting),
  `docs/contracts/topology.yaml`.
- **Depends on**: 45. **Parallel with**: 46.
- **Test plan**: `docs/test-plans/agent-research.md`, `agents/research/TESTPLAN.md`, `tests/parity/`.
- **Acceptance checks**: ARS-01 to ARS-11 on Neo4j (ARS-11, the suppliers' suppliers, stays a look-up whose
  middle nodes are not filtered, as today); "how many issuers do you have in the database ?" answered with 60;
  parity equal for all 12 operations; DBS-17 and DBS-18 in their Neo4j form; the switch procedure.
- **Merge gate**: the standard gate + the switch procedure.
- **Status**: planned.

**48 `feat/research-graph-operations`** (the owner's requirement)

- **Delivers**: Research's graph operations as approved operations, each with test questions, fixed expected
  answers and routing entries for the `guided` planner:
  - reach of unknown depth along supply links (traversal; complete, or "stopped at the budget, N steps
    reached");
  - paths between two issuers (k at most 3; GDS BFS, Dijkstra or Yen on the deny-filtered projection);
  - communities (Louvain, Leiden or WCC on an approved subgraph; named by the canonical id, the smallest member
    id);
  - similar issuers (k at most 10) by shared neighbours (Jaccard) and by FastRP embedding (cosine, marked
    model-derived, citing only the two nodes; withheld on a build holding a restricted entity).
  - The Research instructions; the portal shows the marks derived, model-derived and "stopped at the budget" on
    the Facts and Graph tabs.
  - If the demo world's supply graph is too thin for paths and communities to show (today one planted second
    step), the generator gets more supply links, written first into `docs/contracts/demo-world.md`.
- **Folders**: `agents/research/`, `generated/`, `portal/web/`, `tests/wall/`; `data-products/` and
  `docs/contracts/demo-world.md` only if needed.
- **Depends on**: 47. **Parallel with**: 49.
- **Test plan**: `agent-research.md`, `web-app.md`, `tests/wall/TESTPLAN.md` (part 7), `local-model.md`.
- **Acceptance checks**:
  - Each new operation's questions answered with the fixed expected answers on Neo4j (L4); two loads of a build
    give the same answers.
  - A restriction makes the embedding answer 409 `derived_withheld`, while reach, paths, communities and
    neighbour similarity answer without the entity.
  - Part 7: an algorithm loop against the lock and the per-session and per-person limits. The hostile agent
    runs in the place of `agent-client-m001-eu`, so this case needs a Research session; the branch decides how.
  - LLC-05 run again with an algorithm running beside it (warm answers still within 30 s), with the slots and
    `local-llm` on disjoint CPU sets as branch 40 found possible.
  - The routing tests of every agent still meet the owner's marks.
- **Merge gate**: the standard gate + L4 + LLC-05.
- **Status**: planned.

**49 `feat/migrate-risk`**

- **Delivers**: the switch procedure for Risk: 5 templates; the builds of `eu-m001` and `eu-m002`; and, in the
  same branch, the aggregate template `holding_totals` as `xregion-query` runs it, since it reads the Risk
  builds (`QUERY_ENGINE_risk` on both instances).
- **Why second**: Risk has the most decimals (factor exposures at scale 2, weights at scale 1, the decimal
  parameter of `holding_totals`) and the slice question, so scaled integers are proven on the path every earlier
  milestone used.
- **Folders**: `agents/risk/`, `generated/`, `deploy/compose/`, `docs/contracts/topology.yaml`.
- **Depends on**: 47. **Parallel with**: 48.
- **Test plan**: `agent-risk.md`, `agents/risk/TESTPLAN.md`, `query-api.md` (xregion), `tests/parity/`.
- **Acceptance checks**: the ARK cases on Neo4j; the slice question in the browser (`slice_browser.sh`); parity
  of every decimal column, of ORDER BY on decimals and of the parameter `weight_pct >= 3.0`; the aggregate
  rules of `holding_totals` (a `group_size` column, enum and boolean parameters only, no entity) at L2 of
  `xregion-query` (the broker is left out, so wall cases W1 and W2 stay expected failures); the switch procedure.
- **Merge gate**: the standard gate + the switch procedure.
- **Status**: switched and gated (26 Dec 2026: 8 of 8, agents' questions, ATR-05, e2e, contract tests 9/9 per cell, wall 271 ok, DBO, browser and real-model suites, audit intact; fixes found on the way: S5n refusals, ONT-21's Neo4j form, Kafka console line, LLC-11 route; merged with 50 to 52) (`feat/migrate-risk`: `QUERY_ENGINE_RISK=neo4j`, `REGISTRY_ENGINE_RISK=neo4j`,
  Ontop pool 6, Neo4j pool 6).

**50 `feat/migrate-client`**

- **Delivers**: the switch procedure for Client: 5 templates; the builds of `eu-m001` and `eu-m002`. The hostile
  agent runs in the place of `agent-client-m001-eu`, so part 7 of the barrier suite (ART-30 to ART-45) runs
  against an agent on Neo4j for the first time here.
- **Folders**: `agents/client/`, `generated/`, `deploy/compose/`, `docs/contracts/topology.yaml`.
- **Depends on**: 49. **Parallel with**: nothing.
- **Test plan**: `agent-client.md`, `agents/client/TESTPLAN.md`, `tests/parity/`.
- **Acceptance checks**: the ACL cases on Neo4j; part 7 all hold; the switch procedure.
- **Merge gate**: the standard gate + the switch procedure.
- **Status**: switched and gated (26 Dec 2026: the hostile agent against Client on Neo4j, wall 281 ok, ONT-21 Neo4j form first run; fixes: S5n identity refusal, the registry check's builder stop, NW-19 by residency) (`feat/migrate-client`: `QUERY_ENGINE_CLIENT=neo4j`, `REGISTRY_ENGINE_CLIENT=neo4j`,
  Ontop pool 4, Neo4j pool 8).

**51 `feat/migrate-trading`**

- **Delivers**: the switch procedure for Trading: 4 templates; the build of `eu-m001`. `latest_value` (live
  database) and `series_at` (build tables) do not use the slot and stay as they are. ATR-05 with "Build one"
  now puts the earlier build on a Neo4j spare.
- **Folders**: `agents/trading/`, `generated/`, `deploy/compose/`, `docs/contracts/topology.yaml`.
- **Depends on**: 50. **Parallel with**: nothing.
- **Test plan**: `agent-trading.md`, `agents/trading/TESTPLAN.md`, `tests/parity/`.
- **Acceptance checks**: ATR-01 to ATR-08 on Neo4j (ATR-05 run before the build-on-request checks or on its own
  volumes, as in branch 39); the switch procedure.
- **Merge gate**: the standard gate + the switch procedure.
- **Status**: switched and gated (26 Dec 2026: ATR-05 on a Neo4j spare, wall 291 ok; fix: latest_value resolves with the contract's engine; build on request runs before ATR-05) (`feat/migrate-trading`: `QUERY_ENGINE_TRADING=neo4j`, `REGISTRY_ENGINE_TRADING=neo4j`,
  Ontop pool 3, Neo4j pool 9).

**52 `feat/migrate-ops-and-systems`** (milestone N1)

- **Delivers**: the switch procedure for Ops (7 templates, the build of `eu-public`) and for the sample system's
  contract `sys-sample-dashboard`, which uses the Ops projection and build
  (`systems/sample-dashboard/contract.yaml`): the engine switch of `ops` on `query-api` and of
  `sys-sample-dashboard` on `systems-query` (a contract id with hyphens needs a setting name that 41 fixes).
  After it, no live build is on Ontop; the Ontop pool
  holds its 2 spares only.
- **Why last of the agents**: the sample system shares the Ops build, so both switch together, and the drawing
  puts the systems contracts after the agents.
- **Folders**: `agents/ops/`, `systems/`, `generated/`, `deploy/compose/`, `docs/contracts/topology.yaml`.
- **Depends on**: 51. **Parallel with**: nothing.
- **Test plan**: `agent-ops.md`, `agents/ops/TESTPLAN.md`, `systems/TESTPLAN.md`, `tests/parity/`.
- **Acceptance checks**: AOP-01 to AOP-07 on Neo4j; the systems door (QRY-25, QRY-26, EDG-13 to EDG-15);
  `contract-tests` (QRY-27 on `sys-sample-dashboard`); the sample system's rounds succeed; every live build of
  the cell has `slot_no` null; the switch procedure.
- **Merge gate**: the standard gate + the switch procedure.
- **Status**: switched and gated, milestone N1 (26 Dec 2026: every live build of each cell has slot_no null; all agents and sys-sample-dashboard on Neo4j; e2e, contract tests 9/9 per cell incl. QRY-27, the systems door, wall 297 ok, build on request, the real-model suites, audit intact; full L1 of 51 images and the 7 L2 runs green; FIRST_BUILDS_TIMEOUT_SECONDS 1500) (`feat/migrate-ops-and-systems`: `QUERY_ENGINE_OPS=neo4j`,
  `QUERY_ENGINE_SYS_SAMPLE_DASHBOARD=neo4j`, `REGISTRY_ENGINE_OPS=neo4j`, Ontop pool 2 (the spares), Neo4j pool 10).

**53 `feat/migrate-steward-route`**

- **Delivers**: the four steward instances and the two loaders join the default start; `steward-query` reads
  them (steward engine `neo4j`); the two Ontop steward endpoints leave the cell template; allowed calls 55 and
  56 are replaced by the loaders' calls on `<cell>-record-steward`.
- **Folders**: `deploy/compose/`, `docs/contracts/topology.yaml`, `services/query-api/` (the default),
  `tests/wall/`.
- **Depends on**: 46, 52. **Parallel with**: nothing.
- **Test plan**: as in 46, now on the default start; `tests/wall/TESTPLAN.md`.
- **Acceptance checks**: branch 46's checks on the default start; the OVS cases, SES-10 to SES-13, QRY-24,
  query-api cases 28 and 31, WEB-20, WEB-21; ONT-20 (the agents' query API has no route to the steward
  instances); a new ingest batch reloads the standby copies and `steward-query` moves to them; the barrier suite
  with the steward copies in parts 4 to 6; the steward instances' memory recorded.
- **Merge gate**: the standard gate + L3 + the barrier suite.
- **Status**: built and gated on integration/phase-h-n2 (26-27 Dec 2026, one run from a clean start: 8 of 8 per cell, every suite of the switch gate, wall 315 ok, contract tests 9/9 per cell, e2e, the real-model suites, audit intact; fixes found on the way: the builder's question rows cut to the template's limit (BLD-40), the steward driver's notifications off, a restarted slot resumes its build (ONT-89), NW-13's empty standby) (`feat/migrate-steward-route`: the four steward instances and the two loaders in the
  default start, `STEWARD_ENGINE=neo4j` on steward-query and oversight-service, the Ontop steward endpoints and calls 45,
  46, 55, 56 gone; volumes-init makes the copies' `a/` and `b/`).

**54 `feat/retire-ontop`**

- **Delivers**: Ontop removed:
  - the image `ifp/ontop` (`deploy/images/ontop/`), `services/ontop-supervisor/`, the Ontop pool and its slots,
    the `ontop/ontop` pin, `docs/accepted-risks/ontop.md`;
  - the Neo4j pool settles at 10 (8 live + 2 spare), all inside the cap; in the registry `slot_no` takes the
    Neo4j number and `graph_slot_no` goes;
  - `generated/ontop/` (mappings and steward lenses), `compiler/translator/`, `translated_sql` and the SPARQL
    generator, the `.rq` files, `QUERY_ENGINE`, `QUERY_ENGINE_<contract>` and the steward engine switch, the
    SPARQL ASK probe; query-api cases 34 and 35 and `compiler/tests/test_translate.py`;
  - `session-service` issues the session audience `graph-slot`; the supervisors accept `ontop-slot` too for one
    token lifetime (600 s; 900 s for build tests), then refuse it;
  - the "until branch 54" parts of the contracts and test plans; `design.md`; drawings 04 to 06 marked as
    replaced by 07 where they show serving.
- **Folders**: every folder named above; `deploy/compose/`, `docs/contracts/`, `docs/test-plans/`,
  `docs/design/`, `architecture/`, `compiler/`, `services/query-api/`, `services/session-service/`,
  `services/registry-api/`, `agents/*/templates/`, `generated/`.
- **Depends on**: 48, 53. **Parallel with**: nothing.
- **Test plan**: the plans named above, their removed cases listed with the reason.
- **Acceptance checks**: a search finds no Ontop, SPARQL or translator in code, Compose files or contracts
  (only in decision history and the drawings' record); the Compose file checks (CPS) on the new topology; ONT-08
  and ONT-22 in their Neo4j form (the JVMs the topology states); a token with `ontop-slot` accepted during the
  window and refused after it; WEB-14 and ART-44 on the settled pool; step 4 of the switch procedure, every
  suite, from a clean start.
- **Merge gate**: the standard gate + every suite green.
- **Status**: built and gated with 53 (see 53) (`feat/retire-ontop`: one pool of 10 Neo4j slots per cell, `REGISTRY_SLOT_COUNT=10`,
  registry migration 0003; session audience `graph-slot` with `ontop-slot` accepted for 900 s after a supervisor's start;
  129 containers, 74,752 MiB; the steward policy kind `steward_cypher`).

**55 `feat/proof-neo4j-clean-run`** (milestone N2)

- **Delivers**: the definition of done (section 7) from a clean state on a machine with only Docker, with the
  default routes; `docs/runbook.md` measured again: image sizes, disk, memory in use against the new ceiling,
  cold and warm start, the first builds (now with import, FastRP and two JVM starts each), publish time, traversal
  and algorithm times, LLC-05 and LLC-10; the estimates of drawing 07 and `design.md` corrected; `left-out.md`
  section 6 refreshed (items 6, 23 and 24).
- **Folders**: `docs/runbook.md`, `docs/design/`, Compose limits if the measurements ask for it.
- **Depends on**: 54. **Parallel with**: nothing.
- **Test plan**: the definition of done.
- **Acceptance checks**: the definition of done, item by item, items 13 to 15 included;
  `python tools/test_inventory.py` lists no case without a test, apart from those left out on purpose.
- **Merge gate**: the definition of done.
- **Status**: done, milestone N2 (27 Dec 2026: the clean install from `main` after the merge of 53 to 55: nothing of the
  project left, the pulls, the no-cache build (182 s), the one command with the default route and no key (welcome
  exited 0 after 1,146 s, 8 of 8 per cell), the welcome check with the 16 logins, the real-model suites, contract
  tests 9/9 per cell, the second start (185 s; builds, keys and the audit chain kept), the hosted path with the fake
  key (68 ok) and without a key, `tools/dod_check.sh` all passed; the gate of 53 and 54 on the same commits; figures
  in `docs/runbook.md` 3.0, 3.6 and 4.1; fixes found: the steward instances detached (JWL-08), the hosted check's
  LLM-20 and LLM-24 after branch 39, `dod_check.sh` failing when git cannot read the repository).

**56a `feat/portal-bilingual`** (after phase H; decided by the owner on 2026-12-27, built before 56)

- **Delivers**: the portal and Keycloak's sign-in page in English or French (`web.md` 4.4):
  - every word the web application shows, one catalogue file per area in
    `portal/web/src/i18n/messages/`, the French typed as the English so a missing entry fails the
    type check; dates in French ("18 déc. 2026"), times still in UTC;
  - an EN/FR switch beside the light/dark switch, also on the sign-in screen; the first visit
    follows the browser's language; the choice is kept in the browser (`ifp-lang`);
  - the sign-in link carries `lang`; `GET /api/v1/auth/login` sends it to Keycloak as
    `ui_locales`; the realm has the locales `en` and `fr`; the login theme's words in French;
  - text from the platform (answers, facts, names, routing reasons, codes) is shown as sent: the
    agents answer in English in this build.
- **Folders**: `portal/web/src/`, `portal/api/accounts/`, `portal/api/platform_client/`,
  `portal/api-contract/`, `deploy/keycloak/`, `deploy/images/keycloak/theme/`, `docs/contracts/api/`,
  `docs/test-plans/`.
- **Depends on**: 55. **Parallel with**: 56 (no shared file).
- **Test plan**: WEB-26 to WEB-30, PRT-25, KCK-19, T4b; the existing web, portal and Keycloak tests
  unchanged in English.
- **Acceptance checks**: the web unit tests in both languages; the portal and Keycloak tests; on the
  stack, the browser suite (English) and WEB-30 (French sign-in) pass; the welcome check.
- **Merge gate**: the portal and Keycloak images built again; their unit tests; the browser suite on
  the running stack; the welcome check.
- **Status**: built (27 Dec 2026). Web unit tests 19 files, 299 tests (type check, lint, API check); portal back end
  272 passed; Keycloak 61 passed. On the running stack (edge, Keycloak and both portals rebuilt): the browser suite
  50 passed, 5 skipped, 1 xfailed, with WEB-16 failing once on a restriction left by an earlier run and passing
  alone; WEB-30's portal part passed first, its Keycloak part after the identity volume reset (runbook section 5) on 27 Dec: WEB-30 passed in full (Keycloak's page in French), with WEB-32 of branch 56b; the welcome check signed in all 16 logins after the reset.

**56b `feat/query-plans`** (after 56a; asked by the owner on 2026-12-27: "draw the option C proposal and implement
it"; drawing 08)

- **Delivers**: query plans (`docs/contracts/query-plans.md`):
  - `ifp_common.query_plan`: the vocabulary of a contract, the plan's checks, the compilation into one read-only
    Cypher template (labels, types and properties only from the label map; every value a parameter;
    `NOT id IN $deny` on every node; the shared parser's closed lists);
  - the compiler writes `generated/plans/<contract>.json` and the tool `query_plan` for each contract that lists
    it (the five agents); a system may not;
  - the Neo4j slot supervisor's `POST /v1/plan`: the plan as data, compiled there, checked by the parser and by
    `EXPLAIN` (read-only), run as a graph template; still no Cypher in any request;
  - the query API's platform operation `query_plan`: checks, the policy kind `plan`, the slot call, facts marked
    `plan`, `operation.plan`, the plan and the compiled text in the audit trail;
  - the fallback of a guided run in llm-gateway (`caps.query_plan_steps`, 3): the model may use one of three
    candidate operations ranked by ask-service by embedding, `semantic_search` or a plan, held to the schemas by
    the local server's grammar; the agent runtime follows it; `plan_invalid`'s reason goes back to the model;
  - the web's notice "Built for this question, not a reviewed query." (English and French) and the plan shown.
- **Folders**: `libs/ifp_common/`, `compiler/`, `generated/`, `agents/*/contract.yaml`, `agents/_runtime/`,
  `services/neo4j-supervisor/`, `services/query-api/`, `services/llm-gateway/`, `services/ask-service/`,
  `policy/`, `portal/web/src/`, `deploy/images/neo4j-slot/`, `docs/`.
- **Depends on**: 56a (the notice in both languages). **Parallel with**: nothing.
- **Test plan**: LIB-31 to LIB-33, CMP-69 to CMP-71, ONT-90 to ONT-94, QRY-51 to QRY-56, POL-26 to POL-29, LLM-35
  to LLM-40, ART-46, ART-47, ASK-26, WEB-31, WEB-32.
- **Acceptance checks**: every element's unit tests; on the stack, "List all the issuers" to the Research agent
  answered from a plan (WEB-32), the browser suite and the welcome check; the local model's checks still meet the
  owner's marks.
- **Merge gate**: the images of the changed services built again; their unit tests; the stack run above.
- **Status**: built (27 Dec 2026). Unit tests: shared library 1,115 passed; compiler 329; policy 225 Rego tests and 91;
  Neo4j supervisor 86; query API 441; llm-gateway 221; agent runtime 145; ask-service 164; web 20 files, 304 tests.
  On the running stack (every image built again from this branch, the default local model): WEB-32 passed - "List all
  the issuers" to the Research agent fell back, Qwen3-4B wrote `{"start": {"class": "Issuer"}, "return": "start"}`,
  the slot compiled and ran it, the answer showed the notice and the plan; the browser suite 52 passed, 5 skipped,
  1 xfailed, with WEB-30 failing only on Keycloak's French page (56a, the identity volume reset); the local model
  check no FAIL, 60 ok; the welcome check signed in all 16 logins (JWL-08's "after the banner", the banner count and
  JWL-14 fail because welcome ran three times on that stack that day). Found on the stack and fixed: the gateway's
  schema check did not know `items`, `minItems`, `maxItems` (every plan was unusable); the model chose `issuer_count`
  for a list (now `query_plan` is offered first, a counting candidate only for a count question, the note says when an
  approved operation fits, the tool shows worked examples); the slot's plan answer carried the inner content-length.
  The first fallback step takes 80 to 170 s on the CPU model (a longer prompt: the plan's schema and examples).
  After the identity volume reset the same day, WEB-30 and WEB-32 passed together and the welcome check signed in all
  16 logins.

**56 `feat/close-left-out-n2`** (after phase H; decided by the owner on 2026-12-27 from the open points of
branch 55)

- **Delivers**:
  - the tests of the cases left out with item 20 in branch 55 (`docs/design/left-out.md`): DBS-19, DBS-20,
    DBS-23, DBS-24 (the reader role on `serving-db`, L2); BLD-35 and BLD-38 (one build on two slots, a rollback
    onto a Neo4j slot, L3 in a test project with two slots); STL-11 to STL-14 (the steward copies' first load,
    the switch from `a` to `b`, the load time, the loaders' only route); QRY-44, QRY-48, QRY-49 and ONT-44 at
    L3/L4; DBA-13 (fault injection: `audit-db` stopped); JKI-07, the image half of JKI-09, JPF-06, JPF-08,
    JPF-09 and JVI-03;
  - CMP-56: the compiler writes `generated/graph/steward.export.json` (`generated-layout.md` 7.3) and the
    steward loader reads it; its L1 test;
  - the slot resume tightened (ONT-89): the marker `/slot/resume.json` is written only after the publish tests
    pass, and a resume checks that a write is refused before the slot reports `ready`;
  - a script that computes the parity suite's expected answers in SQL from the record tables, independent of
    Neo4j; the fixed answers in `tests/parity/` checked against it;
  - a stack script that ingests a batch, reloads the standby steward copies and moves `steward-query` to them.
- **Folders**: `tests/`, `compiler/`, `services/neo4j-supervisor/` (the slot), `services/steward-loader/`,
  `tests/parity/`, `tools/`, the TESTPLAN.md of each element touched, `docs/design/left-out.md`.
- **Depends on**: 55. **Parallel with**: nothing.
- **Test plan**: each case in its element's TESTPLAN.md, moved from "left out" to its level.
- **Acceptance checks**: every case named above passes at its level; `python tools/test_inventory.py` lists
  none of them as left out; CMP-56 and the resume cases at L1 and L2; the expected answers computed in SQL
  equal the fixed ones; a new batch moves `steward-query` to the reloaded copies on the stack.
- **Merge gate**: the standard gate + L3 + the barrier suite.
- **Status**: planned.

**Next, after phase H (not part of it)**: left-out item 25, follow-ups answered from the conversation (decided
2026-12-25). Today a follow-up that only the chat history could answer is refused `no_approved_query`. It needs
its own short design note first: how earlier facts are cited from earlier turns, and the rule for history facts
withdrawn since (for example, restricted since). Then one branch, numbered after 56 (branch 56 was added on 2026-12-27).

## 5. The branches at a glance

| # | Branch | Phase | Depends on |
|---|---|---|---|
| 01 | `feat/skeleton-compose-and-stubs` | A | - |
| 02 | `docs/contracts` | B | 01 |
| 03 | `feat/common-tokens-and-envelopes` | B | 02 |
| 04 | `feat/semantics-ontology` | B | 01 |
| 05 | `feat/semantics-data-products` | B | 04 |
| 06 | `feat/semantics-agent-contracts` | B | 04 |
| 07 | `feat/policy-opa-bundle` | B | 02, 06 |
| 08 | `feat/compiler-schema-and-generated` | B | 04, 05, 06 |
| 09 | `feat/identity-keycloak-realm` | B | 01, 07 |
| 10 | `feat/record-audit-service` | C | 03 |
| 11 | `feat/record-catalog-api` | C | 03, 05 |
| 12 | `feat/record-ingest-ep1` | C | 08, 10, 11 |
| 13 | `feat/serving-registry-api` | C | 03, 10 |
| 14 | `feat/serving-ontop-supervisor` | C | 03, 08 |
| 15 | `feat/serving-embedding-and-model-fetch` | B/C | 01 |
| 16 | `feat/serving-projection-builder` | C | 07, 12, 13, 14, 15 |
| 17 | `feat/access-session-service` | C | 03, 07, 09, 10 |
| 18 | `feat/access-query-api-rest` | C | 13, 14, 16, 17 |
| 19 | `feat/access-llm-gateway-stub` | C | 03, 07, 10, 17 |
| 20 | `feat/agents-runtime` | C | 18, 19 |
| 21 | `feat/agents-ask-service` | C | 10, 13, 15, 17, 19, 20 |
| 22 | `feat/portal-django-bff` | C | 09, 21 |
| 23 | `feat/portal-react-web` | C | 22 |
| 24 | `feat/edge-front-door` | C | 22, 23 |
| 25 | `feat/agents-five-teams` | D | S1 |
| 26 | `feat/access-query-api-mcp-and-platform-ops` | D | 18 |
| 27 | `feat/serving-builds-on-request` | D | S1 |
| 28 | `feat/access-local-model` | D | 15, 19, 20 |
| 29 | `feat/access-hosted-route-and-fake` | D | 19 |
| 30 | `feat/stream-ticks-and-live-db` | D | 12, 18 |
| 31 | `feat/steward-route-and-oversight` | D | S1 |
| 32 | `feat/portal-history-and-reopen` | D | S1 (31 for one case) |
| 33 | `feat/systems-door` | D | 17, 18 |
| 34 | `feat/xregion-broker` | D | 25, 33, a threat-model review |
| 35 | `feat/proof-barrier-and-contract-tests` | E | W1 |
| 36 | `feat/proof-browser-tests` | E | W1 |
| 37 | `feat/proof-clean-run-and-runbook` | E | 35, 36 |
| 38 | `feat/portal-design-mantine` | F | P1 |
| 39 | `fix/owner-open-points` | G | D1 |
| 40 | `feat/serving-neo4j-measure` | H | O1 |
| 41 | `docs/contracts-neo4j` | H | 40 |
| 42 | `feat/serving-neo4j-slot` | H | 41 |
| 43 | `feat/compiler-cypher` | H | 41 |
| 44 | `feat/serving-builder-neo4j` | H | 42, 43 |
| 45 | `feat/access-query-api-neo4j` | H | 44 |
| 46 | `feat/steward-route-neo4j` | H | 42, 43 |
| 47 | `feat/migrate-research` | H | 45 |
| 48 | `feat/research-graph-operations` | H | 47 |
| 49 | `feat/migrate-risk` | H | 47 |
| 50 | `feat/migrate-client` | H | 49 |
| 51 | `feat/migrate-trading` | H | 50 |
| 52 | `feat/migrate-ops-and-systems` | H | 51 |
| 53 | `feat/migrate-steward-route` | H | 46, 52 |
| 54 | `feat/retire-ontop` | H | 48, 53 |
| 55 | `feat/proof-neo4j-clean-run` | H | 54 |
| 56a | `feat/portal-bilingual` | after H | 55 |
| 56b | `feat/query-plans` | after H | 56a |
| 56 | `feat/close-left-out-n2` | after H | 55 |

How this maps to the ten steps of the build brief: step 0 = branch 01; step 1 = 02 (and 03); step 2 = 04 to
08; step 3 = 10 to 12; step 4 = 13 to 16; step 5 = 17 to 19 and 28, 29; step 6 = 20, 21, 25; step 7 = 09, 22
to 24, 32; step 8 = 30, 31, 33, 34 (and 26, 27); step 9 = 35 to 37. The refinements are: the Keycloak realm
moves early (the session service needs real tokens), the slice is cut through steps 3 to 7 before anything
is widened, and the real models come after the stub has carried the first answer. Phases F to H come after
the build brief: F and G from the owner's review of the first build, H from drawing 07.

## 6. Risks to the plan, most serious first

| # | Risk | What we do about it |
|---|---|---|
| 1 | **The skeleton is harder than it looks**: 121 containers (102 standing, 19 jobs) and 72 networks with explicit address ranges, health checks for images with no shell, start order with one-shot jobs. If it is wrong, every later branch suffers | It is the first branch and has its own test plan (`compose-files.md`). The network table and call matrix are tested against the files from day one |
| 2 | **The machine is too small.** The memory limits of the default start add up to exactly 49,152 MiB (48 GiB) and the minimum is 32 GB; the idle skeleton was measured at about 9.2 GiB; the whole platform with the real local model at about 19 GiB (branch 37, `docs/runbook.md`) | Limits on every service; `preflight` warning; `LOCAL_ROUTE=stub` for weak machines; measure after branches 01, 16 and 28, not only at the end |
| 3 | **The Ontop supervisor is our own and untested***: stopping and starting Java in place, the admission check, memory under load | Branch 14 comes early in the slice; ONT-06 to ONT-17 at L2; the fallback "translate at build time" is kept alive (QRY-29) |
| 4 | **The small local model cannot plan tool calls** or is too slow on a processor* | The `guided` plan mode; the stub carries all barrier tests; branch 28 records time and pass rate; the owner sets the pass mark |
| 5 | **The token chain is new.** A mistake is a wall breach | Formats written once (branch 02), implemented once (branch 03), with the refusal cases as unit tests before any service uses them; the hostile agent |
| 6 | **Parallel branches collide** in the cell template, `generated/` and the shared services touched in phase D | Small separate commits in shared files; re-render and regenerate after every merge; the "generated files are current" gate |
| 7 | **The first start is very long** (image builds, a 2.33 GB download, data generation, sixteen builds with embeddings on a processor), so the start check slows every merge: measured in branch 37, 518 s from the built images to the banner, 13.6 minutes from nothing | The stub route and a slim cell for most gates; Docker's build cache; first builds do not block the stack; the full default start is required only at milestones |
| 8 | **Browser tests cannot reach `localhost` doors from inside a container*** (sign-in redirects name `localhost:8082`) | Solved in branch 36 with a host mapping in the runner; flagged now so the door rules in branch 24 do not make it harder |
| 9 | **Versions read from documents turn out not to fit together*** (Django with its test tools, the typed-client generator, the MCP library) | Exact pins in lock files in the branch that first builds each image; the design page is corrected in the same branch |
| 10 | **The cross-region slice is not ready for a review in time** | Nothing depends on branch 34; it can be left out and listed |
| 11 | **Row-level security keyed to a per-transaction setting** (builder reads, live values) does not behave as designed* | DBR-10 to DBR-12 and DBL-06 to DBL-09 at L2, before the builder relies on it; the wall filter in code and the publish-time check by another user remain |
| 12 | **Docker Desktop licence** for whoever runs it (larger organisations need paid seats*) | Listed for the owner in `docs/design/left-out.md` |

Phase H adds these, most serious first:

| # | Risk | What we do about it |
|---|---|---|
| 13 | **Memory.** The default start already uses all 48 GiB of its ceiling. The drawing estimates a host of 52 to 80 GiB* (the first reviewer 68 to 88 GiB*), plus 2 to 4 GiB per cell for the 2 extra spares, and up to 2 more slots per cell during a switch. None of it is measured | Branch 40 measures first and the owner accepts the figure before anything else is built; phase H stops if not. One agent at a time keeps the peak to 14 slot containers per cell. A spare runs no JVM until loaded*. The steward instances stay in a profile until 53. `preflight` prints the host figure; `IFP_LOCAL_ROUTE=stub` for smaller machines |
| 14 | **The compiler's checker is now a wall.** For traversals and algorithms the restriction wall rests on new, complex code; unknown holes are possible | A closed allow-list written out by name in 41 and signed off by another reviewer; one hostile case per known hole; a form the checker cannot filter is refused; teams never write projection or algorithm calls; the output filter stays; another reader reviews the checker in 43 |
| 15 | **Free-form steward Cypher.** Community has no roles, and administration commands go to a system database that is never read-only: the supervisor's guards are the only barrier in front of Bolt. Ids hidden by string functions pass the result filter | Guards that fail closed at every step, tested by the hostile steward cases; no CALL and no GDS on steward instances; READ transactions; one credential per loader and a load stamp from `current_user`; the marker test on the `steward_ro` copy; the limit stated for compliance |
| 16 | **Two engines during the migration.** Two pools, two audiences, a setting per contract, the builder publishing to both, contracts that share a build (the sample system, `holding_totals`). A slip refuses builds on request or leaves a contract on a removed slot | The pool table fixed in 41 and checked by the start check; contracts sharing a build switch together; WEB-14, ART-44 and ONT-21 on both pools in every switch; a switch is undone by reverting its merge until 54 |
| 17 | **GPLv3 and the legal entity.** GPLv3 is accepted only while both cells belong to one legal entity, which is not confirmed (open point 23) | `ifp/*` images are never pushed to a registry; the licences are listed in 42; legal confirms before production; if the cells end up in separate entities, the owner decides again |
| 18 | **Weaker parity.** Teams rewrite every template by hand, so parity compares two hand-written queries that can share a mistake | Parity also compares both engines with the SQL-computed expected answers of `questions.yaml`; every value, no tolerance; decimals and ORDER BY included; a reader from another team checks each rewrite; the test questions do not change. **Not done as planned**: no person read the Cypher rewrites of phase H; parity stood in for it (`docs/design/left-out.md` item 27) |
| 19 | **Slower publish.** Import, indexes, FastRP and two JVM starts per build*; a roll-back to the previous build needs a full reload. The first builds and the start check get slower | Measured in 40; `FIRST_BUILDS_TIMEOUT_SECONDS` and the start-check limits set from the figures in 41; measured again in 55 |

## 7. Definition of done for the whole build

The build is done when all of the following are true, on a machine that has only Docker and git:

1. **Clean state.** `docker compose --profile test down -v` has been run; no image of the project, no volume
   and no container of it exists.
2. **The one command.** `docker compose up --build`, run once from the repository root with no other step
   and no API key, ends with `welcome` exiting with code 0.
3. **The printed logins.** The console shows the addresses, every demo username with its password, role, cell
   and working contexts, which model routes are live, how each of the sixteen first builds ended, and the
   demo warning.
4. **Every demo user can ask their agent a question.** Each printed login signs in at its cell's address,
   picks a working context, asks one of the suggested questions of the agent proposed for them and gets an
   answer with citations, verified facts, a time pair in words and a receipt - with the local model, not the
   stub.
5. **Barrier tests are green.** `wall-tests` (including the hostile agent and the search of logs and stores
   for marker values) and `contract-tests` pass with `LOCAL_ROUTE=stub`.
6. **Browser tests are green.** `e2e` passes for both cells.
7. **The hosted path is proven without a key.** The cases against `fake-anthropic` pass; with no key the
   hosted route says "not configured".
8. **Every element has its test plan and test code**, and every test in the plans either passes or is listed,
   with its reason, as belonging to something left out on purpose.
9. **Measured sizes are recorded.** `docs/runbook.md` holds the measured image sizes, disk used, memory in
   use, cold and warm start times, first-build time and the local model's answer time; every estimate marked
   * in `docs/design/design.md` that could be measured has been replaced or confirmed.
10. **Nothing forbidden is committed**: no assistant tooling files, no API key, no `.env` file, no private
    key, no host path, no person's name or e-mail address.
11. **The honest lists are current**: `docs/design/left-out.md` says what is not built and what is still open
    for the owner.
12. **A second start works.** `docker compose down` and the one command again keep data, keys and builds;
    the audit chain still verifies.

After phase H, also:

13. **Neo4j only.** No Ontop image, container, mapping or SPARQL template exists; every live build is served by
    a Neo4j slot behind its supervisor; the steward route reads the steward copies. "Every live build" is every
    build that can answer questions: the standing builds and the requested builds not yet expired; an expired
    requested build keeps its registry row without a slot (owner, 27 Dec 2026; `tools/dod_check.sh`).
14. **Every switch is recorded.** Each agent's TESTPLAN holds its parity result and the suites that passed
    before its switch.
15. **Neo4j is measured.** `docs/runbook.md` holds the measured memory per slot and per steward instance, the
    ceiling the owner accepted, and the publish, traversal and algorithm times; `preflight` prints the host
    figure.
