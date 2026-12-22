# agent-research

**Skeleton: stub.** This folder holds the image `ifp/agent-research`: the platform agent runtime
(`agents/_runtime`) plus the team layer of the Research agent. Today the image only starts and
reports healthy. A later branch builds the real thing in this same folder.

## What it will do

- `agent-research-public-<cell>`, `agent-research-rl01-<cell>`: One agent for exactly one wall scope. Drives the run step by step at the gateway and calls the query API. Untrusted: reaches only query-api and llm-gateway.

Part of the default start. Source of this line: `docs/contracts/topology.yaml`.

## What is in this folder

| Path | What |
|---|---|
| `Dockerfile` | starts from `ifp/agent-runtime`, adds `team/`, sets `AGENT_IMAGE=research` |
| `team/` | the team layer: the thin part the Research team writes. A placeholder for now |
| `tests/` | unit tests of this image |
| `TESTPLAN.md` | the test cases |

The team's source files are in this same folder: `contract.yaml`, `projection.yaml`,
`templates/`, `questions.yaml`, `instructions.md` and `agent.yaml`
(`docs/contracts/generated-layout.md`, section 4). `agents/README.md` describes them, and the
semantics checker checks them (`TESTPLAN.md`).

## Settings

The settings are those of the runtime: see `agents/_runtime/README.md`. This image sets one
itself, `AGENT_IMAGE=research`, and refuses to start with another `AGENT_ID`.

Values in the topology for this agent:

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-research-public-<cell>` | `agent-research-public` | `<cell>-public` | `mcp` |
| `agent-research-rl01-<cell>` | `agent-research-rl01` | `<cell>-rl01` | `mcp` |

## What the stub does now

The same as the runtime stub: it reads its settings, answers `GET /healthz` and `GET /readyz`
with 200, and answers every other path with 501 and the standard error body.

## Build and test

Run from the repository root. Only Docker is needed. The images `ifp/python-base` and
`ifp/agent-runtime` must exist first (`docker compose build` does that).

```
docker build -f agents/research/Dockerfile -t ifp/agent-research .
docker build -f agents/research/Dockerfile --target test .
```

## Not yet

The team layer, and the generated contract, tool list and instructions of this agent
(copied into the image at build time).
