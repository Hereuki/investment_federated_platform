# audit-service: the audit trail

Terms used here:

- **Event**: one line of the audit trail. It holds identifiers, counts and codes, never text.
- **Chain**: every event carries a keyed hash over itself and the hash of the event before it.
  Changing or removing an old event breaks every later hash.
- **Payload**: text or an envelope that belongs to an event (a question, a prompt, an answer). It
  is stored encrypted, outside the chain; the chain holds only a keyed hash of it.
- **Subject**: a person (or registered system) a payload concerns: who asked, and every person
  whose facts appear in it.
- **Opened / closed pair**: work that could be lost half-way is written as two events. The
  "opened" event is written before the work, the "closed" event after it.
- **Anchor**: a copy of the newest chain hash, kept by a second service the audit service cannot
  rewrite.
- **Receipt**: the proof handed back when an answer is filed: where it sits in the chain.

## 1. Purpose

`audit-service` is the single writer of the audit trail of one cell. It chains events, stores
payloads encrypted per person, hands anchors to `audit-anchor`, gives receipts, and releases a
stored answer only to its owner in the wall scope it was given in. It never decides whether a
request is allowed, and it never returns a payload to anyone but its owner.

This file also specifies the small API of `audit-anchor` (section 9), because `audit-service` is
its only caller.

## 2. Runs as

| Item | Value |
|---|---|
| Container | `audit-service-<cell>` |
| Image | `ifp/audit-service` (`services/audit-service/`); holds `generated/release.json` |
| Networks | `<cell>-control` (callers), `<cell>-audit` (`audit-db-<cell>`), `<cell>-anchor` (`audit-anchor-<cell>`) |
| Keys | own folder `private/audit-service/` (`assertion.key`, `chain.key`, `content-hash.key`, `payload-master.key`) at `/run/ifp/keys/own`; public folder at `/run/ifp/keys/public` |
| Waits for | `keys-init-<cell>` completed, `audit-db-<cell>` healthy, `audit-anchor-<cell>` healthy |
| Memory limit | 160 MiB |
| Workers | exactly one Uvicorn worker. The chain has one writer |

Who may call it (`topology.yaml`, `allowed_calls`):

| Caller | Credential | For |
|---|---|---|
| `ask-service` | assertion + session | question received, answer filed, receipt, stored answers, feedback |
| `session-service` | assertion | session and approval events |
| `query-api`, `steward-query`, `systems-query`, `xregion-query` | assertion + session | query opened and closed; `query-api` also: build requested by a person |
| `llm-gateway` | assertion + session | run and model-call events |
| `oversight-service` | assertion + session (steward); erasure: + approval | event look-up; erasure |
| `registry-api` | assertion | build requested by a service, build switched, restriction added or removed |
| `catalog-api` | assertion | release loaded |
| `projection-builder` | assertion | build events |
| `ingest-batch` | assertion | ingestion run events |
| `tick-ingest` | assertion | one event per window |

Every caller above may also write `release.loaded` and `call.refused` with its assertion alone.

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE`, `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | | | the common settings (`README.md`, section 3); `IFP_SERVICE=audit-service` |
| `AUDIT_DB_HOST` | string | required | `audit-db-<cell>` |
| `AUDIT_DB_PORT` | integer | `5432` | |
| `AUDIT_DB_NAME` | string | `audit` | |
| `IFP_PW_AUDIT_OWNER` | string | required | password of role `audit_owner` (migrations only) |
| `IFP_PW_AUDIT_WRITER` | string | required | password of role `audit_writer` |
| `ANCHOR_URL` | string | required | `http://audit-anchor-<cell>:8000` |
| `AUDIT_ANCHOR_EVERY_EVENTS` | integer | `100` | write an anchor after this many new events |
| `AUDIT_ANCHOR_EVERY_SECONDS` | integer | `60` | or after this many seconds, if there is a new event that is not itself `anchor.written` |
| `AUDIT_MAX_PAYLOAD_BYTES` | integer | `1048576` | largest single payload |
| `AUDIT_MAX_PAYLOADS_PER_EVENT` | integer | `16` | |
| `AUDIT_MAX_FIELDS_BYTES` | integer | `8192` | largest `fields` object, as canonical JSON |
| `AUDIT_OPEN_GRACE_SECONDS` | integer | `900` | an "opened" event younger than this is not yet reported as unclosed |
| `AUDIT_IDEMPOTENCY_SECONDS` | integer | `120` | how long a repeated `idempotency_key` returns the first answer |

## 4. How the trail is built

### 4.1 The chain

Tables: `data-model.md`, section 6. One chain per cell.

1. Events are appended one at a time. `audit-service` takes the PostgreSQL advisory lock
   `pg_advisory_xact_lock(7801)` inside the transaction that inserts the event, its payloads and
   their shares. `seq` is the previous `seq` plus one; there are no gaps.
2. `event_time` and `event_id` are set by `audit-service`, never by the caller.
3. `hash = HMAC-SHA256(chain key, prev_hash || canonical_json(E))`. `E` is one JSON object with
   exactly these keys: `seq`, `event_id`, `event_time`, `event_type`, `service`, `actor`,
   `session_id`, `run_id`, `turn_id`, `conversation_id`, `wall_scope`, `build_id`, `operation`,
   `decision_id`, `outcome`, `reason_code`, `pair_of`, `fields`, `payload_refs`. Missing values
   are `null`. Canonical JSON is the form of `tokens.md`, section 4.1. `prev_hash` is 32 zero
   bytes for `seq = 1`.
4. The chain key is `private/audit-service/chain.key`. The database never holds it.
5. `service` is the `iss` of the caller's assertion. A caller cannot write an event in another
   service's name.

### 4.2 What may go into `fields`

`fields` holds counts, durations, versions, codes and identifiers. `audit-service` enforces this
mechanically; a request that breaks a rule is refused with 422 `fields_not_content_free`:

- values are integers, booleans, `null`, strings, or arrays and objects of these, at most three
  levels deep; no floating-point numbers (decimals are strings);
- every string is at most 200 characters and matches `^[A-Za-z0-9_.:/@+=,#-]*$` (so no spaces:
  a sentence cannot pass);
- the whole object is at most `AUDIT_MAX_FIELDS_BYTES`.

Text a person typed, a prompt, a model response, parameters and envelopes travel as payloads.

