# llm-gateway

The image `ifp/llm-gateway` (container `llm-gateway-<cell>`): enforcement point EP4, the only
way to a language model. It owns the transcript of every run: it accepts only the registered
instructions (baked into the image), the recorded question, the history `ask-service` built and
signed envelopes of the same session and run; it decides with `opa` which model may receive
that data; and it records the answer of record. It never accepts free text from an agent.

Contract: `docs/contracts/api/llm-gateway.md`; the routing decision: `docs/contracts/api/opa-policy.md`,
section 7; envelopes and session tokens: `docs/contracts/tokens.md`, sections 3 and 4. Test
plan: `docs/test-plans/llm-gateway.md` and `TESTPLAN.md` here.

## What is built (branches 19 and 29) and what is not yet

| Part | State |
|---|---|
| 6.1 `POST /v1/route-preview` (`ask-service`, assertion) | built |
| 6.2 `POST /v1/runs` (`ask-service`, assertion + session) | built: steps 1 to 8 in the contract's order |
| 6.3 `POST /v1/runs/{run_id}/steps` (the token's `agent-*` holder) | built, with the repair attempt and the step limit |
| 6.4 `POST /v1/runs/{run_id}/tool-results` (the holder) | built: every check of the table, `model` and `guided` mode |
| 6.5 `GET /v1/runs/{run_id}/answer`, 6.6 `POST /v1/runs/{run_id}/close` (`ask-service`) | built |
| 6.7 `/healthz`, `/readyz` (`keys`, `generated`, `session_service`, `policy`, `audit`, `local_route`) | built |
| 5.3 the routing rule through `opa`, at open and before every step | built |
| 7.1 the `stub` backend (`LOCAL_ROUTE=stub`) | built |
| 7.2 the `llama` backend (`LOCAL_ROUTE=llama`, the default) | built in branch 28 `feat/access-local-model`: `app/llama.py` (see "The llama route" below); `/readyz` asks `GET /health` of the llama.cpp server |
| 7.3 the `anthropic` backend (hosted route) | built in branch 29 (`app/hosted.py`): the vendor's official SDK (`anthropic` 2.25.0), streaming, strict tools, `tool_choice` auto, `output_config.effort`, the server-side refusal fallback, every request through `llm-egress`; the outcome table of 7.3. Without `ANTHROPIC_API_KEY` the route is "not configured", never chosen, and no hosted client is made |
| 9 the audit events: `release.loaded`, `run.opened`, `model.call.opened`, `model.call.closed`, `run.closed`, `call.refused` | built |
| the sweep: runs whose session closed or expired end with `session_ended`; finished runs are forgotten after `RUN_KEEP_SECONDS` | built (every 30 s) |

## For the branches that use it

### Branch 21, ask-service

All calls carry ask-service's assertion (audience `llm-gateway`); 6.2, 6.5 and 6.6 also the
person's session token (`Authorization: Bearer`, kind `agent`, with `run` and `qh`).

1. Before a question: `POST /v1/route-preview {"wall_scope": "<scope id>", "build": {build_id,
   synthetic, resident} or null}` gives `route`, `backend`, `model`, `location`, `plan_mode`,
   `permitted`, `rule`, `hosted_configured`, `refusal_code`. No session, no audit event.
2. Open: `POST /v1/runs {"question", "history": [{seq, question, answer, envelopes}] (oldest
   first, at most 5), "build": {build_id, synthetic, resident}, "accept_model_routes": [...]}`.
   The question must be the very text whose keyed hash is the token's `qh` (NFC, trimmed).
   201 gives `run_id`, the route fields, `decision_id`, `max_steps`, `history_turns`,
   `audit_ref`. Refusals: 409 `run_already_open`, 409 `question_mismatch`, 422
   `envelope_invalid`, 403 `envelope_foreign_session`, 403 `no_model_permitted`, 409
   `model_route_not_accepted`, 413 `transcript_too_large`, 503 `instructions_unregistered`,
   `policy_unavailable`, `audit_unavailable`, `session_state_unavailable`.
3. Then start the agent (`POST /v1/runs` at the agent container) and watch it.
4. The answer of record: `GET /v1/runs/{run_id}/answer`, while the session is still open: 409
   `run_not_finished` while the run is open; 404 `not_found` when the gateway does not know the
   run (also after its restart: mark the turn `interrupted`). 200 gives `status` (`final`,
   `refused`, `failed`, `cancelled`), `answer.text` with `[1]`, `[2]` and `answer.citations`
   (`marker` -> `fact_id`), `unresolved_citations`, `refusal`, `failure_code`, `envelopes`
   (every signed envelope accepted in the run, in order, unchanged), `operation_errors`,
   `model`, `usage`, `audit_refs`. Verify the envelopes and file; then close the session.
5. A turn that will not finish: `POST /v1/runs/{run_id}/close {"reason": "cancelled" |
   "turn_failed"}` before closing the session; 200 `{run_id, status}` (`cancelled`, or the
   status the run already had).

### Branch 20, agent runtime

Every call carries the agent container's assertion (its identity must be the token's
`holder`) and the session token. Only two paths, and their bodies carry nothing else:

