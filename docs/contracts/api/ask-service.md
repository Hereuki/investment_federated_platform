# ask-service

## 1. Purpose

`ask-service` is the way in for people: it takes a question from the portal, proposes the agent,
obtains the session, opens the run at the LLM gateway, starts and watches the agent, checks the
evidence, files the answer with the audit service and only then releases it. It stores ids and
status only - never a question, an answer or a fact - and it decides nothing about access: the
session service, the policy engine, the query API, the gateway and the audit service do.

Terms used here:

- **Turn**: one question and its answer. **Conversation**: a series of turns pinned to one
  working context, one agent and one time pair.
- **Owner**: the person (Keycloak `sub`) who asked. Only the owner can read a turn.
- **View**: the live build an agent answers from, for one working context and one time pair.
- **Receipt**: what proves where an answer sits in the audit trail; its reference is the id of
  the turn's `answer.filed` audit event.
- **Model route**: which language model a question goes to (`local` or `hosted`).

## 2. Runs as

| Item | Value (from `topology.yaml`) |
|---|---|
| Container | `ask-service-<cell>` |
| Image | `ifp/ask-service` (`services/ask-service/`); holds the generated contracts with their OpenAPI documents, the routing forms `questions/<agent>.json` (they hold no expected values; `generated-layout.md`, 4.5), `policy/data.json`, `release.json` |
| Networks | `<cell>-front`, `<cell>-control`, `<cell>-platform-db`, `<cell>-embed`, `<cell>-xr`, the eight agent networks |
| Keys | own private folder (`assertion.key`, `question-hash.key`) and the public folder |
| Memory limit | 256 MiB |
| Depends on | `keys-init-<cell>` completed, `platform-db-<cell>` healthy |

Who may call it: `portal` only, with a service assertion and the signed-in person's exchanged
Keycloak token (`api/portal.md`, section 9).

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | `IFP_SERVICE` = `ask-service` |
| `PLATFORM_DB_HOST`, `PLATFORM_DB_PORT`, `DB_NAME` | string | `platform-db-<cell>`, `5432`, `ask` | its database |
| `IFP_PW_ASK_OWNER`, `IFP_PW_ASK_APP` | string | demo defaults | roles `ask_owner` (migrations) and `ask_app` |
| `KEYCLOAK_ISSUER` | string | `http://localhost:8082/realms/ifp` | expected `iss` |
| `PLATFORM_AUDIENCE` | string | `ifp-platform-<cell>` | expected `aud` |
| `SESSION_URL`, `REGISTRY_URL`, `QUERY_URL`, `LLM_GATEWAY_URL`, `AUDIT_URL`, `OVERSIGHT_URL`, `EMBEDDING_URL` | string | the cell's services | callees |
| `AGENT_URL_TEMPLATE` | string | `http://agent-{agent}-{scope}-<cell>:8000` | `{scope}` = the wall scope's slug |
| `XREGION_URL` | string | `http://xregion-broker:8000` | the cross-region broker, part of the default start. Cross-region questions are offered while its `/healthz` answers (asked at most once a minute) |
| `RELAY_TIMEOUT_SECONDS` | integer | `150` | time limit of a call passed on to `oversight-service` (5.9). Longer than its slowest work: a decision that executes within the approval token's 120 seconds |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | integer | `600` | how long Keycloak's keys are kept |
| `QUESTION_MAX_CHARS` | integer | `2000` | longest question |
| `ROUTING_MIN_SIMILARITY` | decimal string | `0.60` | below this, automatic routing uses the role's default agent |
| `HISTORY_MAX_TURNS` | integer | `5` | earlier turns given to the gateway on a follow-up |
| `TURN_TIMEOUT_SECONDS` | integer | `540` | longest agent run |
| `BUILD_POLL_SECONDS` | integer | `5` | how often a requested build is looked at |
| `BUILD_WAIT_MAX_SECONDS` | integer | `1800` | longest wait for a requested build |
| `EVENT_BUFFER_SECONDS` | integer | `600` | how long a finished turn's events stay in memory |
| `MAX_RUNNING_TURNS_PER_PERSON` | integer | `2` | turns in progress per person |

## 4. Credentials and what is checked in them

Every path except health needs both credentials on every call, including the event stream,
cancel, a follow-up and reading a stored turn.

| Credential | Checks |
|---|---|
| Service assertion | checks 1-8 of `tokens.md`, 1.2; the allow-list is `portal` |
| Keycloak token | every check of `tokens.md`, 2.5: signature, `iss` = `KEYCLOAK_ISSUER`, `exp`, `aud` contains `PLATFORM_AUDIENCE`, `azp` = `ifp-portal-<cell>`. A system token is refused: 403 `keycloak_client_not_allowed` |
| Ownership | for every path that names a turn: its `owner_sub` equals the token's `sub`. Otherwise 404 `not_found`, the same answer as for an id that does not exist |
| `X-IFP-Remote-Authorization` | only on `POST /v1/turns` with `cross_region` set: the person's token for the other cell. Not read here; handed to `xregion-broker` once and dropped. Never given to an agent, never stored or logged |

`ask-service` has no network to Keycloak. It fetches Keycloak's public keys from
`session-service` (`GET /v1/keycloak/jwks`), keeps them for `KEYCLOAK_JWKS_CACHE_SECONDS`, and
fetches again on an unknown key id. No keys and no way to get them: 503 `identity_unavailable`.

`ask-service` reads the token to know who is asking. It does not decide what that person may
do: it passes the token to `session-service`, which issues or refuses the session. Session tokens
are held in memory for the life of a turn and are never sent to the portal.

## 5. API

Shared error codes (`README.md`, 4.4) apply to every path. The bodies below are what the portal
receives; the portal adds a few fields of its own before the browser sees them (`api/portal.md`,
section 7, names them).

| # | Method and path | What |
|---|---|---|
| 5.1 | `GET /v1/contexts` | working contexts, agents, views and model routes |
| 5.2 | `GET /v1/contexts/{context_id}/suggestions` | suggested questions |
| 5.3 | `POST /v1/turns` | ask a question |
| 5.4 | `GET /v1/turns/{turn_id}/events` | event stream of a turn |
| 5.5 | `POST /v1/turns/{turn_id}/cancel` | stop a turn |
| 5.6 | `GET /v1/turns/{turn_id}` | read a turn with its content, after a fresh check |
| 5.7 | `POST /v1/turns/{turn_id}/feedback` | rate an answer |
| 5.8 | `GET /healthz`, `GET /readyz` | health |
| 5.9 | any method on `/v1/steward/...` and `/v1/oversight/...` | passed on to `oversight-service` |

### 5.1 `GET /v1/contexts`

What the Ask screen needs before a question is typed: where the person may work, which agents
they may use there, whether a view exists, and which model would receive a question (so that the
model route is shown before the question is sent).

How it is made:

