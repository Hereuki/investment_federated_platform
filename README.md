# investment_federated_platform
A unified investment knowledge graph feeds for purpose built context and information retrieval to each specialise agent

## What this is

- A platform that answers investment questions from one knowledge graph, through a web portal.
- The record of facts stays in PostgreSQL. Each live view of the graph (a build) is loaded into its own
  Neo4j Community instance (with Graph Data Science), which answers only compiled, approved Cypher
  templates: look-ups, bounded traversals and graph algorithms.
- Each team has its own agent (Research, Risk, Client, Trading, Ops), and each agent sees only the
  facts its team may see. The walls are enforced inside the databases and the networks, not by
  the agents.
- Two regions (cells), EU and US, run side by side and share no network.
- Every answer shows its evidence: the facts it used (as tables), a graph of them, the dates it is
  true for, what was withheld, and a receipt that can be checked against the audit trail.
- Answers are written by a small local model (Qwen3-4B, on the processor) or by a built-in stand-in.
  A hosted model (Claude) is used only if you give it a key, and only for data behind no wall.
- Everything runs on one machine with one command. The demo data is invented and generated at
  start from fixed seeds: nothing to download or import but the two models.

**Status.** The first build of `docs/plan/delivery-plan.md` is complete for the EU cell (releases
`v1.0.0`, proven by a clean run, and `v1.1.0`, the redesigned portal). The US cell runs the same
services; the build was checked in depth for the EU cell. Cross-region questions are left out
(see "Known limits"). Phase H (`v1.3.0` and after) moved the serving of the graph to Neo4j: one
Neo4j slot per live build (10 per cell, 8 live and 2 spare) and four Neo4j steward instances per cell.

## Start

You need Docker (with Compose) and git. No other tool, no account, no API key, no file to create.

```
git clone <this repository>
cd investment_federated_platform
docker compose up --build
```

The first start builds 35 images, generates the demo data, downloads two models (2.6 GB) from the
internet, and builds the sixteen standing views (eight per cell). Then the job `welcome` prints the
banner: the addresses, the model routes, how the views ended, and the demo logins. Nothing logs
after it.

```
==========================================================================================
 Investment federated platform - DEMO. Synthetic data only. These are demo logins.
==========================================================================================
 Open:   EU portal   http://localhost:8080
         US portal   http://localhost:8081
         Sign-in     http://localhost:8082   (you are sent there automatically)
 Other internal systems:  EU http://localhost:8090   US http://localhost:8091

 Model routes:  local model: ready
                hosted model: not configured (set ANTHROPIC_API_KEY)

 Views built:   EU 8 of 8 live    US 8 of 8 live

 USER             PASSWORD              ROLE                CELLS   WORKING CONTEXTS
 rita.research    demo-rita.research    research-analyst    EU      Public (EU);
 ...
```

To see it again: `docker compose logs welcome`. Then open http://localhost:8080 and sign in as
`rob.risk` with the password `demo-rob.risk` (all users: "Demo users" below).

A later start downloads nothing and needs no internet.

### Model routes

Set these in the environment of the start command. Every later `docker compose` command against a
running platform needs the same settings, or Compose recreates the services they change.

| Setting | Default | Effect |
|---|---|---|
| `IFP_LOCAL_ROUTE` | `llama` | `llama`: the local model writes the answers. `stub`: a fixed answer writer, for machines with less memory and for the test suites |
| `ANTHROPIC_API_KEY` | empty | Empty: the hosted route says "not configured" and is never used. Set: the hosted Claude route may answer data behind no wall; walled and resident data stay on the local model |

```
docker compose up --build                          # the real local model, no key
IFP_LOCAL_ROUTE=stub docker compose up --build     # the stand-in model
```

## Addresses

Only these five ports are open, and only on this machine (`127.0.0.1`).

| Address | What |
|---|---|
| http://localhost:8080 | EU portal |
| http://localhost:8081 | US portal |
| http://localhost:8082 | Sign-in (Keycloak, realm `ifp`, with the platform's own theme). The portals send you there. |
| http://localhost:8090 | Door for other internal systems, EU (a registered system's REST and MCP calls) |
| http://localhost:8091 | Door for other internal systems, US |

## The portal

- **Ask**: pick a working context and an agent (or "Automatic"), type a question or choose a
  suggested one. "Latest" asks about today's view; "Choose dates" asks about an earlier date, and
  if no view exists for it, "Build one" builds one in a few minutes (three a day per person).
- **The answer**: the text with numbered citations, then five tabs: Facts, Graph, Time, Withheld,
  Receipt. Rate it, pin it, or ask a follow-up.
- **History** and **Library**: your past conversations and pinned answers; reopen any of them.
- **Steward** and **Oversight** areas, for the data steward and the compliance officers: the state
  of the data products, all-walls sessions and restrictions, each approved by a second person.
- Light and dark mode; a menu for narrow screens.

## Demo users

The welcome text prints 16 users with their passwords. **These are demo credentials.** The
people are invented. Every password is `demo-` plus the user name (for example `rob.risk` /
`demo-rob.risk`). The data is synthetic. Do not put real data into this system.

