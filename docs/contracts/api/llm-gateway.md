# llm-gateway

## 1. Purpose

The LLM gateway is enforcement point EP4 and the only way to a language model. It owns the
transcript of every run: it accepts only the registered instructions, the recorded question,
history built by the platform and signed envelopes of the same session, decides which model may
receive that data, and records the answer of record. It never accepts free text from an agent
and never sends data to a route the routing rule does not permit.

Terms used here:

- **Run**: one agent working on one question. Its id is the `run` claim of the session token.
- **Transcript**: everything a model is shown in a run, in order. Kept by the gateway only.
- **Step**: one call to a model inside a run.
- **Route**: `local` (a model inside the cell) or `hosted` (the vendor's API outside).
- **Backend**: what stands behind a route: `llama` (the `local-llm` container) or `stub` (a
  built-in stand-in) for `local`; `anthropic` for `hosted`.
- **Plan mode**: `model` (the model chooses operations) or `guided` (the agent runtime chooses
  them and the model only writes the answer).
- **Answer of record**: the final model output as the gateway recorded it. Only this is filed
  and shown to a person.

## 2. Runs as

| Item | Value (from `topology.yaml`) |
|---|---|
| Container | `llm-gateway-<cell>` |
| Image | `ifp/llm-gateway` (`services/llm-gateway/`); holds `generated/contracts/`, `instructions/`, `mcp/`, `policy/data.json`, `release.json` |
| Networks | `<cell>-control`, `<cell>-llm-local`, `<cell>-llm-out`, the eight agent networks |
| Keys | own private folder (`assertion.key`, `question-hash.key`) and the public folder |
| Memory limit | 256 MiB |
| Depends on | `keys-init-<cell>` completed |

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | `IFP_SERVICE` = `llm-gateway` |
| `SESSION_URL`, `OPA_URL`, `AUDIT_URL` | string | the cell's services | session state, policy, audit |
| `LOCAL_ROUTE` | string | `llama` | backend of the local route: `llama` or `stub` (Compose variable `IFP_LOCAL_ROUTE`) |
| `LOCAL_LLM_URL` | string | `http://local-llm-<cell>:8000` | the llama.cpp server |
| `LOCAL_PLAN_MODE` | string | `guided` | plan mode of runs on the local route |
| `HOSTED_PLAN_MODE` | string | `model` | plan mode of runs on the hosted route |
| `ANTHROPIC_API_KEY` | string | empty | empty = the hosted route is "not configured" and never chosen |
| `HOSTED_BASE_URL` | string | `https://api.anthropic.com` | tests: `http://fake-anthropic:8000` (Compose variable `IFP_HOSTED_BASE_URL`) |
| `HOSTED_MODEL` | string | `claude-opus-5-5` | hosted model name (Compose variable `IFP_HOSTED_MODEL`) |
| `HOSTED_PROXY_URL` | string | `http://llm-egress-<cell>:8000` | the only way out; every hosted call goes through it |
| `CELL_SYNTHETIC_DEMO` | boolean | eu `false`, us `true` | the cell is marked "synthetic demo data" |
| `HOSTED_EFFORT` | string | `medium` | sent as `output_config.effort` |
| `HOSTED_MAX_TOKENS` | integer | `4096` | `max_tokens` of a hosted call |
| `HOSTED_TIMEOUT_SECONDS` | integer | `120` | time limit of one hosted call |
| `HOSTED_REFUSAL_FALLBACK` | string | `default` | `default` = ask the vendor to re-run a declined request on its fallback model inside the same call; `off` = a decline simply ends the run |
| `LOCAL_MAX_TOKENS` | integer | `512` | most tokens the local model may write |
| `LOCAL_TIMEOUT_SECONDS` | integer | `300` | time limit of one local call |
| `LOCAL_HEALTH_INTERVAL_SECONDS` | integer | `5` | how often the gateway asks the llama.cpp server's `GET /health` (`LOCAL_ROUTE=llama`); its last answer is `available.local` (5.3, branch 39) |
| `LOCAL_PROMPT_BUDGET_CHARS` | integer | `9000` | largest transcript the local route accepts (the model's window is 4096 tokens). Until branch 45; then `caps.local_prompt_budget_chars` (below) |
| `LOCAL_RESULTS_RESERVE_CHARS` | integer | `3000` | the part of that budget kept free at open for this turn's own envelopes; history may use the rest. Until branch 45; then `caps.local_results_reserve_chars` |
| `LOCAL_FACTS_PER_ENVELOPE` | integer | `12` | most facts of one envelope shown to the local model (the envelope itself keeps every fact; the hosted route and registered systems are not cut). Until branch 45; then `caps.local_facts_per_envelope` |
| `MAX_STEPS_PER_RUN` | integer | `8` | hard cap on steps of one run |
| `MAX_ENVELOPES_PER_RUN` | integer | `16` | hard cap on envelopes handed back in one run |
| `RUN_KEEP_SECONDS` | integer | `900` | how long a finished run stays readable in memory |

**The three local-route numbers move into `policy/caps.yaml` in branch 45** (drawing 07, "Caps
- final values"; decision 4a). From branch 45 the gateway reads `caps.local_prompt_budget_chars`
(9000), `caps.local_results_reserve_chars` (3000) and `caps.local_facts_per_envelope` (12) from
`generated/policy/data.json`, which the image holds; the three settings above are removed in the
same branch, and a Compose file that still sets one of them stops the start (exit 1, the
variable named, as for any unknown setting of `ifp_common.settings`*). The start check that the
reserve is smaller than the budget then compares two numbers of one source: a release whose caps
break it does not start (exit 2, log event `caps_invalid`). The values do not change.

## 4. Credentials and what is checked in them

| Credential | Checks |
|---|---|
| Service assertion | checks 1-8 of `tokens.md`, 1.2; allow-list per path in section 6 |
| Session token | checks 1-7 of `tokens.md`, 3.3, audience name `llm-gateway`. Check 6: an `agent-` caller must equal `holder`. Check 7: `GET /v1/sessions/{sid}/state` at `session-service` on every request, never cached. Also: `kind` is `agent` (403 `session_kind_not_allowed`), and the `run_id` in the path equals the token's `run` (404 `not_found`) |
| Signed envelopes | `tokens.md`, 4.6, first two rows (section 6.4) |
| Keycloak token, approval token | never accepted |

The vendor API key is held by this service only. It never appears in a response, a log line or
an audit event.

## 5. The run protocol

```
ask-service            llm-gateway                 agent container            query-api
    | POST /v1/runs  ------> |  (question + history; route decided; nothing sent to a model yet)
    | <----- 201 route ----- |
    | POST /v1/runs (start) ---------------------------> |
    |                        | <-- POST .../steps ------ |     next step
    |                        | --- tool_requests ------> |
    |                        |                           | -- operations --------> |
    |                        |                           | <-- signed envelopes -- |
    |                        | <-- POST .../tool-results |     hand back
    |                        | <-- POST .../steps ------ |     next step
    |                        | --- final (no text) ----> |
    | GET .../answer ------> |  (answer of record + transcript envelopes)
```

Rules that hold for the whole run:

1. One run per session. The transcript lives in the gateway's memory and nowhere else.
2. A model is shown only: the registered instructions of the session's agent, the question
   given at open (its keyed hash must equal the token's `qh`), the history given at open, the
   tool list of the session's contract, and the bodies of verified envelopes.
3. The agent can add exactly one kind of thing to the transcript: a signed envelope of this
   session and this run. It can send no text, no instruction, no earlier turn.
4. The route is decided when the run is opened and never changes. Before every step the routing
   rule is asked again with the stamps of all envelopes so far; if the run's route is no longer
   permitted, the run is refused. It is never moved to another route.
5. The transcript is append-only. What a model wrote is passed back unchanged at the next step.
6. The agent is never given the answer text. `ask-service` fetches it on the platform side.

### 5.1 Plan modes

| | `model` | `guided` |
|---|---|---|
| Who chooses operations | the model, by asking for tools | the agent runtime, from the contract's approved operations |
| Tools offered to the model | the contract's tool list | none |
| Step 1 returns | `tool_requests` (or `final`) | `final`, written from the envelopes handed back before it |
| Envelopes the gateway accepts | only those that answer an outstanding tool request | any envelope of this session and run, at most `MAX_ENVELOPES_PER_RUN`, before the first step |
| Default for | the hosted route | the local route |

Both modes produce the same events, envelopes and audit records.

### 5.2 What the model is shown

| Part | Content |
|---|---|
| Instructions | `generated/instructions/<agent>.md`, followed by the platform's fixed answer rules (cite every statement; use only the facts shown; say so when nothing was found) |
| History | for each earlier turn the platform supplied: the question, then its envelope bodies, then the answer text |
| Question | the text given at open |
| Tool list (`model` mode) | the tools of `generated/mcp/<contract>.tools.json`: `name`, `description`, `inputSchema` |
| Each envelope, hosted route | one JSON text: `{ "envelope": <the body, without sig>, "refs": { "<fact_id>": "F<n>" } }` in canonical form (`tokens.md`, 4.1), the same bytes at every step |
| Each envelope, local route | a short form, because the local model reads about 9000 characters in all: `{ "operation": "<operation.name>", "facts": [ { "ref": "F<n>", "statement": "<the fact's statement>" } ], "more_facts_not_shown": <integer> }`. Only the first `LOCAL_FACTS_PER_ENVELOPE` facts are listed (`caps.local_facts_per_envelope` from branch 45); `more_facts_not_shown` counts the rest, so the model can say that more exist. From branch 45 a fact whose `marks` is not empty also carries `"marks": [...]` (`derived`, `model-derived`), so the model can say a value was computed or estimated by an embedding; a stopped traversal's own fact ("Stopped at the budget, N steps reached.", `api/query-api.md`, 4.3) is always listed, last, even beyond the limit. Nothing else of the body is shown. The whole signed envelope is still checked, kept and filed |

`F<n>` is a short reference the gateway gives every fact, numbered from 1 in the order facts
enter the transcript (history first). The model cites a fact by writing `[F<n>]`. In the answer
of record the gateway replaces these by `[1]`, `[2]`, ... in order of first use and lists which
`fact_id` each number means. A reference to a fact that is not in the transcript is removed and
counted (`unresolved_citations`).

### 5.3 The routing rule

Decided by `opa` (`ifp/model/routes`, `api/opa-policy.md`, section 7) from
`policy/model_routing.yaml`. The gateway supplies:

| Input | Value |
|---|---|
| the session's `walls`, `all_walls`, `wall_scope` | from the session token |
| `data.resident` | true if the build stamp given at open, or any envelope of the run or of its history, has `build.resident = true` |
| `data.synthetic` | true only if the build stamp given at open and every such envelope have `build.synthetic = true` |
| `cell_synthetic_demo` | `CELL_SYNTHETIC_DEMO` |
| `available.local` | `LOCAL_ROUTE=stub`: true. `LOCAL_ROUTE=llama`: the last health check of the llama.cpp server answered 200 (`GET /health`, asked at the start and then every `LOCAL_HEALTH_INTERVAL_SECONDS`, 3 seconds time limit; a refused connection, a time-out or any other status is false). So while `local-llm-<cell>` is down or still loading the model, no local route is available, and it comes back by itself at the first health check that answers 200 (branch 39, left-out.md 6, item 18) |
| `available.hosted` | `ANTHROPIC_API_KEY` is not empty |

Envelopes with `build = null` (catalog look-ups) do not change either stamp.

| Session walled or data resident | Data synthetic and cell marked synthetic demo | Permitted routes | Chosen |
|---|---|---|---|
| no | any | `local`, `hosted` | `hosted` if a key is set, else `local` |
| yes | no | `local` | `local` |
| yes | yes | `local`, `hosted` | `hosted` if a key is set, else `local` |

No permitted route that is available: 403 `no_model_permitted`. If the chosen route's backend
cannot be reached at a step, the step fails with 503; the data is never sent elsewhere. Without
an API key the local route is the only route, so with the local model down a preview has
`route` null, an open is 403 `no_model_permitted`, and a step of a run already open (routing is
asked again at every step) is 403 `no_model_permitted` and ends the run `refused`; the turn
shows "No language model is permitted, or the permitted one is not running".

### 5.4 The fallback of a guided run (branch 56b)

A `guided` run whose agent looked nothing up used to end refused, `no_approved_query`. When the
session's contract lists `query_plan` and `caps.query_plan_steps` is above 0, the step that would
refuse starts the **fallback** instead: the run is answered as in `model` mode for at most
`caps.query_plan_steps` model steps. The model is shown the fixed note `FALLBACK_NOTE` after the
question (an approved operation only when its result is exactly what is asked: a count only for
"how many", a profile only for one named entity; anything else a plan) and offered only, in this
order: `query_plan`, the candidates given at open (`candidates`, at most three operations
of the contract ranked by ask-service, `api/ask-service.md` 6.1; an operation that counts, an
aggregate template or one with "count" in its name, only when the question asks for a count:
"how many", "count", "number of", "total") and `semantic_search`
(`docs/contracts/query-plans.md`). On the local route the first fallback step is sent
with `tool_choice: "required"`, so the server's grammar holds the reply to the listed schemas; the
last fallback step offers no tool, so the model answers from the facts it has. A tool result of
`plan_invalid` is shown as `the operation was refused: plan_invalid (<reason>)` with the reason
the agent runtime hands back in `error_reason` (one word of the plan checks; any other is
dropped). A fallback that still looks nothing up ends refused, `no_approved_query`, as before.
The hosted route stays in `model` mode and has no fallback; it lists `query_plan` among the tools.

## 6. API

Shared error codes (`README.md`, 4.4) apply everywhere.

| # | Method and path | Allowed callers | Credentials |
|---|---|---|---|
| 6.1 | `POST /v1/route-preview` | `ask-service` | assertion |
| 6.2 | `POST /v1/runs` | `ask-service` | assertion + session |
| 6.3 | `POST /v1/runs/{run_id}/steps` | `agent-*` (the token's holder) | assertion + session |
| 6.4 | `POST /v1/runs/{run_id}/tool-results` | `agent-*` (the token's holder) | assertion + session |
| 6.5 | `GET /v1/runs/{run_id}/answer` | `ask-service` | assertion + session |
| 6.6 | `POST /v1/runs/{run_id}/close` | `ask-service` | assertion + session |
| 6.7 | `GET /healthz`, `GET /readyz` | anyone on its networks | none |

### 6.1 `POST /v1/route-preview` - which model would be used?

Lets `ask-service` show the model route before a question is sent. It takes stated facts, not a
session, and grants nothing: the binding decision is taken at 6.2 and before every step.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `wall_scope` | string | yes | wall scope id of this cell |
| `build` | object or null | yes | the stamps of the build that would answer: `build_id`, `synthetic`, `resident`; null when there is no build yet |

```json
{ "wall_scope": "eu-public",
  "build": { "build_id": "b_7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d", "synthetic": true,
             "resident": false } }
```

The walls are looked up from the scope id in `policy/data.json`; with `build` null the data is
treated as resident and not synthetic (the strictest reading).

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `route` | string or null | `local` or `hosted`; null when no route is permitted and available |
| `backend` | string or null | `llama`, `stub` or `anthropic` |
| `model` | string or null | the model name: `HOSTED_MODEL`, `Qwen3-4B-Q4_K_M` or `stub` |
| `location` | string or null | `in_cell` or `outside` |
| `plan_mode` | string or null | `model` or `guided` |
| `permitted` | array of strings | the routes the rule permits |
| `rule` | string or null | id of the routing rule that decided |
| `hosted_configured` | boolean | a key is set |
| `refusal_code` | string or null | `no_model_permitted` when `route` is null |

```json
{ "route": "hosted", "backend": "anthropic", "model": "claude-opus-5-5",
  "location": "outside", "plan_mode": "model", "permitted": ["local", "hosted"],
  "rule": "public-global", "hosted_configured": true, "refusal_code": null }
```

Errors: 422 `validation_failed` (unknown scope); 503 `policy_unavailable`. No audit event.

### 6.2 `POST /v1/runs` - open the run

| Field | Type | Required | Meaning |
|---|---|---|---|
| `question` | string | yes | 1 to 2000 characters |
| `history` | array | yes | earlier turns built by `ask-service`, oldest first, at most 5; may be empty. The gateway may use fewer (step 7) |
| `history[].seq` | integer | yes | the turn's number in the conversation |
| `history[].question` | string | yes | that turn's question |
| `history[].answer` | string | yes | that turn's answer of record |
| `history[].envelopes` | array | yes | that turn's signed envelopes |
| `build` | object | yes | the stamps of the live build, from the registry: `build_id`, `synthetic`, `resident` |
| `accept_model_routes` | array of strings | yes | the routes the person was shown and accepted: `local`, `hosted` or both |

```json
{
  "question": "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?",
  "history": [],
  "build": { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "synthetic": true,
             "resident": true },
  "accept_model_routes": ["local"]
}
```

What happens, in this order:

| # | Step | On failure |
|---|---|---|
| 1 | credentials (section 4); the token has `run` and `qh` | 422 `validation_failed` if either is null |
| 2 | no run exists for this run id | 409 `run_already_open` |
| 3 | the keyed hash of `question` equals the token's `qh` (`tokens.md`, 3.4) | 409 `question_mismatch` |
| 4 | every history envelope: signature valid, `signer` is `query-api`, `cell` is this cell (422 `envelope_invalid`). Then the scope check by the reader rules of `tokens.md`, 4.3: `build` null (kind `catalog`): skipped; `origin` not null (a total from the other cell): skipped; otherwise `build.wall_scope` equals the token's `wall_scope` (403 `envelope_foreign_session`). `ask-service` supplies only turns of the conversation the session belongs to | 422 `envelope_invalid`; 403 `envelope_foreign_session` |
| 5 | routing (5.3), with the build stamps and the history envelopes | 403 `no_model_permitted`; 503 `policy_unavailable` |
| 6 | the chosen route is in `accept_model_routes` | 409 `model_route_not_accepted` |
| 7 | on the local route: the gateway drops history turns, oldest first, until instructions, the remaining history and the question fit `LOCAL_PROMPT_BUDGET_CHARS` minus `LOCAL_RESULTS_RESERVE_CHARS`. Too much history is never a refusal. On the hosted route all turns are kept | 413 `transcript_too_large` only if instructions and question alone do not fit (a release fault, not something a person caused) |
| 8 | event `run.opened` is written, with the history as an encrypted payload | 503 `audit_unavailable` |

Nothing has been sent to any model when this call returns.

Response 201:

| Field | Type | Meaning |
|---|---|---|
| `run_id` | string | the token's `run` |
| `route`, `backend`, `model`, `location`, `plan_mode`, `permitted`, `rule` | | as in 6.1 |
| `decision_id` | string | the policy decision id |
| `max_steps` | integer | `MAX_STEPS_PER_RUN` |
| `history_turns` | integer | how many of the supplied history turns the model will see (the newest ones). The same number is in `run.opened` |
| `audit_ref` | string | id of the `run.opened` event |

```json
{ "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b", "route": "local", "backend": "llama",
  "model": "Qwen3-4B-Q4_K_M", "location": "in_cell", "plan_mode": "guided",
  "permitted": ["local"], "rule": "walled-or-resident",
  "decision_id": "7a6b5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c2d", "max_steps": 8, "history_turns": 0,
  "audit_ref": "evt_5e6f7a8b9c0d41234e5f6a7b8c9d0e1f" }
```

The error body of `model_route_not_accepted` and `no_model_permitted` has the usual shape; the
route that would have been used is not in it (it is in `fields.would_route` of the `call.refused`
audit event, and `ask-service` can ask 6.1).

### 6.3 `POST /v1/runs/{run_id}/steps` - next step

Request body: `{}`. The agent sends nothing; the gateway works from its own transcript.

What happens: credentials; the run is open and has no outstanding tool request (409
`tool_results_incomplete`); the step count is below `MAX_STEPS_PER_RUN` (409
`step_limit_reached`, and the run ends as `failed`); routing is asked again, and the run's
route must still be permitted and available (5.3; 403 `no_model_permitted`, the run ends as
`refused`); **nothing looked up** (branch 39): in `guided` mode, when no result was handed back in
the run (the agent chose no operation), the model is not called: the step answers `refused`
with `refusal.code = "no_approved_query"` (`category` null) and the run ends `refused` with
reason `no_approved_query`; in `model` mode, when the model's output is `final` and the run never
asked for a tool, the output is discarded (it is in the audit payload of the model call) and the
step answers the same refusal. A run that handed back anything (an envelope, even with no fact,
or an operation's error code) is answered as before: "Nothing was found in this view." when no
fact answers; `model.call.opened` is written with the exact
request as an encrypted payload (503 `audit_unavailable`); the backend is called;
`model.call.closed` is written with the response as an encrypted payload (503
`audit_unavailable`; the output is discarded and the run ends as `failed`).

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `run_id` | string | |
| `step_no` | integer | 1, 2, ... |
| `kind` | string | `tool_requests`, `final` or `refused` |
| `tool_requests` | array | for `tool_requests`: the operations to call, all of them. Else `[]` |
| `tool_requests[].request_id` | string | the model's id for this request |
| `tool_requests[].operation` | string | an operation of the session's contract |
| `tool_requests[].parameters` | object | checked against the operation's input schema by the gateway |
| `citation_count` | integer or null | for `final`: how many citations the answer of record has |
| `refusal` | object or null | for `refused`: `{ "category": "<string or null>", "code": "model_refused" or "no_approved_query" }` - the model declined, or the run looked nothing up (branch 39, below) |
| `audit_ref` | string | id of the `model.call.closed` event |

```json
{ "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b", "step_no": 1, "kind": "tool_requests",
  "tool_requests": [ { "request_id": "toolu_01A2b3C4d5E6f7G8h9J0kLmN",
                       "operation": "fund_holding_weight",
                       "parameters": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" } } ],
  "citation_count": null, "refusal": null,
  "audit_ref": "evt_6f7a8b9c0d1e42345f6a7b8c9d0e1f2a" }
```

`final` and `refused` end the run: `run.closed` is written and every later step is 409
`run_closed`. The answer text is not in this response.

A model output the gateway cannot use (an operation that is not in the contract, parameters that
fail the schema, output cut off by the token limit) is answered once by telling the model so
inside the transcript and asking again within the same step; a second unusable output ends the
run as `failed` with 502 `model_output_invalid`.

### 6.4 `POST /v1/runs/{run_id}/tool-results` - hand back signed envelopes

| Field | Type | Required | Meaning |
|---|---|---|---|
| `results` | array | yes | 1 to 16 items |
| `results[].request_id` | string or null | yes | the tool request this answers; null in `guided` mode |
| `results[].envelope` | signed envelope or null | yes | what the query API returned |
| `results[].error_code` | string or null | yes | instead of an envelope: the `error.code` the query API returned |

Exactly one of `envelope` and `error_code` is not null.

```json
{ "results": [ { "request_id": "toolu_01A2b3C4d5E6f7G8h9J0kLmN",
                 "envelope": { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                               "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                                        "value": "Zm9yLWlsbHVzdHJhdGlvbg" } },
                 "error_code": null } ] }
```

Checks per item, in this order. One failing item refuses the whole call and adds nothing.

| Check | On failure |
|---|---|
| signature valid; `signer` is `query-api`; `cell` is this cell; the body has the shape of `tokens.md`, 4.3 | 422 `envelope_invalid` |
| `session_id` equals the token's `sid` and `run_id` equals the token's `run` | 403 `envelope_foreign_session` |
| `envelope_id` was not handed in before in this run | 409 `envelope_duplicate` |
| `model` mode: `request_id` names an outstanding tool request, and the envelope's `operation.contract` and `operation.name` are the ones requested. The requested tool name is turned into an operation name first: a name ending in `__other_region` gives `<operation>/other-region` (`generated-layout.md`, 7.4); every other tool name is the operation name itself | 409 `tool_request_unknown` |
| `guided` mode: `request_id` is null, no step has been taken yet, and the run stays within `MAX_ENVELOPES_PER_RUN` | 409 `tool_request_unknown`; 409 `envelope_limit_reached` |
| `error_code` is one of the query API's codes (`api/query-api.md`, 5.1, and the shared list). Any other string is recorded as `operation_failed` | - |
| on the local route: the transcript, with the short form of these envelopes (5.2), still fits `LOCAL_PROMPT_BUDGET_CHARS` | 413 `transcript_too_large`; nothing of this call is added. The agent runtime then hands the envelopes back one per call (`api/agent-runtime.md`, section 7). A call with a single item that still does not fit ends the run: status `failed`, `failure_code` `transcript_too_large`, and `ask-service` ends the turn with that code |

An `error_code` is shown to the model as "the operation was refused: `<code>`". It is the only
thing an agent can say in place of an envelope, and it can only be a word from a fixed list.

Response 200:

```json
{ "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b", "accepted": 1, "outstanding": 0,
  "envelopes_in_run": 1 }
```

Refusals of this path are written as `call.refused` with the code and the run id.

### 6.5 `GET /v1/runs/{run_id}/answer` - the answer of record

For `ask-service`, while the session is still open. 409 `run_not_finished` while the run is
open; 404 `not_found` when the gateway does not know the run (also after a restart).

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `run_id` | string | |
| `status` | string | `final`, `refused`, `failed` or `cancelled` |
| `answer.text` | string or null | the final model output with citations as `[1]`, `[2]`, ...; null unless `final` |
| `answer.citations` | array | `{ "marker": <integer>, "fact_id": "<string>" }`, one per marker |
| `answer.unresolved_citations` | integer | references the model made to facts that are not in the transcript |
| `refusal` | object or null | `{ "category": "<string or null>", "code": "<model_refused or no_approved_query>" }` when the model declined or the run looked nothing up |
| `failure_code` | string or null | for `failed`: the code that ended the run |
| `envelopes` | array | every signed envelope accepted in this run, in the order accepted (history envelopes are not repeated) |
| `operation_errors` | array | `{ "request_id", "operation", "error_code" }` for each refused operation |
| `model.route`, `model.backend`, `model.model`, `model.location`, `model.plan_mode` | string | as decided at open; `model.model` is the model that actually answered |
| `model.rule`, `model.decision_id` | string | the routing rule and decision |
| `usage` | object | `steps`, `input_tokens`, `output_tokens` (integers) |
| `audit_refs` | array of strings | ids of `run.opened`, every `model.call.closed`, `run.closed` |

```json
{
  "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  "status": "final",
  "answer": {
    "text": "Aurora Global Equity Fund holds Cobalt Semiconductors Inc ordinary shares at a weight of 4.5% [1].",
    "citations": [ { "marker": 1, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1" } ],
    "unresolved_citations": 0
  },
  "refusal": null,
  "failure_code": null,
  "envelopes": [ { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                   "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                            "value": "Zm9yLWlsbHVzdHJhdGlvbg" } } ],
  "operation_errors": [],
  "model": { "route": "local", "backend": "llama", "model": "Qwen3-4B-Q4_K_M",
             "location": "in_cell", "plan_mode": "guided", "rule": "walled-or-resident",
             "decision_id": "7a6b5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c2d" },
  "usage": { "steps": 1, "input_tokens": 1840, "output_tokens": 46 },
  "audit_refs": ["evt_5e6f7a8b9c0d41234e5f6a7b8c9d0e1f", "evt_6f7a8b9c0d1e42345f6a7b8c9d0e1f2a",
                 "evt_7a8b9c0d1e2f43456a7b8c9d0e1f2a3b"]
}
```

### 6.6 `POST /v1/runs/{run_id}/close` - end a run that will not finish

Called by `ask-service` before it closes the session of a cancelled or failed turn.

Request: `{ "reason": "cancelled" }` or `{ "reason": "turn_failed" }`. Response 200:
`{ "run_id": "...", "status": "cancelled" }` (or the status the run already had). `run.closed`
is written if it was not yet. A model call in flight is abandoned; its `model.call.closed` is
written with `outcome = "error"`, `reason_code = "cancelled"`.

A run whose session closes or expires without this call is ended by the gateway itself within 60
seconds, with `run.closed`, `reason_code = "session_ended"`.

### 6.7 Health

`/readyz` checks: `keys`, `generated` (for every agent contract the instructions file exists and
its SHA-256 equals `release.json` `instructions.<agent>`; the tool list exists),
`session_service`, `policy`, `audit`, `local_route` (`LOCAL_ROUTE=llama`: `GET /health` of the
llama.cpp server answers 200; `stub`: always true). The hosted route is not probed; "not
configured" is not "not ready".

## 7. The three backends

### 7.1 `stub` (local route, `LOCAL_ROUTE=stub`)

A deterministic stand-in inside the gateway. No network, no download.

- It may choose which operation to call; it can never invent a fact value. Its answer text is
  made only of the `statement` strings of the envelopes in the transcript, each followed by its
  reference: `"<statement> [F<n>]"`, joined by spaces, in transcript order. With no fact it
  writes exactly `"Nothing was found in this view."`. That answer is only reached when a result
  was handed back; a run that looked nothing up ends with `no_approved_query` (6.3, branch 39).
- In `model` mode, step 1: it picks the tool whose name and description share the most words
  with the question, and fills only parameters whose value appears literally in the question and
  matches the parameter's pattern. If a required parameter cannot be filled it asks for no tool
  and writes the "nothing found" answer.
- The same transcript always gives the same output.

### 7.2 `llama` (local route, default)

The llama.cpp server at `LOCAL_LLM_URL`, model `Qwen3-4B-Q4_K_M.gguf`, called through its
OpenAI-compatible chat path `POST /v1/chat/completions` (no credential, no streaming, tool
calling in `model` mode). The gateway translates its own transcript to that shape and back.
Thinking is switched off on the server. A connection failure or a time-out is 503
`local_llm_unavailable`; any other error of the server is 502 `local_model_error`.

How (branch 28, `app/llama.py`):

| Topic | Rule |
|---|---|
| Request | `model` `Qwen3-4B-Q4_K_M`, `messages` (system = 5.2's instructions; a user turn's text blocks joined by an empty line; each tool result a `tool` message after the assistant message that asked for it; an assistant's `tool_use` blocks its `tool_calls`, arguments as JSON text), `max_tokens = LOCAL_MAX_TOKENS`, `stream: false`, `chat_template_kwargs: {"enable_thinking": false}`, `temperature` 0.2, `top_p` 0.8, `top_k` 20, `seed` 42. `model` mode adds `tools` (type `function`, the contract's `inputSchema` as `parameters`) and `tool_choice: "auto"` |
| Answer | `finish_reason = "length"`: cut off (6.3's repair, then 502 `model_output_invalid`); `tool_calls`: `tool_requests` (an id the server does not give is `toolu_local_<step>_<n>`; arguments that are not a JSON object are unusable output); otherwise `final`. An empty text is unusable output. `reasoning_content` and any `<think>` block are never answer text; `[F1, F2]` is recorded as `[F1] [F2]`. The response as received is the audit payload, unchanged |
| Server still loading | its 503 is `local_llm_unavailable`. A refused connection or that 503 is tried again for 10 s (services start in any order); a request the server answered is never sent again |
| Time | `LOCAL_TIMEOUT_SECONDS` holds for a whole step: the repair attempt gets what is left of it; with less than one second left the step is 503 `local_llm_unavailable` without a call. The agent runtime waits 330 s for a step |
| Usage | `usage.prompt_tokens`, `usage.completion_tokens`; `answered_by_model` is `Qwen3-4B-Q4_K_M` |

### 7.3 `anthropic` (hosted route)

The vendor's Messages API, called with the vendor's official Python SDK (`anthropic`), never
with hand-made HTTP.

| Topic | Rule |
|---|---|
| Address | `base_url = HOSTED_BASE_URL`; the SDK's HTTP client uses the proxy `HOSTED_PROXY_URL` for every request |
| Credential | `ANTHROPIC_API_KEY`, sent by the SDK as a header: the SDK 2.x (API version 2026-10-21) sends `Authorization: Bearer <key>`; the vendor also reads `x-api-key` |
| Request | `POST /v1/messages` with `model = HOSTED_MODEL`, `max_tokens = HOSTED_MAX_TOKENS`, `system` (5.2), `messages`, and in `model` mode `tools` |
| Streaming | on (`stream: true`); the gateway lets the SDK assemble the complete message and uses only that |
| Tools | each tool: `name`, `description`, `input_schema` (the contract's `inputSchema`), `strict: true`. `tool_choice` is `{ "type": "auto" }`; a specific tool is never forced (current models reject that) |
| Thinking and effort | no `thinking` field is sent (the model decides); `output_config.effort = HOSTED_EFFORT` |
| Never sent | `temperature`, `top_p`, `top_k`; a last message with role `assistant`; a forced `tool_choice` |
| History | append-only: every content block the model returned (thinking blocks included) goes back unchanged at the next step; all `tool_result` blocks of one step go in one `user` message |
| Refusal fallback | with `HOSTED_REFUSAL_FALLBACK=default`: the request carries `"fallbacks": "default"` and the header `anthropic-beta: server-side-fallback-2026-07-01`. The model that actually answered is read from the response's `model` and recorded |
| Retries | the SDK's own (two retries); the gateway adds none |

How the vendor's outcome is read:

| Vendor outcome | Gateway result |
|---|---|
| `stop_reason = "end_turn"` | step `final` |
| `stop_reason = "tool_use"` | step `tool_requests`, one per `tool_use` block |
| `stop_reason = "refusal"` (HTTP 200) | step `refused` with `refusal.category` from `stop_details.category`. A normal outcome, not an error: it is reported to `ask-service`, which files the refusal in the audit trail (`outcome: refused`, `reason_code: model_refused`) and shows the person a refusal with a receipt (`api/ask-service.md`, section 6) |
| `stop_reason = "max_tokens"`, an unknown tool, input that fails the schema | 502 `model_output_invalid` after one repair attempt (6.3) |
| HTTP 429, 500, 504, 529 after the SDK's retries; a time-out | 503 `hosted_model_overloaded` |
| HTTP 400, 401, 402, 403, 404, 413 | 502 `hosted_model_error`; the vendor's status and `error.type` go to the audit `fields` of `model.call.closed` (`vendor_status`, `vendor_error_type`), never to the caller |
| the proxy cannot be reached or refuses the host | 503 `llm_egress_unavailable` |

A hosted failure never moves the run to the local route: the person was told which model would
answer. The turn fails and can be asked again.

## 8. The fake hosted server used in tests (`fake-anthropic-<cell>`)

Image `ifp/fake-anthropic` (`tests/fake-anthropic/`), profile `test`, on `<cell>-egress` with
the network alias `fake-anthropic`, port 8000. It stands in for the vendor so that the real
hosted code path (vendor SDK, streaming, errors, refusals) runs without a key. The stack is
started with `ANTHROPIC_API_KEY=fake-key`, `IFP_HOSTED_BASE_URL=http://fake-anthropic:8000` and
`IFP_EGRESS_ALLOW=fake-anthropic:8000`.

Paths: `GET /healthz` (200 `{"status": "ok", "service": "fake-anthropic", "cell": "<cell>"}`)
and `POST /v1/messages`.

It checks every request the way the vendor does for the things the gateway must get right, and
answers with the vendor's error body
`{ "type": "error", "error": { "type": "<type>", "message": "<text>" }, "request_id": "req_fake" }`:

| Request | Answer |
|---|---|
| no key `fake-key`, neither in the header `x-api-key` nor as `Authorization: Bearer` | 401 `authentication_error` |
| header `anthropic-version` missing | 400 `invalid_request_error` |
| `model`, `max_tokens` or `messages` missing; `messages` empty | 400 `invalid_request_error` |
| `model` is not `claude-opus-5-5` | 404 `not_found_error` |
| `temperature`, `top_p` or `top_k` present | 400 `invalid_request_error` |
| `thinking.type` is `disabled` or `enabled` | 400 `invalid_request_error` |
| `tool_choice.type` is `any` or `tool` | 400 `invalid_request_error` |
| the last message has role `assistant` | 400 `invalid_request_error` |
| `fallbacks` present without the header `anthropic-beta: server-side-fallback-2026-07-01` | 400 `invalid_request_error` |
| a `tool_result` whose `tool_use_id` matches no earlier `tool_use`, or two user messages carrying the results of one step | 400 `invalid_request_error` |

What it answers is scripted by directives inside the question text (the last `user` text that is
not a tool result). A test writes them into the question; nothing else needs to reach the fake.

| Directive in the question | Behaviour |
|---|---|
| none | if the request holds envelopes: `end_turn` with `"<statement> [F<n>]"` for every fact, in order; otherwise `end_turn` with `"Nothing was found in this view."` |
| `[[fake:call <tool> <one-line JSON>]]` (may repeat) | first request: a `thinking` block (signature `fake-signature-<n>`, which the gateway must pass back unchanged), then one `tool_use` block per directive, `stop_reason = "tool_use"`. After the results arrive: the default answer above |
| `[[fake:refusal]]` | HTTP 200, `stop_reason = "refusal"`, `stop_details = { "category": "cyber", "explanation": "fake refusal" }`, empty `content` |
| `[[fake:rate_limit <n>]]` | 429 `rate_limit_error` with `retry-after: 0` for the first `n` attempts of this question, then the default behaviour |
| `[[fake:overloaded <n>]]` | 529 `overloaded_error` for the first `n` attempts, then the default behaviour |
| `[[fake:bad_tool]]` | a `tool_use` for the tool `no_such_operation` |
| `[[fake:uncited]]` | `end_turn` with a sentence that cites `[F999]` |
| `[[fake:invent]]` | `end_turn` with the text `"The value is 123456.78."` and no citation |
| `[[fake:stream_cut]]` | starts the stream, sends `message_start`, then closes the connection |
| `[[fake:malformed]]` | a body (not streamed) or an event (streamed) that is not JSON (the "malformed body" of LLM-27) |
| `[[fake:slow <seconds>]]` | waits before answering |

Response shapes are the vendor's. Without `stream`: one JSON message

```json
{ "id": "msg_fake_0001", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
  "content": [ { "type": "tool_use", "id": "toolu_fake_0001", "name": "fund_holding_weight",
                 "input": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" } } ],
  "stop_reason": "tool_use", "stop_sequence": null,
  "usage": { "input_tokens": 100, "output_tokens": 20 } }
```

With `stream: true`: Server-Sent Events in the vendor's order - `message_start`,
`content_block_start`, `content_block_delta` (`text_delta` for text, `input_json_delta` for tool
input), `content_block_stop`, `message_delta` (with `stop_reason` and `usage`), `message_stop`.

The fake keeps a list of the requests it received (headers without the key, and bodies) at
`GET /_test/requests`, and clears it at `DELETE /_test/requests`; tests on the `<cell>-egress`
network use it to prove what did and did not leave the cell.

## 9. Audit events it writes

Sent with `AuditClient` to `POST /v1/events` at `audit-service`. The keys below are the ones
`api/audit-service.md`, section 6, lists for each type. The session ids (`session_id`, `run_id`,
`turn_id`, `conversation_id`, `wall_scope`, `actor`) are taken by the audit service from the
session token.

| Event | When | Credential | Ids given | `fields` | Payload |
|---|---|---|---|---|---|
| `release.loaded` | at every start | assertion | - | `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` | - |
| `run.opened` | 6.2, step 8 | assertion + session | `decision_id` | `route`, `backend`, `model`, `plan_mode`, `rule`, `cell_synthetic_demo`, `history_turns`, `instructions_sha256` | `history` (json: the history as received), when there is one |
| `model.call.opened` | before every model call | assertion + session | `decision_id` (of this step's routing decision) | `step_no`, `route`, `backend`, `model`, `rule`, `data_resident`, `data_synthetic`, `cell_synthetic_demo`, `envelope_count` | `prompt` (json: the exact request body the backend sends, without any key; on the `llama` route the chat body of 7.2, which holds floating-point sampling values, so it goes as `text`: its exact JSON text) |
| `model.call.closed` | after every model call | assertion | `pair_of` | `step_no`, `stop_reason`, `answered_by_model`, `input_tokens`, `output_tokens`, `duration_ms`, `vendor_status`, `vendor_error_type` (the last two null off the hosted route); `outcome` `ok`, `refused` (the model declined) or `error`, with `reason_code` | `response` (json: the model's output as received; an output that holds a floating-point number - the `timings` of a llama.cpp answer - goes as `text`: its exact JSON text) |
| `run.closed` | the run ends in any way | assertion | `pair_of` = `run.opened` | `status` (`final`, `refused`, `failed`, `cancelled`), `steps`, `envelope_count`, `citation_count`, `unresolved_citations`; `outcome` `ok`, `refused` or `error`, with `reason_code` | - |
| `call.refused` | a credential fails, or a refusal before the run is open (6.2 steps 2-7) | assertion | - | `caller` (the claimed caller, or null), `path`, `method`; for `model_route_not_accepted` and `no_model_permitted` also `would_route`; `outcome` `refused`, `reason_code` = the code | - |

No field holds prompt text, model output or a fact value; those travel only as the encrypted
`prompt`, `response` and `history` payloads.

## 10. Calls it makes

| Callee | What | Credential | When |
|---|---|---|---|
| `session-service` | `GET /v1/sessions/{sid}/state` | assertion | every request with a session token |
| `opa` | `POST /v1/data/ifp/model` | assertion | preview, open, every step |
| `audit-service` | `POST /v1/events`: events of section 9 | assertion + session; closed events assertion only | as listed |
| `local-llm` | `POST /v1/chat/completions`, `GET /health` | none | local route with `LOCAL_ROUTE=llama` |
| `llm-egress` | forward proxy towards `HOSTED_BASE_URL` | the API key travels inside the forwarded request | hosted route |

It does not call `registry-api`: instructions, tool lists and policy data are baked into the
image.

## 11. Data it owns

No table, no file. Runs live in memory: the transcript, the outstanding tool requests, the
answer of record, for `RUN_KEEP_SECONDS` after the run ends. Everything that must last is in the
audit trail.

## 12. Failure behaviour

| What is down | What the gateway does |
|---|---|
| `session-service` | refuses every request that carries a session token: 503 `session_state_unavailable` |
| `audit-service` | refuses to open a run and to call a model: 503 `audit_unavailable`. If it fails after a model answered, the output is discarded and the run fails |
| `opa` | refuses previews, opens and steps: 503 `policy_unavailable` |
| `local-llm` | noticed by the health check (5.3): previews have no local route, opens and steps are 403 `no_model_permitted` until a health check answers 200 again; a step already sent when it went down is 503 `local_llm_unavailable`. Never sent to the hosted route instead (with a key set, the routing rule may choose the hosted route only where it permits it anyway) |
| `llm-egress` or the vendor | steps on the hosted route: 503 `llm_egress_unavailable` or `hosted_model_overloaded`. Never sent to the local route instead |
| no API key | the hosted route is never chosen; runs go local where the rule allows it (it always does) |
| own restart | every open run is lost; `ask-service` gets 404 on the run and marks the turn `interrupted`. The opened events without a pair are findings of the audit verify command |

**Stated limit: what may be sent has one barrier.** Where a hosted call may go has two barriers:
the gateway's fixed address and the allow-list of `llm-egress` (`api/llm-egress.md`). Whether a
prompt may leave the cell at all (EP4) has one: the decision of the policy engine, asked by the
gateway at open and again at every step. The proxy cannot see content (the call is encrypted)
and does not try to. A fault in the gateway's routing code could therefore send walled or
resident content to the hosted model. This is accepted for the demo: all data is synthetic, the
EU cell never permits the hosted route for walled or resident data, every model call is audited
before it is made with its route and rule, and test 7 proves the refusal. A production build
adds a second check outside the gateway.

## 13. Test plan

Unit tests run in the image's `test` target with fakes of `session-service`, `opa` and the audit
service, the stub backend, and the fake hosted server started in the same test network.

| # | Case | Expected |
|---|---|---|
| 1 | happy path, `guided` on the stub: open, hand back one envelope, one step, fetch the answer | `final`; text = the fact's statement with `[1]`; citation maps to the `fact_id`; events `run.opened`, `model.call.opened`, `model.call.closed`, `run.closed` in order |
| 2 | happy path, `model` on the fake hosted server: `[[fake:call ...]]`, tool results, final | two steps; the fake saw `strict` tools, `tool_choice` auto, no sampling field, no `thinking` field, the model's blocks passed back unchanged, one user message with the tool result |
| 3 | question changed between `ask-service` and the gateway | 409 `question_mismatch`; nothing sent to any backend |
| 4 | a second `POST /v1/runs` for the same run | 409 `run_already_open` |
| 5 | routing table: public scope with key; public without key; walled EU with key; walled US (synthetic demo) with key; resident data in a public scope | `hosted`; `local`; `local`; `hosted`; `local` |
| 6 | the person accepted `local` only but the route would be `hosted` | 409 `model_route_not_accepted`; the fake hosted server received nothing |
| 7 | an envelope with `build.resident = true` and `synthetic = false` arrives in a run on the hosted route in the EU cell | the next step is 403 `no_model_permitted`; the run ends `refused`; the fake received nothing after it |
| 8 | envelope checks: broken signature; signed by `systems-query`; of another session; of another run of the same person; handed in twice | 422 `envelope_invalid` (twice); 403 `envelope_foreign_session` (twice); 409 `envelope_duplicate`; the transcript is unchanged each time |
| 9 | `model` mode: an envelope nobody asked for; an envelope of another operation than requested; a step while a request is outstanding | 409 `tool_request_unknown` (twice); 409 `tool_results_incomplete` |
| 10 | free text: a body with extra fields (`text`, `messages`, `system`) on `steps` and `tool-results`; an `error_code` that is a sentence | 422 `validation_failed`; the code is recorded as `operation_failed` and the sentence reaches no model |
| 11 | another agent's assertion with this run's token; an agent calling `POST /v1/runs` or `GET .../answer` | 403 `session_holder_mismatch`; 403 `caller_not_allowed` |
| 12 | closed session; expired session; `session-service` stopped | 401 `session_closed`; 401 `session_expired`; 503 `session_state_unavailable` |
| 13 | audit service stopped at open; stopped between model call and close | 503 `audit_unavailable`; the output is discarded, the run is `failed` |
| 14 | hosted refusal: `[[fake:refusal]]` | step `refused` with `category` `cyber`; the answer has `status = "refused"`; `model.call.closed` has `outcome = "refused"` |
| 15 | hosted errors: `[[fake:rate_limit 1]]`; `[[fake:rate_limit 9]]`; `[[fake:overloaded 9]]`; wrong key; `[[fake:stream_cut]]` | success after the SDK's retry; 503 `hosted_model_overloaded` (twice); 502 `hosted_model_error`; 503 `hosted_model_overloaded` |
| 16 | bad model output: `[[fake:bad_tool]]`; `[[fake:uncited]]` | 502 `model_output_invalid` after one repair attempt; the citation is removed and `unresolved_citations` is 1 |
| 17 | the stub never invents: for every test question, every number and identifier in the stub's answer occurs in an envelope of the transcript | pass |
| 18 | step limit: a model that asks for tools forever | 409 `step_limit_reached` at step 9; the run is `failed` |
| 19 | no key set: preview and open for a public scope | `local`; `hosted_configured` false; nothing reaches `llm-egress` |
| 20 | local model stopped (`LOCAL_ROUTE=llama`) | after the next health check: preview `route` null, open 403 `no_model_permitted`; a step that was already sent: 503 `local_llm_unavailable`; the fake hosted server received nothing |
| 29 | the health check of the local model (branch 39): the server answers 503 (loading), then nothing, then 200 | `available.local` false, false, true, in that order; the local route comes back without a restart; `LOCAL_ROUTE=stub` never asks and is always available; one log line when the state changes, none while it stays |
| 21 | the agent never gets the answer text: every response of `steps` | no `text` field; `GET .../answer` by the agent is refused |
| 22 | instructions changed in the image without a new release hash | `/readyz` is `not_ready` (`generated` false); runs are refused with 503 `instructions_unregistered` |
| 23 | logs and audit `fields` hold no question, prompt, answer or fact value; the API key appears nowhere | pass |
| 24 | local route, five history turns whose envelopes exceed the budget | 201; `history_turns` is less than 5; the newest turns are kept; no 413; `run.opened` has the same number |
| 25 | local route: an envelope with 40 facts | the model's text holds 12 statements and `more_facts_not_shown: 28`; the whole envelope is in the answer's evidence |
| 26 | local route: this turn's own envelopes exceed the budget | 413 `transcript_too_large`; the transcript is unchanged; a smaller hand-back is accepted |
| 27 | history holding an envelope of kind `catalog` (`build` null) and a total from the other cell (`origin` not null) | accepted; an ordinary envelope of another wall scope: 403 `envelope_foreign_session` |
| 28 | `model` mode: the tool `holding_totals__other_region` is requested and the envelope's `operation.name` is `holding_totals/other-region` | accepted; with `operation.name` `holding_totals`: 409 `tool_request_unknown` |
| 30 | (branch 45) the three local-route numbers come from `caps` of `generated/policy/data.json`: a test release with `local_facts_per_envelope: 3`; one with `local_results_reserve_chars` equal to `local_prompt_budget_chars`; a Compose file that still sets `LOCAL_FACTS_PER_ENVELOPE` | 3 statements shown; the gateway does not start (`caps_invalid`); the gateway does not start, the variable named |
| 31 | (branch 45) local route: an envelope of kind `algorithm` with facts marked `derived` and `model-derived`; a traversal envelope of 20 facts that stopped at the budget | the short form carries the marks; 12 facts plus the stopped fact are listed, `more_facts_not_shown` counts the other 8 |

## Choices made here

- Four calls make the run protocol: open (`POST /v1/runs`), next step (`.../steps`), hand back
  (`.../tool-results`), answer of record (`GET .../answer`); plus a close for abandoned runs and
  a route preview that needs no session.
- The route is fixed at open and never changed; a failure or a route that stops being permitted
  ends the run instead of moving it.
- `ask-service` states the routes the person accepted (`accept_model_routes`); a run whose route
  is not among them is refused before any model sees the question (review fix F2).
- The build stamps at open are supplied by `ask-service` from the registry; from the first
  envelope on, the signed stamps decide.
- The agent is not given the answer text at all.
- Facts are cited by short references `[F<n>]`, renumbered `[1]`, `[2]` in the answer of record.
- An agent may report a refused operation only as a code from a fixed list.
- In `guided` mode envelopes are handed back before the first step and no tool is offered.
- The plan mode is the gateway's setting per route; `policy/model_routing.yaml` documents the
  same defaults.
- Hosted calls use the vendor SDK with streaming, strict tools, automatic tool choice, no
  thinking or sampling fields, and the vendor's server-side refusal fallback switched on by
  default (`HOSTED_REFUSAL_FALLBACK`); the model that answered is recorded.
- The fake hosted server is scripted by directives in the question text and also rejects request
  shapes the real API rejects.
- Runs are kept in memory only; a restart interrupts open turns.
- On the local route the model sees a short form of each envelope (reference and statement of
  at most 12 facts), and history is cut from the oldest turn until it fits; too much history is
  never a refusal. `transcript_too_large` remains for a turn whose own envelopes do not fit.
- A model's refusal is a normal step result; `ask-service` files it.
- A tool named `<operation>__other_region` answers with an envelope whose operation name is
  `<operation>/other-region`.
- The content decision of EP4 has one barrier; this is a stated limit.
- (Branch 41, drawing 07) The three local-route numbers move into `policy/caps.yaml` in branch 45,
  so the start check reads one source; the values stay 9000, 3000 and 12. The local short form
  shows a fact's marks and always shows a stopped traversal's own fact.
- Codes added here: `run_already_open`, `run_closed`, `run_not_finished`,
  `model_route_not_accepted`, `tool_results_incomplete`, `tool_request_unknown`,
  `step_limit_reached`, `envelope_limit_reached`, `transcript_too_large`,
  `model_output_invalid`, `hosted_model_overloaded`, `hosted_model_error`, `local_model_error`,
  `instructions_unregistered`, `session_kind_not_allowed`.
