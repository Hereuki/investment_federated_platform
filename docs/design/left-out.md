# What is deliberately left out of this build

Nothing on this page is forgotten. Each item was left out on purpose, something simpler stands in for it, and
a later replacement is named. The last section lists the points that are still open for the owner.

An asterisk (*) marks a point nobody has verified. "Fix" refers to [reviews.md](reviews.md); "decision" to
[decisions.md](decisions.md); "port" means a named interface behind which a part can be swapped.

## 1. What this build proves and does not prove

**It proves the rules**, on synthetic data, with real enforcement inside databases and networks: walls,
residency, point-in-time reads, the audit trail, contracts, the knowledge graph served by Neo4j slots (drawing 07),
both ways of calling the query API (REST and MCP), the web application and both model routes.

**It does not prove:**

- speed at scale (latency), tick throughput or automatic scaling;
- a hardened perimeter: one machine, one administrator, unencrypted traffic, demo secrets in plain text;
- separate machines, administrators or legal entities per cell;
- the speed of the questions on a lake engine (Trino, decision D12);
- a firm with hundreds of mandates: ten slots per cell show the mechanism only;
- that a small local model on a processor (no graphics card) answers well and fast enough*.

## 2. Left out by the build brief (the short list)

| Left out | What stands in for it now | What replaces it later |
|---|---|---|
| Keycloak administrator events in the audit chain | Nothing. A Keycloak administrator can grant any wall and that change is not in the chain. The admin console is not reachable from the host | Forward every entitlement change into each cell's audit chain |
| Erasure of a person's data from the knowledge graph and old builds | Only audit text is erasable (destroy the person's key). Builds expire by rebuild | A designed erasure process |
| Break-glass access (an emergency way past the walls) | None. The only cross-wall path is the approved, time-limited all-walls steward session | After the owner decides |
| An audit retention period | Everything is kept | A setting, fixed with compliance before any real data |
| The Trino comparison (profile `lake`, decision D12) | Not built. PostgreSQL holds the record and the build tables; Neo4j serves the builds | The same questions over Trino + Iceberg, as a speed comparison (decision D12 planned it through Ontop, which was removed in branch 54) |
| Telemetry (profile `obs`): traces and metrics | JSON logs on standard output with log rotation; no business content in logs | A telemetry stack that takes identifiers, timings and counts only |
| A write-once seal store for audit batches | The hash chain plus the latest hash in a named volume owned by a tiny reader (outside the audit database, not outside the machine) | A write-once storage product, chosen with the retention decision |
| Provisional token streaming of the answer | Status events are live; the answer text appears once it has been filed in the audit store (fix A3) | Streaming, with a rule for withdrawing text that was never filed |
| Walled scopes for other internal systems | A registered system gets the "no wall" scope only, with a token bound to its own key (fix G1) | A walled scope with a recorded compliance approval naming the people who see the system's output |
| LLM extraction of relationships at build time | Designed, place reserved, flag off (decision D9) | Switch on, through the gateway's local route |
| The goal-driven agent | Place reserved; the on-request build path exists for earlier dates | A later slice |

## 3. Left out against the drawings (technology)