Sign in at the portal of the user's cell: EU http://localhost:8080, US http://localhost:8081.
A user sees only the working contexts their walls allow, and in each context only the agents
their role may use. In the Ask screen, "Automatic" sends the question to the first agent of the
role (the first one listed below).

### Users by agent

Each cell runs eight agents: one per agent type and working context.

| Agent | What it answers | EU users (working context) | US users (working context) |
|---|---|---|---|
| Research | Issuers with their peers, suppliers, officers, ESG scores and deal events | `rita.research` (Public, Restricted list RL-EU-01); `ravi.research`, `rob.risk`, `tom.trader`, `gina.global` (Public) | `uma.research` (Public, Restricted list RL-US-01); `ulf.risk`, `tess.trader`, `gina.global` (Public) |
| Risk | Holdings, factor exposures, benchmarks and macro links of a mandate | `rob.risk` (Mandate M-EU-001, M-EU-002); `gina.global` (M-EU-001) | `ulf.risk` (Mandate M-US-001, M-US-002); `gina.global` (M-US-001) |
| Client | The client, contact, objective, restrictions and regulation of a mandate | `clara.client` (Mandate M-EU-001); `chen.client` (M-EU-002) | `una.client` (Mandate M-US-001) |
| Trading | Positions of a mandate, instruments, venues, closing prices and live prices | `tom.trader` (Mandate M-EU-001) | `tess.trader` (Mandate M-US-001) |
| Ops | Funds, their domiciles, regulations and holdings, and the state of data products | `olga.ops`, `stella.steward`, `carl.compliance`, `cora.compliance` (Public) | the same four (Public) |

### Users one by one

| User | Role | Cells | Agents | Working contexts | Also |
|---|---|---|---|---|---|
| `rita.research` | research analyst | EU | Research | Public (EU), Restricted list RL-EU-01 | |
| `ravi.research` | research analyst | EU | Research | Public (EU) | Compare with Rita: no restricted list |
| `rob.risk` | risk analyst | EU | Risk, Research | Mandate M-EU-001, Mandate M-EU-002, Public (EU) (Research only) | |
| `clara.client` | client manager | EU | Client | Mandate M-EU-001 | |
| `chen.client` | client manager | EU | Client | Mandate M-EU-002 | Compare with Clara: the other mandate |
| `tom.trader` | trader | EU | Trading, Research | Mandate M-EU-001, Public (EU) (Research only) | Live prices |
| `uma.research` | research analyst | US | Research | Public (US), Restricted list RL-US-01 | |
| `ulf.risk` | risk analyst | US | Risk, Research | Mandate M-US-001, Mandate M-US-002, Public (US) (Research only) | |
| `una.client` | client manager | US | Client | Mandate M-US-001 | |
| `tess.trader` | trader | US | Trading, Research | Mandate M-US-001, Public (US) (Research only) | |
| `gina.global` | risk analyst | EU, US | Risk, Research | Mandate M-EU-001, Public (EU), Mandate M-US-001, Public (US) | One user in both cells |
| `olga.ops` | ops analyst | EU, US | Ops | Public (EU), Public (US) | |
| `stella.steward` | data steward | EU, US | Ops | Public (EU), Public (US) | Steward area: data products; asks for an all-walls session, which Carl or Cora approves |
| `carl.compliance` | compliance officer | EU, US | Ops | Public (EU), Public (US) | Steward and oversight areas: approves Stella's requests, asks for restrictions that Cora approves |
| `cora.compliance` | compliance officer | EU, US | Ops | Public (EU), Public (US) | As Carl; approves Carl's requests. Nobody may approve their own request |
| `nina.none` | none | - | - | - | Can sign in, then sees "You have no working context" |

A user signing in at the other cell's portal, where they have no region, sees "You have no
working context in this cell". The source of these users is `deploy/keycloak/demo-users.yaml`;
`docs/contracts/demo-world.md`, section 4, gives the rules behind them.

Keycloak's administrator console is not reachable from this machine's browser. The other passwords
and secrets of the demo have built-in default values in the Compose files
(`docs/contracts/tokens.md`, section 7). No real secret is in this repository.

## The machine you need

Measured on 2026-12-24 on Windows 11 with Docker Desktop (12 processors, about 63 GB for Docker),
Docker Engine 29.10.2, Compose v5.8.1, before the graph moved to Neo4j. Details in `docs/runbook.md`,
section 3; the Neo4j default start is measured again in branch 55.

| | Measured |
|---|---|
| Memory | The containers' limits add up to 73.0 GiB since phase H (48 GiB when measured). In use when measured: about 18.8 GB at rest with the local model loaded, at most 19.6 GB while answering. With `IFP_LOCAL_ROUTE=stub` the two models (about 6 GB) stay idle; below about 24 GB for Docker, use it |
| Disk | About 14.6 GB in all: 5.3 GB of base images, 1.7 GB of the platform's images, 1.75 GB of build cache, 5.9 GB of volumes (2.7 GB of them the models). Give Docker at least 30 GB free |
| From nothing on a new machine | About 13.6 minutes: base images 96 s, build 201 s, first start 518 s (of which the model download 282 s; depends on the internet line) |
| A later start | 342 s with the local model, 261 s with the stub |
| Answers with the local model | The first answer after a start about a minute (the model reads its instructions); then about 10 s (9.1 s mean, 10.2 s slowest over ten) |
| Internet | First start only: the base images and 2.6 GB of models |

