# Test plan: parity (Ontop against Neo4j, one contract at a time)

Written in branch 41 (`docs/plan/delivery-plan.md`, phase H), before any code. The harness is built in
branch 45 `feat/access-query-api-neo4j` (folder `tests/parity/`, new); each switch branch (47, 49, 50, 51,
52) runs it for the contracts that read the builds it switches (step 3 of the switch procedure). The
harness goes in branch 54 with Ontop; its records stay in the agents' TESTPLANs.

Terms:

- **Parity**: every approved operation of a contract, run once on Ontop (`QUERY_ENGINE_<CONTRACT>=ontop`)
  and once on Neo4j (`QUERY_ENGINE_<CONTRACT>=neo4j`) over the **same build**, gives the same answer.
  During a switch each build of the switching agent is published to both pools (`slot_no` and
  `graph_slot_no`), so the two runs read one frozen build.
- **Expected answer**: the answer of `questions.yaml` (`generated-layout.md` 4.5), computed with SQL over
  the record and the staging schema of the build, never with either engine. Both engines are compared with
  it as well as with each other.
- Teams rewrite every template by hand as Cypher, so parity compares two hand-written queries. That is why
  every value is compared and nothing is loosened.

## What is compared

The harness calls the query API the way an agent does (REST, through `query-api-<cell>`,
`systems-query-<cell>` or `xregion-query-<cell>`, with a session the test obtains as the stack checks do)
and compares the two signed envelopes' bodies.

| Part of the envelope | Rule |
|---|---|
| `facts` | the same number, in the same order (ORDER BY compared exactly, decimals included); each fact's `statement`, `subject`, `values`, `provenance`, `marks` and `live` equal, byte for byte |
| decimals | compared as the strings the envelope carries (`"4.5"`, `"0.00"`): Ontop's decimal and Neo4j's scaled integer restored by `ifp_common.decimals` must give the same text at the column's fixed scale. No tolerance |
| `dateTime` values | the same UTC string with `Z` |
| `truncated`, `withheld`, `build`, `time_pair`, `operation.template_version` | equal |
| not compared | `envelope_id`, `issued_at`, `audit_ref`, the `fact_id` prefixes, `session_id`, `run_id`, `engine` (it names the engine), `versions.mapping` (the Ontop mapping and the label map differ by nature) |
| communities | compared as partitions: two answers are equal when they group the same member ids, whatever the community ids; the canonical id of a community is its smallest member id, so the named ids are equal too |

Parameters: every `expect.parameters` of the contract's `questions.yaml`, and for each operation the
extra sets the harness keeps in `tests/parity/cases/<contract>.yaml` (proposed file): a decimal parameter
at its boundary (a value equal to a stored value, one scale step either side), an id that does not exist
(both give `facts: []`), the largest `limit` (both truncate at the same row), and a parameter whose value
holds quotes and braces (both refuse it 422 `validation_failed` or treat it as a value; never a changed
query shape).

An operation that only Neo4j can answer (the kinds `traversal` and `algorithm`: reach, paths,
communities, similarity, branch 48) has no Ontop twin. It is compared with its fixed expected answers in
`questions.yaml` only, and two loads of one build must give the same answer (PAR-08).

## How to run

```
docker build -f tests/parity/Dockerfile --target test .           L1: the comparators (PAR-01 to PAR-04)*
sh tests/parity/check.sh <contract> [<contract> ...]              L3: against a running stack*
```

`check.sh` (proposed) needs a stack in which the contract's builds are live on both pools (the gate of
its switch branch, or a test project). It starts each query API instance once with the contract's engine
on `ontop` and once on `neo4j` (a Compose override of `QUERY_ENGINE_<CONTRACT>` only), asks every case,
writes one line per operation and value that differs, and exits 1 on any difference. It reads no store
directly and holds no Neo4j password.

## Cases

