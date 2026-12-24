# Test plan: ifp/ontop

Where each case of `docs/test-plans/ontop-supervisor.md` (ONT-*) and of the contract
(`docs/contracts/api/ontop-supervisor.md`, section 9, "c1" to "c28") is tested. A test's name
starts with the cases it proves (`test_ont06_c11_...`).

## How to run

From the repository root; only Docker is needed.

```
docker build -f deploy/images/ontop/Dockerfile --target test .     L1
sh deploy/images/ontop/l2/run.sh                                   L2 (or: powershell -File deploy/images/ontop/l2/run.ps1)
```

- **L1**: `services/ontop-supervisor/tests/test_supervisor.py`, standard library `unittest`, run
  inside the image while the stage `test` is built. The Java child is replaced by
  `tests/fake_ontop.py`, which answers on a loopback port as Ontop would.
- **L2**: `deploy/images/ontop/l2/tests/` (pytest) in the throw-away Compose project
  `deploy/images/ontop/compose.test.yaml` (project `ifp-t14`): real Ontop 5.5.0 in slot and
  steward containers hardened as in the cell, the real `ifp/postgres` serving and record
  databases with their first-start scripts, the real `volumes-init` and `keys-init`, the
  fixture loader `l2/tests/fixture.py`, and Ontop in development mode for the fall-back
  (`ontop-dev-eu`, never in the cell). `run.sh` also reads the slot's cgroup memory peak (ONT-17)
  and removes the project with its volumes. No port is published; the network is internal.

The fixture (test plan, "Test data"): build A (Risk, `eu-m001`, four factor exposures, a fund
with two holdings, 200 padding holdings), build B (Risk, `eu-m002`, other rows and a marker), one
build per other contract (CMP-16), each made as the builder makes it (`builder` creates the
schema from `generated/builder/<projection>.plan.json`, `ctl.lock_build` hands it over and makes
the reader); the generated record migrations and three record rows (no wall, behind a wall, one
in the quarantine). Keys come from `keys-init`; tokens are signed in the test with the key files
of `query-api`, `projection-builder`, `steward-query` and `session-service`.

## The cases

