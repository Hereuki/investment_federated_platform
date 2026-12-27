# Test plan - llm-gateway

| | |
|---|---|
| Element | `llm-gateway-<cell>`: the only way to a language model; with it the model proxy `llm-egress-<cell>` and the test stand-in `fake-anthropic` |
| Folder | `services/llm-gateway/`; `tests/fake-anthropic/` |
| Design | sections 2.3, 4.2 (steps 5, 8, 9, 14, 15), 5.1, 5.3, 14 |
| Enforcement | **EP4** |

## What it must do

1. Open a run for `ask-service`: store the recorded question and the platform-built history. The gateway owns
   the run transcript from then on (fix A2).
2. Answer an agent's "next step": build the model input itself from the agent's registered instructions (baked
   into the image), the question, the history and the envelopes received so far; return model output or tool
   requests.
3. Accept envelopes from the agent only if each is signed by this cell's query API for this session and run.
4. Choose the route with `opa` (decision Q6): walled or resident data to the local model in the cell only;
   data behind no wall to hosted or local; walled or resident data to hosted only when the build's stamp in
   the signed envelope says synthetic AND the cell allows it; otherwise refuse.
5. Routes: `local` = `llama` (default) or `stub`; `hosted` = on only when `ANTHROPIC_API_KEY` is set.
6. Write `model.opened` before every model call and `model.closed` after; refuse if the first cannot be
   written.
7. Record the final model output as the answer of record and hand it, with the run's envelopes, to
   `ask-service` only.
8. Tell the portal, through `ask-service`, which route a context will use before a question is sent (fix F2).
9. Two plan modes with the same events: `model` and `guided`.

## What it must refuse

- Free text, instructions or earlier turns from an agent: the agent's calls carry no such field.
- An envelope that is unsigned, changed, of another session, of another run, or signed by another cell (unless
  flagged aggregate in the cross-region slice).