| Left out (drawing) | What stands in for it now | What replaces it later, behind which port |
|---|---|---|
| Kubernetes, auto-scaling, high availability (04, 05) | Docker Compose, fixed limits, one copy of each service | Kubernetes on-premises (decision D2): same images, networks as network policies, one cluster per cell |
| Iceberg + Polaris + object storage + Trino (05) | PostgreSQL 18 | **Table-store port**. Honest note: this is a re-implementation, not a swap - the database-enforced guarantees (constraints, triggers, row-level security, one user per build) are PostgreSQL-specific |
| Spark, GraphFrames (05) | Python builder: SQL to select, graph algorithms in memory | **Build-step port**: Spark when a build no longer fits in memory (also a rewrite of each step) |
| Airflow, SQLMesh (05) | A build queue in the registry; one-shot Compose jobs | A scheduler when jobs need calendars and retries |
| A new Ontop endpoint started per build (05) | A fixed pool of 10 Neo4j slots per cell (8 live, 2 spare), re-pointed by the builder (drawing 07) | **Slot-manager port**: a Kubernetes operator starts endpoints on demand; the cap becomes a quota |
| TLS sidecar per Ontop; encrypted traffic between services (05) | The slot supervisor's admission check inside the Neo4j slot image (no TLS; Neo4j listens on 127.0.0.1 only); small networks; one database user per build; service assertions | Mutual TLS or a service mesh |
| HTTPS at the front door | Plain HTTP on `127.0.0.1`; `Secure` cookies off | TLS at the production front door |
| Qdrant, one collection per build (05) | A pgvector table inside each build's schema | **Vector-index port** |
| An embedding model per agent | Per-agent chunk text over one shared embedding model | Per-agent models behind the same interface |
| ClickHouse tick store (05) | Partitioned PostgreSQL tables; a small database for latest values | **Series-store port** |
| Flink (05) | A Python consumer on the same Kafka topics | A Flink job reading the same topics |
| OpenMetadata (05) | A thin `catalog-api` storing the same open formats, filtered by wall | **Catalog port**, once OpenMetadata's hiding of walled lineage is verified |
| OpenFGA (05) | Entitlements as Keycloak claims, checked by the session service and again by `opa` | OpenFGA or the firm's entitlement system |
| A company directory | Demo users and groups imported into Keycloak at start | Keycloak connected to the directory |
| Model servers on graphics cards (05) | llama.cpp on the processor; the hosted API when a key is supplied; a stub | **Model-route setting** of the gateway |
| LangGraph (05) | A thin loop in the platform agent runtime | LangGraph inside an agent, if a team outgrows a loop |
| A secrets manager and key service | Demo defaults in the Compose files; key pairs in volumes; audit keys under one master secret | A secrets and key-management product |
| Entity-resolution tooling | Deterministic matching on synthetic identifiers with a dated identifier crosswalk | A matching tool, with real data |
| Licensed taxonomies (sector schemes, risk models, ESG frameworks) | Invented stand-ins with the same structure (decision D6) | The licensed schemes, loaded under licence |

## 4. Left out of the behaviour

| Left out | What stands in for it now | What replaces it later |
|---|---|---|
| All-walls view through agents | All-walls only on the steward route, for named compliance roles and approved steward sessions | All-walls builds per agent, if compliance asks |
| A per-answer count of newly restricted items; counts by type | One count per view; a standing notice after any restriction in the cell (fix B5) | Whatever granularity compliance confirms |
| User-typed text kept by the portal (saved questions, own titles, feedback comments) | Generated titles; rating plus category; pointers (fix B4) | Free text stored in the audit store under per-person encryption |
| Backfilled history from sources with no availability date | Such sources are left out of builds for earlier dates and named to the user (fix E4) | A recorded availability date per source |
| Expected-answer tests on temporary builds | Structural tests only on requested builds (fix E4) | - |
| Tokens tied to their holder; a sandbox per session | Short-lived bearer tokens plus service assertions; one agent container per wall scope; one process per run | Sender-bound tokens; per-session sandboxes |
| LLM-based routing to an agent | Rules plus similarity, shown to the user, who can override | A routing call through the gateway |
| Cross-region questions (decision Q4) | Left out of this build by the owner's choice to build the EU cell only (delivery-plan branch 34 `feat/xregion-broker` is not built, and its threat-model review is not written). Every turn is single-cell: `ask-service` refuses a cross-region turn (no pair is offered), the agent runtime hands back `xregion_leg_unknown` for `__other_region`, the `xregion-broker` container stays the skeleton. The contracts keep every cross-region item unchanged | Branch 34 as planned: the threat-model review of design 7.8 first, then the broker with aggregate totals only |
| A policy that forces "local model only" per job role | The routing rule by data class; the route shown before sending (fix F2) | A per-role rule in `policy/` |
| Non-additive ontology changes (removing or renaming a class) | Additive migrations only; otherwise reset with `docker compose down -v` | A migration path with a deprecation window |
| A deprecation window for contracts (old and new published together) | A contract change is one release | Versioned contracts served side by side |
| A fake `ask-service` for portal development | The real stack with the stub model | - |
| A "rebuild one build quickly" developer command | Restart the stack, or queue a build through the registry | A developer command with a time target |
| Mobile layout, exports, notifications | None | Portal backlog |
| Backups, in-place upgrades | None; volumes can be rebuilt from seed | Operations design |
| Continuous-integration service | The merge gate is run locally with Docker (`docs/test-plans/README.md`) | A hosted runner for the unit and service levels |