### 4.3 Payloads and per-person encryption

A payload is given either as `text` (stored as its UTF-8 bytes) or as `json` (stored as its
canonical JSON bytes).

| Step | Rule |
|---|---|
| Subjects | the event's `actor` (when it is `person:<sub>` or `system:<id>`) plus every id in the payload's `subjects`. Allowed forms: `person:<Keycloak sub>`, `system:<id>`, `data_subject:<Class>/<entity id>` (class name without the `ifp:` prefix, for example `data_subject:ClientContact/CCT-EU-0001`). The writer names the data subjects: a query API instance lists every entity of a class the ontology marks as describing a person that appears in the facts of the envelope it stores |
| Who may attach payloads | only events whose `actor` is a person or a system. An event with a `service:` actor and a payload is refused: 422 `payload_needs_subject` |
| Subject key | 32 random bytes per subject, made on first use, stored in `aud.subject_key.wrapped_key` encrypted with AES-256-GCM under the payload master key (`payload-master.key`), 12-byte random nonce, associated data = the UTF-8 bytes of `subject_id` |
| Shares | one share of 32 random bytes per subject. The payload's data key is the XOR of all its shares. Each share is stored in `aud.payload_share.wrapped_share`, encrypted with AES-256-GCM under that subject's key, associated data = the UTF-8 bytes of `payload_id` |
| Ciphertext | AES-256-GCM over the payload bytes with the data key, 12-byte random nonce, associated data = the UTF-8 bytes of `payload_id` |
| Keyed content hash | `content_hmac = base64url(HMAC-SHA256(content-hash key, payload bytes))`. It goes into the event's `payload_refs` and is therefore covered by the chain |
| A subject erased earlier | no new key is made. The share row is written with a zero-length `wrapped_share`; the payload is unreadable from the start. The event and its hash are written as usual |

Reading a payload needs the key of **every** subject. If one is gone, the payload cannot be read
by anyone, including `audit-service`.

### 4.4 Opened and closed pairs

| Opened | Closed | Written by |
|---|---|---|
| `session.opened` | `session.closed` | `session-service` |
| `run.opened` | `run.closed` | `llm-gateway` |
| `model.call.opened` | `model.call.closed` | `llm-gateway` |
| `query.opened` | `query.closed` | a query API instance |
| `ingest.batch.opened` | `ingest.batch.closed` | `ingest-batch` |

Rules:

- The opened event must be accepted (201) **before** the work starts. If it is not, the writer
  refuses its own request with 503 `audit_unavailable`.
- A closed event names its opened event in `pair_of`. It must be of the matching type, written
  by the same service, and not closed before. `session.closed` may give `ids.session_id`
  instead of `pair_of`; `audit-service` then finds the `session.opened` event of that session.
- `audit-service` copies `actor`, `session_id`, `run_id`, `turn_id`, `conversation_id`,
  `wall_scope`, `build_id`, `operation` and `decision_id` from the opened event. A closed event
  therefore needs the assertion only, and can still be written after the session token has
  expired. It may **add** `build_id`, `operation` or `decision_id` if the opened event had none
  (a query is opened before its build is known); it may not change a value.
- A closed event is written whatever the result: `outcome` is `ok`, `refused` or `error`.
- An opened event older than `AUDIT_OPEN_GRACE_SECONDS` with no closed event is a finding of the
  verify command (section 8). It is never repaired.

### 4.5 Anchoring

After `AUDIT_ANCHOR_EVERY_EVENTS` new events, or `AUDIT_ANCHOR_EVERY_SECONDS` after the last
anchor if at least one event other than `anchor.written` has been appended since, `audit-service`:

1. calls `POST /v1/anchors` on `audit-anchor` with the newest `seq` and `hash` (section 9);
2. inserts a row into `aud.anchor` (`seq`, `hash`, `anchored_at`, `ack`);
3. appends the event `anchor.written`.

If `audit-anchor` cannot be reached, events are still accepted; the anchor is retried every 10
seconds and `/readyz` reports `anchor: false`.

## 5. API

Paths start with `/v1/`. Conventions, headers and common error codes: `README.md`, section 4.

### 5.1 `POST /v1/events` - append one event

Allowed callers and credential per event type: section 6. `ifp_common.audit.AuditClient` is the
only client (`event`, `opened`, `closed`, `release_loaded`).

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `event_type` | string | yes | one of section 6, except `answer.filed`, `erasure.done` and `anchor.written` |
| `outcome` | string | no, default `ok` | `ok`, `refused` or `error` |
| `reason_code` | string or null | no | a `snake_case` code; required when `outcome` is not `ok` |
| `pair_of` | string or null | on closed events (`session.closed` may give `ids.session_id` instead) | the `event_id` of the opened event |
| `ids` | object | no | any of `actor`, `session_id`, `run_id`, `turn_id`, `conversation_id`, `wall_scope`, `build_id`, `operation`, `decision_id`. Unknown keys are refused |
| `fields` | object | no, default `{}` | section 4.2; the keys readers rely on are in section 6 |
| `payloads` | array | no | each: `kind` (`question`, `answer`, `prompt`, `response`, `envelope`, `parameters`, `history`), exactly one of `text` (string) or `json` (any JSON value without floating-point numbers), `subjects` (array of subject ids, default `[]`) |
| `idempotency_key` | string or null | no | 32 lower-case hex characters. A repeat from the same caller within `AUDIT_IDEMPOTENCY_SECONDS` returns the first response and appends nothing. `AuditClient` sets it on every call and reuses it on a retry |

Where the ids come from:

| Case | Rule |
|---|---|
| A session token is sent (`Authorization: Bearer`) | `session_id` = `sid`, `run_id` = `run`, `turn_id` = `trn`, `conversation_id` = `cnv`, `wall_scope` = `wall_scope`, `actor` = `sub`, all from the token. The same keys in `ids` must be absent or equal; otherwise 422 `ids_conflict` |
| A closed event | copied from the opened event (4.4); a key in `ids` must be absent, equal, or fill a value the opened event did not have |
| Neither | taken from `ids`. `actor` defaults to `service:<caller identity>` |

Checks, in this order:

| # | Check | On failure |
|---|---|---|
| 1 | service assertion, checks 1-7 of `tokens.md`, section 1.2 (audience `audit-service`) | the codes given there |
| 2 | body has the stated shape; no unknown field | 422 `validation_failed` |
| 3 | `event_type` is known | 422 `event_type_unknown` |
| 4 | the caller may write this type (section 6) | 403 `event_type_not_allowed` |
| 5 | if the type needs a session token: checks 1-6 of `tokens.md`, section 3.3, with audience `audit-service`. `audit-service` does not ask whether the session is still open | the codes given there |
| 6 | ids agree (table above) | 422 `ids_conflict` |
| 7 | closed event: `pair_of` exists, has the matching type, was written by this caller | 422 `pair_not_found` |
| 8 | closed event: the opened event has no closed event yet | 409 `pair_already_closed` |
| 9 | `fields` rules of 4.2 | 422 `fields_not_content_free` |
| 10 | payload count and sizes; a payload needs a person or system actor | 413 `payload_too_large`; 422 `payload_needs_subject` |
| 11 | the event, payloads and shares are stored in one transaction | 503 `audit_unavailable` |

Response `201`:

| Field | Type | Meaning |
|---|---|---|
| `event_id` | string | `evt_` + 32 hex |
| `seq` | integer | position in the chain |
| `event_time` | string | timestamp |
| `payload_refs` | array | one per payload, in request order: `payload_id`, `kind`, `content_hmac` |

Example (a query API instance opens a query; the session token is in the `Authorization` header):

```json
{
  "event_type": "query.opened",
  "outcome": "ok",
  "reason_code": null,
  "pair_of": null,
  "ids": { "operation": "risk/fund_holding_weight" },
  "fields": { "surface": "rest", "caller": "agent-risk-m001", "instance": "query-api" },
  "payloads": [ { "kind": "parameters", "json": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" },
                  "subjects": [] } ],
  "idempotency_key": "7a1c3e5f9b2d4f6a8c0e1b3d5f7a9c1e"
}
```

```json
{
  "event_id": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
  "seq": 4127,
  "event_time": "2026-12-21T09:15:01Z",
  "payload_refs": [ { "payload_id": "pay_1a2b3c4d5e6f47819a0b1c2d3e4f5a6b", "kind": "parameters",
                      "content_hmac": "Qk3v0nYp1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aE" } ]
}
```

The matching closed event:

```json
{
  "event_type": "query.closed",
  "outcome": "ok",
  "reason_code": null,
  "pair_of": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
  "ids": { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
           "decision_id": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d" },
  "fields": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e", "kind": "graph", "fact_count": 1,
              "truncated": false, "template_version": "1.0.0", "duration_ms": 41,
              "standing_restriction_notice": false },
  "payloads": [ { "kind": "envelope", "json": { "body": { "...": "the signed envelope, tokens.md 4.5" },
                                                "sig": { "...": "..." } },
                  "subjects": [] } ],
  "idempotency_key": "0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f"
}
```

### 5.2 `POST /v1/answers` - file an answer

Caller: `ask-service`. Credential: assertion + the session token of the turn. This call writes
the event `answer.filed`; its id is the **answer reference** (`ask.turn.answer_ref`).

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `question_ref` | string | yes | id of the turn's `question.received` event |
| `outcome` | string | no, default `ok` | `ok`, or `refused` when the model declined (a refusal is filed like an answer, so it has a receipt) |
| `reason_code` | string or null | with `refused` | `model_refused` (the model declined to answer) or `no_approved_query` (branch 39: the run looked nothing up), the two values `ask-service` sends |
| `answer` | object | yes | `text` (string, the answer of record; may be empty when `outcome` is `refused`), `citations` (array of `{ "marker": <integer>, "fact_id": "<envelope_id>:<n>" }`) |
| `envelopes` | array | yes, may be empty | the signed envelopes the answer rests on, complete (`body` and `sig`) |
| `fields` | object | no | counts and codes about the answer, under the rules of 4.2. `ask-service` sends `evidence_state`, `envelope_count`, `fact_count`, `citation_count`, `evidence_dropped`, `citations_dropped`, `model_route`, `model`, `operations`, `gateway_refs` |

Checks (after assertion and session token, as in 5.1, steps 1 and 5):

| Check | On failure |
|---|---|
| `question_ref` is a `question.received` event with the token's `trn` | 422 `question_ref_invalid` |
| no `answer.filed` event exists for this `turn_id` | 409 `answer_already_filed` |
| every envelope: signature valid with a key of use `envelope` from `public/keys.json`; `cell` is this cell; `session_id` equals the token's `sid`; `run_id` equals the token's `run` | 422 `envelope_invalid`; the answer is not filed |
| every envelope was recorded here: a `query.closed` event has `fields.envelope_id` equal to it, and that event's stored `content_hmac` equals the keyed hash of the envelope's canonical JSON | 422 `envelope_unknown` |
| every `citations[].fact_id` is a fact of one of the envelopes | 422 `citation_unknown` |

What is stored: one payload of kind `answer` (the canonical JSON of `answer`). Its subjects are
the asker plus every subject of the stored payloads of the named envelopes. The envelopes
themselves are not stored again; `fields.envelope_ids` lists them. (A total from the other cell
arrives wrapped in an envelope of this cell's `query-api`, so every envelope filed here is one
this cell recorded.)

Response `201` - the receipt:

| Field | Type | Meaning |
|---|---|---|
| `answer_ref` | string | id of the `answer.filed` event |
| `question_ref` | string | as given |
| `seq` | integer | chain position |
| `event_time` | string | |
| `chain_hash` | string | the event's `hash`, 64 hex characters |
| `answer_hmac` | string | `content_hmac` of the answer payload |
| `envelope_ids` | array of strings | |
| `anchored` | boolean | an anchor at or after `seq` exists |
| `anchor_seq` | integer or null | the first such anchor |
| `queries` | array | from branch 45: one entry per envelope of `envelope_ids`, taken from the `fields` of the `query.closed` event that recorded it (no payload is read): `envelope_id`, `operation`, `kind`, `engine`, `engine_version`, `gds_version`, `slot_identity`, `seed`, `caps`, `steps_reached`, `completion_state` (`complete`, `stopped` or null). A query recorded before branch 45 gives an entry with these members null except `envelope_id`, `operation` and `kind` |

