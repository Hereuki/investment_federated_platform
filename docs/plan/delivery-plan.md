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

How this maps to the ten steps of the build brief: step 0 = branch 01; step 1 = 02 (and 03); step 2 = 04 to
08; step 3 = 10 to 12; step 4 = 13 to 16; step 5 = 17 to 19 and 28, 29; step 6 = 20, 21, 25; step 7 = 09, 22
to 24, 32; step 8 = 30, 31, 33, 34 (and 26, 27); step 9 = 35 to 37. The refinements are: the Keycloak realm
moves early (the session service needs real tokens), the slice is cut through steps 3 to 7 before anything
is widened, and the real models come after the stub has carried the first answer.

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
