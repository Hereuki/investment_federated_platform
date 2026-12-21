# Test plan - tick-replay

| | |
|---|---|
| Element | `tick-replay-<cell>`: publishes synthetic ticks (price updates) to the message broker. It stands in for a market-data feed |
| Folder | `services/tick-replay/` |
| Design | sections 2.8, 7.2, 14 |
| Enforcement | none; it feeds EP1 (ticks) |

## What it must do

1. Read the synthetic tick file of the market-data product (fixed seed).
2. Publish ticks to the broker in **event-time order** at a chosen speed (a setting: real time, faster, as
   fast as possible).
3. Use the topic names and the message format written in `docs/contracts/`, so that a later stream processor
   can read the same topics.
4. On purpose, include the awkward cases the consumer must handle: a late tick, a repeated tick, a tick for an
   unknown instrument, a malformed tick. Which cases are sent is a setting, on by default in tests.
5. Loop or stop at the end of the file, as set; report how many ticks were sent.

## What it must refuse

- It has no inbound interface besides its health endpoints: any other request gets 404.
- Starting when the broker is not reachable: it reports "not ready" and retries; it does not drop ticks
  silently.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| TRP-01 | L1 | Replay a fixture of 1,000 ticks into a fake producer | 1,000 messages in non-decreasing event time, each matching the message schema | drawing 02 flow A9 |
| TRP-02 | L1 | Set speed "x10" on a fixture spanning 60 seconds | The replay takes about 6 seconds (within a tolerance) | design 2.8 |
| TRP-03 | L1 | Two runs with the same seed | Identical messages in identical order | repeatable tests |
| TRP-04 | L1 | Enable the awkward cases | One late tick, one repeated tick, one unknown instrument and one malformed message are sent, each flagged in the run report | feeds TIN cases |
| TRP-05 | L1 | The producer is unreachable for 5 seconds, then reachable | `/readyz` reports not ready, then ready; no tick is lost | design 7.10 health |
| TRP-06 | L1 | `GET /healthz`, `GET /readyz`, any other path | 200, 200 when the broker is reachable, 404 | conventions |
| TRP-07 | L3 | Replay into the real broker with the consumer running | The count the consumer reports equals the count sent, minus the malformed one | EP1 (ticks) |
| TRP-08 | L4 | From this container, try to reach `record-db`, `live-db`, `serving-db`, the internet | No route: it is on the stream network only | design 7.2 |
| TRP-09 | L1 | Inspect every message | No wall tag is set by the replay: tagging is the consumer's job | EP1 |

## Test data

- The synthetic tick file of the market-data product; a 1,000-tick fixture.

## How to run

```
docker compose build python-base
docker build --target test services/tick-replay
```

It has no database, so there is no L2 run. TRP-07 and TRP-08 run in `slim-tests` and `wall-tests`.