The `queries` part answers "how was this computed": which engine and versions, on which slot,
with which seed and caps, and whether a traversal completed or stopped at the budget after how
many steps (drawing 07, the receipt). It never holds a parameter, a fact value or the deny list.

Example:

```json
{
  "question_ref": "evt_1f2e3d4c5b6a47980a1b2c3d4e5f6a7b",
  "answer": {
    "text": "Cobalt Semiconductors has a weight of 4.5% in the Aurora Global Equity Fund [1].",
    "citations": [ { "marker": 1, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1" } ]
  },
  "envelopes": [ { "body": { "...": "tokens.md 4.5" }, "sig": { "...": "..." } } ],
  "outcome": "ok",
  "reason_code": null,
  "fields": { "evidence_state": "verified", "envelope_count": 1, "fact_count": 1, "citation_count": 1,
              "evidence_dropped": 0, "citations_dropped": 0, "model_route": "local",
              "model": "Qwen3-4B-Q4_K_M", "operations": ["risk/fund_holding_weight"],
              "gateway_refs": ["evt_2a3b4c5d6e7f48091a2b3c4d5e6f7a8b"] }
}
```

```json
{
  "answer_ref": "evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903",
  "question_ref": "evt_1f2e3d4c5b6a47980a1b2c3d4e5f6a7b",
  "seq": 4133,
  "event_time": "2026-12-21T09:15:09Z",
  "chain_hash": "3b1f0c9e8d7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c",
  "answer_hmac": "Zt8v0nYp1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aM",
  "envelope_ids": ["env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e"],
  "anchored": false,
  "anchor_seq": null,
  "queries": [ { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e",
                 "operation": "risk/fund_holding_weight", "kind": "graph",
                 "engine": "neo4j", "engine_version": "5.26.35", "gds_version": "2.13.16",
                 "slot_identity": "neo4j-slot-03", "seed": 42,
                 "caps": { "budget_seconds": 20, "node_cap": null, "size_rule": null },
                 "steps_reached": null, "completion_state": null } ]
}
```

### 5.3 `GET /v1/receipts/{answer_ref}` - the receipt again

Caller: `ask-service`, assertion + session token. Same owner and wall-scope checks as 5.4. No
payload is read and no event is written. Response `200`: the receipt of 5.2 with the current
`anchored` and `anchor_seq`. Errors: 404 `not_found`.

### 5.4 `GET /v1/answers/{answer_ref}` - release a stored answer

Caller: `ask-service`, assertion + a session token **of the person who is asking now**. Used to
reopen an old answer and to build the history of a conversation.

Query parameter: `purpose` = `reopen` (default) or `history`.

Checks made by `audit-service` itself, whatever the caller says:

| # | Check | On failure |
|---|---|---|
| 1 | assertion (caller `ask-service`) and session token (audience `audit-service`) | the common codes |
| 2 | `answer_ref` is an `answer.filed` event | 404 `not_found` |
| 3 | **owner**: the event's `actor` equals the token's `sub` | 404 `not_found` |
| 4 | **wall scope**: the event's `wall_scope` equals the token's `wall_scope` | 404 `not_found` |
| 5 | every subject key of the question payload, the answer payload and the envelope payloads still exists | 410 `payload_erased` |
| 6 | the event `answer.reopened` is appended before anything is returned | 503 `audit_unavailable` |

Checks 3 and 4 answer like "no such answer", so the caller cannot learn that it exists.

Response `200`:

| Field | Type | Meaning |
|---|---|---|
| `receipt` | object | as in 5.2 |
| `turn_id`, `conversation_id` | string | |
| `wall_scope` | string | |
| `filed_at` | string | `event_time` of `answer.filed` |
| `question` | object | `text` |
| `answer` | object | `text`, `citations` |
| `envelopes` | array | the signed envelopes, as stored at `query.closed` |
| `outcome` | string | `ok` or `refused`, as filed |
| `fields` | object | the `fields` given when the answer was filed |
| `audit_ref` | string | id of the `answer.reopened` event `audit-service` wrote for this release |

`ask-service` must still ask a query API instance whether a cited entity has been restricted
since (operation `restriction_check`) before it shows the text; `audit-service` cannot read the
restriction list. `ask-service` then writes its own `answer.reopened` event (through 5.1) with
what the person was shown (`fields.state`). So one reopening leaves two events: the release
(`fields.stage = released`, written here) and the outcome.

Example response:

```json
{
  "receipt": { "answer_ref": "evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903",
               "question_ref": "evt_1f2e3d4c5b6a47980a1b2c3d4e5f6a7b", "seq": 4133,
               "event_time": "2026-12-21T09:15:09Z",
               "chain_hash": "3b1f0c9e8d7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c",
               "answer_hmac": "Zt8v0nYp1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aM",
               "envelope_ids": ["env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e"],
               "anchored": true, "anchor_seq": 4200 },
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "wall_scope": "eu-m001",
  "filed_at": "2026-12-21T09:15:09Z",
  "question": { "text": "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?" },
  "answer": { "text": "Cobalt Semiconductors has a weight of 4.5% in the Aurora Global Equity Fund [1].",
              "citations": [ { "marker": 1, "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1" } ] },
  "envelopes": [ { "body": { "...": "tokens.md 4.5" }, "sig": { "...": "..." } } ],
  "outcome": "ok",
  "fields": { "evidence_state": "verified", "envelope_count": 1, "fact_count": 1, "citation_count": 1,
              "evidence_dropped": 0, "citations_dropped": 0, "model_route": "local",
              "model": "Qwen3-4B-Q4_K_M", "operations": ["risk/fund_holding_weight"],
              "gateway_refs": ["evt_2a3b4c5d6e7f48091a2b3c4d5e6f7a8b"] },
  "audit_ref": "evt_0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d"
}
```

### 5.5 `GET /v1/events/{event_id}` and `GET /v1/events` - look up events

Caller: `oversight-service`, assertion + a steward session token (audience `audit-service`,
`kind` is `steward` and `flags.steward` is true; otherwise 403 `steward_session_required`).

Visibility: an event is returned if its `wall_scope` is null, equals `<cell>-public`, equals the
token's `wall_scope`, or the token has `all_walls` true. Otherwise it does not exist for this
caller (404 `not_found`; left out of lists).

