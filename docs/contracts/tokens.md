# Tokens, keys and secrets

Every credential the platform uses, exactly. Two people who never talk must be able to build the
two sides of any call from this file.

Terms used here:

- **JWT**: a signed token in three dot-separated parts (header, claims, signature).
- **Claim**: one signed statement inside a token.
- **Identity**: a service's name without the cell suffix (the value of `IFP_SERVICE`), for
  example `query-api`, `agent-risk-m001`, `neo4j-slot-03` (`ontop-slot-03` until branch 54),
  `sys-sample-dashboard`.
- **EdDSA / Ed25519**: the signature scheme used for everything the platform signs itself.
- **base64url**: base64 with `-` and `_`, without `=` padding.
- **Leeway**: 5 seconds of clock difference is tolerated on every time check.

Summary:

| # | Credential | Made by | Checked by | Lifetime | Travels as |
|---|---|---|---|---|---|
| 1 | Service assertion | the calling service, with its own key | the called service | 60 s, one use | header `X-IFP-Assertion` |
| 2 | Keycloak token | Keycloak | `ask-service`, `session-service`, `oversight-service`, `xregion-broker` | 300 s | `Authorization: Bearer` |
| 3 | Session token | `session-service` | query API instances, `llm-gateway`, slot and steward supervisors (Ontop until branch 54; Neo4j from branch 44), `audit-service`, `catalog-api` | 600 s, closed earlier when the answer is filed | `Authorization: Bearer` |
| 4 | Signed envelope | a query API instance | `llm-gateway`, `ask-service`, `audit-service`, `oversight-service` | none (a record) | JSON in bodies |
| 5 | Approval record and approval token | `session-service` | `registry-api`, `audit-service` | token 120 s, one use | header `X-IFP-Approval` |
| 6 | Per-build database credential, and the per-build Neo4j password | `projection-builder` | `serving-db`; the build's Neo4j slot | life of the build | files in volumes |
| 7 | Demo secrets | Compose defaults | databases, Keycloak | fixed | environment variables |

A call never carries both a Keycloak token and a session token: `Authorization` holds one of them,
as the allowed-calls list in `topology.yaml` says.

---

## 1. Service assertion

Proves which service is calling. Every call between services carries one (the only exceptions are
marked `none` in the allowed-calls list).

### 1.1 Format

A JWT signed with the caller's own Ed25519 private key.

Header:

| Field | Value |
|---|---|
| `alg` | `EdDSA` |
| `typ` | `ifp-sa+jwt` |
| `kid` | `<cell>.<identity>.assertion`, for example `eu.ask-service.assertion` |

Claims (all required):

| Claim | Type | Value |
|---|---|---|
| `iss` | string | the caller's identity |
| `aud` | string | the called service's identity. Through `api-door` it is the service behind the door (`session-service` or `systems-query`). For any slot it is that slot's identity: `neo4j-slot-03` for a Neo4j slot, `ontop-slot-03` for an Ontop slot (until branch 54). For a Neo4j steward instance it is that instance's identity, for example `neo4j-steward-b`. |
| `cell` | string | `eu` or `us`: the cell of the called service |
| `iat` | integer | issue time, seconds since 1970 |
| `exp` | integer | `iat + 60` |
| `jti` | string | one-time id: 32 lower-case hex characters (128 random bits) |
| `mth` | string | the HTTP method in upper case |
| `pth` | string | the request path, without the query string |

Example (decoded):

```json
{ "alg": "EdDSA", "typ": "ifp-sa+jwt", "kid": "eu.agent-risk-m001.assertion" }
{
  "iss": "agent-risk-m001",
  "aud": "query-api",
  "cell": "eu",
  "iat": 1797844500,
  "exp": 1797844560,
  "jti": "5f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f",
  "mth": "POST",
  "pth": "/v1/risk/fund_holding_weight"
}
```

Sent as: `X-IFP-Assertion: <the JWT>`. A new assertion is made for every request. For a
server-sent-event stream it is checked once, when the stream opens.

### 1.2 Checks, in this order

| # | Check | On failure |
|---|---|---|
| 1 | header present | 401 `assertion_missing` |
| 2 | well-formed; `alg` is `EdDSA`; `typ` is `ifp-sa+jwt`; `kid` names a known public key; signature valid | 401 `assertion_invalid` |
| 3 | `exp - iat` is at most 60; `iat` not in the future; `exp` not passed (leeway 5 s) | 401 `assertion_expired` |
| 4 | `aud` equals the called service's own identity | 401 `assertion_wrong_audience` |
| 5 | `cell` equals the called service's `IFP_CELL` | 403 `wrong_cell` |
| 6 | `mth` and `pth` equal the request's method and path | 401 `assertion_invalid` |
| 7 | `jti` not seen before (kept in memory for 70 s) | 401 `assertion_replayed` |
| 8 | `iss` is in the allow-list of the route being called | 403 `caller_not_allowed` |

The allow-list of each route comes from the allowed-calls list in `topology.yaml`; each service's
contract names the callers per route. A failed check is logged (event `assertion_refused`, with
`iss`, `aud`, the code) and, on services that can reach `audit-service`, audited as
`call.refused`.

Stated limits:

- `opa-<cell>` does not verify the header (it is a third-party program). Its protection is
  membership of the `control` network plus a built-in rule that refuses every write to its policy
  and data. Callers still send the header.
- Third-party services (`embedding`, `local-llm`, `kafka`, the databases) receive no assertion.

### 1.3 Who has a signing key

One identity = one key pair. Agents: one per container (`agent-research-public`,
`agent-research-rl01`, `agent-risk-m001`, `agent-risk-m002`, `agent-client-m001`,
`agent-client-m002`, `agent-trading-m001`, `agent-ops-public`). Platform: `portal`,
`ask-service`, `session-service`, `registry-api`, `catalog-api`, `query-api`, `steward-query`,
`systems-query`, `xregion-query`, `llm-gateway`, `oversight-service`, `audit-service`,
`projection-builder`, `ingest-batch`, `tick-ingest`, `first-builds`, `xregion-broker`. Systems:
`sys-sample-dashboard`. Tests: `wall-tests` (an identity no allow-list contains).

Services that only verify (no private key): `neo4j-slot-01` ... `neo4j-slot-10`,
`neo4j-steward-a`, `neo4j-steward-b`, `neo4j-steward-allwalls-a`, `neo4j-steward-allwalls-b`
(from branch 44 and 46), `audit-anchor`; and, until branch 54, `ontop-slot-01` ... `ontop-slot-10`,
`ontop-steward`, `ontop-steward-allwalls` (until branch 54). The steward loaders
(`steward-loader-ro`, `steward-loader-allwalls`) call no service and hold no key.

### 1.4 Key files (volume `<cell>-keys`)

Written once by `keys-init-<cell>`; a key that exists is never replaced. Owner uid/gid 10001.
Private files mode `0400`, public files mode `0444`. A service mounts only its own private
folder (at `/run/ifp/keys/own`) and the public folder (at `/run/ifp/keys/public`), both read-only.

```
private/<identity>/assertion.key          Ed25519 private key, PKCS#8 PEM (one per identity in 1.3)
private/session-service/session.key       Ed25519, signs session tokens and approval tokens
private/query-api/envelope.key            Ed25519, signs envelopes
private/steward-query/envelope.key        same, steward instance
private/systems-query/envelope.key        same, systems instance
private/xregion-query/envelope.key        same, cross-region instance
private/audit-service/chain.key           32 random bytes as base64url, one line (audit chain)
private/audit-service/content-hash.key    32 random bytes as base64url (keyed content hashes)
private/audit-service/payload-master.key  32 random bytes as base64url (wraps per-person keys)
private/ask-service/question-hash.key     32 random bytes as base64url
private/llm-gateway/question-hash.key     the SAME value as the line above
private/portal/django-secret.key          64 random characters
private/portal/token-enc.key              32 random bytes as base64url (encrypts stored Keycloak tokens)
public/assertion/<identity>.pub           Ed25519 public key, SubjectPublicKeyInfo PEM
public/session/session-service.pub
public/envelope/query-api.pub  steward-query.pub  systems-query.pub  xregion-query.pub
public/keys.json                          index, written last
```

`public/keys.json`:

```json
{
  "cell": "eu",
  "keys": [
    { "kid": "eu.ask-service.assertion", "use": "assertion", "identity": "ask-service",
      "file": "assertion/ask-service.pub" },
    { "kid": "eu.session-service.session", "use": "session", "identity": "session-service",
      "file": "session/session-service.pub" },
    { "kid": "eu.query-api.envelope", "use": "envelope", "identity": "query-api",
      "file": "envelope/query-api.pub" }
  ]
}
```

Rules:

- `kid` is always `<cell>.<identity>.<use>` with `use` one of `assertion`, `session`, `envelope`.
- Verifiers load `keys.json` at start and read it again (at most once every 5 seconds) when they
  meet an unknown `kid`.
- A registered outside system may bring its own key: if `systems/<system>/public_key.pem` exists
  in the repository, `keys-init` copies it to `public/assertion/sys-<system>.pub` and makes no
  private key for it. The sample system has no such file, so `keys-init` makes its pair.
