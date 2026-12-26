# Test plan - projection-builder

| | |
|---|---|
| Element | `projection-builder-<cell>`: makes each agent's build from the record tables |
| Folder | `services/projection-builder/` |
| Design | sections 2.6, 3.1, 3.3, 7.6, 14 |
| Enforcement | **EP2** |

## What it must do

1. Claim one build request at a time from the registry's queue.
2. **Select**: wall scope and region first, then the contract's terms and the time pair. Read `record-db` as
   `builder_reader` under forced row-level security keyed to the build's wall scope.
3. **Weight** relations as the agent's projection spec says. **Augment and analyse**: ranking, communities,
   similar-item edges, reach along each named relation chain to the depth the spec sets, within the platform
   cap on rows. A derived row carries the union of its inputs' walls.
4. **Embed**: cut each agent's text into chunks as its spec says and embed them with the one shared model
   ("tailored embeddings" = per-agent chunk text over one shared embedding model).
5. Write the build schema in `serving-db`: tables with real keys, the `walls` column kept, a one-row identity
   table, the manifest (data cut-off, spec version, policy version, embedding model, mapping version, synthetic
   stamp), the per-view withheld count.
6. Hand the tables to an owner role that cannot sign in; create the reader user with SELECT only.
7. Publish to a free slot (assignment written to a temporary name, then renamed); wait for the slot to be
   healthy; run the publish tests; tell the registry to switch. The old build stays live until then.
8. For a requested earlier time pair: a temporary build, cut-off = the requested known-at, sources without an
   availability date left out and reported, structural tests only.

## What it must refuse

- Copying a row whose walls are not all within the build's scope, or whose residency is not GLOBAL or the cell's.
- Publishing a build that fails a publish test; switching before the tests pass.
- A spec that is not declarative data (any SQL or code fragment), or that exceeds the row cap.
- Stamping a build "synthetic" when any source product is not registered synthetic.
- A build when the audit event cannot be written or `opa` does not allow it.
- Running the relationship-extraction step: it exists and its flag is off (decision D9).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| BLD-01 | L2 | Build Risk {`M-EU-001`} from fixture record tables | The build holds rows behind no wall and behind `M-EU-001` only; counts equal the independently computed ones | EP2 |
| BLD-02 | L2 | Search the build's tables and its `chunk` vectors' source text for the markers of `M-EU-002` and `RL-EU-01` | None found | EP2, drawing 01 "never enters another projection or its embeddings" |
| BLD-03 | L2 | Remove the wall filter from the selection (a test build of the service with the filter disabled) | Row-level security still returns only in-scope rows | EP2 second barrier |
| BLD-04 | L2 | Make the builder set the wrong scope for its transaction, so out-of-scope rows are copied | The publish check "walls within this build's scope", run as a different database user, fails; the build is not published | fix D2 |
| BLD-05 | L2 | The row derived from `M-EU-001` and `M-EU-002` together | Absent from both single-mandate builds; present only in a scope holding both | fix D2 |
| BLD-06 | L2 | A derived edge computed from one row behind no wall and one behind `M-EU-001` | The edge carries {`M-EU-001`} | drawing 01 "inherit strictest wall" |
| BLD-07 | L2 | Point-in-time: build at a cut-off between the two known-at dates of the restated figure; build after | Before: 4.0%. After: 4.2% | drawing 03 bitemporal example |
| BLD-08 | L2 | After publish, connect as the build's reader | SELECT works on its own schema; INSERT, UPDATE, DELETE, DDL are refused; every other build schema is refused | decision D10, fix C7 |
| BLD-09 | L2 | After publish, connect as the builder user and try to change the build's tables | Refused: the tables belong to a role that cannot sign in | fix C7 |
| BLD-10 | L2 | Read the manifest and the identity row | All manifest fields present; identity row = (build id, agent, wall-scope id, region); the build id is random | fix E3, D1 |
| BLD-11 | L2 | All source products registered synthetic; then one not | Stamp "synthetic"; then no stamp | fix F1 |
| BLD-12 | L2 | Two agents' builds over the same documents | Different chunk texts per agent, the same embedding model name in both manifests | traceability: tailored embeddings |
| BLD-13 | L2 | A chain with depth 2 in the spec; then a spec whose result exceeds the row cap | Depth honoured; over the cap: the build is refused with the cap named | decision D16 |
| BLD-14 | L1 | A spec containing an SQL fragment; a spec breaking the schema | Refused before any read | review 2 minor 8 |
| BLD-15 | L3 | Publish to a slot | The assignment file appears whole (never half-written); the slot turns healthy; the publish tests run through the supervisor with a build-scoped session | fix C1, design 7.6 |
| BLD-16 | L3 | Make one publish test fail (a wrong expected answer) | No switch; the old build stays live; the failure is reported and audited | drawing 02 |
| BLD-17 | L3 | Rebuild a live scope | Queries are answered throughout; after the switch the old slot is freed and the old tables are kept as "previous" | design 7.6 |
| BLD-18 | L3 | Request a build for an earlier time pair | A temporary build in a spare slot; sources without an availability date are listed as left out; only structural tests ran | fix E4, decision D8 |
| BLD-19 | L3 | Request a build when no slot is free | Refused "try later" | design 7.6 |
| BLD-20 | L1 | The audit client fails; `opa` says no | No build is started | EP2 |
| BLD-21 | L1 | Switch on the extraction flag in a unit test | The step would call the gateway's local route; in the shipped settings the flag is off and the step is skipped | decision D9 |
| BLD-22 | L2 | Compute the per-view withheld count | It equals the number of rows the contract's terms would have selected without the wall filter, minus those selected | fix B5 |
| BLD-23 | L2 | Stop the builder in the middle of a build and start it again | The half-made schema is dropped; the request is claimed again; nothing half-made is ever live | EP2 |
| BLD-24 | L4 | From the builder, try to reach an agent, the portal, the internet | No route | design 7.2 |
| BLD-25 | L2 | Ranking and community results on a small fixture graph | Equal to results worked out by hand | drawing 01 step 3 |