One more rule, checked by this service itself: events whose type starts with `restriction.` or
`approval.` are for the compliance function only. They are returned only to a token with
`flags.oversight` true (`tokens.md`, 3.3). Without it a single look-up of such an event is
403 `oversight_session_required`, and lists leave these events out, also from `related_events`.

`GET /v1/events` query parameters (all optional, combined with AND): `session_id`, `run_id`,
`turn_id`, `conversation_id`, `build_id`, `event_type`, `service`, `from`, `to` (timestamps),
`limit`, `cursor`. Order: `seq` ascending. Response: `{ "items": [ ... ], "next_cursor": ... }`.

One event, as returned (never a payload):

```json
{
  "event_id": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
  "seq": 4127,
  "event_time": "2026-12-21T09:15:01Z",
  "event_type": "query.opened",
  "service": "query-api",
  "actor": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
  "session_id": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
  "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "wall_scope": "eu-m001",
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "operation": "risk/fund_holding_weight",
  "decision_id": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d",
  "outcome": "ok",
  "reason_code": null,
  "pair_of": null,
  "closed_by": "evt_2b3c4d5e6f7a4b8c9d0e1f2a3b4c5d6e",
  "related_events": ["evt_1f2e3d4c5b6a47980a1b2c3d4e5f6a7b", "evt_2b3c4d5e6f7a4b8c9d0e1f2a3b4c5d6e",
                     "evt_5f1c2a9be07d4c3fa1b6e8d2c4a7f903"],
  "fields": { "surface": "rest", "caller": "agent-risk-m001", "instance": "query-api" },
  "payloads": [ { "payload_id": "pay_1a2b3c4d5e6f47819a0b1c2d3e4f5a6b", "kind": "parameters",
                  "byte_length": 52, "readable": true } ],
  "hash": "9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c3b1f0c9e8d7a6b5c4d3e2f1a0b",
  "anchored": true,
  "chain_verified": true
}
```

`closed_by` is the id of the closed event that points at this one, or null. `related_events`
(single look-up only) lists, in chain order and at most 100, the visible events that share this
event's `turn_id`, or else its `session_id`. `chain_verified` (single look-up only) is true if
the hashes recompute from the nearest anchor before this event (or from the start) up to it.
`readable` is false when a subject key of that payload has been destroyed. Look-ups are logged,
not audited.

### 5.6 `POST /v1/erasures` - destroy a subject's key

Caller: `oversight-service`. Credential: assertion + steward session token + approval token in
`X-IFP-Approval`.

Request: `{ "subject_id": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10" }` (any subject form of
4.3).

Checks:

| Check | On failure |
|---|---|
| assertion; steward session token | common codes; 403 `steward_session_required` |
| approval token (`tokens.md`, section 5.3): signature, `typ`, `cell`, `aud` is `audit-service`, `exp`, `kind` is `erasure`, `requested_by` differs from `approved_by`, `target.subject_id` equals the body's `subject_id` | 403 `approval_invalid` |
| this `apr` is not stored in any `aud.subject_key.destroy_approval_id` | 409 `approval_already_used` |
| the subject's key is not already destroyed | 409 `already_erased` |

What happens, in one transaction: `wrapped_key` and `nonce` are set to NULL, `destroyed_at` and
`destroy_approval_id` are set (a subject never seen before gets a row in this state, so later
payloads about it are unreadable too); the event `erasure.done` is appended. No event, hash or
ciphertext is changed.

Response `200`:

```json
{
  "subject_id": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
  "destroyed_at": "2026-12-21T11:02:40Z",
  "payloads_affected": 37,
  "audit_ref": "evt_6d5c4b3a2f1e4d0c9b8a7f6e5d4c3b2a"
}
```

### 5.7 Health

`GET /healthz` and `GET /readyz` as in `README.md`, section 4.3. Readiness checks: `audit_db`
(a query succeeds), `anchor` (the last anchor attempt succeeded), `chain_tail` (the last 1,000
events verified at start).

### 5.8 Error codes of this service

| Status | Code | When |
|---|---|---|
| 403 | `event_type_not_allowed` | the caller may not write this event type |
| 403 | `steward_session_required` | a look-up or erasure without a steward session |
| 403 | `oversight_session_required` | a look-up of a `restriction.*` or `approval.*` event with a steward session that lacks `flags.oversight` |
| 403 | `approval_invalid` | the approval token fails a check |
| 404 | `not_found` | no such event or answer, or not the caller's to see |
| 409 | `pair_already_closed` | a second closed event for one opened event |
| 409 | `answer_already_filed` | the turn already has a filed answer |
| 409 | `approval_already_used`, `already_erased` | erasure repeated |
| 410 | `payload_erased` | a subject key the payload needs was destroyed |
| 413 | `payload_too_large` | a payload over `AUDIT_MAX_PAYLOAD_BYTES`, or too many payloads |
| 422 | `event_type_unknown`, `ids_conflict`, `pair_not_found`, `fields_not_content_free`, `payload_needs_subject` | section 5.1 |
| 422 | `question_ref_invalid`, `envelope_invalid`, `envelope_unknown`, `citation_unknown` | section 5.2 |
| 503 | `audit_unavailable` | `audit-db` cannot be reached or the write failed. Nothing was appended |

`audit_ref` in an error body of this service is always `null`, except for a refused assertion,
where it is the id of the `call.refused` event `audit-service` wrote about its own caller.

## 6. Event types

"Cred." is what the writer must send: `A` = assertion only, `A+S` = assertion and session token.
Closed events always need `A` only. Types marked "itself" are written by `audit-service`.

The `fields` column lists the keys readers of the trail may rely on; each may be null. A writer
may add other keys. Every key, listed or not, must pass the rules of 4.2. The exact keys a
service sends are stated in that service's own contract.

