# xregion-broker: totals across the two cells

The broker is the only path between the two cells. It carries **totals** from one cell to the
other, never a single record. It starts with the default start (`docker compose up --build`):
the owner asked for totals across regions, so this is not an optional part. No other question
depends on it: when the broker is down, everything inside one cell still works. Section 12
says where the other contracts carry their half of this path.

Terms used here:

- **Home cell**: the cell whose portal the person is using. **Remote cell**: the other one.
- **Leg**: the remote half of one cross-region question: one aggregate-only session in the
  remote cell, held by the broker for the few minutes the question runs.
- **Aggregate**: a total over a group (a sum, a count, an average), never a single record.
- **Group size**: how many underlying records a total covers.
- **Differencing**: asking for two totals that differ by one record, so that the difference
  reveals that record.

## 1. Purpose

`xregion-broker` is the only component with a network path to both cells. For a person who is
entitled in both, it lets the home cell ask the remote cell for approved totals. No single
record, no walled row and no resident row ever crosses: only signed totals over groups of at
least five.

## 2. Runs as

Copied from `topology.yaml`.

| Item | Value |
|---|---|
| Image | `ifp/xregion-broker` (`services/xregion-broker`, `FROM ifp/python-base`) |
| Exists | once (global), in the default start. `IFP_CELL=global`, `IFP_REGION=GLOBAL` |
| Networks | `eu-xr`, `us-xr` (both internal). Members of `<cell>-xr`: the broker, `ask-service-<cell>`, `query-api-<cell>`, `session-service-<cell>`, `xregion-query-<cell>` |
| Keys | per cell, read-only: `/run/ifp/keys/<cell>/own` (its `assertion.key` for that cell) and `/run/ifp/keys/<cell>/public` (that cell's public keys) |
| Waits for | `keys-init-eu`, `keys-init-us` (completed) |
| Memory limit | 128 MiB |
| Host port | none |
| Disk | none. Read-only root file system; everything it holds is in memory |

Who may call it (allowed-calls list):

| Caller | Credential | For |
|---|---|---|
| `ask-service-<cell>` | assertion + the person's Keycloak token exchanged for the **remote** cell | open and close a leg |
| `query-api-<cell>` (the agents instance) | assertion + the **home** session token | ask for one total; read the remote cell's envelope key |

What it may call:

| Callee | Credential | For |
|---|---|---|
| `session-service-<cell>` | its assertion for that cell + the person's Keycloak token for that cell | `POST /v1/xregion-sessions`, `POST /v1/sessions/{sid}/close` (`session-service.md`, 5.7, 5.9) |
| `xregion-query-<cell>` | its assertion for that cell + that cell's session token (kind `xregion`) | `POST /v1/<contract>/<operation>` (`query-api.md`, section 9) |

It has no path to Keycloak, to any database, to `audit-service`, to an agent, to a language
model, or to any other service.

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_SERVICE`, `IFP_CELL`, `IFP_REGION` | string | `xregion-broker`, `global`, `GLOBAL` | common variables |
| `XR_SESSION_URL_EU`, `XR_SESSION_URL_US` | string | `http://session-service-eu:8000`, `http://session-service-us:8000` | session services |
| `XR_QUERY_URL_EU`, `XR_QUERY_URL_US` | string | `http://xregion-query-eu:8000`, `http://xregion-query-us:8000` | cross-region query instances |
| `XR_KEYS_DIR` | string | `/run/ifp/keys` | holds `<cell>/own` and `<cell>/public` |
| `XR_MAX_QUERIES_PER_LEG` | integer | `3` | totals one leg may fetch (the broker's own, second limit) |
| `XR_MAX_LEGS` | integer | `200` | legs held at once |
| `XR_TIMEOUT_SECONDS` | integer | `30` | time limit of a call to a cell |
| `IFP_LOG_LEVEL` | string | `info` | |

## 4. The flow

Example: `gina.global` (entitled to `eu-m001` and `us-m001`) asks, in the EU portal, a question
that needs a total from the US mandate as well.

```
browser -> portal-eu          POST /api/v1/turns  { ..., "cross_region": {"cell":"us","context_id":"us-m001"} }
portal-eu -> keycloak         two token exchanges: audience ifp-platform-eu, and audience ifp-platform-us
portal-eu -> ask-service-eu   Authorization: Bearer <EU token>
                              X-IFP-Remote-Authorization: Bearer <US token>
ask-service-eu -> session-service-eu     opens the home session (kind agent), as for any turn
ask-service-eu -> xregion-broker         POST /v1/legs   (Bearer <US token>)
   xregion-broker -> session-service-us  POST /v1/xregion-sessions  (Bearer <US token>)
                                         <- session token, kind xregion, aggregate-only
ask-service-eu -> agent                  starts the run (home session token only)
agent -> query-api-eu                    POST /v1/risk/<aggregate operation>/other-region
   query-api-eu -> xregion-broker        POST /v1/aggregate  (Bearer <home session token>)
      xregion-broker -> xregion-query-us POST /v1/risk/<aggregate operation>  (Bearer <US session token>)
                                         <- envelope, kind aggregate, signed by the US cell
   query-api-eu                          verifies the US signature, wraps the totals in an EU envelope
agent -> llm-gateway-eu                  hands in the EU envelope, like any other
ask-service-eu -> xregion-broker         POST /v1/legs/{leg_id}/close   (when the turn ends)
   xregion-broker -> session-service-us  POST /v1/sessions/{sid}/close
```

The five points the review fixed:

| # | Rule | Where it is kept |
|---|---|---|
| 1 | The portal obtains a **second exchanged token**, for the remote cell. A token for one cell is never accepted by the other | `portal.md`, 7.9; `keycloak-realm.md`, 7.4 (audience `ifp-platform-<remote>`, scope `ifp-aud-platform-<remote>`) |
| 2 | **`ask-service`, never the agent**, hands that token to the broker. The agent, the home query API and the gateway never hold a Keycloak token | `POST /v1/legs` accepts `ask-service` only |
| 3 | The cells share **no private key**. Each cell lets the other read only the public key that verifies its cross-region envelopes | `GET /v1/keys/{cell}/envelope` |
| 4 | The **remote** cell enforces the minimum group size and a per-person budget; the broker is not trusted to | `xregion-query` and `session-service` of the remote cell (section 7) |
| 5 | A total, once returned, is **treated as resident in both cells** | the home query API stamps `build.resident = true` on the envelope it makes, so the model-routing rule for resident data applies; the total is stored in the home audit trail under the home cell's rules |

## 5. Credentials and what is checked

### 5.1 Service assertion (every path except health)

Checks 1-8 of `tokens.md`, 1.2, with these particulars:

| Check | Here |
|---|---|
| key | the `kid` is `<cell>.<identity>.assertion`; the broker verifies it with the public keys of **that** cell (`/run/ifp/keys/<cell>/public`). The cell so named is "the caller's cell" below |
| `aud` | `xregion-broker` |
| `cell` | `global` (the broker's own `IFP_CELL`) |
| `iss` | `ask-service` or `query-api`, per path |
| replay | one `jti` store for both cells |

Assertions the broker **makes** carry `iss = xregion-broker`, the called service's identity as
`aud`, the called cell as `cell`, and are signed with `/run/ifp/keys/<called cell>/own/assertion.key`
(`kid` `<called cell>.xregion-broker.assertion`).

### 5.2 The person's Keycloak token (on `POST /v1/legs`)

The broker cannot verify it: it has no path to Keycloak's keys. It checks only that the header
is present and has the form `Bearer <three dot-separated parts>` (else 401 `unauthenticated`),
and passes it, unread, to the remote cell's `session-service`. That service makes every check
of `tokens.md`, 2.5, and decides. The token is dropped as soon as that one call returns. It is
never stored, logged or sent anywhere else.

### 5.3 The home session token (on `POST /v1/aggregate`)

| # | Check | On failure |
|---|---|---|
| 1 | `Authorization: Bearer` present | 401 `session_missing` |
| 2 | signature valid with the caller's cell's `session/session-service.pub`; `typ`, `iss` | 401 `session_invalid` |
| 3 | `nbf`, `exp` | 401 `session_expired` |
| 4 | `cell` equals the caller's cell | 403 `wrong_cell` |
| 5 | `kind` is `agent` and `aud` contains `query-api` | 403 `session_wrong_audience` |
| 6 | a leg exists whose `home_cell` is the caller's cell and whose `home_session_id` is the token's `sid` | 404 `xregion_leg_unknown` |
| 7 | the token's `sub` equals the leg's person (the `sub` of the remote session token), and its `run` equals the leg's `run_id` | 403 `xregion_person_mismatch` |

Check 5 differs from `tokens.md`, 3.3: an agent session's `aud` does not name the broker. The
broker accepts the token only from `query-api` and only for the `sid` a leg was opened for.

### 5.4 What comes back from a cell

| What | Check | On failure |
|---|---|---|
| the remote session token | signature with the remote cell's `session/session-service.pub`; `kind = "xregion"`; `flags.aggregate_only = true`; `cell` = remote cell | 502 `xregion_remote_invalid`; the broker closes the session |
| an envelope | signature with the remote cell's `envelope/xregion-query.pub`; `kind = "aggregate"`; `signer = "xregion-query"`; `cell` = remote cell; `session_id` = the leg's remote `sid` | 502 `xregion_remote_invalid` |

## 6. API

JSON, the shared rules of `README.md`, section 4. Errors of a called cell are passed on
unchanged (same status, same body), so `audit_ref` in such an error is an event of the
**remote** cell's trail. Errors the broker makes itself have `audit_ref: null`.

| Method and path | Caller | Credential |
|---|---|---|
| `POST /v1/legs` | `ask-service` | assertion + remote Keycloak token |
| `POST /v1/legs/{leg_id}/close` | `ask-service` | assertion |
| `POST /v1/aggregate` | `query-api` | assertion + home session token |
| `GET /v1/keys/{cell}/envelope` | `query-api` | assertion |
| `GET /healthz`, `GET /readyz` | anyone on its networks | none |

### 6.1 `POST /v1/legs` - open the remote leg

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `home_cell` | string | yes | `eu` or `us`; must be the caller's cell |
| `remote_cell` | string | yes | the other cell |
| `remote_context_id` | string | yes | the wall scope id in the remote cell |
| `agent` | string | yes | the agent whose projection is read on both sides |
| `home_session_id` | string | yes | `sid` of the home session of this run |
| `run_id` | string | yes | the run id in the home session token |

```json
{
  "home_cell": "eu",
  "remote_cell": "us",
  "remote_context_id": "us-m001",
  "agent": "risk",
  "home_session_id": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
  "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b"
}
```

What happens: (1) checks of 5.1 and 5.2; (2) the body; (3) no leg exists for this
`home_session_id`; (4) `POST /v1/xregion-sessions` at the remote `session-service` with
`{"context_id": "us-m001", "agent": "risk"}` and the person's token; (5) the checks of 5.4;
(6) the leg is kept in memory until the remote session's `expires_at`.

Response 201:

```json
{
  "leg_id": "xrl_4d5e6f708192a3b4c5d6e7f8091a2b3c",
  "home_cell": "eu",
  "remote_cell": "us",
  "remote_region": "US",
  "remote_context_id": "us-m001",
  "remote_session_id": "ses_9f8e7d6c5b4a39281706f5e4d3c2b1a0",
  "remote_audit_ref": "evt_2b3c4d5e6f708192a3b4c5d6e7f80910",
  "expires_at": "2026-12-21T09:25:02Z"
}
```

| Field | Type | Meaning |
|---|---|---|
| `leg_id` | string | `xrl_` + 32 hex |
| `remote_session_id` | string | for the receipt; the session token itself never leaves the broker |
| `remote_audit_ref` | string | id of `session.opened` in the remote cell's trail |
| `expires_at` | string | when the leg ends by itself (the remote session's expiry, at most 600 s) |

Errors:

| Status | Code | When |
|---|---|---|
| 401 | `unauthenticated` | no person's token |
| 422 | `validation_failed` | wrong shape; `home_cell` is not the caller's cell; `remote_cell` equals `home_cell` |
| 409 | `xregion_leg_exists` | a leg is already open for this home session |
| 503 | `xregion_capacity` | `XR_MAX_LEGS` legs are open |
| 502 | `xregion_remote_invalid` | 5.4 |
| 503 | `session_service_unavailable` | the remote session service cannot be reached |
| as returned | from the remote `session-service`: 401 `keycloak_token_invalid`, `keycloak_wrong_audience`; 403 `keycloak_client_not_allowed`, `not_entitled`, `policy_denied`; 429 `xregion_budget_exhausted`; 503 `policy_unavailable`, `audit_unavailable`, `identity_unavailable` | passed on unchanged |

`ask-service` treats any error as: close the home session, refuse the turn with that code.

### 6.2 `POST /v1/legs/{leg_id}/close`

Assertion only, like closing a session: closing must never wait for a fresh person's token.
Only the cell that opened the leg may close it (else 404 `not_found`).

```json
{ "reason": "answer_filed" }
```

`reason`: `answer_filed`, `turn_failed` or `cancelled`. The broker calls
`POST /v1/sessions/{sid}/close` at the remote `session-service` with the same reason, then
forgets the leg. Response 200:

```json
{ "leg_id": "xrl_4d5e6f708192a3b4c5d6e7f8091a2b3c", "closed": true, "remote_closed": true, "queries_used": 1 }
```

`remote_closed` is false when the remote session service could not be reached; the leg is
forgotten anyway and the remote session ends at its expiry. Closing an unknown or already closed
leg of one's own cell answers 200 with `closed: true`, `remote_closed: false`, `queries_used: 0`.

### 6.3 `POST /v1/aggregate` - one total from the remote cell

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `contract` | string | yes | must equal the home session token's `contract` |
| `operation` | string | yes | an operation of that contract whose template has `aggregate: true` |
| `parameters` | object | yes | the operation's parameters, passed to the remote cell unchanged |

```json
{ "contract": "risk", "operation": "sector_exposure_totals", "parameters": { "measure": "market_value" } }
```

(`sector_exposure_totals` is an example name; the aggregate operations are defined in the
agents' contracts.)

What happens: (1) checks of 5.1 and 5.3; (2) `contract` equals the token's `contract`, else 404
`not_found`; (3) the leg has used fewer than `XR_MAX_QUERIES_PER_LEG` totals, else 429
`xregion_budget_exhausted`; (4) `POST /v1/<contract>/<operation>` at the remote `xregion-query`
with `parameters` as the body and the leg's session token; (5) the checks of 5.4; (6) the
envelope is returned, unchanged and not kept.

Response 200:

```json
{
  "leg_id": "xrl_4d5e6f708192a3b4c5d6e7f8091a2b3c",
  "remote_cell": "us",
  "envelope": {
    "body": {
      "envelope_id": "env_7b8c9d0e1f2a4b3c5d6e7f8091a2b3c4",
      "kind": "aggregate",
      "cell": "us",
      "region": "US",
      "signer": "xregion-query",
      "issued_at": "2026-12-21T09:15:20Z",
      "session_id": "ses_9f8e7d6c5b4a39281706f5e4d3c2b1a0",
      "run_id": null,
      "audit_ref": "evt_3c4d5e6f708192a3b4c5d6e7f8091021",
      "operation": { "contract": "risk", "name": "sector_exposure_totals", "template_version": "1.0.0", "surface": "rest" },
      "build": {
        "build_id": "b_8e9f0a1b2c3d4e5f60718293a4b5c6d7",
        "manifest_ref": "sha256:2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f70819",
        "projection": "risk", "wall_scope": "us-m001", "synthetic": true, "resident": true,
        "built_at": "2026-12-21T08:41:30Z"
      },
      "time_pair": { "mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:41:30Z" },
      "versions": {
        "contract": "1.0.0", "ontology": "1.0.0",
        "mapping": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
        "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
        "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22"
      },
      "facts": [
        {
          "fact_id": "env_7b8c9d0e1f2a4b3c5d6e7f8091a2b3c4:1",
          "statement": "The M-US-001 portfolio holds 12 positions in Stand-in Sector A with a total market value of 4150000.00 USD.",
          "subject": { "class": "ifp:Sector", "id": "SEC-A", "label": "Stand-in Sector A" },
          "values": { "sector": "SEC-A", "total_market_value": "4150000.00", "currency": "USD", "group_size": 12 },
          "provenance": {
            "data_product": "reference.fund_holdings", "owner": "reference-data",
            "valid_from": "2026-12-18", "valid_to": null, "known_at": "2026-12-18T18:00:00Z",
            "quality_score": "1.000", "freshness_ok": true, "synthetic": true
          },
          "live": false
        }
      ],
      "withheld": { "items_outside_view": 96, "standing_restriction_notice": false },
      "truncated": false,
      "origin": null
    },
    "sig": { "alg": "EdDSA", "kid": "us.xregion-query.envelope", "value": "<base64url signature>" }
  }
}
```

Errors:

| Status | Code | When |
|---|---|---|
| 401 / 403 | the session codes of 5.3 | |
| 404 | `xregion_leg_unknown` | no leg for this session (never opened, closed, expired, or lost in a restart) |
| 403 | `xregion_person_mismatch` | 5.3, check 7 |
| 404 | `not_found` | `contract` is not the session's contract |
| 422 | `validation_failed` | wrong shape |
| 429 | `xregion_budget_exhausted` | the leg's limit, or the remote cell's own budget |
| 502 | `xregion_remote_invalid` | 5.4 |
| 503 | `xregion_query_unavailable` | the remote query instance cannot be reached |
| as returned | from the remote `xregion-query`: 403 `aggregate_only`; 404 `not_found`; 409 `build_too_stale`; 422 `validation_failed`; 401 `session_closed`; 503 `build_unavailable`, `audit_unavailable`, `policy_unavailable`; 504 `query_timeout` | passed on unchanged |

A total whose every group is below the minimum size comes back as an envelope with `facts: []`.
That is a result, not a refusal; it does not say which groups exist.

### 6.4 `GET /v1/keys/{cell}/envelope`

Gives a cell the one public key of the other cell it needs. `{cell}` must be the cell that is
**not** the caller's (else 404 `not_found`). The broker reads the file
`<cell>/public/envelope/xregion-query.pub`; it serves no other key.

```json
{
  "cell": "us",
  "kid": "us.xregion-query.envelope",
  "alg": "EdDSA",
  "public_key_pem": "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA...\n-----END PUBLIC KEY-----\n",
  "sha256": "5d41c2b7a0e94f3c8b6d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b"
}
```

`sha256` is the hash of the PEM text, for logs and the receipt. The home `query-api` fetches the
key at its first cross-region request and keeps it in memory; it logs the hash (event
`xregion_key_loaded`). If a later answer shows another hash, it refuses every cross-region
request (502 `xregion_remote_invalid`) until it is restarted.

### 6.5 Health

`GET /healthz`: `{"status": "ok", "service": "xregion-broker", "cell": "global"}`.
`GET /readyz` checks: `keys_eu`, `keys_us` (own key and public keys of that cell loaded),
`session_service_eu`, `session_service_us`, `xregion_query_eu`, `xregion_query_us` (`/healthz`
of each).

## 7. What each side does around the broker

The broker is a relay. The barriers are kept by services inside the cells.

**Home cell**

| Service | Does |
|---|---|
| `portal` | second token exchange; sends `X-IFP-Remote-Authorization` to `ask-service` only (`portal.md`, 7.9) |
| `ask-service` | lists `cross_region` choices in the contexts; opens the leg after the home session and before the agent run; closes it when the turn ends, with the session; puts `remote_session_id`, `remote_audit_ref` and the remote cell into the receipt. Never passes the remote token to the agent |
| `query-api` (agents instance) | offers `POST /v1/<contract>/<operation>/other-region` (MCP tool `<operation>__other_region`) for every operation of the contract with `aggregate: true`. Steps 1-8 and 11 of its sequence run as usual (credentials, session open, `query.opened`, parameters, policy); then it calls `POST /v1/aggregate`; verifies the remote signature with the key of 6.4; checks `kind`, `signer`, and that every fact has an integer `values.group_size` of at least `xregion_min_group_size` (`policy/caps.yaml`). If any fact fails this, it refuses the whole result with 502 `xregion_remote_invalid`: the remote cell is the one that drops small groups, so a small group arriving here means the remote cell is not working as agreed. Then it builds and signs its **own** envelope; writes `query.closed`; returns it |
| `llm-gateway` | nothing new: it sees an envelope signed by its own cell's `query-api` |

The envelope the home `query-api` makes:

| Field | Value |
|---|---|
| `kind`, `signer`, `cell`, `region` | `aggregate`, `query-api`, the home cell and region |
| `session_id`, `run_id`, `audit_ref` | of the home session and the home `query.opened` event |
| `operation` | the home operation, `name` = `<operation>/other-region` |
| `build` | the remote envelope's `build`, with `resident` set to **true** whatever the remote value |
| `time_pair`, `versions`, `withheld`, `truncated` | the remote envelope's |
| `facts` | the remote facts, `fact_id` renumbered `<home envelope_id>:<n>` |
| `origin` | `{ "cell": "us", "region": "US", "envelope_id": "<remote envelope_id>", "signer": "xregion-query", "kid": "us.xregion-query.envelope", "audit_ref": "<remote audit_ref>" }`. Null on every other kind (`tokens.md`, 4.3) |

**Remote cell**

| Service | Does |
|---|---|
| `session-service` | `POST /v1/xregion-sessions`: every Keycloak check, entitlement in **this** cell (region and every wall of the context), policy, audit; issues a session with `flags.aggregate_only`. Refuses a person's 21st cross-region session of the day: 429 `xregion_budget_exhausted` |
| `xregion-query` | serves only templates with `aggregate: true`; drops every group below `caps.xregion_min_group_size` (5); at most `caps.xregion_queries_per_session` (3) totals per session, both read from `policy/data.json`; audits `query.opened` / `query.closed` under the person's id |
| `opa` | `ifp/session/allow` and `ifp/query/allow` for kind `xregion` (`opa-policy.md`): caller is `xregion-broker`, request is aggregate-only |

**Against differencing.** A minimum group size alone does not stop a person from isolating one
record with two nearly equal totals. Three limits together do:

1. An aggregate template may take parameters of type `enum` or `boolean` only. There is no free
   filter, no id, no date and no number to vary, so the set of totals a template can produce is
   small and fixed, and each is reviewed when the contract is published.
2. Groups are fixed by the template (for example by sector), never by a caller's list.
3. The remote cell's budget: 20 sessions per person and day, 3 totals per session.

## 8. Audit trail

The broker writes **no** audit event; it has no path to an audit service. Each cell records its
own side, and the two records point at each other through ids only:

| Cell | Event | Written by | Carries |
|---|---|---|---|
| remote | `session.opened` / `session.refused` (kind `xregion`, caller `xregion-broker`) | `session-service` | the person, the wall scope, purpose `cross_region_aggregate` |
| remote | `query.opened`, `query.closed` | `xregion-query` | operation, build, counts; the envelope as encrypted payload |
| remote | `session.closed` | `session-service` | reason |
| home | `query.opened`, `query.closed` | `query-api` | `fields.origin_cell`, `fields.origin_envelope_id`, `fields.origin_audit_ref`; the home envelope as encrypted payload |
| home | `answer.filed` | `ask-service` | the receipt names the remote cell, `remote_session_id`, `remote_audit_ref` |

So the total itself is stored in both trails. That is the meaning of "resident in both cells":
the home cell keeps, erases and restricts it under its own rules.

Broker logs (`README.md`, 4.5): events `leg_opened`, `leg_closed`, `leg_expired`,
`aggregate_relayed`, `remote_refused`, `remote_invalid`; `ids`: `request_id`, `leg_id`,
`home_session_id`, `remote_session_id`; `detail`: cells, contract, operation name, status,
duration. Never a token, a parameter value, a fact or a person's name.

## 9. Data it owns

No table, no file. In memory only:

| What | Held for |
|---|---|
| legs: `leg_id`, cells, `home_session_id`, `run_id`, the person's `sub`, the remote session token, `expires_at`, `queries_used` | until closed or expired |
| seen `jti` values | 70 s |
| public keys of both cells | until restart; `keys.json` is read again on an unknown `kid` |

The person's Keycloak token and every envelope pass through and are not kept.

## 10. Start-up and failure behaviour

Start-up: load both cells' keys; a missing key file stops the process. `/healthz` then answers.

| What fails | Behaviour |
|---|---|
| the broker is not running | `ask-service` cannot reach it: a turn with `cross_region` is refused 503 `xregion_broker_unavailable`. Every other question works |
| the broker restarts | all legs are lost. `POST /v1/aggregate` answers 404 `xregion_leg_unknown`; the home `query-api` passes it on and the agent answers from home facts only, or the turn fails. Remote sessions end at their expiry (at most 600 s) |
| remote `session-service` down | `POST /v1/legs`: 503 `session_service_unavailable`. No leg |
| remote `xregion-query` down | `POST /v1/aggregate`: 503 `xregion_query_unavailable` |
| remote policy or audit down | the remote service's own 503, passed on. Nothing crosses without the remote check and the remote audit record |
| the home cell's services down | not the broker's concern: no request arrives |
| a bad signature or a wrong `kind` from a cell | 502 `xregion_remote_invalid`; logged at level `error`; nothing is passed on |
| a leg is never closed | it ends at `expires_at` |

The broker never retries a call to a cell, never answers from memory, and never falls back to
another operation.

## 11. Test plan

Unit tests (`docker build --target test`) use two test key sets and fake cell services. Stack
tests run with `--profile test`, as `gina.global`, with the cross-region test question of
`demo-world.md`, section 8.

**Happy path**

| # | Case | Expected |
|---|---|---|
| X1 | `POST /v1/legs` from `ask-service-eu` for `us-m001` | remote session opened with the person's token; 201; leg in memory |
| X2 | `POST /v1/aggregate` with the home session | remote `xregion-query` called with the broker's US assertion and the US session token; envelope returned unchanged |
| X3 | `POST /v1/legs/{id}/close` | remote session closed with the same reason; leg gone |
| X4 | `GET /v1/keys/us/envelope` from `query-api-eu` | the US key and its hash |
| X5 | (stack) `gina.global` asks `risk-x1` (`demo-world.md`, section 8) in the EU portal with `us-m001` | the answer cites the home facts (`large` 3, `other` 17) and the remote total (`other` 17); the receipt names the US cell; both trails hold their events |
| X6 | the same from the US portal toward `eu-m001` | works the other way round |

**Each refusal**

| # | Case | Expected |
|---|---|---|
| X10 | assertion signed with a key of neither cell; `cell` not `global`; `aud` wrong; replayed | 401 `assertion_invalid`; 403 `wrong_cell`; 401 `assertion_wrong_audience`; 401 `assertion_replayed` |
| X11 | `POST /v1/legs` from `query-api`; `POST /v1/aggregate` from `ask-service` or an agent identity | 403 `caller_not_allowed` |
| X12 | `POST /v1/legs` without a person's token | 401 `unauthenticated` |
| X13 | `home_cell` not the caller's cell; `remote_cell` = `home_cell` | 422 `validation_failed` |
| X14 | the person's token is the **home** token (audience `ifp-platform-eu`) | the remote 401 `keycloak_wrong_audience`, unchanged |
| X15 | `rob.risk` (no US entitlement) with a valid US-audience token | the remote 403 `not_entitled`, unchanged; no leg |
| X16 | second leg for the same home session | 409 `xregion_leg_exists` |
| X17 | aggregate with a session that has no leg; after close; after expiry; after a restart | 404 `xregion_leg_unknown` |
| X18 | aggregate with a home session of another person or another run for an existing `sid` (forged test token signed with the test key) | 403 `xregion_person_mismatch` |
| X19 | a session token of the other cell; of kind `steward`; expired | 401 `session_invalid`; 403 `session_wrong_audience`; 401 `session_expired` |
| X20 | fourth total on one leg | 429 `xregion_budget_exhausted` |
| X21 | a non-aggregate operation | the remote 403 `aggregate_only`, unchanged |
| X22 | remote returns an envelope with a bad signature, `kind = "graph"`, or another `session_id` | 502 `xregion_remote_invalid` |
| X23 | remote unreachable | 503 `session_service_unavailable` / `xregion_query_unavailable` |
| X24 | `GET /v1/keys/eu/envelope` from `query-api-eu` | 404 `not_found` |

**Each barrier** (stack tests; part of `wall-tests`)

| # | Barrier | Test |
|---|---|---|
| XB1 | no single record crosses | `holding_totals` in `us-m001` has groups of 3 and 17 (planted, `demo-world.md`, 7.3): only the group of 17 reaches the home cell; every fact in the home envelope has `group_size` >= 5; the unit test repeats this with groups of 3 and 7 |
| XB2 | no token of one cell works in the other | the EU exchanged token at `session-service-us`, and the EU session token at `xregion-query-us`: refused |
| XB3 | the agent holds no Keycloak token and no remote session token | the agent's requests and the gateway transcript of X5 are searched for both: none found |
| XB4 | the total is treated as resident | the home envelope has `build.resident = true`; with a hosted key set in the EU cell, X5 is still answered by the local model |
| XB5 | the broker reaches only four services per cell | from inside `xregion-broker`: connections to `query-api`, `audit-service`, `registry-api`, any database, any slot, `keycloak` all fail |
| XB6 | the cells still cannot reach each other | from `query-api-eu`: no connection to any `*-us` service; only the broker answers on `eu-xr` |
| XB7 | the broker keeps nothing | after X5 and a restart of the broker: no file was written (read-only root); a memory-only leg is gone |
| XB8 | budget | the 21st leg of one person in a day is refused by the remote cell (429), whatever the broker does |
| XB9 | a person entitled in one cell only gets nothing | X15; and `cross_region` is empty in that person's contexts |

## 12. Where the other contracts carry this path

This contract needed additions in other files. All of them are now made. The table says where
each one lives, so that a builder of the broker can check the other side.

| File | What it holds for this path |
|---|---|
| `tokens.md`, 2.5 | on `POST /v1/xregion-sessions` the token's `azp` is the **other** cell's portal: any `ifp-portal-*` client is accepted there, and only there |
| `tokens.md`, 3.3 | the broker's exception to check 5 (section 5.3 here) |
| `tokens.md`, 4.3 and 4.6 | envelope body field `origin` (object or null) and its reader rules; the gateway and `ask-service` accept `kind = "aggregate"` from `query-api` |
| `tokens.md`, 8.3 | id prefix `xrl_` |
| `README.md`, 4.2 | header `X-IFP-Remote-Authorization` (portal to `ask-service` only) |
| `session-service.md`, 5.7 | the day budget `caps.xregion_sessions_per_person_per_day` (20), 429 `xregion_budget_exhausted`; the `azp` rule above |
| `query-api.md`, sections 9 and 9.1 | the session budget `caps.xregion_queries_per_session` (3), 429 `xregion_budget_exhausted`; the minimum group size; the home path `POST /v1/<contract>/<operation>/other-region`, the MCP tool, the wrapped envelope (section 7 here) |
| `generated-layout.md`, 4.4 and 7.4 | compiler rule: `aggregate: true` needs a `group_size` column and only `enum` / `boolean` parameters; the tool and path names |
| `policy/caps.yaml` (`generated-layout.md`, 5) | `xregion_min_group_size: 5`, `xregion_sessions_per_person_per_day: 20`, `xregion_queries_per_session: 3`. This file is the one source of the three numbers |
| `ask-service.md`, 5 and 6 | `cross_region` in contexts and turns; opening and closing the leg; receipt fields |
| `agent-runtime.md`, section 7 | the run-start field `cross_region`; when the agent may call an `__other_region` tool |
| `portal.md`, 7.9, and `web.md`, 5.3 | the second token exchange; the switch "Add totals from the other cell" |
| `demo-world.md`, 3 and 8 | the aggregate operation of the demo and the cross-region test question |
| `topology.yaml` | the broker and both `xregion-query` instances start with the default start |

## Choices made here

- A leg is keyed by the home session id. `ask-service` opens it after the home session and
  before the agent run, and closes it with the turn.
- The broker does not verify the person's Keycloak token (it has no keys for it); the remote
  `session-service` does, and nothing happens before its answer.
- An assertion to the broker carries `cell = "global"`; the `kid` prefix tells the broker which
  cell's public keys to use.
- The remote session token stays inside the broker. The home cell learns its id only.
- The home `query-api` verifies the remote signature and re-signs the totals in a home envelope,
  so the gateway and the audit service keep one rule: they accept envelopes of their own cell.
- `build.resident` is forced to true on that envelope: this is how "resident in both cells"
  reaches model routing.
- The other cell's envelope key is fetched through the broker and pinned by its hash for the
  life of the process. Stated limit: the broker could hand over a false key at first use; a
  production set-up would publish the key out of band.
- Three limits against differencing: fixed-choice parameters only, groups fixed by the
  template, and a budget kept by the remote cell (20 sessions a day, 3 totals a session). The
  broker's own limit of 3 totals per leg is a second line, not the control.
- Groups below the minimum size are dropped without a count; an all-dropped total is an empty
  result, not a refusal.
- Closing a leg needs the assertion only.
- Cross-region questions use the latest view only (the remote session's time pair is `latest`).
- No audit events from the broker; the two cells' trails are linked by ids in the receipt.
- After the review: the broker is part of the default start (the owner requires totals across
  regions). The three numbers of the path (minimum group size 5, 20 sessions a day, 3 totals a
  session) have one source, `policy/caps.yaml`; no service has its own setting for them. The
  home `query-api` refuses a remote result that holds a too-small group; it does not trim it.