- Next step: `POST /v1/runs/{run_id}/steps` with body `{}` exactly. 200 `{run_id, step_no,
  kind, tool_requests, citation_count, refusal, audit_ref}`; `kind` is `tool_requests`
  (`model` mode), `final` or `refused`. The answer text is never in it.
- Hand back: `POST /v1/runs/{run_id}/tool-results {"results": [{"request_id", "envelope",
  "error_code"}]}`, 1 to 16 items, exactly one of `envelope` (the query API's signed envelope,
  unchanged) and `error_code` (the query API's `error.code`, or `transcript_too_large`,
  `xregion_leg_unknown`; any other text is recorded as `operation_failed`). 200 `{run_id,
  accepted, outstanding, envelopes_in_run}`.
- `guided` mode (the local route's default): hand back every envelope with `request_id: null`
  BEFORE the first step, then one step gives `final`. A later hand-back is 409
  `tool_request_unknown` (or `run_closed` after the final step). On 413 `transcript_too_large`
  hand back one per call; if the very first single one does not fit, the run ends `failed`.
- `model` mode: answer each `tool_requests[].request_id`; the envelope's `operation.contract`
  must be the token's contract and `operation.name` the requested operation (a tool ending in
  `__other_region` is answered by `<operation>/other-region`). A step with requests
  outstanding is 409 `tool_results_incomplete`.
- Ending codes: 409 `run_closed`, 409 `step_limit_reached` (the 9th step), 403
  `no_model_permitted` (the run ends `refused`), 502 `model_output_invalid`, 503 from a
  backend. Envelope refusals: 422 `envelope_invalid`, 403 `envelope_foreign_session`, 409
  `envelope_duplicate`, 409 `tool_request_unknown`, 409 `envelope_limit_reached`.

### What the stub writes (7.1)

The stub never invents a value:

- `guided` mode: one step, `final`. The text is the `statement` of every fact in the transcript
  (history turns first, then the envelopes of this run, in the order handed back), each followed
  by its reference, joined by one space: `"<statement 1> [F1] <statement 2> [F2]"`. In the
  answer of record the references become `[1]`, `[2]` in order of first use. With no fact at
  all the text is exactly `Nothing was found in this view.`
- `model` mode, step 1: the tool whose name and description share the most words with the
  question (a small list of common words left out; ties: the first in the tool list), with
  each required parameter taken literally from the question: a word that holds a digit,
  matches the parameter's pattern (or enum), and, when the parameter's description gives an
  example (`for example PRT-EU-M001`), has the example's prefix before the first dash. If a
  required parameter cannot be filled, no tool is asked for and the text is the "nothing
  found" sentence. Step 2 (after the results): `final`, as in `guided` mode.

For the slice question in `guided` mode with one envelope of `factor_exposure_changes`, the
answer of record is therefore `"<statement 1> [1] <statement 2> [2] ..."`, one marker per
fact of the envelope, and `citations` lists the facts' ids in that order. In `model` mode the
slice question names the mandate (`M-EU-001`), not the portfolio id (`PRT-EU-M001`): the stub
asks for no tool and answers "Nothing was found in this view.".

### The llama route (7.2, branch 28)

`app/llama.py`, its own module (`LlamaBackend`, and `local_backend(settings)` that `app.main`
uses to pick llama or the stub). The gateway's transcript stays in the Messages shape; this
module translates the exact request of `model.call.opened` to the llama.cpp chat shape and the
answer back:

- guided mode: system (instructions + answer rules) and one user message (the question and the
  short form of each envelope, joined by an empty line); no tools. Model mode: the contract's
  tools as `function` tools, `tool_choice: "auto"`; the model's tool calls become `tool_use`
  blocks, their results `tool` messages.
- every request: `chat_template_kwargs: {"enable_thinking": false}`, `max_tokens =
  LOCAL_MAX_TOKENS`, temperature 0.2, top_p 0.8, top_k 20, seed 42, no streaming.
