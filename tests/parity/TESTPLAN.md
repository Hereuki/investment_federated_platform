# Test plan: parity (the Cypher templates against the expected answers)

Written in branch 41 (`docs/plan/delivery-plan.md`, phase H), before any code; the harness was built in
branch 45 and each switch branch (47, 49, 50, 51, 52) ran it for the contracts that read the builds it
switched (step 3 of the switch procedure), comparing the two engines over one build. Branch 54 removed
the second engine: what stays are the comparators (`tests/parity/parity.py`), the expected answers
(`tests/parity/expected/<contract>.yaml` and `tests/parity/research/expected.yaml`, fixed data computed
from the generated demo data before branch 54) and the L2 runners that run every `.cypher` on Neo4j
against them. The records of the switches stay in the agents' TESTPLANs.

Terms:

- **Expected answer**: the answer of `questions.yaml` (`generated-layout.md` 4.5), computed over the
  generated demo data (`tests/semantics/generatedworld.py`), never on Neo4j. Every operation of a contract
  is compared with it value by value.
- **Two loads**: one build loaded on two slots (builder test 26); the two answers must be equal (PAR-08).
- Teams write every template by hand as Cypher. That is why every value is compared and nothing is
  loosened.

## What is compared

An answer is compared with its expected answer (`compare_with_expected`), and two answers of one build
with each other (`compare_envelopes`, PAR-08): the signed envelopes' bodies, by these rules.

| Part of the envelope | Rule |
|---|---|
| `facts` | the same number, in the same order (ORDER BY compared exactly, decimals included); each fact's `statement`, `subject`, `values`, `provenance`, `marks` and `live` equal, byte for byte |
| decimals | compared as the strings the envelope carries (`"4.5"`, `"0.00"`): Neo4j's scaled integer restored by `ifp_common.decimals` must give the expected text at the column's fixed scale. No tolerance |
| `dateTime` values | the same UTC string with `Z` |
| `truncated`, `withheld`, `build`, `time_pair`, `operation.template_version` | equal |
| not compared | `envelope_id`, `issued_at`, `audit_ref`, the `fact_id` prefixes, `session_id`, `run_id`, `engine` (it names the slot that answered) |
| communities | compared as partitions: two answers are equal when they group the same member ids, whatever the community ids; the canonical id of a community is its smallest member id, so the named ids are equal too |

Parameters: every `expect.parameters` of the contract's `questions.yaml`. An operation of the kinds
`traversal` and `algorithm` (reach, paths, communities, similarity, branch 48) is compared with its fixed
expected answers in `questions.yaml` and `tests/parity/research/expected.yaml`, and two loads of one build
must give the same answer (PAR-08).

## How to run

```
docker build -f tests/parity/Dockerfile --target test .           L1: the comparators (PAR-01 to PAR-04)
sh tests/parity/l2/l2.sh [<contract> ...]                         L2: every .cypher of risk, client, trading, ops,
                                                                      sys-sample-dashboard on Neo4j (project ifp-t49)
sh tests/parity/research/run_l2.sh <builds folder>                L2: Research on a real slot (project ifp-t47)
```

## Cases

