# Test plan: tick-ingest (and the live database server)

Full plans: `docs/test-plans/tick-ingest.md` (TIN), `docs/test-plans/db-live.md` (DBL); contract
cases: `docs/contracts/api/stream.md`, section 8 (cases 7 to 21). Built in branch 30.

State: L1 run and passing (143 tests). L2 passes (integration of phase D: all steps ok, 278 s;
tick-ingest 52 MiB of 128, live-db 28 of 128, kafka 335 of 512). L3 and L4 run on the running
platform and are **not run yet - integration** (full stack).

## L1 - `docker build -f services/tick-ingest/Dockerfile --target test .`

The stream loop runs with stand-ins for its five parts (`tests/conftest.py`); the rules run on the
real generated files and `seedlib` of the image.

| Case | Test | Result |
|---|---|---|
| case 7, TIN-01: 25 good ticks: rows with residency, source, receipt time, window id; six latest values (the last per series by event time); one `tick.window` with the counts; offsets committed | `test_stream.py::test_case_7_*`, `test_tin01_*` | pass |
| case 8: the planted bad tick quarantined `shape_violation`, nothing else changes | `test_case_8_*`, `test_messages.py::test_case_8_*` | pass |
| case 9: no `walls`: `missing_wall_tag`, never public; walls not a list | `test_messages.py::test_case_9_*`, `test_walls_that_are_not_a_list_*` | pass |
| case 10: an unregistered wall (also another cell's): `unknown_wall` | `test_case_10_*` | pass |
| case 11: not JSON: `shape_violation` (payload `{"raw": ...}`); one hour ahead: `bad_time` | `test_case_11_*` | pass |
| rules 1, 3, 4 in detail; the first failure decides; tags sorted and unique | `test_messages.py` | pass |
| TIN-04: a malformed tick and an unknown instrument: not written, counted as rejected | `test_tin04_*` (both files) | pass |
| TIN-05: the mark carries its wall | `test_tin05_*` | pass |
| case 12, TIN-02: the same messages twice (and twice in one window): nothing new, duplicates counted | `test_case_12_*`, `test_tin02_*` | pass |
| case 13, TIN-03: an older tick after a newer one: both in history, the newer stays latest | `test_case_13_*` | pass |
| case 14, TIN-09: audit down: rolled back, nothing read meanwhile, one idempotency key, stored once after; pause 1 s doubling to 10 s; offsets wait; `/readyz` not ready | `test_case_14_*`, `test_the_audit_pause_*`, `test_offsets_are_not_committed_*`, `test_start.py::test_tin09_*` | pass |
| record-db down: the window is tried again | `test_record_db_down_*` | pass |
| case 15, TIN-07: a crash after the record commit: read again, nothing twice, latest right | `test_case_15_*` | pass |
| case 16: live-db down: history committed, offsets wait until the latest values are written | `test_case_16_*` | pass |
| a tick the database refuses goes to the quarantine, not to live-db | `test_a_tick_the_database_refuses_*` | pass |
| TIN-08: one window of 500: one event | `test_tin08_*` | pass |
| freshness every period; a failure does not stop the stream; `ctl.wall` read again every 60 s | `test_freshness_*`, `test_a_failed_freshness_*`, `test_ctl_wall_*` | pass |
| case 21: logs and audit fields hold no tick value | `test_case_21_*` | pass |
| case 20 (start): migrations with the walls and region, then `ctl.wall`; `release.loaded` before the first window; empty `ctl.wall`, no key, a live-db of another region stop the start | `test_start.py::test_start_*`, `test_release_loaded_*` | pass |
| health: `/healthz`, `/readyz` with the four checks, each going false; other paths 404 | `test_start.py` | pass |
| the consumer settings, window by size and time, receipt time, committed offset = last + 1; the audit and catalog calls; the database refusal mapping; the migration's policies and grants | `test_parts.py` | pass |
| settings, generated files (an unknown check kind, a missing plan stop the start; the US cell reads its own walls) | `test_start.py` | pass |

## L2 - `services/tick-ingest/checks/l2.sh` (project `ifp-t30`)

The real broker, record-db (prepared as ingest-batch leaves it), live-db, stand-ins of audit-service
and catalog-api (`l2/fake_control.py`), the image under test as the platform runs it.

| Case | Where | Result |
|---|---|---|
| DBL-03: not ready during the first start, then healthy | step 0 | pass (integration of phase D) |
| case 20: `release.loaded`; migrations applied once; `live.wall`, `live.cell`; `/readyz` | step 1, `test_case20_*` | pass (integration of phase D) |
| case 7, TIN-01 (25 and 1,000 ticks), TIN-05 | `test_case7_*`, `test_tin01_*` | pass (integration of phase D) |
| cases 8 to 11, TIN-04 | `test_case8_*` to `test_case11_*`, `test_tin04_*` | pass (integration of phase D) |
| case 12, TIN-02; case 13, TIN-03; TIN-08 | `test_case12_*`, `test_case13_*`, `test_tin08_*` | pass (integration of phase D) |
| TIN-06: a US tick refused by the database | `test_tin06_*` | pass (integration of phase D) |
| TIN-10, case 18: `tick_writer` cannot change history or read build sources | `test_tin10_*` | pass (integration of phase D) |
| DBL-01, DBL-04, DBL-05 (version) | `test_dbl01_*`, `test_dbl04_*`, `test_dbl05_*` | pass (integration of phase D) |
| DBL-06 to DBL-08, case 17: no setting no row; `{}`; `{M-EU-001}`; the M-EU-002 row hidden | `test_dbl06_*` to `test_dbl08_*` | pass (integration of phase D) |
| DBL-09, case 18: the reader cannot write or switch the filter off; the writer cannot change the wall list or region | `test_dbl09_*` | pass (integration of phase D) |
| DBL-10: newer stays when an older follows (upsert and plain update) | `test_dbl10_*` | pass (integration of phase D) |
| DBL-11: walls NULL, other residency, unknown wall, unsorted walls, other source refused | `test_dbl11_*` | pass (integration of phase D) |
| freshness reported to catalog-api | `test_freshness_*` | pass (integration of phase D) |
| case 14, TIN-09: audit down, then back | step 3 | pass (integration of phase D) |
| case 16: live-db down, then back | step 4 | pass (integration of phase D) |
| case 15, TIN-07: killed after the record commit | step 5 | pass (integration of phase D) |
| TIN-14: the broker restarted | step 6 | pass (integration of phase D) |
| case 20, DBL-02: restarts; migrations once; first-start scripts once | step 7 | pass (integration of phase D) |
| case 21, TIN-15 (logs); DBL-05 (128 MiB, never killed for memory) | step 8 | pass (integration of phase D) |

## L3 - `sh services/tick-ingest/checks/l3.sh` (on the running platform)

| Case | Step | Result |
|---|---|---|
| TRP-07: what tick-ingest read over a replay's offsets is what it sent | 3, 4 | pass (integration of phase D, `ifp-main`, stub: 604 of 604 read; rejected 3, duplicate 1, stored 600) |
| TIN-13: a replay "as fast as possible": every series complete and in event-time order in `ts.tick`; latest values = the run's last ticks | 5 | pass (integration of phase D; the whole L3 run 84 s, 33 checks ok) |

## L4 - `sh services/tick-ingest/checks/stack_check.sh` (on the running platform, EU)

| Case | Step | Result |
|---|---|---|
| TIN-11, case 19: no route to `serving-db-eu` or any Ontop slot | 1 | pass (integration of phase D) |
| DBL-12, DBL-13: nobody else reaches live-db; the live network holds three containers | 1 | pass (integration of phase D) |
| case 17 on the platform (live_reader by wall setting) | 2 | pass (integration of phase D) |
| TIN-12, QRY-16, QRY-17, ATR-06, the cross-service case (43.38 to 53.02, at most 60 s old) | 3 | pass (integration of phase D) |
| ATR-04, ATR-05 | 4 | ATR-04 pass; ATR-05 "no live value" pass; ATR-05 "the price from `series_at` at that date" xfail on the stub route (integration of phase D): without "Build one" the turn ends `no_build_for_time_pair` (fix E4); with it the temporary build goes live and the stub follows the routing entry of the latest price (`latest_value`, trading-q3), refused `live_needs_latest`. Choosing closing prices for an earlier date is the instructions' rule, which only a real model follows. Branch 37, with the real local model and "Build one" (`ONLY_ATR05_BUILD=1`, 24 s): the temporary build went live, the turn ended refused `live_needs_latest`, operations `latest_value`, no live value: the local route plans in `guided` mode (the routing entry chooses the operation, not the model), so the series_at half stays xfail - an open point for the owner (`docs/design/left-out.md` 6) |
| DBL-14 | 5 | pass (integration of phase D) |
| ATR-07 | 6 | pass (integration of phase D: the old value is labelled not fresh) |
| ATR-08: series_at for a week of EOD-INS-GL-0001 equals the record at the build's cut-off; ticks received after the cut-off are absent from the build; TIN-15 on the platform; memory | 7 | pass (integration of phase D, its first real run: 5 points of 2026-12-12..18 equal the record at the cut-off; 2,050 ticks after the cut-off, 0 in the build; usage after the run tick-ingest-eu 60 MiB of 128, tick-replay-eu 38 of 64, live-db-eu 34 of 128, kafka-eu 378 of 512, none killed). The whole L4 run 202 s, 56 ok, 1 xfail (ATR-05 above) |

The checks start a stopped container with `docker start`, not `docker compose start`: Compose
(v5) refuses the latter for every service of the project ("no such service: image-<name>"),
because each service depends on its image builder, which has scale 0.

The US containers (`tick-ingest-us`, `live-db-us`, `kafka-us`) keep their definitions; nothing
US-specific is built or checked (EU-only scope).
