# Test plan - tick-ingest

| | |
|---|---|
| Element | `tick-ingest-<cell>`: reads ticks from the broker and writes them; with it the broker `kafka-<cell>` |
| Folder | `services/tick-ingest/` |
| Design | sections 2.8, 3.1, 7.2, 14 |
| Enforcement | **EP1** for ticks |

## What it must do

1. Consume ticks from the broker (a plain consumer; the offset is committed only after the write).
2. Validate each tick against the message schema; resolve the instrument.
3. Tag each tick: `walls`, `residency`, the event time, the receipt time (`known_at`), the source.
4. Append to tick history in `record-db` (schema `ts`) as `tick_writer`, idempotently: a repeated tick adds
   nothing.
5. Update the latest value in `live-db`, only if the tick's event time is newer than the stored one.
6. Write one audit event per time window with counts (received, written, rejected), not one per tick.
7. Report "not ready" when the broker or a database is unreachable.

## What it must refuse

- A malformed tick; a tick for an unknown instrument; a tick with no derivable wall or residency tag. Each is
  counted and set aside, never written.
- A residency that is neither GLOBAL nor this cell's (also refused by the database).
- Overwriting a newer latest value with an older tick.
- Any route to `serving-db` or to an Ontop slot: it is not on those networks (fix C3).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| TIN-01 | L2 | Consume 1,000 valid ticks | 1,000 rows in history with all tags; latest values equal the last tick per instrument by event time | EP1 (ticks) |
| TIN-02 | L2 | The same tick twice | One row in history | idempotent insert |
| TIN-03 | L2 | A late tick (older event time than the stored latest value) | Appended to history; the latest value is unchanged | point-in-time |
| TIN-04 | L2 | A malformed tick; an unknown instrument | Neither is written; both are counted as rejected in the window's audit event | EP1 |
| TIN-05 | L2 | A tick whose instrument maps to a wall-tagged product (a mandate's private quote) | The row carries that wall in `walls`, in history and in `live-db` | fix D2, C3 |
| TIN-06 | L2 | Write a tick with residency "US" as `tick_writer` directly in the EU cell | Refused by the database constraint | EP1, residency |
| TIN-07 | L2 | Stop the consumer after a write and before the commit; start it again | The tick is processed again and adds nothing; no tick is lost | at-least-once + idempotent |
| TIN-08 | L2 | One window of 500 ticks | Exactly one audit event with counts 500 / written / rejected | design 2.8 |
| TIN-09 | L2 | The audit client fails | The consumer stops committing and reports not ready; it resumes without loss | audit rule |
| TIN-10 | L2 | As `tick_writer`, try UPDATE or DELETE on history; try to read build schemas | Refused | design 3.1 |
| TIN-11 | L4 | From this container, resolve `serving-db-<cell>` and every `ontop-slot-..` | No route | fix C3 |
| TIN-12 | L3 | With the replay running, ask `latest_value` through the query API | A value labelled live whose time is within the replay's last window | decision D8 "latest", fix E4 |
| TIN-13 | L3 | Event-time order under load: replay "as fast as possible", then compare history order with the file | Every instrument's history is complete; the latest values equal the file's last ticks | drawing 02 flow A9 (ordering, not speed) |
| TIN-14 | L3 | The broker's health check and restart | The broker reports healthy; after a restart the consumer continues from its committed offset | fix H3 |
| TIN-15 | L4 | Search the logs for instrument values and marker values | None found | conventions: logs |

## Test data

- The synthetic tick file with its awkward cases (late, repeated, unknown, malformed).
- One instrument whose quotes are private to `M-EU-001` (marker price).
- Two PostgreSQL servers for L2: the record role and the live role; a single-node broker.

## How to run

```
docker compose build python-base
docker build --target test services/tick-ingest
docker compose -f services/tick-ingest/compose.test.yaml -p ifp-test-tick run --rm test
```

This build proves ordering and the time rules, not throughput.
