# The two design reviews - what they found and what was done

On 21 December 2026 two independent reviewers were asked to attack the final design ("adversarial reviews").
Nothing had been built or run at that time; both reviews worked from documents.

This file is a record. Where a fix names Ontop (group C), it describes the design of that time: drawing 07
carried those fixes over to the Neo4j slot supervisor, and Ontop was removed in branch 54.

**Both verdicts: "not acceptable as written".** Both also said the core is sound and that all 22 owner
answers are honoured. Two things were wrong:

1. **The delivery shape.** The design could not be started with one command, needed manual steps and did not
   start the system the owner described.
2. **Enforcement gaps.** Several barriers depended on the very component they were meant to check, and one
   real leak existed: an agent container could carry facts from one mandate into another mandate's answer.

Neither review asked for a rethink of the virtual graph, the walls or the token chain. The corrections were
written into the build brief as numbered **fixes** (A1 to H7) and into ten changes of delivery shape (called
"shape 1" to "shape 10" below). They are folded into [design.md](design.md).

How to read the tables: **Adopted** = built in this build. **Text** = settled in the design text; the brief
does not name it, so the branch that builds the part confirms it. **Left out** = deliberately not in this
build, with the reason; see also [left-out.md](left-out.md). An asterisk (*) marks a point nobody has verified.

## 1. The fixes adopted (the reference list)

Other documents and every test plan refer to these by id.

| Fix | In one line |
|---|---|
| **A - agents and the wall** | |
| A1 | One agent container per agent and wall scope, declared up front; each on its own network. |
| A2 | The LLM gateway owns the run transcript; the agent asks for the "next step" and hands back signed envelopes; it never sends free text or earlier turns to a model. |
| A3 | The answer of record is the model output recorded by the gateway; it is filed in the audit store before it is shown. The agent's stream carries progress only. |
| A4 | The session token names one run, one conversation and the keyed hash of the question; the session is closed after the answer is filed and released, and refused afterwards. |
| A5 | Follow-ups: history is rebuilt by `ask-service` from stored answers under today's entitlements and restrictions and given to the gateway directly. A conversation is pinned to one context and one time pair. |
| A6 | The barrier tests include a deliberately hostile agent image. |
| **B - who may read what** | |
| B1 | Every portal call to `ask-service` carries the person's token; `ask-service` stores each turn's owner and context and refuses any other reader; turn ids are random, 128 bits or more. |
| B2 | `audit-service` releases a stored answer only with a session token and checks owner and wall scope itself. |
| B3 | Catalog and registry entries carry the walls of what they describe and are filtered by wall scope; only the query API reads the restriction list; the quarantine is all-walls data. |
| B4 | Nothing a user types is stored in the portal database: generated titles, rating plus category, pointers. |
| B5 | Withheld: one per-view count computed at build; no per-answer count; a standing notice after any restriction in the cell. |
| **C - Ontop and networks** | |
| C1 | A supervisor inside the Ontop image is the only listener: it checks the service assertion and the session token against the slot's assignment, re-points the slot in place, and reports health. Java heap 384 MB in a 1 GB limit; pool of 4 connections. |
| C2 | `serving-db`: 200 connections, 256 MB shared memory (also on `record-db`). |
| C3 | Latest tick values get their own small database and network; the tick consumer is not on the serving network. |
| C4 | The query API image runs as three instances (agents, steward, systems); steward and oversight actions live in a small `oversight-service`. |
| C5 | The session service and the portal reach Keycloak on two different networks; the portal's only platform address is `ask-service`. |
| C6 | No shared administrator job: each database server creates its own roles and databases; each service applies its own migrations; record tables come from the compiler as additive migrations. |
| C7 | Build tables are owned by a role that cannot sign in; the reader gets SELECT only. |
| C8 | The front door forwards only the realm's sign-in paths; the Keycloak admin console is not reachable from the host. Telemetry is not built. |
| **D - second barriers that are really independent** | |
| D1 | The compiler inserts the build-identity check into every template; the query API runs an explicit identity probe (also for vector and series reads) and refuses on mismatch with an alarm; the supervisor is the independent barrier. |
| D2 | Wall tags are sets (`walls text[]`); build tables keep the column with a check "walls within this build's scope", verified at publish by a different database user. |
| D3 | `opa` receives the entitlement claims and the requested scope and confirms "scope within entitlements" with its own rule. |
| D4 | EP1 compares a derived product's wall rule with the tags of its declared inputs and refuses a weaker one; an internal product whose rule yields "no wall" needs a named approver. |
| D5 | Approvals need two different people; the session service checks both tokens and a recent sign-in; access tokens live 5 minutes. |
| **E - audit and time** | |
| E1 | Model calls and queries write an "opened" event before any work and a "closed" event after; an unclosed event is a reported finding; every content hash is keyed. |
| E2 | A `release.loaded` event at every start, with the fingerprint of policy, contracts, mappings and ontology. |
| E3 | Every build has a manifest; the build id is random. |
| E4 | Historical builds: cut-off = the requested known-at for sources with an availability date; others are left out and reported; `latest_value` only when the time pair is "latest"; temporary builds run structural tests only. |
| **F - models** | |
| F1 | A build is stamped "synthetic" only if every source product is registered synthetic; the gateway reads the stamp from the signed envelope; the hosted route may get walled or resident data only with that stamp and the cell's permission. |
| F2 | The model route is shown to the user before the question is sent. |
| F3 | The stub model may choose a tool but composes its answer only from the envelopes in the request. |
| F4 | A `fake-anthropic` container stands in for the hosted API in tests. |
| **G - other internal systems** | |
| G1 | A registered system gets the "no wall" scope only, with a token bound to its own key. |
| **H - start-up, health, size** | |
| H1 | Generated files are committed and baked into images; the compiler runs as a test; the registry holds only dynamic state. |
| H2 | Each service depends only on what it needs to boot; only `welcome` waits for the first builds; a failed demo build is reported. |
| H3 | Explicit health checks per image. |
| H4 | `volumes-init` creates every shared volume for user and group 10001. |
| H5 | `preflight` warns below 32 GB memory or 30 GB disk; log rotation and a memory limit on every service; about 48 GB of limits at most. |
| H6 | Model weights stored once on a shared read-only volume; one model container per cell. |
| H7 | A `test` build target in every service image; a test plan per element; merge gate = unit tests of the changed services + a start of the stack. |