- the answer: `reasoning_content` and any `<think>` block are never answer text (a warning
  `local_model_thought_removed` is logged, without text); `[F1, F2]` becomes `[F1] [F2]`; an empty
  text or `finish_reason: length` is unusable output (one repair, then 502
  `model_output_invalid`); the raw response is the audit payload, unchanged.
- errors: no connection, a time-out, a lost connection, or the server's own 503 while it loads
  the model: 503 `local_llm_unavailable` (a refused connection or that 503 is tried again for 10
  s); any other status or shape: 502 `local_model_error`. Never another route.
- time: `LOCAL_TIMEOUT_SECONDS` (300) bounds the whole step, repair included; the agent runtime
  waits 330 s.

### The hosted route (branch 29)

On only when `ANTHROPIC_API_KEY` is set. The request each step sends is built in
`AnthropicBackend.prepare()` and recorded whole (without the key, which the SDK adds as a header)
as the `prompt` payload of `model.call.opened` before the call:

| Field | Value |
|---|---|
| `model`, `max_tokens` | `HOSTED_MODEL` (`claude-opus-5-5`), `HOSTED_MAX_TOKENS` (4096) |
| `system`, `messages` | the transcript (5.2): every envelope as `{"envelope": <body without sig>, "refs": {...}}`; the model's blocks (thinking included) passed back unchanged; all tool results of one step in one user message |
| `tools`, `tool_choice` | `model` mode only: `name`, `description`, `input_schema`, `strict: true`; `{"type": "auto"}` |
| `output_config` | `{"effort": HOSTED_EFFORT}` (`medium`) |
| `fallbacks` | `"default"` with the header `anthropic-beta: server-side-fallback-2026-07-01` (`HOSTED_REFUSAL_FALLBACK=off`: neither) |
| `stream` | `true`; the SDK assembles the message |
| never | `temperature`, `top_p`, `top_k`, `thinking`, a forced `tool_choice`, a last assistant message |

How a step ends on the hosted route: `end_turn` final; `tool_use` tool requests; `refusal` a
`refused` step (category from `stop_details`); `max_tokens` one repair, then 502
`model_output_invalid`; 429 and 5xx after the SDK's two retries, a time-out
(`HOSTED_TIMEOUT_SECONDS` for the whole call) or a cut stream: 503 `hosted_model_overloaded`;
another 4xx or a body that is not the vendor's: 502 `hosted_model_error` (the vendor's status and
error type only in `model.call.closed`); the proxy unreachable or refusing (its `egress_*` codes):
503 `llm_egress_unavailable`. A hosted failure never moves the run to the local route.

For a stack with the hosted route against the fake (no real key anywhere):

```
ANTHROPIC_API_KEY=fake-key IFP_HOSTED_BASE_URL=http://fake-anthropic:8000 \
IFP_EGRESS_ALLOW=fake-anthropic:8000 IFP_LOCAL_ROUTE=stub docker compose --profile test up --build -d
```

### Starting the stack for the slice

`LOCAL_ROUTE` comes from `IFP_LOCAL_ROUTE`, default `llama` (`topology.yaml`): the real local
model answers. `IFP_LOCAL_ROUTE=stub` keeps the built-in stub for tests and weak machines
(tokens.md, 7.2); the merge gate runs both.

## Data it owns

None on disk. Runs live in memory: the transcript, the outstanding tool requests, the answer of
record, for `RUN_KEEP_SECONDS` after the run ends. A restart loses every open run. Everything
that must last is in the audit trail.

## Settings

Environment variables only (`app/config.py`), section 3 of the contract. The topology sets the
first fourteen; the others take their defaults (`HOSTED_EFFORT` `medium`, `HOSTED_MAX_TOKENS`
4096, `HOSTED_TIMEOUT_SECONDS` 120, `HOSTED_REFUSAL_FALLBACK` `default`, `LOCAL_MAX_TOKENS` 512,
`LOCAL_TIMEOUT_SECONDS` 300, `MAX_STEPS_PER_RUN` 8, `MAX_ENVELOPES_PER_RUN` 16,
`RUN_KEEP_SECONDS` 900).

The local route's three limits are caps, not settings (drawing 07, branch 45): the prompt
budget 9,000 characters, the results reserve 3,000 and 12 facts per envelope are
`local_prompt_budget_chars`, `local_results_reserve_chars` and `local_facts_per_envelope` in
`policy/caps.yaml`, read from `generated/policy/data.json` at start (`app.generated.Release.caps`).
A cap that is missing, or a reserve that is not smaller than the budget, stops the start. The
variables `LOCAL_PROMPT_BUDGET_CHARS`, `LOCAL_RESULTS_RESERVE_CHARS` and `LOCAL_FACTS_PER_ENVELOPE`
are gone.

