# agent-ops

**Skeleton: stub.** This folder holds the image `ifp/agent-ops`: the platform agent runtime
(`agents/_runtime`) plus the team layer of the Ops agent. Today the image only starts and
reports healthy. A later branch builds the real thing in this same folder.

## What it will do

- `agent-ops-public-<cell>`: One agent for exactly one wall scope. Drives the run step by step at the gateway and calls the query API. Untrusted: reaches only query-api and llm-gateway.

Part of the default start. Source of this line: `docs/contracts/topology.yaml`.

## What is in this folder

| Path | What |
|---|---|
| `Dockerfile` | starts from `ifp/agent-runtime`, adds `team/`, sets `AGENT_IMAGE=ops` |
| `team/` | the team layer: the thin part the Ops team writes. A placeholder for now |
| `tests/` | unit tests of this image |
| `TESTPLAN.md` | the test cases |

The team's source files are in this same folder: `contract.yaml`, `projection.yaml`,
`templates/`, `questions.yaml`, `instructions.md` and `agent.yaml`
(`docs/contracts/generated-layout.md`, section 4). `agents/README.md` describes them, and the
semantics checker checks them (`TESTPLAN.md`).

## Settings

The settings are those of the runtime: see `agents/_runtime/README.md`. This image sets one
itself, `AGENT_IMAGE=ops`, and refuses to start with another `AGENT_ID`.

Values in the topology for this agent:

| Container | `IFP_SERVICE` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|
| `agent-ops-public-<cell>` | `agent-ops-public` | `<cell>-public` | `mcp` |

## What the stub does now

The same as the runtime stub: it reads its settings, answers `GET /healthz` and `GET /readyz`
with 200, and answers every other path with 501 and the standard error body.

## Build and test

Run from the repository root. Only Docker is needed. The images `ifp/python-base` and
`ifp/agent-runtime` must exist first (`docker compose build` does that).

```
docker build -f agents/ops/Dockerfile -t ifp/agent-ops .
docker build -f agents/ops/Dockerfile --target test .
```

## Not yet

The team layer, and the generated contract, tool list and instructions of this agent
(copied into the image at build time).
