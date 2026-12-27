# The owner's decisions

These are the decisions of the project owner, given on 21 December 2026, one question at a time.
They are **authoritative**: where a design, a drawing or a research note says something else, these win.

Order of authority for anyone building or reviewing:

1. this page (the owner's decisions and hand-over rules);
2. the build brief, folded into [design.md](design.md) (what we build, conventions, review fixes);
3. the rest of [design.md](design.md).

**Two kinds of reference are used in this project. Do not mix them up.**

- "Decision D3", "decision Q6" - an owner's decision, listed on this page.
- "Fix A1", "fix D2" - a correction adopted after the two design reviews, listed in [reviews.md](reviews.md).
  A fix is always written with the word "fix".

Terms used below, each defined once:

- **Wall**: an information barrier. Data behind a wall may be seen only by people entitled to that wall.
- **Cell**: everything one jurisdiction (legal region) needs, kept apart from the other regions.
- **Ontop**: an open-source translator. It turns a graph question (written in the query language SPARQL) into
  ordinary SQL for a relational database.
- **Projection build** ("build"): a frozen copy of the rows one agent may see, for one wall scope, one region
  and one point in time.
- **LLM gateway**: the one service through which a language model (LLM) can be called.

## 1. Standing decisions (made before 21 December 2026)

| Ref | Decision |
|---|---|
| D1 | Delivery shape: microservices run with Docker Compose. End users ask questions in a web application built with Django (back end) and React (front end). |
| D3 | No property graph and no graph database. The graph is **virtual**: ordinary tables read in ontology terms through a translator (Ontop, SPARQL to SQL). Nothing is loaded into a graph database or a triple store. **Replaced on 2026-12-25** (section 4a: Neo4j replaces Ontop; not built yet). |
| - | The query API publishes OpenAPI endpoints, one per approved query template, with the same operations offered as MCP tools (MCP is the standard way to offer tools to an AI agent). |

## 2. Answers given on 21 December 2026

| Ref | Question | The owner's answer |
|---|---|---|
| D2 | Where must it eventually run in production? | On-premises / self-hosted, open-source components. A public-cloud target (the former "Option C") is no longer a target. |
| D4 | Which language model in the first build? | Both, switchable by configuration: the hosted Claude API and a local open-source model, behind the LLM gateway. |
| new (replaces D12 as a gate) | Which database holds the tables Ontop translates to? | PostgreSQL first: graph tables, vectors and tick data. Iceberg + Trino is an optional later add-on to compare speed. D12 is a comparison, not a gate. |
| D7 | Which agents in the first working slice? | All five: Research, Risk, Client, Trading and Ops. The goal-driven agent was not selected for the first slice. |
| D13 | Who may call the query endpoints besides the web application and the agents? | Also other internal systems (dashboards, notebooks, other applications), each registered, under the same wall and audit rules. No external parties. |
| D5 | How to start the ontology? | A lean bespoke model with an explicit link from each class to its FIBO equivalent from day one. (FIBO is the public Financial Industry Business Ontology.) |
| D6 | Which taxonomy licences are held? | None / not sure. The repository holds only invented stand-in taxonomies with the same structure. |
| Q1 | What is a wall? | A client mandate or a restricted list (for example inside information held by a research or deal team). |
| Q2 | Which regional cells in the first build? | Two cells, EU and US, simulated side by side on one workstation (separate databases and networks). |
| D10 | How is a projection build stored? | Copied tables: allowed rows are copied into the build's own tables, then locked. |
| D11 | When does Ontop translate? | Live: one running Ontop container per live build, translating each question as it arrives. Kept in spirit on 2026-12-25 (section 4a). |
| D8 | How many builds are kept running? | Latest only, per agent x wall scope x region. A question about an earlier date triggers a temporary build on request. |
| D16 | How deep are precomputed relation chains? | Per chain, set by each agent team in its projection spec, within a platform cap on rows per build. |
| D9 | LLM extraction of relationships at build time? | Not in the first build. Designed, place reserved, switched off. |
| D14 | Ontop dependency risk? | Accept. Pin the exact version, keep Ontop on an internal network with no outside access, document known alerts as accepted, keep "translate at build time" as a fallback. |
| Q3 (part 1) | Tell the user something was withheld by a wall? | Show a count only, never the content (compliance to confirm). |
| Q3 (part 2) | Who may see across all walls? | Named compliance roles; a steward only when a named second person approves each session; every use audited and time-limited. |
| Q4 | Cross-region questions? | Combine per-cell totals; individual resident or walled records never cross. |
| Q5 + Q7 | Audit text and erasure? | Full prompt and answer text kept, encrypted with a key per data subject; destroying the key erases the text while the chain stays intact. |
| Q6 | Which data may go to which model? | Resident or walled data goes only to the local model inside its cell. Public and synthetic-demo data may go to the hosted API. The gateway refuses anything else. |
| new | How does an end user's question reach an agent? | Automatic routing from the question and the user's role, shown to the user, who can override it. |
| new | End-user sign-in and entitlements? | Keycloak (an open-source sign-in server) as a container in the stack, with demo users and entitlements (role, mandates, restricted lists, region) loaded at start-up; connectable to a company directory later. |

## 3. Delivery and hand-over rules (also from the owner, 21 December 2026)

1. **One command.** Someone else may run everything. `docker compose up --build` from the repository root must
   fetch, build and start every component needed for a working system.
   - No other tool on the host (no Node.js, Python or Java).
   - No manual step (no certificate to import, no file to create, no key to supply).
   - No second command.
2. **No key needed.** The default start needs no API key. The stub model and the local model work out of the
   box. The hosted Claude path switches on only when a key is supplied.
3. **Set-up as containers.** All set-up runs as one-shot containers (database migrations, sign-in realm import,
   seed data, first projection builds, model download). Demo secrets have safe built-in defaults.
4. **Printed logins.** The demo usernames and passwords, and the address to open, are printed in the console
   when the stack is ready.
5. **Everything declared.** Every container the system needs is declared in the Compose files. Nothing may need
   the Docker control socket to start further containers. The per-build Ontop containers for the demo data set
   are declared up front.
6. **Git.** One branch per feature, a commit per feature, each branch merged into `main`, branches and `main`
   pushed to the remote. The author identity is the one configured in the repository's local git settings.
   Never commit assistant tooling files, API keys or `.env` files.
7. **Tests.** Every element of the stack gets its own test plan and test code. A branch is merged only when its
   tests pass.
8. **Models.** Build without an API key (the hosted path is tested against a fake server). A small openly
   licensed local model may be downloaded (2-5 GB) so that the local path runs for real.

## 4. Consequences to respect

- D15 (Ontop over an embedded store in the former "Option A") is moot: there is no embedded-store option any more.
- D12 (a two-week timing test on Trino) no longer blocks anything.
- Live Ontop per build (D11) x five agents x wall scopes x two cells means many Ontop containers (this holds
  until branch 54, when Ontop is removed; section 4a and the Neo4j consequence below). The design
  must state the number for the demo data set and cap it. It does (see [design.md](design.md), section 7.6):
  - Per cell, 12 containers are declared from the Ontop image: a pool of 10 slots (8 serve the standing
    builds, 2 are spare) plus 2 steward endpoints over the record tables.
  - 8 build slots + 2 steward endpoints = 10 running Ontop translators per cell, 20 in all. An idle slot
    runs no Java.
  - The cap is the pool: 10 live builds per cell.
  - Memory: 1 GB limit each, so about 10 GB of limits per cell for running translators* (* = an estimate,
    not yet measured).
- One Neo4j instance per live build (D11 kept in spirit, section 4a) means as many Neo4j containers, stated
  in the same way ([design.md](design.md), section 7.6; `docs/contracts/topology.md` sections 7.1 and 9):
  - Per cell, from branch 54: 10 Neo4j slots (8 serve the standing builds, 2 are spare) plus 4 steward
    instances (2 copies of the record, `steward_ro` and `steward_allwalls`, each active and standby; no GDS).
    An idle slot runs no Java.
  - During the migration (branches 44 to 53): 2 extra Neo4j spare slots per cell outside the cap, and during
    one agent's switch a second slot for each of its live builds; the Ontop pool shrinks as each agent
    switches. At most 14 slot containers per cell, at a switch's gate.
  - The cap stays the pool: 10 live builds per cell.
  - Memory (accepted by the owner 2026-12-25, measured in branch 40): 2,048 MiB per slot, 1,152 MiB per
    steward instance; the ceiling of the default start 74,752 MiB (73.0 GiB) after branch 54; 81 GiB of
    memory for Docker during the migration (the sum of limits at branch 53's gate), 73 GiB after it.

## 4a. Decisions of 25 December 2026: Neo4j replaces the virtual graph

New requirement: traversal of unknown depth and graph algorithms at question time (paths and reach,
communities, similarity; no centrality), within the 30 s mark. The owner accepted drawing
[07](../../architecture/07-neo4j-serving-proposal.png) (revision 7) after two independent reviews. Not built.

| # | Decision |
|---|---|
| D3 (replaced) | A standing graph database replaces Ontop entirely: Neo4j Community + Graph Data Science Community (GPLv3), one instance per live build. The record stays relational. |
| D11 (kept in spirit) | One container per live build: a slot supervisor in front of one Neo4j instance listening on 127.0.0.1 only. The supervisor stays in the query path (the third, independent barrier): admission checks unchanged, every query matches the build's `:Build` node. |
| D14 (replaced) | Pinned Neo4j and GDS versions from the GDS compatibility matrix, known alerts accepted, no fall-back. |
| Queries | Agents call approved operations only. Teams write parameterised Cypher; the compiler parses it against a closed allow-list, injects the `:Build` match and the deny filter, and writes every projection and algorithm call. |
| Stewards | Free-form read-only Cypher on two steward copies of the record (data stewards filtered, all-walls behind the two-person approval), each copy an active and a standby instance; no GDS there; guards fail closed. |
| Restrictions | The builder never reads restrictions. Build-time embeddings are withheld on builds holding a restricted entity while it is restricted; query-time results filter their input. A per-build membership record is kept as long as the audit trail. Slots receive the expanded deny list per query, parameter logging off. |
| Caps (final) | 12 facts per envelope, 3,000 characters per turn, 20 s for traversals and algorithms only (look-ups keep today's timeouts), a node cap per template, 1 algorithm per cell at a time, at most 4 operations per guided run; one source, `policy/caps.yaml`. |
| Data | Decimals stored as scaled integers. Similarity by shared neighbours and by FastRP embeddings (marked model-derived). The staging schema in serving-db stays. |
| Similarity | Similarity (jaccard, cosine): size-rule count then stream, no projection (owner, 25 Dec 2026). |
| Memory and migration | Measure one instance, then raise the ceiling. Migrate one agent at a time; two extra Neo4j spare slots per cell during the migration. |
| Licence | GPLv3 accepted while both cells are one legal entity (open point 23 in [left-out.md](left-out.md)). |

## 4b. Decisions of 27 December 2026: the open points of branch 55

The owner answered, one by one, the points left after the release v1.4.0 (milestone N2), including the
choices taken while the owner was away during branch 55.

| # | Decision |
|---|---|
| Rows of a template question | The builder cuts a question's rows to the template's limit (`result.limit`) before judging them (BLD-40). This replaces Fork D choice 3 (rows not cut). |
| Steward notifications | The steward driver opens with Neo4j's server notifications off. |
| LLM-20, LLM-24 | The hosted check expects `refused no_approved_query` for a run that looked nothing up (branch 39's rule). |
| Untested cases | The 22 cases of left-out item 20, CMP-56 (the compiler's steward export), the tightened slot resume (the marker only after the publish tests; a write refused on resume), parity expected answers computed in SQL, and a stack script for the standby steward reload: one branch, 56 (`docs/plan/delivery-plan.md`). |
| Start time | Accepted as measured (first builds 833 s, cold start 1,146 s); the presenter starts the platform 20 minutes before a demo (`docs/runbook.md` 3.0). |
| Tag v1.4.0 | Not rewritten; `docs/runbook.md` 3.0 says which suites ran on the clean install. |
| ARK-02 and its twins | Proven at L2 by the parity suite. |
| `mapping_version`, `source_sha256` | Confirmed as built in branch 54: `mapping_version` quotes the graph part; `source_sha256` hashes the `.cypher` (an empty file for an algorithm) and the `.yaml`; `cypher_source_sha256` stays. |
| Both engines; the reader of the rewrites | Recorded as left out (items 26 and 27). |
| Preflight wording | Kept as in branch 55: every advice line names `docs/runbook.md`, section 5. |
| Definition of done, item 13 | Only builds that can answer questions need a Neo4j slot. |
| `tools/test_inventory.py` | A "left out" line does not credit a folder's numbered tests to that case. |
| CPS-15 | "Depends on `volumes-init`" holds directly or through a service it waits for. |
| Languages of the portal | English and French: every word of the portal and Keycloak's sign-in page; an EN/FR switch, the browser's language at the first visit, the choice kept in the browser; the agents keep answering in English. Built as branch 56a, before 56. |
| Query plans (drawing 08) | Option C: when no approved query fits, the local model writes a query plan in the words of its contract; the platform checks it, compiles it in the slot supervisor (no Cypher in any request) and labels the answer "Built for this question, not a reviewed query". Approved queries stay first; three candidates ranked by embedding are offered with the plan; at most `caps.query_plan_steps` (3) fallback steps. The rule "approved queries only" of drawing 03 becomes "approved queries, or checked plans clearly labelled". Asked by the owner on 2026-12-27; branch 56b. |

## 5. Not yet asked

These points were never put to the owner. The design assumes an answer for each and says so
([left-out.md](left-out.md), "Points still open for the owner").

- The audit retention period.
- Break-glass access (an emergency way past the walls).
- Whether the goal-driven agent is part of a later slice.
