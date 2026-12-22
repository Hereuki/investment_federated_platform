# llm-gateway

**Skeleton: stub.** This folder holds the image `ifp/llm-gateway`. Today it only starts and reports
healthy. A later branch builds the real thing in this same folder.

## What it will do

- `llm-gateway-<cell>`: EP4, the only way to a language model. Owns the run transcript; accepts only the registered instructions, the recorded question, platform-built history and signed envelopes of this session; applies the model routing rule; audits every call. Has a built-in stub model.

Part of the default start. Source of these lines: `docs/contracts/topology.yaml`.

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on SIGTERM). Runs as user 10001 with a read-only root file system.

Key files: own (assertion.key, question-hash.key) and public. The stub does not read them yet.

## API

Not built yet: every path but the two health paths answers 501. The contract is `docs/contracts/api/llm-gateway.md`.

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

## What the stub does now

- It reads its settings. A missing or wrong setting stops the start with a plain message.
- `GET /healthz` answers 200 `{"status": "ok", "service": ..., "cell": ...}`.
- `GET /readyz` answers 200 `{"status": "ready", "checks": {}}`.
- Every other path answers 501 with the standard error body, code `not_implemented`.
- It returns the header `X-IFP-Request-Id` and writes JSON log lines.
- It needs no network and no key file to become healthy.

## Build and test

Run from the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/llm-gateway/Dockerfile -t ifp/llm-gateway .
docker build -f services/llm-gateway/Dockerfile --target test .
```

The second command runs the unit tests of `tests/` while it builds. The test cases are listed
in `TESTPLAN.md`.

## Not yet

The run protocol, the model routing rule, the local, hosted and stub routes, audit of every call.