## 2. Review 1 - delivery, operations and developer experience

It reported 3 blockers, 11 major and 5 minor findings.

| # | Severity | Finding | What was done |
|---|---|---|---|
| 1.1 | blocker | The stack cannot be started with one `docker compose up --build`: a host Python wrapper, three Compose projects started in order, the same cell file loaded twice. | **Adopted** (shape 1, 2): one project `ifp`; a root `compose.yaml`; the cell template rendered into two committed files with the cell's name on every service, network and volume; a test fails if they are out of date. |
| 1.2 | blocker | Manual steps the owner ruled out: secret files created by a script, a certificate to import, a memory setting, hosts-file entries. | **Adopted** (shape 3, 4; fix H5): plain HTTP on `127.0.0.1` with one port per door; demo passwords with built-in defaults; key pairs made by `keys-init`; the default start sized to need no memory setting. |
| 1.3 | blocker | The default start is not the system the owner described: local model and hosted path behind profiles, nothing prints the logins, five profile flags for the "first build". | **Adopted** (shape 5, 6, 10): the local model is in the default start; the hosted route switches on when a key is supplied; `stream`, `steward` and `systems` are in the default start; `welcome` prints addresses and logins. |
| 1.4 | major | Memory does not fit Docker's default share and no minimum is stated. | **Adopted** (fix H5, H6): a stated minimum, a `preflight` check, a target of about 48 GB of limits, one copy of the weights. Difference: `preflight` prints a warning; it does not stop the start. |
| 1.5 | major | The disk budget rests on wrong assumptions (image store keeps two copies; no way to cap cache or volumes; model per cell; no log rotation). | **Adopted** in part (fix H5, H6; shape 8): shared weights, log rotation, sizes measured in the last branch. **Text**: generators work to a row budget; `preflight` prints the free disk it finds. Freeing build cache already on a machine is left to whoever owns the machine. |
| 1.6 | major | Health checks are asserted, not designed, for images with no shell or curl. | **Adopted** (fix H3): one explicit check per image; every one-shot has a dependant. |
| 1.7 | major | Start-up is over-coupled: nothing is reachable until all sixteen builds finish. | **Adopted** (fix H2). **Left out**: a fake `ask-service` for portal work - the portal is developed against the real stack with the stub model. |
| 1.8 | major | One-shot jobs can race or drift out of step with the volumes (regenerated secrets, volume ownership, half-written files). | **Adopted** (fix H4, C1; shape 4): `volumes-init`; fixed demo secrets so nothing is regenerated; write to a temporary name, then rename. **Text**: `docker compose down -v` is the only supported reset. |
| 1.9 | major | One init job with administrator rights and routes to all databases; no service owns its schema changes. | **Adopted** (fix C6). |
| 1.10 | major | Two trust zones in one container: the query API also faces the all-walls steward endpoint; `ask-service` mixes questions and oversight. | **Adopted** (fix C4). The suggestion to move `reopen_answer` into `ask-service` was replaced: it stays a query API operation (the only reader of the restriction list) and the audit service checks owner and scope itself (fix B2, B3). |
| 1.11 | major | Chatty hot path: five or six internal calls per query; static content fetched from a database per request; OPA cannot sign a call to the audit service. | **Adopted** in part (fix H1): contracts, templates and instructions are baked into images; the registry keeps only dynamic state. **Text**: the calling service records the policy decision id; OPA calls nothing. **Left out**: stamping quality and freshness into the build, and caching the live-build look-up - possible later optimisations. |
| 1.12 | major | Ontop slots: memory limit too tight, too many database connections, restart-by-exit fragile, small shared memory. | **Adopted** (fix C1, C2). |
| 1.13 | major | Developer loop: live reload conflicts with read-only containers; generated files never get back to the repository; no loop for template edits; base image build order. | **Adopted** in part: one shared base image built first. **Text**: development overrides and container tools that write generated files back (design 7.7). **Left out**: a "rebuild one build in under two minutes" command. |
| 1.14 | major | Test strategy is thin against "every element gets its own test plan and test code"; no fake server for the hosted path; browser tests cannot reach the door. | **Adopted** (fix F4, H7): `fake-anthropic`; four test levels; a plan per element in `docs/test-plans/`; plain HTTP removes the certificate problem for browser tests. |
| 1.15 | minor | Growth path: for the table store and the builder it is a re-implementation, not an adapter swap, because the database guarantees are PostgreSQL-specific. | **Text**: said plainly in design section 9. **Left out**: the guarantee-by-guarantee comparison with Iceberg/Trino (the `lake` comparison is not built). |
| 1.16 | minor | Licences and choices still open: Docker Desktop subscription, model licences, the proxy product, AGPL parts of the telemetry image, a same-day Keycloak release. | **Adopted**: models chosen with their licences (Apache-2.0, MIT). Telemetry is not built. **Open**: the Docker Desktop subscription (for the owner); the forward-proxy product*. Not followed: the brief pins Keycloak 26.8.4, the tag that was checked. |
| 1.17 | minor | Three asterisks can be closed; three version pairings remain unverified. | **Adopted**: Python 3.13 for all in-house images. The TypeScript/orval and pytest-django pairings stay unverified* until their branches build. |
| 1.18 | minor | Ports, volume sprawl and configuration mounts. | **Adopted** (shape 3, 9, 10; fix H1, H3): fixed ports printed by `welcome`; configuration baked into images; the anchor in a named volume. **Text**: one keys volume per cell, mounted by sub-path. |
| 1.19 | minor | Small inconsistencies (totals, a service with two profiles, an over-claim about `include`). | **Adopted** by the rewrite of design sections 1, 2 and 7. |