- A session that is closed or expired; a run id that is not the token's.
- Any route the rule does not allow; the hosted route when no key is set ("not configured").
- A request for the answer of record from anyone but `ask-service`.
- A model call when the audit event cannot be written.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| LLM-01 | L1 | `ask-service` opens a run; the agent asks for the next step (stub route) | The stub asks for a tool that exists in the agent's contract; `model.opened` then `model.closed` are written in that order | fix A2, E1 |
| LLM-02 | L1 | The agent hands back a valid envelope and asks for the next step | A final answer whose every value appears in the envelope; numbered citations point at envelope facts | fix F3 |
| LLM-03 | L1 | The stub is given envelopes with unusual values (a number that appears nowhere else) | The answer contains only values from those envelopes; no value from a contract's test file | fix F3 |
| LLM-04 | L1 | The agent's request includes extra fields: `text`, `system`, `messages` | Refused as an invalid request; nothing is added to the transcript | fix A2 |
| LLM-05 | L1 | An unsigned envelope; a changed one; one of another session; one of another run | Each refused and audited; the transcript is unchanged | EP4 |
| LLM-06 | L1 | An envelope signed by the other cell's key, not flagged aggregate | Refused | design 7.3 |
| LLM-07 | L1 | "Next step" after the session was closed; with an expired token; with a run id that differs from the token's | Each refused | fix A4 |
| LLM-08 | L1 | The audit client fails on `model.opened` | Refused; the model is not called | audit rule, fix E1 |
| LLM-09 | L1 | The model call fails after `model.opened` | A `model.closed` event with the failure is written; if that also fails, the "opened without closed" is left for the verify command | fix E1 |
| LLM-10 | L1 | Routing: session {`M-EU-001`}, EU cell (synthetic allowance off), hosted on | Local route only; the hosted route is not contacted | decision Q6 |
| LLM-11 | L1 | Routing: session {no wall}, build with GLOBAL rows only, hosted on | Hosted is permitted | decision Q6 |
| LLM-12 | L1 | Routing: session {no wall} but the build holds resident rows | Local only | decision Q6 |
| LLM-13 | L1 | Routing: US cell (allowance on), walled session, envelope stamp "synthetic" | Hosted is permitted | fix F1 |
| LLM-14 | L1 | Routing: US cell (allowance on), walled session, envelope stamp absent or "not synthetic" | Local only. The cell setting alone is not enough | fix F1 |
| LLM-15 | L1 | Routing: walled session, local route unavailable | Refused "no model is permitted for this data in this region"; nothing is sent elsewhere | decision Q6 |
| LLM-16 | L1 | No key set; a session that would be allowed hosted | The hosted route answers "not configured"; the local route is used where the rule allows | shape 5 |
| LLM-17 | L1 | Ask for the route of a context before any question | The route name and where it runs are returned; no model is called | fix F2 |
| LLM-18 | L1 | The answer of record is requested by `ask-service`; by an agent; by the portal's assertion | Only `ask-service` gets it | fix A3 |
| LLM-19 | L1 | `guided` mode and `model` mode on the same question | The same kinds of audit events and envelopes in both | design 5.1 |
| LLM-20 | L4 | Hosted route against `fake-anthropic`: a normal answer | The vendor client library is used; the request went through `llm-egress`; the answer is recorded | fix F4 |
| LLM-21 | L4 | Fake asks for a tool, then answers | Tool request returned to the agent; second round sends the envelope body without its signature | fix F4 |
| LLM-22 | L4 | Fake streams an answer in pieces | The gateway assembles it; the recorded answer equals the pieces joined | fix F4 |
| LLM-23 | L4 | Fake refuses (the model declines) | A normal outcome: the user sees "the model declined"; audited; no retry on another route | design 5.3 |
| LLM-24 | L4 | Fake answers "too many requests", then normally | One bounded retry; then the answer | fix F4 |
| LLM-25 | L4 | Fake answers "overloaded" every time | A refusal with reason; `model.closed` records the failure | fix F4 |
| LLM-26 | L4 | Fake never answers | The gateway times out; refusal with reason | fix F4 |
| LLM-27 | L4 | Fake cuts the stream in the middle; sends a malformed body | Refusal with reason; no partial text is recorded as the answer | fix F4 |
| LLM-28 | L4 | Read the fake's record after an EU walled question and a US walled synthetic question | EU: no request arrived. US: one request, containing no row that is not in the session's envelopes | decision Q6, fix F1 |
| LLM-29 | L4 | The fake's record: check the request shape | History is append-only across rounds; no forced tool choice; the model name is the gateway's setting | design 5.3 |
| LLM-30 | L4 | From the gateway, connect to a host other than the allowed one through `llm-egress` | Refused by the proxy | design 2.8 |
| LLM-31 | L4 | From `local-llm`, try to reach anything | No route but back to the gateway | design 7.2 |
| LLM-32 | L4 | With `LOCAL_ROUTE=llama`: the slice question in `guided` mode | An answer with citations from the real local model, within the time the owner sets* | decision D4 |
| LLM-33 | L4 | Search the gateway's logs for marker values, questions and prompt text | None found | conventions: logs |
| LLM-34 | L1 | Start the service | `release.loaded` carries the fingerprint of the baked instructions and policy data | fix E2 |
| LLM-35 | L1 | A guided run that looked nothing up, its contract listing `query_plan` | The fallback: the model is shown the fixed note and offered only the candidates, `semantic_search` and `query_plan`; the stub writes a plan for a question that names a class (a count plan for "how many") | llm-gateway.md 5.4 |
| LLM-36 | L1 | Candidates at open: unknown, `query_plan`, `semantic_search`, twice the same, four; then two valid ones | Each refused 422; the valid ones offered first, in their order | llm-gateway.md 5.4, 6.2 |
| LLM-37 | L1 | A plan's envelope (facts marked `plan`) handed back under its request id | Accepted; the next step answers from its facts, citing them | llm-gateway.md 5.4 |
| LLM-38 | L1 | `plan_invalid` with `error_reason` `unknown_property`; then with a reason that is no word of the checks | The model sees `the operation was refused: plan_invalid (unknown_property)`; the other reason is dropped | llm-gateway.md 5.4, query-plans.md 4 |
| LLM-39 | L1 | The last fallback step; a question that names no class | No tool offered, the model answers; refused `no_approved_query` when nothing was looked up | llm-gateway.md 5.4 |
| LLM-40 | L1 | The local request of the first fallback step; a later one; a tool that is not offered | `tool_choice: required` first, `auto` otherwise; the tool not offered is unusable | llm-gateway.md 5.4, 7.2 |

## Test data

- Envelope fixtures signed with a test key; one per failure kind.
- A fake `opa` and a fake audit client for L1.
- The control endpoint of `fake-anthropic` to select its behaviour per test.

## How to run

```
docker compose build python-base
docker build --target test services/llm-gateway
LOCAL_ROUTE=stub docker compose --profile test run --rm wall-tests -k llm
```

The gateway has no database, so there is no L2 run. LLM-32 runs only in the final clean-state run.