### Neo4j replaces the virtual graph (drawing 07)

Written in branch 41; Branch names the branch that makes each case pass (the test code marks a case
"expected to fail until <branch>" before). The contract's structural tests are
`api/projection-builder.md` section 7: S1 to S6 on staging stay; their Neo4j form is S1n to S8n
(the drawing's "Suite -> what changes": S1/S2 become the Neo4j wall recount, S5-S8 the slot
refusals; test 26 two loads of one build). From branch 54 BLD-15 to BLD-19 run on the Neo4j pool,
the only pool.

| Id | Level | What is done | What must happen | Ties to | Branch |
|---|---|---|---|---|---|
| BLD-26 | L2 | Export a locked fixture build as its reader `r_<hex>` with the export plan | One CSV per `n_` and `e_` table and the `:Build` row, sorted by id; no `d_`, `score`, `reach_`, `chunk` or `tick_slice` file; decimals as scaled integers; the same build exported twice gives the same bytes; `export/_manifest.json` lists exactly the CSV files, each as `name` and `sha256`, and its SHA-256 is the assignment's `export.manifest_sha256` | contract 42; drawing 07 mapping table; integration of phase H (the supervisor read `_manifest.json` and `name`, the builder wrote `manifest.json` and `file`) | 44 |
| BLD-27 | L2 | A decimal beyond the 64-bit integer range once scaled (fixture) | The build fails `decimal_out_of_range`; nothing is left in `export/` | contract 43; review of revision 5, M2 | 44 |
| BLD-28 | L3 | **barrier (S1n, the Neo4j wall recount)**: a node and a relationship with a wall outside the scope put into the export by a test hook after S1 and S2 passed on staging | S1n counts 2; `publish_test_failed`; the old build stays live | contract 44; review of revision 5, M4 | 44 |
| BLD-29 | L3 | **barrier (S2n)**: a node with residency `US` in an EU build's export (test hook) | S2n counts 1; `publish_test_failed` | contract 45 | 44 |
| BLD-30 | L3 | S3n and S4n: a relationship file cut short; a `:Build` row whose `known_at` differs from `build_identity` (test hooks) | `publish_test_failed` each | contract 46 | 44 |
| BLD-31 | L3 | **barrier (S5n to S8n, the slot refusals)**: the build's session on another Neo4j slot; `_platform/write_probe`; another `build_id`; a body with Cypher text | 403 `slot_assignment_mismatch`; `write_refused = true`; 409 `build_identity_mismatch`; 422 `cypher_not_accepted` | contract 47 | 44 | Another slot that is loading, failed or draining refuses with 503 `slot_loading` or `slot_not_ready`: a refusal too (found at the Risk switch's gate: a second requested build loading on a spare failed the first one's S5n). A slot that serves another build of the same scope (the standing risk/eu-m001 build beside a requested one of eu-m001) refuses with 409 `build_identity_mismatch` at the supervisor's identity check: a refusal too (found at the Client switch's gate).
| BLD-32 | L3 | A platform test build published to a Neo4j spare (the plan's L3 check of branch 44) | export, membership record, load to `ready`, S1 to S6 and S1n to S8n pass, live with `slot_no`; `export/` deleted; probed through the supervisor | contract 41 | 44 |
| BLD-33 | L3 | The slot's load fails (an export file the importer refuses, test hook) | `slot_load_failed`; slot emptied; `export/` deleted; the old build stays live | contract 48 | 44 |
| BLD-34 | L2 | **barrier**: the builder and restrictions, with a restriction on `ISS-GL-0042` in force | the builder makes no call to `GET /v1/restrictions`; the build holds the issuer when the record does; its membership record lists it | contract 51; registry test 11 | 44 |
| BLD-35 | L3 | **determinism (the drawing's test 26)**: one build loaded twice, on two Neo4j slots | equal FastRP vectors on every node; equal Louvain, Leiden and WCC partitions, compared as partitions (fact 5 of branch 40: import with one thread) | contract 54; review of revision 5, M10 | 44 |
| BLD-38 | L3 | Rollback of a `previous` build onto a Neo4j slot | the previous schema is exported again and loaded; structural tests pass; `build.switched` with `rollback: true` | contract 52; drawing 07 (rollback needs a full reload) | 44 |
| BLD-39 | L3 | A Neo4j slot freed (switch, failure, expiry) | idle assignment; the slot's data volume, transaction logs and log files deleted; no JVM | contract 53 | 44 |
| BLD-40 | L1, L2, L3 | Question tests on a Neo4j slot before the publish of a standing build: every question of the agent's test form for the cell and scope through `POST /v1/run` (a decimal, an entity and the provenance columns; a traversal and an algorithm with `deny` []); one wrong expected value; one refused call; a requested build | values restored from scaled integers compare as numbers and the build goes live; a wrong answer or a refusal fails the publish (`publish_test_failed`, the question's id in the log, no value); a slot that stops answering is tried again, then `dependency_unavailable`; a requested build runs no question test | contract 55; an algorithm question holds the cell's algorithm lock (as `query-api`, 4.4) from before the call until the confirmed end, waits while another algorithm holds it, and a lock busy beyond 40 s gives `dependency_unavailable`; look-ups and traversals take no lock | 54 |
| BLD-41 | L2 | The build-test session on a Neo4j slot | audience `graph-slot` accepted; `ontop-slot` only within 900 s of the supervisor's start, then refused (ONT-45) | contract 56; plan branch 54 | 54 |
| BLD-42 | L2 | Logs and audit fields of a Neo4j publish | no Neo4j password, no exported value, no id of the membership record | contract 58 | 44 |

Removed in branch 54: BLD-36 (a standing build of a projection whose engine is `both`, in both
pools) and BLD-37 (a requested build per pool) - Ontop removed (branch 54).

## Test data

- Fixture record tables: rows for two mandates, one restricted list, no wall; marker values; the restated
  figure; the two-wall derived row; one document set shared by two agents.
- A fake registry, catalog, `opa`, audit client and embedding service for L1 and L2.

## How to run

```
docker compose build python-base
docker build --target test services/projection-builder
docker compose -f services/projection-builder/compose.test.yaml -p ifp-test-builder run --rm test
```

L2 starts two databases: one with the record role, one with the serving role.
