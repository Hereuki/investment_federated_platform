# agent-runtime

The image `ifp/agent-runtime`: the platform-owned agent runtime. The five agent images
(`agents/research`, `risk`, `client`, `trading`, `ops`) start from it and add their team layer,
which is files only. An agent container works on one question at a time for exactly one wall
scope: it drives the run step by step at the LLM gateway and calls approved operations of the
query API. It is untrusted: it stores nothing, decides nothing about access, writes no audit
event, and what it says is never shown to a person.

Contract: `docs/contracts/api/agent-runtime.md`. Test plan: `docs/test-plans/agent-runtime.md`
and `TESTPLAN.md` here.

## What is built (branch 20) and what is not yet

| Part | State |
|---|---|
| 5.1 `POST /v1/runs` (ask-service; the section 4 checks), the event stream of section 6 | built |
| 5.2 `POST /v1/runs/{run_id}/cancel` | built |
| 5.3 `/healthz`, `/readyz` (`keys`, `generated`, `query_api`, `llm_gateway`) | built |
| 7 one process per run (`app.worker`), at most `AGENT_MAX_CONCURRENT_RUNS`, `AGENT_RUN_TIMEOUT_SECONDS` | built |
| 7 `guided` mode: the choice from the routing form and the tool list, 413 handling, totals of the other cell | built |
| 7 `model` mode: the tool loop, `__other_region` without a leg, 413 handling | built (the gateway's stub asks for no tool on the slice question; the hosted route is branch 29) |
| REST surface | built |
| MCP surface (official SDK client, stateless revision 2026-07-28) | built, tested against a stand-in; against the real query-api since branch 26 (`checks/teams/`: L3, and L4 step 5b in the agents' own containers) |
| 8 the team layer, files only, checked at start and by the image test | built |
| The Risk team layer (`agents/risk`) | built: `agent-risk-m001-<cell>`, `agent-risk-m002-<cell>` run it |
| The other four team layers (`agents/research`, `client`, `trading`, `ops`) | built in branch 25: all sixteen agent containers report `generated: true`; the checks of the five teams are in `checks/teams/` |

## For the branches that use it

### Branch 21, ask-service: how to start the agent for a run

1. Open the session (session-service) with the run id, the conversation and turn ids and the
   question hash; the token's `holder` is `agent-<agent>-<scope>`.
2. Open the run at the gateway (`POST /v1/runs`, `api/llm-gateway.md` 6.2). Its answer gives
   `plan_mode`.
3. Start the agent: `POST http://agent-<agent>-<scope>-<cell>:8000/v1/runs` with
   - `X-IFP-Assertion` of `ask-service`, audience = the container's identity
     (`agent-risk-m001`, the `IFP_SERVICE` without the cell), path `/v1/runs`;
   - `Authorization: Bearer <session token>`;
   - body exactly `{"run_id", "question", "plan_mode", "time_pair", "cross_region"}`:
     `run_id` = the token's `run`; `question` = the text the gateway was given (1 to 2000
     characters; used only to choose operations in `guided` mode); `plan_mode` = the gateway's;
     `time_pair` = `{"mode": "latest"}` or `{"mode": "fixed", "as_of", "known_at"}`;
     `cross_region` true only when a leg was opened for this run.
4. The answer is `200 text/event-stream`: `status` (stages `started`, `planning`,
   `calling_model`, `calling_operation`, `handing_back`, `writing_answer`), `tool` (operation,
   surface, outcome `ok`/`refused`, error code, fact count, envelope id), `error` (code), `done`
   (outcome `final`, `refused`, `failed`, `cancelled`; steps; operations). Ids count 1, 2, 3; a
   `: keep-alive` comment every 15 s. The stream ends after `done` and the process of the run has
   exited. Treat it as hints only (section 6): the answer comes from the gateway's
   `GET /v1/runs/{run_id}/answer`.
5. Refusals before the stream, as JSON error bodies: 401 assertion and session codes; 403
   `caller_not_allowed`, `wrong_cell`, `session_holder_mismatch`, `wrong_agent_container` (the
   token is for another agent, scope or kind); 409 `run_already_started`; 422
   `validation_failed` (shape, or `run_id` is not the token's `run`); 429 `agent_busy` (two runs
   in progress); 503 `agent_error` (the team layer is not ready: `/readyz` `generated` false).
6. To stop: `POST /v1/runs/{run_id}/cancel` with the assertion and the same session token, no
   body: 200 `{"run_id", "status": "cancelling"}`; the stream ends with `done` `cancelled`. An
   unknown or finished run: 404 `not_found`. Dropping the stream also stops the run's process.

What the agent needs from ask-service: nothing but the above. It never asks ask-service for
anything; it cannot reach session-service (the query API and the gateway ask whether the
session is open on every call it makes), so ask-service must keep the session open until the
stream has ended and the answer is fetched, and close it afterwards.

Error codes in `error` events: the gateway's code for a refusal of a step or a hand-back
(`no_model_permitted`, `session_closed`, `run_closed`, `step_limit_reached`, ...),
`llm_gateway_unavailable`, `agent_timeout` (the time limit), `agent_error` (anything else,
including a process that ended without `done`). Outcome `refused` for a gateway 403, otherwise
`failed`. An error of the query API never ends a run: it is handed back as that operation's code.

Exit codes: the server exits with 0 on SIGTERM (its runs' processes are stopped first). A run's
process exits with 0 after `done`, 1 on an error of its own (the server then sends `error`
`agent_error` and `done` `failed`), and is killed by SIGTERM on cancel, time limit or a dropped
stream.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app`. Runs as user 10001
with a read-only root file system, 128 MiB, no swap needed (measured below). An agent container
sits alone on its own network with `ask-service`, `query-api` and `llm-gateway`. Key files: its
own `assertion.key` (identity `agent-<agent>-<scope>`) and the public folder.

A run: the server checks the start, starts `python -m app.worker`, writes the start (with the
session token) to the process's stdin and closes it, and relays the event lines the process
writes on stdout, each checked against the four event shapes (`app/events.py`); the process
sends everything else it might print to stderr. The token is held by the run's process only.

## Settings

Environment variables only (`app/config.py`). The topology sets the first eight.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION` | text | the cell | `<cell>`, `<CELL>` |
| `IFP_SERVICE` | text | the identity: `agent-<AGENT_ID>-<scope>` | `agent-<agent>-<scope>` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | text, optional | `/run/ifp/keys`, `info` | |
| `AGENT_ID` | `research`, `risk`, `client`, `trading`, `ops` | the agent | `<agent>` |
| `AGENT_WALL_SCOPE` | text | the one wall scope, of this cell, the identity's scope | `<cell>-<scope>` |
| `AGENT_SURFACE` | `mcp`, `rest` | how the query API is called; must be the contract's `surface` | from the table of section 2 |
| `QUERY_URL`, `LLM_GATEWAY_URL` | text | the cell's query-api and llm-gateway | `http://query-api-<cell>:8000`, `http://llm-gateway-<cell>:8000` |
| `AGENT_MAX_CONCURRENT_RUNS` | 1 to 8, default 2 | runs in progress at once | |
| `AGENT_RUN_TIMEOUT_SECONDS` | 5 to 600, default 540 | a run is stopped after this | |
| `AGENT_IMAGE` | text | set inside each agent image, never by Compose: the image refuses another `AGENT_ID` | not in the topology |

The most operations a guided run calls (4, name look-ups included) is no setting since branch
45: it is the cap `agent_guided_max_operations` of `policy/caps.yaml`. The image's build copies
`generated/policy/data.json` to `/app/generated/policy/data.json` and the runtime reads only its key
`caps`; without the cap the container starts, is not ready and refuses runs. A Compose file that
still sets `AGENT_GUIDED_MAX_OPERATIONS` stops the start, the variable named (contract case 20).

## Build and test

From the repository root; Docker only. The base image must exist first (`docker compose build`,
or by hand `docker build -f deploy/images/python-base/Dockerfile -t <tag> .`).

```
docker build -f agents/_runtime/Dockerfile --target test --build-context ifp/python-base=docker-image://<tag> .     # L1
docker build -f agents/risk/Dockerfile --target test --build-context ifp/agent-runtime=docker-image://<runtime tag> .  # L1, Risk
sh agents/_runtime/checks/l3.sh                                                                                      # L2 and L3
sh agents/_runtime/checks/slice_check.sh                                                                             # the slice on the running platform
```

L1 runs the unit tests while the image builds: the application with strict stand-ins for the
gateway and the query API served on the loopback (`tests/fakes.py`, each at least as strict as
the real service on what the agent sends: credentials, `{}` for a step, the hand-back's shape,
envelope signatures, session and run, request ids, the input schemas), real run processes, test
keys, and the repository's own team layer and generated files.

L2 and L3 (`checks/l3.sh`, project `ifp-t20`, no published port, removed at the end) lay
`compose.test.yaml` over the query API's stack test: the real databases, jobs, ingestion,
audit-service, Keycloak, catalog, registry, session-service, opa, ten Ontop slots, the builder
and first-builds, query-api, and here the real gateway (`LOCAL_ROUTE=stub`) and the real
`agent-risk-m001-eu` image on its own internal network, 128 MiB without swap. A test client with
ask-service's identity and keys signs rob.risk in and plays ask-service (`checks/slice_check.py`).
The steps are listed at the top of the script.

### The slice check on the running platform

After `docker compose up --build -d` (the real local model) or `IFP_LOCAL_ROUTE=stub docker
compose up --build -d` (the stub), and the welcome banner:

```
sh agents/_runtime/checks/slice_check.sh
COMPOSE="docker compose -p ifp-main" sh agents/_runtime/checks/slice_check.sh
```

It signs rob.risk in through `portal-eu`, then in `ask-service-eu` (its key, its question-hash
key, its networks) opens the session, resolves the live build, opens the run at the gateway,
starts `agent-risk-m001-eu`, reads its stream, fetches and verifies the answer of record, closes
the session, and prints the answer of record. The gateway's `LOCAL_ROUTE` decides the answer
checks (branch 28): with `stub` every statement of the envelope in order, one citation per fact;
with `llama` (LLM-32, ARK-12) the real model's text: the model record names `Qwen3-4B-Q4_K_M` in
the cell, at least one citation, every cited fact in the envelope, every figure of the text in
the envelope's facts.

### Guided mode with the real local model (branch 28)

No change of the guided plan was needed: the runtime chooses the operations, hands every
envelope back before its one step, and the gateway asks the model only to write the answer. What
was tuned is the waiting: the gateway's llama route now bounds a whole step, its repair attempt
included, by `LOCAL_TIMEOUT_SECONDS` (300 s), so the runtime's step time-out of 330 s
(`app/callees.py`) is always the longer one; one step plus the operations fit in
`AGENT_RUN_TIMEOUT_SECONDS` (540) and ask-service's `TURN_TIMEOUT_SECONDS` (540)
(`tests/test_local_route.py`). The answer times are measured at integration (LLC-05, LLC-10 in
`tests/local-model/`); `agent_guided_max_operations` stays 4 until those figures say otherwise
(more envelopes make a longer prompt; the gateway's budget of 9,000 characters and the 413
hand-back of section 7 already bound it).

## Choices

Where the contract was silent or said two things:

1. **The token's audience.** The container is the holder, not an audience, so it does not check
   `aud` for itself (section 4). It verifies the token with the shared library as an audience
   every agent session names, `llm-gateway`; a token without it is not an agent session and is
   answered 403 `wrong_agent_container`, like another kind of session. The image holds no policy
   data, so the token's walls are taken as signed (`walls.NOT_HELD`).
2. **A team layer that is not ready** does not stop the process (that would stop the container
   in a restart loop): `/readyz` says `generated: false` and every start is 503 `agent_error`.
   The checks: `agent.yaml` has exactly its five keys, `max_steps` 1 to 8, citations `required`,
   language `en`; `generated/` holds exactly the five files of section 3 (so never the test
   form); the compiled contract is this agent's, its surface is `AGENT_SURFACE` and its
   `max_steps` is `agent.yaml`'s; the tool list and the REST description name exactly the
   contract's operations; the routing form has no expected value.
3. **The image test** (section 8: "builds each image and fails if it differs") cannot build
   images inside a build: L1 checks each `agents/<agent>/Dockerfile` line by line
   (`tests/test_team_layer.py`), L2 compares the built `ifp/agent-risk` with `ifp/agent-runtime`
   file by file and by command, user and environment (`checks/l3.sh`, step 0).
4. **`guided` choice.** The same question (NFC, trimmed, spaces folded, case folded) as a
   routing entry that holds here wins, with that entry's parameters. Otherwise the operations
   with the most shared words (at least 2; common words left out, as the gateway's stub does)
   win, ties included; each required parameter must be an id written in the question that fits
   the parameter (a digit in it, its pattern, the prefix of the description's example). An
   operation without all its parameters is not called; if the contract lists `semantic_search`,
   one search with the question's words is made and an id of the parameter's kind taken from its
   facts (since branch 26 the search answers; before, its 501 made nothing be chosen). Platform
   operations are not chosen by words.
5. **Errors handed back in `guided` mode.** A refused operation is handed back as its code with
   `request_id` null (the gateway accepts that before the first step), so the answer of record
   names the reason (ART-05).
4a. **Routing entries of platform operations** (branch 25). The routing form may name a platform
   operation of the contract (`generated-layout.md` 4.5 limits only `publish_test` to templates;
   research, trading and ops have such entries). Such an entry is chosen by the same question
   only (step 2), never by shared words; an entry naming an operation the contract does not have
   still makes the layer not ready. Before branch 25 every such layer was refused.
6. **`max_steps` of `agent.yaml`** limits `model` runs in the runtime too: after that many steps
   the run ends with `error` `step_limit_reached` (the gateway's own limit is 8).
7. **A requested tool outside the contract** (ART-04) is never called; the run ends (`error`
   `agent_error`, `done` `failed`) - an `error` event means "the run cannot go on".
8. **`__other_region` without a leg** is handed back as `xregion_leg_unknown` without a call, and
   without a `tool` event (no operation was called).
9. **An MCP refusal at the HTTP level** (steps 1 to 4 of the query API) is turned by the SDK into
   a bare JSON-RPC error; the runtime reads the platform's error code from the HTTP answer first,
   so it hands back e.g. `session_closed`, as over REST.
10. **Retries.** A connection that cannot be made is tried again for 5 seconds (services start in
    any order); a request that was sent is never sent again (a step is not idempotent).
11. **Logs.** The server writes `run_started`, `operation_called`, `run_done` (ids, counts,
    codes) and `run_cancelled`; never the question, a parameter, a fact or a token.

## Measured

On the development machine (Windows 11, Docker Desktop), one run each:

- L1: 116 passed, 33 expected to fail (their branches or levels), about 3 minutes.
- L1 of the Risk image: 28 passed, 11 expected to fail. L1 of the hostile image: 8 cases pass.
- L2/L3 (`checks/l3.sh`, project `ifp-t20`): every step ok. first-builds-eu made the EU builds
  145 s after the start. The image test: `ifp/agent-risk` adds 12 paths (the six files and their
  folders) to `ifp/agent-runtime` and removes none. Two turns at once: both final; the
  container's memory peak (cgroup `memory.peak`, page cache included) 100 MiB of 128 without
  swap, 44 MiB after the runs; nothing killed. A run's process costs about 28 MiB while it runs.
- The full platform (project `ifp-main`, every volume new except the model volume,
  `IFP_LOCAL_ROUTE=stub`): `docker compose up --build -d` returned after 285 s, `welcome` exited
  0 at 286 s (`Views built: EU 8 of 8 live    US 8 of 8 live`), every container healthy or done
  with exit code 0; the 16 agent containers healthy (the two Risk ones per cell ready, the other
  twelve `generated: false`). `checks/slice_check.sh`: all ok, the answer of record printed;
  `services/query-api/checks/slice_check.sh`: all ok. agent-risk-m001-eu used 41 MiB idle after
  the turn. `docker compose stop`: 32 s, 118 containers with exit code 0, 3 with 143 (the two
  Kafka brokers and Keycloak), every agent container 0.