- `xregion-broker` has one key pair per cell (`private/xregion-broker/assertion.key` in each
  cell's volume) and signs with the key of the cell it is calling.
- The two cells share no key. There is no key rotation in this build; the reset is
  `docker compose down -v`.

---

## 2. The Keycloak token the platform accepts

Keycloak says who a person (or registered system) is and what they are entitled to. Its tokens
stop at four services: `ask-service`, `session-service`, `oversight-service`, `xregion-broker`.
No query API instance, gateway, agent or slot supervisor (Ontop until branch 54, or Neo4j) accepts one.

### 2.1 Addresses and realm

| Item | Value |
|---|---|
| Realm | `ifp` |
| Issuer (`iss` in every token, and what the browser sees) | `http://localhost:8082/realms/ifp` |
| Address containers use | `http://keycloak:8080` (setting `KEYCLOAK_INTERNAL_URL`) |
| Public keys (JWKS) for containers | `http://keycloak:8080/realms/ifp/protocol/openid-connect/certs` |
| Token endpoint for containers | `http://keycloak:8080/realms/ifp/protocol/openid-connect/token` |
| Sign-in page for browsers | `http://localhost:8082/realms/ifp/protocol/openid-connect/auth` |
| Signature | `RS256` |
| Access-token lifetime | 300 seconds |
| Sign-in session | 30 minutes idle, 8 hours at most |

Keycloak runs with `KC_HOSTNAME=http://localhost:8082` and `KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true`:
the issuer is always the browser address, whichever address a container used to fetch the token.
Verifiers therefore compare `iss` with the setting `KEYCLOAK_ISSUER`. Where the public keys
come from depends on the network a verifier sits on:

| Verifier | Fetches the JWKS from | Why |
|---|---|---|
| `session-service-<cell>`, `portal-<cell>` | Keycloak itself: `KEYCLOAK_INTERNAL_URL` + `/realms/ifp/protocol/openid-connect/certs` | they share a network with Keycloak |
| `ask-service-<cell>`, `oversight-service-<cell>` | `session-service-<cell>`: `GET /v1/keycloak/jwks` (`api/session-service.md`, 5.1), with their service assertion | they share no network with Keycloak and have no `KEYCLOAK_INTERNAL_URL` |

The document is the same in both cases. Every verifier keeps it for 10 minutes and reads it again
once when a token names a key id it does not know.

### 2.2 Clients

| Client id | Kind | Used by | Notes |
|---|---|---|---|
| `ifp-portal-eu` | confidential (has a secret) | `portal-eu` | authorization code with PKCE (S256); standard token exchange on; redirect `http://localhost:8080/api/v1/auth/callback`; after sign-out `http://localhost:8080/` |
| `ifp-portal-us` | confidential | `portal-us` | same with port 8081 |
| `ifp-platform-eu` | bearer-only, no sign-in flow | - | exists only as the audience of tokens meant for the EU cell's platform |
| `ifp-platform-us` | bearer-only | - | same for the US cell |
| `sys-sample-dashboard` | confidential, client credentials only | `sample-system-<cell>` | audience mappers add `ifp-platform-eu` and `ifp-platform-us`; a fixed claim `ifp_system = "sample-dashboard"` |

A person's sign-in token has audience `ifp-portal-<cell>` and is NOT accepted by the platform.
Before each call to `ask-service` the portal swaps it (Keycloak standard token exchange,
`grant_type=urn:ietf:params:oauth:grant-type:token-exchange`, `audience=ifp-platform-<cell>`) for
the **exchanged token**, which only that cell's platform accepts.

### 2.3 Claims the platform reads

| Claim | Type | Meaning |
|---|---|---|
| `iss` | string | must equal `KEYCLOAK_ISSUER` |
| `aud` | string or array | must contain `ifp-platform-<cell>` (setting `PLATFORM_AUDIENCE`) |
| `azp` | string | the client that obtained it: `ifp-portal-<cell>` for a person, `sys-<system>` for a system |
| `sub` | string (UUID) | the person's id everywhere in the platform |
| `preferred_username`, `name` | string | display only |
| `auth_time` | integer | when the person last signed in; used for "recent sign-in" checks |
| `exp`, `iat` | integer | lifetime |
| `ifp_groups` | array of strings | the person's Keycloak group paths; carries job roles, regions, mandates and restricted lists |
| `ifp_system` | string | only on system tokens: the registered system id |

Example (a risk analyst, exchanged for the EU cell):

```json
{
  "iss": "http://localhost:8082/realms/ifp",
  "aud": "ifp-platform-eu",
  "azp": "ifp-portal-eu",
  "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
  "preferred_username": "rob.risk",
  "name": "Rob Risk",
  "auth_time": 1797844200,
  "iat": 1797844490,
  "exp": 1797844790,
  "typ": "Bearer",
  "ifp_groups": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"]
}
```

### 2.4 How Keycloak groups become entitlements

Everything a person may do is group membership. No user attribute carries an entitlement.

| Group path | Becomes | Example |
|---|---|---|
| `/roles/<job-role>` | job role | `/roles/risk-analyst` |
| `/regions/<REGION>` | region the person may work in | `/regions/EU` |
| `/mandates/<mandate id>` | a wall the person is inside | `/mandates/M-EU-001` |
| `/restricted-lists/<list id>` | a wall the person is inside | `/restricted-lists/RL-EU-01` |

Job roles: `research-analyst`, `risk-analyst`, `client-manager`, `trader`, `ops-analyst`,
`data-steward`, `compliance-officer`.

One mapper puts them in the token: client scope `ifp-entitlements` (a default scope of both portal
clients) with one mapper of type **Group Membership**, token claim name `ifp_groups`, full group
path ON, in the access token ON, in the ID token OFF, in userinfo OFF.

`ifp_common.keycloak.entitlements_from_claims` turns the claim into:

```json
{ "roles": ["risk-analyst"], "regions": ["EU"],
  "mandates": ["M-EU-001", "M-EU-002"], "restricted_lists": [],
  "walls": ["M-EU-001", "M-EU-002"] }
```

Paths with any other prefix are ignored. A missing `ifp_groups` claim means no entitlement at all.
A wall counts in a cell only if `policy/walls.yaml` registers it for that cell.

### 2.5 Checks and failures

| Check | On failure |
|---|---|
| `Authorization: Bearer` present | 401 `unauthenticated` |
| signature valid against the JWKS (cached 10 minutes; fetched again on an unknown key id); `iss`; `exp` | 401 `keycloak_token_invalid` |
| `aud` contains this cell's `PLATFORM_AUDIENCE` | 401 `keycloak_wrong_audience` |
| `azp` is `ifp-portal-<cell>` (this cell's portal) or a registered `sys-<system>` client. One exception: on `POST /v1/xregion-sessions` of `session-service` the token was exchanged by the OTHER cell's portal, so `azp` may be any `ifp-portal-<cell>` client of the realm; `aud` must still contain this cell's `PLATFORM_AUDIENCE` | 403 `keycloak_client_not_allowed` |
| for a system: `ifp_system` present and the assertion's `iss` equals `sys-<ifp_system>` | 403 `system_key_mismatch` |
| where a recent sign-in is required (section 5): `now - auth_time` at most 900 s | 403 `fresh_sign_in_required` |
| Keycloak's keys cannot be fetched and none are cached | 503 `identity_unavailable` |

A change of entitlement in Keycloak takes effect at the next token refresh: at most 300 seconds.

---

## 3. Session token

The platform's own token. It binds one person or system, one caller, ONE wall scope, one region
and one purpose, for one run. Only `session-service-<cell>` issues it.

### 3.1 Format (the audience `ontop-slot` of the example: until branch 54)

A JWT signed with `private/session-service/session.key`.
Header: `{ "alg": "EdDSA", "typ": "ifp-session+jwt", "kid": "<cell>.session-service.session" }`.

| Claim | Type | Meaning |
|---|---|---|
| `iss` | string | `session-service` |
| `cell` | string | `eu` or `us` |
| `region` | string | `EU` or `US` |
| `aud` | array of strings | the audience names that accept this token (3.2) |
| `sid` | string | session id, `ses_` + 32 hex |
| `jti` | string | equal to `sid` |
| `kind` | string | `agent`, `steward`, `system`, `build_test` or `xregion` |
| `sub` | string | `person:<Keycloak sub>`, `system:<system id>` or `service:projection-builder` |
| `sub_type` | string | `person`, `system` or `service` |
| `roles` | array of strings | the person's job roles; `[]` otherwise |
| `agent` | string or null | agent id (`research`, `risk`, `client`, `trading`, `ops`); null when no agent is involved |
| `projection` | string or null | the projection whose builds this session reads; for an agent it equals `agent`; for a system it is the projection its contract reuses; null for `steward` |
| `contract` | string | the semantic contract in force (`risk`, `sys-sample-dashboard`, `steward`, ...) |
| `holder` | string or null | the identity of the untrusted container allowed to present this token: `agent-risk-m001`, `sys-sample-dashboard`; null when none may |
| `wall_scope` | string | exactly ONE named wall scope id, for example `eu-m001` |
| `walls` | array of strings | the walls of that scope, sorted; `[]` means "behind no wall only" |
| `all_walls` | boolean | true only for an approved all-walls steward session |
| `purpose` | string | one id from `policy/purposes.yaml` |
| `run` | string or null | run id, `run_` + 32 hex |
| `cnv` | string or null | conversation id, `cnv_` + 32 hex |
| `trn` | string or null | turn id, `trn_` + 32 hex |
| `qh` | string or null | keyed hash of the question (3.4) |
| `tp` | object | the time pair: `{ "mode": "latest" }` or `{ "mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z" }` |
| `flags` | object | `steward` (boolean), `oversight` (boolean: true only in a `steward` session of a person whose role has `oversight: true` in `role_agents`, that is a compliance officer), `aggregate_only` (boolean), `all_walls_basis` (null, `"approval"` or `"compliance_role"`), `approval_id` (string or null), `all_walls_exp` (integer or null) |
| `pdi` | string | the policy decision id `opa` returned when the session was granted |
| `iat`, `nbf`, `exp` | integer | `exp = iat + 600` (`build_test`: `iat + 900`); never later than `flags.all_walls_exp` |

Example (a person's turn through the Risk agent):

```json
{
  "iss": "session-service", "cell": "eu", "region": "EU",
  "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
  "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "jti": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
  "kind": "agent",
  "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
  "roles": ["risk-analyst"],
  "agent": "risk", "projection": "risk", "contract": "risk",
  "holder": "agent-risk-m001",
  "wall_scope": "eu-m001", "walls": ["M-EU-001"], "all_walls": false,
  "purpose": "risk_oversight",
  "run": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  "cnv": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "trn": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "qh": "p3Yk0n1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aS7c",
  "tp": { "mode": "latest" },
  "flags": { "steward": false, "oversight": false, "aggregate_only": false,
             "all_walls_basis": null, "approval_id": null, "all_walls_exp": null },
  "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d",
  "iat": 1797844500, "nbf": 1797844500, "exp": 1797845100
}
```

### 3.2 Kinds: who asks, who accepts

| `kind` | Asked for by (credential) | `sub_type` | `aud` | `holder` |
|---|---|---|---|---|
| `agent` | `ask-service` (assertion + the person's exchanged Keycloak token) | person | `query-api`, `llm-gateway`, `ontop-slot` (`graph-slot` from branch 54), `catalog-api`, `audit-service` | the agent container, `agent-<agent>-<scope>` |
| `steward` | `oversight-service` (assertion + the person's exchanged Keycloak token) | person | `steward-query`, `ontop-steward` (until branch 54), `neo4j-steward` (from branch 46), `catalog-api`, `audit-service`; plus `ontop-steward-allwalls` (until branch 54) and `neo4j-steward-allwalls` (from branch 46) only when `all_walls` is true | null |
| `system` | the system itself through `api-door` (its assertion + its Keycloak client-credentials token) | system | `systems-query`, `ontop-slot` (`graph-slot` from branch 54), `catalog-api`, `audit-service` | `sys-<system>` |
| `build_test` | `projection-builder` (assertion) | service | `ontop-slot` (`graph-slot` from branch 54) | null |
| `xregion` | `xregion-broker` (assertion + the person's Keycloak token exchanged for this cell) | person | `xregion-query`, `ontop-slot` (`graph-slot` from branch 54), `audit-service` | null; `flags.aggregate_only` is true |

Audience names: every service uses its own identity, except that all slots share one session
audience and the two instances of a steward copy share one.

| Who accepts | Assertion audience (`aud` of 1.1) | Session audience (`aud` here) |
|---|---|---|
| Ontop slots, until branch 54 | the slot's identity, `ontop-slot-<nn>` | `ontop-slot` |
| Neo4j slots (from branch 44; the first live build in 47) | the slot's identity, `neo4j-slot-<nn>` | `ontop-slot` until branch 54; from branch 54 `graph-slot`, and `ontop-slot` as well for one token lifetime after `session-service` switches (600 s; 900 s for `build_test`), then refused |
| Ontop steward endpoints, until branch 54 | `ontop-steward`, `ontop-steward-allwalls` | the same names |
| Neo4j steward instances (from branch 46) | `neo4j-steward-a`, `neo4j-steward-b`, `neo4j-steward-allwalls-a`, `neo4j-steward-allwalls-b` | `neo4j-steward` (both `a` and `b`); `neo4j-steward-allwalls` (both, only in an all-walls session) |

So during the migration one `agent`, `system`, `build_test` or `xregion` token is accepted by
the build's slot on either engine; nothing about the token changes when an agent switches. The
cut-over to `graph-slot` happens once, in branch 54, when no Ontop slot is left. A Neo4j
supervisor before branch 54 accepts `ontop-slot` only. From branch 54 it accepts `graph-slot`
always, and a token carrying only `ontop-slot` (from branch 54) only if its `exp` is at most 900
seconds after the supervisor's own start: a token issued by the old `session-service` before the switch lives out
its lifetime, a new one cannot carry the old name. No setting holds a date.

Rules `session-service` applies before it signs (each refusal is audited as `session.refused`):

1. Exactly one wall scope, taken by id from `policy/wall_scopes.yaml`. A token never names two.
2. For a person: every wall of the scope is among the person's walls (section 2.4), the scope's
   region is among the person's regions, and the scope belongs to this cell. Otherwise
   403 `not_entitled`.
3. `opa` confirms, with separately written rules: "scope within entitlements" and "this role may
   use this agent for this purpose in this region". No answer or a "no": 403 `policy_denied`
   (503 `policy_unavailable` when `opa` cannot be reached).
4. For `kind = system`: the scope is the cell's "no wall" scope (`<cell>-public`), nothing else.
5. For `all_walls`: `wall_scope` is `<cell>-all`, `walls` is `[]`, and section 5 is satisfied.
6. `audit-service` has recorded `session.opened`. If it cannot: 503 `audit_unavailable`.

### 3.3 Checks by every service that accepts it

| # | Check | On failure |
|---|---|---|
| 1 | `Authorization: Bearer` present | 401 `session_missing` |
| 2 | signature valid with `public/session/session-service.pub`; `typ` is `ifp-session+jwt`; `iss` is `session-service` | 401 `session_invalid` |
| 3 | `nbf`, `exp` (leeway 5 s) | 401 `session_expired` |
| 4 | `cell` equals own `IFP_CELL` | 403 `wrong_cell` |
| 5 | `aud` contains own audience name | 403 `session_wrong_audience` |
| 6 | if the assertion's `iss` starts with `agent-` or `sys-`: it equals `holder` | 403 `session_holder_mismatch` |
| 7 | query API instances and `llm-gateway` only: the session is still open, asked from `session-service` on every request, never cached | 401 `session_closed`; 503 `session_state_unavailable` if it cannot be asked |
| 8 | slot supervisors (Ontop until branch 54, Neo4j slot mode): `projection`, `wall_scope` and `region` equal the slot's assignment; `kind` is not `steward` | 403 `slot_assignment_mismatch` |
| 9 | steward supervisors (`ontop-steward` until branch 54; Neo4j mode `steward`, `neo4j-steward-a` and `-b`): `kind` is `steward` and `flags.steward` is true | 403 `steward_session_required` |
| 10 | all-walls steward supervisors (`ontop-steward-allwalls` until branch 54; Neo4j mode `steward-allwalls`, `neo4j-steward-allwalls-a` and `-b`): as 9, and `all_walls` is true, `flags.all_walls_basis` is not null, `flags.all_walls_exp` is in the future, and `flags.approval_id` is not null when the basis is `approval` | 403 `all_walls_not_approved` |

Wall scope, region, agent and projection are always read from the token, never from a request
parameter.

Two additions to the table:

- **`flags.oversight`.** `audit-service` and `steward-query` require it, besides `flags.steward`,
  for everything that names restricted entities or approvals: the restriction list
  (`api/query-api.md`, 8.1) and the look-up of `restriction.*` and `approval.*` events
  (`api/audit-service.md`, 5.5). Without it: 403 `oversight_session_required`.
- **`xregion-broker` and check 5.** No session token names the broker in `aud`. The broker
  accepts an `agent` session token only from `query-api`, checks that `aud` contains
  `query-api`, and only for the session a leg was opened for (`api/xregion-broker.md`, 5.3).
  This is the one stated exception to check 5.

A session is **closed** by `ask-service` as soon as the answer is filed with `audit-service`, or
when the turn fails or is cancelled. `session-service` keeps the closed state; from then on check
7 refuses the token even though `exp` has not passed.

### 3.4 Keyed question hash (`qh`)

`qh = base64url( HMAC-SHA256( question-hash key, UTF-8 bytes of the question text after Unicode
NFC normalisation and trimming of leading and trailing white space ) )`.

`ask-service` computes it and sends it to `session-service` when it asks for the token.
`llm-gateway` computes it again from the question text it receives when the run is opened and
refuses the run on a difference: 409 `question_mismatch`. Only these two services hold the key.

---

## 4. Signed envelope

One result of a query API instance, with its provenance, signed. It is the only form in which
data may reach a model or a person.

### 4.1 Canonical JSON

The bytes that are signed are the canonical form of `body`:

1. UTF-8, no byte-order mark.
2. Object keys sorted by Unicode code point; no white space between tokens (separators `,` and
   `:`); non-ASCII characters written as themselves, not escaped.
3. Only strings, integers, booleans, null, arrays and objects. **No floating-point numbers**:
   every decimal value is a string (`"4.2"`).
4. Timestamps are strings in UTC with seconds, `2026-12-21T09:15:02Z`. Dates are `YYYY-MM-DD`.

In Python: `json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`
after checking rule 3. This is what `ifp_common.envelope.canonical_json` does.

### 4.2 Wire form

```json
{
  "body": { ... },
  "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope", "value": "<base64url signature>" }
}
```

`sig.value = base64url( Ed25519-sign( envelope key, canonical_json(body) ) )`.

### 4.3 Body fields

| Field | Type | Meaning |
|---|---|---|
| `envelope_id` | string | `env_` + 32 hex |
| `kind` | string | `graph` (a look-up template result), `traversal` (a traversal: reach or paths of unknown depth), `algorithm` (an algorithm: communities, paths by GDS, similarity), `search` (vector search), `series`, `live` (latest tick value), `catalog`, `aggregate` (cross-region totals). `traversal` and `algorithm` come from a Neo4j slot only (from branch 45 on fixtures, from branch 47 on live builds) |
| `cell`, `region` | string | where it was made |
| `signer` | string | identity of the signing instance: `query-api`, `steward-query`, `systems-query`, `xregion-query` |
| `issued_at` | string | timestamp |
| `session_id` | string | the `sid` of the session token used |
| `run_id` | string or null | the token's `run` |
| `audit_ref` | string | id of the `query.opened` audit event, `evt_` + 32 hex |
| `operation` | object | `contract`, `name`, `template_version`, `surface` (`rest` or `mcp`) |
| `build` | object or null | `build_id`, `manifest_ref` (`sha256:` + hex of the build manifest), `projection`, `wall_scope`, `synthetic` (boolean), `resident` (boolean: the build holds rows whose residency is not `GLOBAL`), `built_at` (the build's `published_at`). Null for `kind = catalog`: a catalog look-up reads no build. |
| `time_pair` | object | `mode`, `as_of`, `known_at`: the time pair of the build that answered |
| `versions` | object | `contract`, `ontology` (version strings), `mapping`, `policy`, `release` (each `sha256:` + hex, from `generated/release.json`) |
| `facts` | array | the facts (4.4); may be empty |
| `withheld` | object | `items_outside_view` (integer: the build's standing count, never per answer), `standing_restriction_notice` (boolean: a restriction was added or removed in this cell after the build was made) |
| `truncated` | boolean | true if the template's row limit cut the result |
| `completion` | object or null | null, except for `kind = traversal`: `state` (`complete` or `stopped`), `reason` (null, `budget` or `node_cap`), `steps_reached` (integer: the levels the traversal finished). A stopped traversal is a whole answer about the levels done; its last fact says "Stopped at the budget, N steps reached." (`api/query-api.md`, 4.3) |
| `engine` | object or null | null for an operation that used no slot (platform operations, `catalog`, a total from the other cell keeps the other cell's). Otherwise `name` (`ontop` until branch 54, or `neo4j`), `version` (`5.5.0`; `5.26.35`), `gds` (null, or `2.13.16`), `slot` (the slot or steward instance identity that answered), `seed` (null, or the FastRP seed of the build's load, 42) |
| `origin` | object or null | null, except in an envelope that carries a total from the other cell (`kind = aggregate`, `signer = query-api`). Then: `cell`, `region`, `envelope_id` (of the other cell's envelope), `signer` (`xregion-query`), `kid` (the other cell's envelope key id), `audit_ref` (the `query.opened` event in the other cell's trail). The field is always present |

Three rules every reader of an envelope follows:

- **`build` is null** (kind `catalog`): there is no build to compare. Checks that compare
  `build.wall_scope` or `build.projection` with a session are skipped; the envelope is accepted
  on its signature, `signer`, `cell` and session.
- **`origin` is not null** (a total from the other cell): `build` describes the OTHER cell's
  build, with `resident` forced to true, so its `wall_scope` and `projection` are not compared
  with the home session either. The envelope is accepted on its signature, `signer`
  (`query-api`), `cell`, `session_id` and `run_id`.
- In every other case `build.wall_scope` equals the wall scope of the session that made it.

### 4.4 A fact

| Field | Type | Meaning |
|---|---|---|
| `fact_id` | string | `<envelope_id>:<n>`, n from 1. Citations point at this id. |
| `statement` | string | one plain sentence composed by the query API from the template's statement pattern. Never written by a model. |
| `subject` | object | `class` (ontology term, for example `ifp:Holding`), `id`, `label` |
| `values` | object | the result row: column name to value (strings, integers, booleans, null) |
| `provenance` | object | `data_product`, `owner`, `valid_from`, `valid_to` (null = still valid), `known_at`, `quality_score` (string, 0-1, or null when the data product has no quality score yet), `freshness_ok` (boolean), `synthetic` (boolean), `walls` (null, or for a fact marked `derived` the sorted union of the walls of every node and relationship it was computed from) |
| `live` | boolean | true only for a latest tick value |
| `marks` | array of strings | `[]` for an ordinary fact; `["derived"]` for a value computed at question time from several nodes (a reach, a path, a community, a neighbour similarity); `["derived", "model-derived"]` for a similarity by FastRP embedding, which cites only the two nodes it compares. Set by the query API from the compiled template, never by a model |

Envelopes made before branch 45 have no `completion`, `engine`, `marks` or `provenance.walls`. A
reader treats a missing `completion` and `engine` as null, a missing `marks` as `[]` and a
missing `walls` as null; the signature covers the body as stored, so nothing is added to a stored
envelope.

Two kinds of fact leave parts of this empty. A fact of an aggregate operation (a total,
`generated-layout.md`, 4.4) names no entity and no record: `subject.class` and `subject.id` are
null, `subject.label` names the group, and in `provenance` the fields `data_product`, `owner`,
`valid_from`, `valid_to`, `known_at` and `quality_score` are null, while `freshness_ok` and
`synthetic` describe the whole build. A row of a steward query has a subject of three nulls
(`api/query-api.md`, section 8).

### 4.5 Complete example

```json
{
  "body": {
    "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e",
    "kind": "graph",
    "cell": "eu",
    "region": "EU",
    "signer": "query-api",
    "issued_at": "2026-12-21T09:15:02Z",
    "session_id": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
    "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
    "audit_ref": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
    "operation": { "contract": "risk", "name": "fund_holding_weight",
                   "template_version": "1.0.0", "surface": "rest" },
    "build": {
      "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
      "manifest_ref": "sha256:1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
      "projection": "risk",
      "wall_scope": "eu-m001",
      "synthetic": true,
      "resident": true,
      "built_at": "2026-12-21T08:40:11Z"
    },
    "time_pair": { "mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z" },
    "versions": {
      "contract": "1.0.0",
      "ontology": "1.0.0",
      "mapping": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
      "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
      "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22"
    },
    "facts": [
      {
        "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1",
        "statement": "Aurora Global Equity Fund holds Cobalt Semiconductors Inc ordinary shares at a weight of 4.5%.",
        "subject": { "class": "ifp:Holding", "id": "HLD-PRT-FND-GL-0001-INS-GL-0003",
                     "label": "Aurora Global Equity Fund / Cobalt Semiconductors Inc" },
        "values": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003", "weight_pct": "4.5" },
        "provenance": {
          "data_product": "reference.fund_holdings",
          "owner": "reference-data",
          "valid_from": "2026-09-30",
          "valid_to": null,
          "known_at": "2026-09-30T18:00:00Z",
          "quality_score": "1.000",
          "freshness_ok": true,
          "synthetic": true
        },
        "live": false
      }
    ],
    "withheld": { "items_outside_view": 117, "standing_restriction_notice": false },
    "truncated": false,
    "origin": null
  },
  "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
           "value": "Zm9yLWlsbHVzdHJhdGlvbi1vbmx5LW5vdC1hLXJlYWwtc2lnbmF0dXJlLXZhbHVlLXBhZGRlZC10by02NC1ieXRlcw" }
}
```

The example above is an envelope as made until branch 45. From branch 45 the same answer also
carries `"completion": null`, `"engine"` (until branch 54 `{ "name": "ontop", "version": "5.5.0",
"gds": null, "slot": "ontop-slot-03", "seed": null }` until branch 54; on Neo4j `{ "name": "neo4j",
"version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-03", "seed": 42 }`), `"marks": []` and
`"walls": null` in each fact's `provenance`.

A traversal (shortened: only the fields that differ from the example are shown; the operation is
illustrative, the real ones come with branch 48):

```json
{
  "kind": "traversal",
  "operation": { "contract": "research", "name": "supply_reach",
                 "template_version": "1.0.0", "surface": "mcp" },
  "engine": { "name": "neo4j", "version": "5.26.35", "gds": "2.13.16",
              "slot": "neo4j-slot-01", "seed": 42 },
  "completion": { "state": "stopped", "reason": "budget", "steps_reached": 3 },
  "facts": [
    { "fact_id": "env_7b2d4f6a8c0e4a1b3c5d7e9f0a2b4c6d:1",
      "statement": "Meridian Power SA reaches Cobalt Semiconductors Inc in 2 supply steps.",
      "subject": { "class": "ifp:Issuer", "id": "ISS-GL-0007", "label": "Cobalt Semiconductors Inc" },
      "values": { "start": "ISS-GL-0019", "issuer": "ISS-GL-0007", "steps": 2 },
      "provenance": { "data_product": null, "owner": null, "valid_from": null, "valid_to": null,
                      "known_at": null, "quality_score": null, "freshness_ok": true,
                      "synthetic": true, "walls": [] },
      "live": false, "marks": ["derived"] },
    { "fact_id": "env_7b2d4f6a8c0e4a1b3c5d7e9f0a2b4c6d:2",
      "statement": "Stopped at the budget, 3 steps reached.",
      "subject": { "class": null, "id": null, "label": null },
      "values": {}, "provenance": { "data_product": null, "owner": null, "valid_from": null,
                      "valid_to": null, "known_at": null, "quality_score": null,
                      "freshness_ok": true, "synthetic": true, "walls": null },
      "live": false, "marks": [] }
  ]
}
```

(The ids and names are illustrative; the expected answers of the real operation are fixed in
`agents/research/questions.yaml` by branch 48.)

### 4.6 Who checks, and what happens on failure

| Checker | Checks | On failure |
|---|---|---|
| `llm-gateway`, for every envelope an agent hands back | signature; `signer` is `query-api` (every `kind`, `aggregate` included: a total from the other cell arrives re-signed by this cell's `query-api`, with `origin` set); `cell`; `session_id` equals the session token's `sid`; `run_id` equals the token's `run`; not handed in before in this run | 422 `envelope_invalid` (bad signature or shape), 403 `envelope_foreign_session`, 409 `envelope_duplicate`. The envelope is not added to the transcript. |
| `llm-gateway`, routing | `build.synthetic` and `build.resident` of every envelope in the run, with the session's walls, decide which model route is permitted | 403 `no_model_permitted` |
| `ask-service`, before the answer is released | signature and `session_id` of every envelope in the gateway's transcript; every citation in the answer points at a `fact_id` in them | the item is dropped and counted; the turn is marked "evidence incomplete" |
| `audit-service`, when an answer is filed | signature of every envelope filed with it | 422 `envelope_invalid`; the answer is not filed |
| `oversight-service` | signature; `signer` is `steward-query` | 422 `envelope_invalid` |

The gateway sends a model only the `body` (without `sig`), in the same form on every step. A
registered system may verify an envelope with `public/envelope/systems-query.pub`, which
`systems-query` also serves (see its contract).

---

## 5. Approval record (two-person actions)

Some actions need two different people. `session-service` keeps the record (table `ses.approval`
in `data-model.md`), checks both people's Keycloak tokens itself, and is the only signer.

### 5.1 Which actions

| `kind` | Who may request | Who may approve | Result |
|---|---|---|---|
| `all_walls_session` | a `data-steward` | a `compliance-officer` | for 1800 s the steward may open steward sessions with `all_walls = true`, `flags.all_walls_basis = "approval"` |
| `restriction_add` | a `compliance-officer` | a different `compliance-officer` | one approval token for `registry-api` |
| `restriction_remove` | a `compliance-officer` | a different `compliance-officer` | one approval token for `registry-api` |
| `erasure` | a `compliance-officer` | a different `compliance-officer` | one approval token for `audit-service` |

A `compliance-officer` may open an all-walls steward session without a second person (the owner's
answer: named compliance roles see across walls). Such a session carries
`flags.all_walls_basis = "compliance_role"`, `flags.approval_id = null`, is limited to 1800 s per
window and is audited like any other.

Rules checked by `session-service` (each failure is audited as `approval.refused`):

| Rule | On failure |
|---|---|
| requester and approver hold the roles in the table (from their own Keycloak tokens) | 403 `not_entitled` |
| requester's `sub` differs from approver's `sub` | 403 `same_person` |
| each person's `now - auth_time` is at most 900 s when they act (setting `APPROVAL_MAX_AUTH_AGE_SECONDS`) | 403 `fresh_sign_in_required` |
| the record is `pending` and not older than 1800 s | 409 `approval_not_pending` / 410 `approval_expired` |
| both people are entitled to this cell's region | 403 `not_entitled` |

### 5.2 Record fields

| Field | Type | Meaning |
|---|---|---|
| `approval_id` | string | `apr_` + 32 hex |
| `kind` | string | as in 5.1 |
| `cell` | string | `eu` or `us` |
| `status` | string | `pending`, `approved`, `rejected`, `cancelled`, `expired`, `used` |
| `requested_by` | string | Keycloak `sub` of the requester |
| `requested_at` | timestamp | |
| `request_auth_time` | timestamp | the requester's `auth_time` |
| `target` | object | what the action touches (below); content-free ids only |
| `reason_code` | string | one of `inside_information`, `client_instruction`, `regulatory_request`, `data_subject_request`, `investigation`, `correction` |
| `decided_by` | string or null | Keycloak `sub` of the approver (or rejecter) |
| `decided_at` | timestamp or null | |
| `decision_auth_time` | timestamp or null | the approver's `auth_time` |
| `valid_until` | timestamp or null | `all_walls_session`: `decided_at + 1800 s`; others: `decided_at + 600 s` (time left to use it) |
| `used_at` | timestamp or null | when the approval token was issued (one use) |

`target` by kind: `all_walls_session` -> `{}`; `restriction_add` -> `{ "entities": [ { "class":
"ifp:Issuer", "id": "ISS-GL-0042" } ] }`; `restriction_remove` -> `{ "restriction_id": "rst_..." }`;
`erasure` -> `{ "subject_id": "person:<sub>" }`.

Example:

```json
{
  "approval_id": "apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a",
  "kind": "restriction_add",
  "cell": "eu",
  "status": "approved",
  "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
  "requested_at": "2026-12-21T10:02:11Z",
  "request_auth_time": "2026-12-21T09:58:40Z",
  "target": { "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                            { "class": "ifp:Instrument", "id": "INS-GL-0042" } ] },
  "reason_code": "inside_information",
  "decided_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
  "decided_at": "2026-12-21T10:05:47Z",
  "decision_auth_time": "2026-12-21T10:04:02Z",
  "valid_until": "2026-12-21T10:15:47Z",
  "used_at": null
}
```

### 5.3 Approval token

For `restriction_add`, `restriction_remove` and `erasure`, `session-service` issues the approval
token once, to `oversight-service`, and sets the record to `used`. `oversight-service` passes it
on in the header `X-IFP-Approval`.

A JWT signed with the session key. Header `typ`: `ifp-approval+jwt`. Claims:

| Claim | Value |
|---|---|
| `iss` | `session-service` |
| `cell` | `eu` or `us` |
| `aud` | `registry-api` (restrictions) or `audit-service` (erasure) |
| `apr` | the approval id (also `jti`) |
| `kind` | as in 5.1 |
| `requested_by`, `approved_by` | the two Keycloak `sub` values |
| `target` | as in the record |
| `reason_code` | as in the record |
| `iat`, `exp` | `exp = iat + 120` |

The executing service checks: signature, `typ`, `cell`, `aud`, `exp`, `requested_by` differs
from `approved_by`, `kind` and `target` match the action asked for, and that it has not executed
this `apr` before (it stores the id with the change). On failure: 403 `approval_invalid`, or
409 `approval_already_used`. Nothing is changed.

For `all_walls_session` there is no approval token: the approval shows in the session token
(`flags.approval_id`, `flags.all_walls_exp = valid_until`), which the all-walls steward supervisor
checks (3.3, check 10): `ontop-steward-allwalls` until branch 54, and the Neo4j instances
`neo4j-steward-allwalls-a` and `-b` from branch 46.

---

## 6. Per-build credentials

Each build has its own database role on its staging schema, made when the build is published and
dropped when it is retired. From branch 44 a build served by a Neo4j slot also has its own Neo4j
password (6.1). The staging schema and its reader stay permanently (drawing 07): on the engine
`neo4j` the query API still reads the build's staging tables as the reader for the SQL identity
probe, vectors, series slices, the deny expansion and the algorithm lock.

| Item | Value |
|---|---|
| Build id | `b_` + 32 hex; also the schema name in `serving-db` |
| Reader role | `r_` + the same 32 hex; `LOGIN`, `CONNECTION LIMIT 8`, `SELECT` on its own schema only |
| Password | 32 random bytes as base64url (43 characters), made by `projection-builder` |
| Created by | `projection-builder` calling the database function `ctl.lock_build(build_id, password)` (`data-model.md`, section 3) |
| Used by | the query API instance that serves the build (at most 4 connections from its pool, plus one dedicated connection while it holds the algorithm lock); the slot's Ontop (pool of 4), until branch 54. A Neo4j slot never uses it: it reads nothing from `serving-db` |
| Checked by | PostgreSQL in `serving-db-<cell>` |

Written to two places, each as a temporary file `<name>.tmp` in the same folder, then renamed.
The first, the Ontop slot's assignment, is until branch 54; a Neo4j slot's assignment is 6.1.
Owner 10001, mode `0440`.

1. (Ontop slot, until branch 54) `/run/ifp/slots/slot-<nn>/assignment.json` (volume `<cell>-slots`; the slot mounts its own
   sub-path at `/run/ifp/slot`):

```json
{
  "version": 1,
  "generation": 17,
  "slot_no": 3,
  "state": "assigned",
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "contract": "risk",
  "wall_scope": "eu-m001",
  "region": "EU",
  "mapping": "risk",
  "db": { "host": "serving-db-eu", "port": 5432, "name": "serving",
          "schema": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
          "user": "r_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
          "password": "u2Jx0aQ7mC4pV9rT1yE6wZ3bN8sK5dG0hL2fX7jR4oI" },
  "assigned_at": "2026-12-21T08:41:30Z"
}
```

   An idle slot has `{ "version": 1, "generation": 18, "slot_no": 3, "state": "idle" }` or no
   file. `generation` grows by one on every change; the supervisor acts when it sees a new value
   (it stops the Java child, and starts it again if `state` is `assigned`). `mapping` names the
   folder `generated/ontop/<mapping>/` baked into the Ontop image (until branch 54).

2. `/run/ifp/build-creds/<build_id>.json` (volume `<cell>-build-creds`, read-only for the query
   API instances):

```json
{
  "version": 1,
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "slot_no": 3,
  "db": { "host": "serving-db-eu", "port": 5432, "name": "serving",
          "schema": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
          "user": "r_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
          "password": "u2Jx0aQ7mC4pV9rT1yE6wZ3bN8sK5dG0hL2fX7jR4oI" }
}
```

   From branch 44 the file also has `"graph_slot_no"` (integer or null: the build's slot in the
   Neo4j pool). `slot_no` is the Ontop pool's number (until branch 54), null once the build's
   agent has switched (until branch 54; from branch 54 `slot_no` is the Neo4j number and `graph_slot_no` goes). The
   file never holds the Neo4j password: the query API needs none.

On failure:

| Case | Behaviour |
|---|---|
| assignment file unreadable or not valid | supervisor stays idle, health reports `assignment_invalid`; the builder's publish fails and the old build stays live |
| credential file missing for the live build | query API: 503 `build_unavailable`, with a reason; never an empty answer |
| database refuses the role | the Ontop probe fails, slot unhealthy (until branch 54); query API: 503 `build_unavailable` |
| a build is retired | the builder removes both files (and the Neo4j slot's assignment, 6.1), then calls `ctl.drop_build(build_id)` |

### 6.1 The assignment of a Neo4j slot (from branch 44)

Written by `projection-builder` to `/run/ifp/slots/neo4j-slot-<nn>/assignment.json` (volume
`<cell>-slots`; the slot mounts its own sub-path `neo4j-slot-<nn>` read-only at
`/run/ifp/slot`), as a temporary file, then renamed; owner 10001, mode `0440`. Beside it, in
the same sub-path, the builder writes the folder `export/`: the build's staging tables
exported as CSV (read as `r_<hex>` after the lock, sorted by id, `generated/builder/<projection>.export.json`).
The builder deletes `export/` after load step 7 or on failure (`api/neo4j-supervisor.md`).

```json
{
  "version": 2,
  "engine": "neo4j",
  "generation": 4,
  "slot_no": 3,
  "state": "assigned",
  "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
  "projection": "risk",
  "contract": "risk",
  "wall_scope": "eu-m001",
  "region": "EU",
  "time_pair": { "as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z" },
  "export": { "folder": "export", "manifest_sha256": "9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b" },
  "neo4j": { "password": "Qm7xT2vB9nK4cR1sW8yE5uI3oP6aL0dF2gH9jZ4kX7m" },
  "assigned_at": "2026-12-21T08:41:30Z"
}
```

| Field | Meaning |
|---|---|
| `version` | 2 (the Ontop file of 6 is version 1, until branch 54) |
| `engine` | `neo4j` |
| `generation`, `slot_no`, `state` | as in 6; `slot_no` is the number in the Neo4j pool |
| `build_id`, `projection`, `contract`, `wall_scope`, `region` | as in 6; the supervisor checks the session token against them (3.3, check 8) and the build's `:Build` node against them and `time_pair` (load step 6) |
| `export.manifest_sha256` | SHA-256 of the bytes of the export folder's manifest file `export/_manifest.json`: a JSON object whose `files` array holds one `{ "name": <CSV file name>, "sha256": <64 lowercase hex> }` per CSV file (other members allowed, not read; `api/neo4j-supervisor.md`, section 5); the supervisor refuses to import a folder that does not match (`assignment_invalid`) |
| `neo4j.password` | 32 random bytes as base64url, made by `projection-builder` for this build. The supervisor sets it as the initial password of the slot's one Neo4j user before the first start (`neo4j-admin dbms set-initial-password`) and uses it on the loopback Bolt connection. It never leaves the container and is never logged; no other file holds it |

There is no `db` block: a Neo4j slot reads nothing from `serving-db`. An idle Neo4j slot has
`{ "version": 2, "engine": "neo4j", "generation": 5, "slot_no": 3, "state": "idle" }` or no
file; on it the supervisor deletes the slot's data volume content, transaction logs and log files
and runs no Java. A new `generation` with another build re-points the slot: the old data is
deleted and the load sequence runs again.

**Steward instances** (from branch 46) have no assignment. Each Neo4j steward instance's
password is made by its own supervisor (32 random bytes) at each load, set before the instance's
first start, held in memory only and never written outside the instance's data volume; nothing
else connects to that Neo4j. The copy it loads is written by its loader (`api/jobs.md`); the copy
holds no password.

---

## 7. Demo secrets and their built-in defaults

These protect synthetic data only. They are written in the Compose files as
`${NAME:-default}`, marked DEMO, and can be overridden from the environment. Nothing here is a
key pair or a random key: those come from `keys-init` (section 1.4) and are never committed.

### 7.1 Naming rule for database passwords

- Compose variable: `IFP_<CELL>_PW_<ROLE>` (cell servers) or `IFP_PW_<ROLE>` (the global identity
  database), `<ROLE>` being the role name in upper case.
- Default value: `demo-<cell>-<role with dashes>` (global: `demo-<role with dashes>`).
- Inside a container the variable is always `IFP_PW_<ROLE>`. The database server receives the
  password of every role it creates; a service receives only the roles it uses.

| Database server | Roles (variable suffix `<ROLE>`) | Default for cell `eu` |
|---|---|---|
| every server | `PG_<SERVER>`: the superuser `postgres`, used only by the first-start scripts (`PG_RECORD`, `PG_SERVING`, `PG_LIVE`, `PG_PLATFORM`, `PG_AUDIT`, `PG_PORTAL`, global `PG_IDENTITY`) | `demo-eu-pg-record`, ... |
| `record-db` | `RECORD_OWNER`, `INGEST_WRITER`, `TICK_WRITER`, `BUILDER_READER`, `STEWARD_RO`, `STEWARD_ALLWALLS` | `demo-eu-record-owner`, `demo-eu-ingest-writer`, ... |
| `serving-db` | `BUILDER`, `BUILD_VERIFIER` | `demo-eu-builder`, `demo-eu-build-verifier` |
| `live-db` | `LIVE_OWNER`, `LIVE_WRITER`, `LIVE_READER` | `demo-eu-live-owner`, ... |
| `platform-db` | `REGISTRY_OWNER`, `REGISTRY_APP`, `CATALOG_OWNER`, `CATALOG_APP`, `SESSION_OWNER`, `SESSION_APP`, `ASK_OWNER`, `ASK_APP` | `demo-eu-registry-owner`, ... |
| `audit-db` | `AUDIT_OWNER`, `AUDIT_WRITER` | `demo-eu-audit-owner`, `demo-eu-audit-writer` |
| `portal-db` | `PORTAL_OWNER`, `PORTAL_APP` | `demo-eu-portal-owner`, `demo-eu-portal-app` |
| `identity-db` (global) | `KEYCLOAK` | `demo-keycloak` |

Example line in a rendered Compose file:
`IFP_PW_INGEST_WRITER: ${IFP_EU_PW_INGEST_WRITER:-demo-eu-ingest-writer}   # DEMO`

### 7.2 Other secrets

| Compose variable | Default | Used by | For |
|---|---|---|---|
| `IFP_KC_SECRET_PORTAL_EU` | `demo-portal-eu-secret` | `keycloak`, `portal-eu` | client secret of `ifp-portal-eu` |
| `IFP_KC_SECRET_PORTAL_US` | `demo-portal-us-secret` | `keycloak`, `portal-us` | client secret of `ifp-portal-us` |
| `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` | `demo-sample-dashboard-secret` | `keycloak`, `sample-system-<cell>` | client secret of `sys-sample-dashboard` |
| `ANTHROPIC_API_KEY` | empty | `llm-gateway-<cell>` | the hosted model. Empty = the hosted route answers "not configured". Never given a default, never committed. |
| `IFP_HOSTED_BASE_URL` | `https://api.anthropic.com` | `llm-gateway-<cell>` | tests point it at `http://fake-anthropic:8000` |
| `IFP_HOSTED_MODEL` | `claude-opus-5-5` | `llm-gateway-<cell>` | hosted model name |
| `IFP_EGRESS_ALLOW` | `api.anthropic.com:443` | `llm-egress-<cell>` | the one host and port the proxy lets through |
| `IFP_LOCAL_ROUTE` | `llama` | `llm-gateway-<cell>` | `stub` for tests and weak machines |
| `IFP_DEMO_DATE` | `2026-12-18` | `projection-builder-<cell>` | not a secret: the as-of date of standing builds (`data-model.md`, 2.8). Empty = today's date |

There is no Keycloak administrator password: the stack runs without an administrator
(`api/keycloak-realm.md`, 9.5).

There is no demo default for any Neo4j password either: a slot's password is made per build by
`projection-builder` (6.1), a steward instance's by its own supervisor. The steward loaders use
the existing roles `STEWARD_RO` and `STEWARD_ALLWALLS` of `record-db` (7.1), one each.

Demo user passwords are fixed in the realm file: password = `demo-` + user name (the list is in
`demo-world.md`). The realm file reads the three client secrets from the environment
(`${IFP_KC_SECRET_...}` placeholders), so the secret in Keycloak and in the portal always match.

On failure: a wrong database password makes the service fail its start-up check and stay
unhealthy with the log event `db_auth_failed`; a wrong client secret makes sign-in fail with
Keycloak's `unauthorized_client`, which the portal shows as "sign-in is not configured".

Because PostgreSQL and Keycloak apply these values only when their data is first created, changing
a default later needs `docker compose down -v`.

### 7.3 Stated limits of the demo secrets

- **Database passwords follow a public naming rule** (`demo-<cell>-<role>`). Anyone who can read
  this file knows them. For the databases the network is therefore the only real barrier in the
  demo: a container that shares no network with a database cannot reach it, and one that does
  could log in as any role of that database. Production generates every secret and hands each
  service only its own.
- **The portal holds what it needs to act as a signed-in person**: each person's refresh token
  (encrypted with a key the portal also holds) and the client secret. A compromised portal can
  ask questions as any person who is signed in, within that person's entitlements and with every
  action audited under their name. It cannot widen anyone's entitlements, read another cell, or
  read data without the platform's checks. This is the known limit of the "back end for front
  end" pattern; generated secrets do not remove it.

---

## 8. Helpers in `libs/ifp_common`

Every in-house service (and the portal) uses these, and only these, for the formats above.
Package name `ifp_common`. All functions raise `ifp_common.errors.IfpError` on refusal.

### 8.1 `ifp_common.errors`

```python
class IfpError(Exception):
    def __init__(self, status: int, code: str, message: str, audit_ref: str | None = None): ...

def error_body(code: str, message: str, audit_ref: str | None = None) -> dict
    # {"error": {"code": ..., "message": ..., "audit_ref": ...}}

def install_error_handlers(app: "fastapi.FastAPI") -> None
    # IfpError -> its status and body; validation errors -> 422 validation_failed;
    # anything else -> 500 internal_error. Never puts request content in the message.
```

### 8.2 `ifp_common.settings`

```python
class BaseSettings(pydantic.BaseModel):       # every service subclasses this
    ifp_cell: str            # IFP_CELL
    ifp_region: str          # IFP_REGION
    ifp_service: str         # IFP_SERVICE
    ifp_keys_dir: str = "/run/ifp/keys"       # IFP_KEYS_DIR
    ifp_log_level: str = "info"               # IFP_LOG_LEVEL

def load(model: type[T]) -> T
    # Reads UPPER_SNAKE environment variables into the model's lower_snake fields.
    # A missing required variable stops the process with a plain message.
def db_password(role: str) -> str             # reads IFP_PW_<ROLE>
```

### 8.3 `ifp_common.ids` and `ifp_common.clock`

```python
def new_id(prefix: str) -> str                # "<prefix>_" + 32 lower-case hex (128 random bits)
def is_id(value: str, prefix: str) -> bool
def now() -> datetime.datetime                # timezone-aware UTC; tests may freeze it
def ts(dt: datetime.datetime) -> str          # "2026-12-21T09:15:02Z"
```

Prefixes in use: `ses` session, `run` run, `trn` turn, `cnv` conversation, `env` envelope,
`evt` audit event, `apr` approval, `rst` restriction, `req` build request, `b` build, `bat`
ingestion batch, `pay` audit payload, `xrl` cross-region leg, `g` the per-request graph name of
a Neo4j slot (`$_graph`, from branch 45).

### 8.4 `ifp_common.keys`

```python
class KeySet:
    @classmethod
    def load(cls, keys_dir: str = "/run/ifp/keys") -> "KeySet"   # reads public/keys.json
    def public_key(self, kid: str) -> "Ed25519PublicKey"        # re-reads on unknown kid; IfpError 401 if absent
    def identities(self, use: str) -> list[str]

def load_private_key(name: str, keys_dir: str = "/run/ifp/keys") -> "Ed25519PrivateKey"
    # name: "assertion", "session" or "envelope" -> own/<name>.key
def load_secret(name: str, keys_dir: str = "/run/ifp/keys") -> bytes
    # name: "chain", "content-hash", "payload-master", "question-hash", "token-enc",
    #       "django-secret" -> own/<name>.key
def keyed_hash(key: bytes, data: bytes) -> str                  # base64url HMAC-SHA256
```

### 8.5 `ifp_common.assertion`

```python
def make_assertion(audience: str, method: str, path: str, *, cell: str | None = None) -> str
    # Signs with own/assertion.key; iss = IFP_SERVICE; cell defaults to IFP_CELL.

@dataclass
class Caller:
    identity: str            # iss
    jti: str

def verify_assertion(token: str, method: str, path: str, keyset: KeySet) -> Caller
    # Checks 1-7 of section 1.2 (audience = own IFP_SERVICE; replay cache inside).

def require_caller(*allowed: str) -> "fastapi dependency returning Caller"
    # Runs verify_assertion on the request, then check 8 against `allowed`.
    # A name ending in "*" matches a prefix: require_caller("ask-service", "agent-*").
```

### 8.6 `ifp_common.http`

```python
def service_client(audience: str, base_url: str, *, timeout: float = 10.0) -> "ServiceClient"

class ServiceClient:
    async def request(self, method: str, path: str, *, json: dict | None = None,
                      bearer: str | None = None, approval: str | None = None,
                      params: dict | None = None) -> "httpx.Response"
        # Adds X-IFP-Assertion (fresh per request), X-IFP-Request-Id, optional Authorization
        # and X-IFP-Approval. On connection failure raises IfpError(503, "<callee>_unavailable");
        # the names are in README.md, section 4.4.
    async def stream(self, method: str, path: str, *, bearer: str | None = None) -> "async iterator of SSE events"
```

### 8.7 `ifp_common.keycloak`

```python
@dataclass
class KeycloakClaims:
    sub: str; azp: str; preferred_username: str | None; name: str | None
    auth_time: int | None; exp: int; groups: list[str]; system: str | None; raw: dict

@dataclass
class Entitlements:
    roles: list[str]; regions: list[str]; mandates: list[str]
    restricted_lists: list[str]; walls: list[str]

JwksSource = "str | Callable[[], Awaitable[dict]]"
    # str: a Keycloak base address (KEYCLOAK_INTERNAL_URL); the verifier appends
    #      /realms/ifp/protocol/openid-connect/certs and fetches without a credential.
    # callable: returns the JWKS document; used by services with no network to Keycloak.

class KeycloakVerifier:
    def __init__(self, issuer: str, jwks_source: JwksSource, audience: str,
                 allowed_azp: list[str], cache_seconds: int = 600): ...
    async def verify(self, token: str, allowed_azp: list[str] | None = None) -> KeycloakClaims
        # section 2.5. Keeps the JWKS for cache_seconds; one forced re-read on an unknown key id.
        # allowed_azp overrides the list for one call (POST /v1/xregion-sessions).
def session_service_jwks(url: str, signer: "AssertionSigner") -> "Callable[[], Awaitable[dict]]"
    # GET <url>/v1/keycloak/jwks with a fresh service assertion (aud "session-service").
    # ask-service and oversight-service pass the result as jwks_source.
def entitlements_from_claims(claims: KeycloakClaims) -> Entitlements   # section 2.4
def require_fresh_sign_in(claims: KeycloakClaims, max_age_seconds: int = 900) -> None
def require_person() -> "fastapi dependency returning KeycloakClaims"  # Authorization: Bearer <Keycloak token>
```

### 8.8 `ifp_common.session`

```python
@dataclass
class SessionClaims:
    sid: str; kind: str; sub: str; sub_type: str; roles: list[str]
    agent: str | None; projection: str | None; contract: str; holder: str | None
    wall_scope: str; walls: list[str]; all_walls: bool; region: str; cell: str
    purpose: str; run: str | None; cnv: str | None; trn: str | None; qh: str | None
    tp: dict; flags: dict; pdi: str; iat: int; exp: int; aud: list[str]; raw: dict

def sign_session_token(claims: dict) -> str
    # session-service only: signs with own/session.key; fills iss, cell, jti, typ, kid.
def verify_session_token(token: str, audience: str, keyset: KeySet,
                         caller: Caller | None = None) -> SessionClaims
    # Checks 1-6 of section 3.3. `audience` is the verifier's audience name.
async def require_open(claims: SessionClaims, session_client: ServiceClient) -> None
    # Check 7: asks session-service; raises 401 session_closed / 503 session_state_unavailable.
def require_session(audience: str, *, check_open: bool = False) -> "fastapi dependency returning SessionClaims"
def question_hash(key: bytes, question: str) -> str                 # section 3.4
def sign_approval_token(claims: dict) -> str                        # session-service only
def verify_approval_token(token: str, audience: str, keyset: KeySet) -> dict   # section 5.3
```

### 8.9 `ifp_common.envelope`

```python
def canonical_json(obj) -> bytes                                    # section 4.1; TypeError on a float
def sha256_ref(data: bytes) -> str                                  # "sha256:" + hex
def sign_envelope(body: dict) -> dict                               # query API instances only; own/envelope.key
def verify_envelope(envelope: dict, keyset: KeySet, *, signer: str | None = None,
                    session_id: str | None = None, run_id: str | None = None) -> dict
    # Returns the body. Raises 422 envelope_invalid or 403 envelope_foreign_session.
```

### 8.10 `ifp_common.audit`

```python
class AuditClient:
    def __init__(self, base_url: str): ...
    async def event(self, event_type: str, *, outcome: str = "ok", reason_code: str | None = None,
                    session: SessionClaims | None = None, session_token: str | None = None,
                    ids: dict | None = None, fields: dict | None = None,
                    payloads: list[dict] | None = None) -> str     # returns the event id (evt_...)
    async def opened(self, event_type: str, **kw) -> str            # e.g. "query.opened"; must succeed before any work
    async def closed(self, opened_ref: str, event_type: str, **kw) -> str
    async def release_loaded(self, release: dict) -> str            # at every start (generated/release.json)
```

A failed `event` or `opened` raises `IfpError(503, "audit_unavailable")`; the caller must refuse
its own request.

### 8.11 `ifp_common.logging`, `ifp_common.migrate`, `ifp_common.health`, `ifp_common.release`, `ifp_common.templates`

(The decimal form and the comparison of expected facts are in 8.12.)

```python
def setup_logging() -> None
def log_event(event: str, level: str = "info", *, ids: dict | None = None, **detail) -> None
    # One JSON object per line on stdout:
    # {"time": "...Z", "service": "...", "cell": "...", "level": "...", "event": "...",
    #  "ids": {...}, "detail": {...}}. Never business content.

def apply_migrations(*, host: str, dbname: str, user: str, password: str,
                     folder: str, lock_key: int) -> list[str]
    # Applies numbered files NNNN_name.sql in order, each in one transaction, under a
    # PostgreSQL advisory lock; records them in table schema_migration; returns what it applied.

def health_router(ready_checks: dict[str, "async callable returning bool"],
                  informational: frozenset[str] = frozenset()) -> "fastapi.APIRouter"
    # GET /healthz -> 200 {"status": "ok", "service": ..., "cell": ...} once start-up work is done.
    # GET /readyz  -> 200 {"status": "ready", "checks": {...}} or 503 {"status": "not_ready", "checks": {...}}.
    # A check named in `informational` is reported in "checks" but never changes the status.

def load_release(path: str = "/app/generated/release.json") -> dict

# ifp_common.templates
def fill(template: dict, parameters: dict, platform_values: dict) -> str
    # Fills one compiled query template (generated-layout.md, 7.5) and returns the query text.
    # `parameters` are the caller's validated values; `platform_values` are the values only the
    # platform sets (time pair, limit). Values are written as typed literals, never pasted as
    # text. The projection builder's build test and the query API both use this one routine,
    # so a test question and a served question build the same query. SPARQL, until branch 54.

def bind(template: dict, parameters: dict) -> dict
    # From branch 45, engine neo4j: checks each value with its encoder and returns the
    # parameters as the Neo4j slot binds them (generated-layout.md, 7.5, `cypher_parameters`):
    # an entity or string as a string, an integer as an integer, a decimal as a scaled integer
    # (ifp_common.decimals.to_scaled at the scale the template names), a date or dateTime as an
    # ISO string the compiled Cypher converts, an enum as its text. Never Cypher text: the query
    # is the compiled one baked into the slot. Names starting with "_" are refused (they are
    # the supervisor's). The builder's publish tests and the query API both use it.

def restore(template: dict, columns: list[str], rows: list[list]) -> list[dict]
    # The other way: turns the slot's rows into column -> value, decimals restored with
    # ifp_common.decimals.from_scaled and written with fixed, dateTimes in UTC with Z.
```

`ifp_common.cypher` (proposed name; from branch 43): the one Cypher parser of the platform. It
gives a syntax tree. The compiler's checker (`generated-layout.md`, 4.4) and the steward mode of
the Neo4j supervisor (`api/neo4j-supervisor.md`, guard 1) both use it, so both judge the same
text the same way. Its grammar source and licence are chosen in branch 43. It never runs a query.

### 8.12 `ifp_common.decimals` and `ifp_common.questions`

```python
# ifp_common.decimals
def fixed(value: "str | int | decimal.Decimal", scale: int) -> str
    # The written form of a decimal (generated-layout.md, 2.4): exactly `scale` decimals,
    # rounded half up, away from zero (0.125 -> "0.13", -0.125 -> "-0.13"); no exponent, no "+", no thousands
    # separator; a zero is written without a minus sign ("0.00", never "-0.00"). Accepts what a
    # slot returns ("4.50", "37.40000000000000000000", "5"). A float is refused (TypeError):
    # a value must never pass through binary floating point. Used by the query API for every
    # decimal of a graph template and by the builder for decimals in chunk texts.

def to_scaled(value: "str | decimal.Decimal", scale: int) -> int
    # From branch 45. The scaled integer of a decimal (value x 10^scale) as a Neo4j slot stores
    # it: "4.5" at scale 1 -> 45, "-0.12" at scale 2 -> -12. A value with more decimals than
    # `scale` is refused (ValueError); so is a result outside the signed 64-bit range
    # (-2^63 .. 2^63 - 1). Used for decimal parameters (query API) and by the builder's export.

def from_scaled(value: int, scale: int) -> "decimal.Decimal"
    # The way back: 45 at scale 1 -> Decimal("4.5"). A float or a bool is refused (TypeError).

# ifp_common.questions
def holds_here(entry: dict, cell: str, scope_slug: str) -> bool
    # True when the cell is in the entry's `cells` and the slug is in its `scopes`.
    # Used by ask-service, the agent runtime and the builder to skip the other entries.

def matches(entry: dict, rows: list[dict], template: dict) -> list[str]
    # Compares the result of one question test with what the entry expects
    # (generated-layout.md, 4.5). `entry` is one entry of the test form, with {cell} and {CELL}
    # filled. `rows` are the bindings of the SPARQL JSON result (until branch 54), or the rows of
    # ifp_common.templates.restore on Neo4j, one dict per row, variable
    # name -> { "type", "value" }. `template` is the compiled template; it gives the column
    # names, their variables and types. Returns the failures as short codes without any value
    # ("fact 2: no row", "fact_count", "must_not_contain 1"); an empty list means "pass".
    # Rules: an `entity` column by the id at the end of the address; a `decimal` as a number;
    # `integer` and `boolean` by value; a `dateTime` as a moment; every other column as exact
    # text; `contains` as a substring; `provenance` against the ?_prov_ variables.
```

---

## Choices made here

- Ed25519 (EdDSA) for every platform signature; Keycloak tokens stay RS256 (its default).
- Assertions are bound to method and path (`mth`, `pth`) besides audience and one-time id.
- Entitlements travel in ONE Keycloak claim, `ifp_groups` (group paths), parsed by one shared
  function; no user attributes.
- The exchanged token's audience is a per-cell bearer-only client, `ifp-platform-<cell>`.
- The session token has five kinds and a `holder` claim that ties it to the one untrusted
  container (agent or system) allowed to present it.
- Whether a session is closed is asked from `session-service` on every request (no cache) by the
  query API instances and the gateway; slot and steward supervisors (Ontop until branch 54, and
  Neo4j) rely on signature, expiry and assignment.
- (Branch 41, drawing 07) Neo4j slots have their own assertion audiences (`neo4j-slot-<nn>`) and
  accept the session audience `ontop-slot` until branch 54, so a token works on either engine
  during the migration; from branch 54 the session audience is `graph-slot`, with `ontop-slot`
  accepted for one token lifetime. Steward tokens carry the Neo4j steward audiences from branch
  46, beside the Ontop ones until branch 54.
- (Branch 41) The envelope gains `completion`, `engine`, `marks` and `provenance.walls`; a reader
  reads them as absent on envelopes stored before branch 45.
- (Branch 41) A Neo4j slot's password is made per build by the builder and travels only in the
  slot's own `assignment.json`; a steward instance's Neo4j password is made by its supervisor and
  never leaves the container. Neither is a demo default.
- Canonical JSON forbids floating-point numbers, so plain sorted-key JSON is canonical.
- `audit_ref` in an envelope is the id of the `query.opened` event.
- Approvals for restrictions and erasure are executed with a one-use approval token signed by
  `session-service`; an all-walls approval shows in the session token instead.
- "Recent sign-in" means at most 900 seconds; a pending approval lives 1800 seconds; an approved
  all-walls window lasts 1800 seconds.
- A compliance officer may open an all-walls steward session alone (owner's answer Q3); a steward
  needs a compliance officer's approval.
- Symmetric keys (audit chain, payload master, content hash, question hash, Django secret, token
  encryption) are random and made by `keys-init`, not demo defaults.
- Only `session-service` and `portal` fetch Keycloak's public keys from Keycloak; `ask-service`
  and `oversight-service` get them from `session-service` (`KeycloakVerifier` takes a
  `jwks_source`).
- A steward session carries `flags.oversight` for a compliance officer, so that the services
  that show restricted entities or approvals can check the role themselves.
- The envelope has a field `origin` for totals from the other cell; a null `build` and a
  non-null `origin` both switch off the comparison of the build's scope with the session.
- `opa` does not verify assertions in this build.
- No key rotation in this build.