| Variable | Value in the topology |
|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | `<cell>`, `<CELL>`, `llm-gateway` (the image refuses another name and `global`) |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | `/run/ifp/keys`, `info` |
| `SESSION_URL`, `OPA_URL`, `AUDIT_URL` | the cell's session-service, opa, audit-service |
| `LOCAL_ROUTE` | `${IFP_LOCAL_ROUTE:-llama}`: `llama` or `stub` |
| `LOCAL_LLM_URL` | `http://local-llm-<cell>:8000` |
| `LOCAL_PLAN_MODE`, `HOSTED_PLAN_MODE` | `guided`, `model` |
| `ANTHROPIC_API_KEY` | `${ANTHROPIC_API_KEY:-}`: empty = the hosted route is "not configured"; tests use `fake-key` only |
| `HOSTED_BASE_URL`, `HOSTED_MODEL`, `HOSTED_PROXY_URL` | `https://api.anthropic.com`, `claude-opus-5-5`, `http://llm-egress-<cell>:8000` |
| `CELL_SYNTHETIC_DEMO` | `false` in eu, `true` in us |

## Start-up and health

Before `/healthz` answers 200: settings; keys (`own/assertion.key`, `own/question-hash.key`,
`public/keys.json` with the session key of session-service and the envelope key of
query-api); the generated files (`/app/generated`: `release.json`, `policy/data.json`,
`contracts/`, `instructions/`, `mcp/`). A missing piece stops the start with one sentence and
exit code 1. Instructions, tool lists or policy data that differ from their fingerprints in
`release.json` do not stop the start: `/readyz` reports `generated: false` and runs of that
agent are refused with 503 `instructions_unregistered`. `release.loaded` is then written in
the background, retried (1 s, doubling, at most 30 s) until audit-service takes it.

## Tests

From the repository root, Docker only.

```
docker build -f services/llm-gateway/Dockerfile --target test .     # L1
sh services/llm-gateway/checks/l2.sh                                 # L2 (containers)
sh tests/local-model/checks/l3.sh                                    # L3: the llama route's server, real model
sh services/llm-gateway/checks/l2_hosted.sh                          # L2, the hosted route (branch 29)
sh services/llm-gateway/checks/l3_hosted_agent.sh                    # L3, an agent in plan mode model
COMPOSE="docker compose -p ifp-main" sh services/llm-gateway/checks/hosted_stack_check.sh   # L4, running stack
```

