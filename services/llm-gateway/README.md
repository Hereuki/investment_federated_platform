# llm-gateway

**Demo branch: built to the depth of the slice.** This folder holds the image `ifp/llm-gateway`.

## What it will do

- `llm-gateway-<cell>`: EP4, the only way to a language model. Owns the run transcript; accepts only the registered instructions, the recorded question, platform-built history and signed envelopes of this session; applies the model routing rule; audits every call. Has a built-in stub model.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, question-hash.key) and public.

## API

Contract: `docs/contracts/api/llm-gateway.md`. Built:

| Path | Callers (assertion `iss`) | Also required |
|---|---|---|
| `POST /v1/route-preview` | `ask-service` | - |
| `POST /v1/runs` | `ask-service` | session token (kind `agent`, `run` and `qh` set; open at session-service) |
| `POST /v1/runs/{run_id}/tool-results` | `agent-*`, the token's `holder` | session token; `guided` mode: `request_id` null, before the first step |
| `POST /v1/runs/{run_id}/steps` | `agent-*`, the token's `holder` | session token; body `{}` |
| `GET /v1/runs/{run_id}/answer`, `POST /v1/runs/{run_id}/close` | `ask-service` | session token |

Routing asks `opa` (`POST /v1/data/ifp/model`, result `routes`). The `stub` backend writes the
statements of the facts in the transcript, each with `[F<n>]`, renumbered `[1]`, `[2]` in the
answer of record (`app/stub.py`). Audit: `run.opened` and `model.call.opened` with the session
token, `model.call.closed` and `run.closed` with the assertion only, `call.refused` for refusals.
Envelopes are checked with `ifp_common.envelope.verify_envelope` (signer `query-api`, session,
run) and the wall scope of their build. The image holds `generated/policy/data.json` and, until
the compiler writes them, each agent's `instructions.md` as `generated/instructions/<agent>.md`.

## Settings

Environment variables only, read through `ifp_common.settings` in `app/config.py`.

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | The cell: `eu`, `us`, or `global` for a service that exists once. | `<cell>` |
| `IFP_REGION` | text | The region: `EU`, `US`, or `GLOBAL`. Must match `IFP_CELL`. | `<CELL>` |
| `IFP_SERVICE` | text | The identity of this container. This image accepts only `llm-gateway`. | `llm-gateway` |
| `IFP_KEYS_DIR` | text, optional | Folder of the key files. Default `/run/ifp/keys`. | `/run/ifp/keys` |
| `IFP_LOG_LEVEL` | text, optional | `debug`, `info`, `warning` or `error`. Default `info`. | `info` |
| `SESSION_URL` | text | Address of this cell's session-service. | `http://session-service-<cell>:8000` |
| `OPA_URL` | text | Address of this cell's policy engine (opa). | `http://opa-<cell>:8181` |
| `AUDIT_URL` | text | Address of this cell's audit-service. | `http://audit-service-<cell>:8000` |
| `LOCAL_ROUTE` | one of `llama`, `stub` | Which local model answers: the llama.cpp server, or the built-in stub model. | `${IFP_LOCAL_ROUTE:-llama}` |
| `LOCAL_LLM_URL` | text | Address of this cell's local model server. | `http://local-llm-<cell>:8000` |
| `LOCAL_PLAN_MODE` | one of `guided`, `model` | Plan mode of the local route. | `guided` |
| `HOSTED_PLAN_MODE` | one of `guided`, `model` | Plan mode of the hosted route. | `model` |
| `ANTHROPIC_API_KEY` | secret text, optional | Key of the hosted model. Empty or not set = the hosted route answers "not configured". Never has a default. | `${ANTHROPIC_API_KEY:-}` |
| `HOSTED_BASE_URL` | text | Address of the hosted model API. | `${IFP_HOSTED_BASE_URL:-https://api.anthropic.com}` |
| `HOSTED_MODEL` | text | Name of the hosted model. | `${IFP_HOSTED_MODEL:-claude-opus-5-5}` |
| `HOSTED_PROXY_URL` | text | Address of llm-egress, the only way towards the internet. | `http://llm-egress-<cell>:8000` |
| `CELL_SYNTHETIC_DEMO` | true or false | true if this cell uses the synthetic-demo allowance for model routing. | `false` in eu, `true` in us |

## Extra settings

Optional, with the contract's defaults: `MAX_STEPS_PER_RUN` (8), `MAX_ENVELOPES_PER_RUN` (16),
`LOCAL_FACTS_PER_ENVELOPE` (12), `RUN_KEEP_SECONDS` (900). The demo answers only with
`LOCAL_ROUTE=stub` (Compose: `IFP_LOCAL_ROUTE=stub`; the topology's default is `llama`).


## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/llm-gateway/Dockerfile -t ifp/llm-gateway .
docker build -f services/llm-gateway/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not built in the demo branch

- The `llama` backend: with `LOCAL_ROUTE=llama` a step fails with 503 `local_llm_unavailable`
  and `/readyz` shows `local_route` false.
- The hosted route (`anthropic`, the fake hosted server): it is never stated as available to
  `opa`; `hosted_configured` is always false.
- Plan mode `model` (tool requests, repair attempt) and history turns: 501 `not_implemented`.
- The local prompt budget (`transcript_too_large`), `release.loaded`, the instructions hash
  check against `release.json`, the close of runs whose session ended, the readiness checks
  `session_service`, `policy`, `audit`.
- Not tested: LLM test plan cases beyond the slice check (services/ask-service/compose.test.yaml)
  and the unit tests of `app/stub.py`.
