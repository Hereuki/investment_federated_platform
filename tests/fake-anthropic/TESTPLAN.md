# Test plan: fake-anthropic

What it must do: `docs/contracts/api/llm-gateway.md`, section 8. The gateway's cases that run
against it: `docs/test-plans/llm-gateway.md`, LLM-20 to LLM-30 (`services/llm-gateway/TESTPLAN.md`).

## How to run

```
docker build -f tests/fake-anthropic/Dockerfile --target test .
```

Measured (branch 29, Windows 11, Docker Desktop): **L1 58 passed**, about 6 seconds of tests (the
gateway's L1 runs this program behind the real llm-egress: 155 passed there). As an image in
Compose (`services/llm-gateway/checks/l2_hosted.sh`, `l3_hosted_agent.sh`,
`hosted_stack_check.sh`): L2 and L3 pass (integration of phase D: peak 42 MiB of 96); the L4 check is
not run yet (full stack).

## L1 (tests/)

### Start (`test_start.py`)

| # | Case | Test |
|---|---|---|
| S1 | `/healthz` 200 with exactly `status`, `service`, `cell` | `test_healthz_answers_200` |
| S2 | `/readyz` 200, no checks | `test_readyz_answers_200` |
| S3 | an unknown path: 404 `not_found` in the platform's shape | `test_an_unknown_path_answers_404_with_the_standard_error_body` |
| S4 | `X-IFP-Request-Id` made or returned | `test_the_request_id_is_returned` |
| S5 | a missing setting is named | `test_a_missing_setting_is_named` |
| S6 | a missing setting stops the start, plain message, no traceback | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| S7 | another `IFP_SERVICE` refused | `test_the_image_refuses_another_service_name` |

### The vendor's checks, the directives, the shapes, the record (`test_fake.py`)

| # | Case | Test |
|---|---|---|
| F1 | no key, a wrong key, an empty key: 401 `authentication_error`; the key read from `x-api-key` or `Authorization: Bearer`; a wrong or non-bearer authorization 401 | `test_f1_*` |
| F2 | no `anthropic-version`: 400 | `test_f2_*` |
| F3 | `model`, `max_tokens`, `messages` missing, `messages` empty: 400 | `test_f3_*` |
| F4 | another model: 404 `not_found_error` | `test_f4_*` |
| F5 | `temperature`, `top_p`, `top_k`: 400 | `test_f5_*` |
| F6 | `thinking` disabled or enabled: 400; adaptive accepted | `test_f6_*` |
| F7 | forced `tool_choice` (`any`, `tool`): 400 | `test_f7_*` |
| F8 | a last assistant message: 400 | `test_f8_*` |
| F9 | `fallbacks` without the beta header: 400; with it (among other betas): 200 | `test_f9_*` |
| F10 | a `tool_result` for no `tool_use`; one step's results in two user messages: 400; in one: accepted | `test_f10_*` |
| F11 | no directive, no envelope: `"Nothing was found in this view."`; the message shape | `test_f11_*` |
| F12 | envelopes (hosted form, two envelopes; local short form): statements with their references in order | `test_f12_*` |
| F13 | `call` (two directives): thinking block, two `tool_use` with distinct ids; after the results the default answer | `test_f13_*` |
| F14 | `refusal`: 200, `stop_details`, no content | `test_f14_*` |
| F15 | `rate_limit 2`: 429 twice with `retry-after: 0`, then 200 | `test_f15_*` |
| F16 | `overloaded 1`: 529 then 200; DELETE clears the counters | `test_f16_*` |
| F17 | `bad_tool`: `no_such_operation` every time | `test_f17_*` |
| F18 | `uncited`: `[F999]` | `test_f18_*` |
| F19 | `invent`: the number without citation | `test_f19_*` |
| F20 | `stream_cut` through a real server (Uvicorn): `message_start` read, then the client gets an error, no `message_stop`; without stream: not JSON; `malformed`: not JSON (both forms) | `test_f20_*` |
| F21 | `slow`: waits | `test_f21_*` |
| F22 | streaming: the vendor's event order, text in pieces joined to the answer, `input_json_delta` pieces, the refusal's `stop_details` in `message_delta` | `test_f22_*` |
| F23 | the record: bodies and headers, never the key (`x-api-key`, `authorization`), refused requests included | `test_f23_*` |
| F24 | DELETE clears the record | `test_f24_*` |

## In Compose - L2, L3 pass; L4 not run yet (full stack)

| Where | What |
|---|---|
| `services/llm-gateway/checks/l2_hosted.sh` | healthy under the cell's settings (96 MiB, read-only, uid 10001, alias `fake-anthropic` on egress only); the gateway's hosted suite against it; memory peak; exit code 0 at stop; the key in no log line |
| `services/llm-gateway/checks/l3_hosted_agent.sh` | an agent in plan mode `model` against it |
| `services/llm-gateway/checks/hosted_stack_check.sh` | the L4 cases on the running stack (`--profile test`) |
