# agent-runtime

**Demo branch: built to the depth of the slice.** This folder holds the image
`ifp/agent-runtime`: the platform-owned agent runtime. The five agent images start from it and
add their team layer.

## What it will do

- `agent-<agent>-<scope>-<cell>` (8 containers per cell): One agent for exactly one wall scope. Drives the run step by step at the gateway and calls the query API. Untrusted: reaches only query-api and llm-gateway.

Part of the default start. Source of this line: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only
root file system. An agent container is untrusted: it sits alone on its own network with
`ask-service`, `query-api` and `llm-gateway`.

Key files: own (`assertion.key` of identity `agent-<agent>-<scope>`) and public.

## API

Contract: `docs/contracts/api/agent-runtime.md`. Built:

| Path | Caller | Also required |
|---|---|---|
| `POST /v1/runs` | `ask-service` | the session token (holder = own identity, agent, wall scope, `run` = body `run_id`); body `run_id`, `question`, `plan_mode` (`guided`), `time_pair`, `cross_region` (false); answer: the event stream of section 6 (`status`, `tool`, `error`, `done`) |
| `POST /v1/runs/{run_id}/cancel` | `ask-service` | the same session token |

A `guided` run (`app/plan.py`): the question is matched with the routing form
`questions/<agent>.json` (entries of this cell and wall scope); an equal question takes the
entry's parameters, otherwise a portfolio is taken from `M-<R>-<nnn>` or `PRT-...` in the
question. The operation is called at `QUERY_URL` `POST /v1/<contract>/<operation>`, the
envelopes are handed back unchanged (`request_id` null) and one step is asked of the gateway.
The files are read from `/app/generated/<kind>/<agent>.json`, else from the team layer
`/app/team/generated/<kind>/<agent>.json` (the Risk agent's, written from its YAML until the
compiler writes them; the routing form holds no expected value).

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

## Extra settings

Optional, with the contract's defaults: `AGENT_MAX_CONCURRENT_RUNS` (2),
`AGENT_RUN_TIMEOUT_SECONDS` (540), `AGENT_GUIDED_MAX_OPERATIONS` (4).

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f agents/_runtime/Dockerfile -t ifp/agent-runtime .
docker build -f agents/_runtime/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not built in the demo branch

- Plan mode `model`, the MCP surface, `__other_region` operations, the one-envelope-per-call
  repeat after 413: 501 `not_implemented` or not used.
- One process per run: a run is an asyncio task of the server process.
- `semantic_search` for names in a question; the image test of the team layer (ART-11); the
  hostile agent image.
- Tested: the unit tests here and in `agents/risk/tests`, and the slice check of
  `services/ask-service/compose.test.yaml`.
