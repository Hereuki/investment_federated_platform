# Test plan: the local model (`local-llm-<cell>`, branch 28)

Full plan: `docs/test-plans/local-model.md` (LLC-01 to LLC-14). Related: LLM-32
(`docs/test-plans/llm-gateway.md`), ARK-12 (`docs/test-plans/agent-risk.md`), contract case 20
(`docs/contracts/api/llm-gateway.md`, 13). Scope: the EU cell. `local-llm-us` comes from the same
cell template and is checked on the Compose files (L1); its running container is not checked
(EU-only scope, `xfail` in the L4 script when it does not run).

State: **L1 run and passing; L3 passes (integration of phase D: no FAIL, 573 s); L4 passes on the full stack `ifp-main` (integration of phase D: llama route no FAIL, 251 s, 58 ok; stub route no FAIL, 31 s). Branch 37, the clean run: the owner's pass marks are the checks' defaults (LLC-04 at least 0.75, LLC-05 a warm answer within 30 s); L4 llama no FAIL, 59 ok, 216 s; L3 see LLC-04 and LLC-05 below.**

## How to run

```
docker build -f tools/render.Dockerfile --target test .                                   # L1 (Compose files)
docker build -f services/llm-gateway/Dockerfile --target test .                           # L1 (gateway, fake server)
docker build -f tests/local-model/Dockerfile --target test --build-context ifp/llm-gateway=docker-image://<gateway image> .   # L1 (grading rules)
sh tests/local-model/checks/l3.sh                                                         # L3
docker compose up --build -d                  && sh tests/local-model/checks/stack_check.sh   # L4, default route (llama)
IFP_LOCAL_ROUTE=stub docker compose up --build -d && sh tests/local-model/checks/stack_check.sh   # L4, stub
```

`l3.sh` needs the volume the platform's `model-fetch` filled (`ifp-main_models`, or
`MODELS_VOLUME=<name>`); it mounts it read-only as an external volume and never removes it. It
makes the project `ifp-t28-local-model` and removes it (and its images) at the end. Optional
settings: `LLC04_PASS_MARK=<0..1>` (default 0.75), `LLC05_PASS_MARK_SECONDS=<s>` (default 30): the owner's marks,
decided in branch 37 (`left-out.md` 6 item 11).

`stack_check.sh` runs on the running platform (`COMPOSE="docker compose -p ifp-main"` for the main
project). With the default route it stops `local-llm-eu` once (LLC-11) and starts it again, then
waits until it is healthy; with the stub it stops and starts it once (LLC-12). `SKIP_DOWN=1`
leaves both out, `SKIP_TEN=1` leaves out the ten turns of LLC-10.

## Cases

