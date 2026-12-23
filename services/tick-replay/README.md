# tick-replay

The image `ifp/tick-replay`: container `tick-replay-<cell>`. It publishes the synthetic ticks of the
data product `market.ticks` to this cell's broker. It stands in for a market-data feed. Contract:
`docs/contracts/api/stream.md`, sections 3 to 5. Built in branch 30.

## What it does

- At start it loads the generator of `market.ticks` (`data-products/market/ticks/generator.py`) and
  its helper package `seedlib`, both baked into the image, and creates the producer. `/healthz`
  answers 200 from then on, also while the broker cannot be reached.
- In the background it creates the topic `ifp.<cell>.ticks.v1` (1 partition, replication factor 1,
  `retention.ms` 86400000; "already exists" is success), trying again after 1 s, doubling to 10 s,
  for ever. Then the replay runs.
- The replay: one tick every `1 / TICK_RATE_PER_SECOND` seconds, the next of the six series each
  time (five public prices, the mark of the cell's first mandate behind its wall), in event-time
  order, key = the series id, value = the message of stream.md section 4 as compact JSON. Values
  stay within 10 percent of the instrument's last close (1 percent of the planted portfolio value
  for the mark); `seq` is the start time in milliseconds plus the count of the series, so it never
  goes back across restarts. The 50th tick after each start is the planted bad tick (`value`
  `-1`, on `TICK-INS-GL-0002`).
- Broker down: the tick in hand is sent again after 1 s, doubling to 10 s; no new tick is made
  meanwhile. Nothing piles up and no tick that was made is lost. `/readyz` reports `kafka` false
  until a send succeeds again.
- It sets no tag of tick-ingest (residency, source, receipt time, window id); the walls in the
  message are the producer's statement, checked by tick-ingest against `ctl.wall`.
- It writes no audit event (no key, no route to `audit-service`). It logs a report of counts
  (`tick_replay.report`) every 60 seconds and at a stop; never a tick value.

Producer settings: `acks=all`, `enable.idempotence=true`, `linger.ms=50` (confluent-kafka 2.16.2).

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | text | the cell (`eu` or `us`), its region; this image accepts only `tick-replay` | `<cell>`, `<CELL>`, `tick-replay` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | text, optional | as every service; no key is read | `/run/ifp/keys`, `info` |
| `KAFKA_BOOTSTRAP` | text | the broker | `kafka-<cell>:9092` |
| `TICK_TOPIC` | text | the topic | `ifp.<cell>.ticks.v1` |
| `TICK_RATE_PER_SECOND` | whole number | ticks per second over all series (the speed); `0` publishes nothing | `5` |
| `SEED_VALUE` | whole number | seed of the walk | `20261221` |
| `TICK_AWKWARD` | true/false, optional | also send, once each after a start, a repeated tick (after the 10th), a late tick (after the 20th: the previous tick 60 s earlier with a lower `seq`), a tick of the unknown instrument `INS-GL-9999` (after the 30th) and a malformed message (after the 40th); each named in the report. Default `false` | not set |
| `TICK_LIMIT` | whole number, optional | stop after that many ticks of the walk; `0` runs for ever. Default `0` | not set |

## Health

`GET /healthz` 200 once the producer exists. `GET /readyz` checks `kafka`: the last send
succeeded. Every other path answers 404 (nobody calls tick-replay).

## Build and test

From the repository root (the base image must exist: `deploy/images/python-base/README.md`):

```
docker build -f services/tick-replay/Dockerfile -t ifp/tick-replay .
docker build -f services/tick-replay/Dockerfile --target test .        (L1: the unit tests)
sh services/tick-ingest/checks/l3.sh                                    (L3 on the running platform: TRP-07)
sh services/tick-ingest/checks/stack_check.sh                           (L4: TRP-08)
```

The cases are listed in `TESTPLAN.md`. It has no database, so there is no L2 run of its own; its
messages are what `services/tick-ingest/checks/l2.sh` publishes.

## Choices made here

- "Ticks not sent are dropped, not queued" (stream.md 5.2) is read with TRP-05 ("no tick is lost"):
  nothing piles up because the walk pauses while the broker is down; the one tick in hand is sent
  again. A send waits for the broker's answer (`flush`), so a message the broker did not take is
  purged, not kept for later.
- After a long outage the schedule starts again from now instead of rushing to catch up.
- The awkward cases of the test plan are a setting (`TICK_AWKWARD`), off on the platform.
- Memory (64 MiB): the producer's queue is bounded (`queue.buffering.max.messages` 1000,
  `queue.buffering.max.kbytes` 1024) instead of librdkafka's 1 GiB; one message is in flight at a
  time. The stubs of this size peaked at about 40 MiB (`docs/contracts/CHANGES-AFTER-REVIEW.md`
  4.1); the peak with librdkafka is to be measured at integration. The checks probe this container
  with bash `/dev/tcp`, never with a second Python inside it.