The start prints a warning when Docker has less than 73 GB of memory, fewer than 5 processors or
30 GB of free disk, and goes on. Not measured: macOS, Linux without Docker Desktop, a machine without swap.

Docker Desktop: companies above a certain size need a paid Docker subscription to use it. Check
Docker's current terms. Docker Engine on Linux has no such condition.

## Stop and reset

| Want | Command |
|---|---|
| Stop, keep the data, keys, views and models | Ctrl+C, then `docker compose down` |
| Stop and delete everything, the models too | `docker compose down -v` |

After `down -v` the next start is a first start again. To start one stopped container again, use
`docker start <container>` (`docker compose start <service>` does not work with this project).
`docs/runbook.md`, section 5, lists what to do when something goes wrong.

## Tests

Everything runs in containers, from the folder of this file.

| What | Command |
|---|---|
| Unit tests of one image | `docker build -f <folder>/Dockerfile --target test .` (the Python images also take `--build-context ifp/python-base=docker-image://ifp/python-base`, after the first start has built that image) |
| The Compose files against the topology | `docker build -f tools/render.Dockerfile --target test .` |
| The welcome check, first after a start (keep the browser closed until it ends) | `sh services/welcome/checks/stack_check.sh` |
| The browser suite through the real front door | `IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e` |
| The barrier suite (walls, networks, a hostile agent) | `IFP_LOCAL_ROUTE=stub sh tests/wall/check.sh --hostile` |
| The contract suites of the systems door | `IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm contract-tests-eu` (and `-us`) |
| The audit trail of a cell | `docker compose exec audit-service-eu python -m app.cli verify` |

Each element has its own checks on the running platform under `<folder>/checks/`. The order they
ran in at the last clean run, with results and times, is in `docs/runbook.md`, section 4. Each
folder with a Dockerfile has a `README.md` and a `TESTPLAN.md`; `docs/test-plans/README.md` says
how the levels fit together.

## Where things are

| Folder | Holds |
|---|---|
| `compose.yaml`, `deploy/compose/` | The one Compose project `ifp`. The files under `deploy/compose/` are generated from `docs/contracts/topology.yaml`; do not edit them. |
| `deploy/images/`, `deploy/db/`, `deploy/keycloak/` | Images of the third-party parts, database start scripts, the demo people and the Keycloak realm. |
| `ontology/` | The words of the platform: classes, relations, values and their rules. |
| `data-products/` | The data sets each team publishes, with their contracts and the generators of the demo data. |
| `policy/` | Walls, roles and their agents, purposes, model routing, caps, and the policy engine's rules. |
| `compiler/` | Derives every file under `generated/` from the ontology, the contracts and the policy. |
| `generated/` | What the compiler writes: the compiled Cypher templates, the graph label map, OpenAPI and MCP files, the policy bundle. |
| `services/` | The in-house services: ask, query API, sessions, audit, projection builder, model gateway, ingest, oversight and more. |
| `agents/` | The agent runtime and the five agents. |
| `portal/` | The portal: its API (`portal/api`) and web application (`portal/web`, React with Mantine). |
| `systems/` | The registered internal systems (one sample). |
| `libs/ifp_common/` | The shared Python package of the in-house services. |
| `tools/` | Developer tools: the renderer of the Compose files and the realm, the model pin tool, the test inventory. |
| `tests/` | Tests that do not belong to one element: browser, barrier, contract, local model, fakes. |
| `docs/`, `architecture/` | Contracts, design, plan, runbook, test plans, drawings. |

## Known limits

The full list is `docs/design/left-out.md`. In short:

- **It proves the rules, not the scale**: walls, residency, point-in-time reads, the audit trail,
  contracts and both model routes, on synthetic data and one machine. Not speed at scale, a
  hardened perimeter or separate machines per cell.
- **Cross-region questions are left out** (one question across both cells); every turn stays in
  one cell.
- **Demo settings**: plain HTTP, built-in demo passwords, one administrator.
- **The local model is small** (4B, on the processor): about 75% of the Risk test questions fully
  correct, and it does not always say what it cannot answer.
- Not built: backups and upgrades, telemetry, a hosted test runner, erasure from the knowledge
  graph, break-glass access.
- The fixed network ranges `10.77.x`, `10.78.x` and `10.79.x` must be free in Docker.
- Points still open for the owner: `docs/design/left-out.md`, section 6.

## Licence

MIT. See `LICENSE`.

The two models that the first start downloads are not part of this repository and have their
own licences (Apache-2.0 and MIT). See `THIRD-PARTY-MODELS.md`. The web application's packages
and their licences are listed in `portal/web/README.md`.
