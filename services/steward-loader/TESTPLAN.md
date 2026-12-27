# steward-loader - test plan (branch 46)

The cases are those of `docs/test-plans/steward-loader.md` (STL-01 to STL-16) and `api/jobs.md`,
test plan cases 40 to 47.

| Level | How |
|---|---|
| L1 | `docker build -f services/steward-loader/Dockerfile --target test .` (pytest, a faked record database) |
| L2 | `sh services/neo4j-supervisor/steward/l2/run.sh`, phase `loader` (a real record database with the generated migrations and row-level security; the loader in-process as each role) |

| Case | Level | Test |
|---|---|---|
| STL-01 / jobs 40 the copy: one CSV per class and relation, sorted, headers, `stamp.json` last | L1 | `test_stl01_jobs40_a_first_copy_into_a`, `test_stl01_the_allwalls_copy_holds_the_quarantine`, `test_stl01_with_the_compilers_plan_decimals_are_scaled` |
| STL-01 decimals as scaled integers without the compiler's plan | L1 | `test_stl01_decimals_as_scaled_integers_without_the_plan` - **expected to fail until integration/phase-h** (`generated/graph/steward.export.json`, branch 43) |
| STL-02 / jobs 43 `current_user` of the other role: nothing written, exit 2 | L1, L2 | `test_stl02_jobs43_*`; L2 `test_stl09_*` |
| STL-03 / jobs 45 settings that do not go together: exit 2 | L1 | `test_stl03_jobs45_*`, `test_bad_settings_exit_2`, `test_a_missing_sub_path_is_exit_2` |
| STL-04 / jobs 42 the standby sub-path | L1 | `test_stl04_jobs42_the_standby` |
| STL-05 a crash while writing | L1 | `test_stl05_*` |
| STL-06 / jobs 41 nothing new: nothing written; a copy of an earlier day is renewed | L1, L2 | `test_stl06_*`; L2 `test_jobs41_*` |
| jobs 46 record-db down: exit 0, `copy_failed` | L1 | `test_jobs46_record_db_down` |
| jobs 47 logs hold no row value and no password | L1 | `test_jobs47_*` |
| STL-07 / jobs 44 the `steward_ro` copy holds no walled row, no marker, no quarantine | L2 | `test_stl07_jobs40_the_steward_ro_copy` |
| STL-08 the `steward_allwalls` copy holds them | L2 | `test_stl08_*` |
| STL-09 the `steward_ro` loader wired with the all-walls credential | L2 | `test_stl09_*` |
| STL-10 a row inserted while the loader reads | L2 | not run in branch 46 (the copy is one REPEATABLE READ snapshot by construction; `test_the_copy_reads_one_snapshot` checks the transaction at L1) |
| STL-11 to STL-13 | L3 | integration, test project with the profile `steward-neo4j` |
| STL-14 to STL-16 | L4 | integration / branch 53 |

Needed from outside this folder before L3: `volumes-init` must create `a/` and `b/` in
`<cell>-steward-ro-copy` and `<cell>-steward-allwalls-copy` (`api/jobs.md`, volumes table); until
then the loader exits 2 (`copy_volume_incomplete`).

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- CMP-56: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the steward export of the compiler: the compiler does not write `generated/graph/steward.export.json` yet (a gap of the product, not only of the tests; the loader runs without it, see the decimals row above). Needs the compiler's steward export, then its L1 test in `compiler/tests`.
- STL-11: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the first start with both loaders and the four instances, `steward-query` answering from `a`: needs an L3 in a test project (the loaders' L1s and the branch 53 start cover parts).
- STL-12: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): a second ingest loads `b`, which becomes `ready` and takes the new queries while `a` drains: needs an L3 with a second landing file.
- STL-13: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): after STL-12 the envelope's `known_at` is the new copy's `loaded_at`: needs the L3 of STL-12.
- STL-14: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): from each loader no route but `record-db-<cell>`: needs the loaders added to the route check of the barrier suite (`tests/wall/check.sh` part 2).