| Part | Source |
|---|---|
| the person's contexts and agents | `session-service`, `GET /v1/contexts`, with the person's token |
| `label`, `region`, wall `kind` and `label` | `policy/data.json` (`wall_scopes`, `walls`) |
| `view` | `registry-api`, `GET /v1/live-builds?wall_scope=<context_id>` (`api/registry-api.md`, 5.1): one item per projection that is live |
| `model_route` | `llm-gateway`, `POST /v1/route-preview` with the scope and the live build's stamps (`api/llm-gateway.md`, 6.1) |
| `display_name`, `description`, `max_age_hours` | the agent's compiled contract in the image, `generated/contracts/<contract>.json`: `display_name`, `description`, `guarantees.max_build_age_hours` (`generated-layout.md`, 7.10) |

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `items[].context_id` | string | the wall scope id |
| `items[].label`, `items[].region` | string | |
| `items[].barrier` | string | `none` (no wall), `mandate` or `restricted_list` (the `kind` of the scope's walls) |
| `items[].walls` | array | `{ "id", "kind", "label" }` for each wall of the scope |
| `items[].agents` | array | the agents `session-service` lists for this context, in its order |
| `items[].agents[].agent`, `display_name`, `description` | string | |
| `items[].agents[].default` | boolean | true for the first agent |
| `items[].agents[].view` | object | `state`: `live` or `missing`; `built_at`: the live build's `published_at` (the moment its publish tests passed; the same value as `built_at` in envelopes and receipts), or null; `max_age_hours`: integer, the contract's `guarantees.max_build_age_hours` |
| `items[].agents[].model_route` | object | `route`: `local`, `hosted` or `none` (none permitted: a question would be refused); `engine`: `llama`, `stub`, `hosted_api` or null (the gateway's `backend`, with `anthropic` shown as `hosted_api`); `rule`: the routing rule's id; `hosted_configured`: boolean |
| `items[].automatic_model_routes` | array of strings | the distinct `route` values over `agents`, without `none` |
| `items[].cross_region` | array | `other_cell_contexts` of `session-service`: `{ "cell", "context_id", "label" }` (the person's contexts in the other cell that this context may be combined with); `[]` when there is none, when the agent's contract has no aggregate operation, and while the broker does not answer |
| `next_cursor` | null | |

```json
{
  "items": [
    {
      "context_id": "eu-m001",
      "label": "Mandate M-EU-001 (EU)",
      "region": "EU",
      "barrier": "mandate",
      "walls": [ { "id": "M-EU-001", "kind": "mandate", "label": "Mandate M-EU-001" } ],
      "agents": [
        { "agent": "risk", "display_name": "Risk agent",
          "description": "Holdings, factor exposures, benchmarks and macro links of a mandate.",
          "default": true,
          "view": { "state": "live", "built_at": "2026-12-21T08:40:58Z", "max_age_hours": 168 },
          "model_route": { "route": "local", "engine": "llama", "rule": "walled-or-resident",
                           "hosted_configured": false } }
      ],
      "automatic_model_routes": ["local"],
      "cross_region": []
    }
  ],
  "next_cursor": null
}
```

A person with no context gets `{ "items": [], "next_cursor": null }`. If the registry or the
gateway cannot be reached, the list is still returned, with `view.state = "missing"` and
`model_route.route = "none"` for the affected agents. No audit event.

### 5.2 `GET /v1/contexts/{context_id}/suggestions`

The suggested questions of the agents the person may use in that context: the entries of
`questions/<agent>.json` with use `suggestion` that hold for this scope and this cell: the
scope's slug is in the entry's `scopes` and the cell is in its `cells`
(`generated-layout.md`, 4.5). An entry of the other cell is skipped. `{cell}` and `{CELL}` in
the question are filled. The `id` is the entry's id, the same in both cells. The file is the
routing form: it holds the question, the operation and the parameters, and no expected value,
so this service cannot store, log or send one.

```json
{ "items": [ { "id": "risk-q1", "agent": "risk",
               "question": "What are the largest factor exposures of mandate M-EU-001?" } ],
  "next_cursor": null }
```

Errors: 403 `not_entitled` (the context is not in the person's list of 5.1); 404 `not_found`
(no such wall scope in this cell).

### 5.3 `POST /v1/turns` - ask a question

| Field | Type | Required | Meaning |
|---|---|---|---|
| `question` | string | yes | 1 to `QUESTION_MAX_CHARS` characters after trimming |
| `context_id` | string | yes | a request, not a fact: `session-service` decides |
| `conversation_id` | string or null | yes | null = start a conversation; an id = a follow-up |
| `agent` | string | yes | `automatic`, or an agent id |
| `time` | object | yes | `{ "mode": "latest" }` or `{ "mode": "fixed", "as_of": "<date>", "known_at": "<timestamp>" }` |
| `shown_model_routes` | array of strings | yes | the model routes the screen showed before sending: `local`, `hosted` or both |
| `build_if_missing` | boolean | yes | true: if no view exists for a fixed time pair, ask for one, wait, then answer |
| `cross_region` | object or null | yes | null, or `{ "cell": "us", "context_id": "us-m001" }` |

```json
{
  "question": "What are the largest factor exposures of mandate M-EU-001?",
  "context_id": "eu-m001",
  "conversation_id": null,
  "agent": "automatic",
  "time": { "mode": "latest" },
  "shown_model_routes": ["local"],
  "build_if_missing": false,
  "cross_region": null
}
```

Checked before the call returns, in this order:

| # | Check | On failure |
|---|---|---|
| 1 | credentials (section 4) and shape | 401, 403, 422 `validation_failed` |
| 2 | the context is in the person's list (`session-service`, `GET /v1/contexts`) | 403 `not_entitled` |
| 3 | follow-up: the conversation is the caller's | 404 `not_found` |
| 4 | follow-up: `context_id` and `time` equal the conversation's; `agent` is `automatic` or the conversation's agent | 409 `conversation_pinned` |
| 5 | follow-up: the conversation's last turn has ended | 409 `turn_in_progress` |
| 6 | the person has fewer than `MAX_RUNNING_TURNS_PER_PERSON` turns in progress | 429 `too_many_turns` |
| 7 | a named agent is one of the context's agents for this person | 403 `policy_denied` |
| 8 | routing (below) finds an agent | 409 `no_agent_for_context` |
| 9 | the model route of the chosen agent (`POST /v1/route-preview`) is `none`, or is in `shown_model_routes` | 409 `model_route_not_shown`; nothing is recorded and nothing is sent to any model |
| 10 | `cross_region` set: the broker answers; the header `X-IFP-Remote-Authorization` is present; the pair is in the context's `cross_region` list; `time.mode` is `latest` | 503 `xregion_broker_unavailable`; 422 `validation_failed`; 403 `not_entitled`; 422 `validation_failed` |
| 11 | **access**: a session is opened at `session-service` (`POST /v1/sessions`, `api/session-service.md`, 5.3) with the person's Keycloak token, the context, the agent, the time pair, a new run id, the conversation and turn ids, and the keyed hash of the question | 403 `not_entitled` or `policy_denied` (the session service's code); 503 with the session service's code, or `session_service_unavailable` |
| 12 | the question is recorded: event `question.received`, sent with the assertion and the session token, with the text as an encrypted payload | 503 `audit_unavailable`; the session is closed (`turn_failed`), no row is written and nothing is started |

**Routing** (step 8). A follow-up uses the conversation's agent. A named agent is used as given
(`routed = "chosen"`). `automatic`: the candidates are the context's agents whose view is `live`
(for a fixed time pair: all of the context's agents). No candidate: `no_agent_for_context`. One
candidate: that one (`reason_code = "rule"`). Several: the question is embedded
(`embedding-<cell>`) and compared with each candidate's test questions marked `routing` (only
the entries of this scope and this cell, as in 5.2); the
best agent wins if its similarity is at least `ROUTING_MIN_SIMILARITY` (`similarity`); otherwise,
or when `embedding` cannot be reached, the first candidate (`role_default`). No language model is
called.

Then the rows are written (`ask.conversation` for a new conversation; `ask.turn` with status
`running`, the agent, `routed`, `route_reason_code` and `question_ref`), the work of section 6
starts in the background, and the call returns. The audit service wants a session token on
`question.received`; that is why access is decided inside this call.

Response 201:

| Field | Type | Meaning |
|---|---|---|
| `turn_id`, `conversation_id` | string | |
| `seq` | integer | the turn's number in the conversation |
| `status` | string | `running` |
| `context` | object | `context_id`, `label`, `region` |
| `route.agent`, `route.display_name` | string | the agent that answers |
| `route.routed` | string | `automatic` or `chosen` |
| `route.reason_code` | string | `role_default`, `similarity`, `rule`, or `chosen` |
| `route.alternatives` | array | `{ "agent", "display_name" }`: the other agents the person could name here |
| `route.model_route` | object | as in 5.1 |
| `time` | object | as asked |

```json
{
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "seq": 1,
  "status": "running",
  "context": { "context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU" },
  "route": { "agent": "risk", "display_name": "Risk agent", "routed": "automatic",
             "reason_code": "rule", "alternatives": [],
             "model_route": { "route": "local", "engine": "llama", "rule": "walled-or-resident",
                              "hosted_configured": false } },
  "time": { "mode": "latest" }
}
```

A refusal decided after this point (no view, no model, a failed run) arrives as an `error`
event in the stream and as the turn's status. It is never an empty answer.

### 5.4 `GET /v1/turns/{turn_id}/events` - the event stream

Server-Sent Events (`README.md`, 4.1). The portal relays the stream byte for byte, so this
section and `api/portal.md`, section 8, describe the same bytes.

| Topic | Rule |
|---|---|
| Before the stream starts | ordinary JSON errors: 401, 404 `not_found` (not the owner, or no such turn), 403 |
| First line | `retry: 2000` |
| An event | `id: <seq>`, `event: <kind>`, `data: <one JSON object on one line>`, an empty line |
| `seq` | 1, 2, 3, ... per turn. The same number is in `data.seq` |
| Every `data` object | has `turn_id` (string), `seq` (integer), `at` (timestamp) |
| Keep-alive | a comment line `: keep-alive` every 15 seconds |
| Resuming | the stream starts after the number in the request header `Last-Event-ID`, else after the query parameter `after`, else from the start |
| Buffer | a turn's events are kept in memory while it runs and for `EVENT_BUFFER_SECONDS` after `done` |
| A finished turn whose events are gone (also after a restart) | the stream holds one event, `done`, built from the turn's row, and ends. Its `seq` is one more than the number the stream was asked to start after (1 without one), so the numbers a client sees only go up. The content is read with 5.6 |
| End | the stream is closed after `done`. Closing the stream does not stop the turn |

Event kinds:

| Kind | When | Further fields of `data` |
|---|---|---|
| `status` | while the run goes on | `code` (table below), `detail` (object or null; content-free) |
| `route` | once, early | the `route` object of 5.3 |
| `evidence` | after the answer is filed, one per envelope | `verified` (boolean), `envelope` (the envelope's `body`, `tokens.md`, 4.3) |
| `text` | after the answer is filed, once | `text`: the answer of record, with markers `[1]`, `[2]`, ... |
| `citation` | after `text`, one per marker | `marker` (integer), `fact_id` (string or null), `verified` (boolean) |
| `withheld` | once | `items_outside_view` (integer), `standing_restriction_notice` (boolean), `sources_left_out` (array of data product ids: the `sources_left_out` of the turn's build, from the registry's resolve answer of step 3; `[]` for a `latest` view) |
| `receipt` | once | the `receipt` object of 5.6 |
| `error` | on a refusal or a failure | `code`, `message`, `audit_ref` (string or null), `fatal` (boolean, true), `can_build` (boolean: true only for `no_build_for_time_pair`) |
| `done` | last, exactly once | `status` (the turn's final status), `receipt_ref` (string or null), `evidence_state` (`verified`, `incomplete` or null) |

`status` codes:

| `code` | `detail` | Sent when |
|---|---|---|
| `checking_access` | null | first event of every stream |
| `access_confirmed` | `{ "context_id", "label" }` | after `route`: the session was granted in `POST /v1/turns` |
| `build_requested` | `{ "request_id" }` | a view for an earlier date was asked for |
| `build_progress` | `{ "state" }`: `queued`, `building`, `testing` or `live` | each time the state changes. From the registry's request: `queued`; `claimed` = `building`, or `testing` when its `build_status` is `testing`; `done` = `live` |
| `reading_view` | `{ "built_at" }` | the view exists and the agent run starts |
| `calling_operation` | `{ "operation", "summary" }` | the agent finished calling an operation of its contract; `summary` is the operation's `summary` in `generated/contracts/<contract>.json` (the same line as in the OpenAPI document) |
| `writing_answer` | `{ "route" }` | the gateway called the language model |
| `filing_answer` | null | the evidence is checked and the answer is filed |

The answer is not streamed word by word: `evidence`, `text`, `citation`, `withheld` and
`receipt` are sent together, after the answer is filed. `message` in an `error` event is a fixed
sentence per code from a table in the code; it never holds text from a person, a model or data.

Order for an answered turn: `status(checking_access)`, `route`, `status(access_confirmed)`,
`status(reading_view)`, `status(calling_operation)` (zero or more), `status(writing_answer)`,
`status(filing_answer)`, `evidence` (zero or more), `text`, `citation` (zero or more),
`withheld`, `receipt`, `done`. A refused turn: some `status`, then `error`, then `done`.

```
retry: 2000

id: 1
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":1,"at":"2026-12-21T09:14:40Z","code":"checking_access","detail":null}

id: 2
event: route
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":2,"at":"2026-12-21T09:14:40Z","agent":"risk","display_name":"Risk agent","routed":"automatic","reason_code":"rule","alternatives":[],"model_route":{"route":"local","engine":"llama","rule":"walled-or-resident","hosted_configured":false}}

id: 3
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":3,"at":"2026-12-21T09:14:41Z","code":"access_confirmed","detail":{"context_id":"eu-m001","label":"Mandate M-EU-001 (EU)"}}

id: 4
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":4,"at":"2026-12-21T09:14:41Z","code":"reading_view","detail":{"built_at":"2026-12-21T08:40:58Z"}}

id: 5
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":5,"at":"2026-12-21T09:14:42Z","code":"calling_operation","detail":{"operation":"portfolio_factor_exposures","summary":"Factor exposures of one portfolio."}}

id: 6
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":6,"at":"2026-12-21T09:14:44Z","code":"writing_answer","detail":{"route":"local"}}

id: 7
event: status
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":7,"at":"2026-12-21T09:15:29Z","code":"filing_answer","detail":null}

id: 8
event: evidence
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":8,"at":"2026-12-21T09:15:31Z","verified":true,"envelope":{"envelope_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e","kind":"graph","facts":[]}}

id: 9
event: text
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":9,"at":"2026-12-21T09:15:31Z","text":"The largest factor exposure of the M-EU-001 portfolio is Value at 0.42 [1]."}

id: 10
event: citation
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":10,"at":"2026-12-21T09:15:31Z","marker":1,"fact_id":"env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1","verified":true}

id: 11
event: withheld
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":11,"at":"2026-12-21T09:15:31Z","items_outside_view":117,"standing_restriction_notice":false,"sources_left_out":[]}

id: 12
event: receipt
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":12,"at":"2026-12-21T09:15:31Z","audit_ref":"evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6","evidence_state":"verified","dropped_items":0,"model":{"route":"local","engine":"llama","name":"Qwen3-4B-Q4_K_M","ran_in":"EU cell","plan_mode":"guided"},"operations":[{"contract":"risk","name":"portfolio_factor_exposures","template_version":"1.0.0","surface":"rest","audit_ref":"evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b"}],"builds":[{"build_id":"b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e","built_at":"2026-12-21T08:40:58Z","age_seconds":2073,"max_age_seconds":604800}],"versions":{"contract":"1.0.0","ontology":"1.0.0","mapping":"sha256:aa11...","policy":"sha256:bb22...","release":"sha256:cc33..."},"cross_region":null}

id: 13
event: done
data: {"turn_id":"trn_f0e1d2c3b4a5968778695a4b3c2d1e0f","seq":13,"at":"2026-12-21T09:15:31Z","status":"answered","receipt_ref":"evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6","evidence_state":"verified"}

```

(The `evidence` example is shortened: the event carries the whole envelope body.)

Codes that can arrive in `error`, and the status the turn ends with:

| Code | Final status |
|---|---|
| `not_entitled`, `policy_denied` (a session renewed during a build wait was not granted) | `refused` |
| `no_build_for_time_pair`, `build_too_stale`, `build_unavailable` | `refused` |
| `build_failed`, `build_not_ready`, and the registry's refusal codes of a requested build (`queue_cap_reached`, `no_free_slot`, `row_cap_exceeded`, `time_pair_not_allowed`) | `refused` |
| `no_model_permitted`, `model_route_not_shown` | `refused` |
| the code of an operation the query API refused, when the run got no evidence at all (for example `live_needs_latest`, `live_db_unavailable`) | `refused` |
| the cross-region codes of `api/xregion-broker.md`, 6.1 | `refused` |
| `policy_unavailable`, `audit_unavailable`, `session_state_unavailable`, `<callee>_unavailable` | `failed` |
| `model_refused` (the model declined to answer; the refusal is filed, so `error.audit_ref` and `refusal.audit_ref` are a receipt reference) | `refused` |
| `no_approved_query` (branch 39: the answer of record is `refused` with `refusal.code = "no_approved_query"`; filed like `model_refused`, with that reason code; `error.message` is "This agent has no approved query for this kind of question, so nothing was looked up. It can answer: " and the agent's `description`, then a full stop) | `refused` |
| `run_failed` (the agent or the run broke, or ran longer than `TURN_TIMEOUT_SECONDS`), `transcript_too_large` (this question's own evidence is more than the model on this route can read at once) | `failed` |
| `answer_not_recorded` | `not_recorded` |
| `run_interrupted` (`ask-service` restarted during the run) | `interrupted` |
| `cancelled` | `cancelled` |

### 5.5 `POST /v1/turns/{turn_id}/cancel`

No body. For a turn in progress: the agent's run is cancelled, the run is closed at the gateway,
the session is closed with reason `cancelled`, the status becomes `cancelled`, the stream gets
`error` (`cancelled`) and `done`. Response 200:
`{ "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f", "status": "cancelled" }`. A turn that
already ended: 409 `turn_finished`. Nothing is filed for a cancelled turn; the question stays
recorded.

### 5.6 `GET /v1/turns/{turn_id}` - read a turn

Returns a turn with its content. The content is never kept by `ask-service` or the portal: on
every call it is fetched from the audit store after a fresh platform check. What happens for a
turn whose status is `answered`:

1. Ownership (404 `not_found`).
2. A fresh session for the conversation's context, agent and time pair is asked from
   `session-service`, with the person's token and no run: it carries no question, so
   `conversation_id`, `turn_id`, `run_id` and `question_hash` are all null (`api/session-service.md`,
   5.3: the four are given together or not at all). If
   the person no longer holds the context: 403 `not_entitled` - the content does not open.
3. `GET /v1/answers/{answer_ref}?purpose=reopen` at `audit-service` with that session token
   (`api/audit-service.md`, 5.4). The audit service itself checks owner and wall scope and
   writes `answer.reopened` (stage `released`). Its 410 `payload_erased` gives
   `content_state = "erased"`.
4. Every envelope's signature is checked; `query-api` is asked which facts are restricted today
   (`POST /v1/_platform/restriction_check`, `api/query-api.md`, 5.5). If a cited fact is among
   them: `content_state = "restricted_since"`.
5. `ask-service` writes its own `answer.reopened` event with the session token: `fields`
   `answer_ref` and `state` = the `content_state` the person gets (`shown`, `restricted_since`
   or `erased`). If it cannot be written: 503 `audit_unavailable`, nothing is returned.
6. The session is closed (reason `answer_filed`).

The receipt is rebuilt from the audit service's answer: its `receipt`, its `fields` (section 6,
step 10) and the stored envelopes.

For any other status no session is opened and no content is returned.

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `turn_id`, `conversation_id`, `seq` | | |
| `status` | string | `received`, `running`, `filing`, `answered`, `refused`, `failed`, `cancelled`, `interrupted`, `not_recorded` (`data-model.md`, 5.4) |
| `content_state` | string | `pending` (not finished); `shown`; `restricted_since` (a cited fact has been restricted since: only the question is returned); `erased` (the stored text can no longer be read); `none` (the turn has no answer) |
| `context` | object | `context_id`, `label`, `region` |
| `route` | object | as in 5.3. After the turn has ended, `alternatives` is `[]`, and `model_route` is rebuilt from the stored route: `rule` and `hosted_configured` are null |
| `time` | object | the conversation's time pair |
| `question` | string or null | from the audit store; null unless `content_state` is `shown` or `restricted_since` |
| `answer` | object or null | `text`; `citations`: one `{ "marker", "fact_id", "verified" }` per marker in the text (`fact_id` null and `verified` false for a marker without a filed citation). Null unless `shown` |
| `evidence` | array | `{ "verified": true, "envelope": <body> }` per stored envelope. Empty unless `shown` |
| `withheld` | object or null | `items_outside_view` (the largest standing count of the envelopes' views), `standing_restriction_notice` (today's value from the restriction check), `sources_left_out` (taken at step 3 and filed with the answer in `fields.sources_left_out` at step 10, because `ask.turn` holds ids and states only; array of data product ids) |
| `receipt` | object or null | below. Null unless the turn is `answered` |
| `refusal` | object or null | `code`, `message`, `audit_ref` (null on a later read) when the status is `refused`, `failed`, `not_recorded`, `interrupted` or `cancelled` |
| `created_at`, `finished_at` | string or null | |

`receipt`:

| Field | Type | Meaning |
|---|---|---|
| `audit_ref` | string | the id of the `answer.filed` event (`ask.turn.answer_ref`) |
| `evidence_state` | string | `verified` or `incomplete` |
| `dropped_items` | integer | envelopes and citations that failed the check and were dropped |
| `model` | object | `route` (`local`, `hosted`); `engine` (`llama`, `stub`, `hosted_api`); `name` (the model that answered); `ran_in` (`"<REGION> cell"` for a model inside the cell, `"hosted API"` otherwise); `plan_mode` (`model` or `guided`) |
| `operations` | array | per envelope: `contract`, `name`, `template_version`, `surface`, `audit_ref` (the envelope's `operation` and `audit_ref`) |
| `builds` | array | per distinct build of the envelopes: `build_id`, `built_at`, `age_seconds` (at filing), `max_age_seconds` (from the contract) |
| `versions` | object | the envelopes' `versions`: `contract`, `ontology`, `mapping`, `policy`, `release` |
| `cross_region` | object or null | `{ "cell", "context_id", "remote_session_id", "remote_audit_ref" }` for a cross-region turn |

```json
{
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "seq": 1,
  "status": "answered",
  "content_state": "shown",
  "context": { "context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU" },
  "route": { "agent": "risk", "display_name": "Risk agent", "routed": "automatic",
             "reason_code": "rule", "alternatives": [],
             "model_route": { "route": "local", "engine": "llama", "rule": null,
                              "hosted_configured": null } },
  "time": { "mode": "latest" },
  "question": "What are the largest factor exposures of mandate M-EU-001?",
  "answer": {
    "text": "The largest factor exposure of the M-EU-001 portfolio is Value at 0.42 [1].",
    "citations": [ { "marker": 1, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1", "verified": true } ]
  },
  "evidence": [ { "verified": true,
                  "envelope": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e", "kind": "graph", "facts": [] } } ],
  "withheld": { "items_outside_view": 117, "standing_restriction_notice": false, "sources_left_out": [] },
  "receipt": {
    "audit_ref": "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6",
    "evidence_state": "verified",
    "dropped_items": 0,
    "model": { "route": "local", "engine": "llama", "name": "Qwen3-4B-Q4_K_M", "ran_in": "EU cell", "plan_mode": "guided" },
    "operations": [ { "contract": "risk", "name": "portfolio_factor_exposures", "template_version": "1.0.0",
                      "surface": "rest", "audit_ref": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b" } ],
    "builds": [ { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "built_at": "2026-12-21T08:40:58Z",
                  "age_seconds": 2073, "max_age_seconds": 604800 } ],
    "versions": { "contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:aa11...",
                  "policy": "sha256:bb22...", "release": "sha256:cc33..." },
    "cross_region": null
  },
  "refusal": null,
  "created_at": "2026-12-21T09:14:40Z",
  "finished_at": "2026-12-21T09:15:31Z"
}
```

(`evidence[].envelope` is shown shortened.) With `restricted_since` the response never says
which fact was restricted. On a later read the receipt is rebuilt from what the audit service
returns: the stored envelopes and the `fields` given at filing.

Errors: 404 `not_found` (unknown, or another person's: the two look the same); 403
`not_entitled`; 503 `audit_unavailable` (stored answers cannot be read); 503
`query_api_unavailable` (a stored answer is never shown without the restriction check).

### 5.7 `POST /v1/turns/{turn_id}/feedback`

| Field | Type | Required | Meaning |
|---|---|---|---|
| `rating` | integer | yes | `1` or `-1` |
| `category` | string | yes | `helpful` with `1`; `wrong`, `stale`, `missing_source` or `should_not_see` with `-1` |

No free text. Example: `{ "rating": -1, "category": "stale" }`. Response 200:

```json
{ "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f", "rating": -1, "category": "stale",
  "created_at": "2026-12-21T09:20:05Z" }
```

Audit: `feedback.recorded` with `fields` `answer_ref`, `rating` (`up` for `1`, `down` for
`-1`), `category`, and `incident` (true for `should_not_see`, else false). An incident also
writes a log line with event `feedback_incident`, level `warning`, and the turn id.
Errors: 404 `not_found`; 409 `turn_not_answered`; 422 `validation_failed` (any other pair of
values, or an extra field); 503 `audit_unavailable`.

### 5.8 Health

`/readyz` checks: `db`, `keys`, `generated`, `identity` (Keycloak keys cached or fetchable from
`session-service`), `session_service`, `registry`, `query_api`, `llm_gateway`, `audit`. The
agents, `embedding`, `oversight-service` and `xregion-broker` are not readiness checks.

One more entry is reported for information and never changes `status`: `local_model`. It is true
when the last `GET /readyz` of the gateway (asked at most every 15 seconds) shows
`local_route` true, false when it shows false or the gateway gave no answer. The portal passes it
on and `welcome` prints it.

### 5.9 Steward and oversight requests

Every request whose path starts with `/v1/steward/` or `/v1/oversight/` is passed on to
`oversight-service`: same method (`GET`, `POST`, `DELETE`), path, query string and body, the
person's Keycloak token in `Authorization`, `X-IFP-Request-Id` unchanged, and a new assertion
signed by `ask-service` (`aud` `oversight-service`). The answer (status, body) is returned
unchanged. `ask-service` checks the portal's assertion and the Keycloak token first (section 4)
and decides nothing else; the paths are defined in `api/oversight-service.md`.
`oversight-service` not reachable, or no answer within `RELAY_TIMEOUT_SECONDS` (150):
503 `oversight_service_unavailable`. The limit is long on purpose: a console query may run 20
seconds and a decision that executes a restriction or an erasure up to 120 seconds; a person
must not be told "unavailable" while the work is still being done.

## 6. The life of a turn

The background work after `POST /v1/turns` returned. The turn already has its session. A step
that fails ends the turn with the status shown, an `error` event with the code, and `done`.

| # | Step | On failure |
|---|---|---|
| 1 | **Stream opened.** Events `status(checking_access)`, `route` and `status(access_confirmed)` are put in the stream at once. Before any later step, a session with less than 60 seconds left is closed (`turn_failed`) and a new one is opened with the same conversation and turn ids, question hash and a new run id | `refused` or `failed` with the session service's code |
| 2 | **View for an earlier date** (fixed time pair only). `POST /v1/builds/resolve` at `registry-api` (`api/registry-api.md`, 5.2) with the agent's projection, the context as `wall_scope` and the time pair. 404 `no_live_build` and `build_if_missing` false: refusal. 404 and true: the platform operation `request_build` is called with the session token (`POST /v1/<contract>/request_build`, `api/query-api.md`, 6.4), event `status(build_requested)`; then `GET /v1/build-requests/{request_id}` at the registry (5.7) every `BUILD_POLL_SECONDS`, with `status(build_progress)` at each change, until the request is `done` | `refused`: `no_build_for_time_pair` (`can_build` true); `queue_cap_reached` or `no_free_slot` (answered to `request_build`); the request's `refusal_code` (request `refused`); `build_failed` (request `failed`); `build_not_ready` after `BUILD_WAIT_MAX_SECONDS` |
| 3 | **View.** `POST /v1/builds/resolve` again: the build's stamps (`build_id`, `published_at`, `live_at`, `synthetic`, `resident`, `items_outside_view`, `sources_left_out`) and the standing restriction notice. For `latest`, a build whose `published_at` is older than the contract's `guarantees.max_build_age_hours` is too stale (the query API applies the same rule). Event `status(reading_view)` with `built_at` = `published_at` | `refused` with `build_unavailable` (404, latest), `no_build_for_time_pair` (404, fixed), `build_too_stale`; `failed` with `registry_api_unavailable` |
| 4 | **Cross-region leg** (`cross_region` set). `POST /v1/legs` at `xregion-broker` with the token of `X-IFP-Remote-Authorization` as `Authorization`, and `{ "home_cell", "remote_cell", "remote_context_id", "agent", "home_session_id", "run_id" }` (`api/xregion-broker.md`, 6.1) | `refused` with the broker's code |
| 5 | **History** (follow-ups). For up to `HISTORY_MAX_TURNS` earlier answered turns: `GET /v1/answers/{answer_ref}?purpose=history` at `audit-service` with this turn's session token; signatures are checked; `restriction_check` is asked. A turn with a restricted cited fact, a failed signature or unreadable content is left out | a turn that cannot be fetched is left out; the step never fails the turn |
| 6 | **Run opened.** `POST /v1/runs` at the gateway: the question, the history, the build's stamps, `accept_model_routes` = the request's `shown_model_routes` (`api/llm-gateway.md`, 6.2) | `refused` with `no_model_permitted`, or `model_route_not_shown` (the gateway's `model_route_not_accepted`); `failed` with `transcript_too_large` for the gateway's 413 of that name; `failed` with `run_failed` for any other refusal of the gateway. The gateway may use fewer history turns than it was given (`history_turns` in its answer); that is not an error |
| 7 | **Agent started.** `POST /v1/runs` at `agent-<agent>-<scope>-<cell>` with the session token (`api/agent-runtime.md`, 5.1), with `cross_region` true exactly when step 4 opened a leg. Its stream is watched: each `tool` event that names an operation of the contract becomes `status(calling_operation)`; the first stage `calling_model` or `writing_answer` becomes `status(writing_answer)`. Nothing else of the stream is passed on | `failed` with `agent_unavailable` (not reachable, or `agent_busy`) |
| 8 | **Answer of record.** When the agent's stream ends, or after `TURN_TIMEOUT_SECONDS`: `GET /v1/runs/{run_id}/answer` at the gateway (`api/llm-gateway.md`, 6.5) | run not finished or `failed`: `failed` with `run_failed` (or the run's `failure_code` when it is `no_model_permitted` or ends in `_unavailable`); the run's `failure_code` is `transcript_too_large`: `failed` with that code; model declined (the answer's status is `refused`): the refusal is filed as in step 10 with `outcome: "refused"`, `reason_code: "model_refused"`, an empty `answer.text`, no citations and no envelopes; the id of that event is stored as `answer_ref`; the turn ends `refused` with `model_refused` and that id as `audit_ref`; no text is released. If the filing fails: `not_recorded`; no envelope accepted and an operation refused: `refused` with that operation's code |
| 9 | **Evidence check.** Event `status(filing_answer)`. Every envelope: signature valid, `signer` is `query-api`, `cell` is this cell, `session_id` equals this session, `run_id` this run. Every citation points at a fact of a checked envelope. An item that fails is dropped and counted (`dropped_items`). `evidence_state` is `verified` when nothing was dropped and the gateway reports no unresolved citation, else `incomplete` | - |
| 10 | **Filed.** `POST /v1/answers` at `audit-service` (`api/audit-service.md`, 5.2) with the session token: `question_ref`; `answer` (`text`, the checked `citations`); the checked `envelopes` (a cross-region envelope is filed like any other: it is signed by this cell's query API and names its `origin`); `fields`: `evidence_state`, `envelope_count`, `fact_count`, `citation_count`, `evidence_dropped`, `citations_dropped`, `model_route`, `model`, `operations` (array of `<contract>/<operation>`), `gateway_refs` (the gateway's `audit_refs`), and for the receipt also `agent`, `engine`, `plan_mode`, `sources_left_out` (the build's, step 3). Its answer is the receipt; `answer_ref` is stored. Status `filing` before, `answered` after | `not_recorded` with `answer_not_recorded`. The answer is not released |
| 11 | **Closed.** `POST /v1/sessions/{sid}/close`, reason `answer_filed`; the leg is closed (`POST /v1/legs/{leg_id}/close`) | logged; the turn goes on (both expire by themselves) |
| 12 | **Released.** Events `evidence`, `text`, `citation`, `withheld`, `receipt`, `done` | - |

Rules:

- The answer text is released only after step 10 succeeded. Before that the stream carries
  progress only.
- On every ending that is not `answered`, the run is closed at the gateway
  (`POST /v1/runs/{run_id}/close`, reason `cancelled` or `turn_failed`), then the session is
  closed (`cancelled` or `turn_failed`), then the leg.
- A refused, failed or cancelled turn files no answer, with one exception: a model's refusal is
  filed (step 8), so the person gets a refusal with a receipt reference. For every other ending,
  what happened is in the audit trail through `question.received`, the session events, and the
  gateway's and the query API's events.
- At start, every turn still `received`, `running` or `filing` from before a restart becomes
  `interrupted` (`refusal_code` `run_interrupted`) with `finished_at` set.
- What an agent sends is never shown: its stream is reduced to operation names of the contract
  and two known stage words.

### 6.1 Candidates for the gateway's fallback (branch 56b)

When it opens the run (`POST /v1/runs` of llm-gateway), ask-service sends `candidates`: the
operations of the three routing questions of the chosen agent (this cell, this scope) closest to
the person's question by the same embedding similarity as agent routing, distinct, never
`semantic_search` or `query_plan`. Names only; none when the embedding server cannot be reached
(the fallback then offers `semantic_search` and `query_plan` alone).

## 7. Audit events it writes

To `audit-service` (`api/audit-service.md`, section 6). With a session token the audit service
takes the ids (`actor`, `session_id`, `run_id`, `turn_id`, `conversation_id`, `wall_scope`) from it.

| What | Call | Credential | What it carries |
|---|---|---|---|
| `release.loaded` | `POST /v1/events`, at every start | assertion | `fields`: `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` |
| `call.refused` | `POST /v1/events`, when an assertion or Keycloak token fails; and when a path names a turn or a conversation the person does not own, or that does not exist (404 `not_found`, `ids.actor` = `person:<sub>` of the asker) | assertion | `fields`: `caller` (the claimed caller, or null), `path`, `method`; `reason_code` = the code |
| `question.received` | `POST /v1/events`, in `POST /v1/turns` (check 12), before anything is started | assertion + session | `fields`: `agent`, `routed`, `route_reason_code`, `time_mode`, `seq`; payload `question` (text) |
| `answer.filed` | `POST /v1/answers` (written by the audit service) | assertion + session | section 6, step 10 |
| `answer.reopened` | `GET /v1/answers/{answer_ref}` (written by the audit service, stage `released`); then `POST /v1/events` by `ask-service` for a read of 5.6 | assertion + session | the audit service: `purpose` `reopen` or `history`; `ask-service`: `fields` `answer_ref`, `state` (`shown`, `restricted_since`, `erased`) |
| `feedback.recorded` | `POST /v1/events` | assertion | `ids`: `actor`, `turn_id`, `conversation_id`, `wall_scope`; `fields`: `answer_ref`, `rating`, `category`, `incident` |

`run.opened`, `run.closed`, the model calls and the queries are written by the gateway and the
query API; `session.*` by the session service.

## 8. Calls it makes

| Callee | What | Credential |
|---|---|---|
| `session-service` | `GET /v1/keycloak/jwks`; `GET /v1/contexts`; `POST /v1/sessions`; `POST /v1/sessions/{sid}/close` | assertion; + Keycloak token for contexts and sessions |
| `registry-api` | `GET /v1/live-builds`; `POST /v1/builds/resolve`; `GET /v1/build-requests/{request_id}` (`api/registry-api.md`, 5.1, 5.2, 5.7) | assertion |
| `embedding` | embed the question for routing (`POST /embed`) | none |
| `llm-gateway` | `POST /v1/route-preview`; `POST /v1/runs`; `GET /v1/runs/{run_id}/answer`; `POST /v1/runs/{run_id}/close` | assertion (preview); assertion + session |
| `agent-<agent>-<scope>` | `POST /v1/runs`; `POST /v1/runs/{run_id}/cancel` | assertion + session |
| `query-api` | `POST /v1/<contract>/request_build`; `POST /v1/_platform/restriction_check` | assertion + session |
| `audit-service` | `POST /v1/events`; `POST /v1/answers`; `GET /v1/answers/{answer_ref}` | section 7 |
| `oversight-service` | 5.9 | assertion + Keycloak token |
| `xregion-broker` | `POST /v1/legs`; `POST /v1/legs/{leg_id}/close` | assertion + the person's token for the other cell; assertion |

## 9. Data it owns

Database `ask`, schema `ask`: `ask.conversation` and `ask.turn`, exactly as `data-model.md`,
section 5.4. Migrations in `services/ask-service/migrations/` (advisory lock key `7204`). No
text of a question or an answer and no fact is ever written there. In memory only: the event
buffers of turns, the session tokens of running turns, Keycloak's public keys.

How the API's values map onto the columns: `route.reason_code = "chosen"` is stored as
`routed = "chosen"` with `route_reason_code` NULL; `ask.turn.model_route` is `local`, `hosted`
or `stub` (`stub` is shown as route `local`, engine `stub`).

## 10. Failure behaviour

| What is down | What `ask-service` does |
|---|---|
| `session-service` | no keys cached: every call 503 `identity_unavailable`. Keys cached: contexts, new turns and reading a stored turn: 503 `session_service_unavailable` |
| `audit-service` | `POST /v1/turns`: 503 `audit_unavailable`, nothing started. A running turn that cannot be filed ends `not_recorded` and its answer is never shown. Reading a stored turn, feedback: 503 `audit_unavailable` |
| `registry-api` | contexts show `view.state = "missing"`; automatic routing has no candidate: 409 `no_agent_for_context`; a turn with a named agent is accepted and ends `failed` with `registry_api_unavailable` |
| `llm-gateway` | contexts show route `none`; a new turn ends `failed` with `llm_gateway_unavailable` |
| the agent container | the turn ends `failed` with `agent_unavailable` |
| `query-api` | a turn whose agent cannot reach it ends `refused` or `failed` with the code the run reports; a view for an earlier date cannot be asked for (`failed`, `query_api_unavailable`); reading a stored turn: 503 `query_api_unavailable`; follow-ups go on without history |
| `embedding` | automatic routing uses the first candidate |
| `xregion-broker` | a cross-region turn: 503 `xregion_broker_unavailable`; other turns are not affected |
| `platform-db` | every call: 503 `platform_db_unavailable` |
| own restart | running turns become `interrupted`; a filed answer is safe in the audit store and is read with 5.6 |

## 11. Test plan

Unit tests run in the image's `test` target with a PostgreSQL test container and fakes of every
callee. Barrier cases are repeated in the running stack.

| # | Case | Expected |
|---|---|---|
| 1 | happy path: `rob.risk` asks `risk-q2` in `eu-m001` | 201 with the route; events in the order of 5.4; status `answered`, `evidence_state` `verified`; audit events `session.opened`, `question.received`, `run.opened`, query and model-call pairs, `run.closed`, `answer.filed`, `session.closed`; the session is closed before `done` |
| 2 | the answer is released only after filing: audit service stopped after the model answered | status `not_recorded`, code `answer_not_recorded`; no `text` event was ever sent |
| 3 | the question cannot be recorded | 503 `audit_unavailable`; no row; the session opened for it is closed (`turn_failed`); no gateway or agent call |
| 4 | not entitled: `clara.client` asks in `eu-m002`; a context the session service refuses though it was listed | 403 `not_entitled` both; no row, no `question.received`, no run |
| 5 | model route: contexts show the route; a turn with `shown_model_routes = ["local"]` where the route is `hosted`; the route changes after call 1 | 409 `model_route_not_shown`, no session and no `question.received`; status `refused` with `model_route_not_shown`; no model received the question |
| 6 | routing: one live agent in the context; similarity match; below the threshold; a named agent; a named agent of another role; embedding stopped; no live view | `rule`; `similarity`; `role_default`; `chosen`; 403 `policy_denied`; `role_default`; 409 `no_agent_for_context` |
| 7 | ownership: another signed-in person reads the turn, opens its stream, cancels it, rates it | 404 `not_found` every time |
| 8 | credentials: no Keycloak token; a token with audience `ifp-portal-eu`; an expired token on the event stream; a system token; an assertion from an agent | 401 `unauthenticated`; 401 `keycloak_wrong_audience`; 401 `keycloak_token_invalid`; 403 `keycloak_client_not_allowed`; 403 `caller_not_allowed` |
| 9 | follow-up: same context and time pair; another context; another time pair; another agent; while the previous turn runs | accepted, the gateway receives the earlier turn as history; 409 `conversation_pinned` three times; 409 `turn_in_progress` |
| 10 | follow-up after a restriction: the earlier turn cited a now restricted fact | that turn is not in the history the gateway receives |
| 11 | evidence check: the gateway returns an envelope with a broken signature, one of another session, and a citation to an unknown fact | each dropped and counted; `evidence_state` `incomplete`; none appears in an event or in the filed answer; the marker's citation has `verified` false |
| 12 | hostile agent: fact values in its stream, a false `done`, a stream that never ends | nothing of it reaches the portal's stream; status `failed`, code `run_failed` |
| 13 | cancel a running turn; cancel a finished turn | status `cancelled`, run and session closed; 409 `turn_finished` |
| 14 | read a stored turn: unchanged; after case P5's restriction; after the person lost the context; after erasure; another person | `shown`; `restricted_since` with the question only; 403 `not_entitled`; `erased`; 404 `not_found`. Two `answer.reopened` events (stage `released`, then `state`) for the first two; `state` `erased` for the fourth |
| 15 | read a stored turn with `query-api` stopped; with the audit service stopped | 503 `query_api_unavailable`; 503 `audit_unavailable`; nothing shown |
| 16 | event stream: reconnect with `Last-Event-ID`; with `after`; after `EVENT_BUFFER_SECONDS`; after a restart | resumes after that number (twice); one `done` event (twice) |
| 17 | restart during a turn | the turn is `interrupted` with `run_interrupted` |
| 18 | earlier date, no view: `build_if_missing` false; true and the build goes live; true and the registry refuses for the daily cap; `time.mode = "fixed"` with a live view | `refused` with `no_build_for_time_pair`, `can_build` true; `build_requested`, `build_progress`, then an answered turn from that build; `refused` with `queue_cap_reached`; answered |
| 19 | stale view; no live view for `latest` | `refused` with `build_too_stale`; `build_unavailable` |
| 20 | model declined (fake hosted server, `[[fake:refusal]]`) | status `refused`, code `model_refused`; `answer.filed` written with `outcome` `refused` and `reason_code` `model_refused`; `refusal.audit_ref` is its id; no text |
| 21 | an operation refused and no evidence (`latest_value` in a conversation with a fixed time pair) | status `refused`, code `live_needs_latest` |
| 22 | pass-through: `/v1/oversight/approvals` is forwarded with the same body and the person's token; the answer comes back unchanged; an agent identity is refused | pass; 403 `caller_not_allowed` |
| 23 | feedback: `-1` with `stale`; `-1` with `should_not_see`; `1` with `wrong`; free text in the body; on a refused turn | 200 and `feedback.recorded` with `rating` `down`, `category` `stale`, `incident` false; 200 with `incident` true; 422; 422; 409 `turn_not_answered` |
| 24 | the database holds no question or answer text after 100 turns; logs hold none | pass |
| 25 | too many turns in progress | 429 `too_many_turns` |
| 26 | cross-region: broker stopped; running, with the header; the remote cell refuses | 503 `xregion_broker_unavailable`; the leg is opened after the session and closed with it, the receipt has `cross_region`; `refused` with the remote code. The remote token never reaches the agent or a log |

## Choices made here

- The API is the one the portal's contract describes (`api/portal.md`, sections 7 to 9): the
  same paths, fields, events and codes, so that the portal can relay bodies unchanged.
- `POST /v1/turns` checks the context, routes, compares the model route, opens the session and
  records the question before it returns; view, model and answer follow in the background as
  events.
- The question is recorded with the turn's session token, as the audit service requires; if it
  cannot be recorded the session is closed and nothing is started.
- The person states the model routes they were shown; a turn whose route is not among them is
  refused before the question is recorded, and again by the gateway when the run opens.
- `GET /v1/turns/{turn_id}` is the only way to read content after the stream; every call makes
  a fresh session, lets the audit service check owner and wall scope, and asks the query API for
  today's restrictions. There is no separate "reopen" path and no list of conversations here:
  the portal keeps that index.
- Whether a view exists is asked of the registry (`POST /v1/builds/resolve`); a view for an
  earlier date is asked for through the query API's `request_build` and followed at the
  registry (`GET /v1/build-requests/{request_id}`).
- `sources_left_out` is copied from the build the registry resolves for the turn, so a person
  who asks about an earlier date is told which sources had to be left out.
- A model's refusal is filed (`outcome: refused`, `reason_code: model_refused`) and ends the turn
  as `refused` with a receipt reference; no text is shown.
- A view's `built_at` is the build's `published_at` everywhere.
- Calls passed on to `oversight-service` get 150 seconds.
- `local_model` is reported in `/readyz` for information; it never makes the service not ready.
- A run that got no evidence because its operations were refused ends as a refusal with the
  operation's code, never as an uncited answer.
- A conversation is pinned to context, time pair and agent.
- Automatic routing never calls a model; without `embedding` it takes the first candidate.
- History is at most five turns and leaves out any turn that fails today's checks.
- `ask-service` verifies Keycloak tokens with keys it gets from `session-service`.
- Steward and oversight paths are passed on by prefix, unchanged.
- Codes used here beyond the shared list: `conversation_pinned`, `turn_in_progress`,
  `no_agent_for_context`, `model_route_not_shown`, `too_many_turns`, `turn_finished`,
  `turn_not_answered`, `agent_unavailable`, `run_failed`, `model_refused`, `transcript_too_large`,
  `answer_not_recorded`, `run_interrupted`, `build_failed`, `build_not_ready`, `cancelled`.
