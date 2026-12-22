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