Review 1 also confirmed as sound: the fixed pool of declared Ontop slots; PostgreSQL 18 as the only engine;
explicit address ranges per network; one-shot work as ordinary services; the browser design (cookie only,
two-call streaming); the absence of a start-order cycle; the products avoided (archived, compromised or no
longer open source).

## 3. Review 2 - walls, tokens, audit and fidelity to the drawings

It reported 2 blockers and 1 minor finding, and lists 16 major findings (its own summary says 15).

| # | Severity | Finding | What was done |
|---|---|---|---|
| 2.1 | blocker | The one-command rule is broken in at least eight places (also: committed `.env` files). | **Adopted** (shape 1 to 10). No `.env` file is used or committed. Difference from the suggestion: demo secrets are defaults in the Compose files, not written by a job, and services do not refuse them. |
| 2.2 | blocker | An agent container serves several wall scopes, holds their tokens together and its free text reaches the user unchecked: a walled fact can cross mandates. | **Adopted** in full (fix A1, A2, A3, A4, A6). |
| 2.3 | major | Reading an answer stream is authorised only by Django. | **Adopted** (fix B1). |
| 2.4 | major | Follow-up questions contradict "one token per turn" and can bypass new restrictions. | **Adopted** (fix A4, A5). |
| 2.5 | major | Ontop endpoints have no sign-in and are reachable from services the matrix says are blocked; the all-walls endpoint rests on one check. | **Adopted** (fix C1, C3). **Text***: the all-walls database user is enabled only inside an approved window. |
| 2.6 | major | The network table and the call matrix disagree in five places (portal can reach the session service; telemetry on every network; systems path; doors have a route out; one init job). | **Adopted** (fix C5, C6, C8): split identity networks; telemetry not built; no shared init job. **Text**: the real systems path; the doors named as the exception; a test compares matrix and networks with the Compose files. |
| 2.7 | major | Several "second barriers" depend on the first (build identity filled in by the query API; RLS scope set by the builder; entitlement checked once; stored answers released on a service assertion). | **Adopted** (fix D1, D2, D3, B2). |
| 2.8 | major | The portal holds every signed-in person's tokens; the two-person rule can be defeated from it; entitlement changes are not audited. | **Adopted** (fix D5, C8): 5-minute tokens; the session service checks two tokens and a recent sign-in; admin console not reachable. The true limit is stated in the design (4.6). **Left out**: Keycloak admin events in the audit chain. |
| 2.9 | major | Withheld counts can reveal that an issuer has just been restricted ("tipping off"). | **Adopted** (fix B5). The wording stays open for compliance. |
| 2.10 | major | Free text sits in the portal database, outside encryption, erasure and restrictions; the erasure rule over-reaches. | **Adopted** (fix B4, D5, E1): no user-typed text in the portal; keyed hashes; erasure needs two people. **Open**: the over-erasure of "all persons concerned" is accepted for this build and put to the owner. The list of audit fields kept in clear belongs to `docs/contracts/`. |
| 2.11 | major | Audit completeness: the answer is shown before it is filed; a model call needs two events; releases are missing. | **Adopted** (fix A3, E1, E2). |
| 2.12 | major | Model routing: the hosted exception hangs on one setting; typed text is unclassified; the stub can show facts from outside the session. | **Adopted** (fix F1, F2, F3). **Left out**: a policy that forces "local only" per role. The cross-region case is an open point. |
| 2.13 | major | One wall tag per row cannot express derived or firm-wide facts; EP1 checks that a tag exists, not that it is right. | **Adopted** (fix D2, D4, B3). |
| 2.14 | major | Catalog, registry and steward screens expose walled metadata. | **Adopted** (fix B3). |
| 2.15 | major | Point-in-time gaps on requested builds, live values and follow-ups. | **Adopted** (fix E4, A5). Backfill without an availability date is listed as left out. |
| 2.16 | major | The cross-region flow cannot work as described (tokens stop at the session service; cells share no key). | **Text**: the outline is corrected (design 7.8). It stays a later slice, after a threat-model review. |
| 2.17 | major | Other internal systems are weaker than "the same wall and audit rules". | **Adopted** (fix G1): "no wall" scope only, token bound to the system's key. Put to the owner to confirm. |
| 2.18 | major | The mapping to the drawings misses contradictions, over-claims, and leaves slide content unlisted. | **Adopted**: rows added to design 10.2; 10.1 corrected; the traceability table (`docs/traceability.md`); open points added to design section 11. |
| 2.19 | minor | Eleven smaller points: locking of build tables; the live-value rule; the bound on entitlement changes; where "purpose" comes from; routing to an agent with no build; OPA's write interface; assertion audience; team files as data only; one site for both portals; ten slots are not hundreds of mandates; per-element test plans. | **Adopted** (fix C7, C3, D5, H3, H7; shape 3). **Text**: purposes defined in `policy/`; only agents with a live build are proposed; assertions carry an intended recipient and a one-time id; specs and mappings are declarative data; the scale limit is stated in design section 9. Accepted and noted: any database user can read row-count estimates of other builds. |

