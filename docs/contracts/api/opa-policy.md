# opa: the policy decision point

Contract of `opa-<cell>` and of the policy bundle it serves: what a caller sends, what it gets
back, and how the bundle is laid out.

## 1. Purpose

`opa-<cell>` answers "may this caller do this?" from rules that are baked into its image. It is
the second, separately written check behind the session service, the query API, the LLM gateway
and the projection builder. It never fetches data, never changes at run time, and no answer
always means refusal.

Terms used here:

- **OPA**: Open Policy Agent, the third-party program that evaluates the rules.
- **Rego**: the language the rules are written in (OPA 1.x syntax).
- **Bundle**: the folder of rules and policy data OPA loads at start.
- **Decision point**: one named question OPA answers. There are four.
- **Package**: one Rego file's name space, for example `ifp.session`.

## 2. Runs as

| Item | Value (from `topology.yaml`) |
|---|---|
| Container | `opa-<cell>` |
| Image | `ifp/opa`, built from `deploy/images/opa/Dockerfile`, `FROM openpolicyagent/opa:1.23.3`; holds `generated/policy/bundle/` at `/policy/bundle` |
| Command | `run --server --addr 0.0.0.0:8181 --bundle /policy/bundle --authorization=basic --set decision_logs.console=false` |
| Port | 8181 (the one exception to "port 8000": a third-party program) |
| Network | `<cell>-control` only |
| Memory limit | 96 MiB (measured: 13 MiB with the skeleton's bundle) |
| Volumes, settings | none |
| User, file system, rights | uid 1000, set in the image; read-only root with no memory file system (OPA writes no file); all Linux capabilities dropped; `no-new-privileges` (`topology.yaml`, the image's entry; tried on the running stack) |
| Health check | `/opa eval --fail 'r := http.send({"method":"GET","url":"http://127.0.0.1:8181/health","raise_error":false}); r.status_code == 200'` (`topology.yaml`, `healthchecks.opa`). The image has no shell and no HTTP client, so OPA's own binary asks. The query has **two steps on purpose**: `--fail` gives exit code 1 only when the query has no result, and a query that is one comparison has the result `false` when nothing listens (exit code 0, measured). In two steps the failed comparison leaves no result: exit code 1 against a dead port, 0 against a live one (both measured) |
| Log output | `attach: false` in `topology.yaml`: a foreground `docker compose up` does not show this container's lines. OPA writes two lines for every request, also for its own health check, and the fixed command line cannot switch them off. `docker compose logs opa-<cell>` shows them |
| Stop | exits with code 0 on SIGTERM (measured) |

OPA has no `/healthz` or `/readyz`. Its health path is `GET /health` (200 with `{}`), and
`GET /health?bundles` answers 200 only once the bundle is loaded.

## 3. Who may call it

| Caller | Decision point | When |
|---|---|---|
| `session-service` | `ifp/session/allow` | before it signs any session token |
| `query-api`, `steward-query`, `systems-query`, `xregion-query` | `ifp/query/allow` | on every request, after the build is found and before any data is read |
| `llm-gateway` | `ifp/model/routes` | when a run is opened, for a route preview, and again before every model call |
| `projection-builder` | `ifp/build/allow` | before it starts a build |

OPA does not verify `X-IFP-Assertion` (`tokens.md`, section 1.2). Callers still send it. What
protects OPA is membership of the `control` network and the rule of section 9, which refuses
every write. The `caller` field of an input is therefore a statement by the asking service about
whose request it is deciding, not a credential OPA has checked.

## 4. How a decision is asked

One HTTP call per decision. The caller asks for the whole package and reads the named rule from
the result.

| Item | Value |
|---|---|
| Method and path | `POST /v1/data/ifp/<package>` with `<package>` one of `session`, `query`, `model`, `build` |
| Request headers | `Content-Type: application/json`, `X-IFP-Assertion` (audience `opa`), `X-IFP-Request-Id` |
| Request body | `{ "input": { ... } }` - the input object of the decision point |
| Response 200 | `{ "decision_id": "<string, may be absent>", "result": { ... } }` |
| Time limit | the caller waits at most 2 seconds |

The four decision paths named in `generated-layout.md` are the rules inside those packages:

| Decision path | Read from the result as | Type |
|---|---|---|
| `ifp/session/allow` | `result.allow` | boolean |
| `ifp/query/allow` | `result.allow` | boolean |
| `ifp/build/allow` | `result.allow` | boolean |
| `ifp/model/routes` | `result.routes` | object (section 7) |

Each of the three `allow` packages also has a rule `deny`: an array of reason codes, sorted,
empty when `allow` is true. It explains a "no" in the audit trail. It is never shown to a person
and no program decides on it.

How every caller must read the answer:

| What came back | The caller does |
|---|---|
| 200 and `result.allow` is exactly `true` (or `result.routes.chosen` is a route name) | goes on |
| 200 and anything else: `allow` false, `allow` missing, `result` missing, `routes.chosen` null | refuses: 403 `policy_denied` (the gateway: 403 `no_model_permitted`) |
| any other status | refuses: 403 `policy_denied` |
| no connection, or no answer within 2 seconds | refuses: 503 `policy_unavailable` |

A caller never caches a decision and never retries a "no".

**Decision id.** The caller records one id per decision in its own audit event (`decision_id`;
in a session token the claim `pdi`). It is the `decision_id` of OPA's response. OPA returns that
field only while its decision log is switched on, and the fixed command line switches the console
log off, so the field may be absent. In that case the caller makes the id itself (a random UUID,
version 4) and writes a log line with event `decision_id_made` (ids only).

## 5. Decision point `ifp/session/allow`

Asked by `session-service` for every kind of session (`tokens.md`, section 3.2).

### 5.1 Input

| Field | Type | Meaning |
|---|---|---|
| `cell` | string | the asking cell, `eu` or `us` |
| `region` | string | `EU` or `US` |
| `caller` | string | identity of the service that asked `session-service` for the session |
| `kind` | string | `agent`, `steward`, `system`, `build_test` or `xregion` |
| `subject.type` | string | `person`, `system` or `service` |
| `subject.id` | string | Keycloak `sub`, the system id, or `projection-builder` |
| `subject.auth_time` | integer or null | the person's `auth_time` claim |
| `entitlements` | object | exactly the output of `entitlements_from_claims` (`tokens.md`, 2.4): `roles`, `regions`, `mandates`, `restricted_lists`, `walls`. All empty for a system or a service |
| `requested.wall_scope` | string | wall scope id |
| `requested.agent` | string or null | agent id |
| `requested.contract` | string | contract id |
| `requested.purpose` | string | purpose id |
| `requested.all_walls` | boolean | |
| `requested.all_walls_basis` | string or null | `approval`, `compliance_role` or null |
| `requested.aggregate_only` | boolean | |
| `approval` | object or null | for basis `approval`: `approval_id`, `kind`, `status`, `requested_by`, `decided_by`, `valid_until` (timestamp) |

Example:

```json
{
  "input": {
    "cell": "eu", "region": "EU", "caller": "ask-service", "kind": "agent",
    "subject": { "type": "person", "id": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
                 "auth_time": 1797844200 },
    "entitlements": { "roles": ["risk-analyst"], "regions": ["EU"],
                      "mandates": ["M-EU-001", "M-EU-002"], "restricted_lists": [],
                      "walls": ["M-EU-001", "M-EU-002"] },
    "requested": { "wall_scope": "eu-m001", "agent": "risk", "contract": "risk",
                   "purpose": "risk_oversight", "all_walls": false,
                   "all_walls_basis": null, "aggregate_only": false },
    "approval": null
  }
}
```

### 5.2 Result

```json
{ "decision_id": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d",
  "result": { "allow": true, "deny": [] } }
```

A refusal: `{ "result": { "allow": false, "deny": ["wall_not_entitled"] } }`.

### 5.3 What the rule checks

`allow` is true only when `deny` is empty. Each line adds its code to `deny`.

| Applies to | Check | Code |
|---|---|---|
| all | `requested.wall_scope` is a key of `data.ifp.wall_scopes` | `unknown_scope` |
| all | that scope's `cell` equals `cell` and its `region` equals `region` | `scope_other_cell` |
| all | `requested.purpose` is a key of `data.ifp.purposes` and is meant for this `kind` (its `agent` equals `requested.agent`, or its `session_kind` equals `kind`) | `purpose_mismatch` |
| `agent`, `steward`, `xregion` | `subject.type` is `person`; the scope's region is in `entitlements.regions` | `region_not_entitled` |
| `agent`, `xregion` | every wall of the scope is in `entitlements.walls` ("scope within entitlements") | `wall_not_entitled` |
| `agent`, `xregion` | the scope is not an all-walls scope | `all_walls_not_permitted` |
| `agent` | `caller` is `ask-service` | `caller_not_allowed` |
| `agent` | some role in `entitlements.roles` lists `requested.agent` in `data.ifp.role_agents` | `role_agent_not_allowed` |
| `agent` | `data.ifp.contracts[requested.contract]` has `caller.kind = agent`, `caller.agent = requested.agent` and the same `purpose` | `contract_mismatch` |
| `agent` | the pair (agent, scope slug) is in `data.ifp.standing_builds` | `no_agent_for_scope` |
| `steward` | `caller` is `oversight-service` | `caller_not_allowed` |
| `steward` | some role has `steward: true`, and the purpose's `role` is among the person's roles | `steward_role_required` |
| `steward`, not all walls | the scope's slug is `public` | `all_walls_not_permitted` |
| `steward`, all walls | the scope has `all_walls: true`, and either (basis `compliance_role`: some role has `all_walls: true` and now minus `subject.auth_time` is at most 1800 seconds) or (basis `approval`: `approval.kind` is `all_walls_session`, `status` is `approved`, `requested_by` equals `subject.id`, `decided_by` differs from it, `valid_until` is in the future) | `all_walls_not_permitted` |
| `system` | `caller` equals `sys-` + `subject.id`; `subject.type` is `system` | `caller_not_allowed` |
| `system` | the scope's slug is `public` | `system_scope_not_public` |
| `system` | the contract has `caller.kind = system` and `caller.system = subject.id` | `contract_mismatch` |
| `build_test` | `caller` is `projection-builder`, `subject.type` is `service`, the scope is not an all-walls scope | `caller_not_allowed` |
| `xregion` | `caller` is `xregion-broker` and `requested.aggregate_only` is true | `caller_not_allowed` |

## 6. Decision point `ifp/query/allow`

Asked by every query API instance, once per request.

### 6.1 Input

| Field | Type | Meaning |
|---|---|---|
| `cell`, `region` | string | the asking instance's cell and region |
| `instance` | string | the asking instance's identity: `query-api`, `steward-query`, `systems-query`, `xregion-query` |
| `caller` | string | `iss` of the verified service assertion of the request |
| `session` | object | these claims of the verified session token, unchanged: `sid`, `kind`, `sub_type`, `roles`, `agent`, `projection`, `contract`, `holder`, `wall_scope`, `walls`, `all_walls`, `region`, `purpose`, `tp`, `flags` |
| `request.contract` | string | contract named in the path (`steward` in steward mode) |
| `request.operation` | string | operation name |
| `request.kind` | string | `template` (a look-up template, kind `graph`), `traversal`, `algorithm` (from branch 45, engine `neo4j`), `platform`, `aggregate`, `other_region`, `steward_cypher` (from branch 46), `restriction_list` or `restriction_check` (`api/query-api.md` says which path sends which) |
| `request.graph_calls_in_session` | integer | from branch 45, kinds `traversal` and `algorithm` only (0 otherwise): the traversals and algorithms this session has already run, counted by the asking instance (`api/query-api.md`, 4.3), this one not counted |
| `request.algorithm_calls_by_person_last_hour` | integer | from branch 45, kind `algorithm` only (0 otherwise): the algorithms the session's `sub` has run in the last hour, counted by the asking instance, this one not counted |
| `request.surface` | string | `rest` or `mcp` |
| `request.all_walls` | boolean | steward mode only: the query asks for the all-walls endpoint; false elsewhere |
| `build` | object or null | the build the registry named: `build_id`, `projection`, `wall_scope`, `region`, `status`, `time_mode`, `as_of`, `known_at`. Null when the operation reads no build |

Example:

```json
{
  "input": {
    "cell": "eu", "region": "EU", "instance": "query-api", "caller": "agent-risk-m001",
    "session": {
      "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "kind": "agent", "sub_type": "person",
      "roles": ["risk-analyst"], "agent": "risk", "projection": "risk", "contract": "risk",
      "holder": "agent-risk-m001", "wall_scope": "eu-m001", "walls": ["M-EU-001"],
      "all_walls": false, "region": "EU", "purpose": "risk_oversight",
      "tp": { "mode": "latest" },
      "flags": { "steward": false, "oversight": false, "aggregate_only": false,
                 "all_walls_basis": null, "approval_id": null, "all_walls_exp": null }
    },
    "request": { "contract": "risk", "operation": "fund_holding_weight", "kind": "template",
                 "surface": "rest", "all_walls": false },
    "build": { "build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "projection": "risk",
               "wall_scope": "eu-m001", "region": "EU", "status": "live",
               "time_mode": "latest", "as_of": "2026-12-21",
               "known_at": "2026-12-21T08:40:11Z" }
  }
}
```

### 6.2 Result

```json
{ "decision_id": "0c9b8a7f-6e5d-4c3b-8a19-0f1e2d3c4b5a",
  "result": { "allow": true, "deny": [] } }
```

### 6.3 What the rule checks

| Check | Code |
|---|---|
| `instance` and `session.kind` pair up: `query-api` with `agent`, `steward-query` with `steward`, `systems-query` with `system`, `xregion-query` with `xregion` | `instance_kind_mismatch` |
| `query-api`, `systems-query`: `caller` equals `session.holder`. One exception on `query-api`: `caller` may be `ask-service` for the operation `request_build` and for the kind `restriction_check` | `caller_not_holder` |
| `steward-query`: `caller` is `oversight-service`. `xregion-query`: `caller` is `xregion-broker` | `caller_not_holder` |
| `session.region` equals `region`; `session.wall_scope` is a scope of this `cell`; `session.walls` is the same set as that scope's walls | `scope_mismatch` |
| except in steward mode: `request.contract` equals `session.contract`; that contract exists in `data.ifp.contracts`; its `projection` equals `session.projection` and its `purpose` equals `session.purpose` | `contract_mismatch` |
| kind `template`, `traversal`, `algorithm`, `aggregate` or `other_region`: the operation is in the contract's `operations`. Kind `platform`: it is in the contract's `platform_operations`. Kinds `restriction_check` and `restriction_list`: the operation has the same name as the kind | `operation_not_in_contract` |
| kind `restriction_check`: `instance` is `query-api` and `caller` is `ask-service`. Kind `other_region`: `instance` is `query-api`. Kind `restriction_list`: `instance` is `steward-query` | `instance_kind_mismatch` |
| `build` is given for kinds `template`, `traversal`, `algorithm` and `aggregate`, and for the platform operations `semantic_search`, `series_at` and `latest_value`. Kind `other_region` reads no build of this cell: `build` is null | `build_required` |
| when `build` is given: its `projection`, `wall_scope` and `region` equal the session's; `status` is `live`; `time_mode` equals `session.tp.mode`; for `fixed`, `as_of` and `known_at` equal the session's | `build_mismatch` |
| operation `latest_value`: `session.tp.mode` is `latest` | `live_needs_latest` |
| `xregion-query`: `session.flags.aggregate_only` is true and `request.kind` is `aggregate` | `aggregate_only` |
| `steward-query`: `session.flags.steward` is true and `request.kind` is `steward_cypher` or `restriction_list` | `steward_session_required` |
| kinds `traversal` and `algorithm` (from branch 45): `instance` is `query-api` or `systems-query` (an aggregate template is a look-up, so `xregion-query` never sends these kinds) | `instance_kind_mismatch` |
| kinds `traversal` and `algorithm` (from branch 45): `request.graph_calls_in_session` is below `caps.graph_calls_per_session` | `graph_call_cap_reached` |
| kind `algorithm` (from branch 45): `request.algorithm_calls_by_person_last_hour` is below `caps.algorithm_calls_per_person_per_hour` | `graph_call_cap_reached` |
| kind `plan` (branch 56b, `query-plans.md`): only the operation `query_plan`, only on the instance `query-api`, only for a contract that lists it under `platform_operations`, and with a build of the session (as a template) | `operation_not_in_contract`, `instance_kind_mismatch`, `build_required` |
| `steward-query` with `request.all_walls` true: `session.all_walls` is true and `session.flags.all_walls_basis` is not null | `all_walls_not_approved` |
| kind `restriction_list`: `session.flags.oversight` is true. The list names restricted entities, which only the compliance function may see. `steward-query` makes the same check itself first and answers 403 `oversight_session_required` | `oversight_session_required` |

## 7. Decision point `ifp/model/routes`

Asked by `llm-gateway`. It applies `policy/model_routing.yaml`: the first matching rule decides
which routes are permitted; `prefer` picks among the permitted routes that are available.

### 7.1 Input

| Field | Type | Meaning |
|---|---|---|
| `cell`, `region` | string | |
| `caller` | string | always `llm-gateway` |
| `session.sid` | string or null | null for a route preview |
| `session.wall_scope` | string | |
| `session.walls` | array of strings | |
| `session.all_walls` | boolean | |
| `data.resident` | boolean | true if the build stamp or ANY envelope of the run says `resident` |
| `data.synthetic` | boolean | true only if the build stamp and EVERY envelope of the run say `synthetic` |
| `cell_synthetic_demo` | boolean | the gateway setting `CELL_SYNTHETIC_DEMO` |
| `available.local` | boolean | the local route can be used: always true with `LOCAL_ROUTE=stub`; with the llama.cpp server, its last health check answered 200 (`api/llm-gateway.md`, 5.3, branch 39) |
| `available.hosted` | boolean | an API key is set |

Example:

```json
{
  "input": {
    "cell": "eu", "region": "EU", "caller": "llm-gateway",
    "session": { "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "wall_scope": "eu-m001",
                 "walls": ["M-EU-001"], "all_walls": false },
    "data": { "resident": true, "synthetic": true },
    "cell_synthetic_demo": false,
    "available": { "local": true, "hosted": true }
  }
}
```

### 7.2 Result

```json
{
  "decision_id": "7a6b5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c2d",
  "result": {
    "routes": {
      "rule": "walled-or-resident",
      "permitted": ["local"],
      "chosen": "local",
      "facts": { "session_walled": true, "data_resident": true, "data_synthetic": true,
                 "cell_synthetic_demo": false }
    }
  }
}
```

| Field | Type | Meaning |
|---|---|---|
| `rule` | string or null | id of the first rule of `data.ifp.model_routing.rules` whose `when` holds; null if none |
| `permitted` | array of strings | that rule's `permit`; `[]` if none |
| `chosen` | string or null | the first route of `prefer` that is permitted and available; null if there is none |
| `facts` | object | the four inputs as the policy derived them. `session_walled` = `session.walls` is not empty or `session.all_walls` is true. The policy derives it; the gateway does not state it |

How `when` is read: `any_of` holds if at least one named fact is true; `all_of` if all are true;
`not_all` if NOT all are true; a key that is absent holds. All keys present must hold.

The route table that follows from the rules:

| Session walled or data resident | Data synthetic AND cell marked synthetic demo | Permitted |
|---|---|---|
| no | any | `local`, `hosted` |
| yes | no | `local` |
| yes | yes | `local`, `hosted` |

## 8. Decision point `ifp/build/allow`

Asked by `projection-builder` before it starts a build.

### 8.1 Input

| Field | Type | Meaning |
|---|---|---|
| `cell`, `region` | string | |
| `caller` | string | always `projection-builder` |
| `request.request_id` | string | `req_` + 32 hex |
| `request.kind` | string | `standing` or `requested` |
| `request.projection` | string | |
| `request.wall_scope` | string | wall scope id |
| `request.time_mode` | string | `latest` or `fixed` |
| `request.as_of` | date or null | |
| `request.known_at` | timestamp or null | |
| `request.requested_by` | string | `service:first-builds`, `service:projection-builder` or `person:<sub>` |
| `spec.row_cap` | integer | the `row_cap` of the projection spec |
| `state.free_slots` | integer | idle slots the registry reports, counted before this build takes one (the one slot pool, `api/registry-api.md`) |
| `state.requested_today` | integer | builds of kind `requested` this requester has asked for in the last 24 hours, this one not counted |

Example:

```json
{
  "input": {
    "cell": "eu", "region": "EU", "caller": "projection-builder",
    "request": { "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918", "kind": "requested",
                 "projection": "risk", "wall_scope": "eu-m001", "time_mode": "fixed",
                 "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
                 "requested_by": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10" },
    "spec": { "row_cap": 20000 },
    "state": { "free_slots": 2, "requested_today": 1 }
  }
}
```

### 8.2 Result

`{ "decision_id": "...", "result": { "allow": true, "deny": [] } }`, as in 5.2.

### 8.3 What the rule checks

| Check | Code |
|---|---|
| the wall scope exists, belongs to this cell and region, and is not an all-walls scope | `unknown_scope` |
| `request.projection` is the `projection` of a contract whose `caller.kind` is `agent` | `unknown_projection` |
| kind `standing`: `time_mode` is `latest`; (projection, scope slug) is in `data.ifp.standing_builds`; `requested_by` starts with `service:` | `not_a_standing_build` |
| kind `requested`: `time_mode` is `fixed`, both times are given, `known_at` is not in the future and `as_of` is not after the date of `known_at`; `requested_by` starts with `person:` | `time_pair_not_allowed` |
| kind `requested`: `state.requested_today` is below `caps.requested_builds_per_person_per_day` | `queue_cap_reached` |
| kind `standing`: `state.free_slots` is at least 1. Kind `requested`: `state.free_slots` is at least 2, so that one idle slot is always left for a standing rebuild or a rollback | `no_free_slot` |
| `spec.row_cap` is at most `caps.build_row_cap` | `row_cap_exceeded` |

`queue_cap_reached`, `no_free_slot` and `row_cap_exceeded` are the same words the registry
stores as `refusal_code` or `failure_code` (`data-model.md`, section 5.1).

## 9. The rule that refuses writes (`system/authz.rego`)

With `--authorization=basic` OPA asks `data.system.authz.allow` before it serves any request of
its own API. The rule allows exactly:

| Method | Path | For |
|---|---|---|
| `GET` | `/health` (with any query string) | the health check |
| `POST` | `/v1/data/ifp/session`, `/v1/data/ifp/query`, `/v1/data/ifp/model`, `/v1/data/ifp/build`, and any path below one of them | decisions |

Everything else is refused by OPA with status 401 or 403 and its own error body (not the
platform's error shape): every `PUT`, `PATCH` and `DELETE`; every path under `/v1/policies`,
`/v1/query`, `/v1/compile`, `/v1/config`, `/v1/status`; `GET /v1/data` (reading the policy data
back). The policy data cannot be changed at run time; a change is a new image.

## 10. The bundle

Source files (written by people, `generated-layout.md`, section 5) and where the compiler puts
them:

| Source | In the bundle | Package |
|---|---|---|
| `policy/rego/session.rego` | `ifp/session.rego` | `ifp.session` |
| `policy/rego/query.rego` | `ifp/query.rego` | `ifp.query` |
| `policy/rego/model.rego` | `ifp/model.rego` | `ifp.model` |
| `policy/rego/build.rego` | `ifp/build.rego` | `ifp.build` |
| `policy/rego/system_authz.rego` | `system/authz.rego` | `system.authz` |
| `policy/*.yaml`, the contracts | `data.json` (key `ifp`) | - |
| - | `.manifest`: `{"revision": "<policy sha256>", "roots": ["ifp", "system"]}` | - |

`policy/rego/<name>_test.rego` files are not copied into the bundle.

Rules every Rego file follows:

- Rego version 1 syntax (`if`, `contains`). No `http.send`, no `opa.runtime`, no reading of
  the environment: a decision depends on `input` and `data.ifp` only (and on the clock, for the
  two time checks of section 5.3).
- `allow` is defined as `default allow := false` plus `allow if count(deny) == 0`. `deny` is a
  set of strings; OPA returns it as a sorted array.
- A file never reads another package's rules.

What the rules read from `data.ifp` (`generated-layout.md`, section 7.8):

| Key | Shape |
|---|---|
| `caps` | the numbers of `policy/caps.yaml` (`generated-layout.md`, section 5): eight until branch 45; from branch 45 also `local_facts_per_envelope`, `local_results_reserve_chars`, `local_prompt_budget_chars`, `agent_guided_max_operations`, `graph_budget_seconds`, `algorithms_per_cell`, `algorithm_lock_wait_seconds`, `projection_max_nodes`, `projection_max_relationships`, `graph_calls_per_session` and `algorithm_calls_per_person_per_hour`. The rules here read only the last two and the eight; the services read the rest from the same `generated/policy/data.json` |
| `contracts.<contract>` | `caller` (`kind`, and `agent` or `system`), `operations`, `platform_operations`, `projection`, `purpose`, `surface` |
| `model_routing` | `rules` (each `id`, `when`, `permit`), `prefer`, `on_none`, `routes` |
| `purposes.<id>` | `agent`, or `session_kind` with an optional `role` |
| `role_agents.<role>` | `agents`, and optionally `steward`, `oversight`, `all_walls` |
| `standing_builds` | array of `{ "agent", "scope" }` (scope = slug) |
| `wall_scopes.<id>` | `cell`, `region`, `slug`, `label`, `walls`, and `all_walls` (true only for `<cell>-all`) |
| `walls.<id>` | `cell`, `kind`, `label` |

The bundle's `revision` is the `policy` part of `generated/release.json`. Every service that asks
OPA reports that part in its `release.loaded` audit event, so a mismatch between the rules OPA
runs and the policy data a Python service holds shows in the audit trail.

## 11. Audit

OPA writes nothing to the audit trail. The asking service records the decision in its own event
(`api/audit-service.md`, section 6): the id `decision_id`, `outcome`, and for a "no"
`reason_code = policy_denied`. `session.refused` also carries the `deny` array in
`fields.policy_reasons`. For the other event types the `deny` array goes to the asking service's
log line (event `policy_denied`), which holds codes and ids only.

## 12. Failure behaviour

| Case | What happens |
|---|---|
| `opa-<cell>` is down or slow | every caller refuses with 503 `policy_unavailable`: no session is issued, no query runs, no model is called, no build starts |
| the bundle does not load (syntax error, wrong roots) | OPA exits at start; the container never becomes healthy; as above |
| a rule gives no result for an input it does not expect | `allow` stays at its default `false`; `routes.chosen` is null: refusal |
| a field is missing from the input | the checks that need it fail: refusal |

## 13. Test plan

Unit tests are the `<name>_test.rego` files, run with `opa test` in the `test` build target of
`ifp/opa`. API tests run against a started `opa` container of that image.

| # | Case | Expected |
|---|---|---|
| 1 | session, happy path: the example of 5.1 | `allow` true, `deny` empty |
| 2 | session, each line of 5.3 broken in turn (unknown scope; scope of the other cell; region not held; one wall missing; role without that agent; purpose of another agent; contract of another agent; pair without a standing build; caller not `ask-service`) | `allow` false with exactly that code |
| 3 | session, steward: steward role, scope `public` | allowed; without the role `steward_role_required` |
| 4 | session, all walls: compliance officer inside 1800 s of sign-in; steward with a valid approval; steward with an approval they approved themselves; an expired approval; a steward with no approval | allowed, allowed, refused, refused, refused (`all_walls_not_permitted`) |
| 5 | session, system: scope `public`; a walled scope; a caller that is not `sys-<id>` | allowed; `system_scope_not_public`; `caller_not_allowed` |
| 6 | query, happy path: the example of 6.1, by REST and by MCP | allowed |
| 7 | query, each line of 6.3 broken in turn (agent session on `steward-query`; caller other than the holder; walls not those of the scope; another contract's operation; operation missing from the contract; build of another wall scope; build of another time pair; `latest_value` with a fixed time pair; non-aggregate request on `xregion-query`; all-walls request without the claim) | refused with exactly that code |
| 8 | query: `ask-service` calling `request_build` and `restriction_check` is allowed; `ask-service` calling a template is refused; an agent calling `restriction_check` is refused | allowed; `caller_not_holder`; `instance_kind_mismatch` |
| 9 | model: every row of the table in 7.2, with and without an available hosted route | `permitted` and `chosen` as the table says; `chosen` null when nothing permitted is available |
| 10 | model: `session_walled` is derived from `walls` and `all_walls`, an extra input field `session_walled: false` changes nothing | walled session still gets `local` only |
| 11 | build: standing pair allowed; pair not in the list; requested build with `latest`; future `known_at`; at the daily cap; no free slot; row cap too high | allowed, then one code each |
| 11a | build, slots: `requested` with `free_slots` 2; `requested` with `free_slots` 1; `standing` with `free_slots` 1; `standing` with `free_slots` 0 | allowed; `no_free_slot`; allowed; `no_free_slot` |
| 11b | query: kind `restriction_list` with `flags.oversight` true; with it false (a data steward) | allowed; `oversight_session_required` |
| 12 | empty input `{}` on all four packages | `allow` false; `routes.chosen` null |
| 13 | API: `PUT /v1/data/ifp/caps`, `PUT /v1/policies/x`, `DELETE /v1/data/ifp`, `POST /v1/query`, `GET /v1/data` | refused by OPA; a decision asked afterwards is unchanged |
| 14 | API: `GET /health?bundles` | 200 |
| 15 | bundle: `.manifest` roots are `ifp` and `system`; `data.json` equals `generated/policy/data.json` byte for byte; `revision` equals the `policy` part of `release.json` | pass |
| 16 | every service that calls OPA, with OPA stopped | 503 `policy_unavailable` (shown in that service's own tests) |
| 17 | (branch 45) query, kinds `traversal` and `algorithm`: the example of 6.1 with each kind and a live build; `graph_calls_in_session` = cap - 1 and = cap; `algorithm_calls_by_person_last_hour` = cap - 1 and = cap; kind `traversal` on `xregion-query`; kind `algorithm` without a build | allowed; allowed then `graph_call_cap_reached`; allowed then `graph_call_cap_reached`; `deny` holds `instance_kind_mismatch` and `aggregate_only`; `build_required` |
| 18 | (branch 46) query, kind `steward_cypher` with a steward session; with an agent session on `steward-query`; all-walls without the claim | allowed; `instance_kind_mismatch`; `all_walls_not_approved` |
| 19 | (branch 45) the caps the rules read are those of `generated/policy/data.json`; a test bundle with `graph_calls_per_session: 1` | the second traversal of a session is refused; no number is written in a rule |

## Choices made here

- A caller asks for the package (`/v1/data/ifp/<package>`) and reads `allow` and `deny`, or
  `routes`, from one answer. The decision paths of `generated-layout.md` are those rules.
- Each `allow` package has a `deny` array of reason codes for the audit trail only.
- OPA's own `decision_id` is used when present; otherwise the caller makes the id and logs that.
- The routing decision returns the permitted routes, the chosen route and the facts the policy
  derived. Whether a session is walled is derived by the policy, not stated by the gateway.
- The plan mode of a route is a gateway setting; OPA does not return it.
- The staleness limit of a contract (`max_build_age_hours`) is checked by the query API only; OPA
  checks that the build belongs to the session.
- A compliance officer's lone all-walls window is "within 1800 seconds of the last sign-in",
  checked by the session service and again here.
- OPA is reached without a time-out longer than 2 seconds; a slow answer is "unavailable".
- The write-refusing rule allows only `GET /health` and `POST` on the four package paths.
- A requested build needs two idle slots, a standing build one: one slot is reserved for
  standing rebuilds and rollbacks.
- The restriction list needs `flags.oversight` in the session; the policy repeats the check that
  `steward-query` makes.
- (Branch 41, drawing 07) The kinds `traversal` and `algorithm` are policy kinds of their own, so
  a rule can treat them apart from look-ups. The policy engine keeps no state: the asking
  instance counts the calls per session and per person and passes the counts; the rule compares
  them with the caps. The cap values are proposed (4 per session, 30 algorithms per person per
  hour) and wait for the owner.
- (Branch 41) With two slot pools the builder passes the fewest idle slots among the pools a
  build goes to, so the rule "a requested build needs two idle slots" holds per pool unchanged.
