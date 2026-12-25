# stream: ticks from the broker to the tick history and the latest-value table

Terms used here:

- **Tick**: one intraday value of one series at one moment (a trade price, a mandate's mark).
- **Series**: a named sequence of values of one subject, for example `TICK-INS-GL-0001`.
- **Broker**: Apache Kafka, a program that keeps messages in named **topics** until readers
  have taken them.
- **Offset**: the position of a message in a topic. A reader stores ("commits") the offset it
  has finished, and continues from there after a restart.
- **Window**: the group of ticks `tick-ingest` handles together: a few seconds' worth.
- **Tick history**: table `ts.tick` in `record-db`: every accepted tick, append-only.
- **Latest-value table**: table `live.latest_value` in `live-db`: one row per series, the newest
  value only.

This file covers four containers per cell:

| Container | Image | Role |
|---|---|---|
| `kafka-<cell>` | `apache/kafka:4.4.0` | the broker (single node, KRaft mode, no ZooKeeper) |
| `tick-replay-<cell>` | `ifp/tick-replay` (`services/tick-replay/`) | publishes synthetic ticks |
| `tick-ingest-<cell>` | `ifp/tick-ingest` (`services/tick-ingest/`) | EP1 for ticks: validates, tags, stores |
| `live-db-<cell>` | `ifp/postgres` (`IFP_DB_ROLE=live`) | holds the latest-value table |

## 1. Purpose

The stream part shows live data without weakening any barrier. `tick-replay` publishes ticks;
`tick-ingest` is the only reader and the only writer: it checks and tags every tick exactly as
batch ingestion tags rows, appends it to the tick history, and keeps the newest value per series
in a small database of its own. `tick-ingest` is not on any serving network; the query API
reads the latest values under row-level security and nothing else in that database.

## 2. Topology

| Network | Members | For |
|---|---|---|
| `<cell>-stream` | `kafka`, `tick-replay`, `tick-ingest` | the broker, port 9092, no credential |
| `<cell>-record` | `tick-ingest` (and others) | `record-db-<cell>` as role `tick_writer` |
| `<cell>-live-db` | `live-db`, `tick-ingest`, `query-api` | `live_owner` and `live_writer` (`tick-ingest`), `live_reader` (`query-api`) |
| `<cell>-control` | `tick-ingest` (and others) | `audit-service`, `catalog-api` |

Who may call what (`topology.yaml`, `allowed_calls`): `tick-replay` -> `kafka` (publish);
`tick-ingest` -> `kafka` (consume), `record-db`, `live-db`, `catalog-api` (assertion),
`audit-service` (assertion); `query-api` -> `live-db`. Nobody calls `tick-replay` or
`tick-ingest`; each serves only `GET /healthz` and `GET /readyz` on port 8000 for Docker.

## 3. The topic

| Item | Value |
|---|---|
| Bootstrap address | `kafka-<cell>:9092`, plain text, no sign-in |
| Topic | `ifp.<cell>.ticks.v1` (`ifp.eu.ticks.v1`, `ifp.us.ticks.v1`) |
| Partitions | 1 (so ticks keep their order) |
| Replication factor | 1 |
| Retention | 24 hours (`retention.ms = 86400000`) |
| Created by | `tick-replay` at start, if it does not exist (an admin call; safe to repeat) |
| Producer settings | `acks=all`, `enable.idempotence=true`, `linger.ms=50` |
| Consumer group | `tick-ingest-<cell>`; `enable.auto.commit=false`; `auto.offset.reset=earliest` |
| Client library | `confluent-kafka` 2.16.2 (plain producer and consumer) |

A change of the message format that old readers cannot read gets a new topic name (`...v2`).

Broker settings are in `topology.yaml` (`KAFKA_NODE_ID=1`, `KAFKA_PROCESS_ROLES=broker,controller`,
`KAFKA_LOG_RETENTION_HOURS=24`, heap 256 MiB, data in volume `<cell>-kafka-data`).

## 4. The message

| Part | Content |
|---|---|
| Key | the `series_id`, UTF-8 |
| Value | one JSON object, UTF-8, no white space needed, fields below |
| Headers | none |

| Field | Type | Required | Meaning |
|---|---|---|---|
| `schema_version` | integer | yes | `1` |
| `series_id` | string | yes | for example `TICK-INS-GL-0001`, `MARK-PRT-EU-M001` |
| `subject_class` | string | yes | ontology class of the subject without prefix: `Instrument`, `Portfolio` |
| `subject_id` | string | yes | `INS-GL-0001`, `PRT-EU-M001` |
| `kind` | string | yes | `trade_price` or `mandate_mark` |
| `ts` | string | yes | event time, UTC, seconds, `Z` |
| `seq` | integer | yes | the source's sequence number; grows within a series and never goes back, also across restarts of the source |
| `value` | string | yes | decimal as a string, at most 8 decimals |
| `unit` | string or null | yes | currency code |
| `walls` | array of strings | yes | the walls this tick sits behind, as stated by the producer; `[]` = behind no wall. The data product's wall rule is `{ kind: rows, column: walls }` |

Example (a public price, and a mark behind a mandate wall):

```json
{"schema_version":1,"series_id":"TICK-INS-GL-0001","subject_class":"Instrument","subject_id":"INS-GL-0001","kind":"trade_price","ts":"2026-12-21T09:15:02Z","seq":1798103702004,"value":"48.37","unit":"EUR","walls":[]}
```

```json
{"schema_version":1,"series_id":"MARK-PRT-EU-M001","subject_class":"Portfolio","subject_id":"PRT-EU-M001","kind":"mandate_mark","ts":"2026-12-21T09:15:03Z","seq":1798103703001,"value":"710412.56","unit":"EUR","walls":["M-EU-001"]}
```

The message carries no residency and no source: `tick-ingest` sets them (the product
`market.ticks` is resident in the cell that receives it).

## 5. `tick-replay`

### 5.1 Runs as and settings

Container `tick-replay-<cell>`, network `<cell>-stream`, 64 MiB, no keys, no volume. Its image
holds the generator of `market.ticks` and `seedlib` (for the last closes and the planted values
of `demo-world.md`). Waits for `kafka-<cell>` healthy.

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_LOG_LEVEL` | | | `IFP_SERVICE=tick-replay` |
| `KAFKA_BOOTSTRAP` | string | required | `kafka-<cell>:9092` |
| `TICK_TOPIC` | string | required | `ifp.<cell>.ticks.v1` |
| `TICK_RATE_PER_SECOND` | integer | `5` | ticks per second over all series; `0` publishes nothing |
| `SEED_VALUE` | integer | `20261221` | seed of the walk |

### 5.2 Behaviour

| Topic | Rule |
|---|---|
| Series | six, in this fixed order: `TICK-INS-GL-0001`, `TICK-INS-GL-0002`, `TICK-INS-GL-0003`, `TICK-INS-GL-0004`, `TICK-INS-GL-0005` (`trade_price`, `walls: []`), `MARK-PRT-<R>-M001` (`mandate_mark`, `walls: ["M-<R>-001"]`) |
| Order | round-robin: one tick every `1 / TICK_RATE_PER_SECOND` seconds, the next series each time |
| Value | a bounded random walk from the seed. Prices stay within 10 percent of the instrument's last close in `market.eod_prices`; the mark stays within 1 percent of the planted portfolio value |
| Event time | `ts` = the moment of publishing |
| `seq` | per series: the start time of the process in milliseconds since 1970, plus the number of ticks of that series published since the start |
| Planted bad tick | the 50th tick published after each start (it falls on `TICK-INS-GL-0002`) has `value = "-1"`. It must be quarantined by `tick-ingest` |
| Broker down | retries for ever (1 s, doubling to 10 s); ticks not sent are dropped, not queued |

It writes no audit event (it has no key and no route to `audit-service`); what it publishes is
synthetic and is audited when `tick-ingest` stores it.

Health: `/healthz` 200 once the producer is created; `/readyz` check `kafka` (the last send
succeeded).

## 6. `tick-ingest`

### 6.1 Runs as and settings

Container `tick-ingest-<cell>`, 128 MiB. Image `ifp/tick-ingest`; holds
`generated/ingest/market.ticks.plan.json`, `generated/checks/market.ticks.checks.json`,
`generated/policy/data.json`, `generated/release.json`. Keys:
`private/tick-ingest/assertion.key` and the public folder. Waits for `keys-init-<cell>` and
`ingest-batch-<cell>` completed (the tables and the product registration exist), `kafka`,
`record-db`, `live-db`, `audit-service` healthy.

| Variable | Type | Default | Meaning |
|---|---|---|---|
| common settings | | | `IFP_SERVICE=tick-ingest` |
| `KAFKA_BOOTSTRAP`, `TICK_TOPIC` | string | required | |
| `TICK_GROUP_ID` | string | required | `tick-ingest-<cell>` |
| `RECORD_DB_HOST`, `RECORD_DB_PORT`, `RECORD_DB_NAME` | | required, `5432`, `record` | |
| `IFP_PW_TICK_WRITER` | string | required | role `tick_writer` |
| `LIVE_DB_HOST`, `LIVE_DB_PORT`, `LIVE_DB_NAME` | | required, `5432`, `live` | |
| `IFP_PW_LIVE_OWNER` | string | required | role `live_owner`, migrations only |
| `IFP_PW_LIVE_WRITER` | string | required | role `live_writer` |
| `AUDIT_URL`, `CATALOG_URL` | string | required | |
| `TICK_WINDOW_SECONDS` | integer | `5` | a window closes after this long |
| `TICK_WINDOW_MAX` | integer | `500` | or after this many messages |
| `TICK_MAX_FUTURE_SECONDS` | integer | `5` | how far `ts` may lie ahead of the clock |
| `TICK_FRESHNESS_SECONDS` | integer | `30` | how often the catalog is told about the load |

### 6.2 One window, step by step

1. **Read** messages until `TICK_WINDOW_SECONDS` have passed or `TICK_WINDOW_MAX` are read. Each
   message gets its receipt time. An empty window ends here; no event is written.
2. **Validate and tag** each message (6.3). The window id is `bat_` + 32 hex.
3. **Record transaction** (`record-db`, role `tick_writer`): insert the accepted ticks into
   `ts.tick` with `ON CONFLICT (series_id, ts, seq) DO NOTHING`; insert the rejected ones into
   `quarantine.rejected_record`. Do not commit yet.
4. **Audit** `tick.window` (fields: `api/audit-service.md`, section 6; the `idempotency_key` is
   derived from the window id). If it is not accepted: roll back, keep the window in memory,
   read nothing new, try again after 1 s, doubling to 10 s.
5. **Commit** the record transaction.
6. **Latest values** (`live-db`, role `live_writer`): for each series, the accepted tick of the
   window with the greatest (`ts`, `seq`):

   ```sql
   INSERT INTO live.latest_value (series_id, subject_class, subject_id, kind, value, unit, ts, seq,
                                  known_at, walls, residency, source, updated_at)
   VALUES (...)
   ON CONFLICT (series_id) DO UPDATE SET value = EXCLUDED.value, unit = EXCLUDED.unit,
       ts = EXCLUDED.ts, seq = EXCLUDED.seq, known_at = EXCLUDED.known_at,
       walls = EXCLUDED.walls, residency = EXCLUDED.residency, source = EXCLUDED.source,
       updated_at = now()
   WHERE (EXCLUDED.ts, EXCLUDED.seq) > (live.latest_value.ts, live.latest_value.seq);
   ```

   A row is replaced only by a later tick. A rejected tick never reaches this table.
7. **Commit the offsets** of the window to the broker.
8. Every `TICK_FRESHNESS_SECONDS`, if ticks were stored: `PUT /v1/products/market.ticks/freshness`
   on `catalog-api` (`last_loaded_at` = now, `last_known_at` = the newest receipt time). A
   failure of this call is logged and does not stop the stream.

After a crash anywhere before step 7 the same messages are read again. Step 3 then stores
nothing twice in the tick history (the primary key decides) and step 6 changes nothing (the
`WHERE` decides). A bad tick may then be quarantined a second time; that is accepted.

Example of the `fields` of one `tick.window` event:

```json
{ "window_id": "bat_5e4d3c2b1a0f4e9d8c7b6a5f4e3d2c1b", "topic": "ifp.eu.ticks.v1", "partition": 0,
  "first_offset": 1200, "last_offset": 1224, "ticks_read": 25, "ticks_stored": 24,
  "ticks_duplicate": 0, "ticks_rejected": 1,
  "window_start": "2026-12-21T09:15:00Z", "window_end": "2026-12-21T09:15:05Z" }
```

### 6.3 Validation and tags (EP1 for ticks)

In this order; the first failure decides. A rejected message becomes one row of
`quarantine.rejected_record`: `batch_id` = the window id, `product_id` = `market.ticks`,
`target_table` = `ts.tick`, `source_row` = NULL, `reason_detail` = the failed rule's id followed
by `@<partition>:<offset>`, `payload` = the message as it arrived (if it is not JSON:
`{ "raw": "<the text>" }`).

| # | Rule | Reason on failure |
|---|---|---|
| 1 | the value is one JSON object with `schema_version` 1 and every required field of section 4, of the stated type | `shape_violation` |
| 2 | **wall tag**: `walls` is present and is an array (no default: a message without it is refused, never stored as "behind no wall"); every entry is a wall in `ctl.wall` (read at start and again every 60 seconds) | missing: `missing_wall_tag`; unregistered: `unknown_wall` |
| 3 | `kind` is `trade_price` or `mandate_mark`; `value` is a decimal greater than 0 with at most 8 decimals; `seq` is 0 or more; plus every `severity: reject` check of `generated/checks/market.ticks.checks.json` | `shape_violation` |
| 4 | `ts` is a timestamp not more than `TICK_MAX_FUTURE_SECONDS` ahead of the clock | `bad_time` |

Tags of an accepted tick:

| Column | Value |
|---|---|
| `walls` | the message's `walls`, sorted, without duplicates |
| `residency` | this cell's region (`IFP_REGION`) |
| `known_at` | the receipt time |
| `recorded_at` | set by the database |
| `source` | `market.ticks` |
| `batch_id` | the window id |

The database enforces the tags again (`data-model.md`, 2.4): a tick it refuses is moved to the
quarantine with the matching reason, as in batch ingestion.

`market.ticks` has no availability dates (`records_availability = false`): `known_at` is when
the platform received the tick, so a build for an earlier date leaves ticks out.

### 6.4 Data it owns and writes

| Where | What | As |
|---|---|---|
| `live-db`, database `live`, schema `live` | creates `live.latest_value`, its policies and grants (`data-model.md`, section 4). Migrations: `services/tick-ingest/migrations/`, lock key `7811`, applied at start | `live_owner` |
| `live.latest_value` | upserts | `live_writer` |
| `record-db`, `ts.tick` | appended ticks (the table is created by `ingest-batch`) | `tick_writer` |
| `record-db`, `quarantine.rejected_record` | refused ticks | `tick_writer` |

### 6.5 Audit, start-up, health, failure behaviour

Audit events: `release.loaded` at every start; one `tick.window` per non-empty window, written
before the window's rows are committed.

Start-up, before `/healthz` answers 200: read keys; apply the `live-db` migrations; read
`ctl.wall`; create the consumer. Then write `release.loaded` and start reading.

`/readyz` checks: `kafka`, `record_db`, `live_db`, `audit`.

| Dependency down | Behaviour |
|---|---|
| `audit-service` | nothing is stored and nothing new is read; the current window is tried again until audit answers. No tick is lost: the offsets were not committed |
| `record-db` | the same: the window is retried |
| `live-db` | the tick history is committed; the latest values are retried until they are written; offsets are committed only then |
| `kafka` | waits and reconnects |
| `catalog-api` | freshness is not updated; logged; the stream goes on |

## 7. `live-db` and how it is read

`live-db-<cell>` starts from the shared database image with `IFP_DB_ROLE=live`: the first-start
script creates the database `live` and the roles `live_owner`, `live_writer` and `live_reader`
with the passwords `IFP_PW_LIVE_OWNER`, `IFP_PW_LIVE_WRITER`, `IFP_PW_LIVE_READER`. The table is
created by `tick-ingest`. 128 MiB; volume `<cell>-live-db-data`.

Reading (done by `query-api` for the platform operation `latest_value`; stated here so both
sides fit):

```sql
BEGIN;
SET LOCAL ifp.walls = '{M-EU-001}';      -- the session token's walls; '{}' for "no wall"
SELECT series_id, subject_class, subject_id, kind, value, unit, ts, seq, known_at, walls,
       residency, source
FROM   live.latest_value
WHERE  series_id = $1;
COMMIT;
```

Row-level security shows a row only if all its walls are in `ifp.walls`; without the setting no
row is visible. `latest_value` is refused unless the session's time pair is `latest`
(`live_needs_latest`). Until `tick-ingest` has run its migrations the table does not exist; the
query API then answers 503 `live_db_unavailable`, never an empty answer.

## 8. Test plan

`services/tick-replay/tests/`:

| # | Case | Expected |
|---|---|---|
| 1 | 60 ticks at rate 5 | six series in round-robin; 12 seconds; every value inside its bounds; `walls` `[]` for prices and `["M-EU-001"]` for the mark |
| 2 | the 50th tick | `value = "-1"`, on `TICK-INS-GL-0002` |
| 3 | restart | `seq` of every series is greater than before the restart |
| 4 | message format | every message validates against section 4; the key is the series id |
| 5 | topic | created with 1 partition and 24 hours' retention; a second start does not fail |
| 6 | broker down at start | the process stays up and publishes once the broker answers |

`services/tick-ingest/tests/` (with a broker, two PostgreSQL containers and a stub audit
service):

| # | Case | Expected |
|---|---|---|
| 7 | happy path: 25 good ticks | 25 rows in `ts.tick` with `residency` = the region, `source` = `market.ticks`, `known_at` = receipt time, `batch_id` = the window id; six rows in `live.latest_value`; one `tick.window` event; offsets committed |
| 8 | **barrier**: tick with `value = "-1"` (planted case) | quarantined `shape_violation`, `target_table` `ts.tick`; neither `ts.tick` nor `live.latest_value` changes |
| 9 | **barrier**: message without `walls` | quarantined `missing_wall_tag`; not stored as public |
| 10 | **barrier**: `walls: ["M-EU-999"]` | quarantined `unknown_wall` |
| 11 | not JSON; `ts` one hour ahead | `shape_violation`; `bad_time` |
| 12 | the same messages delivered twice | `ts.tick` unchanged the second time; `ticks_duplicate` counted |
| 13 | an older tick after a newer one of the same series | history gets both; the latest value keeps the newer |
| 14 | `audit-service` down | no row committed, offsets not committed; after it returns the window is stored once |
| 15 | crash after the record commit, before the offset commit | after restart: no duplicate in `ts.tick`; latest values correct |
| 16 | `live-db` down | history committed; offsets not committed until the latest values are written |
| 17 | **barrier**: `live_reader` with `ifp.walls = '{}'` | sees the five public series, not `MARK-PRT-EU-M001`; with `'{M-EU-001}'` it sees all six; with no setting it sees nothing |
| 18 | **barrier**: `live_reader` tries `INSERT` or `UPDATE`; `tick_writer` tries `UPDATE` on `ts.tick` | refused by the database |
| 19 | **barrier**: network | `tick-ingest` cannot open a connection to `serving-db` or to any Ontop slot (until branch 54) or Neo4j slot (not on those networks) |
| 20 | start | `release.loaded` written; migrations applied once |
| 21 | logs and audit fields | no tick value |

Cross-service (in `tests/`): question `trading-q3` returns one live fact with a value between
`43.38` and `53.02` and an event time within the last 60 seconds;
`latest_value(series = MARK-PRT-EU-M001)` returns a fact in scope `eu-m001` and none elsewhere.

## Choices made here

- One topic with one partition per cell; the key is the series id.
- The producer states the walls of each tick in the message (`walls`); residency and source are
  set by `tick-ingest`.
- A message without `walls` is refused (`missing_wall_tag`): no default, as for batch rows.
- `seq` starts from the process's start time in milliseconds, so it never repeats across
  restarts.
- The window id uses the batch prefix `bat_`.
- The audit event of a window is written after the rows are inserted and before they are
  committed; if it cannot be written, nothing is stored.
- Delivery is at-least-once; the tick history and the latest values are safe to repeat; a bad
  tick may be quarantined twice after a crash.
- `tick-replay` creates the topic; `tick-ingest` creates the latest-value table.
- `tick-replay` writes no audit event.
- A missing latest-value table is answered by the query API like an unreachable `live-db`:
  503 `live_db_unavailable`.
