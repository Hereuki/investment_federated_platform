# fake-anthropic

The image `ifp/fake-anthropic` (container `fake-anthropic-<cell>`, profile `test` only): the
stand-in for the hosted model's API, so the real hosted code path of the gateway (the vendor's
SDK, streaming, errors, refusals, the proxy `llm-egress`) runs without a key. It is reachable as
`fake-anthropic:8000` on `<cell>-egress` only; the gateway reaches it through `llm-egress`.

Contract: `docs/contracts/api/llm-gateway.md`, section 8. Test plan: `TESTPLAN.md` here.

## What is built (branch 29)

| Path | What |
|---|---|
| `GET /healthz`, `GET /readyz` | 200 `{"status": "ok", "service": "fake-anthropic", "cell": "<cell>"}`; ready with no checks |
| `POST /v1/messages` | the vendor's Messages API: the vendor's checks for what the gateway must get right, then an answer scripted by directives in the question, as one JSON message or (with `stream: true`) the vendor's Server-Sent Events |
| `GET /_test/requests` | every request received, in order: headers (never `x-api-key`, `authorization`, `proxy-authorization`, `cookie`) and the body |
| `DELETE /_test/requests` | clears that list and the attempt counters |
| any other path | 404 `not_found` (the platform's error shape) |

### The checks (answered with the vendor's error body, `request_id: "req_fake"`)

| Request | Answer |
|---|---|
| no key `fake-key`, neither in `x-api-key` nor as `Authorization: Bearer` | 401 `authentication_error` |
| no `anthropic-version` | 400 `invalid_request_error` |
| `model`, `max_tokens` or `messages` missing; `messages` empty | 400 |
| `model` is not `claude-opus-5-5` | 404 `not_found_error` |
| `temperature`, `top_p` or `top_k` | 400 |
| `thinking.type` `disabled` or `enabled` | 400 |
| `tool_choice.type` `any` or `tool` | 400 |
| the last message has role `assistant` | 400 |
| `fallbacks` without `anthropic-beta: server-side-fallback-2026-07-01` | 400 |
| a `tool_result` for no earlier `tool_use`; the results of one step not all in the one user message right after | 400 |

### The directives (in the question: the last user text that holds one)

| Directive | Behaviour |
|---|---|
| none | with envelopes in the request (the hosted form `{"envelope", "refs"}` or the local short form): `end_turn` with `"<statement> [F<n>]"` for every fact in transcript order; else `"Nothing was found in this view."` |
| `[[fake:call <tool> <one-line JSON>]]` (may repeat) | first request: a `thinking` block (signature `fake-signature-<n>`) and one `tool_use` per directive, `stop_reason: tool_use`; after the results: the default answer |
| `[[fake:refusal]]` | 200, `stop_reason: refusal`, `stop_details: {"type": "refusal", "category": "cyber", "explanation": "fake refusal"}`, no content |
| `[[fake:rate_limit <n>]]` / `[[fake:overloaded <n>]]` | 429 `rate_limit_error` / 529 `overloaded_error`, `retry-after: 0`, for the first n attempts of this question |
| `[[fake:bad_tool]]` | a `tool_use` of `no_such_operation`, every time |
| `[[fake:uncited]]` | `end_turn`, a sentence citing `[F999]` |
| `[[fake:invent]]` | `end_turn`, `"The value is 123456.78."` |
| `[[fake:stream_cut]]` | streamed: `message_start`, then the connection is dropped (no end of the chunked body); not streamed: a body that is not JSON |
| `[[fake:malformed]]` | streamed: an event whose data is not JSON; not streamed: a body that is not JSON (the "malformed body" of LLM-27) |
| `[[fake:slow <seconds>]]` | waits before answering |

Streamed answers come in the vendor's order: `message_start`, per block `content_block_start`,
`content_block_delta` in pieces of 12 characters (`text_delta`, `input_json_delta`,
`signature_delta`), `content_block_stop`, `message_delta` (`stop_reason`, `stop_details`,
`usage`), `message_stop`. Usage is always 100 input and 20 output tokens.

## How it runs

Started with `python -m ifp_common.serve app.main:app`, port 8000, user 10001, read-only root,
96 MiB, profile `test`. No settings of its own: the key, the model and the beta it accepts are
constants (`app/config.py`) - the stand-in cannot be configured into accepting what the vendor
refuses. The stack that uses it is started with `ANTHROPIC_API_KEY=fake-key`,
`IFP_HOSTED_BASE_URL=http://fake-anthropic:8000`, `IFP_EGRESS_ALLOW=fake-anthropic:8000`.

## Build and test

```
docker build -f tests/fake-anthropic/Dockerfile --target test .
```

The fake is also run, as a program, by the gateway's L1 (`services/llm-gateway/tests/test_hosted.py`)
behind the real `llm-egress`, and as an image by `services/llm-gateway/checks/l2_hosted.sh`,
`l3_hosted_agent.sh` (both pass) and `hosted_stack_check.sh` (not run yet, full stack).

## Choices

1. **The key is read from `x-api-key` or `Authorization: Bearer`**: the vendor's SDK 2.x sends
   the key as a bearer token; the vendor accepts both.
2. **`[[fake:malformed]]`** is added to the contract's directives, for the "malformed body" of
   LLM-27.
3. **A `thinking` block comes before the tool requests**, as the real model writes one: the
   gateway must pass it back unchanged (contract 7.3, "History").
4. **Every request is recorded**, refused ones too, so a test can prove that nothing arrived.
5. **The question** is the last user text that holds a directive (without one, the last user
   text), so the gateway's repair note does not hide the directives.