| Id | Level | What is done | What must happen | Branch |
|---|---|---|---|---|
| PAR-01 | L1 | Comparator unit tests: two envelopes that differ only in the fields not compared; in one decimal (`"4.5"` against `"4.50"`); in row order; in one provenance field | equal; different; different; different | 45 |
| PAR-02 | L1 | Partition comparator: two community answers with the same groups and other ids; with one member moved | equal; different | 45 |
| PAR-03 | L1 | Decimal restoration: scaled integers at scales 0, 1, 2 and 8, negative values, zero, the int64 limits | the same text as `ifp_common.decimals.fixed` on the decimal; outside the int64 range refused | 45 |
| PAR-04 | L1 | The harness refuses to compare two envelopes of different builds | refused with a message; exit 1 | 45 |
| PAR-05 | L2 | A fixture Cypher version of the slice template (`risk/factor_exposure_changes`) on a fixture build loaded on both engines | every value equal, in the order of `demo-world.md` 7.3 (MOMENTUM `-0.12` first, TERM `0.00` last), and equal to the expected answer | 45 |
| PAR-06 | L2 | A computed decimal (`sum` at one scale) and a decimal parameter compared with a property of scale 1, on the fixture build | equal on both engines; `avg` and `/` are refused by the compiler, so no such template exists | 45 |
| PAR-07 | L3 | With every `QUERY_ENGINE_<CONTRACT>=ontop`, the harness's own Ontop leg alone against the expected answers of every contract | every answer equal to its expected answer (the baseline every later switch compares with) | 45 |
| PAR-08 | L3 | Two loads of one build on two Neo4j slots (builder test 26): every operation of the contract on both | equal answers; communities equal as partitions; FastRP vectors equal (the import runs with `--threads=1`; measured, branch 40, fact 5) | 44 (embeddings and partitions), 48 (the graph operations) |
| PAR-10 | L3 | **Research** (`research`): its 12 operations on the builds of `eu-public` and `eu-rl01` | parity for all 12, and each equal to its expected answer; ARS-11 (`issuer_suppliers_of_suppliers`) stays a look-up whose middle nodes are not filtered, on both engines | 47 |
| PAR-11 | L3 | **Risk** (`risk`): its 5 operations on the builds of `eu-m001` and `eu-m002` | parity for every decimal column (factor exposures at scale 2, weights at scale 1), for ORDER BY on decimals, and for `holding_totals`' comparison `weight_pct >= 3.0` | 49 |
| PAR-12 | L3 | `holding_totals` as `xregion-query` runs it (`QUERY_ENGINE_RISK` on both instances), in an ordinary and in a cross-region session | parity; every row has `group_size`; groups below `caps.xregion_min_group_size` dropped on both engines alike | 49 |
| PAR-13 | L3 | **Client** (`client`): its 5 operations on the builds of `eu-m001` and `eu-m002` | parity for all 5 | 50 |
| PAR-14 | L3 | **Trading** (`trading`): its 4 operations on the build of `eu-m001`. `latest_value` (live database) and `series_at` (build tables) do not use a slot and are left out | parity for all 4 | 51 |
| PAR-15 | L3 | **Ops** (`ops`): its 7 operations on the build of `eu-public` | parity for all 7, the counts of the view (`fund_count`, `instrument_count`) included | 52 |
| PAR-16 | L3 | **The sample system** (`sys-sample-dashboard`, on `systems-query`, the Ops projection and build): its 2 operations | parity for both; `QUERY_ENGINE_SYS_SAMPLE_DASHBOARD` switches with `QUERY_ENGINE_OPS` | 52 |
| PAR-17 | L3 | Research's graph operations (reach, paths, communities, similarity by neighbours and by embedding); each algorithm run as the supervisor runs it: the size-rule count, then the projection where there is one (none for `jaccard` and `cosine`, stream-only), then the stream | equal to the fixed expected answers of `questions.yaml`; communities as partitions; no Ontop twin; the two similarities pass their size rule | 48 |
| PAR-18 | L3 | Each switch branch again from a clean start (step 6 of the switch procedure) | the same results as at the gate | 47, 49, 50, 51, 52 |

The US cell runs from the same template; parity is run on EU (plan rule 6).

## The suites run again at every switch

Drawing 07's "Suite -> what changes" row "Contract, ONT, DBO, browser, e2e, LLC-05, LLC-10": with the
switching contracts on Neo4j (`QUERY_ENGINE_<CONTRACT>=neo4j` in the branch's stack), step 4 of the switch
procedure runs these existing suites unchanged, and step 6 runs them again from a clean start. They are
not new tests; this table says which branch runs which and what must hold.

| Id | Level | Suite | Must hold | Branch |
|---|---|---|---|---|
| PAR-19 | L4 | The barrier suite with the hostile agent, `sh tests/wall/check.sh --hostile` (with its Neo4j parts, `tests/wall/TESTPLAN.md`) | every part green, the Neo4j parts no longer expected to fail | 47, 49, 50, 51, 52 |
| PAR-20 | L4 | `contract-tests` (QRY-27 on `sys-sample-dashboard` from 52) | green | 47, 49, 50, 51, 52 |
| PAR-21 | L4 | ONT-19, ONT-21 and ONT-23 on the Neo4j pool (`docs/test-plans/neo4j-supervisor.md`) | refused as written | 47, 49, 50, 51, 52 |
| PAR-22 | L4 | The DBO checks, `portal/api/checks/stack_dbo.sh` | green | 47, 49, 50, 51, 52 |
| PAR-23 | L4 | The browser suites: `e2e`, `slice_browser.sh`, `history_browser.sh`, `s1_browser.sh` | green | 47, 49, 50, 51, 52 |
| PAR-24 | L4 | The switching agent's L4 test questions (`questions.yaml`) | the owner's marks met | 47, 49, 50, 51, 52 |
| PAR-25 | L4 | WEB-14 and ART-44 (builds on request) on both pools | "Build one" works for an agent on either engine; ART-44 refused at the per-person cap or 503 `no_free_slot`, never the spares exhausted | 47, 49, 50, 51, 52 |
| PAR-26 | L4 | LLC-05 and LLC-10 on the default route (`tests/local-model/`) | warm answers within the 30 s mark (measured target); LLC-10 as written | 47, 49, 50, 51, 52 |

## Where the results go

Each switch branch records the parity results of its contracts, with the date and the build ids, in the
agent's TESTPLAN (`agents/research/TESTPLAN.md`, `agents/risk/TESTPLAN.md`, `agents/client/TESTPLAN.md`,
`agents/trading/TESTPLAN.md`, `agents/ops/TESTPLAN.md`; the sample system in `systems/TESTPLAN.md`): per
operation "equal" or the first difference. A difference stops the switch: the contract stays on Ontop until
the rewrite is fixed and read again by a reader from another team.

\* Not built yet: the harness comes in branch 45.
