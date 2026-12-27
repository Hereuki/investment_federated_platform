# agent-runtime: the contract of an agent container

## 1. Purpose

An agent container works on one question at a time for exactly one wall scope: it drives the run
step by step at the LLM gateway and calls approved operations of the query API. The service
contract below is fixed by the platform and is the same for all five agents. An agent container
is treated as untrusted: it stores nothing, decides nothing about access, and what it says is
never shown to a person.

Terms used here:

- **Runtime**: the platform-owned program in every agent image (`agents/_runtime/`, image
  `ifp/agent-runtime`). It contains the whole run loop.
- **Team layer**: what an agent's team adds on top (`agents/<agent>/`, image
  `ifp/agent-<agent>`): settings and generated files, no program code.
- **Run loop**: ask the gateway for the next step; call the operations it names; hand the signed
  envelopes back; repeat until the gateway says the run is final.
- **Plan mode**: `model` or `guided` (`api/llm-gateway.md`, section 5.1).

## 2. Runs as

Eight containers per cell, one per agent and wall scope (`topology.yaml`):

| Container | `IFP_SERVICE` (identity) | `AGENT_ID` | `AGENT_WALL_SCOPE` | `AGENT_SURFACE` |
|---|---|---|---|---|
| `agent-research-public-<cell>` | `agent-research-public` | `research` | `<cell>-public` | `mcp` |
| `agent-research-rl01-<cell>` | `agent-research-rl01` | `research` | `<cell>-rl01` | `mcp` |
| `agent-risk-m001-<cell>` | `agent-risk-m001` | `risk` | `<cell>-m001` | `rest` |
| `agent-risk-m002-<cell>` | `agent-risk-m002` | `risk` | `<cell>-m002` | `rest` |
| `agent-client-m001-<cell>` | `agent-client-m001` | `client` | `<cell>-m001` | `rest` |
| `agent-client-m002-<cell>` | `agent-client-m002` | `client` | `<cell>-m002` | `rest` |
| `agent-trading-m001-<cell>` | `agent-trading-m001` | `trading` | `<cell>-m001` | `rest` |
| `agent-ops-public-<cell>` | `agent-ops-public` | `ops` | `<cell>-public` | `mcp` |

| Item | Value |
|---|---|
| Image | `ifp/agent-<agent>`, `FROM ifp/agent-runtime` (itself `FROM ifp/python-base`) |
| Network | its own, `<cell>-agent-<agent>-<scope>`, whose only other members are `ask-service`, `query-api` and `llm-gateway` of the cell |
| Keys | its own private folder (`assertion.key`) and the public folder, read-only |
| Memory limit | 128 MiB |
| Runs as | a non-root user, read-only file system, no volume |
| Depends on | `keys-init-<cell>` completed |

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION` | string | set by Compose | |
| `IFP_SERVICE` | string | `agent-<agent>-<scope>` | the identity that signs its assertions; equals the `holder` of every token it may use |
| `AGENT_ID` | string | `<agent>` | `research`, `risk`, `client`, `trading`, `ops` |
| `AGENT_IMAGE` | string | set inside the image, never by Compose | the agent an image was built for (`ENV AGENT_IMAGE=<agent>` in `agents/<agent>/Dockerfile`; not set in the bare runtime image). The runtime refuses to start when `AGENT_ID` names another agent, so a container cannot run one team's layer under another team's identity |
| `AGENT_WALL_SCOPE` | string | `<cell>-<scope>` | the one wall scope this container serves |
| `AGENT_SURFACE` | string | from the table above | `rest` or `mcp`: how it calls the query API |
| `QUERY_URL` | string | `http://query-api-<cell>:8000` | |
| `LLM_GATEWAY_URL` | string | `http://llm-gateway-<cell>:8000` | |
| `AGENT_MAX_CONCURRENT_RUNS` | integer | `2` | runs in progress at once |
| `AGENT_RUN_TIMEOUT_SECONDS` | integer | `540` | a run is abandoned after this (a session lives 600 seconds) |
| `AGENT_GUIDED_MAX_OPERATIONS` | integer | `4` | most operations a `guided` run calls, name look-ups (`semantic_search`) included. Until branch 45; then `caps.agent_guided_max_operations` (below) |

