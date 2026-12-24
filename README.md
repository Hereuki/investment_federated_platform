# investment_federated_platform
A unified investment knowledge graph feeds for purpose built context and information retrieval to each specialise agent

## What this is

- A platform that answers investment questions from one knowledge graph.
- The graph is virtual: the facts stay in PostgreSQL and Ontop turns each question into SQL.
- Each team has its own agent, and each agent sees only the facts its team may see.
- Two regions (cells), EU and US, run side by side and share no network.
- Everything runs on one machine with one command, on invented demo data.

**This branch is the skeleton.** Every container of the design starts, sits on its own
networks and reports healthy. The databases, Kafka, Keycloak, the policy engine, the two
model servers and the two front doors run for real. **The in-house services are stubs**:
each answers its two health paths and says "not built yet" (HTTP 501) to everything else.
The web page is a placeholder. You can sign in at Keycloak, but no question is answered yet.

## Start

You need Docker and nothing else. No other tool, no account, no API key, no file to create.

```
docker compose up --build
```

Run it in the folder of this file. The first start builds 37 images and downloads two
models (2.6 GB) from the internet. Wait for the welcome text. It shows the addresses and the
demo logins. After it the screen stays almost still: a few lines follow while the two model
servers finish loading, and later lines come only when the system is used.

```
==========================================================================================
 Investment federated platform - DEMO. Synthetic data only. These are demo logins.
==========================================================================================
 Open:   EU portal   http://localhost:8080
         US portal   http://localhost:8081
         Sign-in     http://localhost:8082   (you are sent there automatically)
 Other internal systems:  EU http://localhost:8090   US http://localhost:8091
 ...
 USER             PASSWORD              ROLE                CELLS   WORKING CONTEXTS
 rita.research    demo-rita.research    research-analyst    EU      Public (EU);
 ...
```

To see it again: `docker compose logs welcome`.

In the skeleton the welcome text also says `local model: not ready` and
`0 of 8 live (failed: ...)`. That is the true state: the services that would use the model
and build the views are stubs.

A later start downloads nothing and needs no internet.

## Addresses

Only these five ports are open, and only on this machine (`127.0.0.1`).

| Address | What |
|---|---|
| http://localhost:8080 | EU portal (a placeholder page in the skeleton) |
| http://localhost:8081 | US portal (a placeholder page in the skeleton) |
| http://localhost:8082 | Sign-in (Keycloak, realm `ifp`). Only the sign-in pages are served here; `/` answers 404. See "Try a sign-in" below. |
| http://localhost:8090 | Door for other internal systems, EU. `/healthz` answers `ok`. |
| http://localhost:8091 | Door for other internal systems, US. `/healthz` answers `ok`. |

### Try a sign-in

The real portal will send you to the sign-in page. The skeleton's portal cannot do that yet.
To see the sign-in page now, open this address (one line):

```
http://localhost:8082/realms/ifp/protocol/openid-connect/auth?client_id=ifp-portal-eu&redirect_uri=http%3A%2F%2Flocalhost%3A8080%2Fapi%2Fv1%2Fauth%2Fcallback&response_type=code&scope=openid&code_challenge=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM&code_challenge_method=S256
```

Sign in as `rita.research` with the password `demo-rita.research`. Keycloak accepts it and
sends the browser back to the portal, which answers "not built yet" (501): the portal's side
of the sign-in is a stub. A wrong password is refused. This was tried with a command-line
HTTP client, not with a browser*.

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

Keycloak has no administrator account. The other passwords and secrets of the demo have
built-in default values in the Compose files (`docs/contracts/tokens.md`, section 7).
No real secret is in this repository.

## The machine you need

| | Minimum | Measured on the build machine |
|---|---|---|
| Memory for Docker | 32 GB | The memory limits of all containers add up to exactly 48 GiB (49,152 MiB). The idle skeleton used 12.0 GB in the first measurement and 9.1 to 9.4 GiB in the later ones (the sum over the 102 containers that `docker stats` shows). The real services will use more*. |
| Free disk for Docker | 30 GB | About 5.5 GB of images (shared layers counted once) and 3.6 GB of volumes, of which 2.6 GB are the models. The build cache comes on top*. |
| Processors | not stated | 12 were there. The idle skeleton now keeps 0.2 to 1.4 of them busy (17 samples, mean about 0.7; other work ran on the machine at the same time). Before the health checks were changed it kept 1.6 to 10.5 busy (7 samples, mean 6.6): about 80 containers each started a small Python every 10 seconds. The checks are now one line of shell every 30 seconds (`deploy/README.md`, section 6.1). |
| Internet | first start only | 2.6 GB of models, and the base images if they are not on the machine yet. |