## 5. Accepted and written down (not left out, but known weak points)

- Neo4j 5 Community and GDS: pinned by digest and checksum, internal only, never pushed; licences and
  alerts recorded in `docs/accepted-risks/neo4j.md` (decision 4a; items 23 and 24). The Ontop risks of
  decision D14 ended when Ontop was removed in branch 54.
- Any database user can read row-count estimates of other builds' tables.
- The portal holds every signed-in person's Keycloak tokens; a compromised portal can act as any signed-in
  person inside that person's entitlements, never more.
- Erasing one person's key also makes unreadable the audit text of answers that concern other people together
  with that person.
- Both portals are one site for the browser; cookie names carry the cell, and the request-forgery token and
  the same-origin rule do the separating.
- The audit anchor is outside the audit database but on the same machine.
- The front doors and the model proxy have a route out of Docker; every other standing container has none.
- The containers with a route out of Docker (`edge`, `api-door-<cell>`, `llm-egress-<cell>`, `model-fetch`
  while it runs) can open the other doors' published ports by container address, the other cell's systems
  door included: Docker accepts traffic from another bridge to a published port. Nothing on an internal
  network gets through, and every door authenticates its callers with its own cell's credentials. A fix needs
  host firewall rules outside Docker, against the "machine with only Docker" goal. Docker Desktop's
  `host.docker.internal` (a tunnel to the host's loopback) reaches the five door ports the same way. Found by
  the barrier suite (branch 35), accepted as a stated limit of design 14; the suite prints these pairs as
  "ok (stated limit, design 14)".

## 6. Points still open for the owner

Each has an assumed answer, used throughout the build (design section 11 has the full table).

**The owner went through every open point on 2026-12-24.** Each item below ends with the decision. Six
need building (items 16, 17, 18, 19, 20, 22); the rest confirm the assumption or leave the point for
compliance before real data.

**Never asked**

1. **Audit retention period**, and whether write-once storage is required. Assumed: keep everything; decide
   with compliance before any real data. **Decided 2026-12-24:** as assumed: keep everything; the period
   and write-once storage are decided with compliance before any real data.
2. **Break-glass access.** Assumed: none. **Decided 2026-12-24:** none; the approved all-walls steward
   session stays the only cross-wall path.
3. **The goal-driven agent in a later slice.** Assumed: yes, as the next slice. **Decided 2026-12-24:** yes,
   the next slice, with its own design and plan first.

**For compliance to confirm (the owner's own answers already ask for it)**

4. **The wording and granularity of "withheld"**: one count per view and a standing notice. A finer count
   can reveal that an issuer has just been restricted. **Decided 2026-12-24:** one count per view and the
   standing notice, as built.
5. **Erasure and record-keeping**: destroying one person's key erases more than that person's data. Accept,
   or keep one sealed copy per person? **Decided 2026-12-24:** accept; to be confirmed with compliance
   before real data.
6. **Erasure from the knowledge graph** (the second half of Q7). Not built. **Decided 2026-12-24:** left out
   of the demo (synthetic data); a designed erasure process is needed before real data.
   **Added 2026-12-25** (drawing 07, owner): the process must also cover the per-build membership record of
   the Neo4j design (the entity ids each build held), which is kept as long as the audit trail.
   **State after branch 54** (Ontop, SPARQL and the translator removed; one pool of 10 Neo4j slots per
   cell; the steward route on Neo4j): nothing reads the record live any more, so a person's data in graph
   form now sits in copies, each of which the process must reach: the build schemas of `serving-db-<cell>`
   (the live and the previous build, and a requested build until it expires); the database of the Neo4j slot that serves a build (emptied when the
   slot is freed or re-pointed; the export CSV files are deleted after each load); the two steward copies
   (CSV files in `a/` and `b/` of `<cell>-steward-ro-copy` and `<cell>-steward-allwalls-copy`, the older
   copy kept until the next loader run writes over it) and the four steward instances' databases loaded
   from them; and the membership record in `platform-db-<cell>`. Still not built; the decision stands.

**Raised by the build**

7. **Other internal systems get the "no wall" scope only.** This is narrower than "the same wall and audit
   rules" for walled data. Confirm, or name the approval needed for a walled scope. **Decided 2026-12-24:**
   confirmed: registered systems get the "no wall" scope only.
8. **Which data is resident and which is global.** Assumed: reference data and public prices are global;
   everything about mandates, clients, holdings, orders and internal research is resident in its cell.
   **Decided 2026-12-24:** the split is confirmed as assumed.
9. **Who may read the quarantine.** Assumed: all-walls data, approved steward route only. **Decided
   2026-12-24:** confirmed.
10. **A cross-region total, once returned, is treated as resident in both cells.** Confirm before that slice
    (not built in this build: see section 4, cross-region questions). **Decided 2026-12-24:** confirmed, for
    when branch 34 is built.
11. **The pass mark for the local model** - decided by the owner in branch 37: at least 75% of the Risk test
    answers correct (LLC-04, `LLC04_PASS_MARK=0.75`) and at most 30 seconds for a warm answer (LLC-05,
    `LLC05_PASS_MARK_SECONDS=30`); the first answer after a start, while the model warms up, is measured and
    reported, not judged. These are the checks' defaults. Measured on the clean run: `docs/runbook.md`.
12. **Keycloak administrator is in effect an all-walls role.** Accepted for the demo; to be closed before
    real data. **Decided 2026-12-24:** accepted for the demo; before real data every entitlement change is
    forwarded into each cell's audit chain (section 2).
13. **Docker Desktop licence**: larger organisations need paid seats (Docker's own terms*). Confirm, or plan
    another way to run Docker. **Decided 2026-12-24:** noted in the README and the runbook; each user checks
    their own organisation's terms or uses Docker Engine.
14. **The demo settings** - plain HTTP, built-in demo passwords, `Secure` cookies off - are what "one command,
    no manual step" costs. Confirm they are acceptable for a demo on synthetic data. **Decided 2026-12-24:**
    acceptable for the demo; real use needs TLS, generated secrets and `Secure` cookies.

**Found by the clean run (branch 37)**

15. **Which answers the 30-second mark covers.** Warm answers meet it (slice turns 9.1 s mean, 10.2 s slowest).
    Not covered by "first after a start": the first question to each agent after it has been idle takes
    25 to 35 s (its own instructions not yet in the model's prompt cache; Client 30.6 s, Research 34.9 s, a
    Risk turn 31.8 s), and the model alone reading the whole slice prompt for the first time took 30.9 s
    (L3). The checks judge only the repeated, warm answer. Confirm, or name the case the mark must cover
    (more processors for `local-llm`, a smaller prompt, or a model server that keeps one cache per agent).
    **Decided 2026-12-24:** the mark covers warm answers only, as the checks judge it; first answers are
    measured and reported.
16. **The 4B model does not say what it cannot answer.** Asked for the suppliers of Halcyon Robotics AG's
    suppliers (ARS-11), the agent gets the direct suppliers (no approved query reads the reach table) and the
    model repeats them as if they answered the question, without saying the second step is not available.
    Nothing is invented and every figure is cited, but the answer is misleading by omission. Options: a
    template for the reach table, a sentence in the Research instructions, or accept for the demo.
    **Decided 2026-12-24: to build:** an approved query template for the reach table (suppliers' suppliers),
    so the question is answered. **Built in branch 39:** `issuer_suppliers_of_suppliers` (it walks the two
    `suppliesTo` steps; the reach tables stay unmapped, layout 4.3), routing entry `research-q11`, and one
    planted link so the demo has a second step (Meridian Power SA supplies Cobalt, demo-world 7.1).
17. **ATR-05: a price for an earlier date.** The local route plans in `guided` mode: the routing entry picks
    the operation. The latest-price question for an earlier date (with "Build one") routes to `latest_value`
    and is refused `live_needs_latest` instead of reading closing prices with `series_at`. A routing entry
    for earlier-date prices, or `LOCAL_PLAN_MODE=model` (tool calls by the 4B model: 0.88 the expected
    operation), would close it. **Decided 2026-12-24: to build:** a routing entry that sends price questions
    for an earlier date to `series_at` (closing prices). **Built in branch 39:** `time: fixed` routing
    entries (layout 4.5), `trading-q3-fixed`; the guided plan takes the entry of the token's time mode.
18. **"No model permitted" cannot happen in this build** (WEB-15): the local route is always available and
    every rule of the routing table permits it; with the policy engine stopped a turn ends
    `policy_unavailable` before any route is asked. The refusal is proven at L1 only. Confirm this is
    intended, or say when a cell should have no permitted model (for example a local model that is down).
    **Decided 2026-12-24: to build:** the gateway reports the local route unavailable while the local model
    server is down, so the turn ends with this refusal; WEB-15 then causes it for real. **Built in branch
    39:** the gateway's health check of `local-llm-<cell>` (`LOCAL_HEALTH_INTERVAL_SECONDS`), case 29;
    `tests/e2e/checks/web15_refusals.sh` causes the case (the gate runs it).
19. **Base images by tag.** `python:3.13-slim`, `node:26-alpine`, `caddy:2.11`, `pgvector/pgvector`,
    `openpolicyagent/opa`, Keycloak, Kafka and the embedding server are pinned by tag, not by digest (Ontop and
    llama.cpp are by digest):
    a clean build on another day may get other patch levels (this run pulled a newer `python:3.13-slim` than
    the one cached before). Pin by digest, or accept. **Decided 2026-12-24: to build:** every base image
    pinned by digest; digests are changed on purpose when upgrading. **Built in branch 39:** every
    `FROM`, `COPY --from` and test `image:` names `<tag>@<digest>` (`topology.yaml`
    `images.base_images`, Kafka and the embedding server `pin: digest`), checked by CPS-31.
20. **Test cases the inventory found without their own test** (`python tools/test_inventory.py`, branch 37;
    definition of done, item 8). Not left out on purpose, not written: CPS-09 (every allowed call has a
    shared network) and CPS-16 (what `docker compose up portal-eu ask-service-eu` starts); AUD-15 (the audit
    service stopped before a question; AUD-16 is shown by WEB-15 "not recorded"); the network-membership
    cases DBA-12, DBP-12, DBR-19, EMB-10 (covered in substance by the Compose tests and the barrier suite,
    not by these ids); DBO-09, DBO-11, DBO-12 (the portal database dump searched for tokens); EMB-06 to
    EMB-08 and EMB-11 to EMB-13 (search quality inside a build); JFB-07 to JFB-11 (the first builds watched
    while they run); ONT-21 (a registry pointing one scope at another's slot); OLG-16 (the steward glossary
    in a browser). JFB-12 and ONT-22 were measured on the clean run (`docs/runbook.md`). The jobs' own
    TESTPLANs (keys-init, preflight, volumes-init) number their cases `01`, `02`, ... and do not name the
    plan's JKI, JPF and JVI ids. Decide which to write, or accept the list. **Decided 2026-12-24: to build:**
    the security cases DBO-09, DBO-11, DBO-12, ONT-21, CPS-09 and AUD-15; the rest stay listed (covered in
    substance elsewhere, or search quality only). **Built in branch 39:** CPS-09 (L1, `tests/compose`),
    AUD-15 (L3, `services/ask-service/checks/l3.sh`), DBO-09, DBO-11, DBO-12 (`portal/api/checks/stack_dbo.sh`)
    and ONT-21 (`services/query-api/checks/ont21_check.sh`) at L4, run by the gate.
    **Added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, who
    asked for the cases below to be written in branch 56 (`docs/plan/delivery-plan.md`), with CMP-56.** The inventory of
    branch 55 listed 55 cases. Written in branch 55: JPF-05 (preflight names `docs/runbook.md`), CPS-15 and
    JVI-05 (`tests/compose/test_dependency_graph.py`), JKI-04 (a run killed half-way), CMP-60 (the caps of
    drawing 07), the other half of JKI-03, and the repository half of JKI-09 (`tools/dod_check.sh`). To be
    closed by the clean run of branch 55 and not counted before it: CPS-30, JFB-12, JPF-10, JKI-10, JKI-11,
    DBA-14, JVI-07 (placeholders in `tests/compose/TESTPLAN.md`) and ACL-16, ARK-15, ATR-14, AOP-13 (the
    agents' TESTPLANs). The cases listed above since 2026-12-24 and the ones below are now recorded in their
    elements' TESTPLAN.md as left out with this item, so `tools/test_inventory.py` counts them as left out on
    purpose. Still listed, each with what it would need:
    - CMP-56 (the steward export): **a gap of the product**, not only of the tests: the compiler does not write
      `generated/graph/steward.export.json`; the steward loader runs without it. Needs the compiler's steward
      export (`generated-layout.md` 7.3), then its L1 test.
    - DBS-19, DBS-20, DBS-23, DBS-24 (the reader role `r_A` on `serving-db`: the export after the lock, the
      tables that are not exported, the deny expansion SQL, the connection limit of 8): L2 tests on
      `serving-db`; the builder's and the compiler's halves have L1 tests.
    - BLD-35 (one build on two slots gives equal FastRP vectors and partitions) and BLD-38 (rollback onto a
      Neo4j slot): L3 runs in a test project with two slots.
    - STL-11 to STL-13 (the steward copies' first load, the switch from `a` to `b`, the load time in the
      envelope): L3 runs in a test project with a second landing file. STL-14 (no route from the loaders but
      `record-db-<cell>`): the loaders added to the route check of the barrier suite.
    - QRY-44 (the steward Cypher refusals at L3; the guard has L1 tests), QRY-48 (every operation of every
      contract through REST and MCP with `engine.slot` checked), QRY-49 (`holding_totals` on groups of 3 and
      7), ONT-44 (the slice question with `engine.name` `neo4j` checked): L3/L4 scripts on the stack; the
      parity suite, the browser slice suite and L1 tests cover their answers.
    - DBA-13 (`audit-db` stopped, the question refused "cannot be recorded"): fault injection on the running
      stack.
    - JKI-07 (an EU token checked with the US key): an L4 check against the other cell; at L1 the cells share
      no key and a signature does not verify with another key. JKI-09, its image half: a search of every
      built image's file list (L4).
    - JPF-06 (the warning in the one command's console with a limited memory view: a test override, fault
      injection), JPF-08 (two runs compared), JPF-09 (the start order of a real start): L4; at L1 the job
      always exits 0, has no volume and a read-only root, and only `welcome` waits for it.
    - JVI-03 (user 10001 in another container on a prepared volume): an L2 with containers; owners, modes and
      read-only mounts have L1 tests.
21. **The hostile agent in the profile `test`** - decided by the owner in branch 37: `agent-hostile-<cell>`
    has a profile of its own, `hostile`, that only `tests/wall/hostile.sh` starts. (Found on the clean run:
    `docker compose --profile test up`, the hosted path's command, started it beside the real Client agent
    under the same network name, and ACL-09 of the hosted check failed.)
22. **The superuser of `platform-db-<cell>` signs in over the network** (DBP-04, a strict expected failure
    in the L2 of `registry-api` and `catalog-api` since branch 13, "reported to the lead"). The audit, live,
    portal, record and serving databases have `02_superuser_local_only.sql`; `deploy/db/platform/` has
    not. Only the owning services and `platform-db` share its network, and the password is a demo default,
    but it is a gap against design 4.4. Not fixed in branch 37 (it changes a first-start script and two L2
    suites); a small branch. **Decided 2026-12-24: to build:** the local-only superuser rule for
    `platform-db-<cell>`, with DBP-04 passing in both L2 suites. **Built in branch 39:**
    `deploy/db/platform/02_superuser_local_only.sql`; DBP-04 passes in both L2 suites, case 47 of
    `ifp/postgres`.

**Raised on 2026-12-25**

23. **Both cells belong to one legal entity.** Drawing 07 (Neo4j replaces the virtual graph, accepted
    2026-12-25) uses Neo4j Community and Graph Data Science Community under GPLv3. Running them on our own
    premises inside one legal entity is not distribution, so the owner accepted GPLv3 on that condition.
    **Open:** confirm with legal before production; revisit if the cells end up in separate legal entities
    or the software is given to a third party. **Added 2026-12-25 (branch 40):** the GDS jar's own
    `LICENSE.txt` is a Neo4j pre-release agreement while its `NOTICE.txt` says GPLv3; legal to confirm the
    GDS licence too. If it is not GPLv3, GDS is replaced before the switch branches (47 onwards).
    **State after branch 54:** legal has not answered, and the switch branches went ahead with GDS in
    place (the owner's choice (e) of item 24: phase H goes on). Neo4j 5.26 Community and GDS 2.13
    Community (`docs/accepted-risks/neo4j.md`) are now the only graph engine: Ontop was removed in branch
    54, so there is no other engine to go back to. If legal finds the GDS licence is not GPLv3, what GDS
    does (FastRP at each slot load, the community and similarity algorithms behind the algorithm
    operations) has to be replaced or switched off: a decision for the owner at that time. The condition
    is unchanged: one legal entity, no `ifp/*` image leaves the machine (never pushed). **Still open:**
    legal, for Neo4j and for GDS, before production.
24. **The memory figure for Neo4j.** Drawing 07 estimates 1 to 2 GiB per instance and a host of 52 to 80 GiB*
    (* not measured). **Open:** measure one instance at `build_row_cap` with FastRP loaded, then raise the
    cell's memory ceiling (the owner's method).
    **Measured in branch 40 (2026-12-25)** (`docs/runbook.md` 3.6, `deploy/images/neo4j-slot/TESTPLAN.md`;
    three runs, the largest kept): one slot at the cap (50,000 rows shaped like Risk, FastRP loaded, one
    per-request projection of 328.6 MiB, every algorithm; heap 768 MiB, page cache 64 MiB) peaks at
    **1,689 MiB**; one steward instance with the demo record (no GDS; heap 512 MiB) at **944 MiB**; an idle
    spare without Java at 0.6 MiB. A heap of 512 MiB is too small for a slot (the projection ends in a Java
    heap OutOfMemoryError).
    **PROPOSED, waiting for the owner's acceptance** (`docs/contracts/topology.md` 7.1,
    `topology.yaml` `memory_budget.neo4j_proposed`): **2,048 MiB per slot, 1,152 MiB per steward
    instance**; per cell +12,800 MiB after branch 54; **the new ceiling 74,752 MiB (73.0 GiB)**; **the host
    figure 81 GiB** for Docker during the migration (branch 53's gate, both steward kinds running), 73 GiB
    after it. Options that lower it: starting the server JVM without Neo4j's boot loader (measured: 69.5 GiB
    after, 77.5 GiB during the migration); smaller projections (one relationship type or no weight: 38 MiB
    instead of 329; not measured end to end*). If the owner does not accept the host figure, phase H stops
    at branch 40.
    **Points for the owner from the measuring, before branch 41** (each checked against drawing 07):
    (a) FastRP and the communities are equal after a re-import only when the import runs with
    `--threads=1` (with 4 threads the internal node ids, the vectors and the Louvain and Leiden partitions
    differ): step 1 of the load sequence gains `--threads=1`. (b) The GDS estimate behind
    `algorithm_too_large` covers the algorithm (1 to 6 MiB at the cap), not the Cypher-aggregation
    projection it runs on (329 MiB at the cap, the step that ran out of heap at 512 MiB): the projection
    needs its own size rule. (c) `db.transaction.timeout` ends a GDS call up to about 5 s after the timeout
    (5 s gave 9.6 to 10.1 s): the lock is held up to the budget, the margin and this lag. (d) Steward guards
    2 and 3 do not stop `SHOW TRANSACTIONS`, `TERMINATE TRANSACTIONS`, `SHOW SETTINGS` or `dbms.*`
    (EXPLAIN reports r for the first three on the user database, and a READ session runs all of them);
    only guard 1, the closed clause list, does. The procedure allow-list cannot exclude Neo4j's built-in
    `dbms.*` procedures either. (e) The GDS jar's own `LICENSE.txt` is a Neo4j pre-release agreement
    (its `NOTICE.txt` says GPLv3 for the Neo4j-owned code): for legal, with item 23. (f) Measured, not in
    the drawing: `debug.log` held no query text after failed queries; a slot's `/tmp` must allow
    executing (JNA); each instance preallocates 257 MiB of transaction logs on disk; GDS adds about 13 s
    to every start.
    **Decided 2026-12-25 (owner):** the host figure is accepted (2,048 MiB per slot, 1,152 MiB per steward
    instance, the ceiling 74,752 MiB, 81 GiB for Docker during the migration); the owner raises Docker's
    memory to about 84 GiB before the switch branches (47 onwards). (a), (c) and (f) are taken into the
    contracts in branch 41 as measured. (b) the compiler gives each approved subgraph type a size rule:
    it counts the nodes and relationships the projection would hold and refuses above the limit
    (`algorithm_too_large`), heap kept at 768 MiB. (d) guard 1, the closed clause list, is stated as the
    only barrier against `SHOW`, `TERMINATE`, `CALL` and `dbms.*` on the steward instances, with one
    hostile test per command in every gate. (e) phase H goes on; the GDS licence question joins item 23.
    **State after branch 54:** the migration figure is past (branch 53's gate was the last with both
    steward kinds). In force (`topology.yaml` `memory_budget`, `docs/contracts/topology.md` 7.1): one pool
    of 10 Neo4j slots per cell at 2,048 MiB each and four Neo4j steward instances per cell at 1,152 MiB
    each; 36,672 MiB standing per cell, 1,408 MiB global; **the ceiling 74,752 MiB (73.0 GiB), which the
    limits of the default start fill exactly**; `preflight` warns below 73 GB of memory or 5 processors.
    **Measured on the clean run of branch 55** (`docs/runbook.md`): memory in use at rest after the start
    42,706 MiB (57% of 74,752); the highest
    sum seen during the gate 46,003 MiB (62%, during the browser suite with the real model; `docker stats` every 20 s); the largest Neo4j slot
    on the stack 1,895 MiB at its peak (cgroup `memory.peak`, page cache included) against its 2,048, the
    loaded slots 1,816 to 1,895, an idle spare 48; the steward instances: each active copy 996 to 1,041 MiB
    against 1,152, at rest and after the barrier suite alike, each standby 39 to 44 MiB until it loads (no
    container of the stack OOM-killed or restarted). Docker's memory on the run's host was
    82.5 GiB (`docker info`), raised as decided; the platform used 43.6 GiB of it at the end of the gate
    (44,623 MiB, 60% of the ceiling).
25. **Follow-ups answered from the conversation.** Since branch 39 a follow-up that only the chat history
    could answer is refused `no_approved_query`. **Decided 2026-12-25:** answer it from earlier facts in the
    conversation, cited from the earlier turns; a new branch, after drawing 07's plan, with a rule for
    history facts withdrawn since. The owner kept branch 39's other choices (the planted Meridian Power SA
    supply link, counts as cell totals, Research counts issuers and instruments, Ops funds and instruments).
26. **The "both engines" step of the switches was skipped.** The switch procedure of phase H served each
    agent's builds from Ontop and Neo4j at once during its switch and compared the answers live. To finish
    branches 47 to 52 in time, each agent was switched straight to Neo4j; the parity suite (every operation,
    every value, no tolerance, against the fixed expected answers) stood in for the live comparison. Since
    branch 54 removed Ontop the step can no longer run. Recorded by the owner's decision of 2026-12-27.
27. **No person read the Cypher rewrites.** Plan risk 18 asks that a reader from another team checks each
    template rewritten from SPARQL to Cypher. In phase H the rewrites were written by writer agents and
    checked by the parity suite and the compiler's guards (the `:Build` match, `$deny`, no literal value);
    no person read them. Recorded by the owner's decision of 2026-12-27: parity stands in for the reader,
    and from branch 56 its expected answers are computed in SQL, independent of Neo4j.