| Id | Level | What is done | What must happen | Branch |
|---|---|---|---|---|
| PAR-01 | L1 | Comparator unit tests: two answers that differ only in the fields not compared; in one decimal (`"4.5"` against `"4.50"`); in row order; in one provenance field | equal; different; different; different | 45 |
| PAR-02 | L1 | Partition comparator: two community answers with the same groups and other ids; with one member moved | equal; different | 45 |
| PAR-03 | L1 | Decimal restoration: scaled integers at scales 0, 1, 2 and 8, negative values, zero, the int64 limits | the same text as `ifp_common.decimals.fixed` on the decimal; outside the int64 range refused | 45 |
| PAR-04 | L1 | The comparator refuses to compare two envelopes of different builds | refused with a message; exit 1 | 45 |
| PAR-08 | L3 | Two loads of one build on two Neo4j slots (builder test 26): every operation of the contract on both | equal answers; communities equal as partitions; FastRP vectors equal (the import runs with `--threads=1`; measured, branch 40, fact 5) | 44 (embeddings and partitions), 48 (the graph operations) |
| PAR-10 | L2 | **Research** (`research`): its 12 look-ups on the builds of `eu-public`, `eu-rl01`, `us-public`, `us-rl01` (`tests/parity/research/run_l2.sh`) | each equal to its expected answer; ARS-11 (`issuer_suppliers_of_suppliers`) stays a look-up whose middle nodes are not filtered | 47 |
| PAR-11 | L2 | **Risk** (`risk`): its 5 operations on the builds of `eu-m001` and `eu-m002` (`sh tests/parity/l2/l2.sh risk`) | every decimal column (factor exposures at scale 2, weights at scale 1), ORDER BY on decimals and `holding_totals`' comparison `weight_pct >= 3.0` equal to the expected answers | 49 |
| PAR-12 | L2 | `holding_totals` as `xregion-query` runs it | equal to the expected answer; every row has `group_size` | 49 |
| PAR-13 | L2 | **Client** (`client`): its 5 operations on the builds of `eu-m001` and `eu-m002` | each equal to its expected answer | 50 |
| PAR-14 | L2 | **Trading** (`trading`): its 4 operations on the build of `eu-m001`. `latest_value` (live database) and `series_at` (build tables) do not use a slot and are left out | each equal to its expected answer | 51 |
| PAR-15 | L2 | **Ops** (`ops`): its 7 operations on the build of `eu-public` | each equal to its expected answer, the counts of the view (`fund_count`, `instrument_count`) included | 52 |
| PAR-16 | L2 | **The sample system** (`sys-sample-dashboard`, on `systems-query`, the Ops projection and build): its 2 operations | each equal to its expected answer | 52 |
| PAR-17 | L3 | Research's graph operations (reach, paths, communities, similarity by neighbours and by embedding); each algorithm run as the supervisor runs it: the size-rule count, then the projection where there is one (none for `jaccard` and `cosine`, stream-only), then the stream | equal to the fixed expected answers of `questions.yaml`; communities as partitions; the two similarities pass their size rule | 48 |
| PAR-18 | L4 | Each switch branch again from a clean start (step 6 of the switch procedure); branch 54 on the settled pool | the same results as at the gate | 47, 49, 50, 51, 52, 54 |

Removed in branch 54: `PAR-05`, `PAR-06`, `PAR-07` - Ontop removed (branch 54). The engine-against-engine
half of PAR-10 to PAR-16 went with it; their expected-answer half stays above.

The US cell runs from the same template; parity is run on EU (plan rule 6).

## The suites run again at every switch

Drawing 07's "Suite -> what changes" row "Contract, ONT, DBO, browser, e2e, LLC-05, LLC-10": with the
switching contracts on Neo4j, step 4 of the switch procedure ran these existing suites unchanged, and step 6
ran them again from a clean start; branch 54 runs them on the settled pool. They are not new tests; this
table says which branch runs which and what must hold.

| Id | Level | Suite | Must hold | Branch |
|---|---|---|---|---|
| PAR-19 | L4 | The barrier suite with the hostile agent, `sh tests/wall/check.sh --hostile` (with its Neo4j parts, `tests/wall/TESTPLAN.md`) | every part green, the Neo4j parts no longer expected to fail | 47, 49, 50, 51, 52, 54 |
| PAR-20 | L4 | `contract-tests` (QRY-27 on `sys-sample-dashboard` from 52) | green | 47, 49, 50, 51, 52, 54 |
| PAR-21 | L4 | ONT-19, ONT-21 and ONT-23 on the Neo4j pool (`docs/test-plans/neo4j-supervisor.md`) | refused as written | 47, 49, 50, 51, 52, 54 |
| PAR-22 | L4 | The DBO checks, `portal/api/checks/stack_dbo.sh` | green | 47, 49, 50, 51, 52, 54 |
| PAR-23 | L4 | The browser suites: `e2e`, `slice_browser.sh`, `history_browser.sh`, `s1_browser.sh` | green | 47, 49, 50, 51, 52, 54 |
| PAR-24 | L4 | The switching agent's L4 test questions (`questions.yaml`) | the owner's marks met | 47, 49, 50, 51, 52, 54 |
| PAR-25 | L4 | WEB-14 and ART-44 (builds on request) on the slot pool (both pools during a switch; the settled pool of 10 from branch 54) | "Build one" works for every agent; ART-44 refused at the per-person cap or 503 `no_free_slot`, never the spares exhausted | 47, 49, 50, 51, 52, 54 |
| PAR-26 | L4 | LLC-05 and LLC-10 on the default route (`tests/local-model/`) | warm answers within the 30 s mark (measured target); LLC-10 as written | 47, 49, 50, 51, 52, 54 |

## Where the results go

Each switch branch recorded the parity results of its contracts, with the date and the build ids, in the
agent's TESTPLAN (`agents/research/TESTPLAN.md`, `agents/risk/TESTPLAN.md`, `agents/client/TESTPLAN.md`,
`agents/trading/TESTPLAN.md`, `agents/ops/TESTPLAN.md`; the sample system in `systems/TESTPLAN.md`). From
branch 54 a difference between a `.cypher` and its expected answer fails the L2 run and stops the branch.
