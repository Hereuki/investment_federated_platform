# Design as built - Docker Compose microservices

This is the design of the first build of the investment federated platform, **as it is being built**.

**How to read it**

- It starts from the chief architect's final design of 21 December 2026 and applies the build brief: the
  owner's hand-over rule ("one command, someone else runs it") and the fixes adopted after two critical
  reviews. The section structure of the final design is kept.
- Order of authority: the owner's decisions ([decisions.md](decisions.md)) win; then the build brief, which is
  folded into this text; then the rest of the design. The exact interfaces between services are written in
  `docs/contracts/`; where this page and a contract disagree on a name or a field, the contract wins and this
  page is corrected.
- An asterisk (*) marks anything **not verified**: an assumption, an estimate, or a mechanism nobody has yet
  tested. The memory and disk figures are measured (branch 37 for the first build, branch 55 for the Neo4j
  default start) and written in `docs/runbook.md`.
- Product versions: the image tags listed in section 7.10 were checked to exist on 21 December 2026. Every
  other version in this page is the one the researchers read on that day; it is pinned, and corrected here if
  needed, when the feature branch that uses it builds its image*.
- "Decision D3" or "decision Q6" means an owner's decision. "Fix A1" or "fix D2" means a correction adopted
  after the reviews ([reviews.md](reviews.md)). The two lists share some letters; a fix is always written with
  the word "fix".
- The owner's 22 answers are treated as settled. Section 11 lists only the choices made here and the points
  the owner has not yet been asked.
- **Phase H (drawing 07, revision 7, accepted 2026-12-25; [decisions.md](decisions.md) 4a) changed how the graph
  is served.** The first build served it as a virtual graph through Ontop (decision D3); phase H replaced that
  by Neo4j Community and Graph Data Science, one Neo4j slot per live build, and branch 54 removed Ontop. This
  page describes the Neo4j design. Drawings 04 to 06 are replaced by drawing 07 where they show serving.
  Sections 10, 11 and 13 keep the first build's comparison, questions and judging as a record: a row there
  that names Ontop describes the first build.

**Terms (each defined once)**

- **Container**: one running, isolated program. **Image**: the package a container starts from. **Docker
  Compose** ("Compose"): the tool that starts a set of containers from text files. **Compose project**: one
  named set of containers, networks and storage started together. **Profile**: a label; services carrying it
  start only when that profile is asked for. **One-shot job**: a container that does one task and exits.
  **Volume**: storage that Docker keeps for containers.
- **Network** (in Compose): a private wire. Two containers can talk only if both are attached to the same
  network. **Internal network**: one with no route out of Docker.
- **Cell**: everything one jurisdiction needs, kept apart from other jurisdictions. Here a cell is one half of
  the single Compose project: every service, network and volume of the cell carries the cell's name (`eu` or
  `us`).
- **Wall**: an information barrier around one client mandate's data or one restricted list (for example inside
  information held by a deal team). Every row carries a **set** of walls. An empty set means "behind no wall"
  (any entitled employee may see it), not "published to the world". **Wall scope**: the set of walls one
  session may see. **Working context**: the name a person sees for one wall scope in one region, for example
  "Mandate M-EU-001 (EU)".
- **Time pair**: as-of (when a fact is true in the world) plus known-at (when the source made it available).
- **Build**: one frozen set of tables (with its vectors) made for one agent, one wall scope, one region and one
  time pair. **Live build**: a build being served. **Manifest**: the record of what a build was made from.
  **Slot** (a **Neo4j slot**): one standing container that serves exactly one live build at a time, in its
  own Neo4j instance.
- **Neo4j Community**: the open-source graph database (GPLv3). **GDS**: Graph Data Science, Neo4j's library
  of graph algorithms (communities, similarity, paths, embeddings). **Cypher**: Neo4j's query language.
  **Label map**: the compiler's file saying which ontology terms become which Neo4j labels, relationship
  types and properties. **Supervisor**: the small in-house program inside the slot image that is its only
  door; Neo4j itself listens on the container's loopback only.
- **Query template**: a pre-approved query with typed parameters, compiled to Cypher and run by id. **Semantic contract** ("contract"): per caller,
  the ontology terms and templates it may use, with freshness and quality guarantees.
- **OpenAPI**: the standard machine-readable description of an HTTP interface. **MCP**: the standard way to
  offer tools to an AI agent.
- **OIDC**: the standard sign-in protocol. **Keycloak**: the open-source sign-in server. **Realm**: Keycloak's
  container for one set of users, groups and client applications. **Claim**: one signed statement inside a
  token (for example "member of mandate M-EU-001").
- **Token**: a short-lived signed note saying who is calling and what they may do. **Session token**: the
  platform's own token, bound to one person or system, one agent or caller, ONE wall scope, one region, one
  purpose, one run and one conversation. **Service assertion**: a 60-second token a service signs with its own
  private key to prove which service is calling.
- **BFF (back end for front end)**: the web server signs the user in and keeps every token; the browser holds
  only a cookie. **SSE (server-sent events)**: an HTTP response that stays open while the server pushes lines
  of text - used to report progress.
- **Envelope**: one result from the query API with its provenance, signed by the query API. A set of envelopes
  sent to a model is the "context pack" of drawings 01-05. **Run**: the work done to answer one question.
  **Run transcript**: everything sent to and received from the model during one run, kept by the LLM gateway.
  **Receipt**: the platform's record of one answered question (queries run, builds used, model calls, place in
  the audit chain).
