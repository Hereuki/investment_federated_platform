# Investment federated platform - overview

This page is for someone who has never seen the project. It takes about five minutes to read.
An asterisk (*) marks anything that has not been verified by running it.

## What the platform is

A firm's investment data (prices, issuers, holdings, mandates, clients, risk figures) is turned into one
**knowledge graph**: facts described in a shared vocabulary (an **ontology**), so that "issuer", "mandate" or
"factor exposure" mean the same thing everywhere.

Five specialised **AI agents** answer questions from that graph: Research, Risk, Client, Trading and Ops.
An agent is a small program that puts a question to a language model and lets the model look facts up with
approved tools.

The platform's job is to give each agent **only the facts it may use**, at **a known point in time**, and to
**keep a record** of everything that was asked and answered.

Everything runs as small services (microservices) in containers, started by Docker Compose. People use a web
application (Django back end, React front end). All data in the repository is **synthetic** (invented).

## The one command

From the repository root:

```
docker compose up --build
```

Nothing else is needed on the machine but Docker: no Python, Node.js or Java, no certificate, no key, no file
to create. The first start is long* (images are built, two model files are downloaded, data is generated and
loaded, the first views are built). A check at the very start prints a plain warning if Docker has less than
73 GB of memory, fewer than 5 processors or 30 GB of free disk.

When everything is ready, the last container (`welcome`) prints in the console:

- the addresses to open;
- every demo username with its password, role, cell and working contexts;
- a warning that these are demo logins.

## The addresses

All are plain HTTP on this machine only (`127.0.0.1`). This is a demo setting; encrypted traffic (TLS) belongs
to the production front door.

| Address | What it is |
|---|---|
| `http://localhost:8080` | The web application of the **EU cell** |
| `http://localhost:8081` | The web application of the **US cell** |
| `http://localhost:8082` | The sign-in pages (Keycloak). The browser is sent there and back by itself |
| `http://localhost:8090` | EU door for other internal systems (dashboards, notebooks) |
| `http://localhost:8091` | US door for other internal systems |

## What you will see

1. **Sign in** with one of the printed demo logins.
2. **Pick a working context**: "where are you working?" - for example "Mandate M-EU-001 (EU)".
3. **Ask a question.** The screen shows which agent will answer and why (you can change it), and **which
   model** will be used, before you send anything.
4. **Read the answer.** Each statement carries a numbered citation. Beside the answer:
   - **Facts**: every cited fact with its source, its two dates, its quality and freshness, marked "verified";
   - **Time**: "true as of ..., as known on ...";
   - **Withheld**: a count of items outside your view - never their content;
   - **Receipt**: the audit reference, the model that answered and where it ran.
5. Sign in as another demo user, or in the other cell, and ask the same question: the answer changes with
   what that person may see.

## The main ideas

**One graph instance per build.** The record of facts is ordinary PostgreSQL tables. Each live build (below)
is loaded into its own Neo4j Community instance with Graph Data Science, a **Neo4j slot**, behind a supervisor
that runs only the compiled, approved Cypher templates of the agent's contract: look-ups, bounded traversals
and graph algorithms. A cell has 10 slots: 8 hold the live builds, 2 are spares for a build on request
(drawing 07; the virtual graph of the first design was removed in branch 54).

**A projection per agent.** No agent reads the whole graph. For each agent the platform builds a
**projection**: a frozen copy of exactly the rows that agent may use, with its own weights, derived links and
search index. One copy ("build") exists per agent, per wall scope, per region and per point in time. Each
agent's search text is cut and written for that agent, over one shared embedding model.

**Walls.** A wall is an information barrier around one client mandate or one restricted list (for example
inside information held by a deal team). Every row carries the set of walls it sits behind. A **wall scope**
is the set of walls one session may see. A row is visible only if every one of its walls is in the scope. The
wall is checked four times, by four platform-owned **enforcement points**:

| Point | Where | What it stops |
|---|---|---|
| EP1 | ingestion | a row with no wall or region tag, or a tag weaker than its inputs |
| EP2 | projection build | a walled row being copied into a build that may not hold it |
| EP3 | query API | a question outside the agent's contract, the wrong build, a newly restricted item |
| EP4 | LLM gateway | data that is not a signed result of this session; data going to a model it may not go to |

**Cells.** A cell is everything one jurisdiction needs. There are two, EU and US, side by side: separate
databases, networks, keys and audit trails. Only sign-in, the front door and public reference data are shared.
A row resident in the US cannot be stored in the EU cell at all.

**Time pair.** Every fact has two dates: **as-of** (when it is true in the world) and **known-at** (when the
source made it available). A build is pinned to one pair, so an answer about last month never uses something
learned later.

**Audit.** Every question, query, model call and answer is written to a chain of records in which each record
carries a keyed fingerprint of the one before, so a change is detectable. Work is refused if the record cannot
be written. Question and answer text is encrypted with a key per person; destroying a key erases the text and
leaves the chain intact.

**Two model routes.** Walled or region-resident data goes only to a small local model inside its cell. Public
or synthetic-demo data may go to the hosted Claude API, which is switched on only when a key is supplied.
Anything else is refused.

## What this build proves and does not prove

- **Proves** (on synthetic data, with real enforcement in databases and networks): the rules - walls,
  residency, point-in-time, audit, contracts, the graph slots, both ways of calling the query API (REST and
  MCP), the web application and both model routes.
- **Does not prove**: speed at scale, tick throughput, automatic scaling, a hardened perimeter (one machine,
  one administrator, unencrypted traffic between containers).

## Where to read more

| You want | Read |
|---|---|
| What the owner decided | [decisions.md](decisions.md) |
| The full design as built | [design.md](design.md) |
| What two critical reviews found and what was done | [reviews.md](reviews.md) |
| What is left out on purpose, and what is still open | [left-out.md](left-out.md) |
| Which part delivers which promise, and which test proves it | [../traceability.md](../traceability.md) |
| The plan of work, branch by branch | [../plan/delivery-plan.md](../plan/delivery-plan.md) |
| How everything is tested | [../test-plans/README.md](../test-plans/README.md) |
| The drawings (01 to 07; 07 shows how the graph is served; 04 to 06 are replaced by 07 where they show serving) | the `architecture/` folder |
| The exact interfaces between services | `docs/contracts/` (written by its own branch) |
| Measured sizes, memory and start-up time | `docs/runbook.md` (written by the last branch of the build) |