The start prints a warning when Docker has less than 32 GB of memory or 30 GB of free disk,
and goes on.

Measured on Windows 11 with Docker Desktop (Linux containers, 12 processors,
62 GB for Docker, swap on), Docker Engine 29.10.2, Compose v5.8.1:

| What | Time |
|---|---|
| Building all 37 images with no build cache (base images already on the machine) | 1 minute 11 seconds |
| First start, from the command to the end of the welcome text (images built, models downloaded) | 7 minutes 26 seconds in one run, 14 minutes 52 seconds in another |
| Of that, the model download | 6 minutes 16 seconds and 13 minutes 9 seconds; this depends on the internet line |
| Second start, from the command to the end of the welcome text | 2 minutes 17 seconds |
| Second start with `docker compose up --build -d`, until the command returns (the welcome job is started then) | 2 minutes 43 seconds with the first health checks, nothing else running on the machine. With the present ones 3 minutes 4 seconds, and 5 minutes 1 second in a run that also made every container anew; other work ran on the machine during both. A comparison under equal conditions was not made* |
| `docker compose stop` | 46 seconds; every container had ended before its grace period of 30 seconds was over (no exit code 137) |
| `docker compose down` | 55 seconds in one run, 73 seconds in another; 28 seconds after a `stop` |

Not measured*: a machine with exactly 32 GB, a machine without swap, macOS, Linux without
Docker Desktop, the download of the base images.

Docker Desktop: companies above a certain size need a paid Docker subscription to use it.
At the time of writing the limit was 250 employees or 10 million US dollars of yearly
revenue. Check Docker's current terms. Docker Engine on Linux has no such condition.

## Stop and reset

| Want | Command |
|---|---|
| Stop, keep the data and the models | Ctrl+C, then `docker compose down` |
| Stop and delete all data, keys and models | `docker compose down -v` |

After `down -v` the next start is a first start again.

## Tests

Everything runs in containers. Commands run in the folder of this file.

| What | Command |
|---|---|
| Checks of the running skeleton: all healthy, open ports, barriers between networks, front door, a demo sign-in | `sh tests/skeleton/check.sh` (or the plain docker commands in `tests/README.md`) |
| Compose files against the topology and the hand-over rules | `docker build -f tools/render.Dockerfile --target test .` |
| Unit tests of one image | `docker build -f <folder>/Dockerfile --target test .` |
| The real embedding server on the fetched model files | `sh tests/embedding/check.sh` (or the Compose command in `tests/README.md`) |
| The model download against the real model site, alone (downloads 2.6 GB again) | `sh services/model-fetch/checks/real.sh` |
| Sign-in against a real Keycloak behind the real front door, alone | see `deploy/images/keycloak/README.md` |

`tests/README.md` says more. Each folder with a Dockerfile has a `README.md` and a
`TESTPLAN.md`.

## Where things are

| Folder | Holds |
|---|---|
| `compose.yaml`, `deploy/compose/` | The one Compose project `ifp`. The files under `deploy/compose/` are generated from `docs/contracts/topology.yaml`; do not edit them. |
| `deploy/images/`, `deploy/db/`, `deploy/keycloak/` | Images of the third-party parts, database start scripts, the demo people and the Keycloak realm. |
| `services/`, `agents/`, `portal/` | The in-house services, the agents, the portal (API and web pages). Stubs in this branch. |
| `libs/ifp_common/` | The shared Python package of the in-house services. |
| `generated/` | Files a later branch generates from the model (policy bundle, Ontop files). Placeholders now. |
| `tools/` | Developer tools: the renderer of the Compose files, of the realm, and the model pin tool. |
| `tests/` | Tests that do not belong to one service. |
| `docs/`, `architecture/` | Contracts, design, plan, test plans, drawings. `deploy/README.md` says how the Compose files and images are built. |

## Known limits of the skeleton

- No question is answered. Every in-house path but the health paths answers 501.
- On `docker compose stop` the in-house containers end with exit code 143, not 0. They stop
  cleanly and in time; the code comes from the way the web server hands the signal back. The
  fix belongs to the shared package (`docs/contracts/CHANGES-AFTER-REVIEW.md`, section 4.5).
- `kafka-<cell>` has a writable root file system; every other standing container has a
  read-only one (`deploy/README.md`, section 6.2).
- A first start with new volumes was not repeated after the containers were hardened*. The
  databases, Kafka and Keycloak were tried with new volumes one by one, the whole stack with
  kept volumes.
- The fixed network ranges `10.77.x`, `10.78.x` and `10.79.x` must be free in Docker.

\* Not measured.

## Licence

MIT. See `LICENSE`.

The two models that the first start downloads are not part of this repository and have their
own licences (Apache-2.0 and MIT). See `THIRD-PARTY-MODELS.md`.