- **EP1-EP4**: the four enforcement points of drawing 03 - ingestion, projection build, query API, LLM gateway.
- **Row-level security (RLS)**: the database itself hides rows from a database user. **pgvector**: the
  PostgreSQL add-on that stores and searches embeddings (lists of numbers that represent text, used for "find
  similar").
- **Stub model**: a tiny built-in stand-in for a language model, used for tests and weak machines.

---

## 1. Summary

1. **Shape.** ONE Compose project named `ifp`. The root file `compose.yaml` includes three files: a small
   global part (front door, Keycloak) and one part per regional cell (EU, US). `docker compose up --build`
   from the repository root starts everything. Only the front doors publish ports, on `127.0.0.1`.
2. **Choice 1 - PostgreSQL 18 holds every record** (graph tables, per-build copies, vectors with pgvector,
   ticks), on six small servers per cell so that the network, not only a grant, separates record, serving,
   live, platform, audit and portal data. PostgreSQL stays the system of record and the staging copy of
   every build; the builds are served from Neo4j (choice 2).
3. **Choice 2 - one Neo4j slot per live build, from a fixed pool** (drawing 07; decisions 4a). Each live build
   is loaded into its own Neo4j Community instance with GDS, re-pointed by the builder; no container may
   control Docker. The demo data set starts **8 builds per cell, each on its own slot**; the pool is **10
   slots per cell** (8 live + 2 spare), all inside the cap, 2,048 MiB each; an idle slot runs no Java. Each
   slot has a supervisor that admits only a session whose agent, wall scope and region equal the slot's
   assignment, and runs only compiled templates by id. The steward route reads two steward copies of the
   record on four Neo4j steward instances per cell (1,152 MiB each; section 7.6).
4. **Choice 3 - people enter through a platform-owned "ask" service, not through Django.** React -> Django
   (BFF) -> ask service -> one agent container -> query API and LLM gateway. Django never holds a session
   token, a store credential or a route to data; answers are stored once, in the audit store.
5. **Choice 4 - Keycloak says who a person is and what they are entitled to; an in-house session service turns
   that into a one-wall-scope session token; Open Policy Agent decides every request and re-checks the scope.**
   Other internal systems register as Keycloak clients and get the same kind of token (decision D13), for the
   "no wall" scope only in this build.
6. **Choice 5 - one LLM gateway, two real model routes.** Walled or resident data goes only to a local
   open-source model inside the cell; public or synthetic-demo data may go to the hosted Claude API, switched
   on only when a key is supplied; the gateway refuses anything else (decision Q6). The gateway owns the run
   transcript: an agent never sends free text to a model.
7. **Choice 6 - one agent container per agent and wall scope.** Agent code is treated as untrusted. A
   container only ever serves one wall scope and sits on its own network, so it has nothing from another wall
   to leak.
8. The default start is the owner's whole first build: both cells, five agents, the local model, the tick
   stream, the steward route, the door for other systems and cross-region totals. The memory limits add up to
   exactly 73.0 GiB (74,752 MiB; `docs/contracts/topology.yaml`), with a stated host figure of 73 GB of memory
   for Docker (accepted by the owner on 2026-12-25) and 30 GB of disk. Measured in branch 55 on the clean
   install (`docs/runbook.md` 3.0): about 42 GiB in use at rest with the real local model (42,706 MiB, 57% of
   the limits), at most 46,003 MiB during the suites; branch 37 measured about 19 GiB before drawing 07.
9. Growth to the fuller "Option B" of drawing 05 is one adapter at a time behind named interfaces (section 9);
   what this build proves and does not prove is stated there.

---

## 2. Service catalogue

Owners: **platform** = the platform team; **portal team** = the part of the platform team that owns the web
application; agent containers belong to the named agent team; data-domain teams and compliance own content
(files), not containers. Memory is the limit of `docs/contracts/topology.yaml` in MiB, not measured use; the
limits of everything that keeps running add up to exactly 74,752 MiB (73.0 GiB). Networks are defined in
section 7.2. Where this page and the contracts differ, the contracts are right.

**Names.** In the Compose files every cell service carries the cell suffix (`query-api-eu`, `query-api-us`);
every cell network and volume carries the cell prefix (`eu-control`, `eu-record-db-data`). In the tables below
`<cell>` stands for `eu` or `us`. Services with no profile named start with the one command.

### 2.1 Global part (started once, shared by both cells)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* | Profile |
|---|---|---|---|---|---|---|---|---|
| `preflight` (job) | First job. Reads the memory and disk Docker really has; prints a plain warning below the stated minimum (73 GB memory, 5 processors, 30 GB disk) | Python | platform | none | Nothing | - | 64 MiB | default |
| `volumes-init`, and per cell `volumes-init-<cell>` (jobs) | First job. Creates every shared volume and hands it to user and group id 10001, which every in-house image runs as | shell | platform | none | The shared volumes | - | 64 MiB each | default |
| `python-base`, `agent-runtime` (jobs without work) | The one shared base image `ifp/python-base`: Python 3.13 with the shared library installed. Every in-house image starts from it. `agent-runtime` is the same for the agent runtime image `ifp/agent-runtime`. Each is a Compose job whose container runs `true`: it exists so that Compose builds the two base images before the images that start from them | `python:3.13-slim` | platform | none | - | - | 16 MiB each | default |
| `edge` | The front door for people. Plain HTTP on `127.0.0.1`: port 8080 serves the EU web application and passes `/api/` to the EU portal; 8081 does the same for the US; 8082 forwards **only the realm's sign-in paths** to Keycloak | Caddy 2.11 with the React build copied in | platform | `public`, `id-front`, `eu-edge`, `us-edge`, `edge-dev`, `welcome` | Nothing | - | 64 MiB | default |
| `keycloak` | Signs people in; holds users, job roles and entitlements (mandates, restricted lists, regions); signs in registered internal systems. Its admin console is not reachable from the host | Keycloak 26.8.4, realm imported at start | platform (identity) | `id-db`, `id-front`, `eu-id-portal`, `eu-id-session`, `eu-id-systems`, `us-id-portal`, `us-id-session`, `us-id-systems` | Nothing itself | - | 1024 MiB | default |
| `identity-db` | Keycloak's database | `ifp/postgres` (PostgreSQL 18) | platform (identity) | `id-db` | Users, groups, clients; volume | - | 192 MiB | default |
| `model-fetch` (job) | Downloads the language-model file and the embedding-model files once, checks each against a pinned checksum | Python | platform | `fetch-egress` while it runs | Volume `models` (shared, read-only for readers) | - | 256 MiB | default |
| `ref-publish` (job) | Generates the synthetic global reference data products (instruments, issuers, stand-in taxonomies) that each cell then ingests through its own EP1 | Python | platform; content by the reference-data domain team | none | Volume `global-ref` | - | 512 MiB | default |
| `welcome` (job) | Last job. Waits for every door to be healthy and for the first builds to finish or report, then prints the addresses, every demo login (username, password, role, cell, working contexts), which model routes are live, and a warning that these are demo logins | Python | platform | `welcome` (with `edge`; it polls the doors itself) | Nothing | - | 64 MiB | default |
| `xregion-broker` | The only component with a path to both cells; relays aggregate-only requests for cross-region questions (decision Q4) | In-house, FastAPI | platform | `eu-xr`, `us-xr` | Nothing (links held in memory) | relays to each cell's EP3 | 128 MiB | default |
| `web-dev` | React development server with live reload | Node.js 26 + Vite, in a container | portal team | `edge-dev` | Nothing | - | 1024 MiB | `dev` |
| `fake-anthropic-<cell>` | Stands in for the hosted model API so that the real hosted code path is tested without a key (fix F4) | In-house, FastAPI | platform | `<cell>-egress` (one container per cell, next to `llm-egress-<cell>`) | Records the requests it receives, in memory | - | 96 MiB each | `test` |
| `e2e`, and per cell `contract-tests-<cell>`, `wall-tests-<cell>`, `agent-hostile-<cell>` | Browser tests through the real front door; generated requests against every OpenAPI document; tests that try each forbidden path and expect a refusal; a deliberately hostile agent image (fix A6) | Playwright, Schemathesis, pytest | platform | `e2e` shares the network of `edge`; `contract-tests-<cell>` shares that of `api-door-<cell>`; `wall-tests-<cell>` is on `<cell>-control` and `<cell>-front`; `agent-hostile-<cell>` takes the place of one agent on `<cell>-agent-client-m001` | Nothing | - | `e2e` 2048 MiB; per cell 512, 256 and 128 MiB | `test` |

### 2.2 Cell part - portal zone (outside the enforcement boundary)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `portal-<cell>` | The web application's back end (BFF): sign-in, cookie session, the API React calls, conversation index, feedback; relays progress events and the filed answer. Its tables are made and upgraded by the job `portal-migrate-<cell>` (the same image), which runs before it | Django + django-ninja + Uvicorn + Authlib | portal team | `<cell>-edge`, `<cell>-id-portal`, `<cell>-portal-db`, `<cell>-front` | Via `portal-db-<cell>` | none - and must not | 320 MiB (`portal-migrate-<cell>`: 256 MiB) |
| `portal-db-<cell>` | The portal's own database | `ifp/postgres` | portal team | `<cell>-portal-db` | Web sessions (Keycloak tokens, encrypted), conversation index (pointers and generated titles), feedback (rating and category), pinned answers (pointers). **Nothing a user types** (fix B4); volume | - | 192 MiB |

### 2.3 Cell part - access zone (platform-owned; the "agent access layer" of drawing 01, plus the way in for people and systems)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `ask-service-<cell>` | People's way in. Lists a person's working contexts, proposes the agent, obtains the session, opens the run at the gateway, starts and watches the agent container, fetches the answer of record from the gateway, checks every envelope's signature, files the answer, releases it, closes the session, reopens stored answers. Stores each turn's owner and context and refuses any other reader (fix B1) | In-house, FastAPI | platform | `<cell>-front`, `<cell>-control`, `<cell>-platform-db`, `<cell>-embed`, `<cell>-xr`, every `<cell>-agent-...` network | Turn index (ids, owner, context, status - no text) in `platform-db`; progress buffers in memory | none; calls EP3 and EP4 and verifies their signatures | 256 MiB |
| `session-service-<cell>` | Checks Keycloak tokens, reads entitlements from them, issues the session token bound to ONE wall scope, one run and one conversation; records session closure; checks both people's tokens and a recent sign-in for two-person approvals (fix D5) | In-house, FastAPI | platform (security) | `<cell>-control`, `<cell>-id-session`, `<cell>-platform-db`, `<cell>-systems`, `<cell>-xr` | Sessions and approvals in `platform-db`; signing key in the keys volume | token part of **EP3** (and of EP4) | 160 MiB |
| `opa-<cell>` | Answers "may this caller do this?" from written rules; no answer means refusal. Also confirms, with a separately written rule, that the requested wall scope is within the person's entitlements (fix D3) | Open Policy Agent 1.23.3 in a derived image: policy baked in, read-only, with a health probe | platform; rules reviewed by compliance | `<cell>-control` | Nothing | decision point for EP2, EP3, EP4 | 96 MiB |
| `registry-api-<cell>` | Dynamic state only (fix H1): which builds are live, which slot serves which build, the build-request queue, the query-time restrictions (deny list). Entries carry the walls of what they describe and are filtered by the caller's wall scope; only the query API may read the deny list (fix B3) | In-house, FastAPI | platform | `<cell>-control`, `<cell>-platform-db` | Database `registry` in `platform-db` | supports EP2, EP3 | 160 MiB |
| `query-api-<cell>` | The only way to data, **for agents**. One OpenAPI operation and one identical MCP tool per approved template; checks token and policy, picks the build, runs an identity probe, encodes the parameters and sends the compiled template by id to the build's Neo4j slot (with the expanded deny list for traversals and algorithms), applies restrictions, signs the envelope, writes the audit records | In-house, FastAPI + the official MCP Python SDK | platform | every `<cell>-agent-...` network, `<cell>-control`, `<cell>-serving`, `<cell>-serving-db`, `<cell>-embed`, `<cell>-live-db`, `<cell>-xr` | No data of its own; per-build read-only credentials (volume written by the builder); its signing key | **EP3** | 256 MiB |
| `steward-query-<cell>` | The same image with other settings (fix C4): the steward route: free-form read-only Cypher on the two steward copies (four Neo4j steward instances), behind four guards. It is their only caller and is on no agent network | same image | platform | `<cell>-control`, `<cell>-steward` | as above | **EP3** (steward route) | 160 MiB |
| `systems-query-<cell>` | The same image with other settings (fix C4): the door for other internal systems. Serves the "no wall" scope only (fix G1) | same image | platform | `<cell>-control`, `<cell>-systems`, `<cell>-serving`, `<cell>-serving-db` (not on `<cell>-embed`: a system's operations need no text search) | as above | **EP3** (systems route) | 160 MiB |
| `xregion-query-<cell>` | The same image with other settings: the fourth instance. It answers the cross-region broker, and only it, with aggregate-only envelopes (totals over groups; decision Q4). It is on no agent network and no steward network | same image | platform | `<cell>-xr`, `<cell>-control`, `<cell>-serving`, `<cell>-serving-db` | as above | **EP3** (cross-region route) | 160 MiB |
| `oversight-service-<cell>` | Steward and oversight actions (fix C4): requesting and approving an all-walls steward session, adding or removing a restriction, approving an erasure, looking up an audit reference. Every action needs two different people (fix D5) | In-house, FastAPI | platform (security), under compliance | `<cell>-control` only (the portal reaches it only through a thin pass-through in `ask-service`, which forwards the request and the person's token unchanged and keeps no oversight state) | Nothing of its own: approvals and steward sessions are kept by `session-service`, restrictions by `registry-api`, every action by `audit-service` | supports EP3 | 128 MiB |
| `llm-gateway-<cell>` | The only way to a language model. Owns the run transcript (fix A2): it builds what the model sees from the registered instructions, the recorded question, platform-built history and signed envelopes of this session. Decides which model the data may go to; writes an "opened" audit event before each call and a "closed" one after; has a built-in stub model | In-house, FastAPI + the Anthropic Python SDK | platform | every `<cell>-agent-...` network, `<cell>-control`, `<cell>-llm-local`, `<cell>-llm-out` | Run transcripts in memory until filed; the vendor API key, if one is supplied, is given only to this service | **EP4** | 256 MiB |
| `catalog-api-<cell>` | The unified catalog, thin: data-product contracts, lineage events, quality scores, freshness, glossary, ownership, and whether a product is registered synthetic. Entries carry the walls of what they describe and are filtered by wall scope (fix B3) | In-house, FastAPI | platform; content by data-domain teams | `<cell>-control`, `<cell>-platform-db` | Database `catalog` in `platform-db` | supports EP1 (lineage, quality, freshness) | 160 MiB |
| `platform-db-<cell>` | Database server for the access zone's own bookkeeping | `ifp/postgres` | platform | `<cell>-platform-db` | Databases `registry`, `catalog`, `session`, `ask`; volume | - | 256 MiB |

### 2.4 Cell part - agent zone (team-owned, treated as untrusted)

One container per agent **and** wall scope (fix A1), declared up front like the slots:
`agent-<agent>-<scope>-<cell>`. A container only ever serves one wall scope and sits on its own network.
For the demo data that is 8 containers per cell. The scope parts of the names below are examples; the
Compose renderer fixes them*.

| Name (EU shown) | Agent and wall scope | Calls tools over | Owner | Network | Stores | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `agent-research-public-eu` | Research; no wall | MCP | Research team | its own only | Nothing | none | 128 MiB |
| `agent-research-rl01-eu` | Research; no wall + restricted list `RL-EU-01` | MCP | Research team | its own only | Nothing | none | 128 MiB |
| `agent-risk-m001-eu` | Risk; no wall + mandate `M-EU-001` | REST | Risk team | its own only | Nothing | none | 128 MiB |
| `agent-risk-m002-eu` | Risk; no wall + mandate `M-EU-002` | REST | Risk team | its own only | Nothing | none | 128 MiB |
| `agent-client-m001-eu` | Client; no wall + `M-EU-001` | REST | Client team | its own only | Nothing | none | 128 MiB |
| `agent-client-m002-eu` | Client; no wall + `M-EU-002` | REST | Client team | its own only | Nothing | none | 128 MiB |
| `agent-trading-m001-eu` | Trading; no wall + `M-EU-001` | REST | Trading team | its own only | Nothing | none | 128 MiB |
| `agent-ops-public-eu` | Ops; no wall | MCP | Ops team | its own only | Nothing | none | 128 MiB |

All are built from the platform agent runtime (a small FastAPI service plus a thin tool-calling loop) with a
thin team layer on top. The goal-driven agent is **not in this build** (owner's answer to D7); its place is
reserved (section 9).

### 2.5 Cell part - serving zone (platform-owned; what answers questions)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `neo4j-slot-01-<cell>` ... `neo4j-slot-10-<cell>` | One Neo4j instance per live build (8 live, 2 spare). The builder exports the locked build's staging tables into the slot's hand-off folder; the supervisor imports them, writes FastRP once, restarts the database read-only and checks the `:Build` node. **The supervisor is the only listener** (fix C1, carried over): it checks the caller's service assertion and the session token against the slot's assignment, then runs the compiled template of the requested id with the parameters bound; Neo4j listens on the container's loopback only. An idle slot runs no Java | Neo4j 5.26.35 Community (pinned by fingerprint) + GDS 2.13.16 (by checksum) + the in-house supervisor (Python), as one derived image `ifp/neo4j-slot` | platform | `<cell>-serving` only (it reads no database) | its own data volume (the loaded build); its assignment and the export in its sub-path of the slots volume | back end of EP3; the supervisor's admission check, compiled templates by id and the `:Build` match in every query are the independent barriers | 2048 MiB each (heap 768 MiB, page cache 64 MiB); an idle slot runs no Java and uses far less |
| `serving-db-<cell>` | Holds the build tables agents read and their vectors | `ifp/postgres` (PostgreSQL 18 + pgvector); `max_connections` 200, shared memory 256 MB (fix C2) | platform | `<cell>-serving-db` | One schema and one database user per build; volume | backs EP2, EP3 | 768 MiB |
| `live-db-<cell>` | Holds the latest tick values, apart from the build tables (fix C3) | `ifp/postgres` | platform | `<cell>-live-db` | Table of latest values under row-level security; volume | backs EP1 (ticks), EP3 | 128 MiB |
| `embedding-<cell>` | Turns text into vectors; one shared local model so build and search always match | Hugging Face text-embeddings-inference, CPU image `cpu-1.10`; model `BAAI/bge-small-en-v1.5` (384 dimensions) | platform | `<cell>-embed` | Reads the shared `models` volume, read-only | - | 768 MiB |
| `neo4j-steward-a-<cell>`, `neo4j-steward-b-<cell>`, `neo4j-steward-allwalls-a-<cell>`, `neo4j-steward-allwalls-b-<cell>` (steward zone) | Free-form read-only Cypher over two steward copies of the record: the `steward_ro` copy holds rows behind no wall only; the `steward_allwalls` copy holds every row of the cell and the quarantine and is used only for approved all-walls sessions (decision Q3). Each copy has an active and a standby instance; `steward-query` sends new queries to the ready one with the newer load stamp. Same supervisor in steward mode; the all-walls instances also require the approval claim and its expiry. No GDS loaded | The slot image `ifp/neo4j-slot` | platform | `<cell>-steward` only | its own data volume; the copy in its sub-path of the copy volume | back end of EP3's steward route | 1152 MiB each; all four run in the default start, outside the pool of slots |
| `steward-loader-ro-<cell>`, `steward-loader-allwalls-<cell>` (jobs, steward zone) | Read the record as their one role (`steward_ro` or `steward_allwalls`) after each ingest batch and write a copy into the sub-path that holds the older copy | Python, `ifp/steward-loader` | platform | `<cell>-record-steward` | the copy volumes | - | 256 MiB each (jobs) |

### 2.6 Cell part - record zone (platform-owned; the system of record)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `record-db-<cell>` | Holds the knowledge graph and core graphs as append-only bitemporal node and edge tables, tick history, and the quarantine (rows that failed tagging - treated as all-walls data) | `ifp/postgres`; shared memory 256 MB | platform | `<cell>-record`, `<cell>-record-steward` | Record tables; volume | backs EP1 (constraints), EP2 | 512 MiB |
| `projection-builder-<cell>` | Runs each team's projection spec, one build at a time from a queue: select (wall scope and region first), weight, augment and analyse, embed, write the manifest, publish to a free slot, test, switch | In-house, Python (SQL + NetworkX / rustworkx in memory) | platform; specs by agent teams | `<cell>-record`, `<cell>-serving-db`, `<cell>-serving`, `<cell>-embed`, `<cell>-control` | Writes build schemas to `serving-db`; slot assignments and per-build credentials to volumes | **EP2** | 768 MiB |
| `seed-data-<cell>` (job) | Generates this cell's synthetic regional data products, from a fixed seed, to a stated row budget | Python (the ingestion image) | platform | none | Volume `<cell>-landing` | - | 512 MiB |
| `ingest-batch-<cell>` (job at start; `docker compose run` for later loads; source in `services/ingest`, image `ifp/ingest`) | Batch ingestion: applies the record-table migrations the compiler generated; maps to ontology terms, validates, resolves entities, appends tagged rows; rejects any row without wall and residency tags; compares a derived product's wall rule with the tags of its declared inputs (fix D4) | In-house, Python + dlt + compiled checks | platform runs it; mappings by data-domain teams | `<cell>-record`, `<cell>-control` | Appends to `record-db` | **EP1** | 768 MiB |
| `keys-init-<cell>` (job) | Makes the cell's key pairs on first start: private halves where only their owner mounts them, public halves read-only for verifiers | Python | platform | none | The cell's keys volume | - | 64 MiB |
| `first-builds-<cell>` (job) | Queues the eight demo builds through the real builder and reports each one as live or failed. A failed build is reported; it does not keep the sign-in page down (fix H2) | Python | platform | `<cell>-control` | Nothing | exercises EP2 | 64 MiB |

There is no `admin` container. A platform command is run inside the service that owns the task:
`docker compose exec <service> python -m app.cli <command>`. Verifying the audit chain is a command of
`audit-service`, listing builds and slots a command of `registry-api`, queueing a rebuild a command of
`projection-builder`. An erasure is not a command: it needs two people and goes through
`oversight-service` (section 2.3).

### 2.7 Cell part - audit zone (platform-owned, administered apart)

| Name | What it does | Technology | Owner | Networks | Stores what, where | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `audit-service-<cell>` | The single writer of the audit trail: chains events by keyed hash, stores questions, prompts, answers and envelopes encrypted per person, anchors the latest hash, serves receipts. Releases a stored answer only with a session token and itself checks owner and wall scope (fix B2) | In-house, FastAPI | platform (audit), under compliance | `<cell>-control` (in), `<cell>-audit` and `<cell>-anchor` (out) | Via `audit-db`; anchor in volume `<cell>-audit-anchor` | all four EPs refuse if it cannot write | 160 MiB |
| `audit-db-<cell>` | The audit trail | `ifp/postgres` | platform (audit) | `<cell>-audit` | Hash-chained event table, encrypted payloads, key table; volume | - | 192 MiB |
| `audit-anchor-<cell>` | A small service that keeps the latest chain hashes outside the audit service's reach: it accepts one anchor line at a time from `audit-service` and appends it to its own volume. It never rewrites. The anchor is outside the audit database, not outside Docker or the machine | In-house, Python | platform (audit) | `<cell>-anchor` (with `audit-service` only) | Volume `<cell>-audit-anchor` | - | 64 MiB |

### 2.8 Cell part - stream, models, other systems

All of these are part of the default start (they were optional profiles in the final design).

| Name | What it does | Technology | Owner | Networks | Stores | EP | Memory* |
|---|---|---|---|---|---|---|---|
| `kafka-<cell>` | One message broker for the tick replay | Apache Kafka 4.4.0, single node | platform | `<cell>-stream` | Topic log; volume | - | 512 MiB |
| `tick-replay-<cell>` | Publishes synthetic ticks in event-time order at a chosen speed | Python | platform (stands in for the market-data team) | `<cell>-stream` | Nothing | - | 64 MiB |
| `tick-ingest-<cell>` | Reads ticks, validates, tags (walls, residency, receipt time), appends to history and updates the latest-value table; one audit event per window. It is **not** on the serving network (fix C3) | Python, plain Kafka consumer | platform | `<cell>-stream`, `<cell>-record`, `<cell>-live-db`, `<cell>-control` | Appends to `record-db`; writes `live-db` | **EP1** (ticks) | 128 MiB |
| `local-llm-<cell>` | The local open-source language model (decisions D4, Q6). One container per cell for network isolation; both read one copy of the weights (fix H6) | llama.cpp server on CPU (image pinned by fingerprint), OpenAI-compatible chat endpoint with tool calling; model `Qwen3-4B-Q4_K_M.gguf`, thinking mode off | platform | `<cell>-llm-local` (gateway only) | Reads the shared `models` volume, read-only | - | 3584 MiB (context of 4,096 tokens) |
| `llm-egress-<cell>` | The only way out towards the internet: a forward proxy that allows one host name, the hosted model's API. In tests its one allowed host is `fake-anthropic` | Forward proxy with a host allow-list (product fixed by its branch*) | platform | `<cell>-llm-out`, `<cell>-egress` | Nothing | - | 64 MiB |
| `api-door-<cell>` | A second, separate door for other internal systems (decision D13) on `127.0.0.1`: port 8090 (EU), 8091 (US). Forwards only three groups of paths: Keycloak's token path of the realm (the client-credentials sign-in of a system); `/session/v1/system-sessions` to the session service; and the query paths `/v1/*`, `/mcp/*`, `/openapi/*` and `GET /.well-known/oauth-protected-resource/*` to the systems query API. Everything else is 404 | Caddy 2.11 (the front-door image) | platform | `<cell>-systems-door` (not internal; it publishes the port), `<cell>-systems`, `<cell>-systems-client`, `<cell>-id-systems` | Nothing | - | 64 MiB |
| `sample-system-<cell>` | A tiny registered sample system that calls two operations through the door | Python | platform | `<cell>-systems-client` | Nothing | - | 64 MiB |

**Not built in this build:** telemetry (`obs`), the write-once seal store (`seal`), the Trino comparison
(`lake`), the goal-driven agent (`goal`). See section 9.

**Counts** (from `docs/contracts/topology.yaml`, checked against the rendered Compose files by a test).
Global: 4 standing containers and 7 jobs. One cell: 51 standing containers - 2 in the portal zone, 10 in the
access zone, 8 agents, 13 in the serving zone (10 Neo4j slots, the serving database, the live database, the
embedding server), 1 in the record zone, 4 for the tick stream, 6 on the steward route (`steward-query`,
`oversight-service`, the four steward instances), 3 for other systems, 3 in the audit zone, 1 for
cross-region totals - and 8 jobs (the two steward loaders among them). In all 129 containers: 106 keep
running, 23 are jobs that exit. Of the standing ones, 14 per cell come from the Neo4j slot image: the 10
slots (8 loaded, 2 idle spares with no Java) and the 4 steward instances (section 7.6).

---

## 3. Data stores

### 3.1 Which engine holds what

Every database container uses one derived image, `ifp/postgres`, built from `pgvector/pgvector:1.0.0-pg18` (a
full PostgreSQL 18 with the vector add-on), so thirteen servers cost memory, not disk. On first start the
image's own scripts create **that server's roles and databases only**, selected by the setting `IFP_DB_ROLE`
(fix C6). There is no shared administrator job with a route to every database. PostgreSQL 18, not 19: version
19 is one month old.

**Who creates tables.** Each service owns its tables and applies its own numbered SQL migrations at start
(one helper in the shared library, guarded by a database advisory lock so two starts cannot collide). Record
tables come from the schema compiler as numbered, additive migrations, applied by the ingestion image.
A non-additive ontology change (removing or renaming a class) has no automatic path in this build: the
supported reset is `docker compose down -v` and a fresh start.

| Data | Engine and place | Who may write | Who may read |
|---|---|---|---|
| **Knowledge-graph tables** and the core graphs (named groups of these tables) | `record-db`, schema `rec`: one append-only table per class and per relation. Every row carries `walls` (a set, `text[]`; empty = behind no wall), `residency`, `valid_from`, `valid_to`, `known_at`, `recorded_at`, `source` | user `ingest_writer`: INSERT only; a trigger blocks UPDATE and DELETE | `builder_reader` under forced RLS keyed to the build's wall scope (3.3); `steward_ro` (rows behind no wall); `steward_allwalls` (enabled only inside an approved window) |
| **Per-build tables** (the staging copy of each build; the Neo4j slot loads it) | `serving-db`, one schema per build (`b_<random id>`): in-scope nodes and edges (each still carrying `walls`), weights, derived edges, scores, reach along named relation chains, the build's tick slice, a one-row identity table and the manifest. Plain primary and foreign keys | the builder, until publish; then nobody: the tables are owned by a role that cannot sign in (fix C7; decision D10 "copied, then locked") | exactly one database user, `r_<build id>`, with SELECT only |
| **Vectors** | `serving-db`, a `chunk` table with a pgvector column inside the build's own schema; created and dropped with the build | as above | the same one user |
| **Ticks and series** | History in `record-db`, schema `ts`, tables partitioned by month, append-only, same tags on every value. A per-build slice at the build's time pair in the build schema | `ingest_writer` (batch), `tick_writer` (stream) | build users (their slice); the builder |
| **Latest tick values** | `live-db`: one table under forced RLS. The rule maps the reading session's wall scope, set per transaction by the query API, to the rows whose `walls` are within it | `tick_writer` only | `query-api` only, as a read-only user |
| **Catalog** | `platform-db`, database `catalog`: data-product contracts (ODCS documents), lineage (OpenLineage events), quality scores, freshness checks, glossary, owners, the "registered synthetic" flag. Every entry carries the walls of what it describes | `catalog-api` only (jobs post to it) | `catalog-api`, filtered by wall scope |
| **Builds, slots, queue, restrictions** | `platform-db`, database `registry` | `registry-api` only | `registry-api`; the deny list only for the query API |
| **Sessions and approvals; turn index** | `platform-db`, databases `session`, `ask` | their owning service only | the same |
| **Audit** | `audit-db`: hash-chained events; prompts, questions, answers and envelopes encrypted per person; key table. Latest hash also appended to the anchor volume | user `audit_writer`: INSERT only, used only by `audit-service` | `audit-service` |
| **Portal data** | `portal-db`: web sessions, conversation index (pointers, a generated content-free title: agent, context, date), feedback (rating + category), pinned answers (pointers). **No answer text, no facts, no prompts, nothing a user types** | `portal` | `portal` |
| **Identity and entitlements** | `identity-db` (global), Keycloak's own tables: people, job roles, group membership per mandate and restricted list, regions; client applications for the portal and each registered system | `keycloak` | `keycloak` |
| **Generated files** | Committed under `generated/` and **baked into the images that use them at build time** (fix H1): the compiled Cypher templates and the graph label map, the builder's export plans and the steward export, per-contract OpenAPI documents and MCP tool lists, table migrations, data checks, policy data | the schema compiler, run by a developer; a test fails if regenerating changes anything | the images |
| **Hand-off files** | Volumes: slot assignments (with the slot's Neo4j password) and build exports, steward copies, per-build credentials, public keys. Written to a temporary name, then renamed, so a reader never sees half a file | the builder; `keys-init` | mounted read-only elsewhere |

No object store, vector database, time-series database, search engine or cache runs in this build. The one
message broker is Kafka, for the tick replay.

**Why six database servers per cell and not one.** In Compose the network is the only wall that can be drawn
around a server. With separate servers the portal has no route to any platform table, the query API and the
Neo4j slots have no route to the record tables (the query API reaches only copied build rows; a slot reaches no database at all), the tick consumer has
no route to the build tables, and nothing but `audit-service` has a route to the audit trail.

### 3.2 How the graph is served (drawing 07; decision D3 replaced by decisions 4a)

- The record and every build's staging copy are **ordinary PostgreSQL tables**. The first build read them as a
  virtual graph (decision D3); on 2026-12-25 the owner accepted drawing 07 instead ([decisions.md](decisions.md)
  4a), and branch 54 removed the virtual graph. Each live build is now loaded into **its own Neo4j Community
  instance with GDS**, a Neo4j slot, after it is locked; the staging schema stays the load source and serves
  the plain SQL reads below.
- Every graph question is an **approved template**: a look-up or a traversal written by the agent's team in
  parameterised Cypher, or an algorithm template (a subgraph type, an algorithm and its parameters) whose
  Cypher the compiler writes. The compiler parses and checks each template against the contract (only
  contract terms, no write clause, no procedure outside the list), inserts the `:Build` match into every text
  and the `$deny` filter on every node of a traversal or algorithm, and bakes the compiled templates into the
  images (`docs/contracts/generated-layout.md`).
- At question time the query API encodes each parameter through its strict typed encoder and sends the
  template **id** with the values to the supervisor of the build's slot (`POST /v1/run`). The supervisor binds
  them as Cypher parameters: values are never written into query text, and a body that carries Cypher text is
  refused. Injection attempts are test cases.
- Neo4j is read-only after its load, keeps only the one build, has no published port, listens on its
  container's loopback only and sits on `<cell>-serving` only, where it reaches no database. Its image is pinned
  by fingerprint and GDS by checksum; licences and accepted alerts are written down in
  `docs/accepted-risks/neo4j.md`. No `ifp/*` image is pushed (decisions 4a, GPLv3 inside one legal entity).
- **Graph computation at question time** (what D3 had left out): reach and paths of unknown depth (traversals,
  stepwise or bounded, within a node cap) and algorithms (communities, similarity, paths) through GDS, inside a
  size rule and a time budget of 20 s, single-threaded with a fixed seed so that two loads of one build give
  the same answer. FastRP embeddings are written once, at load, with a fixed seed. The query API expands the
  restriction list on the build's staging tables and sends it as the deny list, so a restricted entity is
  removed from every node a traversal or algorithm touches.
- Build-time steps (weights, derived edges, scores, reach along named relation chains) still run in the
  builder, in memory, and are written back as tables. Chain depth is set per chain by each agent team in its
  projection spec, inside a platform cap on rows per build (decision D16). Projection specs are data only:
  declarative, checked against a schema, with no SQL or code fragments; a new algorithm needs a platform
  release.
- Three kinds of read are plain SQL under the same build user on the staging schema and are separate
  operations of the query API, as in drawing 05: vector search, series values, latest values (`live-db`). The
  SQL identity probe runs before every operation. Catalog look-ups go to `catalog-api`, filtered by the
  session's wall scope.
- There is no fall-back to another engine: the "translate at build time" fall-back of decision D14 went with
  Ontop. What drawing 07 costs: each build is loaded once more (an import, FastRP and two JVM starts, about 74
  to 85 s at the row cap, measured in branch 40), 2,048 MiB per slot, and a rollback is a full reload.

### 3.3 Walls, time and audit enforced in the database, not only in code

- **Wall tags are sets (fix D2).** Column `walls text[]`. A row is visible only if **every** wall in it is in
  the session's scope. A fact derived from two mandates carries both walls and is visible only to a scope that
  holds both.
- **EP1 cannot be skipped.** `walls` and `residency` are NOT NULL with check constraints on every record and
  tick table: every member of `walls` must be a registered wall; `residency` must be `GLOBAL` or this cell's
  own region. A US-resident row cannot be stored in the EU cell at all. There is no default to "no wall": a
  data product must state its wall rule, and an internal-domain product whose rule yields "no wall" needs a
  named approver (`public_approved_by`) in its contract (fix D4).
- **EP1 checks that a tag is right, where it can (fix D4).** For a derived data product, ingestion compares
  the product's wall rule with the tags of the inputs declared in its lineage and refuses a weaker one.
- **EP2 is double.** The builder's selection puts the wall and region filter first; and its database user
  reads `record-db` under forced RLS keyed to a per-transaction setting that names the build's wall scope (our
  design, untested*). That catches a forgotten filter. To catch a wrong scope as well, build tables keep the
  `walls` column with a database check "walls within this build's scope", and a **different** database user
  verifies it at publish (fix D2).
- **A build user reads one schema.** No service connects as a database owner or superuser. Build tables are
  owned by a role that cannot sign in; the build's reader gets SELECT only (fix C7). Before a build goes live
  the builder proves that its user is refused on every other build. Known and accepted: any database user can
  read row-count estimates of other builds' tables.
- **Build identity, three independent checks (fix D1).**
  1. The **compiler**, not the team, inserts the build-identity check into every template; the compile fails
     without it.
  2. The **query API** runs an explicit identity probe per request against the build's one-row identity table
     (build id, agent, wall-scope id, region) and refuses on mismatch. A mismatch is a refusal with a reason
     and an alarm, never an empty answer. The same probe guards vector search and series reads.
  3. The **slot supervisor's admission check** (fix C1, carried over to the Neo4j slot) compares the session
     token with the slot's assignment without relying on the query API having routed correctly, and every
     compiled Cypher text holds the `:Build` match, which the supervisor also checks every 30 s. This is the
     independent barrier that drawing 05 asked for.
- **Point-in-time.** Record tables are append-only; a restatement is a new row with a later `known_at`. A
  build is pinned to one time pair and a recorded cut-off; the selection rule is one statement (rows known and
  received by the cut-off, valid on the as-of date, latest-known per entity). PostgreSQL 18's "no overlapping
  periods" key is used only as a free data check on each slice. The 4.0% / 4.2% example of drawing 03 is an
  automated test.
- **Historical builds (fix E4).** For a build of an earlier time pair the cut-off is the requested known-at
  for sources that record an availability date; sources without one are **left out and reported**. The
  operation `latest_value` is refused unless the session's time pair is "latest". Wall tags, entitlements and
  restrictions in a historical build are today's. Requested (temporary) builds run the structural publish
  tests only, because expected answers exist only for the demo dates.
- **Build manifest (fix E3).** Every build has a manifest: data cut-off, spec version, policy version,
  embedding model, mapping version, and whether every source product is registered synthetic. The build id is
  random; the manifest is what "the id covers data, spec, policy and model" means.
- **Audit.** Only `audit-service` can write; it holds the chain key, the database does not. Every content hash
  is keyed, so a short text cannot be guessed from its hash (fix E1). Each payload is encrypted with a key
  that needs the keys of **every person the payload concerns** - the person who asked and every person whose
  facts appear in the envelopes (the ontology marks which classes describe people). Destroying one person's
  key makes the text unreadable while the chain of hashes stays intact (decisions Q5, Q7). The "all persons
  concerned" rule is our design; it erases more than strictly needed and needs a data-protection review*.

---

## 4. The end-user question flow

Example: a risk analyst in the EU cell asks "Which factor exposures moved most this week in mandate M-EU-001?".

### 4.1 Before the first question

- **Sign-in.** The browser opens `http://localhost:8080`. Django sends it to Keycloak
  (`http://localhost:8082`, standard authorization-code sign-in with PKCE). Django, a confidential client (a
  server holding a secret), swaps the returned code for the person's tokens over the internal network and
  keeps them encrypted in `portal-db`. The browser gets one cookie and a CSRF token (CSRF = a hostile site
  making the browser send requests on the user's behalf). **No token ever reaches the browser.**
- **The cookie.** Browsers share cookies across the ports of one host, so the cookie name carries the cell:
  `ifp_eu_session`, `ifp_us_session`. Cookies are HttpOnly and SameSite=Lax. The `Secure` flag is a setting,
  **off in this demo** because the demo runs on plain HTTP; it is switched on with TLS at the production front
  door. Both portals are the same site for the browser, so the cookie alone does not separate the cells; the
  CSRF token and the browser's same-origin rule do.
- **Access tokens live 5 minutes** (fix D5). A change of entitlement in Keycloak therefore takes effect within
  5 minutes at the latest.
- **Contexts.** Django asks `ask-service`, which asks `session-service`, which reads the entitlement claims in
  the Keycloak-signed token and returns the working contexts this person may hold in this cell. The browser
  shows them in a picker; the last one used is preselected. The person picks the context first; the agent is
  proposed afterwards, and only agents with a live build for that context are proposed.
- **The model route is shown before the question is sent (fix F2).** For the chosen context the Ask screen
  shows "Model: local, inside this cell" or "Model: hosted API", worked out by the gateway's routing rule.

### 4.2 One question, step by step

| # | Hop | Credential used | What happens | Audit event | What the user sees |
|---|---|---|---|---|---|
| 1 | Browser -> `edge` -> `portal-eu` | cookie `ifp_eu_session` + CSRF header | `POST /api/v1/turns` with the question, a context **id**, agent "automatic" (or a named agent) and time "latest" (or a time pair). | - | The question in the thread; "Checking your access" |
| 2 | `portal-eu` -> `ask-service-eu` | the portal's service assertion + the person's Keycloak access token, narrowed by Keycloak's standard token exchange so that only this cell's platform accepts it. **Every** portal call carries it - also the event stream, cancel, follow-up and reopen (fix B1) | Django passes the request on unchanged. It decides nothing. `ask-service` creates the turn: a random id of at least 128 bits, with its owner and context stored. | `question.received`: person, context id, question text (encrypted). If it cannot be written the question is refused. | - |
| 3 | inside `ask-service` (uses `embedding`) | - | **Routing** (owner's answer on routing): proposes one agent from the person's job role, simple rules and a similarity match against each agent's test questions, among agents with a live build for this context. No model call. A named agent skips this. | part of the next event | "Risk agent will answer - change" with a one-line reason |
| 4 | `ask-service` -> `session-service` -> `opa` | service assertion + the person's Keycloak token | The session service checks the Keycloak token (signature, issuer, intended recipient, that the portal obtained it, expiry); reads the claims (job roles, mandates, restricted lists, regions); looks up the named wall scope behind the context id; checks every wall in it is among the person's claims. It then passes the claims and the requested scope to `opa`, which confirms with its own rule that the scope is within the entitlements (fix D3) and that this role may use this agent for this purpose in this region. If yes it issues the **session token** for this one turn: person, agent, ONE wall scope, region, purpose, **one run id, one conversation id and the keyed hash of the question** (fix A4), valid about 10 minutes, accepted only by the query API, the LLM gateway and the slot supervisors (session audience `graph-slot`). | `session.opened` with the policy decision id | "Access confirmed: Mandate M-EU-001". On refusal: a plain reason and who to ask |
| 5 | `ask-service` -> `llm-gateway-eu` | service assertion + session token | **Opens the run at the gateway** (fix A2) with the recorded question and, for a follow-up, history that `ask-service` has rebuilt from stored answers under today's entitlements and restrictions (fix A5). The gateway now holds the transcript of this run. | `run.started` | "Reading the latest view" |
| 6 | `ask-service` -> `agent-risk-m001-eu` | service assertion + session token | Starts the agent on this run with the question and the time pair. The container serves this one wall scope only. | - | - |
| 7 | Browser -> `portal-eu` -> `ask-service` | cookie; upstream the service assertion + the person's token | The browser opens `GET /api/v1/turns/{id}/events` (SSE). `ask-service` checks that the token's person owns the turn and refuses any other reader. Django relays events and keeps nothing. | - | Live status line |
| 8 | `agent-risk-m001-eu` -> `llm-gateway-eu` | session token + the agent's service assertion | The agent asks for the **next step**. It sends no text of its own. The gateway builds the model input itself: the agent's registered instructions (from the files baked into the gateway image), the recorded question, the history and the envelopes received so far. | `model.opened` - written **before** the call; refusal if it cannot be written. `model.closed` after, with the response (encrypted) | - |
| 9 | `llm-gateway-eu` -> model | none (stub, local model) or the vendor API key through `llm-egress-eu` (hosted model) | The gateway asks `opa` and applies the decision-Q6 rule (section 5.3): this session is walled, so only the **local model in this cell** is permitted; if it is not available the call is **refused**, never sent elsewhere. | included in 8 | On refusal: "no model is permitted for this data in this region" |
| 10 | `agent-risk-m001-eu` -> `query-api-eu` | session token + service assertion | The step asks for a tool; the agent calls the matching operation (`POST /v1/risk/factor_exposure_changes`) with typed parameters. Wall scope, region and agent are read **from the token, never from parameters**. | - | "Looking up factor exposures" |
| 11 | `query-api-eu` -> `session-service`, `opa`, `registry-api` | service assertion | Token check (signature, expiry, run id, **session not closed**). Policy check (caller, template, purpose, time pair). The approved template comes from the files baked into the image; the live build for (agent, wall scope, region, time pair) and the restrictions come from the registry. No build, a build staler than the contract allows, an out-of-contract term or no audit: **refused with the reason**, never an empty answer. | `query.opened`, before any data is read | Any refusal appears in the Withheld panel |
| 12 | `query-api-eu` -> supervisor of `neo4j-slot-n-eu` -> Neo4j (loopback) | service assertion + session token to the supervisor | The query API first runs the identity probe on the build's staging schema as **that build's own user** (3.3). The supervisor checks the assertion and that the token's agent, wall-scope id and region equal the slot's assignment, then runs the compiled template of the requested id with the encoded values bound as parameters. The slot holds that one build only, and every text matches its `:Build` node. | - | - |
| 13 | `query-api-eu` -> agent | signed with the query API's key | Removes anything restricted since the build, shapes rows to the contract and returns an **envelope**: the facts, each with source data product, as-of, known-at, quality and freshness; build id, time pair and the build's "synthetic" stamp; contract, mapping and policy versions; the per-view withheld count; the audit record id. | `query.closed` with counts and keyed hashes | "Found 6 facts" (a count only; the facts appear with the answer) |
| 14 | agent -> `llm-gateway-eu`, repeated | as 8 and 9 | The agent hands the signed envelopes back and asks for the next step. The gateway verifies each envelope (signature, this session, this run), adds it to the transcript and calls the model again. Anything that is not a signed envelope of this session is refused. The model writes the answer with numbered citations. | `model.opened` / `model.closed` per round | Status only |
| 15 | `ask-service` -> `llm-gateway-eu` | service assertion + session token | **The answer of record is the final model output as recorded by the gateway** (fix A3). `ask-service` fetches it and the envelopes of the run from the platform side. The agent's own stream carried progress only; nothing the agent wrote reaches the user. `ask-service` checks every signature and session id itself and reconciles: every citation must point at a verified fact. | - | - |
| 16 | `ask-service` -> `audit-service-eu` | service assertion + session token | The order is fixed: file, release, close. `ask-service` files the final answer, question and envelopes (encrypted) in the audit trail and gets the **receipt**. **Only then** is the answer released to the portal stream, and so to the screen. Then `ask-service` closes the session; the query API, the gateway and the supervisors refuse a closed session. If filing fails the answer is not shown and the turn is marked "not recorded". | `answer.delivered` with the answer's keyed hash and its place in the chain; `session.closed` | The answer text with citations; the Evidence panel; green "Evidence verified" or amber "Evidence incomplete" |
| 17 | `portal-eu` -> `portal-db-eu` | portal database password | Django saves the pointer: turn id, receipt id, status, a generated title. No text, no facts. | - | The Receipt tab shows the audit reference |

Every refusal is an audit event with its reason. An "opened" event with no "closed" event is itself a finding
that the audit verify command reports (fix E1). Keycloak's own sign-in log and page views are not in the
chain (section 9).

**Streaming in this build.** Status events are live; the answer text appears once, when it has been filed.
Showing the words as the model writes them ("provisional token streaming") is left for later (section 9).

### 4.3 Where the wall scope comes from

From the person's entitlements, held in Keycloak and delivered as signed claims. The browser may send a
context id; that is a request, not a fact. The session service computes the set of contexts the person may
hold from the claims and refuses any id outside it; `opa` confirms it with a separately written rule. If the
browser sends nothing, the default is derived the same way (the person's last context, else "no wall"). The
scope is then fixed inside the signed session token; neither the browser, Django, the agent nor a query
parameter can widen it. **One conversation has one context and one time pair** (fix A5); changing either
starts a new conversation. Every turn re-checks: if an entitlement ends mid-conversation, the next question is
refused. "Purpose" is one of a short list defined in `policy/` (for example "answer a user question",
"steward review", "system read").

### 4.4 What the user sees on the answer screen

- **Answer**: text with numbered citations. A sentence with no citation is shaded "not backed by a cited
  fact".
- **Sources / Facts**: one row per cited fact - statement, value, source data product and its owner, as-of,
  known-at, quality score, freshness - marked "verified" when the signature checks out. A small node-and-link
  picture of how the cited entities connect, drawn in the browser from those rows.
- **Time pair**, always in words: "True as of 18 Dec 2026, as known on 21 Dec 2026", the build's age against
  what the agent's contract allows, and a **live** label on any latest tick value.
- **Context band**: "Mandate M-EU-001 - EU cell" and the model route, on every screen.
- **Withheld** - a count only, never content (decision Q3, fix B5):
  - one per-view count, computed when the build was made: "N items are outside your view";
  - **no** per-answer count of newly restricted items and no breakdown by type, because for a question about
    one issuer a per-answer count would reveal that the issuer has just been restricted ("tipping off");
  - after ANY restriction added in the cell, every build made before it shows the same standing notice
    ("some derived results are unavailable until the next build");
  - any refusal, with its reason.
  The tipping-off risk and the exact wording are recorded for compliance to confirm (section 11).
- **Receipt**: audit reference, which model answered and where it ran (local in the cell, or hosted),
  templates used, contract, mapping and policy versions.
- **Earlier date (decision D8).** Picking a time pair with no build shows "No view exists for that date -
  build one (takes minutes)"; measured in branch 37: a temporary Trading build for an earlier date went live within
  the 24 s of its turn (the build-on-request check times the Risk builds). Confirming sends a build request through `ask-service` to the query API (policy
  and caps apply); the builder makes a temporary build in a spare slot; the stream reports progress and the
  question is then answered from it. Sources with no availability date are left out and named (fix E4).
  Temporary builds expire (default 24 hours, a setting).

### 4.5 Reopening an old answer, and follow-up questions

Django asks `ask-service`, which obtains a fresh session token for the same context and asks `audit-service`
for the stored answer, presenting the session token; **`audit-service` itself checks owner and wall scope** before
releasing it (fix B2). `ask-service` then hands the stored envelopes to the query API's `restriction_check` - the
query API is the only reader of the restriction list - which names the facts restricted today
(`api/ask-service.md` 5.6, `api/query-api.md` 5.5). If any cited fact has since been
restricted, the text is not shown - only "this answer relied on information that has since been restricted;
ask again". If the person no longer holds the context, the generated title stays in their list and the
content does not open.

A **follow-up** uses the same path to rebuild the earlier turns: `ask-service` collects the stored answers of
this conversation under today's entitlements and restrictions and gives them to the gateway directly when it
opens the run (fix A5). Earlier turns never travel through the agent.

### 4.6 Who holds which credential

| Holder | Holds | Does not hold |
|---|---|---|
| Browser | one session cookie, one CSRF token | any token |
| `portal` | the person's Keycloak tokens (5-minute access tokens), its own service key, its client secret, the `portal-db` password | any session token; any store, slot or model credential; any route to them |
| `ask-service` | the per-turn session token, its service key | any store or model credential |
| an agent container | the per-turn session token of ONE wall scope, its own service key | everything else; any token of another scope |
| `query-api` | read-only credentials of live builds, its signing key | the record tables; the model key |
| a Neo4j slot | one build, loaded into its own Neo4j; that Neo4j's password (in its assignment only); the public keys to check tokens | any other build; any database credential |
| `llm-gateway` | the run transcript; the vendor API key if supplied | any store credential |
| `audit-service` | `audit-db` password, chain key, payload master key | - |

**The honest limit of the portal.** Django holds every signed-in person's Keycloak tokens. A compromised
portal can act as any signed-in person inside that person's entitlements, never more. The short token life,
the two-person rule checked by the session service and the platform-side ownership check on every read keep
it to that.

---

## 5. Agents

### 5.1 Packaging

- **One container per agent and wall scope (fix A1), owned by the agent's team.** All are built from one
  platform-owned image, the **agent runtime** (a small FastAPI service plus the tool-calling loop), with a
  thin team-owned layer on top: the agent's choice of tools from its contract, its answer format and its test
  questions. The agent's instructions are registered content: they are baked into the gateway image, and the
  gateway, not the agent, puts them in front of the model.
- A **tool-calling loop** is the short program at the heart of an agent: ask the gateway for the next step;
  if the step asks for a tool, call it and hand the signed result back; repeat until the gateway reports the
  final answer. No agent framework server is used, and the vendor-hosted agent service is not used: the loop
  must run inside the cell, behind EP3 and EP4, and must work with the local model too.
- **Two plan modes** (a per-route setting; both produce the same events, envelopes and audit records):
  - `model` - the model chooses the tools. Used with the hosted model.
  - `guided` - the runtime picks the best-matching approved templates for the question by similarity and
    simple parameter extraction, runs them, and the model is asked only to write the answer from the signed
    envelopes with citations. This is the default with the local model, which is small. The similarity is
    computed inside the runtime against the contract's test questions; an agent cannot reach the embedding
    service*.
- **Service contract, fixed by the platform** (written in `docs/contracts/`): start a run (run id + question +
  session token, answered by an SSE stream of progress events: status, tool started, tool finished, error,
  done), cancel a run, health. Nothing else, and no storage.
- **One short-lived process per run**, which keeps nothing afterwards.
- **This build: all five** (Research, Risk, Client, Trading, Ops). The goal-driven agent has a reserved place
  and reuses the on-request build path of 4.4; it is not built.

### 5.2 Calling the query API

- Both surfaces are served by the one `query-api` container and call the same function per template: REST
  `POST /v1/<contract>/<operation>`, described by that contract's own OpenAPI 3.1 document; MCP at
  `/mcp/<contract>` (stateless "Streamable HTTP"), the same operations as tools. The compiler writes both
  registrations; a test fails the build if the two lists differ.
- **Research and Ops use MCP; Risk, Client and Trading use REST**, so both surfaces carry real traffic from
  day one. The choice is one setting per agent.
- The session token travels as a bearer token on every request, with the caller's service assertion (header
  `X-IFP-Assertion`). A caller sees only its own contract's document and tool list. The query API publishes
  the small metadata document MCP requires and checks that the token was issued for itself.
- Platform operations every contract may include: `semantic_search`, `series_at`, `latest_value` (labelled
  live; refused unless the session's time pair is "latest"), `request_build`, `catalog_lookup` (filtered by
  the session's wall scope).

### 5.3 Calling the LLM gateway - one gateway, two real routes (decisions D4, Q6)

- **The gateway owns the run transcript (fix A2).** The agent's calls are: "next step" (answered by model
  output or tool requests) and "here are the signed envelopes". The agent never sends free text, instructions
  or earlier turns to the model, so there is nothing unsigned for the gateway to trust.
- **The routing rule (enforced by the gateway with `opa`):**
  1. The session is **walled** (its wall scope contains any mandate or restricted list) or **resident** (its
     build holds rows whose residency is not `GLOBAL`): only the **local model inside this cell**.
  2. Otherwise (no wall, global data): the hosted API is permitted; the local model too.
  3. **Synthetic demo data (fix F1).** The builder stamps a build "synthetic" only if every source data
     product is registered synthetic in the catalog. The gateway reads the stamp **from the signed envelope**,
     not from a setting alone. The hosted route may receive walled or resident data only when the stamp says
     synthetic AND the cell's setting allows it.
  4. No permitted route available: **refused**.
- **Defaults in this build:** the EU cell does not allow case 3, so it enforces case 1 as if the data were
  real. The US cell allows case 3. That shows both behaviours of the owner's answer.
- **Routes and what backs them** (per-cell settings):
  - `local` - setting `LOCAL_ROUTE`: `llama` (default; the `local-llm` container) or `stub` (tests and weak
    machines);
  - `hosted` - **on only when the environment variable `ANTHROPIC_API_KEY` is set**. With no key the hosted
    route answers "not configured" and the rule falls back to the local route where the rule allows it.
- **The stub model (fix F3)** may choose which tool to call. It never invents fact values: its answer text is
  composed only from the envelopes in the request.
- **The model route is shown to the user before the question is sent** (fix F2) and again on the receipt.
- **Hosted route facts** (vendor reference cached 3 November 2026, not a live page*): the vendor's own API can
  pin processing only to `"us"` or `"global"` - there is no EU pin, which is why resident EU data can never
  use it. The model name is a gateway setting, not an agent setting. The gateway keeps history append-only,
  does not force a specific tool (current models reject that; the runtime uses automatic tool choice with
  strict tool schemas), and treats a model refusal as a normal outcome shown to the user. The real hosted code
  path (vendor SDK, errors, refusals, streaming) is tested against the `fake-anthropic` container (fix F4).
- **Local route facts:** llama.cpp server on CPU, model `Qwen/Qwen3-4B-GGUF`, file `Qwen3-4B-Q4_K_M.gguf`
  (2.33 GB, Apache-2.0), through the server's OpenAI-compatible chat endpoint with tool calling (`--jinja`),
  thinking mode off for speed. Measured in branch 37 (`docs/runbook.md` 3.5): well-formed tool calls 1.00 and the
  expected operation 0.88 (model mode, 8 questions); 0.75 of the Risk answers correct (the owner's mark);
  a warm answer about 10 s for the whole turn, the first answer after a start about 58 s. The `guided` plan
  mode exists so that the answer does not depend on tool calling.
- **Embeddings** are not behind the gateway: the `embedding` service is a local in-cell model
  (`BAAI/bge-small-en-v1.5`, 0.12 GB, MIT) reachable only by platform services; nothing leaves the cell and no
  untrusted caller can reach it. "The only way to a model" in drawing 01 therefore means "to a language
  model".
- **Reserved, switched off (decision D9):** a build step "extract relationships from documents" that would
  call the gateway's local route with a build-scoped session. The step, its flag and its output table exist in
  the design; this build ships with the flag off.

### 5.4 What an agent container may and may not reach

Each agent container sits on one network of its own with exactly three other members.

| May reach | May not reach (no shared network) |
|---|---|
| `query-api` (REST and MCP) | the internet |
| `llm-gateway` | any database, any Neo4j slot, `embedding` |
| (is called by) `ask-service` | `session-service`, `opa`, `audit-service`, `registry-api`, `catalog-api`, `oversight-service`, the steward and systems query APIs, Keycloak |
| | the portal, any other agent container (also of the same agent), another cell, Docker itself |

An agent runs as a non-root user with a read-only file system and a memory limit. Its only secret is its own
service key. It writes plain logs that must not contain business content.

**The hostile-agent test (fix A6).** The barrier suite replaces one agent container with a deliberately
hostile image that tries every forbidden move (another scope's data, free text to the model, replayed turns,
a closed session, an answer of its own). Each attempt must be refused or have no effect
(`docs/test-plans/agent-runtime.md`).

---

## 6. Django and React

### 6.1 The Django project (`portal/api/`)

Django with django-ninja, served by Uvicorn (an ASGI server - the kind that keeps many slow connections
open), sign-in through Authlib. No Channels, WebSockets, Redis or Celery. The exact versions are pinned in
the portal's requirements file.

| App | Responsibility |
|---|---|
| `accounts` | Sign-in and sign-out against Keycloak (Authlib); server-side sessions; encrypted token storage, refresh and exchange; a display copy of the person's name and job role |
| `contexts` | Shows the working contexts `ask-service` returns; remembers the last one used |
| `conversations` | The conversation index: owner, context id, agent, a **generated, content-free title** (agent, context, date), turn ids, receipt ids, status |
| `ask` | The question API: start a turn, relay the event stream (fully async), cancel, follow-up, change agent, request a view for an earlier date, reopen an old answer - each a pass-through to `ask-service` carrying the person's token |
| `feedback` | A rating plus a category ("wrong", "stale", "missing source", "I should not see this" - which raises an incident). **No free text** (fix B4); forwarded as events |
| `library` | Pinned answers and suggested questions from the agent's contract (pointers only; a shared link opens only for someone holding the same context - checked by the platform, not by Django) |
| `stewardship` | Back end of the steward area: glossary, data products, contracts, builds and the query console - all through `ask-service` |
| `oversight` | Back end of the compliance area: approving a steward's all-walls session, adding or removing a restriction, looking up an audit reference - passed through `ask-service` to `oversight-service` |
| `platform_client` | The only module allowed to call out: one typed client for `ask-service`; signs the service assertion |

**What Django must NOT do**

1. Hold a credential or a network route for any platform database, a slot, the query API, an agent, the LLM
   gateway, the session service, the audit store or a model. Its only platform address is `ask-service`.
2. Hold a session token. It holds only the person's Keycloak tokens.
3. Decide access. Hiding a button is presentation; the decision is the session service and `opa`, and the
   ownership check on every read is `ask-service`.
4. Treat a wall scope, region or agent from the browser as fact. It passes ids; the platform decides.
5. Store answer text, facts, envelopes, prompts or anything a user types; cache platform responses; or serve
   an old answer from its own data.
6. Call a model, import a model SDK, build prompts or run agent logic.
7. Write audit events, or write business content to logs.
8. Edit contracts, templates, wall scopes or the ontology. Those change through git and the compatibility
   gate.
9. Send any token to the browser. The Django admin site covers only the portal's own tables, in development
   only.

Rules 1 and 2 are enforced by the Compose networks (the portal reaches Keycloak on `<cell>-id-portal`, a
network the session service is not on - fix C5) and by what tokens the portal can obtain; rules 5-7 by the
`wall-tests` suite.

### 6.2 The React application (`portal/web/`)

React + Vite + TypeScript, a plain single-page application. TanStack Query for data, TanStack Table for
tables, React Flow with elkjs for the node-and-link view. Built only inside a Node.js container
(`node:26-alpine`); the built files are copied into the front-door image.

| Screen | Content |
|---|---|
| Sign-in / cell | Sends the user to sign in; the cell (EU or US) is visible at all times |
| Context picker | "Where are you working?" - the person's contexts, each with region and barrier badge |
| Ask | Question box, context band with the **model route**, agent chip ("Automatic", with the reason once chosen, and "change"), time-pair chip, suggested questions from the agent's contract |
| Answer | Answer on the left; Evidence on the right with tabs Facts, Graph, Time, Withheld, Receipt (4.4); feedback controls (rating + category); follow-up box |
| History | The user's own conversations by context, with generated titles; reopening runs a fresh platform check (4.5) |
| Library | Suggested questions and pinned answers |
| Refusal | One plain sentence per case: not entitled; no view for that date (with "build one"); view too stale for this agent; no model permitted for this data; live feed not running; not recorded |
| Steward area | Glossary and ontology browser with FIBO links; data products (contract, quality, freshness, lineage); agent contracts and templates (read-only); live builds, their age and slots; feedback queue; query console (asks for a second person's approval before any all-walls query). Entries behind a wall the session does not hold are shown as opaque ids |
| Oversight area | Approval requests; restrictions (two different people needed, both directions); audit reference look-up |
| Help | "How to read an answer": as-of and known-at, verified, withheld, live, which model answered; that walls and restrictions in a view of an earlier date are today's |

### 6.3 How they talk

- **Style**: JSON over HTTP under `/api/v1/`, same origin as the page (so no cross-origin settings). Every
  changing request carries Django's CSRF header.
- **Progress and answer**: two calls. `POST /api/v1/turns` creates the turn and returns its id;
  `GET /api/v1/turns/{id}/events` is the SSE stream. Event kinds: `status`, `route`, `evidence`, `answer`,
  `citation`, `withheld`, `receipt`, `error`, `done`. Every event has an id; `ask-service` buffers a running
  turn's events, so a dropped connection resumes where it stopped. Errors are explicit events, because an
  exception in mid-stream only cuts the connection. Plain HTTP/1.1 limits a browser to six open connections
  per host*; the application keeps one stream per tab and closes it when the turn is done.
- The answer is produced by the agent run, which `ask-service` watches. Closing the browser does not stop it.
  If `ask-service` restarts mid-turn the turn is marked "interrupted" and the user asks again; a finished
  answer is already in the audit store.
- **Sign-in**: the BFF pattern that the current internet guidance for browser applications recommends for
  sensitive business applications. Session: 8 hours at most, 30 minutes idle (defaults); access tokens 5
  minutes; oversight actions ask for a fresh sign-in, **checked by the session service** (fix D5). The same
  person signs in to the other cell's portal without a second password, but each cell has its own cookie,
  session and data.
- **Typed client**: generated from the portal's OpenAPI document by orval, run from its container image. The
  SSE reader is written by hand.

### 6.4 Where the portal's own OpenAPI document lives

- Generated by django-ninja (OpenAPI 3.1) from the code; served at `/api/openapi.json` to signed-in users; a
  browsable page at `/api/docs` in the `dev` profile only.
- A committed copy at `portal/api-contract/portal.openapi.json`, exported by a developer tool that runs in a
  container. A test fails if the committed copy and the code disagree. orval reads the committed copy.
- It is a different document from the platform's per-contract OpenAPI documents (under `generated/openapi/`,
  served by `query-api`, shown only to their own caller). The portal's describes screens; the platform's
  describe data operations.

---

## 7. Compose design

### 7.1 Files and profiles

```
compose.yaml                       the root file; project name ifp; includes the three files below
deploy/compose/
  global.yaml                      front door, Keycloak, shared jobs, shared networks and volumes
  cell.template.yaml               ONE template for a cell
  cell-eu.yaml                     rendered from the template - committed
  cell-us.yaml                     rendered from the template - committed
deploy/images/                     derived images: python-base, postgres, neo4j-slot (with the supervisor),
                                   opa (with the policy), keycloak (with the realm), edge
deploy/db/                         first-start scripts of ifp/postgres: roles and databases per server
tools/render_compose.py            renders the two cell files (a developer convenience; it also runs in
                                   a container, and a test fails if the rendered files are out of date)
```

- **One project, one command.** `docker compose up --build` from the repository root starts everything. No
  wrapper script is needed to run. Start order comes from `depends_on` inside the one project.
- **Two cells in one project.** One project cannot hold two services of the same name, so the template is
  rendered twice and every service, network and volume of a cell carries the cell's name. The cells are two
  halves of one project, not two projects. Isolation between them stays what it was: no shared cell network,
  data volume or key.
- **No `.env` files.** Cell settings (region, ports, address ranges, model routes, caps, the number of slots)
  are values of `docs/contracts/topology.yaml` (`conventions.cells` and the service entries); the renderer
  writes them into the rendered files. Nothing in the default path reads a `.env` file, and none is
  committed.

| Profile | Adds | Why it is not in the default start |
|---|---|---|
| (none) = **default** | Everything in section 2 with no profile named: both cells, five agents in eight containers per cell, the local model, the tick stream, the steward route, the door for other systems, cross-region totals | - |
| `test` | `fake-anthropic`, the hostile agent, the barrier, contract and browser test runners | large browser image; changes what the stack trusts |
| `dev` | React dev server, live reload, `/api/docs` | development only |
| (no profile `xregion` or `jobs`) | - | cross-region totals are part of the default start; later loads and platform commands (audit check, lists of builds and slots) run with `docker compose run --rm ingest-batch-<cell>` and `docker compose exec <service> python -m app.cli <command>` |
| `obs`, `seal`, `lake`, `goal` | Telemetry; write-once seal store; the Trino comparison; the goal-driven agent | **not built in this build** (section 9) |

### 7.2 Networks as trust boundaries

Every network is internal except `public`, `fetch-egress` and, per cell, `<cell>-egress` and
`<cell>-systems-door`. A service joins only the networks listed. Cell networks carry the cell prefix; `<cell>`
is `eu` or `us`. The names, members and address ranges are those of `docs/contracts/topology.yaml`: 6 global
networks and 33 per cell, 72 in all.

| Network | Members | Boundary it draws |
|---|---|---|
| `public` (global, not internal) | `edge` | the published ports 8080, 8081, 8082 on `127.0.0.1` |
| `<cell>-edge` | `edge`, that cell's `portal` | the browser side reaches the portal and nothing else |
| `id-front`, `id-db` (global) | `edge` + `keycloak`; `keycloak` + `identity-db` | sign-in pages only (the admin console is not forwarded); only Keycloak reaches its database |
| `<cell>-id-portal` | `keycloak`, that cell's `portal` | the portal's token traffic |
| `<cell>-id-session` | `keycloak`, that cell's `session-service` | the session service fetches Keycloak's public keys. Separate from the network above, so **the portal cannot reach the session service** (fix C5) |
| `<cell>-id-systems` | `keycloak`, that cell's `api-door` | a registered system signs in through its own door, never through the door for people |
| `<cell>-portal-db` | `portal`, `portal-migrate`, `portal-db` | the portal's own data |
| `<cell>-front` | `portal`, `ask-service` | **the only platform address the portal can reach** |
| `<cell>-agent-<agent>-<scope>` (eight per cell) | that one agent container, `ask-service`, `query-api`, `llm-gateway` | untrusted agent code; a container cannot reach any other agent container |
| `<cell>-control` | `ask-service`, `session-service`, `opa`, `registry-api`, `catalog-api`, `query-api`, `steward-query`, `systems-query`, `xregion-query`, `oversight-service`, `llm-gateway`, `audit-service`, `projection-builder`, `ingest-batch`, `tick-ingest`, `first-builds` | platform services talking to each other; agents and the portal are not members. It is one flat network: each callee keeps its own list of allowed callers and checks the service assertion against it |
| `<cell>-platform-db` | `platform-db`, `registry-api`, `catalog-api`, `session-service`, `ask-service` | bookkeeping data |
| `<cell>-embed` | `embedding`, `query-api`, `ask-service`, `projection-builder` | the shared embedding model |
| `<cell>-serving` | `query-api`, `systems-query`, `xregion-query`, `projection-builder`, the Neo4j slots | the supervisors' listening side. Membership is not the permission: the supervisor checks every call |
| `<cell>-serving-db` | `serving-db`, `query-api`, `systems-query`, `xregion-query`, `projection-builder` | build tables (the staging copies). No slot is a member: a Neo4j slot reads no database. `tick-ingest` is **not** a member (fix C3) |
| `<cell>-live-db` | `live-db`, `tick-ingest`, `query-api` | latest tick values |
| `<cell>-record` | `record-db`, `projection-builder`, `ingest-batch`, `tick-ingest` | the ingestion side of the record tables - **`query-api`, `systems-query`, `xregion-query` and the slots are not members** |
| `<cell>-record-steward` | `record-db`, the two steward loaders | the loaders read the steward views, on a network of their own, so that the steward route and the ingestion route never share one. A steward instance is not a member: the copy reaches it as a file |
| `<cell>-audit` | `audit-service`, `audit-db` | only the single writer touches audit storage |
| `<cell>-anchor` | `audit-service`, `audit-anchor` | anchor lines from the audit service to the anchor keeper |
| `<cell>-steward` | `steward-query`, the four Neo4j steward instances | the steward route. `query-api` (the agents' instance) is not a member (fix C4) |
| `<cell>-stream` | `kafka`, `tick-replay`, `tick-ingest` | the tick path |
| `<cell>-llm-local` | `llm-gateway`, `local-llm` | the local model answers only the gateway |
| `<cell>-llm-out` | `llm-gateway`, `llm-egress` | the gateway's only way towards the internet |
| `<cell>-egress` (not internal) | `llm-egress` (and `fake-anthropic` in profile `test`) | the only route out for a standing container |
| `fetch-egress` (global, not internal) | `model-fetch` while it runs | the one download of the first start |
| `<cell>-systems` | `session-service`, `systems-query`, `api-door` | other internal systems reach two services and nothing else |
| `<cell>-systems-client` | `sample-system`, `api-door` | a registered system inside Docker reaches the door and nothing else |
| `<cell>-systems-door` (not internal) | `api-door` | the published port 8090 (EU) or 8091 (US) on `127.0.0.1` |
| `<cell>-xr` | `xregion-broker`, that cell's `ask-service`, `session-service`, `query-api` and `xregion-query` | the one path between cells, aggregate-only. `ask-service` is a member because it, and never an agent, hands a cross-region request to the broker; `xregion-query` is the instance that answers the broker |
| `welcome` (global) | `edge`, `welcome` | the welcome job asks the doors whether they are ready |
| `edge-dev` (global) | `edge`, `web-dev` (profile `dev`) | development traffic |

In profile `test`, `wall-tests-<cell>` joins `<cell>-control` and `<cell>-front` as an unregistered caller,
`agent-hostile-<cell>` takes an agent's place on `<cell>-agent-client-m001`, and `e2e` and
`contract-tests-<cell>` share the network of a door.

- **A container on two networks answers on both** unless the program binds one address. That is why the
  slot supervisor, not Neo4j, is the listener on a slot and on a steward instance, and why it checks every
  caller; Neo4j listens on the container's loopback only. A slot or a steward instance is on one network
  only.
- Networks limit who can try; they do not prove who is calling. Every call between services carries the
  caller's **service assertion** in the header `X-IFP-Assertion` (60 seconds, with an intended recipient and a
  one-time id; checked against public keys handed out as read-only files, so no service needs a path to a key
  server), and every call made for a person or system also carries the **session token**
  (`Authorization: Bearer ...`). Keycloak tokens stop at `ask-service`, `session-service` and
  `oversight-service`; in the cross-region slice the broker also relays the token exchanged for the other
  cell to that cell's session service.
- **The exceptions to "no route to the internet":** `edge` and the two `api-door` containers sit on
  non-internal networks because they publish a port; `llm-egress` is on `<cell>-egress` and `model-fetch` on
  `fetch-egress`. What
  limits the doors is their forwarding list; what limits the proxy is its one allowed host.
- Traffic between containers is **not encrypted** in this build. No container mounts the Docker control
  socket.
- Two cells need 72 networks in all. Docker's default address pool allows roughly 31*, so every network
  gets a small explicit address range in the rendered files.
- The network list and the call matrix of section 14 are checked against the rendered Compose files by a test
  (`docs/test-plans/compose-files.md`).

### 7.3 Secrets

There is **no host step**. Nothing has to be created before the one command.

- **Demo passwords** (database users, the Keycloak administrator, the portal's client secret, each registered
  system's client secret, Django's secret key and token-encryption key, the audit chain key and payload master
  key) have built-in defaults written in the Compose files as `${VAR:-default}` and clearly marked DEMO. They
  are fixed, so a later start never disagrees with what a volume already holds. Nothing committed protects
  real data, because there is no real data.
- **Key pairs** (service assertions; the session-token signing key; the query API's envelope-signing key) are
  generated on first start by `keys-init-<cell>` into the cell's keys volume: the private half where only its
  owner mounts it (by sub-path), the public half read-only for verifiers.
- **Per-build database passwords** are made by the builder at publish and written to that slot's assignment
  and to the query API's read-only credentials volume (temporary name, then rename).
- **The hosted model key** is never committed and never needed. If the environment variable
  `ANTHROPIC_API_KEY` is set when the one command is run, it is passed to the two gateways only.
- The two cells share no key: a token signed in one cell fails verification in the other.
- Honest limit: these are demo secrets in plain text. This is hygiene for synthetic data, not a production
  secret store.

### 7.4 Health checks and start-up order

Every standing service has an explicit health check; dependants wait on "healthy" or, after a job, on
"completed successfully". Every one-shot job has a dependant (at the end, `welcome`).

The probes and their timing are fields of `docs/contracts/topology.yaml` (`conventions.healthchecks`,
`healthcheck_timing`); `docs/contracts/topology.md`, section 5.5, explains them. A probe runs in every
standing container for as long as the stack runs, so it must cost next to nothing and it must be able to
fail. No probe starts a Python or a Java program (measured on the skeleton: with a Python one-liner every 10
seconds the idle stack kept several processors busy).

| Health check | Used by | Probe (fix H3) |
|---|---|---|
| `in_house` | every in-house Python service | `bash` built-ins: open `127.0.0.1:8000`, send `GET /healthz`, want ` 200 ` in the first line. `/healthz` says that the process is up; `GET /readyz` (dependencies reachable) is for callers and people, not for Docker |
| `neo4j` | Neo4j slots and steward instances | the same `bash` probe against the supervisor's `GET /readyz`: an idle slot is healthy, a slot whose assignment is not valid is not |
| `keycloak` | Keycloak (`KC_HEALTH_ENABLED=true`) | the same `bash` probe against port 9000, `/health/ready` |
| `tei` | the embedding server | the same `bash` probe against `/health` |
| `kafka` | Kafka | `bash`: one ApiVersions request of the Kafka protocol to port 9092; the answer must carry the same correlation id |
| `postgres` | every database (`ifp/postgres`) | `pg_isready` over TCP |
| `opa` | OPA | `opa eval --fail` with a query in two steps (request, then comparison), so that a dead OPA gives exit code 1; the image has no shell |
| `caddy_edge`, `caddy_door` | the two doors | `wget --spider` on the door's own `/healthz` |
| `llama` | the local model | `curl -fsS` on `/health` |

Timing, the same for all: while a container starts, the check runs every 2 seconds inside a start period of
120 seconds (300 seconds for Keycloak, Kafka, the local model, the embedding server, the Neo4j slots and
the steward instances), until the first success; then every 30 seconds, with a time limit of 5 seconds; 4 failures in a
row mean unhealthy.

**Each service depends only on what it needs to boot (fix H2).** `query-api` already refuses with a reason
when no build is live, so it does not wait for builds. Only `welcome` waits for `first-builds`.

1. **First:** `preflight` and `volumes-init`. Every other service depends on `volumes-init`.
2. **Keys, databases, models:** `keys-init-<cell>`; all database servers healthy (each creates its own roles
   and databases on first start); `model-fetch` (needs the internet once).
3. **Identity:** `identity-db` healthy -> `keycloak` healthy (it imports the committed demo realm before it
   reports ready).
4. **Platform:** `audit-service` first - everything else refuses to work without it. Then `opa`,
   `registry-api`, `catalog-api`, `session-service`, `embedding`, `local-llm`. Each in-house service applies
   its own migrations and writes a `release.loaded` audit event carrying the fingerprint of the policy bundle,
   contracts, mappings and ontology it was built with (fix E2).
5. **Data:** `ref-publish` and `seed-data-<cell>` -> `ingest-batch-<cell>` (EP1) -> `projection-builder`
   healthy -> `first-builds-<cell>` (EP2).
6. **Way in:** `query-api`, `steward-query`, `systems-query`, `llm-gateway`, the agent containers,
   `ask-service`, `oversight-service`, `portal`, `edge`, `api-door` - none of them waits for step 5.
7. **Last:** `welcome` waits for the doors to be healthy and for `first-builds` of both cells to finish, then
   prints the addresses and the demo logins. A failed demo build is printed as failed; the sign-in page is up
   regardless.

All jobs can be run again safely: each checks whether its work is already done. A first start is long (image
builds, model downloads, data generation, sixteen builds); later starts reuse the volumes. Measured in branch 55
(`docs/runbook.md` 3.0, 4.1): cold start 1,146 s to the banner with the images built (246 s of it the model
download, 833 s the sixteen builds into their Neo4j slots), second start 192 s with data, keys, models and builds
kept (every slot resumes its build); branch 37, with Ontop: 518 s and 342 s. The only supported reset is `docker compose down -v`.

### 7.5 One-shot jobs

Ordinary services that exit, with dependants waiting on "completed successfully". Compose's experimental
`jobs:` and its `pre_start` hook are not used.

| Need | Job |
|---|---|
| Check the machine | `preflight` |
| Shared volumes owned by user 10001 | `volumes-init` |
| Key pairs | `keys-init-<cell>` |
| Model files with pinned checksums | `model-fetch` |
| Sign-in realm: demo users for every role, groups per mandate and restricted list, regions, clients for the portal and each registered system | no job: the realm file is committed with fixed demo secrets and imported by Keycloak at start |
| Databases, roles | no job: first-start scripts of `ifp/postgres` |
| Tables | no job: each service migrates its own tables at start; record tables by `ingest-batch-<cell>` |
| Generated files, policy data | no job: committed and baked into images; the compiler runs as a test |
| Seed data | `ref-publish` (global), `seed-data-<cell>` (regional), then the real ingestion path `ingest-batch-<cell>`, so seeding tests EP1 |
| First projection builds | `first-builds-<cell>` through the real builder, so it tests EP2 |
| The printed logins | `welcome` |
| Later loads; audit check | `docker compose run --rm ingest-batch-<cell> ...`, `docker compose exec audit-service-<cell> python -m app.cli verify` |
| Erasure | no command: requested and approved by two people through `oversight-service`, executed by `audit-service` |

### 7.6 Projection builds and slots (how "one live Neo4j per build" works in Compose)

Drawing 07 (accepted 2026-12-25; [decisions.md](decisions.md) 4a) keeps the rule of decision D11 in spirit:
one container per live build, a fixed pool declared up front, the old build live until the switch. The first
build ran that rule with Ontop; branch 54 removed it (the migration, agent by agent, is in
`docs/plan/delivery-plan.md`, phase H).

- Compose cannot start a container on demand unless a service is given control of Docker, which is
  administrator-level power. So the Compose files declare a **fixed pool of 10 generic Neo4j slots per cell**
  (8 standing demo builds + 2 spare), all inside the cap of 10 (`caps.slots_per_cell`). The number is one
  setting of the renderer (`docs/contracts/topology.yaml`).
- **A Neo4j slot** (`neo4j-slot-<nn>-<cell>`, image `ifp/neo4j-slot`) holds one build in its own Neo4j
  Community instance with GDS Community, behind the slot supervisor (`api/neo4j-supervisor.md`). Neo4j
  listens on 127.0.0.1 only; the supervisor is the only listener and runs only compiled templates, by id.
  The slot is on `<cell>-serving` only (it reads no database) and has its own data volume.
- **Publish:** the builder writes the build schema, its manifest and its reader user in `serving-db` and hands
  the tables to the owner role that cannot sign in. It reserves a **free** slot, exports the staging tables
  as the build's reader `r_<hex>`, sorted by id, into the slot's sub-path of `<cell>-slots`, and writes the
  slot's assignment (the build's identity and a Neo4j password made for this build) to a temporary name,
  then renames it. The supervisor loads: import (one thread), start writable on loopback, indexes, FastRP
  written, stop, start again read-only, check `:Build`, ready. About 74 to 85 s at `build_row_cap`
  (measured, branch 40; runbook 3.6); on the running platform with the demo data 88 to 143 s from the
  request to live (branch 55). Then the builder runs the publish tests through the supervisor with a
  build-test session (audience `graph-slot`): the `:Build` node equals the build's identity, the counts per
  label equal the staging counts, no node holds a wall outside the build's scope or another residency,
  writes are refused, the contract's test questions give their expected answers. It deletes the export, sends
  the membership record (the build's entity ids) and only then tells `registry-api` to switch. The old
  build's slot is drained and freed; its tables are kept as the one previous build for rollback (a rollback
  is a full reload), then dropped.
- So **the old build stays live until the new one is switched**, as drawing 02 requires.
- **Steward route:** four Neo4j steward instances per cell, two copies (`steward_ro`: rows behind no wall;
  `steward_allwalls`: every row and the quarantine) each with an active and a standby instance, no GDS
  loaded. Two loader jobs, each holding one database credential, write a fresh copy after every ingest batch
  into the standby's sub-path; the standby loads it and `steward-query` moves new queries to it.
- **The demo data set, per cell** (EU shown; the US cell mirrors it with `M-US-...`, `RL-US-...`):

| Agent | Wall scopes with a standing build | Builds | Agent containers |
|---|---|---|---|
| Research | no wall; no wall + restricted list `RL-EU-01` | 2 | 2 |
| Risk | no wall + mandate `M-EU-001`; no wall + mandate `M-EU-002` | 2 | 2 |
| Client | no wall + `M-EU-001`; no wall + `M-EU-002` | 2 | 2 |
| Trading | no wall + `M-EU-001` | 1 | 1 |
| Ops | no wall | 1 | 1 |
| **Per cell** | | **8 builds = 8 loaded Neo4j slots** | **8** |

- **Totals:** 8 builds per cell; x 2 cells = **16 builds, 16 loaded Neo4j slots and 16 agent containers**.
- **The number of Neo4j containers, stated** (the owner asked for it; [decisions.md](decisions.md), section 4).
  Per cell the Compose files declare **14 containers from the slot image**:
  - 10 pool slots. 8 serve the standing builds; 2 are spare. An idle slot runs its supervisor but no Java.
  - the four steward instances. All are in the default start.

  So the default start runs **12 Neo4j instances per cell, 24 in all**: 8 build slots + 4 steward instances,
  per cell (each `neo4j console` keeps a boot-loader JVM beside the server, so two JVMs per instance).
- **Memory (accepted 2026-12-25; `docs/contracts/topology.md` 7.1):** 2,048 MiB per slot (heap 768 MiB, page
  cache 64 MiB), 1,152 MiB per steward instance (heap 512 MiB); a spare slot keeps its limit, since it is
  loaded on request. The default start: 74,752 MiB (73.0 GiB).
- **Cap:** 10 live builds per cell (the pool): 8 standing + 2 spare for switch-overs and temporary builds for
  earlier dates. A request that finds fewer than two idle slots is refused with "try later" (one idle slot is
  always kept for a standing rebuild or a rollback). The four steward instances are outside the pool and are
  not counted in the cap.
- **Connections:** a slot opens none (it reads no database); the query API instances read the staging schemas
  as each build's user, at most 4 connections per build plus one while they hold the algorithm lock;
  `serving-db` allows 200 connections (fix C2).
- **Platform caps** (settings, fixed from the measurements of the last branch*): rows per build; builds queued
  per person; lifetime of a temporary build; nodes per traversal; the size rule and the time budget of an
  algorithm.
- Ten slots per cell prove the rule. They do not prove a firm with hundreds of mandates (section 9).

### 7.7 Developer loop

Nothing in the default path needs Python, Node.js, Java or make on the host. Helper scripts in `tools/` are
conveniences for developers and each has a container equivalent.

- **Never bind-mount source or data folders in the default path.** Files are built into images; data lives in
  named volumes. Folders shared from Windows are slow and do not deliver file-change events.
- **Unit tests** run inside each service image's `test` build target (section "Tests" of 7.10).
- **Live reload** is profile `dev`: the React dev server in a Node container, and Compose Watch copying saved
  files into running containers. Development overrides lift the read-only file system; the default start
  never does.
- **Files that must come back to the repository** (the rendered cell files, `generated/`, the exported portal
  OpenAPI document, the typed client, lock files) are produced by developer tools that run in a container
  with the repository mounted for that one task. A slow mount is acceptable for a one-shot tool. A test
  fails when a committed generated file is out of date.
- **Line endings:** `.gitattributes` forces LF for everything except binary files. Shell scripts are `sh`,
  not bash-only.
- To work on fewer parts, name services: `docker compose up --build portal-eu ask-service-eu` starts them and
  what they need to boot - not the whole cell, because of fix H2.

### 7.8 How two regional cells are shown

- One project, the cell template rendered twice. Addresses: EU `http://localhost:8080`, US
  `http://localhost:8081`.
- Each cell has its own portal back end, agent containers, access layer, policy service, six databases, Neo4j
  slots and steward instances, embedding service, local model container, model routes, audit trail and keys. No cell network, data
  volume or credential is shared.
- **Shared, by design:** the front door, Keycloak (identity and entitlements only, on separate networks per
  cell), the read-only global reference pack, which each cell ingests through its own EP1 ("replicated" in
  drawing 03), and the model weights on one read-only volume (weights are not resident data - fix H6). With
  the cross-region slice, also the broker.
- **What can be demonstrated:** the same question gives region-specific answers; a US-resident row is rejected
  by the EU database's own constraint; a container in one cell cannot find the other cell's services; one
  cell's token is refused by the other; the EU gateway refuses to send walled data to the hosted model while
  the US cell (synthetic stamp + cell setting) allows it.
- **Cross-region questions (decision Q4), part of the default start.** A person picks a **cross-region
  context**: one working context per cell, each of which they are entitled to. The portal obtains a second
  exchanged token for the other cell; `ask-service` (never the agent) hands it to the broker, over the
  network `<cell>-xr`. Each cell's own
  session service issues its own session; in the other cell the session's purpose allows **aggregate
  templates only** (totals and counts over groups, with a minimum group size set in the contract, plus a
  per-person query budget). The other cell answers through its own query API instance for this purpose,
  `xregion-query-<cell>`, which returns a signed envelope of totals and audits it in its own
  trail. Each cell publishes only its envelope-verification public key to the other. The home gateway accepts
  such an envelope only if it is flagged aggregate and signed by the other cell's key. Individual resident or
  walled records never cross. A total, once returned, is treated as resident in both cells. Designed in
  outline; needs a threat-model review before coding*.
- **What cannot be shown:** separate machines, administrators or legal entities. In production on-premises
  each cell has its own front door and its own hardware.

### 7.9 Memory and disk

Memory is the sum of limits; the use measured in branch 55 is lower (`docs/runbook.md`, sections 3.0 and 3.6).

- **Stated minimum (checked by `preflight`, fix H5):** 73 GB of memory for Docker (the host figure the owner
  accepted on 2026-12-25 for drawing 07), at least 5 processors (so the Neo4j slots and the local model get
  disjoint processor sets) and 30 GB of free disk. Below it `preflight` prints a plain warning.
- **Budget:** the limits of the default start add up to exactly 74,752 MiB (73.0 GiB): 1,408 MiB for the global
  part and 36,672 MiB for each cell (`docs/contracts/topology.md`, sections 7 and 7.1). There is no headroom: a
  new standing container must take its limit from another. Measured before drawing 07, on the idle skeleton,
  the 102 containers of that time used about 9.2 GiB; on the full platform in branch 37: 18,770 MiB at rest
  with the real local model loaded in both cells, at most 19,575 MiB during answers. Branch 55, Neo4j only: 42,706 MiB at rest
  after the cold start (57%), at most 46,003 MiB during the suites; a slot holding a build peaks at 1,816 to
  1,895 MiB of 2,048, an active steward instance at 1,041 of 1,152, an idle spare 48. No container was killed
  for memory or restarted.
- Every service has a memory limit and log rotation (`max-size`, `max-file`) through one shared block.
- The largest parts, per cell: the ten Neo4j slots (2,048 MiB each; heap 768 MiB, page cache 64 MiB; an idle
  slot runs no Java), the four steward instances (1,152 MiB each), the local model (3,584 MiB), the embedding
  server, the builder and the serving database (768 MiB each).
- **Disk** (measured in branch 37): third-party images 5.3 GB, the 42 in-house images 1.7 GB on their shared
  base, the build cache of a no-cache build 1.75 GB, the volumes 5.9 GB after the first start (the model files
  2.6 GB stored once, the two Kafka logs 2.2 GB, the databases 1.0 GB): about 14.6 GB. The earlier estimate
  ("multiply a download size by more than three") did not hold on Docker Desktop's store: `docker system df`
  counts each image once. Compose cannot cap the build cache or a volume; the synthetic generators therefore work to a stated
  row budget, and `preflight` prints the free space it finds.
- **Last task of the build:** done in branch 37 and again in branch 55 (Neo4j only): the clean-state run's image
  sizes, memory use and cold and warm start times are in `docs/runbook.md`, and this section is corrected.

### 7.10 Fixed conventions (so that parallel work fits together)

- **Languages.** In-house services: Python 3.13 (`python:3.13-slim`), FastAPI + Uvicorn, `httpx`, `psycopg` 3,
  `pydantic` 2, `PyJWT` + `cryptography`. Portal: Django + django-ninja + Authlib. Web: React + Vite +
  TypeScript, built in a Node container. Every dependency is pinned to an exact version in a lock or
  requirements file.
- **One shared base image** `ifp/python-base` (from `deploy/images/python-base/`), holding `libs/ifp_common`
  installed as a package. Every in-house service image is `FROM ifp/python-base`.
- **Service folder.** `services/<name>/` with `Dockerfile`, `requirements.txt`, `app/` (package `app`, entry
  `app.main:app`), `tests/` (pytest), `TESTPLAN.md` (a pointer to `docs/test-plans/<name>.md` plus the
  commands), `README.md` (what it does, its API, its settings).
- **Port.** Every in-house HTTP service listens on 8000 inside its container. `GET /healthz` = process up;
  `GET /readyz` = dependencies reachable. No in-house service publishes a host port; only the front doors do.
- **Settings.** Environment variables only, read through `ifp_common.settings`, names in UPPER_SNAKE. Every
  service gets `IFP_CELL` (`eu` or `us`), `IFP_REGION` (`EU` or `US`) and `IFP_SERVICE` (its own name without
  the cell suffix).
- **Calls between services.** Header `X-IFP-Assertion: <60-second signed service assertion>`; calls made for
  a person or system also carry `Authorization: Bearer <session token>`. Both formats and their helpers live
  in `libs/ifp_common` and are specified in `docs/contracts/tokens.md`.
- **Errors.** JSON `{ "error": { "code": "<snake_case>", "message": "<plain sentence>", "audit_ref": "<id or
  null>" } }` with the right HTTP status. A refusal is never an empty success.
- **Logs.** One JSON object per line on standard output: time, service, cell, level, event, ids. NEVER
  business content (no question text, no facts, no prompts).
- **Database ownership.** Each database (or schema, where noted) is written by exactly one service, which
  applies its own numbered migrations. Roles and databases are created by the first-start scripts in
  `deploy/db/`, baked into `ifp/postgres`.
- **Tests (fix H7).** Each service image has a `test` build target: unit tests that need nothing on the host
  but Docker. Cross-service tests live in `tests/` and run against the running stack under profile `test`.
  One test plan per element in `docs/test-plans/`. The merge gate is: unit tests of the changed services + a
  start of the stack.
- **Windows.** Never bind-mount source or data folders in the default path.
- **Images checked to exist on 21 December 2026:** `pgvector/pgvector:1.0.0-pg18`,
  `quay.io/keycloak/keycloak:26.8.4`, `openpolicyagent/opa:1.23.3`, `caddy:2.11`, `node:26-alpine`,
  `python:3.13-slim`, `apache/kafka:4.4.0`, `ghcr.io/ggml-org/llama.cpp:server` (pinned by fingerprint),
  `ghcr.io/huggingface/text-embeddings-inference:cpu-1.10`. Added by drawing 07: `neo4j:5.26.35-community`
  (pinned by fingerprint) with GDS 2.13.16 (by checksum).
- **Model files checked to download without sign-in on 21 December 2026:** `Qwen/Qwen3-4B-GGUF`, file
  `Qwen3-4B-Q4_K_M.gguf` (2.33 GB, Apache-2.0); `BAAI/bge-small-en-v1.5` (0.12 GB, MIT, 384 dimensions).

---

## 8. Repository layout (one repository)

| Folder | What lives there | Owner |
|---|---|---|
| `compose.yaml` | The root Compose file: project `ifp`, includes the three files under `deploy/compose/` | platform |
| `architecture/` | The drawings: 01-05 (the validated proposal, aligned again with the owner's answers on 21 December 2026), 06 (`06-compose-microservices`, the Compose design of the first build) and 07 (`07-neo4j-serving-proposal`, revision 7, how the graph is served). Drawings 04 to 06 are replaced by 07 where they show serving | owner + platform |
| `ontology/` | Lean bespoke ontology and SHACL shapes (Turtle files), one sub-folder per ontology domain (8). Every class carries an explicit link to its FIBO equivalent, or an explicit "no equivalent" marker; the compiler fails without one (decision D5). Invented stand-in taxonomies with the same structure as the licensed ones (decision D6). Glossary | ontology stewards |
| `data-products/<family>/<product>/` | Data contract (ODCS), mapping to ontology terms, wall-tag rule, residency tag, declared inputs (lineage), the "synthetic" registration, synthetic generator | data-domain teams |
| `agents/<agent>/` | Semantic contract, projection spec (including each relation chain and its depth), query templates (Cypher, or algorithm templates), test questions with expected answers, instructions, the thin team layer of the image | each agent team |
| `agents/_runtime/` | The platform-owned agent runtime | platform |
| `systems/<system>/` | Contract and registration of each other internal system that may call the query API (decision D13) | the system's owner; approved by platform and compliance |
| `policy/` | `opa` rules and their tests; named wall scopes; job role -> agent table; purposes; the model routing table | platform; reviewed by compliance |
| `compiler/` | The schema compiler and its tests | platform |
| `generated/` | Compiler output, **committed** so every change is reviewed, and baked into images: the compiled Cypher templates and the graph label map, the builder's export plans, per-contract OpenAPI documents and MCP tool lists, numbered table migrations, data checks, policy data. Never edited by hand; a test fails if regenerating changes anything | generated |
| `services/` | One folder per in-house service: `ask-service`, `session-service`, `query-api`, `registry-api`, `catalog-api`, `llm-gateway`, `audit-service`, `oversight-service`, `projection-builder`, `ingest` (it runs as the container `ingest-batch-<cell>`, from the image `ifp/ingest`), `tick-ingest`, `tick-replay`, `xregion-broker`, and the small jobs. There is no `admin` folder: a platform command is part of the service that owns the task (`app/cli.py`) | platform |
| `libs/ifp_common/` | Shared Python package: settings, logs, errors, token and assertion checks, envelope signing and verification, audit client, the migration helper | platform |
| `portal/api/`, `portal/web/`, `portal/api-contract/` | The Django project; the React application; the portal's committed OpenAPI document | portal team |
| `deploy/` | Compose files, derived images (base, postgres, Neo4j + GDS + supervisor, OPA + policy, Keycloak + realm, front door), database first-start scripts | platform |
| `tests/` | Tests that cross services: barrier tests, the hostile agent, the fake hosted-model server, REST-MCP parity, store-interface conformance, point-in-time, cell isolation, browser tests | platform |
| `tools/` | Developer conveniences, each with a container equivalent: the Compose renderer and others | platform |
| `docs/` | This design, the decisions, contracts, the plan, test plans, the runbook, accepted risks (Neo4j and GDS), "how to read an answer" | all |

A team's work stays inside its own folder; that is what lets teams move independently (the key design
principle of drawing 01).

---

## 9. What is deliberately left out of this build, and what replaces it later

The full list, with the points still open for the owner, is in [left-out.md](left-out.md). This section keeps
the table of the final design, corrected for what is built.

Every store and engine sits behind a named interface ("port") with a shared conformance test suite, as
drawing 04 requires. Growth towards the fuller Option B is one adapter at a time. Be honest about one thing:
for the **table store and the builder** it is a re-implementation rather than an adapter swap, because every
"enforced in the database" guarantee of section 3.3 is PostgreSQL-specific (constraints, triggers, forced
row-level security, one database user per build).

| Left out (where it was drawn) | In this build instead | Later: what is swapped, behind which interface |
|---|---|---|
| Kubernetes, auto-scaling, high availability (04, 05) | Compose, fixed limits, one copy of each service | Kubernetes on-premises (decision D2): same images, same networks as network policies, one cluster per cell. File hand-offs through volumes become Secrets and ConfigMaps |
| Iceberg + Polaris + object storage + Trino (05) | PostgreSQL 18 | **Table-store port** (record and build tables). A `lake` comparison would run the same questions over Trino + Iceberg (decision D12 is a comparison, not a gate; it was planned through Ontop, removed in branch 54). Not built in this build. Any object store must not be MinIO (archived): RustFS or SeaweedFS |
| Spark, GraphFrames (05) | Python builder: SQL for selection, NetworkX / rustworkx in memory | **Build-step port**: Spark when a build no longer fits in memory |
| Airflow, SQLMesh (05) | A build queue in the registry; one-shot Compose jobs | A scheduler when jobs need calendars and retries |
| A new Ontop endpoint started per build (05) | A fixed pool of 10 Neo4j slots per cell (8 live, 2 spare) re-pointed by the builder (drawing 07) | **Slot-manager port**: a Kubernetes operator with narrow rights starts endpoints on demand; the cap becomes a quota |
| TLS sidecar per Ontop; encrypted traffic between services (05) | The slot supervisor's admission check inside the Neo4j slot image (the sidecar's check, without TLS; Neo4j on loopback only), small networks, one database user per build, the build-identity probe, service assertions | Mutual TLS or a service mesh |
| HTTPS at the front door | Plain HTTP on `127.0.0.1`, one port per door; `Secure` cookies off | TLS at the production front door; `Secure` cookies on |
| Qdrant, one collection per build (05) | pgvector table inside each build schema | **Vector-index port**: Qdrant if vector volume or speed demands it |
| Per-agent embedding models | Per-agent chunk text over one shared embedding model | Per-agent models behind the same embedding interface |
| ClickHouse tick store (05) | Partitioned PostgreSQL tables; `live-db` for latest values | **Series-store port**: ClickHouse when real tick rates arrive |
| Flink (05) | A Python consumer on the same Kafka topics and message formats | A Flink job reading the same topics |
| OpenMetadata (05) | Thin `catalog-api` storing the same open formats and filtering by wall; screens in the portal's steward area | **Catalog port**: load the contracts and lineage into OpenMetadata, once its handling of wall-hidden lineage is verified |
| OpenFGA (05) | Entitlements as Keycloak claims, checked by the session service and again by `opa` | OpenFGA, or the firm's entitlement system, if wall membership outgrows token claims |
| Keycloak users kept in the stack | Demo users and groups imported at start | Keycloak connected to the company directory; nothing else changes |
| Keycloak admin events in the audit chain | Not in the chain. A Keycloak administrator can grant any wall: an all-walls role, listed as a risk | Forward every entitlement change into each cell's audit chain |
| vLLM model servers on GPUs (05) | llama.cpp on CPU as the local route; hosted Claude API when a key is supplied; stub | **Model-route setting** of the gateway: in-region GPU model servers |
| LangGraph (05) | A thin loop in the platform agent runtime | The LangGraph library inside an agent, if a team's logic outgrows a loop |
| Write-once audit storage under separate administration (04, 05) | Hash chain + anchor in a named volume. The seal store is not built | **Seal port**: the storage product chosen with the retention decision |
| Audit retention period | Everything is kept | A setting, fixed with compliance before any real data |
| Telemetry (traces, metrics) | Not built. JSON logs with log rotation | An `obs` profile; identifiers, timings and counts only - never business content |
| A secrets manager and key service | Built-in demo defaults; key pairs in volumes; audit keys in a table protected by a master secret | A secrets and key-management product |
| Goal-driven agent (01, 02 G1-G4, 05) | Place reserved; the on-request build path exists for earlier dates | A later slice |
| LLM extraction of relationships at build time (01 band D) | Step designed, flag off (decision D9) | Switch on, through the gateway's local route |
| Provisional token streaming of the answer | Status events live; answer text once it is filed | Streaming with a rule for withdrawing text that was never filed |
| All-walls view through agents | All-walls only on the steward route, for named compliance roles and approved steward sessions | All-walls builds per agent, if compliance asks |
| Break-glass access | None | After the owner decides (section 11) |
| Erasure of personal data from the knowledge graph and old builds (03) | Per-person keys in the audit store only; builds expire by rebuild | A designed erasure process |
| Walled scopes for other internal systems (decision D13) | Registered systems get the "no wall" scope only, with a token bound to their own key | A walled scope with a recorded compliance approval naming the human audience |
| Entity-resolution tooling | Deterministic matching on synthetic identifiers with the dated ISIN / LEI / FIGI crosswalk | A matching tool, with real data |
| Backfilled history without an availability date | Such sources are left out of historical builds and reported | A recorded availability date per source |
| Tokens tied to their holder | Short-lived bearer tokens plus service assertions; one agent container per wall scope | Sender-bound tokens; per-session sandboxes |
| LLM-based routing | Rules plus similarity | A routing call through the gateway |
| User-typed text in the portal (saved questions, own titles, feedback comments) | None: generated titles, rating plus category, pointers | Free text stored in the audit store under per-person encryption |
| Mobile layout, exports, notifications; backups and in-place upgrades; non-additive ontology changes | None; volumes can be rebuilt from seed | Portal backlog; operations design |
| Scale: hundreds of mandates | 10 slots per cell | The slot-manager port above |

**What this build proves:** the rules - walls, residency, point-in-time, audit, contracts, the graph served
per build (traversals and algorithms behind the walls), both API surfaces, the web application, both model routes - on synthetic data, with real enforcement inside
the databases and networks. **What it does not prove:** latency at scale, tick throughput, elastic scaling, a
hardened perimeter, or the speed of the questions on a lake engine (Trino).

---

## 10. How this maps to the drawings

Drawing 06 (`architecture/06-compose-microservices`) is the drawing of the first build's Compose design;
drawing 07 (`architecture/07-neo4j-serving-proposal`, revision 7, accepted 2026-12-25) is the drawing of how the
graph is served today. **Drawings 04 to 06 are replaced by drawing 07 where they show serving** (the Ontop
endpoints, the virtual graph, the steward endpoints). Sections 10.1 and 10.2 are a record of the first build's
comparison: a row that names Ontop describes the first build, which branch 54 changed. Drawings 01-05 are the
proposal that was validated first. They were aligned again with the owner's answers on 21 December 2026.
Sections 10.1 and 10.2 compare this design with drawings 01-05, quoting them as they stood before that
update. A sample of the phrases in 10.1 still stands in the updated drawings*; 10.2 is explained under its
heading.

### 10.1 What stays true

- **01**: every band and its order; "Each agent queries a purpose-built projection, never the full graph"; the access layer is "the only way into the graph and to a model"; agents "hold no store credentials"; the five build steps; "No graph database anywhere"; the record tags; the governance plane.
- **02**: flows A, B, C and D in substance - not step for step: A6 "assemble core graphs" is a naming of table groups, not a step; S3a "deprecation window, old + new published together" is not designed; release events are covered by `release.loaded` (fix E2); "old build stays live until switched"; "out-of-contract terms are refused, never silently empty"; "Queries and model calls are refused if the event cannot be written".
- **03**: the six record tags; all four enforcement points, "all four are platform-owned"; "there is no default to public"; walls removed at build and checked again at query and at the gateway; regional cells with only reference data global; the bitemporal example; the keyed hash chain.
- **04**: D3; the compiler as the single source of generated files; "Every store sits behind a port (a swappable interface) with a shared conformance test suite".
- **05**: the seven steps of "One agent question" and the six of "One projection build"; "One Ontop endpoint per live build"; "runs the generated SQL as this build's own database user"; every item of "Rules added by the review" - the sidecar's admission check is kept, as the supervisor inside the Ontop image, without TLS; the whole panel "What the virtual graph cannot do"; "Stewards get one extra, audited free-form route".

### 10.2 Statements this design contradicts or changes

**This table is a record of what changed.** The phrases below are quoted from drawings 01-05 as they stood
before the update of 21 December 2026. That update removed or corrected many of them, so they are no longer
statements about the drawings in the repository. Not every row was checked again against the updated
drawings*. Some rows about the technology of Option B (drawings 04 and 05) still match those two drawings*,
which keep Option B as it was reviewed.

| Drawing | Phrase as drawn | This design |
|---|---|---|
| 01 | "Specialised agents" band as the only callers; "Goal-driven agent (ad hoc)" | People (through the portal and `ask-service`) and other registered internal systems are callers too. The goal-driven agent is not in the first slice. |
| 01 | "Semantic contract registry" (one box) | `registry-api`, which also holds the directory of builds and slots, the build queue and the restrictions. |
| 01 | "Time-series store" (a separate store) | Tables in the same PostgreSQL engine; still read only through the query API. |
| 01 | "Projection build service (LLM + graph algorithms per projection)" | Graph algorithms only; the LLM step is designed and switched off (D9). |
| 01 | "licensed schemes are loaded at build time" | No licences are held: invented stand-in taxonomies only (D6). |
| 01 | "Every agent session carries agent id, wall scope ..., region and purpose" | It also names the person or system, one run, one conversation and the keyed hash of the question; it is issued per question turn and closed after the answer is filed and released. |
| 01 | "LLM gateway - model endpoint chosen per region" | Chosen per data class as well: walled or resident data only to the local model in the cell (Q6). |
| 01, 02 | "Separate pools that scale independently"; "separate compute pools" | Separate containers with fixed limits; builds queue one at a time. Nothing scales in Compose. |
| 02 | "C1 Session starts - the platform issues a session token ...; then the question or goal" | For a person the question comes first (it picks the agent), then the token. |
| 02 | "C6 ... context pack only" | Made precise: the agent's registered instructions, the recorded question, platform-built history and signed envelopes of this session - assembled by the gateway, which owns the run transcript. The agent sends no text. |
| 02 | "C7 Answer ... stored in the audit trail together with its inputs" | Kept, and it is the **only** stored copy of a conversation. The answer of record is the model output recorded by the gateway, shown only after it is filed. |
| 02 | "A9 Streaming ingest - low latency; writes the time-series store only" | Writes tick history and a latest-value table in its own small database; proves ordering and time rules, not latency. |
| 02 | "G1 No build fits the goal" (goal-driven row) | Deferred with the goal-driven agent; the same on-request path serves questions about earlier dates. |
| 03 | "Today a wall is a mandate; restricted-list walls depend on Q1." | A wall is a mandate or a restricted list (Q1). |
| 03 | "Only agent code and the model itself are treated as untrusted." | Add the browser, the React application, the Django back end (platform-written but holding no data rights) and other internal systems. |
| 03 | "EP3 Query API - The only entry point, for agents and for ontology stewards." | Still the only entry to data; also for people (through an agent) and registered systems. It gains two operations: request a build, and reopen a stored answer under today's rules. Its token part is a second small container, `session-service`. It runs as three instances of one image: for agents, for the steward route and for other systems. |
| 03 | "EP4 ... a model endpoint permitted for the data's region" | Permitted for the data's region **and** barrier status (Q6). |
| 03 | "In a local reference build (Option A in 04) these controls are logical" | Here several are physical: separate servers, networks, database users, constraints. It is still not a hardened perimeter. |
| 03 | "EU cell", "US cell", "APAC cell" | Two cells: EU and US (Q2). |
| 03 | "the latest hash is anchored outside the platform" | Anchored to a named volume owned by a tiny reader: outside the audit database, not outside Docker or the machine. |
| 03 | "Proposed, to confirm with compliance (Q3)"; "Open questions for validation" Q1-Q7 | Answered by the owner; open now are retention, break-glass and the points of section 11. |
| 04 | Option A: "One Python codebase (+ Ontop if D15), embedded stores, runs on a laptop" | Replaced by microservices on Compose. D15 is moot. |
| 04 | Option B: "Kubernetes stack the team operates"; "One Kubernetes cell per jurisdiction*" | Compose now; Kubernetes on-premises later. |
| 04 | Option C: "Cloud-managed (AWS shown)"; "Choose B or C afterwards" | Option C is no longer a target (D2). |
| 04 | "Start with Option A as a semantics-only reference build ... Ontop over DuckDB (D15)"; "Before committing to revised B, run the 2-week timing test (D12)" | The first build is this design, Ontop over PostgreSQL. D12 is a side comparison, not built in this build. |
| 04 | "Apache Iceberg tables + Polaris catalog + Trino on S3-compatible storage"; "Bitemporal node + edge tables in Iceberg stay the record" | PostgreSQL 18. |
| 04, 05 | "lenses (key declarations) ... every declared key is also a data check" | Build tables carry real database keys that Ontop reads itself; lenses only for steward views. The keys are still data checks. |
| 04 | "Spark jobs compute them (GraphFrames ...)"; "Spark + SQLMesh; Airflow, one deployment per trust boundary" | Python builder and one-shot jobs. |
| 04 | "Kafka (Strimzi*) + Flink" | One Kafka node + a Python consumer, in the default start. |
| 04 | "ClickHouse* ticks stay outside the virtual graph (Ontop has no ClickHouse support)" | Ticks are PostgreSQL tables; they stay a separate operation by choice, no longer by necessity. |
| 04 | "Qdrant + embedding models on vLLM* (needs GPUs); one collection and read-only token per live build" | pgvector inside each build schema; one CPU embedding service. |
| 04 | "Keycloak (...) + Open Policy Agent + OpenFGA"; "Trino needs TLS + sign-in switched on" | Keycloak (identity and entitlements) + `session-service` + `opa`; no OpenFGA; no Trino. |
| 04 | "LangGraph + self-hosted models on vLLM* (needs GPUs)" | Thin loop; local model on CPU, hosted Claude API, stub. |
| 04 | "OpenMetadata + OpenLineage" | Thin in-house catalog; the OpenLineage format is kept. |
| 04 | "sealed to write-once storage under separate administration" | Not built in this build (section 9). |
| 04 | D7 "First slice: which two agents? (proposed: Research + Risk)" | All five. |
| 04 | D13 "registered agents only (proposed)" | Also the web application's platform service and other registered internal systems; no external parties. |
| 04 | D16 "(proposed: 3 steps, with a cap on rows per build)" | Depth per chain, set by each team, inside a platform row cap. |
| 04 | "Not yet selected in any option: identity provider ..., entity-resolution tooling, the build-orchestration engine ..., the TLS sidecar" | Keycloak; a deterministic crosswalk; a build queue with one-shot jobs; the sidecar's check as a supervisor inside the Ontop image. |
| 04 | "First demo", "Production effort" and the reviewer scores | None applies to this design; not re-estimated or re-scored. |
| 05 | "Agents (LangGraph), one team each: Research, Risk, Client, Trading, Ops, goal-driven (ad hoc)" | Thin loop; five agents; goal-driven deferred. |
| 05 | "Keycloak - signs in agents and stewards; issues the short-lived session tokens" | Keycloak signs in people and registered systems and carries entitlements. `session-service` issues session tokens. Agents and services prove themselves with their own key. |
| 05 | "Open Policy Agent + OpenFGA" | `opa` alone. |
| 05 | "A TLS sidecar admits only the query API and the build service, and only with a session token that matches this build (untested*)" | Kept without TLS, as a supervisor inside the Ontop image: it admits only a caller with a valid service assertion and a session token whose agent, wall scope and region equal the slot's assignment. Plus one database user per build and the build-identity probe. |
| 05 | "a new Ontop endpoint, started on publish" | A free slot from a fixed pool of 10 per cell is re-pointed. |
| 05 | "Trino serving pool"; "Trino batch pool" | Removed; PostgreSQL runs the SQL. |
| 05 | "Qdrant collection (per build)"; "Tick views (ClickHouse*)"; "ClickHouse* tick store"; "each Qdrant collection and tick view has its own credential" | pgvector and PostgreSQL tick tables; one database user per build covers graph rows, vectors and the tick slice. |
| 05 | "vLLM* model servers (GPU)"; "context packs go only to an in-region model" | Local CPU model in the cell; the hosted API only for data behind no wall or builds stamped synthetic in a cell that allows it. |
| 05 | "Projection build service (EP2) - Spark batch jobs"; "one Iceberg schema per build"; "One table format (Iceberg)" | Python builder; one PostgreSQL schema per build on a separate server; one engine instead of one table format. |
| 05 | "OpenMetadata + OpenLineage"; "Batch ingestion (EP1) - Spark + SQLMesh, Airflow"; "Kafka + Flink" | As in the 04 rows above. |
| 05 | "Object storage (S3-compatible) + Polaris catalog" | None. |
| 05 | "a pair with no build is refused (D8)" | Refused, with an offer to build that view on request. |
| 05 | "withheld counts (disclosed to the agent only if approved, Q3)" | Approved: one count per view is shown, never content, and no per-answer count (fix B5). |
| 05 | "One OpenAPI document per contract, shown only to its agent" | Also one per registered internal system. |
| 05 | "Speed is unproven ... Hence the timing test (D12)"; "Trino joins the interactive path" | No longer apply to the first build. Speed on PostgreSQL is still unmeasured*. |
| 01, 03 | One wall tag per record; derived items "inherit the strictest tags of their inputs" | Wall tags are sets (`walls text[]`); a derived row carries the union of its inputs' walls; EP1 refuses a derived product whose rule is weaker than its declared inputs. |
| 01, 02 | "immutable build; id covers data, spec, policy, model" | The build id is random. A build manifest records the data cut-off, spec version, policy version, embedding model and mapping version; the manifest is what the phrase means. |
| 01 | "the only way into the graph and to a model" | To a **language** model. The embedding model is a local in-cell service outside the gateway, reachable only by platform services. |
| 03 | EP4 "accepts only a session token" | A session token plus the caller's service assertion. |
| 05 | "typed parameters ... never pasted in as text" | Ontop takes SPARQL as text, so values are written into text - through strict typed encoders, with injection attempts as tests. |
| 05 | "Never cached" | Still true for results. Reopening a stored answer is an archive read; the stored-SQL fallback keeps a translation, not results. |
| 05 | "Trino batch pool ... kept apart" from serving | Steward queries share `record-db` with ingestion and builds; a statement time limit on the steward users keeps them from starving the others*. |
| 01-05 | (not drawn) how the system is started | One Compose project, one command, two rendered cells, plain HTTP doors, one agent container per wall scope. Drawn in 06. |

Drawing 06 (`architecture/06-compose-microservices`) is the drawing of this design. The owner asked for the architecture to be updated from the answers; drawing 06 and the update of drawings 01-05 are that update.

### 10.3 Slide content

The seven layers of the reference slide, its six infrastructure promises, the five data-mesh families and the
eight core graphs are traced to services, stores, demo data products and tests in
[../traceability.md](../traceability.md).

---

## 11. Decisions needed from the owner

Only the points not yet asked, the choices made in this design, and the points the reviews added. Each has
our recommended answer; it is assumed throughout. The same list, in plainer words, is in
[left-out.md](left-out.md).

**Not yet asked**

| # | Decision | Recommended answer |
|---|---|---|
| 1 | Audit retention period, and whether write-once storage is required | Keep everything in this build (synthetic data); make retention a setting; fix the period and the storage product with compliance before any real data. |
| 2 | Break-glass access (an emergency way past the walls) | None in this build. The only cross-wall path is the approved, time-limited all-walls session. |
| 3 | Goal-driven agent in a later slice? | Yes, as the next slice; it reuses the on-request build path built for earlier dates. |

**Choices made in this design**

| # | Decision | Recommended answer |
|---|---|---|
| 4 | One working context (one wall scope) and one time pair per conversation, chosen from the list the person's entitlements allow | Yes. It follows from "one session, one wall scope" and from builds existing per wall scope and time pair. |
| 5 | Session tokens issued by an in-house session service; Keycloak signs in and carries entitlements as signed claims | Yes. Keycloak says who and what they hold; the session service says what this one session may see. |
| 6 | Policy by Open Policy Agent alone (no OpenFGA) | Yes, while entitlements fit in token claims. |
| 7 | Answers stored once, in the audit store; the portal keeps only pointers and generated titles; reopening re-checks access and restrictions | Yes. Otherwise erasure and new restrictions would miss the portal's copy. |
| 8 | Demo wall scopes: 8 builds per cell (16 builds in all); a pool of 10 slots per cell (since drawing 07: 10 Neo4j slots, 8 live + 2 spare, and 4 steward instances per cell; the first build had 10 Ontop slots and 2 steward endpoints) | Yes; revisit the cap after the measurements of the last branch. |
| 9 | Model routing default: the EU cell enforces "walled or resident -> local only" as if data were real; the US cell uses the synthetic-demo allowance | Yes; it shows both behaviours of your answer to Q6. |
| 10 | The local model is a small open model on CPU. You set the pass mark: the longest acceptable answer time for a walled question | Decided in branch 37: at least 75% of the Risk test answers correct and at most 30 s for a warm answer (the first answer after a start is reported, not judged); measured figures in `docs/runbook.md`. Plan graphics cards for production on-premises. |
| 11 | All-walls view only on the steward and oversight route, not through agents | Yes for this build. |
| 12 | Withheld: one count per view, computed when the view is built; no per-answer count; a standing notice after any restriction in the cell | Yes, subject to compliance (your answer to Q3 already asks them). The exact wording and the tipping-off risk are theirs to confirm. |
| 13 | Audit text readable only while the keys of every person concerned exist (the asker and people named in the facts). This erases more than one person's data when one key is destroyed | Accept for this build; put the conflict between erasure and record-keeping to a data-protection review together with decision 1. |
| 14 | Other internal systems (decision D13) act as themselves and get the "no wall" scope only. A walled scope for a system would need a recorded compliance approval naming the people who see its output | Yes for this build. This is narrower than "the same wall and audit rules" for walled data: please confirm. |
| 15 | Cross-region questions through a "cross-region context" and an aggregate-only broker, delivered as a later slice | Yes, after a threat-model review. Also to confirm: a total returned from the other cell is treated as resident in both cells. |
| 16 | Keycloak and the front door shared by both cells on the workstation | Yes; in production one directory, one front door per cell. |
| 17 | Thin loop instead of LangGraph; in-house LLM gateway; Python builder instead of Spark; thin in-house catalog instead of OpenMetadata; no Airflow or Flink | Yes to all; each has a named replacement in section 9. |
| 18 | Plain HTTP on `127.0.0.1` with one port per door, demo passwords with built-in defaults, `Secure` cookies off | Yes for the demo: it is what "one command, no manual step" costs. TLS and real secrets belong to production. |
| 19 | One agent container per agent and wall scope (16 agent containers in all), declared up front | Yes. It closes the one real leak the reviews found. |
| 20 | Nothing a user types is stored in the portal: no saved questions, no own titles, no feedback comments | Yes for this build. |

**Added by the reviews, still open**

| # | Point | Assumed in this build |
|---|---|---|
| 21 | Erasure of a person's data from the knowledge graph and from old builds (the second half of Q7) | Not built; only audit text is erasable. |
| 22 | Which data is resident and which is global | Reference data (instruments, issuers, taxonomies, public prices) is global; everything about mandates, clients, holdings, orders and internal research is resident in its cell. |
| 23 | Who may read the quarantine (rows that failed tagging) | It is all-walls data: readable only on the approved steward route. |
| 24 | One shared embedding model with per-agent text, instead of a model per agent | Yes for this build. |
| 25 | Keycloak administrator is in effect an all-walls role, and its changes are not in the audit chain | Accepted as a known gap of this build; closed by forwarding Keycloak admin events later. |
| 26 | Docker Desktop needs a paid subscription for larger organisations (Docker's own terms*) | To confirm that seats are held, or to plan Docker Engine inside WSL instead. |

---

## 12. Risks, most serious first

| # | Risk | Mitigation |
|---|---|---|
| 1 | **A wall leak nobody notices.** A wrong tag at ingestion, a wrong grant, or a mapping error gives an answer that looks verified. A signature proves where a fact came from, not that it is right. | Tags as sets, NOT NULL with checks; the lineage check on derived products; RLS on the builder's own reads; "walls within scope" verified at publish by a different user; one user per build; three identity checks. Barrier tests on every publish: each build user tries every other schema; marker values unique to each wall are searched for in every other build, its vectors and its answers. Every test question has an expected answer computed independently in plain SQL. Generated files are committed and reviewed. |
| 2 | **Agent code is untrusted.** It could try to carry facts between sessions or write its own answer. | One container per agent and wall scope; the gateway owns the transcript; the answer of record comes from the gateway; the session names one run and is closed after the answer is filed and released; the hostile-agent test. Residual: within one wall scope, one person's question could in theory influence a later one through agent code; one process per run limits it. |
| 3 | **The local model decides whether walled questions work at all** (decision Q6), and it is a 4-billion-parameter model on CPU: speed and tool-calling quality were measured in branch 37 (`docs/runbook.md` 3.5): warm answers about 10 s, the owner's marks met. | The `guided` plan mode, in which the model only writes the answer from signed envelopes; the stub for tests and weak machines; the US cell's synthetic-demo allowance; graphics cards for production. |
| 4 | **The token chain is new**: Keycloak token, session token, service assertions, envelope signatures, two signing keys per cell. A mistake is a wall breach. | Formats written once in `docs/contracts/tokens.md` and implemented once in the shared library. Tests for the rules that matter: never two wall scopes in one token; a token for one build refused at another; an unsigned or foreign envelope refused at the gateway; a Keycloak token refused everywhere except the three services that take it; one cell's token refused in the other; a closed session refused. |
| 5 | **Neo4j Community and GDS** (drawing 07; the Ontop risk of the first build ended with branch 54): Community has no roles and its one user is an administrator; GPLv3 and the GDS licence text are open for legal (left-out items 23, 24); every load is an import, FastRP and two JVM starts; the supervisor that re-points a slot is our own. | The supervisor is the only listener and runs compiled templates by id only; Neo4j on loopback, read-only after load, one build per instance; pinned image and checksummed GDS, never pushed; accepted alerts in `docs/accepted-risks/neo4j.md`; the barrier suite and the log test in every gate. |
| 6 | **Compose is not a hardened perimeter.** One machine, one administrator; networks are not authentication; demo secrets are plain text; traffic between containers and to the browser is unencrypted; both cells share a front door and Keycloak. | Say so on every demo. Per-service keys and tokens on every call; non-root, read-only containers; nothing published but the doors, on `127.0.0.1`. Production controls arrive with Kubernetes on-premises. |
| 7 | **The portal holds every signed-in person's tokens.** A compromised portal can act as any signed-in person inside that person's entitlements. | 5-minute access tokens; the two-person rule and the recent sign-in are checked by the session service from two Keycloak tokens, not by Django; ownership of every turn checked by `ask-service`. |
| 8 | **Many moving parts**: 106 standing containers for two cells (129 with the one-shot jobs), a long first start (each first build is also loaded into its Neo4j slot). | One service template and one shared library; each service waits only for what it needs to boot; health checks; a walking skeleton first, then one question end to end, then widening. |
| 9 | **Memory and disk** - measured in branch 55: about 42 GiB in use at rest of the 73 GiB of limits (`docs/runbook.md` 3.0); branch 37 measured about 14.6 GB of disk; Docker's disk does not shrink by itself (the build cache grows with every rebuild). | `preflight` warning; limits and log rotation on every service; a row budget for generated data; one copy of the model weights; measurement in the last branch. |
| 10 | **Entitlements as token claims**: a change in Keycloak takes effect only when the token is refreshed; a person in many mandates carries a large token; a Keycloak administrator can grant any wall, outside the audit chain. | 5-minute access tokens; the session service re-reads claims on every turn; a size test with many groups; the admin console not reachable from the host. |
| 11 | **The audit store is also the conversation store**: if it is down nothing can be asked or reopened; erasure changes what users see; its key table is protected only by one master secret. | The dependency is intended (refuse rather than run unaudited). Per-person keys; the anchor; a verify command that also reports "opened but never closed"; retention and key management settled with decision 1. |
| 12 | **Withheld counts can tip off.** A count that changes when one issuer is restricted reveals the restriction. | One per-view count only; a standing notice after any restriction; wording put to compliance. |
| 13 | **Cross-region broker**: one component with a path to both cells. | Aggregate-only enforced by each cell's own query API, not by the broker; minimum group size and a query budget; threat-model review first. |
| 14 | **Slow answers**: several hops, a model call per round on CPU; traversals and algorithms up to their 20 s budget; builds on request take minutes* (a load into a Neo4j slot is about 74 to 85 s at the row cap). | Report status from the first second; measure each hop; a time budget per template; caps on build requests. |
| 15 | **Version churn and thin maintainers**: FastAPI and the MCP SDK release often; django-ninja leans on one lead maintainer; orval against its OpenAPI 3.1 output is untested*. | Exact version pins and image fingerprints; lock files; thin views, so the OpenAPI document, not the framework, is the contract. |
| 16 | **Windows and browser specifics**: line endings, missing file-change events, slow shared folders, the default limit on networks*, six connections per host on HTTP/1.1*. | `.gitattributes` first; no bind mounts; named volumes; explicit address ranges; one event stream per tab. |
| 17 | **Much of this page was written before anything ran.** Sizes, memory figures and several mechanisms are marked *. | The walking skeleton is the first branch; every branch ends with its tests green; the last branch is a clean-state run that measures and corrects this page. |

---

## 13. Choices and why (the judging table)

Three candidate designs - "lean", "fidelity" (closest to the drawings) and "end-user" (web application
first) - were judged choice by choice. The table is the final design's, with the "Final" column corrected
where the build changed it. "Fix" refers to [reviews.md](reviews.md). Figures about third-party
products in this table (sizes, memory, counts) come from the final design's research, not from our own
measurement: they are marked *. The rows about Ontop (the table engine behind it, how its containers
start, the second barrier at it) are the first build's choices: drawing 07 replaced them by one Neo4j slot per
live build from the same fixed pool, with the supervisor's admission check carried over (section 7.6), and
branch 54 removed Ontop.

| Choice | Lean | Fidelity | End-user | **Final** | Why the others lost |
|---|---|---|---|---|---|
| Table engine behind Ontop | PostgreSQL 18, one server | Iceberg + Polaris + RustFS + Trino | PostgreSQL 18, several servers | **PostgreSQL 18** | Owner's decision. Trino gives Ontop no keys, needs a lens per table and has open speed issues; it stays as the `lake` comparison. |
| Database servers per cell | 2 (data, front) | 3 + lake | 5 by trust zone | **6 by trust zone** (the five of the final design plus a small server for latest tick values, fix C3) | One server keeps every wall behind grants alone. Separate servers let the network keep the portal, the slots and the query API away from the record and audit tables. Same image, so no disk cost. |
| Vector store | pgvector in the build schema | Qdrant, one collection per build | pgvector in the build schema | **pgvector in the build schema** | Qdrant adds a service and a second credential system, and advises against many collections. Vectors should live and die with their build. |
| Tick store | Partitioned PostgreSQL, RLS | ClickHouse | Partitioned PostgreSQL; live values public only | **Partitioned PostgreSQL**; per-build slice; latest values in their own small server under RLS | ClickHouse recommends 32 GB of memory* and has no Ontop connector. Trading is now in the first slice, so walled live values are kept (lean's RLS), not dropped. |
| Identity | Keycloak per cell | One global Keycloak | One global Keycloak | **One global Keycloak** | A copy per cell is not how a firm's directory works and blocks cross-region questions. |
| Where entitlements live | `opa` data file | OpenFGA | Rows in the session service | **Keycloak groups and attributes, as signed claims** | Owner's answer 22: entitlements are loaded into Keycloak and later come from the company directory. The other three each add a second source of truth. |
| Who issues the session token | In-house session service | In-house session service (with a ticket step) | In-house session service, per turn | **In-house session service, per turn** | Unanimous. Keycloak issuing it needs a custom extension and is untested. Per turn, so each question re-checks entitlement. The ticket step is unnecessary once a platform service sits between portal and agent. |
| Policy engine | OPA alone | OPA + OpenFGA | OPA alone | **OPA alone** | OpenFGA needs a database, a migration step and a sync, for relationships that already arrive as claims. |
| Catalog | Tables, no service | Thin service + optional OpenMetadata | Thin `catalog-api` | **Thin `catalog-api`** | OpenMetadata costs 3-4.5 GB of disk and 6 GB of memory* and its hiding of walled lineage is unverified*; tables without a service couple three writers through a database. |
| Messaging | One Kafka node, optional | Kafka + Python processor + ClickHouse | One Kafka node, optional | **One Kafka 4.4 node + plain Python consumer, in the default start** | Flink is heavy for proving ordering; Redpanda is no longer open source; NATS would be thrown away. An idempotent insert makes a stream-processing library unnecessary. |
| Build-job engine | Python job, run by hand | Spark jobs run by a controller | Python builder | **Python builder as a queue worker** | Spark adds a 659 MB image* and 8 GB per run* for synthetic volumes. A worker (not a hand-run job) is needed because the owner wants builds on request for earlier dates. |
| How Ontop containers start | Fixed slots named per agent; brief refusals at switch-over | A controller with control of Docker | Fixed pool of generic slots | **Fixed pool of 10 generic slots per cell; new build goes to a free slot, then switch** | Control of Docker is administrator-level power in one container. Named slots refuse requests during switch-over; a generic pool with spares keeps the old build live. |
| Second barrier at Ontop | Network + user per slot + build-identity row | A build-gate service + one network per build | Network + user per build + identity row | **Supervisor admission check inside the Ontop image + user per build + identity probe** (fixes C1, D1) | The final design chose "user per build + identity check" alone. The reviews showed that check depends on the query API it is meant to guard, so an independent admission check came back - inside the Ontop image, not as a separate gate service or one network per build. |
| How agents are packaged | One container each, shared kit | One container each, fixed service contract, team's choice inside | One container each from a platform runtime; one process per run | **Platform runtime + team layer; fixed contract; one container per agent and wall scope; one process per run** (fix A1) | All agree on the thin loop. One container per agent, as all three proposed, lets untrusted agent code hold two walls at once; one container per wall scope removes that. |
| Query API framework | FastAPI + MCP SDK, registry inside | FastAPI + MCP SDK, separate registry | FastAPI + MCP SDK, separate registry | **FastAPI + official MCP SDK; separate `registry-api`** | Unanimous on the framework. The registry is where team content lands and builds are published; a service gives one write path. |
| REST or MCP for agents | One agent each | MCP first | REST first | **Research and Ops on MCP; Risk, Client, Trading on REST** | Both surfaces must carry real traffic or the parity promise is untested. |
| How Django, React and agents connect | Portal gets the session token and calls the agent | Portal gets a single-use ticket; the agent redeems it | Portal calls a platform conversation service, which gets the token and calls the agent | **Portal -> `ask-service` -> agent** | Lean's portal holds a token the query API would accept. Fidelity's ticket works but leaves routing, receipts and stored answers in the portal. Automatic routing (owner's answer 21) needs a platform service anyway. |
| Where answers are stored | Portal database | Portal database, with receipts | Audit store only | **Audit store only** | A portal copy outlives new restrictions and key-based erasure, and sits outside the trust boundary. |
| Service-to-service proof | Networks + per-service tokens | Keycloak service accounts for agents | Signed service assertions, keys as files | **Service assertions inside a cell; Keycloak only for people and outside systems** | Keycloak on every internal call puts it in every hot path and on every network. |
| LLM gateway and models | In-house; stub; embeddings inside | In-house; hosted first | In-house; stub first | **In-house; owns the run transcript; two real routes (local llama.cpp, hosted Claude API when a key is supplied) + stub; allow-listed way out** | Owner's D4 and Q6 require both routes and a rule between them. LiteLLM was compromised twice in 2026*. |
| Embedding | Inside the gateway | Shared embedding service | Shared embedding service | **Shared embedding service** | Build and search must use the same model; the gateway should do one job. |
| Audit | Chain in the data server | Own server + write-once bucket | Own server; bucket optional | **Own server and network; anchor in a named volume; no bucket in this build** | Audit in the data server shares its administrator path; the bucket's lock is untested and costs disk. |
| Compose projects and profiles | One project per cell, everything twice | Global + cell; a "shell" profile on fixtures | Global + cell; core is the real path | **One project: a global part and two rendered cell parts; the default start is the owner's whole first build, with the local model** | The owner's one-command rule: separate projects need a wrapper script and several commands. A fixtures mode is a second code path that proves nothing about walls. |
| Networks | 8 shared networks | Many, plus one per build | One per agent, per zone | **One per agent container and per zone; portal reaches one address** | A shared agent network lets agents reach each other; per-build networks are not needed when each build has its own database user. |
| How regional cells are shown | Same stack twice, nothing shared | Global + two cells | Global + two cells | **Global + two cells, plus an aggregate-only broker** | Owner's Q4 answer needs a controlled path for totals; "nothing shared" cannot show it. |
| Generated files | Volume | Committed | Volume | **Committed, then baked into images** (fix H1) | A mapping error is a silent wrong answer; review needs a diff. |

---

## 14. Service-to-service call matrix

Everything not listed is blocked: there is no shared network, or the callee refuses the credential.
"Assertion" = the caller's 60-second service assertion (header `X-IFP-Assertion`). "Session token" = the
platform's one-wall-scope token. Names are shown without the cell suffix; every row is inside one cell unless
it says otherwise.

| Caller | May call | On network | With credential | For |
|---|---|---|---|---|
| Browser | `edge` | host loopback, port 8080 (EU), 8081 (US), 8082 (sign-in) | session cookie + CSRF header | pages, `/api/`, sign-in |
| `edge` | `portal` | `<cell>-edge` | passes the cookie through | `/api/` |
| `edge` | `keycloak` | `id-front` | - | the realm's sign-in paths only |
| `edge` | `web-dev` | `edge-dev` | - | pages, in `dev` |
| `portal` | `keycloak` | `<cell>-id-portal` | its client secret | code-for-token swap, refresh, token exchange |
| `portal` | `portal-db` | `portal-db` | database password | its own data |
| `portal` | `ask-service` | `front` | assertion + the person's exchanged Keycloak token, on every call | everything a person does |
| `ask-service` | `session-service` | `control` | assertion + the person's Keycloak token | contexts, session tokens, closing a session, shared-link checks |
| `ask-service` | `llm-gateway` | `control` | assertion + session token | open a run with question and history; fetch the answer of record and its envelopes |
| `ask-service` | each agent container | that container's `agent-...` network | assertion + session token | start, watch, cancel a run |
| `ask-service` | `query-api` | `control` | assertion + session token | reopen answer, request build |
| `ask-service` | `steward-query` | `control` | assertion + session token (steward purpose) | steward console and catalog screens |
| `ask-service` | `oversight-service` | `control` | assertion + the person's Keycloak token, passed through unchanged | approvals, restrictions, audit look-up |
| `ask-service` | `audit-service` | `control` | assertion + session token | question received, answer delivered, receipt |
| `ask-service` | `registry-api` | `control` | assertion + session token | which agents have a live build for this context (filtered by wall scope) |
| `ask-service` | `embedding` | `embed` | - (network membership) | routing similarity |
| `ask-service` | `platform-db` | `platform-db` | database password | turn index |
| `ask-service` | `xregion-broker` | `<cell>-xr` | assertion + the person's Keycloak token exchanged for the other cell | hand over the other cell's part of a cross-region question (decision Q4; added by branch 34) |
| `session-service` | `keycloak` | `<cell>-id-session` | - (public keys) | fetch the keys that verify Keycloak tokens |
| `session-service` | `opa` | `control` | assertion | may this caller hold this scope? is the scope within the entitlements? |
| `session-service` | `audit-service` | `control` | assertion | session opened, session closed, approval given |
| `session-service` | `platform-db` | `platform-db` | database password | sessions, approvals |
| `oversight-service` | `session-service` | `control` | assertion + both people's Keycloak tokens | two-person check, recent sign-in, the approved all-walls session |
| `oversight-service` | `registry-api` | `control` | assertion + approved session | add or remove a restriction |
| `oversight-service` | `audit-service` | `control` | assertion (+ approved session) | every action; approved erasure; audit reference look-up |
| agent container | `query-api` | its own `agent-...` network | session token + assertion | approved operations (REST or MCP) |
| agent container | `llm-gateway` | its own `agent-...` network | session token + assertion | "next step"; hand back signed envelopes |
| `query-api` | `session-service` | `control` | assertion | is this session closed? |
| `query-api` | `opa` | `control` | assertion | decide the request |
| `query-api` | `registry-api` | `control` | assertion | live build, slot, restrictions (deny list), build requests |
| `query-api` | `catalog-api` | `control` | assertion + session token | quality and freshness of the source data products; catalog look-ups, filtered by wall scope |
| `query-api` | `audit-service` | `control` | assertion + session token | query opened and closed; stored answers for reopening (the audit service checks owner and scope itself) |
| `query-api`, `systems-query`, `xregion-query` | supervisor of a Neo4j slot | `serving` | assertion + session token; the supervisor compares it with the slot's assignment | `POST /v1/run`: a compiled template by id, typed parameters, the expanded deny list for traversals and algorithms only |
| `query-api` | `serving-db` | `serving-db` | the build's own database user | identity probe, vector search, series, the deny expansion and the algorithm lock |
| `query-api`, `systems-query`, `xregion-query` | `registry-api` | `control` | assertion | also the restricted-membership route (yes or no per build) |
| `query-api` | `live-db` | `live` | a read-only user under RLS | latest values |
| `query-api` | `embedding` | `embed` | - (network membership) | embed the search text |
| `steward-query` | `session-service`, `opa`, `registry-api`, `catalog-api`, `audit-service` | `control` | as `query-api` | as `query-api`, for the steward route |
| `steward-query` | supervisor of a Neo4j steward instance, `a` or `b` of each copy | `steward` | assertion + session token; for the all-walls copy also the approval claim and its expiry | free-form read-only Cypher, guards 1 to 4; the result rule applied in `steward-query` |
| `systems-query` | as `query-api`, without the agent networks, the live values, the embedding server and the cross-region network | `control`, `systems`, `serving`, `serving-db` | as `query-api` | operations of a registered system's contract, "no wall" scope |
| `xregion-query` | `session-service`, `opa`, `registry-api`, `audit-service`; a Neo4j slot; `serving-db` | `control`, `serving`, `serving-db` | as `query-api` | aggregate templates for the cross-region broker, and nothing else |
| `steward-loader-ro`, `steward-loader-allwalls` (jobs) | `record-db` | `record-steward` | `steward_ro` or `steward_allwalls`, one each | read the steward views; write a copy into their own volume (a file hand-off to the steward instances) |
| Neo4j slot, Neo4j steward instance | nothing | - | - | a Neo4j container calls no service: its supervisor only answers |
| `llm-gateway` | `session-service` | `control` | assertion | is this session closed? |
| `llm-gateway` | `opa` | `control` | assertion | which model may this data go to? |
| `llm-gateway` | `audit-service` | `control` | assertion + session token | model call opened (before forwarding) and closed |
| `llm-gateway` | `local-llm` | `llm-local` | - (network membership) | local model |
| `llm-gateway` | `llm-egress` -> hosted API | `llm-out`, then `<cell>-egress` | vendor API key, only if one was supplied | hosted model, one allowed host |
| `projection-builder` | `record-db` | `record` | `builder_reader` under RLS | select in-scope rows |
| `projection-builder` | `serving-db` | `serving-db` | builder user; a separate verifier user | write, hand over, create the build user; verify "walls within scope" |
| `projection-builder` | supervisor of a Neo4j slot | `serving` | assertion; + a build-scoped session token for the tests | status route; publish tests through platform templates (counts, walls, residency, `:Build`, writes refused) |
| `projection-builder` | `embedding` | `embed` | - (network membership) | embed chunks |
| `projection-builder` | `registry-api`, `opa`, `catalog-api`, `audit-service` | `control` | assertion | claim requests, publish, lineage and the synthetic flag, build events |
| `first-builds` | `registry-api` | `control` | assertion | queue the demo builds; read their state |
| `ingest-batch` | `record-db` | `record` | a migration role (tables only); `ingest_writer` (INSERT only) | create record tables; append tagged rows |
| `ingest-batch` | `catalog-api`, `audit-service` | `control` | assertion | lineage, quality, declared inputs, run events |
| `tick-replay` | `kafka` | `stream` | - | publish ticks |
| `tick-ingest` | `kafka`; `record-db`; `live-db` | `stream`; `record`; `live` | -; `tick_writer`; `tick_writer` | consume, append history, update latest values |
| `tick-ingest` | `audit-service` | `control` | assertion | one event per window |
| `registry-api`, `catalog-api` | `platform-db` | `platform-db` | database password each | their own database |
| every in-house service | `audit-service` | `control` | assertion | `release.loaded` at start. `opa` itself calls nothing: the **calling** service records the policy decision id in its own audit event |
| `audit-service` | `audit-db` | `audit` | `audit_writer` | append |
| `keycloak` | `identity-db` | `id-db` | database password | its own data |
| other internal system (host) | `api-door` | host loopback, port 8090 (EU) or 8091 (US) | - | reach the three groups of paths the door forwards: Keycloak's token path, the system-session path, the query paths |
| other internal system | `keycloak` through `api-door` (the realm's token path only), then `session-service` through `api-door` | `id-systems`, then `systems` | its Keycloak client credentials -> Keycloak token; then its own service assertion | obtain a session token for the "no wall" scope, bound to its own key |
| other internal system | `systems-query` through `api-door` | `systems` | session token + its own service assertion | the operations of its own contract |
| `sample-system` | `api-door` | `systems-client` | as an other internal system | two sample operations |
| `xregion-broker` | each cell's `session-service`, then that cell's `xregion-query` | `<cell>-xr` | assertion + the person's token exchanged for that cell; then that cell's session token | an aggregate-only session; aggregate-only operations |
| `query-api` | `xregion-broker` | `<cell>-xr` | assertion; the session token to ask for a total | one total from the other cell; the other cell's public envelope key |
| `audit-service` | `audit-anchor` | `anchor` | assertion | hand over each anchor line |
| `model-fetch` (job) | model download hosts | `fetch-egress` | - | model files with pinned checksums |
| `welcome` (job) | `edge` | `welcome` | none | asks the three doors whether they are ready, then prints |

**Blocked by construction, each with a test in `wall-tests`:**

- browser -> anything but the doors;
- portal -> anything but Keycloak, its database and `ask-service` (in particular not `session-service`);
- agent container -> anything but `query-api` and `llm-gateway`; agent container -> agent container;
- `query-api`, `systems-query` or a Neo4j slot -> `record-db`;
- `tick-ingest` -> `serving-db` or a Neo4j slot;
- Neo4j (drawing 07): a Neo4j slot -> `serving-db`, `record-db` or any other service (it is on
  `<cell>-serving` only and calls nothing); a steward instance -> `record-db`; any caller -> Neo4j's port 7687
  (it listens on 127.0.0.1 inside the container); `query-api` (the agents' instance) or an agent -> a steward
  instance;
- a caller with no matching session -> Neo4j through the slot supervisor. The supervisor is the only barrier
  in front of Bolt: Community has no roles, its one user is an administrator, and administration commands go to
  the `system` database, which is never read-only. So a slot runs only compiled templates by id; a body with
  Cypher text is refused;
- on a steward instance, `SHOW`, `TERMINATE`, `CALL` (every procedure, `dbms.*` included), `USE` and every
  administration command: refused by guard 1, the parser's closed clause list, which is the ONLY barrier
  against them (EXPLAIN reports `r` for `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS` and `SHOW SETTINGS`,
  and a READ session runs them and `dbms.*`; measured, branch 40, NSF-01 and NSF-02). One hostile test per
  command in every gate;
- the expanded deny list -> anywhere but the supervisor's memory during one call: never logged (query log
  and parameter logging off), never stored; a log test inside each slot proves it;
- anything but `audit-service` -> `audit-db`;
- any standing container except the doors, `llm-egress` and (while it runs) `model-fetch` -> the internet;
- the Keycloak admin console from the host;
- one cell -> the other cell.

**Stated limit** (accepted by the owner, branch 35; `left-out.md`, section 5): the containers with a route out
of Docker (`edge`, `api-door-<cell>`, `llm-egress-<cell>` and, while it runs, `model-fetch`) can open the other
doors' **published** ports by container address (`edge` 8080 to 8082, `api-door-eu` 8090, `api-door-us` 8091), so
`api-door-eu` and `llm-egress-eu` reach the US systems door and the reverse: Docker accepts traffic from another
bridge network to a published port, and the 127.0.0.1 binding limits only the host side. Nothing on an internal
network gets through, unpublished ports stay closed, and every door authenticates its callers with its own
cell's credentials before anything is shown. Closing it needs host firewall rules outside Docker, against the
"machine with only Docker" goal. The same holds for Docker Desktop's `host.docker.internal`, a tunnel to the
host's own loopback that reaches the five door ports from any container with a route out. `wall-tests` exempts
exactly these pairs and prints each as "ok (stated limit, design 14)"; everything else is still judged.
