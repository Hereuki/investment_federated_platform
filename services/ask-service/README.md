# ask-service

The way in for people (`docs/contracts/api/ask-service.md`). It takes a question from the portal,
proposes the agent, obtains the session, opens the run at the LLM gateway, starts and watches the
agent, checks the evidence, files the answer with the audit service and only then releases it. It
stores ids and states only - never a question, an answer or a fact - and decides nothing about
access: session-service, opa, query-api, llm-gateway and audit-service do.

Image `ifp/ask-service`, container `ask-service-<cell>`, part of the default start (branch 21,
`feat/agents-ask-service`; it replaces the skeleton).

## What it does

| # | Path | What |
|---|---|---|
| 5.1 | `GET /v1/contexts` | the person's working contexts (session-service), with labels and walls (policy data), each agent's view (registry-api live builds) and model route (llm-gateway route preview); still listed, as `missing` / `none`, when the registry or the gateway cannot answer |
| 5.2 | `GET /v1/contexts/{context_id}/suggestions` | the `suggestion` entries of `questions/<agent>.json` that hold for the scope and the cell, `{CELL}` filled |
| 5.3 | `POST /v1/turns` | the twelve checks in the contract's order: credentials and shape; the context in the person's list; follow-up ownership, pinning and the previous turn ended; turns in progress; a named agent allowed; routing; the model route shown; cross-region; the session (`POST /v1/sessions`); `question.received` with the session token. Then the rows, the first three events, and the background work. 201 with the route |
| 5.4 | `GET /v1/turns/{turn_id}/events` | Server-Sent Events: `retry: 2000`, `id:` 1, 2, 3, ..., `: keep-alive` every 15 s, resume after `Last-Event-ID` or `?after=`; kept in memory while the turn runs and `EVENT_BUFFER_SECONDS` after `done`; afterwards (and after a restart) one `done` built from the row |
| 5.5 | `POST /v1/turns/{turn_id}/cancel` | the agent's run cancelled (courtesy), the run closed at the gateway, the session closed (`cancelled`), status `cancelled`; 409 `turn_finished` for a turn that ended (or is being filed) |
| 5.6 | `GET /v1/turns/{turn_id}` | for an answered turn: a fresh session (no run), `GET /v1/answers/{ref}?purpose=reopen`, every envelope's signature, `restriction_check` at query-api, ask-service's own `answer.reopened` (`shown`, `restricted_since`, `erased`), the session closed. Any other status: no session, no content |
| 5.7 | `POST /v1/turns/{turn_id}/feedback` | `feedback.recorded` (rating up/down, category, incident); `feedback_incident` log line for `should_not_see` |
| 5.8 | `GET /healthz`, `GET /readyz` | checks `db`, `keys`, `generated`, `identity`, `session_service`, `registry`, `query_api`, `llm_gateway`, `audit`; `local_model` for information only |
| 5.9 | `/v1/steward/...`, `/v1/oversight/...` | built in branch 31 (`app/passthrough.py`): after the portal's assertion and the person's token, passed on to oversight-service unchanged (method, raw path, query string, body, the person's token, `X-IFP-Request-Id`; a new assertion of ask-service); the answer unchanged; 503 `oversight_service_unavailable` when it cannot be reached within `RELAY_TIMEOUT_SECONDS` (a connection is tried again for 5 s; an answer is never asked again). Nothing is stored |

The life of a turn (contract section 6, `app/turns.py`): view (for a fixed time pair: resolve,
else refuse or ask `request_build` and follow the request at the registry), staleness, history for
follow-ups (rebuilt from the audit store under today's restrictions), run opened at the gateway,
agent started at `agent-<agent>-<scope>-<cell>` and its stream read as hints only (operation
names of the contract and two stage words are passed on, nothing else), the answer of record
from the gateway, every envelope checked (query-api's signature, this cell, this session, this
run; citations to checked facts only; failures dropped and counted), filed with
`POST /v1/answers`, the session closed (`answer_filed`), then released: `evidence`, `text`,
`citation`, `withheld`, `receipt`, `done`. Every other ending closes the run at the gateway and
the session (`turn_failed` or `cancelled`) and sends `error` and `done`. A model's refusal is
filed (`outcome: refused`) and gives a refusal with a receipt reference.

What it keeps: the turn and conversation index in database `ask` (`migrations/0001_ask.sql`, the
columns of `data-model.md` 5.4, advisory lock 7204; `ask_app` may change only the progress
columns); in memory the event buffers, the session tokens of running turns, and for the life of a
turn the person's token (to renew a session during a long build wait); Keycloak's keys, fetched
from session-service. At start, turns left `received`, `running` or `filing` by a restart become
`interrupted` (`run_interrupted`).

Builds on request (branch 27): a turn for a fixed time pair with no view and `build_if_missing`
true calls `request_build` at query-api with the turn's session token (202 `queued`; 429
`queue_cap_reached` and 503 `no_free_slot` end the turn `refused` at once, a 503 `no_free_slot`
is an answer and is not asked again), sends `status(build_requested)`, then reads the request at
the registry (`GET /v1/build-requests/{id}?wall_scope=<the context>`, as 5.7 asks of a caller
that acts for a session) every `BUILD_POLL_SECONDS`, with `status(build_progress)` at each
change (`queued`, `building`, `testing`, `live`), and answers from the new build once the
request is `done`; its `sources_left_out` go into `withheld` and the receipt. A request
`refused` ends the turn with its `refusal_code`, `failed` with `build_failed`, no answer within
`BUILD_WAIT_MAX_SECONDS` with `build_not_ready`. The full-stack check is
`checks/build_on_request_check.sh` (below).

Not built here (later branches; the code paths exist as the contract says, their cases are strict
xfail):

- cross-region questions (branch 34): the context's `cross_region` list is `[]`, so a turn with
  `cross_region` is refused (503 `xregion_broker_unavailable` while the broker does not answer,
  else 422 without the header, else 403 `not_entitled`).

## How it runs

Listens on port 8000. Started with `python -m ifp_common.serve app.main:app` (exit code 0 on
SIGTERM). Runs as user 10001 with a read-only root file system, 256 MiB. Start-up work before
the server listens: keys (own `assertion.key`, `question-hash.key`; the public set with the
session key of session-service and the envelope key of query-api), the generated files
(`contracts/`, `questions/<agent>.json` - never the test forms -, `policy/data.json`,
`release.json`), the migrations as `ask_owner`, the interrupted turns. `release.loaded` is written
in the background, retried until audit-service answers. A callee that is starting (connection
refused or 503) is asked again: 5 s inside a call of the portal, 30 s in a turn's background work;
a 4xx is final.

## Settings

Environment variables only (`app/config.py`). The topology sets these:

| Variable | Value in the topology |
|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | `<cell>`, `<CELL>`, `ask-service` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | `/run/ifp/keys`, `info` |
| `PLATFORM_DB_HOST`, `DB_NAME` | `platform-db-<cell>`, `ask` |
| `IFP_PW_ASK_OWNER`, `IFP_PW_ASK_APP` | demo secrets (tokens.md 7.1) |
| `KEYCLOAK_ISSUER`, `PLATFORM_AUDIENCE` | `http://localhost:8082/realms/ifp`, `ifp-platform-<cell>` |
| `SESSION_URL`, `REGISTRY_URL`, `QUERY_URL`, `LLM_GATEWAY_URL`, `AUDIT_URL`, `OVERSIGHT_URL`, `EMBEDDING_URL` | the cell's services |
| `AGENT_URL_TEMPLATE` | `http://agent-{agent}-{scope}-<cell>:8000` |
| `XREGION_URL` | `http://xregion-broker:8000` |

With the contract's defaults (section 3): `PLATFORM_DB_PORT` 5432, `RELAY_TIMEOUT_SECONDS` 150,
`KEYCLOAK_JWKS_CACHE_SECONDS` 600, `QUESTION_MAX_CHARS` 2000, `ROUTING_MIN_SIMILARITY` 0.60,
`HISTORY_MAX_TURNS` 5, `TURN_TIMEOUT_SECONDS` 540, `BUILD_POLL_SECONDS` 5,
`BUILD_WAIT_MAX_SECONDS` 1800, `EVENT_BUFFER_SECONDS` 600, `MAX_RUNNING_TURNS_PER_PERSON` 2.

## For the portal (branch 22)

Every call: `X-IFP-Assertion` (iss `portal`, aud `ask-service`, the upstream method and path),
`Authorization: Bearer <the person's token exchanged for ifp-platform-<cell>>` (azp
`ifp-portal-<cell>`), `X-IFP-Request-Id`. The bodies are those of the contract; the portal adds
only `title` and `events_url` (and its own wrappers).

- Event stream: relay byte for byte; reconnect with `Last-Event-ID` (or `?after=<seq>`); a turn's
  events stay 10 minutes after `done`; after that (or a restart of ask-service) the stream is one
  `done` event whose `seq` is one more than the number asked for. Closing the stream does not stop
  the turn. The answer text arrives only after `filing_answer`, together with `evidence`,
  `citation`, `withheld`, `receipt`, `done`.
- Codes before the stream: 401 `unauthenticated`, `keycloak_token_invalid`,
  `keycloak_wrong_audience`, `assertion_*`; 403 `caller_not_allowed`,
  `keycloak_client_not_allowed`, `not_entitled`, `policy_denied`; 404 `not_found` (not the owner,
  or no such turn); 409 `conversation_pinned`, `turn_in_progress`, `no_agent_for_context`,
  `model_route_not_shown`, `turn_finished`, `turn_not_answered`; 422 `validation_failed`; 429
  `too_many_turns`; 503 `audit_unavailable`, `identity_unavailable`,
  `session_service_unavailable`, `platform_db_unavailable`, `xregion_broker_unavailable`, or the
  session service's own 503 code. `error.message` is a fixed sentence per code.
- In the stream, `error.code` is one of the table of 5.4; `error.can_build` is true only for
  `no_build_for_time_pair`; `done.status` is the turn's final status.
- `GET /readyz` has `checks.local_model` (information only).

## Build and test

Run from the repository root. Only Docker is needed.

```
docker build -f services/ask-service/Dockerfile --target test --build-context ifp/python-base=docker-image://ifp/python-base .
sh services/ask-service/checks/l2.sh        # L2: own database, stand-in neighbours (throw-away project ifp-t21-ask)
sh services/ask-service/checks/l3.sh        # L3: the slim cell, every callee real (throw-away project ifp-t21)
COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/slice_check.sh   # the running platform
COMPOSE="docker compose -p ifp-main" sh services/ask-service/checks/build_on_request_check.sh   # branch 27
```

`checks/build_on_request_check.sh` (branch 27, cell EU, `IFP_LOCAL_ROUTE=stub`): rob.risk asks the
restated fund holding (risk-q2) for an earlier time pair: refused with "build one" offered, then
built and answered from the temporary build with the earlier figure (ARK-08); as ask-service,
two more pairs and a fourth (429, the per-person cap, QRY-22); the second of the two refused at
claim with `no_free_slot` while the first is live (BLD-19); every temporary build expired with
the builder's command (REG-08, case 32); the audit trail intact. It uses rob.risk's three
requests of the day: run it once per volume set and day.

The cases and the measured runs are in `TESTPLAN.md`.