Review 2 also confirmed as sound: decision D3 honoured everywhere; database-level tag and residency
constraints; the wall scope fixed in a signed token that the browser, Django and query parameters cannot
widen; the portal and the agents having no network path to data; cells sharing no data, key or token trust;
the single-writer audit with refusal when it cannot write; signed envelopes checked at the gateway and at
`ask-service`; the old build staying live until the new one is switched.

## 4. Settled in the design text although the brief does not name it

These come from the reviews' suggestions and are written into [design.md](design.md). Each is confirmed, or
corrected, by the branch that builds the part.

- The synthetic generators work to a stated row budget (a volume cannot be capped).
- `docker compose down -v` is the only supported reset.
- OPA calls nothing; the calling service records the policy decision id in its own audit event.
- Template parameters pass strict typed encoders and are bound as Cypher parameters, never written into
  the text (the first build wrote them into SPARQL text, through the same encoders); injection attempts are
  tests.
- Service assertions carry an intended recipient and a one-time id.
- Routing proposes only agents that have a live build for the chosen context.
- Projection specs and mappings are declarative data: no SQL, no code.
- "Purpose" is one of a short list defined in `policy/`.
- The all-walls database user is enabled only inside an approved window*.
- A statement time limit keeps steward queries from starving ingestion and builds*.
- The portal reaches `oversight-service` only through a thin pass-through in `ask-service`, because the
  portal's only platform address is `ask-service` (fix C5) while oversight logic must not live there (fix C4).
