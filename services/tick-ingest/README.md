# tick-ingest

The image `ifp/tick-ingest`: container `tick-ingest-<cell>`, **EP1 for ticks**. It reads the tick
topic, checks and tags every tick exactly as batch ingestion tags rows, appends it to the tick
history `ts.tick` in `record-db`, and keeps the newest value per series in `live.latest_value` in
`live-db`, a small database of its own under row-level security. Contract:
`docs/contracts/api/stream.md`, sections 3, 4, 6 and 7; `docs/contracts/data-model.md` 2.6, 2.7 and 4.
Built in branch 30.

## Start-up (before `/healthz` answers 200)

1. Settings; the own assertion key (`/run/ifp/keys/own/assertion.key`).
2. The generated files baked in: `generated/ingest/market.ticks.plan.json`,
   `generated/checks/market.ticks.checks.json`, `generated/policy/data.json`, `generated/release.json`;
   and `seedlib` (the subjects of `market.ticks`).
3. As `live_owner`: the migrations of `migrations/` (lock key 7811, bookkeeping in
   `live.schema_migration`), then this cell's walls into `live.wall` and its region into `live.cell`.
   A live-db that holds another region stops the start.
4. As `tick_writer`: `ctl.wall` (read again every 60 seconds). Empty: the start stops (ingest-batch
   has not run).
5. The consumer (group `TICK_GROUP_ID`, `enable.auto.commit=false`, `auto.offset.reset=earliest`).

Then, in the background: `release.loaded` (tried again, 1 s doubling to 30 s, until audit-service
takes it) and only after it the stream. A problem before the server listens ends the process with
one plain sentence (exit code 1); Docker starts it again.

## One window (stream.md 6.2)

1. Messages until `TICK_WINDOW_SECONDS` have passed or `TICK_WINDOW_MAX` are read, each with its
   receipt time. An empty window writes nothing.
2. Each message is checked (below). The window id is `bat_` + 32 hex.
3. One transaction as `tick_writer`: accepted ticks into `ts.tick` (`ON CONFLICT DO NOTHING`; a
   repeat is counted as a duplicate), refused messages into `quarantine.rejected_record`. A tick
   the database refuses (its own check of the tags) is quarantined with the matching reason. Not
   committed yet.