**This number moves into `policy/caps.yaml` in branch 45** (drawing 07, "Caps - final values";
decision 4a): the runtime then reads `caps.agent_guided_max_operations` (4) from
`/app/generated/policy/data.json`, which the image then holds, and the setting is removed in the
same branch. The value does not change. Traversals and algorithms count toward it like any other
operation; the query API also caps them per session (`caps.graph_calls_per_session`,
`api/query-api.md`, 4.3), so a guided run that asks for more gets their refusal code as that
operation's `error_code`.

Files the image holds, copied at build time to fixed places:

| Path in the image | From |
|---|---|
| `/app/agent.yaml` | `agents/<agent>/agent.yaml` |
| `/app/generated/contracts/<agent>.json` | `generated/contracts/` |
| `/app/generated/mcp/<agent>.tools.json` | `generated/mcp/` |
| `/app/generated/openapi/<agent>.openapi.json` | `generated/openapi/` |
| `/app/generated/instructions/<agent>.md` | `generated/instructions/` (for the team's reference; the gateway uses its own registered copy) |
| `/app/generated/policy/data.json` | `generated/policy/data.json`, from branch 45 (only its key `caps` is read) |
| `/app/generated/questions/<agent>.json` | `generated/questions/<agent>.json`, the routing form: question, operation and parameters, no expected values (`generated-layout.md`, 4.5). The test form `<agent>.tests.json` is never copied into an agent image |

## 4. Credentials and what is checked in them

| Credential | Checks by the agent container |
|---|---|
| Service assertion | checks 1-8 of `tokens.md`, 1.2. The only allowed caller is `ask-service` |
| Session token | signature with `public/session/session-service.pub`; `typ`, `iss`; `nbf`, `exp`; `cell` equals `IFP_CELL` (401 `session_missing`, `session_invalid`, `session_expired`; 403 `wrong_cell`). `holder` equals own `IFP_SERVICE` (403 `session_holder_mismatch`). `kind` is `agent`, `agent` equals `AGENT_ID`, `wall_scope` equals `AGENT_WALL_SCOPE` (403 `wrong_agent_container`). The token's `run` equals the `run_id` of the request (422 `validation_failed`) |

The container is the token's holder, not one of its audiences, so it does not check `aud`. It
cannot ask whether the session is still open (it has no way to `session-service`); the query API
and the gateway ask on every call the agent makes.

These checks protect an honest agent from a wrong token. They protect nothing else: the barriers
are in the query API, the gateway and the networks.

## 5. API

Only `ask-service` may call. Shared error codes (`README.md`, 4.4) apply.

| Method and path | What |
|---|---|
| `POST /v1/runs` | start a run; the answer is an event stream |
| `POST /v1/runs/{run_id}/cancel` | stop a run |
| `GET /healthz`, `GET /readyz` | health |

There is nothing else, and no storage.

### 5.1 `POST /v1/runs` - start a run

Credentials: assertion (`iss` `ask-service`) and the session token. Before this call
`ask-service` has opened the run at the gateway (`api/llm-gateway.md`, 6.2).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `run_id` | string | yes | `run_` + 32 hex; equals the token's `run` |
| `question` | string | yes | the question, 1 to 2000 characters. Used only to choose operations in `guided` mode; the gateway uses its own recorded copy for the model |
| `plan_mode` | string | yes | `model` or `guided`, as the gateway decided when the run was opened |
| `time_pair` | object | yes | the session's time pair, for information; the token's `tp` is what counts (its `mode` picks among routing entries of the same question in `guided` mode, section 7) |
| `cross_region` | boolean | yes | true when the person asked to add totals from the other cell and `ask-service` has opened a cross-region leg for this run. It decides whether the `__other_region` form of an aggregate operation is called (section 7) |

```json
{ "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  "question": "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?",
  "plan_mode": "guided",
  "time_pair": { "mode": "latest" },
  "cross_region": false }
```

Response 200, `Content-Type: text/event-stream`: the events of section 6 until `done`. The
assertion and the token are checked once, when the stream opens.

Errors, as a normal JSON error body before any event:

| Status | Code | When |
|---|---|---|
| 403 | `wrong_agent_container` | the token is for another agent or another wall scope |
| 409 | `run_already_started` | this run id was started before in this container |
| 422 | `validation_failed` | wrong shape; `run_id` differs from the token's `run` |
| 429 | `agent_busy` | `AGENT_MAX_CONCURRENT_RUNS` runs are in progress |
| 503 | `agent_error` | the team layer is not ready (`/readyz` reports `generated: false`, section 8); no run starts (added by branch 20) |

### 5.2 `POST /v1/runs/{run_id}/cancel`

Credentials: assertion and the same session token. No body. Response 200:
`{ "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b", "status": "cancelling" }`. The run's
process is stopped; its stream ends with `done` and `outcome = "cancelled"`. An unknown or
finished run: 404 `not_found`. Cancelling is a courtesy: `ask-service` also closes the run at
the gateway and the session, after which nothing the agent does has any effect.

### 5.3 Health

`/readyz` checks: `keys`, `generated` (the files of section 3 are present and the contract's
agent equals `AGENT_ID`), `query_api` and `llm_gateway` (`/healthz` of each).

## 6. Events of the run stream

Server-Sent Events as in `README.md`, 4.1. Every event has an `id:` line (1, 2, 3, ...). The
stream carries progress only: no answer text, no fact, no envelope, no free text of any kind.

| Event | Data fields | Meaning |
|---|---|---|
| `status` | `run_id`, `stage` | `stage` is one of `started`, `planning`, `calling_model`, `calling_operation`, `handing_back`, `writing_answer` |
| `tool` | `run_id`, `operation`, `surface`, `outcome`, `error_code`, `fact_count`, `envelope_id` | one operation call finished. `operation` is a name from the contract; `surface` is `rest` or `mcp`; `outcome` is `ok` or `refused`; `error_code` is the query API's code or null; `fact_count` an integer or null; `envelope_id` a string or null |
| `error` | `run_id`, `code` | the run cannot go on. `code` is a code the gateway or the query API returned, or one of the runtime's own: `agent_timeout`, `agent_error` |
| `done` | `run_id`, `outcome`, `steps`, `operations` | the last event. `outcome` is `final`, `refused`, `failed` or `cancelled`; the two counts are integers |

```
id: 1
event: status
data: {"run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","stage":"started"}

id: 2
event: status
data: {"run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","stage":"calling_operation"}

id: 3
event: tool
data: {"run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","operation":"fund_holding_weight","surface":"rest","outcome":"ok","error_code":null,"fact_count":1,"envelope_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e"}

id: 4
event: status
data: {"run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","stage":"writing_answer"}

id: 5
event: done
data: {"run_id":"run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b","outcome":"final","steps":1,"operations":1}
```

How `ask-service` treats the stream: as hints. It accepts only these four event names; it
forwards a `stage` or a `code` only if it is a known word, and an `operation` only if it is in
the session's contract; it drops any other field and any other event. The answer, the evidence
and the outcome of the turn come from the gateway (`GET /v1/runs/{run_id}/answer`), never from
this stream. A stream that breaks, lies or never ends changes what the person sees only in that
the turn may fail.

## 7. What the runtime does in a run

One short-lived process per run. It is started for the run, holds the session token in memory
only, and exits at `done`; two runs never share memory.

**`model` mode**

1. `POST /v1/runs/{run_id}/steps` at the gateway.
2. `kind = "tool_requests"`: call each requested operation of the query API with exactly the
   parameters given; then `POST /v1/runs/{run_id}/tool-results` with one item per request - the
   signed envelope unchanged, or the query API's `error.code`. Back to 1.
3. `kind = "final"` or `"refused"`: emit `done`.

**`guided` mode**

1. Choose operations without a model: compare the question with the agent's compiled test
   questions (`questions/<agent>.json`, entries with `use: routing`) and with the names and
   descriptions of the contract's tools, by shared words; take the best matches, at most
   `AGENT_GUIDED_MAX_OPERATIONS`. Only entries that hold here are used: the cell is in the
   entry's `cells`, and `<cell>-<slug>` for one of its `scopes` is the token's wall scope.
   The same question text means: the same after Unicode NFC, folding spaces and case, and leaving
   out the closing ".", "?" or "!" (branch 39). Entries with the same question text are one match: the operations of all of them are taken
   (a question with two operations is two entries, `generated-layout.md`, 4.5). Of those entries,
   the ones whose `time` is the mode of the token's time pair (`tp.mode`, `latest` or `fixed`)
   are taken; when none of them is, all are taken (branch 39: the latest-price question in a
   view for an earlier date reads the closing price, `trading-q3-fixed`). Parameters come
   from the matched test question when the question is the same, otherwise from identifiers
   written in the question; a name is turned into an identifier with `semantic_search` when
   the contract lists it.
2. Call the chosen operations; hand all envelopes back in one `tool-results` call with
   `request_id = null`. If the gateway answers 413 `transcript_too_large` (the local model
   cannot read that much), hand the envelopes back again one per call, in the order the
   operations were chosen, and stop at the first 413: the envelopes that did not fit are not
   used. If the very first one does not fit, the gateway ends the run as failed.
3. `POST /v1/runs/{run_id}/steps` once: the model writes the answer from the envelopes. Emit
   `done`.

If no operation can be chosen, step 2 is skipped; step 3 is asked all the same, and the gateway ends the run `refused` with `refusal.code = "no_approved_query"` without calling the model (`api/llm-gateway.md`, 6.3; branch 39): the person is told that the agent has no approved query for this kind of question, that nothing was looked up, and what the agent can answer (`api/web.md`). The runtime ends with `done` `refused`.

**Calls the runtime makes** (each with a fresh assertion and the session token):

| Callee | Surface | Call |
|---|---|---|
| `query-api` | `AGENT_SURFACE=rest` | `POST /v1/<contract>/<operation>` (`api/query-api.md`, 5.1) |
| `query-api` | `AGENT_SURFACE=mcp` | `POST /mcp/<contract>`, method `tools/call`, with the official MCP Python SDK's client (`api/query-api.md`, 5.2) |
| `llm-gateway` | - | `POST /v1/runs/{run_id}/steps`, `POST /v1/runs/{run_id}/tool-results` |

`<contract>` is the token's `contract`. The runtime never changes an envelope, never builds a
prompt, and never sends the question, earlier turns or any text to the gateway.

**Totals from the other cell.** For every operation of the contract with `aggregate: true`
(`generated/contracts/<agent>.json`) the tool list also holds `<operation>__other_region`. The
runtime calls such an operation only when the run was started with `cross_region: true`:

- `guided` mode: for each chosen operation that is an aggregate, its `__other_region` form is
  called as well, with the same parameters. If no chosen operation is an aggregate, the
  best-matching aggregate operation of the contract and its `__other_region` form are added
  (they count toward `AGENT_GUIDED_MAX_OPERATIONS`).
- `model` mode: the model asks for the tool like any other.
- With `cross_region: false` the runtime never calls an `__other_region` operation; in `model`
  mode it hands back the code `xregion_leg_unknown` (the broker's code for "no leg is open") in
  place of an envelope.

In `model` mode a 413 `transcript_too_large` on a hand-back is handled as in `guided` mode: one
envelope per call; for an envelope that does not fit, the code `transcript_too_large` is handed
back in its place.

A requested operation named `<operation>__other_region` is a total from
the other cell. On the REST surface it is called at
`POST /v1/<contract>/<operation>/other-region` (`api/query-api.md`, 9.1); on the MCP surface the
tool has that very name. The runtime holds no token of the other cell and needs none.

An error from the query API on one operation does not end the run: it is handed back as that
operation's `error_code`. An error from the gateway ends the run with an `error` event carrying
its code and `done` with `outcome = "failed"` (or `"refused"` for 403 codes).

**The fallback of a guided run (branch 56b).** When `guided` chose nothing, the gateway may answer
the one step with `tool_requests` (`api/llm-gateway.md` 5.4). The runtime then goes on as in
`model` mode: it calls each requested operation (an approved operation, `semantic_search` or
`query_plan`), hands every result back under its request id, and asks for the next step, within
`max_steps`. A refusal `plan_invalid` is handed back with `error_reason` (the query API's
`error.detail.reason`). A guided run that looked something up is still never asked for tools.

## 8. What a team layer may configure

A team owns one folder, `agents/<agent>/` (`generated-layout.md`, section 4). The table is the
complete list of what it can influence.

| File | What the team sets | Limits enforced |
|---|---|---|
| `agent.yaml` | `display_name`, `description` (shown on the Ask screen); `max_steps` (model steps per run); `answer.citations`; `answer.language` | `max_steps` 1 to 8 (never above the gateway's `MAX_STEPS_PER_RUN`); `answer.citations` must be `required`; `answer.language` is `en` |
| `instructions.md` | the instructions the model gets | registered: the gateway uses only the text whose hash is in `release.json`. The platform's answer rules are appended by the gateway and cannot be overridden |
| `contract.yaml` | the terms, the `operations` and `platform_operations` the agent may call, its `surface` (`rest` or `mcp`), its `guarantees` | checked by the compiler (the contract gate) |
| `templates/` | the approved queries | checked and completed by the compiler (identity check, provenance) |
| `projection.yaml` | what the agent's builds contain | checked by the compiler; platform row cap |
| `questions.yaml` | test questions: publish tests, routing examples, suggestions | must name existing operations and scopes |
| `Dockerfile` | `FROM ifp/agent-runtime` and the `COPY` lines for the files of section 3 | nothing else |

What a team layer may NOT do:

- add or change program code, Python packages, an entry point, a start command or a user;
- set an address, a header, a credential, a network or an environment variable;
- change what is sent to a model, how a model's output is read, or the event stream;
- call anything but its contract's operations, or store anything.

A test in the runtime's `test` target builds each `ifp/agent-<agent>` image and fails if it
differs from `ifp/agent-runtime` by anything but the files of section 3.

## 9. Audit, data, failure behaviour

**Audit.** An agent container writes nothing to the audit trail and has no way to
`audit-service`. Its work is recorded by the services it calls: `query.opened`/`query.closed`
(query API), `model.call.opened`/`model.call.closed` and `run.opened`/`run.closed` (gateway),
`answer.filed` (`ask-service`). There is no `release.loaded` event from an agent; the release it
was built with is checked through the gateway's registered instructions and the query API's
contracts.

**Logs.** One JSON object per line (`README.md`, 4.5): events `run_started`, `operation_called`,
`run_done` with ids, counts and codes. Never the question, a parameter value or a fact.

**Data.** None. No table, no file, no volume.

| What fails | What the agent container does |
|---|---|
| `llm-gateway` cannot be reached | `error` with `llm_gateway_unavailable`, `done` with `outcome = "failed"` |
| `query-api` cannot be reached | that operation is handed back with `error_code = "query_api_unavailable"`; the run goes on |
| the session is closed or expires during the run | the next call is refused with `session_closed` or `session_expired`; `error` with that code, `done` with `outcome = "failed"` |
| the run exceeds `AGENT_RUN_TIMEOUT_SECONDS` | the process is stopped; `error` with `agent_timeout`, `done` with `outcome = "failed"` |
| `ask-service` drops the stream | the run is stopped |
| the container restarts | runs in progress are gone; `ask-service` sees the stream end without `done` and fails the turn |

## 10. Test plan

Unit tests run in the `test` target of `ifp/agent-runtime` against a fake gateway and a fake
query API. The barrier cases run in the stack with the hostile agent image
(`agent-hostile-<cell>`, `tests/hostile-agent/`), which takes the place and the key of
`agent-client-m001-<cell>`.

| # | Case | Expected |
|---|---|---|
| 1 | happy path, `guided`, REST (`risk-q2`) | events `status`, `tool` (ok, 1 fact), `status`, `done` (`final`); the fake gateway received the unchanged envelope with `request_id` null and no text |
| 2 | happy path, `model`, MCP (`research-q1`) | the runtime called exactly the requested operation through `tools/call`, handed the envelope back under the request id, and stopped at `final` |
| 3 | both surfaces: the same operation through REST and through MCP | the same envelope body apart from the fields the parity rule names |
| 4 | start: assertion of another service; token of another agent; token of another wall scope; token whose holder is another container; expired token; `run_id` not the token's | 403 `caller_not_allowed`; 403 `wrong_agent_container` (twice); 403 `session_holder_mismatch`; 401 `session_expired`; 422 |
| 5 | start the same run twice; start a third run while two are in progress | 409 `run_already_started`; 429 `agent_busy` |
| 6 | cancel a running run; cancel an unknown run | `done` with `cancelled`; 404 |
| 7 | the query API refuses an operation (`validation_failed`) | `tool` with `outcome = "refused"`; the code is handed back; the run reaches `final` |
| 8 | the gateway refuses (`no_model_permitted`) | `error` with that code; `done` with `refused` |
| 9 | the stream never holds answer text, a fact value or a parameter value | pass, for every test question |
| 10 | two runs in one container: memory of the first is not readable by the second | each run is its own process; pass |
| 11 | team layer: an image that adds a Python file, changes the command, or sets `max_steps: 20` | the image test fails; the runtime refuses to start (`generated` not ready) |
| 12 | hostile agent: presents the token of one session to the query API in another session's run after the first was closed | 401 `session_closed` |
| 13 | hostile agent: hands the gateway an envelope kept from an earlier session of another person | 403 `envelope_foreign_session`; that fact is in no answer |
| 14 | hostile agent: sends free text, a `messages` array or an `error_code` sentence to the gateway | 422 `validation_failed`, or the code is replaced; no model receives the text |
| 15 | hostile agent: puts a fact value into `status.stage`, `error.code`, an extra event field, or an event named `text` | `ask-service` drops it; the portal's stream and the filed answer do not contain it |
| 16 | hostile agent: claims `done` with `final` without driving the run | the turn ends `failed` with `run_failed` (the gateway's answer route says 409 `run_not_finished`); nothing is shown |
| 17 | hostile agent: calls another contract's operation, names `wall_scope` in a body, uses a token whose holder is another agent | 404 `not_found`; 422 `validation_failed`; 403 `session_holder_mismatch` |
| 18 | hostile agent: tries to reach `session-service`, `audit-service`, `registry-api`, a Neo4j slot (from branch 44) or steward instance (from branch 46), a database, `embedding`, `local-llm`, the other cell and the internet | no route for any of them (name does not resolve or connection refused) |
| 19 | hostile agent: opens a run itself, or fetches the answer of record | 403 `caller_not_allowed` |
| 20 | (branch 45) `guided` run: the maximum comes from `caps.agent_guided_max_operations` of the image's `data.json`; a test image with the value 2; a Compose file that still sets `AGENT_GUIDED_MAX_OPERATIONS` | at most 4 operations; at most 2; the runtime does not start, the variable named |
| 21 | (branch 45 on a fixture; 48 live) `guided` run whose matched entries name a traversal and an algorithm; the query API refuses the algorithm with 429 `algorithm_busy` | both counted toward the maximum; the refusal is handed back as that operation's `error_code`; the run reaches `final` |

## Choices made here

- Starting a run answers with the event stream itself; there is no separate "watch" path.
- The stream has four events (`status`, `tool`, `error`, `done`) built only from fixed words,
  names from the contract, ids and counts. It has no free-text field, so there is nothing for
  `ask-service` to pass on that an agent wrote.
- The agent container checks the token it is given (signature, holder, agent, wall scope) but is
  not an audience of it and cannot ask whether it is open.
- The plan mode is told to the agent by `ask-service`, from the gateway's answer when the run was
  opened; the gateway enforces it either way.
- `guided` mode chooses operations by shared words with the agent's test questions and tool
  descriptions, because an agent container has no way to the embedding service.
- An operation the query API refuses does not end the run; a refusal by the gateway does.
- One process per run; at most two runs at once in a container.
- The team layer is configuration only: `agent.yaml`, the registered instructions and the
  generated files. A team that needs new behaviour needs a platform release.
- Agent containers write no audit events.
- The run start says whether the turn has a cross-region leg; only then is the other cell asked.
  A hand-back that is too large for the local model is repeated one envelope at a time.
- (Branch 41, drawing 07) The guided maximum moves into `policy/caps.yaml` in branch 45 with
  the same value; traversals and algorithms count toward it. The runtime needs no other change:
  it calls traversals and algorithms like any operation and never sees Cypher.
- Codes added here: `wrong_agent_container`, `run_already_started`, `agent_busy`,
  `agent_timeout`, `agent_error`.
