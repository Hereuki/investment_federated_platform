# Test plan: tick-replay

Full plan: `docs/test-plans/tick-replay.md`; contract cases: `docs/contracts/api/stream.md`, section 8
(cases 1 to 6). Built in branch 30.

## L1 - `docker build -f services/tick-replay/Dockerfile --target test .`

The replay runs on a fake clock against a stand-in broker (`tests/conftest.py`); the generator is
the real one of the image.

| Case | Test | Result |
|---|---|---|
| TRP-01: 1,000 ticks into a fake producer: 1,000 messages in non-decreasing event time, each of the message schema | `test_replay.py::test_trp01_*` | pass |
| TRP-02: speed x10 on a 60-second span takes about 6 seconds | `test_trp02_*` | pass |
| TRP-03: two runs with the same seed are identical | `test_trp03_*` | pass |
| TRP-04: the awkward cases (late, repeated, unknown instrument, malformed) sent once each and reported; off by default | `test_trp04_*`, `test_the_awkward_cases_are_off_by_default` | pass |
| TRP-05, case 6: broker unreachable for 5 s: not ready, then ready; no tick lost (no gap in `seq`); pause 1 s doubling to 10 s | `test_trp05_*`, `test_the_retry_pause_*` | pass |
| TRP-06: `/healthz` 200 (also before the broker answers), `/readyz` follows the last send, other paths 404 | `test_start.py::test_trp06_*` | pass |
| TRP-09: no tag of tick-ingest in any message (see "Choices" in README.md for the walls) | `test_trp09_*` | pass |
| case 1: 60 ticks at rate 5: six series round-robin, about 12 s, values within their bounds, walls `[]` / `["M-EU-001"]` | `test_case_1_*` | pass |
| case 2: the 50th tick is `-1` on `TICK-INS-GL-0002` | `test_case_2_*` | pass |
| case 3: after a restart every series has a greater `seq`; `seq` grows by one per series | `test_case_3_*`, `test_seq_grows_*` | pass |
| case 4: the key is the series id | `test_case_4_*` | pass |
| case 5: the topic has 1 partition and 24 h retention; a second start does not fail | `test_kafka_out.py::test_case_5_*` | pass |
| case 6: broker down at start: the process stays up and publishes once it answers | `test_start.py::test_case_6_*` | pass |
| the producer settings (acks all, idempotence, linger 50 ms); an undelivered message is purged | `test_kafka_out.py` | pass |
| settings: each required one named when missing; plain message; another `IFP_SERVICE` refused; rate not negative | `test_start.py` | pass |
| rate 0 publishes nothing; the report holds counts only | `test_rate_0_*`, `test_the_report_*` | pass |

## L3 - `sh services/tick-ingest/checks/l3.sh` (on the running platform)

| Case | Step | Result |
|---|---|---|
| TRP-07: a replay into the real broker with the consumer running: what tick-ingest read over those offsets equals what was sent; rejected = planted bad tick, unknown instrument, malformed message; duplicate = the repeated tick | 3, 4 | not run yet - integration |

## L4 - `sh services/tick-ingest/checks/stack_check.sh`

| Case | Step | Result |
|---|---|---|
| TRP-08: from tick-replay-eu no route to record-db, live-db, serving-db, the internet (kafka-eu reachable as the control) | 1 | not run yet - integration |

The US container (`tick-replay-us`) keeps its definition; nothing US-specific is checked
(EU-only scope).