4. `tick.window` to audit-service (fields of `api/audit-service.md` 6; the idempotency key is the
   window id's hex). Not accepted: roll back, keep the window, read nothing new, try again after
   1 s, doubling to 10 s. record-db down is handled the same way.
5. Commit.
6. As `live_writer`: the newest accepted tick of each series upserted into `live.latest_value`; a
   row is replaced only by a later `(ts, seq)`. live-db down: tried again until written; the history
   stays committed.
7. The window's offsets committed to the broker - only now.
8. Every `TICK_FRESHNESS_SECONDS`, when ticks were stored: `PUT /v1/products/market.ticks/freshness`
   at catalog-api. A failure is logged and does not stop the stream.

After a crash before step 7 the same messages are read again: step 3 stores nothing twice (the
primary key), step 6 changes nothing (the `WHERE`); a bad tick may be quarantined twice.

## EP1 for ticks: the rules (first failure decides)

| # | Rule | Reason |
|---|---|---|
| 1 | one JSON object, `schema_version` 1, every field of stream.md section 4 (but `walls`) of its type | `shape_violation` |
| 2 | `walls` present and a list (no default); every entry a wall of `ctl.wall` | `missing_wall_tag`; `unknown_wall` |
| 3 | `kind` `trade_price` or `mandate_mark`; `value` a decimal > 0, at most 8 decimals and 12 digits before the point; `seq` 0 to 2^63-1; every `required` check of severity reject of the checks file | `shape_violation` |
| 3b | the subject is the one the series names (`TICK-<instrument>`, `MARK-<portfolio>`), of the class the kind writes, and an instrument or a mandate portfolio of this cell in the demo world | `unresolved_entity` |
| 4 | `ts` UTC, seconds, `Z`, at most `TICK_MAX_FUTURE_SECONDS` ahead | `bad_time` |

Tags of an accepted tick: `walls` sorted without duplicates, `residency` = `IFP_REGION`, `known_at`
= the receipt time, `recorded_at` by the database, `source` = `market.ticks`, `batch_id` = the
window id. Quarantine rows: `target_table` `ts.tick`, `source_row` NULL, `reason_detail` = the rule
id + `@<partition>:<offset>`, `payload` = the message as it arrived (`{"raw": ...}` if not JSON).

## live-db: what the migration makes (`migrations/0001_latest_value.sql`)

- `live.latest_value` (data-model.md 4) with row-level security enabled and forced: `live_writer`
  everything its grants allow (SELECT, INSERT, UPDATE), `live_reader` SELECT of the rows whose walls
  are all in `current_setting('ifp.walls', true)`; without the setting no row.
- The database checks the tags itself, so a faulty writer cannot store a row the reader would show
  wrongly: trigger `live.enforce_tags()` (walls not null, sorted, unique, each in `live.wall`;
  residency = `live.cell`; source `market.ticks`) and trigger `live.keep_newest()` (an update to an
  older or equal `(ts, seq)` leaves the row as it is). `live.wall` and `live.cell` belong to
  `live_owner`; neither writer nor reader may change them.
- The roles and the empty schema come from `deploy/db/live/` (first start of `ifp/postgres`);
  the superuser signs in through the local socket only (DBL-04).

## Settings

| Variable | Kind | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | text | | `eu` or `us`; `tick-ingest` |
| `KAFKA_BOOTSTRAP`, `TICK_TOPIC`, `TICK_GROUP_ID` | text | required | the broker, the topic, the consumer group |
| `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` | | required, `5432`, required | record-db |
| `IFP_PW_TICK_WRITER` | secret | required | role `tick_writer` |
| `LIVE_DB_HOST`, `LIVE_DB_PORT`, `LIVE_DB_NAME` | | required, `5432`, required | live-db |
| `IFP_PW_LIVE_OWNER`, `IFP_PW_LIVE_WRITER` | secret | required | roles `live_owner` (migrations only), `live_writer` |
| `AUDIT_URL`, `CATALOG_URL` | text | required | audit-service, catalog-api |
| `TICK_WINDOW_SECONDS`, `TICK_WINDOW_MAX` | whole number | `5`, `500` | the end of a window |
| `TICK_MAX_FUTURE_SECONDS` | whole number | `5` | rule 4 |
| `TICK_FRESHNESS_SECONDS` | whole number | `30` | step 8 |

## Health

`GET /healthz` 200 once the start-up is done. `GET /readyz` checks `kafka` (the last read or a
metadata call answered), `record_db` and `live_db` (the last step succeeded and a sign-in answers)
and `audit` (the last event was accepted). Every other path answers 404: nobody calls tick-ingest.

## Logs and audit

No tick value, series id or payload is ever logged or audited: the log line `tick.window` holds the
window id, offsets and counts; `tick.window` in the trail holds the fields of `api/audit-service.md` 6.

## Build and test

From the repository root (the base image must exist):

```
docker build -f services/tick-ingest/Dockerfile -t ifp/tick-ingest .
docker build -f services/tick-ingest/Dockerfile --target test .     (L1)
services/tick-ingest/checks/l2.sh                                   (L2: project ifp-t30, removed at the end)
sh services/tick-ingest/checks/l3.sh                                (L3 on the running platform)
sh services/tick-ingest/checks/stack_check.sh                       (L4 on the running platform, EU)
```

`checks/stream_check.py` holds the phases the L3 and L4 scripts run inside the platform's
containers. The cases and their state are in `TESTPLAN.md`.

## Choices made here

- Rule 3b (subject) is added from `docs/test-plans/tick-ingest.md` (TIN-04: "an unknown
  instrument"). `tick_writer` may read no record table but `ctl.wall` and `ctl.data_product`, so
  the subjects come from the product's own generator package (`seedlib`: instruments INS-GL-0001
  to 0060 and 0101 to 0130, the mandate portfolios of the cell), baked into the image.
- The `unique` check of the checks file is the primary key of `ts.tick`: a repeat is a duplicate,
  never a quarantine row, because the broker delivers at least once.
- live-db checks the tags itself (`live.wall`, `live.cell`, two triggers), as record-db does: the
  "row with missing tags, an unknown wall or a foreign residency" of `docs/test-plans/db-live.md`
  is refused by the database, whatever the writer does.
- The window's savepoints are written out (`SAVEPOINT`), so nothing but step 5 can commit.
- Memory (128 MiB): the consumer's prefetch is bounded (`queued.max.messages.kbytes` 4096,
  `fetch.max.bytes` 2 MiB, `max.partition.fetch.bytes` 1 MiB) instead of librdkafka's 64 MiB per
  partition. The peak is to be measured at integration (`checks/l2.sh` step 8 prints it). The L3
  script reads offsets in one-off containers of the image, not inside the running one.