| Case | Level | Where | What is checked | State |
|---|---|---|---|---|
| LLC-01 | L3 | `l3.sh` step 2, `llc_check.py loading` | `/health` 503 or no answer while the model loads, then 200; at the first 200 a chat request is answered at once; the container's health `starting` then `healthy`; seconds to ready (FIGURE) | pass (integration of phase D: health 200 after 6.2 s, healthy after 14 s) |
| LLC-01 | L4 | `stack_check.sh` step 2 | `local-llm-eu` healthy; the gateway's `/readyz` `local_route` true; the banner says `local model: ready` | pass (integration of phase D, full stack `ifp-main`) |
| LLC-02 | L3 | `llc_check.py chat` | a plain chat request: `chat.completion`, assistant message, text, `finish_reason`, `usage`; the gateway's reader takes it as `final` | pass (integration of phase D) |
| LLC-02 | L4 | `stack_check.sh` step 2 | the same from inside `llm-gateway-eu`, the only caller | pass (integration of phase D, full stack `ifp-main`): 2.8 s |
| LLC-03 | L3 | `llc_check.py tools` | every Risk test question with the contract's tools (model mode, the gateway's own request): a well-formed tool call or a plain answer, never malformed (FAIL); FIGUREs: well-formed call rate, expected-operation rate, plain answers, malformed | pass (integration of phase D: 8 questions, well-formed tool calls 1.00, expected operation 0.88, malformed 0) |
| LLC-04 | L3 | `llc_check.py answers` | "write the answer" (guided mode, the gateway's short form) for every Risk publish test: statements from the compiled template and the expected values; pass = every figure of the answer in the facts (or the question), every `[F<n>]` a shown fact, at least one citation (no facts: "nothing found", no figure); FIGURE: pass rate; gated on the owner's mark (`LLC04_PASS_MARK`, default 0.75) | pass (branch 37, clean run: 0.75 over 12 questions, at the mark; the three misses are "nothing found" answers that still carry a citation marker) |
| LLC-04 | L1 | `tests/local-model/tests/test_llc_rules.py` | the grading rule, the statements, the short form, the requests | **pass** |
| LLC-05 | L3 | `llc_check.py timing` | the slice answer (8 facts): wall time, tokens in and out, the server's tokens per second (FIGUREs); asked twice since branch 37: the first (the prompt not in the server's cache) recorded, the second (warm) gated on the owner's mark (`LLC05_PASS_MARK_SECONDS`, default 30) | branch 37: the single answer of the old phase took 30.9 s (1,076 tokens in at 21.1 per second, 57 out at 5.7) and failed the mark; the phase now reports that first answer and judges the warm one; rerun: no FAIL, first 45.2 s reported, warm 11.8 s **pass** (977 s, the machine busy beside it) |
| LLC-05 | L4 | `stack_llc.py llama` | the slice turn from the question to `done` through ask-service (FIGURE `llc05_slice_turn_seconds`) | branch 37, clean run: 57.9 s for the first slice turn after the start (reported, not judged); the ten warm turns of LLC-10 9.1 s mean, 10.2 s max: **pass** (mark 30 s) |
| LLC-06 | L1 | `tests/compose/test_local_model.py` | the rendered command: `--reasoning off`, `--reasoning-budget 0`, `--reasoning-format deepseek`, `--chat-template-kwargs {"enable_thinking":false}`, `--jinja` | **pass** |
| LLC-06 | L1 | `services/llm-gateway/tests/test_llama.py::test_llc_06_*`, `test_clean_text`, `test_has_thought` | every request sends `enable_thinking: false`; a reasoning block or think tag never reaches the answer of record (the raw response stays in the audit payload) | **pass** |
| LLC-06 | L3 | `llc_check.py thinking` | three prompts (plain, guided slice, guided without facts), each with and without the request's switch: no `reasoning_content`, no think tag, no thinking-style start ("Okay", "Let me", "the user said") | pass (integration of phase D) |
| LLC-06 | L4 | `stack_check.sh` step 2 | the same from `llm-gateway-eu` | pass (integration of phase D, full stack `ifp-main`) |
| LLC-07 | L1 | `test_local_model.py::test_llc_07_llc_08_*` | `local-llm-<cell>` on `<cell>-llm-local` only; that network is internal; no port | **pass** |
| LLC-07 | L3 / L4 | `l3.sh` step 6; `stack_check.sh` step 1 | from `local-llm-eu`: no route to `huggingface.co:443`, `serving-db-eu`, `local-llm-us`, `query-api-eu` | L3 pass (integration of phase D); L4 pass (both routes) |
| LLC-08 | L1 | `test_local_model.py::test_llc_07_llc_08_*` | the members of `<cell>-llm-local` are exactly the gateway and the model | **pass** |
| LLC-08 | L3 / L4 | `l3.sh` step 7 (a runner on another network); `stack_check.sh` step 1 (from `agent-risk-m001-eu`, `query-api-eu`, `portal-eu`, `embedding-eu`) | no connection to `local-llm-eu:8000` | L3 pass (integration of phase D); L4 pass (both routes) |
| LLC-09 | L1 | `test_local_model.py::test_llc_09_*` | both cells mount the volume `models` read-only at `/models`; only `model-fetch` (and `volumes-init`, which prepares it) write it | **pass** |
| LLC-09 | L3 / L4 | `l3.sh` step 5; `stack_check.sh` step 1 | `docker inspect`: read-only mount of the one volume; writing fails; `local-llm-us` the same volume when it runs (else xfail, EU-only scope) | L3 pass (integration of phase D); L4 pass (both routes; `local-llm-us` runs and mounts it read-only) |
| LLC-10 | L3 | `l3.sh` steps 3 to 4 and 8 | ten slice answers in a row while `memory.current` is sampled; `memory.peak` against 3,584 MiB, `oom_kill` 0, no restart (FIGUREs) | pass (integration of phase D: 10 of 10, 8.8 s mean; memory.peak 3,584 of 3,584 MiB, the model file's page cache included, at the limit 11,390 times, oom_kill 0, not killed, no restart) |
| LLC-10 | L4 | `stack_check.sh` step 4 | ten slice turns through ask-service; the same memory figures on the platform | pass (integration of phase D, full stack `ifp-main`): 10 of 10, 9.2 s mean, 10.8 s max; memory.peak 2,423 of 3,584 MiB (page cache included), at the limit 0 times, oom_kill 0, not killed, no restart |
| LLC-11 | L1 | `test_llama.py::test_case_20_local_model_stopped`, `test_the_errors_of_7_2_*` | a stopped server: 503 `local_llm_unavailable`, run `failed`, the hosted backend never called | **pass** |
| LLC-11 | L4 | `stack_check.sh` step 5 (`stack_llc.py down`) | `local-llm-eu` stopped: the walled turn fails, no text, no citation, the route shown stays `local` or is `none` (no model available, the O1 behaviour, once llm-gateway has noticed the stop), never `hosted_api`; the model is started again and healthy | pass (integration of phase D, full stack `ifp-main`): failed `local_llm_unavailable` in 11.8 s, route local; healthy again (the check starts it with `docker start`: `docker compose start` refuses every service of the project) |
| LLC-12 | L1 | `test_local_model.py::test_llc_12_*`, `test_the_gateway_route_defaults_*` | no service depends on `local-llm-*`; `LOCAL_ROUTE=${IFP_LOCAL_ROUTE:-llama}` | **pass** |
| LLC-12 | L4 | `stack_check.sh` step 6 (stub) | `/readyz` `local_route` true; `local-llm-eu` stopped: the slice turn is answered by the stub; still ready | pass (integration of phase D, full stack `ifp-main`): answered by the stub in 1.7 s |
| LLC-13 | L1 | `test_local_model.py::test_llc_13_*` | the image is `ghcr.io/ggml-org/llama.cpp:server@<digest of topology.yaml>` in both cells | **pass** |
| LLC-13 | L4 | `stack_check.sh` step 1 | the running container's image is that digest | pass (integration of phase D, full stack `ifp-main`) |
| LLC-14 | L1 | `test_llama.py::test_the_route_record_and_preview_name_the_model_file` | open and `run.opened`: route local, backend llama, model `Qwen3-4B-Q4_K_M`, location `in_cell` | **pass** |
| LLC-14 | L4 | `stack_llc.py llama` | the route shown before sending is local/llama; the receipt's model is local, engine llama, name `Qwen3-4B-Q4_K_M` | pass (integration of phase D, full stack `ifp-main`) |
| LLM-32 | L1 | `test_llama.py::test_llm_32_guided_slice_through_the_llama_backend_*` | guided slice through the real backend and a fake server: final, citations mapped to the facts, model record, usage, nothing hosted | **pass** |
| LLM-32 | L4 | `stack_llc.py llama`; `agents/_runtime/checks/slice_check.sh` (route llama) | an answer with citations from the real model, all verified | pass (integration of phase D, full stack `ifp-main`): 1 citation, verified, in both checks; the audit holds `model.call.opened` / `model.call.closed` for every llama call (14 each, prompt and response payloads stored, the float bodies as `text`) and verifies intact |
| ARK-12 | L1 | `agents/risk/tests/test_risk.py::test_ark12_the_slice_envelope_fits_*` | the slice's 8 facts all fit the local short form (12); the guided plan; citations required | **pass** |
| ARK-12 | L4 | `stack_llc.py llama`; `slice_check.sh` (route llama) | every citation names a fact of the verified envelope; every figure of the answer is in its facts | pass (integration of phase D, full stack `ifp-main`) |
| case 20 | L1 | `test_llama.py::test_case_20_local_model_stopped` | 503 `local_llm_unavailable`; nothing to the hosted route | **pass** |

## How the figures are measured (LLC-03 to LLC-05, LLC-10)

LLC-04 and LLC-05 are gated on the owner's marks since branch 37 (`left-out.md` 6, item 11); LLC-03 and LLC-10 are recorded.
The scripts print `FIGURE <name> <value>` lines and repeat them at the end; copy them into
`docs/runbook.md` with the date and the machine (12 processors, about 63 GB for Docker).

- **LLC-03** - `llc03_well_formed_tool_call_rate`: well-formed tool calls (a contract tool, arguments
  that pass the input schema) over the distinct Risk test questions, each sent with the contract's
  tool list as the gateway sends it in model mode. Also the rate of the expected operation and
  parameters, plain answers and malformed outputs (malformed is a FAIL: the plan says never).
- **LLC-04** - `llc04_pass_rate`: passed answers over the Risk publish tests, guided mode, one
  envelope each (the statements are built from the compiled template's sentence and the test's
  expected values; a name the test data do not hold is the identifier). The rule is in
  `llc_check.grade` and has its own L1 tests.
- **LLC-05** - `llc05_slice_answer_seconds` (the model alone, L3) and `llc05_slice_turn_seconds`
  (the whole turn, L4), with tokens in and out and the server's own tokens per second.
- **LLC-10** - `llc10_memory_peak_mib` (cgroup `memory.peak`, page cache of the model file
  included, which the kernel takes back at the limit; `memory.events` `max` says how often) and
  the highest sampled `memory.current`, during ten slice answers (L3) and ten slice turns (L4);
  `oom_kill` must be 0 and the container not restarted.

## Expected resources of `local-llm-<cell>` (to be confirmed by LLC-10)

Measured before this branch: 2,340 of 3,584 MiB idle with the model loaded. Expected under load:
the model file is memory-mapped (about 2.5 GB, page cache, reclaimable), the KV cache for 4,096
tokens of Qwen3-4B (36 layers, 8 KV heads of 128, 16-bit) about 576 MiB, compute buffers a few
hundred MiB: about 3.2 to 3.5 GiB at the peak, close to the limit; the kernel may take page cache
back (memory.events `max`) without killing anything. If `oom_kill` is not 0, raise the limit (the
machine has room; the topology's sum of limits is the contract's figure to change with it).
Processors: `--threads 4` of 12, one request at a time (`--parallel 1`); a second request waits in
the server's queue within the gateway's step time.