| Event type | Written by | Cred. | Ids the writer gives | `fields` | Payloads |
|---|---|---|---|---|---|
| `release.loaded` | every service that can reach `audit-service`, at every start; `audit-service` itself | A | - | `release`, `ontology_version`, `compiler_version`, `parts` (object), `contract_versions` (object) | - |
| `call.refused` | any service, when an incoming credential fails | A | any it knows | `caller` (the claimed caller, or null), `path` (the path without its query string, so no parameter value is stored); optional `method`. `outcome` = `refused`, `reason_code` = the error code | - |
| `question.received` | `ask-service` | A+S | - (from the token) | `agent`, `routed`, `route_reason_code`, `time_mode`, `seq` | `question` (text) |
| `session.opened` | `session-service` | A | `session_id`, `actor`, `wall_scope`, `run_id`, `turn_id`, `conversation_id`, `decision_id` | `kind`, `agent`, `contract`, `purpose`, `holder`, `time_mode`, `all_walls`, `all_walls_basis`, `approval_id`, `expires_at`, `asked_by` | - |
| `session.refused` | `session-service` | A | `actor`, `wall_scope`, `decision_id` | `kind`, `agent`, `policy_reasons` (array of codes). `outcome` = `refused` | - |
| `session.closed` | `session-service` | A | `pair_of` or `session_id` | `closed_by`. `reason_code` = why it was closed: `answer_filed`, `work_done`, `turn_failed`, `cancelled`, `revoked` or `expired` (`api/session-service.md`, 5.9) | - |
| `run.opened` | `llm-gateway` | A+S | `decision_id` | `route`, `backend`, `model`, `plan_mode`, `rule`, `cell_synthetic_demo`, `history_turns`, `instructions_sha256` | `history` (json) |
| `run.closed` | `llm-gateway` | A | `pair_of` | `status`, `steps`, `envelope_count`, `citation_count`, `unresolved_citations` | - |
| `model.call.opened` | `llm-gateway` | A+S | `decision_id` | `step_no`, `route`, `backend`, `model`, `rule`, `data_resident`, `data_synthetic`, `cell_synthetic_demo`, `envelope_count` | `prompt` (json) |
| `model.call.closed` | `llm-gateway` | A | `pair_of` | `step_no`, `stop_reason`, `answered_by_model`, `input_tokens`, `output_tokens`, `duration_ms`, `vendor_status`, `vendor_error_type` | `response` (json) |
| `query.opened` | a query API instance | A+S | `operation` | `surface`, `caller`, `instance`; for a steward query `kind` (`steward_sparql` until branch 54, or `steward_cypher`) | `parameters` (json): the request body; for a steward query its text (SPARQL until branch 54, or Cypher), which goes nowhere else |
| `query.closed` | a query API instance | A | `pair_of`; `build_id`, `decision_id` (added here, see 4.4) | `envelope_id` (null when none was made), `kind`, `fact_count`, `truncated`, `template_version`, `duration_ms`, `standing_restriction_notice`; from branch 45 also `engine`, `engine_version`, `gds_version`, `slot_identity`, `seed`, `completion_state`, `steps_reached`, `caps` (object: `budget_seconds`, `node_cap`, `size_rule`) (`api/query-api.md`, section 10) | `envelope` (json), with the data subjects in `subjects` |
| `answer.filed` | itself (5.2) | | | `envelope_ids`, `question_ref`, and the request's `fields` | `answer` |
| `answer.reopened` | itself (5.4), with `stage` = `released`; and `ask-service` (A+S), with what the person was shown | A+S | - | itself: `answer_ref`, `purpose`, `stage`. `ask-service`: `answer_ref`, `state` | - |
| `feedback.recorded` | `ask-service` | A | `actor`, `turn_id`, `conversation_id`, `wall_scope` | `answer_ref`, `rating`, `category`, `incident` | - |
| `build.requested` | `registry-api` for a request by a service (A); `query-api` for a request by a person (A+S) | A / A+S | `registry-api`: `actor`, `wall_scope` | `request_id`, `projection`, `time_mode`; optional `kind`, `as_of`, `known_at`, `reason` | - |
| `build.started` | `projection-builder` | A | `build_id`, `wall_scope`, `decision_id` | `request_id`, `projection`, `kind`, `time_mode`, `as_of`, `known_at`, `cutoff`, `spec_version` | - |
| `build.published` | `projection-builder` | A | `build_id`, `wall_scope` | `projection`, `slot_no`, `manifest_sha256`, `rows_total`, `items_outside_view`, `synthetic`, `resident`, `publish_tests_mode`, `publish_tests_passed`, `publish_tests_failed`, `sources_left_out` (array), `duration_ms` | - |
| `build.switched` | `registry-api` | A | `build_id`, `wall_scope` | `projection`, `kind`, `time_mode`, `slot_no`, `previous_build_id` (string or null), `rollback` (boolean) | - |
| `build.failed` | `projection-builder` | A | `build_id`, `wall_scope`, `decision_id` | `request_id`, `projection`, `step`, `publish_tests_failed`. `outcome` = `refused` (policy said no) or `error`; `reason_code` = the failure code | - |
| `build.retired` | `projection-builder` | A | `build_id`, `wall_scope` | `projection`, `slot_no` (integer or null), `reason` (`replaced`, `expired`, `failed`, `orphan`) | - |
| `ingest.batch.opened` | `ingest-batch` | A | - | `batch_id`, `product_id`, `landing_file`, `file_sha256`, `contract_version` | - |
| `ingest.batch.closed` | `ingest-batch` | A | `pair_of` | `batch_id`, `status`, `rows_read`, `rows_accepted`, `rows_rejected`, `rejects_by_reason` (object: code to count), `quality_score` | - |
| `tick.window` | `tick-ingest` | A | - | `window_id`, `topic`, `partition`, `first_offset`, `last_offset`, `ticks_read`, `ticks_stored`, `ticks_duplicate`, `ticks_rejected`, `window_start`, `window_end` | - |
| `approval.requested` | `session-service` | A | `actor` (the requester) | `approval_id`, `kind`, `reason_code`, `target_count` | - |
| `approval.decided` | `session-service` | A | `actor` (who acted) | `approval_id`, `kind`, `step`, `decision` | - |
| `approval.refused` | `session-service` | A | `actor` | `approval_id` (string or null), `kind`. `outcome` = `refused`; `reason_code` for example `same_person` | - |
| `restriction.added` | `registry-api` | A | `actor` (the requester) | `restriction_id`, `approval_id`, `requested_by`, `approved_by`, `reason_code`, `entity_count` (integer). The entities themselves are never in the event: the trail must not tell a steward which entities are restricted | - |
| `restriction.removed` | `registry-api` | A | `actor` | `restriction_id`, `approval_id`, `requested_by`, `approved_by` | - |
| `erasure.done` | itself (5.6) | | | `subject_id`, `approval_id`, `requested_by`, `approved_by`, `reason_code`, `payloads_affected` | - |
| `anchor.written` | itself (4.5) | | | `anchored_seq`, `anchored_hash` (hex), `ack_sha256` | - |