Branch 29 adds to L1 `tests/test_hosted.py`: the test stage copies the programs of
`tests/fake-anthropic/app` and `services/llm-egress/app`, and the tests start both on 127.0.0.1
(the proxy allowing the fake's address), so every hosted case sends the vendor's SDK through the
real proxy to the real fake. `l2_hosted.sh` (project `ifp-t29-gateway`) runs the images as the cell
runs them under profile test; `l3_hosted_agent.sh` (project `ifp-t29`) drives
`agent-research-public-eu` in plan mode `model` against the fake on the real platform around the
query API; `hosted_stack_check.sh` is the L4 check of the running stack (EU cell). The L2 and L3
checks of branch 29 pass (integration of phase D), and so does the L4 check on the full stack.

L1 runs the unit tests while the image builds: the application with stand-ins for
session-service and audit-service, test keys, and the real policy engine (the opa binary and
the generated bundle, started on the loopback). L2 starts a throw-away Compose project
(`ifp-t19-gateway`, no published port): the platform's key jobs and opa image, stand-ins for
session-service and audit-service, the gateway image with the EU cell's settings and
`LOCAL_ROUTE=stub`; it runs the slice question over HTTP, then stops the audit stand-in, the
session stand-in and opa in turn, restarts the gateway, and removes everything. The gateway owns
no database; L2 is not part of its merge gate but is kept as the container check. The cases:
`TESTPLAN.md`.

## Choices

Places where the contract was silent or said two things.

1. **`release.loaded` carries two more fields**, `instructions` (agent -> sha256 of the baked
   instructions file) and `policy_data` (sha256 of the baked `policy/data.json`), besides the
   five of section 9. LLM-34 asks for the fingerprint of the baked instructions and policy
   data; `parts` of `release.json` has no instructions part.
2. **The local budget** counts the instructions with the answer rules, every text and every
   tool result of the transcript, in characters; not the tool list of `model` mode, which is
   fixed per contract (6.2 step 7 names instructions, history and question only).
3. **A single envelope that does not fit** ends the run (`failed`, `transcript_too_large`) only
   in `guided` mode and only when no envelope of the run has been accepted yet. 6.4 says "a call
   with a single item that still does not fit ends the run", while `api/agent-runtime.md`, 7,
   has the runtime stop at the first 413 and use what fitted, and, in `model` mode, hand back
   `transcript_too_large` in its place.
4. **Close**: both reasons give status `cancelled` (6.6 names only that status); `run.closed`
   has `outcome = error` and `reason_code` = the reason.
5. **A route withdrawn at a step** ends the run with status `refused`, `refusal` null (no model
   declined), `run.closed` `outcome = refused`, `reason_code = no_model_permitted`.
6. **A session that ends without a close** ends the run with status `failed`, `failure_code`
   `session_ended` (6.6 names the reason code, not the status).
7. **`run.closed` that cannot be written after a final answer** turns the run `failed`
   (`audit_unavailable`) and the step is 503: an answer without its closed event is not one of
   record. A close by `ask-service` or the sweep is not held back by the audit service (logged
   `run_close_not_audited`; the opened event stays without its pair for the verify command).
8. **The stub's history**: its answer lists every fact of the transcript, history included, as
   7.1 says ("in transcript order"); the facts of earlier turns come first.
9. **Error codes an agent may hand back**: the codes of `api/query-api.md` 5.1, the shared
   list of README 4.4, and `xregion_leg_unknown`, `transcript_too_large` (named by the agent
   runtime's contract). Any other text: `operation_failed`.
10. **Request id of a stub tool request**: `toolu_stub_<step>_01`.
11. **The llama route** (branch 28): the server's 503 while it loads the model counts as "cannot
    be reached" (503 `local_llm_unavailable`), not as an error of the server; the step's time
    limit covers the repair attempt too, so a local step never outlasts the agent runtime's 330 s;
    the answer text is cleaned of thoughts and grouped references before it is recorded, the
    response as received is what the audit keeps; sampling settings are fixed in the code (the
    contract names none). A tool call without an id gets `toolu_local_<step>_<n>`.
12. **LLC-11** (`docs/test-plans/local-model.md`) first said "refused: no model is permitted"
    for a stopped local model. Until branch 39 the contract kept the local route always
    available and the step was 503 `local_llm_unavailable`. Since branch 39 (the owner's
    decision on `docs/design/left-out.md` 6, item 18) the gateway asks the llama.cpp server's
    `GET /health` at the start and every `LOCAL_HEALTH_INTERVAL_SECONDS` (5) and reports
    `available.local` from its last answer (`app.api.local_watch`, `check_local`): while the
    model is down or loading, previews have no route and opens and steps are 403
    `no_model_permitted`; at the first 200 the route is back, without a restart. A step already
    sent when the server goes down is still 503 `local_llm_unavailable` (case 20). One log line
    when the state changes (`local_route_unavailable`, `local_route_available`).
13. **The API key travels as `Authorization: Bearer`** (branch 29). The SDK 2.x (`anthropic`
    2.25.0, API version 2026-10-21) sends `ANTHROPIC_API_KEY` in that header, not `x-api-key`
    as 7.3 said. The fake reads either header, as the vendor does; the contract is corrected.
14. **`HOSTED_TIMEOUT_SECONDS` bounds the whole call**, the SDK's two retries included (and each
    attempt in the SDK). A step on the hosted route is never held longer than that.
15. **The proxy's own refusals** are told apart by their body (`error.code` starting with
    `egress_`, api/llm-egress.md 5): 503 `llm_egress_unavailable`, `vendor_error_type` = that
    code. A connection that cannot be made at all is the proxy's too (every hosted request goes
    to it first). A stream that breaks after it started is `hosted_model_overloaded`.
16. **A body that is not the vendor's** (not JSON, events out of order) is 502
    `hosted_model_error`, `vendor_status` 200, `vendor_error_type` `malformed_response:<type>`.
17. **Not configured**: without a key the hosted backend is `NotConfigured`; a step that reached
    it through a fault would be 403 `no_model_permitted`, and nothing is sent.
18. **`eager_input_streaming`** is not set on the tools: 7.3 lists the tool fields exactly
    (`name`, `description`, `input_schema`, `strict`).

## Not yet

- The llama route's cases against the real model run in L3/L4 (`tests/local-model/`); the
  hosted route's L2, L3 and L4 checks pass (integration of phase D).
- The US cell is not built (EU-only scope); LLM-28's US half, ARS-12 and AOP-10's US half are
  not run. The US cell is not run in this branch's tests. LLM-13 and LLM-14 run on an EU gateway with
  `CELL_SYNTHETIC_DEMO=true`, the US cell's setting; the US cell's own scopes, keys and
  synthetic builds are not exercised.
