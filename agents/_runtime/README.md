# agent-runtime

**Skeleton: stub.** This folder holds the image `ifp/agent-runtime`: the platform-owned agent
runtime. The five agent images (`agents/research`, `risk`, `client`, `trading`, `ops`) start
from it and add their team layer. Today the runtime only starts and reports healthy. A later
branch builds the real thing in this same folder.

## What it will do

- `agent-<agent>-<scope>-<cell>` (8 containers per cell): One agent for exactly one wall scope. Drives the run step by step at the gateway and calls the query API. Untrusted: reaches only query-api and llm-gateway.

Part of the default start. Source of this line: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only
root file system. An agent container is untrusted: it sits alone on its own network with
`ask-service`, `query-api` and `llm-gateway`.

Key files: own (`assertion.key` of identity `agent-<agent>-<scope>`) and public. The stub does
not read them yet.

## API

Not built yet. The contract is `docs/contracts/api/agent-runtime.md` (the run protocol
between `ask-service`, the agent and the gateway).

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu` or `us`. | `<cell>` |
| `IFP_REGION` | text | The region: `EU` or `US`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. Must be `agent-<AGENT_ID>-<scope>`. | `agent-<agent>-<scope>` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `AGENT_ID` | one of `research`, `risk`, `client`, `trading`, `ops` | Which of the five agents this container is. | `<agent>` |
| `AGENT_WALL_SCOPE` | text | The one wall scope this container serves. Must be a scope of this cell. | `<cell>-<scope>` |
| `AGENT_SURFACE` | one of `mcp`, `rest` | How the agent calls the query API. | `mcp` for research and ops, `rest` for the others |
| `QUERY_URL` | text | Address of this cell's query-api (the agents instance). | `http://query-api-<cell>:8000` |
| `LLM_GATEWAY_URL` | text | Address of this cell's llm-gateway. | `http://llm-gateway-<cell>:8000` |
| `AGENT_IMAGE` | text, optional | Set inside each agent image to the agent it was built for. The container refuses another `AGENT_ID`. Compose never sets it. | not in the topology |

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- It checks that the container is one agent for one wall scope of its own cell.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f agents/_runtime/Dockerfile -t ifp/agent-runtime .
docker build -f agents/_runtime/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The run protocol (start, watch, cancel a run), the two plan modes (`model` and `guided`), the
calls to the query API over REST and MCP, the hook for the team layer.