`answer.filed`, `erasure.done` and `anchor.written` are refused on `POST /v1/events`
(403 `event_type_not_allowed`): they exist only as the result of the paths named.

## 7. Calls it makes, data it owns, start-up

Calls:

| Callee | Path | When |
|---|---|---|
| `audit-db-<cell>` | SQL as `audit_owner` | migrations at start |
| `audit-db-<cell>` | SQL as `audit_writer` | every event, payload, share, key, anchor row |
| `audit-anchor-<cell>` | `POST /v1/anchors`, `GET /v1/anchors` | anchoring (4.5); verify (section 8) |

Data it owns: schema `aud` of database `audit` (`data-model.md`, section 6). Migrations are the
numbered files in `services/audit-service/migrations/`, applied with
`ifp_common.migrate.apply_migrations` (lock key `7801`). Besides the tables they create one
index on `(fields ->> 'envelope_id')` of `aud.event` for the look-up of 5.2. No file is written.

Start-up, before `/healthz` answers 200:

1. read the four key files and `public/keys.json`;
2. apply migrations (retry every 1 s, doubling to 10 s, while `audit-db` is down);
3. verify the last 1,000 events of the chain. A broken tail is logged as `chain_tail_broken`
   and shown by `/readyz` (`chain_tail: false`); the service still starts and still appends,
   because losing new events would be worse;
4. append its own `release.loaded` event.

Failure behaviour:

| Dependency down | Behaviour |
|---|---|
| `audit-db` | every write and read: 503 `audit_unavailable`. Nothing is buffered in memory |
| `audit-anchor` | events are accepted; anchors are retried; `/readyz` shows `anchor: false`; verify reports the lag |
| key file missing or unreadable at start | the process stops with a plain message |

## 8. Command line

Run with `docker compose exec audit-service-<cell> python -m app.cli <command>`.

| Command | What it does | Exit code |
|---|---|---|
| `verify [--from-seq N] [--to-seq N] [--deep]` | recomputes every hash of the range; checks that `seq` has no gap; compares `aud.anchor` with the events and with the lines `audit-anchor` returns; lists opened events without a closed event; checks that every `payload_refs` entry has its row. `--deep` also decrypts every readable payload and compares its keyed hash | 0 no finding; 1 findings; 2 could not run |
| `head` | prints the newest `seq`, its hash and the newest anchor | 0 |

`verify` prints one JSON object per finding, then a summary line. Finding codes: `chain_broken`,
`seq_gap`, `anchor_mismatch`, `anchor_missing`, `anchor_lag`, `unclosed_opened`,
`closed_without_opened`, `payload_missing`, `payload_mismatch`.

```json
{"finding": "unclosed_opened", "seq": 4127, "event_id": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b", "event_type": "query.opened", "age_seconds": 5400}
{"summary": true, "from_seq": 1, "to_seq": 5210, "events": 5210, "anchors": 53, "findings": 1}
```

## 9. `audit-anchor`

Keeps chain hashes where `audit-service` cannot rewrite them. Container `audit-anchor-<cell>`,
image `ifp/audit-anchor` (`services/audit-anchor/`), network `<cell>-anchor`, volume
`<cell>-audit-anchor` at `/anchor`, public keys only, 64 MiB. Setting: `ANCHOR_FILE`
(default `/anchor/anchor.log`). The limit was 32 MiB; on a host without swap that was not
enough for the process, a health check and one `docker exec` at the same moment (measured:
killed at 32 and at 40 MiB with the earlier Python health check; with the bash check the
container peaks at 24 MiB, a FastAPI service of this kind at 42). Only caller: `audit-service` (assertion, audience `audit-anchor`).
It writes no audit event and has no database.

| Method and path | Request | Response | Errors |
|---|---|---|---|
| `POST /v1/anchors` | `{ "seq": 4200, "hash": "<64 hex>", "anchored_at": "2026-12-21T09:16:00Z" }` | 201 `{ "ack": "4200 <64 hex> 2026-12-21T09:16:00Z" }`. The same line is appended to `ANCHOR_FILE` and flushed to disk before the answer. The same `seq` with the same `hash` again: 200 with the same `ack`, nothing appended | 409 `anchor_out_of_order` (`seq` not greater than the last line); 409 `anchor_conflict` (same `seq`, other `hash`); 422 `validation_failed` |
| `GET /v1/anchors?from_seq=<n>&limit=<n>` | - | 200 `{ "items": [ { "seq": 4200, "hash": "<64 hex>", "anchored_at": "..." } ], "next_cursor": null }` | - |
| `GET /healthz`, `GET /readyz` | - | readiness check `anchor_file` (the file can be appended to) | - |

It opens the file in append mode only and never truncates or rewrites it.

## 10. Test plan

`services/audit-service/tests/` must cover:

| # | Case | Expected |
|---|---|---|
| 1 | append three events | `seq` 1, 2, 3; each `hash` recomputes from the formula of 4.1; `prev_hash` of the first is zero bytes |
| 2 | 50 events posted concurrently | no gap, no duplicate `seq`, chain verifies |
| 3 | UPDATE or DELETE on `aud.event` as `audit_writer` | refused by the database (`ifp:append_only`) |
| 4 | an event row changed as a superuser, then `verify` | `chain_broken` at that `seq`, exit code 1 |
| 5 | an event row deleted as a superuser | `seq_gap` |
| 6 | no or bad assertion; assertion of the other cell | 401 / 403 with the codes of `tokens.md` 1.2; a `call.refused` event exists |
| 7 | `projection-builder` writes `restriction.added` | 403 `event_type_not_allowed` |
| 8 | `query.opened` without a session token; with an expired one; with audience missing `audit-service` | 401 `session_missing`, 401 `session_expired`, 403 `session_wrong_audience` |
| 9 | `ids.wall_scope` differs from the token's | 422 `ids_conflict` |
| 10 | closed event with unknown `pair_of`; of another service; closed twice; `session.closed` naming only `session_id`; `query.closed` adding `build_id`; `query.closed` changing `operation` | 422 `pair_not_found` (twice); 409 `pair_already_closed`; 201; 201; 422 `ids_conflict` |
| 11 | closed event sent after the session token expired | 201; ids copied from the opened event |
| 12 | `fields` holding a sentence, a float, a 300-character string | 422 `fields_not_content_free` |
| 13 | payload on an event with a `service:` actor | 422 `payload_needs_subject` |
| 14 | payload over the size limit | 413 `payload_too_large` |
| 15 | same `idempotency_key` twice | one event; same response |
| 16 | payload with two subjects | two share rows; XOR of the shares decrypts; either share alone does not |
| 17 | file an answer with a valid envelope | 201 receipt; `answer.filed` event; `chain_hash` equals the stored hash |
| 18 | envelope with a changed fact; envelope signed by an unknown key; envelope of another session | 422 `envelope_invalid`; nothing filed |
| 19 | a validly signed envelope that no `query.closed` recorded | 422 `envelope_unknown` |
| 20 | citation to a fact that is in no envelope | 422 `citation_unknown` |
| 21 | second answer for the same turn | 409 `answer_already_filed` |
| 22 | owner reopens the answer in the same wall scope | 200; text, envelopes and receipt returned; `answer.reopened` (`stage = released`) written first; `ask-service` can add its own `answer.reopened` |
| 23 | **barrier**: another person's session token; the owner's token in another wall scope | 404 `not_found` both times; no payload decrypted; no `answer.reopened` |
| 24 | **barrier**: `ask-service` assertion without a session token on 5.4 | 401 `session_missing` |
| 25 | erasure with a valid approval | key columns NULL; `erasure.done`; chain still verifies |
| 26 | reopen an answer after erasure of the asker; of a data subject named by its envelope (`client-q2`, `data_subject:ClientContact/CCT-EU-0001`) | 410 `payload_erased` |
| 27 | erasure: approval of kind `restriction_add`; wrong `target.subject_id`; same person twice in the token; expired; used twice | 403 `approval_invalid` (four times); 409 `approval_already_used` |
| 28 | new payload about an erased subject | 201; the payload is unreadable (`readable: false`) |
| 29 | look-up by an agent session; by a steward session without all walls on an event of `eu-m001`; of a public event | 403 `steward_session_required`; 404 `not_found`; 200 with `related_events` and `chain_verified: true` |
| 29a | **barrier**: `stella.steward` (a data steward, `flags.oversight` false) looks up a `restriction.added` event and an `approval.decided` event; lists events of the day; `carl.compliance` does the same | 403 `oversight_session_required` twice; the list holds no `restriction.*` or `approval.*` event; 200 for Carl. The `restriction.added` event Carl sees has `entity_count` and no entity id |
| 30 | anchor after 100 events and after 60 seconds | `aud.anchor` row, line in `anchor.log`, `anchor.written` event; no anchor when only `anchor.written` is new |
| 31 | `audit-anchor` down | events still accepted; `/readyz` 503 with `anchor: false`; anchor written after it returns |
| 32 | `audit-db` down | 503 `audit_unavailable` on every route; nothing lost silently |
| 33 | opened event with no closed event, older than the grace period | `verify` reports `unclosed_opened` |
| 34 | `audit-anchor`: lower `seq`; same `seq` with other hash; caller other than `audit-service` | 409 `anchor_out_of_order`; 409 `anchor_conflict`; 403 `caller_not_allowed` |
| 35 | start | a `release.loaded` event of `audit-service` exists after every start |
| 36 | (branch 45) `query.closed` with `engine`, `engine_version`, `slot_identity`, `seed`, `completion_state`, `steps_reached` and `caps`; then a filed answer citing its envelope; a `caps` object four levels deep | 201; the receipt's `queries` entry holds the same values; 422 `fields_not_content_free` |
| 37 | (branch 45) a receipt of an answer whose envelope was recorded before branch 45 | `queries` entry with `engine` and the other new members null |
| 38 | (branch 46, test project) a steward Cypher query | `query.opened` has `fields.kind` `steward_cypher` and the Cypher text as its `parameters` payload; no field holds query text |

## Choices made here

- One endpoint (`POST /v1/events`) for all event types but four; filing an answer, reopening,
  erasure and anchoring have their own paths because `audit-service` does work for them.
- Identifiers of an event come from the session token when one is sent, and from the opened
  event for a closed event. A closed event needs no session token, so that an expired session
  can never leave an unclosed pair.
- `session.opened` and `session.closed` are a pair; `session-service` closes an expired session
  with `reason_code = expired`.
- Events about restrictions and approvals are shown only to a session with `flags.oversight`;
  `restriction.added` carries a count, not the entities.
- A model's refusal is filed through `POST /v1/answers` with `reason_code = model_refused`.
- `build.requested` is written by `registry-api` for requests made by a service (the first
  builds, rebuilds) and by `query-api` for a request made by a person, so each request has one
  event and a person's request carries the session's ids.
- `answer.reopened` has two writers: `audit-service` records the release, `ask-service` records
  what the person was then shown.
- The `fields` lists of section 6 are a floor, not a fence: writers may add content-free keys.
- `fields` is checked mechanically (no spaces, 200 characters), so free text cannot be put there
  by mistake.
- Data subjects of a payload are named by the writer; `audit-service` always adds the asker.
- Envelopes are stored once, at `query.closed`. Filing an answer verifies each envelope's
  signature and that it is the one recorded, then refers to it.
- The owner check and the wall-scope check on a stored answer are exact equality with the session
  token's `sub` and `wall_scope`; a failure reads as 404.
- Stewards can look up events (metadata), never payloads.
- After an erasure, new payloads about that subject are stored unreadable.
- A broken chain tail at start is reported, not a reason to stop taking events. An unreachable
  anchor does not stop events either.
- No idempotency across restarts: the key is remembered in memory for 120 seconds.
- `audit-anchor` is specified here (section 9) because no separate file was assigned to it.
- (Branch 41, drawing 07) The receipt shows how each envelope was computed (engine, versions,
  slot, seed, caps, steps, complete or stopped), read from the `fields` of `query.closed`; the
  `caps` object stays within the three levels of 4.2. The Cypher text of a steward query is a
  payload of `query.opened`, as SPARQL is (until branch 54).
- (Branch 41) The registry's membership record (the entity ids of each build) is not in the
  audit trail and never in an event: it is kept by `registry-api` as long as this trail keeps the
  build's envelopes (left-out items 1 and 6), so erasure must cover both stores.
