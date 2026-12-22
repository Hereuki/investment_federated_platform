# tick-replay

**Skeleton: stub.** This folder holds the image `ifp/tick-replay`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `tick-replay-<cell>`: Publishes synthetic ticks in event-time order at a chosen speed.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: none. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/stream.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `tick-replay`. | `tick-replay` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `KAFKA_BOOTSTRAP` | text | Address of this cell's Kafka broker. | `kafka-<cell>:9092` |
| `TICK_TOPIC` | text | Name of the tick topic. | `ifp.<cell>.ticks.v1` |
| `TICK_RATE_PER_SECOND` | number | How many ticks are published per second. | `5` |
| `SEED_VALUE` | whole number | Seed of the synthetic tick generator. | `20261221` |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/tick-replay/Dockerfile -t ifp/tick-replay .
docker build -f services/tick-replay/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The tick generator and the Kafka producer.