| Case | Level | Test |
|---|---|---|
| ONT-01 | L1 | `test_ont01_a_matching_call_is_forwarded_and_the_answer_returned_unchanged`, `test_ont01_every_allowed_caller_of_a_slot_is_admitted` |
| ONT-02 | L1 | `test_ont02_c07_another_wall_scope_another_agent_another_region_are_refused`, `test_ont02_a_slot_assigned_to_another_region_never_serves` |
| ONT-03 | L1 | `test_ont03_c04_c05_assertion_refusals` (none, empty, expired, replayed, wrong audience, other cell, wrong path; callers not on the list: an agent, `ask-service`, `steward-query`, `tick-ingest`, another slot) |
| ONT-04 | L1 | `test_ont04_c06_session_refusals` |
| ONT-05 | L1 | `test_ont05_c23_all_walls_needs_an_approved_claim_still_in_force`; L2 `test_c22_c23_steward_endpoints_refuse_what_they_must` |
| ONT-06 | L1 | `test_ont06_c11_a_renamed_file_stops_and_starts_the_child_once` |
| ONT-07 | L1 | `test_ont07_c14_a_half_written_temporary_file_is_ignored` |
| ONT-08 | L1 | `test_ont08_c01_no_assignment_means_idle_and_no_java`; L2 `test_c12_an_idle_generation_stops_java_and_the_connections`. In the stack: checked at merge time (all 10 slots per cell idle, no Java) |
| ONT-09 | L1 | `test_ont09_c18_a_child_that_dies_is_reported_and_started_again`, `test_ont09_repeated_failure_stays_unhealthy_with_a_reason_and_backs_off` |
| ONT-10 | L2 | `test_ont10_the_slice_template_returns_the_sql_computed_rows` (the slice check) |
| ONT-11 | L2 | `test_ont11_the_sql_runs_as_the_builds_reader` (every connection of the slot in `pg_stat_activity`, by its application name, is the build's reader), `test_ont11_the_reader_is_read_only_and_cannot_change_its_build` |
| ONT-12 | L2 | `test_ont12_the_reader_of_build_a_cannot_read_build_b`, `test_ont12_a_slot_on_build_a_returns_no_row_of_build_b_even_when_its_mapping_names_b` |
| ONT-13 | L2 | `test_ont13_c11_repointing_from_a_to_b_serves_b_and_closes_the_earlier_connections` |
| ONT-14 | L1, L2 | L1 `test_c20_updates_and_construct_never_reach_ontop`, `test_ontop_paths_and_unknown_paths_are_not_served`; L2 `test_ont14_updates_and_development_endpoints_are_refused` |
| ONT-15 | L2 | `test_ont15_the_sql_of_a_template_gives_the_same_rows_when_run_directly` (development mode, as the compiler's `--translate` would use it; contract 10.2) |
| ONT-16 | L2 | `test_ont16_more_than_4_parallel_queries_queue_and_the_database_sees_at_most_4` |
| ONT-17 | L2 | `test_ont17_fifty_queries_in_a_row_keep_the_slot_serving`, then `run.sh` reads `memory.peak` of the slot's cgroup and its OOM flag |
| ONT-18 | L2 | `test_ont18_c25_ontop_steward_sees_only_rows_behind_no_wall` |
| ONT-19 to ONT-23 | L4 | not here: the cell's networks (branch of the L4 suites). L2 checks part of ONT-19: `test_c19_ontops_own_port_is_closed_from_outside` |
| ONT-21 | L4 | branch 39: `services/query-api/checks/ont21_check.sh` (with `ont21_check.py`): the registry's live entry of the Risk view of eu-m001 pointed at eu-m002's build and slot (no fact, nothing of M-EU-002, `build_identity_alarm` form `sql`), then at eu-m001's build on eu-m002's slot (B's supervisor refuses A's session, `admission_refused` `slot_assignment_mismatch`; the alarm form `slot`); rows written back, answered again, audit verify. Written, not run: it needs the full stack (the gate) |
| ONT-24 | L1 | `test_ont24_the_base_image_is_referenced_by_fingerprint`, `test_ont24_the_accepted_alerts_are_listed` |
| ONT-25 | L2 | `test_ont25_quotes_and_braces_stay_a_literal_and_the_query_keeps_its_shape` |
| CMP-16 | L2 | `l2/tests/test_cmp16.py`: every contract's generated mapping (research, risk, client, trading, ops, sys-sample-dashboard) loads and answers all its graph templates |
| CMP-17 | L2 | `l2/tests/test_cmp17.py` (branch 31): both steward endpoints start with the generated lenses and answer; every unique and not-null key of `ontop/steward/lenses.json` holds in the `stw` views (read as `steward_allwalls`); a class view is keyed by `id`, a relation view by `src_id`, `dst_id` | pass (integration of phase D: 76 passed; ONT-17 peak 354 MiB of 1,024) |

Contract cases (section 9) not named above: c02 `test_c02_a_valid_assignment_starts_the_child_with_the_substituted_mapping`
(also: files mode 0600, heap and loopback, no development mode, the pool settings); c08
`test_c08_a_steward_session_on_a_slot_is_refused`; c09 `test_c09_...`; c10 `test_c10_...`; c11 body
shape `test_c11_body_shape_and_sizes`; c12 `test_c12_...` (L1 and L2); c13 `test_c13_...`; c15
`test_c15_...`; c16 L1 and L2 `test_c16_...`; c17 `test_c17_...`; c20 `test_c20_...`; c21
`test_c21_...`; c22 L1 and L2; c24 L2 `test_c24_...`; c26 `test_c26_wrong_settings_are_refused`;
c27 `test_c27_...`; c28 `test_c28_logs_hold_no_query_text_no_password_no_token`. Also: a result
above the limit (413), a child that never listens (`start_timeout`), the probe repeated while
ready, a removed file, the record-database check before a steward Java start, exit code 64 for a
wrong setting, the wait for `keys.json` and exit code 0 on SIGTERM, the image (driver, user,
baked files, pinned Python, no health check script).

## Not tested here

- ONT-19 to ONT-23 (L4, the cell's networks and the default start).
- The US cell: the same image and code; its own keys and assignments were not run.
- The arm64 image*.
- Case 24 in full: the generated steward mapping has no term for the quarantine, so
  `stw.rejected_record` is read in SQL as the two roles (allowed for `steward_allwalls`, refused
  for `steward_ro`), not through Ontop.

\* Not run.
