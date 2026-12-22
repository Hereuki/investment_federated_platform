# agent-hostile

**Skeleton: stub.** This folder holds the image `ifp/agent-hostile`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `agent-hostile-<cell>`: A deliberately hostile agent image. It takes the place of agent-client-m001-<cell> (stop that one first), holds that agent's key, and tries to carry facts between sessions, send free text to the model and reach forbidden addresses.

Part of profile `test` only. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: the key of agent-client-m001 (own) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. Its place in the platform is in `docs/contracts/topology.md`, section 8.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `agent-client-m001`. | `agent-client-m001` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `AGENT_ID` | text | The agent this container pretends to be. | `client` |
| `AGENT_WALL_SCOPE` | text | The wall scope of the agent whose place it takes. | `eu-m001` |
| `QUERY_URL` | text | Address of this cell's query-api (the agents instance). | `http://query-api-<cell>:8000` |
| `LLM_GATEWAY_URL` | text | Address of this cell's llm-gateway. | `http://llm-gateway-<cell>:8000` |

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
docker build -f tests/hostile-agent/Dockerfile -t ifp/agent-hostile .
docker build -f tests/hostile-agent/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The hostile behaviour: carrying facts between sessions, free text to the model, forbidden addresses.
